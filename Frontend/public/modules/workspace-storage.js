const WORKSPACE_SCHEMA = 'trendscout.workspace.v1';
const GENERATION_SCHEMA = 'trendscout.generation.v1';
const INDEX_SCHEMA = 'trendscout.index.v1';
const MAX_RECORD_BYTES = 1024 * 1024;
const MAX_BATCH_BYTES = 8 * 1024 * 1024;
const MAX_INDEX_BYTES = 32 * 1024 * 1024;
const MAX_GENERATION_READ_CONCURRENCY = 24;
const RECORD_TYPE = /^[a-z][a-z0-9_-]{0,47}$/;
const RECORD_ID = /^[A-Za-z0-9._~-]{1,128}$/;
const GENERATION_ID = /^[a-f0-9]{32}$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const FORBIDDEN_CREDENTIAL_FIELD = /(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|client[_-]?secret|connection[_-]?string|authorization|private[_-]?key)/i;
let inspectedWorkspaceStates = new WeakMap();
let workspaceRecordReaders = new WeakMap();
const workspaceCacheInvalidators = new Set();
const MAX_FETCH_LOOKUP_OPERATIONS = 50_000;

function workspaceCacheBucket(cache, root, cryptoImpl) {
  let bucket = cache.get(root);
  if (!bucket) { bucket = new WeakMap(); cache.set(root, bucket); }
  return bucket.get(cryptoImpl);
}

export function registerWorkspaceCacheInvalidator(invalidate) {
  if (typeof invalidate !== 'function') throw new TypeError('Invalid workspace cache invalidator');
  workspaceCacheInvalidators.add(invalidate);
  return () => workspaceCacheInvalidators.delete(invalidate);
}

function invalidateWorkspaceReadCaches(root = null, announce = false) {
  if (root) {
    inspectedWorkspaceStates.delete(root);
    workspaceRecordReaders.delete(root);
  } else {
    inspectedWorkspaceStates = new WeakMap();
    workspaceRecordReaders = new WeakMap();
  }
  for (const invalidate of workspaceCacheInvalidators) invalidate(root);
  if (announce && typeof window !== 'undefined' && workspaceCacheChannel) {
    workspaceCacheChannel.postMessage({ type: 'workspace-commit' });
  }
}

const workspaceCacheChannel = typeof window !== 'undefined' && typeof BroadcastChannel === 'function'
  ? new BroadcastChannel('trendscout-workspace-read-cache-v1') : null;
if (workspaceCacheChannel) {
  workspaceCacheChannel.addEventListener('message', event => {
    if (event.data?.type !== 'workspace-commit') return;
    invalidateWorkspaceReadCaches();
    document.dispatchEvent(new CustomEvent('trendscout:workspace-cache-invalidated'));
  });
  window.addEventListener('pagehide', () => workspaceCacheChannel.close(), { once: true });
}

export class WorkspaceError extends Error {
  constructor(code, message = code) {
    super(message);
    this.name = 'WorkspaceError';
    this.code = code;
  }
}

function object(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function stableValue(value) {
  if (Array.isArray(value)) return value.map(stableValue);
  if (!object(value)) return value;
  return Object.fromEntries(Object.keys(value).sort().map((key) => [key, stableValue(value[key])]));
}

function stableJson(value) {
  return JSON.stringify(stableValue(value));
}

function hasCredentialField(value, depth = 0) {
  if (depth > 32) throw new WorkspaceError('RECORD_NESTING_TOO_DEEP');
  if (Array.isArray(value)) return value.some((item) => hasCredentialField(item, depth + 1));
  if (!object(value)) return false;
  return Object.entries(value).some(([key, item]) =>
    FORBIDDEN_CREDENTIAL_FIELD.test(key) || hasCredentialField(item, depth + 1));
}

function validateSerializable(value, active = new Set(), depth = 0) {
  if (depth > 32) throw new WorkspaceError('RECORD_NESTING_TOO_DEEP');
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new WorkspaceError('RECORD_NUMBER_INVALID');
    return;
  }
  if (Array.isArray(value)) {
    if (active.has(value)) throw new WorkspaceError('RECORD_CYCLE_INVALID');
    active.add(value);
    value.forEach(item => validateSerializable(item, active, depth + 1));
    active.delete(value);
    return;
  }
  if (!object(value) || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) {
    throw new WorkspaceError('RECORD_VALUE_INVALID');
  }
  if (active.has(value)) throw new WorkspaceError('RECORD_CYCLE_INVALID');
  active.add(value);
  for (const item of Object.values(value)) validateSerializable(item, active, depth + 1);
  active.delete(value);
}

function bytesOf(value) {
  return new TextEncoder().encode(typeof value === 'string' ? value : stableJson(value));
}

async function sha256(bytes, cryptoImpl = globalThis.crypto) {
  if (!cryptoImpl?.subtle?.digest) throw new WorkspaceError('CRYPTO_UNAVAILABLE');
  const digest = await cryptoImpl.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, '0')).join('');
}

async function readText(directory, name, { optional = false } = {}) {
  let file;
  try {
    file = await directory.getFileHandle(name, { create: false });
  } catch (error) {
    if (optional && (error?.name === 'NotFoundError' || error?.code === 'ENOENT')) return null;
    throw error;
  }
  return (await file.getFile()).text();
}

async function writeText(directory, name, text) {
  const file = await directory.getFileHandle(name, { create: true });
  const writable = await file.createWritable({ keepExistingData: false });
  try {
    await writable.write(text);
    await writable.close();
  } catch (error) {
    try { await writable.abort(); } catch (_) { /* preserve the original write failure */ }
    throw error;
  }
}

async function readJson(directory, name, options) {
  const text = await readText(directory, name, options);
  if (text === null) return null;
  try {
    return JSON.parse(text);
  } catch (_) {
    throw new WorkspaceError('INVALID_JSON', `Workspace file ${name} is not valid JSON`);
  }
}

function validateWorkspaceManifest(manifest) {
  if (!object(manifest) || manifest.schema !== WORKSPACE_SCHEMA
      || typeof manifest.workspace_id !== 'string' || !/^[a-f0-9]{32}$/.test(manifest.workspace_id)
      || typeof manifest.name !== 'string' || !manifest.name.trim() || manifest.name.length > 120
      || typeof manifest.created_at !== 'string' || !Number.isFinite(Date.parse(manifest.created_at))
      || manifest.app_version !== '1'
      || Object.keys(manifest).some(key => !['schema', 'workspace_id', 'name', 'created_at', 'app_version'].includes(key))
      || hasCredentialField(manifest)) {
    throw new WorkspaceError('WORKSPACE_MANIFEST_INVALID');
  }
  return manifest;
}

function validateGeneration(manifest, workspaceId) {
  if (!object(manifest) || manifest.schema !== GENERATION_SCHEMA
      || manifest.workspace_id !== workspaceId
      || !GENERATION_ID.test(manifest.generation_id)
      || (manifest.parent_generation_id !== null
        && !GENERATION_ID.test(manifest.parent_generation_id))
      || !Number.isFinite(Date.parse(manifest.committed_at))
      || !Array.isArray(manifest.operations)
      || !Number.isInteger(manifest.record_count) || manifest.record_count < 0
      || !GENERATION_ID.test(manifest.operation_id || '')
      || !/^[a-f0-9]{64}$/.test(manifest.request_sha256 || '')) {
    throw new WorkspaceError('GENERATION_MANIFEST_INVALID');
  }
  const identities = new Set();
  for (const operation of manifest.operations) {
    if (!object(operation) || !['put', 'delete'].includes(operation.action)
        || !RECORD_TYPE.test(operation.record_type) || !RECORD_ID.test(operation.record_id)) {
      throw new WorkspaceError('GENERATION_OPERATION_INVALID');
    }
    const identity = `${operation.record_type}\u0000${operation.record_id}`;
    if (identities.has(identity)) throw new WorkspaceError('GENERATION_DUPLICATE_OPERATION');
    identities.add(identity);
    if (operation.action === 'put'
        && (typeof operation.path !== 'string' || operation.path.startsWith('/')
          || operation.path.split('/').some((part) => !part || part === '.' || part === '..')
          || operation.path.split('/').length !== 4
          || operation.path.split('/')[0] !== 'records'
          || operation.path.split('/')[1] !== operation.record_type
          || !/^(?:\d{4}-\d{2}-\d{2}|undated)$/.test(operation.path.split('/')[2])
          || operation.path.split('/')[3] !== `${operation.record_id}.${manifest.generation_id}.json`
          || !/^[a-f0-9]{64}$/.test(operation.sha256)
          || !Number.isInteger(operation.byte_length) || operation.byte_length < 0
          || operation.byte_length > MAX_RECORD_BYTES)) {
      throw new WorkspaceError('GENERATION_OPERATION_INVALID');
    }
  }
  return manifest;
}

async function ensureLayout(root, { create = true } = {}) {
  const options = { create };
  const generations = await root.getDirectoryHandle('generations', options);
  const records = await root.getDirectoryHandle('records', options);
  const commits = await root.getDirectoryHandle('commits', options);
  const indexes = await root.getDirectoryHandle('indexes', options);
  return { generations, records, commits, indexes };
}

function isNotFound(error) {
  return error?.name === 'NotFoundError' || error?.code === 'ENOENT';
}

async function readCommittedGeneration(layout, generationId, workspaceId, cryptoImpl) {
  const marker = await readJson(layout.commits, `${generationId}.json`, { optional: true });
  if (!marker) return null;
  if (!object(marker) || marker.generation_id !== generationId
      || !/^[a-f0-9]{64}$/.test(marker.manifest_sha256)
      || Object.keys(marker).some(key => !['generation_id', 'manifest_sha256', 'index_sha256'].includes(key))) {
    throw new WorkspaceError('COMMIT_MARKER_INVALID');
  }
  const text = await readText(layout.generations, `${generationId}.json`);
  const manifestBytes = bytesOf(text);
  if (await sha256(manifestBytes, cryptoImpl) !== marker.manifest_sha256) {
    throw new WorkspaceError('GENERATION_CHECKSUM_MISMATCH');
  }
  const manifest = validateGeneration(JSON.parse(text), workspaceId);
  if (manifest.generation_id !== generationId) throw new WorkspaceError('GENERATION_ID_MISMATCH');
  return manifest;
}

async function listCommitted(layout, workspaceId, cryptoImpl) {
  const committed = new Map();
  const invalid = [];
  const commitIds = [];
  for await (const [name, entry] of layout.commits.entries()) {
    if (entry.kind !== 'file' || !/^[a-f0-9]{32}\.json$/.test(name)) continue;
    commitIds.push(name.slice(0, -5));
  }
  for (let offset = 0; offset < commitIds.length; offset += MAX_GENERATION_READ_CONCURRENCY) {
    const batch = commitIds.slice(offset, offset + MAX_GENERATION_READ_CONCURRENCY);
    const results = await Promise.all(batch.map(async id => {
      try {
        return { id, generation: await readCommittedGeneration(layout, id, workspaceId, cryptoImpl) };
      } catch (error) {
        return { id, error: error instanceof WorkspaceError ? error.code : 'GENERATION_READ_FAILED' };
      }
    }));
    for (const result of results) {
      if (result.error) invalid.push({ generation_id: result.id, code: result.error });
      else if (result.generation) committed.set(result.id, result.generation);
    }
  }
  const staged = [];
  for await (const [name, entry] of layout.generations.entries()) {
    if (entry.kind !== 'file' || !/^[a-f0-9]{32}\.json$/.test(name)) continue;
    const id = name.slice(0, -5);
    if (!committed.has(id) && !invalid.some((item) => item.generation_id === id)) staged.push(id);
  }
  return { committed, invalid, staged };
}

function currentGeneration(committed) {
  if (!committed.size) return null;
  const parents = new Set([...committed.values()].map((item) => item.parent_generation_id).filter(Boolean));
  const heads = [...committed.keys()].filter((id) => !parents.has(id));
  if (heads.length !== 1) throw new WorkspaceError('WORKSPACE_BRANCH_CONFLICT');
  const head = heads[0];
  const visited = new Set();
  let cursor = head;
  while (cursor) {
    if (visited.has(cursor)) throw new WorkspaceError('GENERATION_CYCLE');
    visited.add(cursor);
    const generation = committed.get(cursor);
    if (!generation) throw new WorkspaceError('GENERATION_PARENT_MISSING');
    cursor = generation.parent_generation_id;
  }
  if (visited.size !== committed.size) throw new WorkspaceError('GENERATION_ORPHAN_FOUND');
  return head;
}

async function inspect(root, cryptoImpl, { createLayout = true } = {}) {
  const workspaceManifest = validateWorkspaceManifest(await readJson(root, 'workspace.json'));
  const layout = await ensureLayout(root, { create: createLayout });
  const { committed, invalid, staged } = await listCommitted(layout, workspaceManifest.workspace_id, cryptoImpl);
  let generationId = null;
  let integrityError = null;
  try {
    generationId = currentGeneration(committed);
  } catch (error) {
    if (!(error instanceof WorkspaceError)) throw error;
    integrityError = error.code;
  }
  return {
    workspace: workspaceManifest,
    layout,
    committed,
    generation_id: generationId,
    generation_count: committed.size,
    recovery: { invalid_generations: invalid, uncommitted_generations: staged, integrity_error: integrityError },
  };
}

async function withWorkspaceLock(workspaceId, operation, lockManager) {
  if (!lockManager?.request) throw new WorkspaceError('CONCURRENCY_CONTROL_UNAVAILABLE');
  return lockManager.request(`trendscout-workspace-${workspaceId}`, { mode: 'exclusive' }, operation);
}

export function workspaceCapabilities({ isSecureContext = globalThis.isSecureContext,
  showDirectoryPicker = globalThis.showDirectoryPicker,
  lockManager = globalThis.navigator?.locks,
  cryptoImpl = globalThis.crypto } = {}) {
  const supported = isSecureContext === true && typeof showDirectoryPicker === 'function';
  return {
    supported,
    persistent_local_workspace: supported && Boolean(lockManager?.request && cryptoImpl?.subtle?.digest),
    reason: !isSecureContext ? 'SECURE_CONTEXT_REQUIRED'
      : typeof showDirectoryPicker !== 'function' ? 'DIRECTORY_PICKER_UNAVAILABLE'
        : !lockManager?.request ? 'CONCURRENCY_CONTROL_UNAVAILABLE'
          : !cryptoImpl?.subtle?.digest ? 'CRYPTO_UNAVAILABLE' : null,
  };
}

export async function createWorkspace(root, { name = 'TrendScout Workspace', now = new Date(),
  cryptoImpl = globalThis.crypto, lockManager = globalThis.navigator?.locks } = {}) {
  if (!root?.getDirectoryHandle || !root?.getFileHandle) throw new WorkspaceError('DIRECTORY_HANDLE_REQUIRED');
  await assertPermission(root, 'readwrite');
  if (typeof name !== 'string' || !name.trim() || name.length > 120) throw new WorkspaceError('WORKSPACE_NAME_INVALID');
  return withWorkspaceLock(`create-${root.name || 'unnamed'}`, async () => {
    const existing = await readJson(root, 'workspace.json', { optional: true });
    if (existing) throw new WorkspaceError('WORKSPACE_ALREADY_EXISTS');
    for await (const _entry of root.entries()) {
      throw new WorkspaceError('WORKSPACE_DIRECTORY_NOT_EMPTY');
    }
    const workspace = {
      schema: WORKSPACE_SCHEMA,
      workspace_id: cryptoImpl.randomUUID().replaceAll('-', ''),
      name: name.trim(),
      created_at: now.toISOString(),
      app_version: '1',
    };
    validateWorkspaceManifest(workspace);
    await writeText(root, 'workspace.json', stableJson(workspace));
    const checked = validateWorkspaceManifest(await readJson(root, 'workspace.json'));
    if (checked.workspace_id !== workspace.workspace_id) throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
    await ensureLayout(root);
    return openWorkspace(root, { cryptoImpl });
  }, lockManager);
}

export async function openWorkspace(root, { cryptoImpl = globalThis.crypto, mode = 'readwrite' } = {}) {
  if (!root?.getDirectoryHandle || !root?.getFileHandle) throw new WorkspaceError('DIRECTORY_HANDLE_REQUIRED');
  if (!['read', 'readwrite'].includes(mode)) throw new WorkspaceError('WORKSPACE_PERMISSION_MODE_INVALID');
  await assertPermission(root, mode);
  const state = await inspect(root, cryptoImpl, { createLayout: mode === 'readwrite' });
  let states = inspectedWorkspaceStates.get(root);
  if (!states) { states = new WeakMap(); inspectedWorkspaceStates.set(root, states); }
  const previousState = states.get(cryptoImpl);
  if (previousState && previousState.generation_id !== state.generation_id) {
    invalidateWorkspaceReadCaches(root);
    states = new WeakMap();
    inspectedWorkspaceStates.set(root, states);
  }
  states.set(cryptoImpl, state);
  return Object.freeze({
    name: state.workspace.name,
    workspace_id: state.workspace.workspace_id,
    generation_id: state.generation_id,
    generation_count: state.generation_count,
    recovery: state.recovery,
    root,
  });
}

async function assertPermission(root, mode) {
  if (typeof root.queryPermission !== 'function') return;
  let permission;
  try { permission = await root.queryPermission({ mode }); }
  catch (_) { throw new WorkspaceError('WORKSPACE_PERMISSION_CHECK_FAILED'); }
  if (permission !== 'granted') throw new WorkspaceError('WORKSPACE_PERMISSION_DENIED');
}

// Call from a user gesture after the browser has suspended a retained handle.
// Permission is never requested implicitly during reads or background work.
export async function requestWorkspacePermission(root, mode = 'readwrite') {
  if (!['read', 'readwrite'].includes(mode)) throw new WorkspaceError('WORKSPACE_PERMISSION_MODE_INVALID');
  if (typeof root?.requestPermission !== 'function') throw new WorkspaceError('WORKSPACE_PERMISSION_UNAVAILABLE');
  let permission;
  try { permission = await root.requestPermission({ mode }); }
  catch (_) { throw new WorkspaceError('WORKSPACE_PERMISSION_REQUEST_FAILED'); }
  if (permission !== 'granted') throw new WorkspaceError('WORKSPACE_PERMISSION_DENIED');
  return true;
}

function assertRecoverable(state) {
  if (state.recovery.invalid_generations.length || state.recovery.integrity_error) {
    throw new WorkspaceError('WORKSPACE_RECOVERY_REQUIRED');
  }
}

async function readCurrentIndex(state, cryptoImpl) {
  if (!state.generation_id) return null;
  try {
    const marker = await readJson(state.layout.commits, `${state.generation_id}.json`);
    if (!/^[a-f0-9]{64}$/.test(marker?.index_sha256 || '')) return null;
    const text = await readText(state.layout.indexes, 'current.json', { optional: true });
    if (text === null || bytesOf(text).byteLength > MAX_INDEX_BYTES
        || await sha256(bytesOf(text), cryptoImpl) !== marker.index_sha256) return null;
    const index = JSON.parse(text);
    const head = state.committed.get(state.generation_id);
    if (!object(index) || index.schema !== INDEX_SCHEMA
        || Object.keys(index).some(key => !['schema', 'workspace_id', 'generation_id', 'record_count', 'entries'].includes(key))
        || index.workspace_id !== state.workspace.workspace_id
        || index.generation_id !== state.generation_id
        || index.record_count !== head?.record_count
        || !Array.isArray(index.entries) || index.entries.length !== index.record_count) return null;
    const identities = new Set();
    for (const item of index.entries) {
      if (!object(item) || !RECORD_TYPE.test(item.type || '') || !RECORD_ID.test(item.id || '')
          || Object.keys(item).some(key => !['type', 'id', 'path', 'sha256', 'byte_length'].includes(key))
          || !/^[a-f0-9]{64}$/.test(item.sha256 || '')
          || !Number.isInteger(item.byte_length) || item.byte_length < 0 || item.byte_length > MAX_RECORD_BYTES) return null;
      const identity = `${item.type}\u0000${item.id}`;
      if (identities.has(identity)) return null;
      identities.add(identity);
      const parts = resolveRecordPath(state.layout.records, item.path);
      const storedGeneration = parts[3].slice(item.id.length + 1, -5);
      if (parts[1] !== item.type || !parts[3].startsWith(`${item.id}.`)
          || !/^(?:\d{4}-\d{2}-\d{2}|undated)$/.test(parts[2])
          || !parts[3].endsWith('.json') || !GENERATION_ID.test(storedGeneration)) return null;
    }
    return index.entries;
  } catch (_) {
    // The immutable generation chain remains authoritative when the derived index is unreadable.
    return null;
  }
}

function validRecord(record) {
  if (!object(record) || !RECORD_TYPE.test(record.type) || !RECORD_ID.test(record.id)) {
    throw new WorkspaceError('RECORD_IDENTITY_INVALID');
  }
  validateSerializable(record);
  if (hasCredentialField(record)) throw new WorkspaceError('CREDENTIAL_FIELD_FORBIDDEN');
  const recordDate = record.date ?? record.observation_date ?? record.fetched_at?.slice?.(0, 10);
  let partitionDate = 'undated';
  if (recordDate !== undefined && recordDate !== null) {
    const parsedDate = typeof recordDate === 'string' && DAY.test(recordDate)
      ? new Date(`${recordDate}T00:00:00Z`) : null;
    if (!parsedDate || !Number.isFinite(parsedDate.valueOf())
        || parsedDate.toISOString().slice(0, 10) !== recordDate) {
      throw new WorkspaceError('RECORD_DATE_INVALID');
    }
    partitionDate = recordDate;
  }
  const encoded = bytesOf(record);
  if (encoded.byteLength > MAX_RECORD_BYTES) throw new WorkspaceError('RECORD_TOO_LARGE');
  return { record, partitionDate, encoded };
}

export function validateWorkspaceRecordBatch(puts = [], deletes = []) {
  if (!Array.isArray(puts) || !Array.isArray(deletes) || puts.length + deletes.length > 1000) {
    throw new WorkspaceError('COMMIT_BATCH_TOO_LARGE');
  }
  const inputBytes = puts.reduce((total, item) => total + bytesOf(item).byteLength, 0);
  if (inputBytes > MAX_BATCH_BYTES) throw new WorkspaceError('COMMIT_BATCH_TOO_LARGE');
  const identities = new Set();
  for (const item of puts) {
    if (!object(item) || !RECORD_TYPE.test(item.type || '') || !RECORD_ID.test(item.id || '')) {
      throw new WorkspaceError('RECORD_IDENTITY_INVALID');
    }
    const key = `${item.type}\u0000${item.id}`;
    if (identities.has(key)) throw new WorkspaceError('DUPLICATE_RECORD_IDENTITY');
    identities.add(key);
    validRecord(item);
  }
  for (const item of deletes) {
    if (!object(item) || !RECORD_TYPE.test(item.type || '') || !RECORD_ID.test(item.id || '')) {
      throw new WorkspaceError('RECORD_IDENTITY_INVALID');
    }
    const key = `${item.type}\u0000${item.id}`;
    if (identities.has(key)) throw new WorkspaceError('CONFLICTING_RECORD_OPERATIONS');
    identities.add(key);
  }
  return true;
}

async function latestChain(state) {
  const chain = [];
  let id = state.generation_id;
  while (id) {
    const generation = state.committed.get(id);
    if (!generation) throw new WorkspaceError('GENERATION_PARENT_MISSING');
    chain.push(generation);
    id = generation.parent_generation_id;
  }
  return chain.reverse();
}

export async function commitWorkspaceRecords(root, { puts = [], deletes = [], operation_id,
  now = new Date(), cryptoImpl = globalThis.crypto, lockManager = globalThis.navigator?.locks } = {}) {
  if (!Array.isArray(puts) || !Array.isArray(deletes) || !GENERATION_ID.test(operation_id || '')) {
    throw new WorkspaceError('COMMIT_REQUEST_INVALID');
  }
  await assertPermission(root, 'readwrite');
  return withWorkspaceLock((await readJson(root, 'workspace.json'))?.workspace_id, async () => {
    const state = await inspect(root, cryptoImpl);
    assertRecoverable(state);
    const chain = await latestChain(state);
    const request = { puts: puts.map(stableValue), deletes: deletes.map(stableValue) };
    const requestHash = await sha256(bytesOf(request), cryptoImpl);
    const previous = chain.find((generation) => generation.operation_id === operation_id);
    if (previous) {
      if (previous.request_sha256 !== requestHash) throw new WorkspaceError('IDEMPOTENCY_KEY_REUSED');
      return {
        status: 'ALREADY_COMMITTED', generation_id: previous.generation_id,
        operation_id, record_count: previous.record_count,
        persisted_count: previous.operations.filter((item) => item.action === 'put').length,
        deleted_count: previous.operations.filter((item) => item.action === 'delete').length,
        readback_verified: true,
      };
    }
    const visible = new Map();
    for (const generation of chain) {
      for (const operation of generation.operations) {
        const key = `${operation.record_type}\u0000${operation.record_id}`;
        if (operation.action === 'delete') visible.delete(key);
        else visible.set(key, operation);
      }
    }

    // Validate the entire batch before the first file write. A later invalid record must not
    // leave earlier valid records as orphan files in an otherwise uncommitted workspace.
    validateWorkspaceRecordBatch(puts, deletes);
    const validatedPuts = puts.map(validRecord);
    const generationId = cryptoImpl.randomUUID().replaceAll('-', '');
    const operations = [];
    const nextVisible = new Map(visible);
    for (const { record, partitionDate, encoded } of validatedPuts) {
      const hash = await sha256(encoded, cryptoImpl);
      const typeDir = await state.layout.records.getDirectoryHandle(record.type, { create: true });
      const dateDir = await typeDir.getDirectoryHandle(partitionDate, { create: true });
      const fileName = `${record.id}.${generationId}.json`;
      await writeText(dateDir, fileName, new TextDecoder().decode(encoded));
      const readback = bytesOf(await readText(dateDir, fileName));
      if (await sha256(readback, cryptoImpl) !== hash) throw new WorkspaceError('RECORD_READBACK_FAILED');
      const operation = {
        action: 'put', type: 'record', record_type: record.type, record_id: record.id,
        path: `records/${record.type}/${partitionDate}/${fileName}`,
        sha256: hash, byte_length: encoded.byteLength,
      };
      operations.push(operation);
      nextVisible.set(`${record.type}\u0000${record.id}`, operation);
    }
    for (const value of deletes) {
      if (!object(value) || !RECORD_TYPE.test(value.type) || !RECORD_ID.test(value.id)) {
        throw new WorkspaceError('RECORD_IDENTITY_INVALID');
      }
      operations.push({ action: 'delete', type: 'record', record_type: value.type, record_id: value.id });
      nextVisible.delete(`${value.type}\u0000${value.id}`);
    }

    const generation = {
      schema: GENERATION_SCHEMA,
      workspace_id: state.workspace.workspace_id,
      generation_id: generationId,
      parent_generation_id: state.generation_id,
      operation_id,
      request_sha256: requestHash,
      committed_at: now.toISOString(),
      record_count: nextVisible.size,
      operations,
    };
    validateGeneration(generation, state.workspace.workspace_id);
    const generationText = stableJson(generation);
    await writeText(state.layout.generations, `${generationId}.json`, generationText);
    const manifestReadback = await readText(state.layout.generations, `${generationId}.json`);
    if (manifestReadback !== generationText) throw new WorkspaceError('GENERATION_READBACK_FAILED');
    const index = {
      schema: INDEX_SCHEMA,
      workspace_id: state.workspace.workspace_id,
      generation_id: generationId,
      record_count: nextVisible.size,
      entries: [...nextVisible.values()]
        .map(item => ({
          type: item.record_type, id: item.record_id, path: item.path,
          sha256: item.sha256, byte_length: item.byte_length,
        }))
        .sort((a, b) => a.type < b.type ? -1 : a.type > b.type ? 1
          : a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    };
    const indexText = stableJson(index);
    const indexBytes = bytesOf(indexText);
    let indexHash = null;
    if (indexBytes.byteLength <= MAX_INDEX_BYTES) {
      await writeText(state.layout.indexes, 'current.json', indexText);
      if (await readText(state.layout.indexes, 'current.json') !== indexText) {
        throw new WorkspaceError('INDEX_READBACK_FAILED');
      }
      indexHash = await sha256(indexBytes, cryptoImpl);
    }
    const marker = {
      generation_id: generationId,
      manifest_sha256: await sha256(bytesOf(generationText), cryptoImpl),
      ...(indexHash ? { index_sha256: indexHash } : {}),
    };
    await writeText(state.layout.commits, `${generationId}.json`, stableJson(marker));
    const reopened = await inspect(root, cryptoImpl);
    if (reopened.generation_id !== generationId) throw new WorkspaceError('COMMIT_READBACK_FAILED');
    return {
      status: 'COMMITTED',
      generation_id: generationId,
      operation_id,
      record_count: nextVisible.size,
      persisted_count: puts.length,
      deleted_count: deletes.length,
      readback_verified: true,
    };
  }, lockManager).finally(() => invalidateWorkspaceReadCaches(root, true));
}

function resolveRecordPath(root, relative) {
  const parts = relative.split('/');
  if (parts.length !== 4 || parts[0] !== 'records' || parts.some((part) => !part || part === '.' || part === '..')) {
    throw new WorkspaceError('RECORD_PATH_INVALID');
  }
  return parts;
}

async function loadRecord(root, operation, cryptoImpl, prefetchedText = undefined) {
  const parts = resolveRecordPath(root, operation.path);
  let text = prefetchedText;
  if (text === undefined) {
    const recordsDir = await root.getDirectoryHandle('records');
    const typeDir = await recordsDir.getDirectoryHandle(parts[1]);
    const dateDir = await typeDir.getDirectoryHandle(parts[2]);
    text = await readText(dateDir, parts[3]);
  }
  const bytes = bytesOf(text);
  if (bytes.byteLength !== operation.byte_length || await sha256(bytes, cryptoImpl) !== operation.sha256) {
    throw new WorkspaceError('RECORD_CHECKSUM_MISMATCH');
  }
  let record;
  try { record = JSON.parse(new TextDecoder().decode(bytes)); }
  catch (_) { throw new WorkspaceError('RECORD_JSON_INVALID'); }
  if (record.type !== operation.record_type || record.id !== operation.record_id) {
    throw new WorkspaceError('RECORD_IDENTITY_MISMATCH');
  }
  validateSerializable(record);
  if (hasCredentialField(record)) throw new WorkspaceError('CREDENTIAL_FIELD_FORBIDDEN');
  return record;
}

export async function queryWorkspaceRecords(root, { type, limit = 100, after_id = null,
  cryptoImpl = globalThis.crypto } = {}) {
  if (!RECORD_TYPE.test(type || '') || !Number.isInteger(limit) || limit < 1 || limit > 1000
      || (after_id !== null && !RECORD_ID.test(after_id))) {
    throw new WorkspaceError('QUERY_INVALID');
  }
  await assertPermission(root, 'read');
  const cachedStates = inspectedWorkspaceStates.get(root);
  const state = cachedStates?.get(cryptoImpl) || await inspect(root, cryptoImpl, { createLayout: false });
  if (!cachedStates?.has(cryptoImpl)) {
    let states = inspectedWorkspaceStates.get(root);
    if (!states) { states = new WeakMap(); inspectedWorkspaceStates.set(root, states); }
    states.set(cryptoImpl, state);
  }
  assertRecoverable(state);
  const latest = new Map();
  const index = await readCurrentIndex(state, cryptoImpl);
  if (index) {
    for (const item of index) {
      if (item.type === type) latest.set(`${item.type}\u0000${item.id}`, {
        record_type: item.type, record_id: item.id, path: item.path,
        sha256: item.sha256, byte_length: item.byte_length,
      });
    }
  } else {
    for (const generation of await latestChain(state)) {
      for (const operation of generation.operations) {
        if (operation.record_type !== type) continue;
        const key = `${operation.record_type}\u0000${operation.record_id}`;
        if (operation.action === 'delete') latest.delete(key);
        else latest.set(key, operation);
      }
    }
  }
  const operations = [...latest.values()].sort((a, b) => a.record_id < b.record_id ? -1 : a.record_id > b.record_id ? 1 : 0)
    .filter((item) => after_id === null || item.record_id > after_id);
  const page = operations.slice(0, limit);
  const items = [];
  const prefetched = typeof root.readFiles === 'function'
    ? await root.readFiles(page.map(operation => operation.path), page.map(operation => operation.byte_length)) : null;
  items.push(...await Promise.all(page.map(operation => loadRecord(root, operation, cryptoImpl,
    prefetched?.records?.[operation.path]))));
  return {
    items,
    next_after_id: operations.length > limit ? page.at(-1).record_id : null,
    total: latest.size,
    generation_id: state.generation_id,
  };
}

async function buildWorkspaceRecordReader(root, cryptoImpl) {
  await assertPermission(root, 'read');
  const cachedStates = inspectedWorkspaceStates.get(root);
  const state = cachedStates?.get(cryptoImpl) || await inspect(root, cryptoImpl, { createLayout: false });
  if (!cachedStates?.has(cryptoImpl)) {
    let states = inspectedWorkspaceStates.get(root);
    if (!states) { states = new WeakMap(); inspectedWorkspaceStates.set(root, states); }
    states.set(cryptoImpl, state);
  }
  assertRecoverable(state);
  const index = await readCurrentIndex(state, cryptoImpl);
  const indexedOperations = index ? index.map(item => ({
    type: item.type,
    operation: {
        record_type: item.type, record_id: item.id, path: item.path,
        sha256: item.sha256, byte_length: item.byte_length,
    },
  })) : null;
  let latestByType = null;
  if (!indexedOperations) {
    latestByType = new Map();
    for (const generation of await latestChain(state)) {
      for (const operation of generation.operations) {
        let latest = latestByType.get(operation.record_type);
        if (!latest) { latest = new Map(); latestByType.set(operation.record_type, latest); }
        const key = `${operation.record_type}\u0000${operation.record_id}`;
        if (operation.action === 'delete') latest.delete(key);
        else latest.set(key, operation);
      }
    }
  }
  const observationsByFetch = new Map();
  const sourceObservationIdsByKeyword = new Map();
  let observationLookupComplete = false;
  let observationLookupDisabled = false;
  let observationLookupCount = 0;
  let sourceObservationSummaryComplete = false;
  const loadOperations = async (operations, pageSize, suppliedRecords = null) => {
    const records = [];
    for (let offset = 0; offset < operations.length; offset += pageSize) {
      const page = operations.slice(offset, offset + pageSize);
      const prefetched = typeof root.readFiles === 'function'
        ? suppliedRecords ? { records: suppliedRecords }
          : await root.readFiles(page.map(operation => operation.path), page.map(operation => operation.byte_length)) : null;
      records.push(...await Promise.all(page.map(operation => loadRecord(root, operation, cryptoImpl,
        prefetched?.records?.[operation.path]))));
    }
    return records;
  };
  const rememberSourceObservationIds = items => {
    for (const item of items) {
      if (typeof item.keyword_id !== 'string' || typeof item.id !== 'string') continue;
      const ids = sourceObservationIdsByKeyword.get(item.keyword_id) || [];
      ids.push(item.id);
      sourceObservationIdsByKeyword.set(item.keyword_id, ids);
    }
  };
  return {
    generation_id: state.generation_id,
    count(type) {
      if (!RECORD_TYPE.test(type || '')) return 0;
      return indexedOperations
        ? indexedOperations.reduce((total, item) => total + (item.type === type ? 1 : 0), 0)
        : (latestByType.get(type)?.size || 0);
    },
    async *iterate(type, { page_size = 100 } = {}) {
      if (!RECORD_TYPE.test(type || '') || !Number.isInteger(page_size) || page_size < 1 || page_size > 5000) {
        throw new WorkspaceError('QUERY_INVALID');
      }
      const operations = indexedOperations
        ? indexedOperations.filter(item => item.type === type).map(item => item.operation)
        : [...(latestByType.get(type)?.values() || [])];
      operations.sort((a, b) => a.record_id < b.record_id ? -1 : a.record_id > b.record_id ? 1 : 0);
      for (let offset = 0; offset < operations.length; offset += page_size) {
        const page = operations.slice(offset, offset + page_size);
        const items = await loadOperations(page, page_size);
        if (type === 'source_observation' && !observationLookupComplete && !observationLookupDisabled) {
          for (let index = 0; index < items.length; index += 1) {
            const fetchId = items[index].fetch_id;
            if (typeof fetchId !== 'string' || !fetchId) continue;
            if (observationLookupCount >= MAX_FETCH_LOOKUP_OPERATIONS) {
              observationsByFetch.clear();
              observationLookupDisabled = true;
              break;
            }
            const paths = observationsByFetch.get(fetchId) || [];
            paths.push(page[index]);
            observationsByFetch.set(fetchId, paths);
            observationLookupCount += 1;
          }
        }
        yield { items, total: operations.length, generation_id: state.generation_id };
      }
      if (type === 'source_observation') observationLookupComplete = true;
    },
    async *iterateSourceObservationSummaries({ page_size = 1000 } = {}) {
      if (typeof root.summarizeSourceObservations !== 'function' || !indexedOperations) {
        for await (const page of this.iterate('source_observation', { page_size })) {
          rememberSourceObservationIds(page.items);
          yield page;
        }
        sourceObservationSummaryComplete = true;
        return;
      }
      const operations = indexedOperations.filter(item => item.type === 'source_observation')
        .map(item => item.operation);
      for (let offset = 0; offset < operations.length;) {
        const page = [];
        let byteLength = 0;
        while (offset < operations.length && page.length < Math.min(page_size, 5000)
            && (!page.length || byteLength + operations[offset].byte_length <= 6 * 1024 * 1024)) {
          page.push(operations[offset]);
          byteLength += operations[offset].byte_length;
          offset += 1;
        }
        const result = await root.summarizeSourceObservations(page);
        const items = result.records || [];
        rememberSourceObservationIds(items);
        yield { items, total: operations.length, generation_id: state.generation_id };
      }
      sourceObservationSummaryComplete = true;
    },
    async findSourceObservationsByKeyword(keywordId, { page_size = 100 } = {}) {
      if (typeof keywordId !== 'string' || !keywordId) return [];
      if (!sourceObservationSummaryComplete) {
        for await (const _page of this.iterateSourceObservationSummaries({ page_size: 5000 })) { /* build lookup */ }
      }
      const matchingIds = new Set(sourceObservationIdsByKeyword.get(keywordId) || []);
      if (!matchingIds.size) return [];
      const operations = indexedOperations
        ? indexedOperations.filter(item => item.type === 'source_observation'
          && matchingIds.has(item.operation.record_id)).map(item => item.operation)
        : [...(latestByType.get('source_observation')?.values() || [])]
          .filter(item => matchingIds.has(item.record_id));
      return loadOperations(operations, page_size);
    },
    async findByFetchId(fetchId, { page_size = 1000 } = {}) {
      if (typeof fetchId !== 'string' || !fetchId) return [];
      if (observationLookupComplete && !observationLookupDisabled) {
        return loadOperations(observationsByFetch.get(fetchId) || [], page_size);
      }
      if (typeof root.findRecordsByFetchId === 'function' && indexedOperations) {
        const operations = indexedOperations.filter(item => item.type === 'source_observation')
          .map(item => item.operation);
        const matches = [];
        for (let offset = 0; offset < operations.length;) {
          const batch = [];
          let byteLength = 0;
          while (offset < operations.length && batch.length < 1000
              && (!batch.length || byteLength + operations[offset].byte_length <= 6 * 1024 * 1024)) {
            batch.push(operations[offset]);
            byteLength += operations[offset].byte_length;
            offset += 1;
          }
          const result = await root.findRecordsByFetchId(batch, fetchId);
          for (const item of result.fetch_index || []) {
            observationLookupCount += 1;
            if (observationLookupCount > MAX_FETCH_LOOKUP_OPERATIONS) {
              observationLookupDisabled = true;
              observationsByFetch.clear();
              continue;
            }
            const paths = observationsByFetch.get(item.fetch_id) || [];
            paths.push({ record_type: 'source_observation', record_id: item.id, path: item.path,
              sha256: item.sha256, byte_length: item.byte_length });
            observationsByFetch.set(item.fetch_id, paths);
          }
          const matchingOperations = batch.filter(operation => Object.hasOwn(result.records || {}, operation.path));
          matches.push(...await loadOperations(matchingOperations, page_size, result.records));
        }
        observationLookupComplete = true;
        return matches;
      }
      const matches = [];
      for await (const page of this.iterate('source_observation', { page_size })) {
        matches.push(...page.items.filter(item => item.fetch_id === fetchId));
      }
      return matches;
    },
  };
}

export async function createWorkspaceRecordReader(root, { cryptoImpl = globalThis.crypto } = {}) {
  if (!root || (typeof root !== 'object' && typeof root !== 'function')
      || !cryptoImpl || (typeof cryptoImpl !== 'object' && typeof cryptoImpl !== 'function')) {
    throw new TypeError('Workspace root and crypto implementation are required');
  }
  const existing = workspaceCacheBucket(workspaceRecordReaders, root, cryptoImpl);
  if (existing) return existing;
  const building = buildWorkspaceRecordReader(root, cryptoImpl);
  let bucket = workspaceRecordReaders.get(root);
  if (!bucket) { bucket = new WeakMap(); workspaceRecordReaders.set(root, bucket); }
  bucket.set(cryptoImpl, building);
  try { return await building; }
  catch (error) {
    if (workspaceCacheBucket(workspaceRecordReaders, root, cryptoImpl) === building) bucket.delete(cryptoImpl);
    throw error;
  }
}

export async function* iterateWorkspaceRecords(root, { type, page_size = 100,
  cryptoImpl = globalThis.crypto } = {}) {
  const reader = await createWorkspaceRecordReader(root, { cryptoImpl });
  yield* reader.iterate(type, { page_size });
}

export async function pickWorkspaceDirectory({ mode = 'readwrite', showPicker = globalThis.showDirectoryPicker } = {}) {
  const capabilities = workspaceCapabilities({ showDirectoryPicker });
  if (!capabilities.persistent_local_workspace) throw new WorkspaceError(capabilities.reason || 'WORKSPACE_UNAVAILABLE');
  try {
    const root = await showPicker({ mode, id: 'trendscout-workspace' });
    await requestWorkspacePermission(root, mode);
    return root;
  } catch (error) {
    if (error instanceof WorkspaceError) throw error;
    if (error?.name === 'AbortError') throw new WorkspaceError('WORKSPACE_SELECTION_CANCELLED');
    throw new WorkspaceError('WORKSPACE_SELECTION_FAILED');
  }
}
