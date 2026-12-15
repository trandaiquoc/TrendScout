import { WorkspaceError, commitWorkspaceRecords, queryWorkspaceRecords } from './workspace-storage.js';

const MAX_FILE_BYTES = 64 * 1024 * 1024;
const MAX_RECORDS = 5000;
const MAX_CHUNK_BYTES = 4 * 1024 * 1024;
const MAX_CHUNK_RECORDS = 500;
const ZIP_MAX_ENTRIES = 1024;

function isObject(value) { return value !== null && typeof value === 'object' && !Array.isArray(value); }
function validWorkspaceManifest(value) {
  return isObject(value) && value.schema === 'trendscout.workspace.v1'
    && /^[a-f0-9]{32}$/.test(value.workspace_id || '')
    && typeof value.name === 'string' && value.name.trim().length > 0 && value.name.length <= 120
    && typeof value.created_at === 'string' && Number.isFinite(Date.parse(value.created_at))
    && value.app_version === '1'
    && Object.keys(value).every(key => ['schema', 'workspace_id', 'name', 'created_at', 'app_version'].includes(key));
}
function stable(value) {
  if (Array.isArray(value)) return value.map(stable);
  if (!isObject(value)) return value;
  return Object.fromEntries(Object.keys(value).sort().map(key => [key, stable(value[key])]));
}
function stableJson(value) { return JSON.stringify(stable(value)); }
function csvEscape(value) { return `"${String(value).replaceAll('"', '""')}"`; }

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let index = 0; index < 256; index += 1) {
    let value = index;
    for (let bit = 0; bit < 8; bit += 1) value = (value & 1) ? (0xEDB88320 ^ (value >>> 1)) : (value >>> 1);
    table[index] = value >>> 0;
  }
  return table;
})();

function crc32(bytes) {
  let value = 0xFFFFFFFF;
  for (const byte of bytes) value = CRC_TABLE[(value ^ byte) & 0xFF] ^ (value >>> 8);
  return (value ^ 0xFFFFFFFF) >>> 0;
}

function zip16(view, offset, value) { view.setUint16(offset, value, true); }
function zip32(view, offset, value) { view.setUint32(offset, value >>> 0, true); }

function createStoredZip(entries) {
  if (entries.length > ZIP_MAX_ENTRIES) throw new WorkspaceError('EXPORT_ZIP_ENTRY_LIMIT');
  const encoder = new TextEncoder();
  const localParts = [];
  const centralParts = [];
  let offset = 0;
  let contentLength = 0;
  for (const [path, content] of entries) {
    const name = encoder.encode(path);
    const bytes = content instanceof Uint8Array ? content : encoder.encode(content);
    contentLength += bytes.byteLength;
    if (contentLength > MAX_FILE_BYTES || name.byteLength > 1024) throw new WorkspaceError('EXPORT_FILE_SIZE_INVALID');
    const checksum = crc32(bytes);
    const local = new Uint8Array(30 + name.byteLength + bytes.byteLength);
    const localView = new DataView(local.buffer);
    zip32(localView, 0, 0x04034B50); zip16(localView, 4, 20); zip16(localView, 6, 0x0800);
    zip16(localView, 8, 0); zip16(localView, 10, 0); zip16(localView, 12, 0);
    zip32(localView, 14, checksum); zip32(localView, 18, bytes.byteLength); zip32(localView, 22, bytes.byteLength);
    zip16(localView, 26, name.byteLength); zip16(localView, 28, 0);
    local.set(name, 30); local.set(bytes, 30 + name.byteLength);
    localParts.push(local);

    const central = new Uint8Array(46 + name.byteLength);
    const centralView = new DataView(central.buffer);
    zip32(centralView, 0, 0x02014B50); zip16(centralView, 4, 20); zip16(centralView, 6, 20);
    zip16(centralView, 8, 0x0800); zip16(centralView, 10, 0); zip16(centralView, 12, 0); zip16(centralView, 14, 0);
    zip32(centralView, 16, checksum); zip32(centralView, 20, bytes.byteLength); zip32(centralView, 24, bytes.byteLength);
    zip16(centralView, 28, name.byteLength); zip16(centralView, 30, 0); zip16(centralView, 32, 0);
    zip16(centralView, 34, 0); zip16(centralView, 36, 0); zip32(centralView, 38, 0); zip32(centralView, 42, offset);
    central.set(name, 46); centralParts.push(central);
    offset += local.byteLength;
  }
  const centralSize = centralParts.reduce((sum, part) => sum + part.byteLength, 0);
  if (entries.length > 0xFFFF || offset > 0xFFFFFFFF || centralSize > 0xFFFFFFFF) {
    throw new WorkspaceError('EXPORT_ZIP_UNSUPPORTED_SIZE');
  }
  const end = new Uint8Array(22);
  const endView = new DataView(end.buffer);
  zip32(endView, 0, 0x06054B50); zip16(endView, 4, 0); zip16(endView, 6, 0);
  zip16(endView, 8, entries.length); zip16(endView, 10, entries.length);
  zip32(endView, 12, centralSize); zip32(endView, 16, offset); zip16(endView, 20, 0);
  const archive = new Uint8Array(offset + centralSize + end.byteLength);
  let cursor = 0;
  for (const part of localParts) { archive.set(part, cursor); cursor += part.byteLength; }
  for (const part of centralParts) { archive.set(part, cursor); cursor += part.byteLength; }
  archive.set(end, cursor);
  if (archive.byteLength > MAX_FILE_BYTES) throw new WorkspaceError('EXPORT_FILE_SIZE_INVALID');
  return archive;
}

async function readStreamBounded(stream, maximum) {
  const reader = stream.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maximum) {
        await reader.cancel();
        throw new WorkspaceError('IMPORT_ZIP_EXPANSION_LIMIT');
      }
      chunks.push(value);
    }
  } catch (error) {
    if (error instanceof WorkspaceError) throw error;
    throw new WorkspaceError('IMPORT_ZIP_DEFLATE_INVALID');
  }
  const output = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) { output.set(chunk, offset); offset += chunk.byteLength; }
  return output;
}

async function readZip(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 22 || bytes.byteLength > MAX_FILE_BYTES) {
    throw new WorkspaceError('IMPORT_ZIP_SIZE_INVALID');
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const minimum = Math.max(0, bytes.byteLength - 22 - 0xFFFF);
  let endOffset = -1;
  for (let cursor = bytes.byteLength - 22; cursor >= minimum; cursor -= 1) {
    if (view.getUint32(cursor, true) === 0x06054B50) { endOffset = cursor; break; }
  }
  if (endOffset < 0) throw new WorkspaceError('IMPORT_ZIP_INVALID');
  const disk = view.getUint16(endOffset + 4, true);
  const directoryDisk = view.getUint16(endOffset + 6, true);
  const diskCount = view.getUint16(endOffset + 8, true);
  const entryCount = view.getUint16(endOffset + 10, true);
  const directorySize = view.getUint32(endOffset + 12, true);
  const directoryOffset = view.getUint32(endOffset + 16, true);
  const commentLength = view.getUint16(endOffset + 20, true);
  if (disk || directoryDisk || diskCount !== entryCount || entryCount < 1 || entryCount > ZIP_MAX_ENTRIES
      || endOffset + 22 + commentLength !== bytes.byteLength
      || directoryOffset + directorySize !== endOffset) throw new WorkspaceError('IMPORT_ZIP_UNSUPPORTED_LAYOUT');

  const decoder = new TextDecoder('utf-8', { fatal: true });
  const entries = new Map();
  let cursor = directoryOffset;
  let expandedSize = 0;
  for (let index = 0; index < entryCount; index += 1) {
    if (cursor + 46 > endOffset || view.getUint32(cursor, true) !== 0x02014B50) {
      throw new WorkspaceError('IMPORT_ZIP_DIRECTORY_INVALID');
    }
    const flags = view.getUint16(cursor + 8, true);
    const method = view.getUint16(cursor + 10, true);
    const checksum = view.getUint32(cursor + 16, true);
    const compressedSize = view.getUint32(cursor + 20, true);
    const uncompressedSize = view.getUint32(cursor + 24, true);
    const nameLength = view.getUint16(cursor + 28, true);
    const extraLength = view.getUint16(cursor + 30, true);
    const entryCommentLength = view.getUint16(cursor + 32, true);
    const diskStart = view.getUint16(cursor + 34, true);
    const externalAttributes = view.getUint32(cursor + 38, true);
    const localOffset = view.getUint32(cursor + 42, true);
    const recordEnd = cursor + 46 + nameLength + extraLength + entryCommentLength;
    if (recordEnd > endOffset || diskStart !== 0 || (flags & 0x0001) || (flags & 0x0008)
        || ![0, 8].includes(method) || uncompressedSize > MAX_FILE_BYTES
        || compressedSize > MAX_FILE_BYTES || (method === 0 && compressedSize !== uncompressedSize)) {
      throw new WorkspaceError('IMPORT_ZIP_ENTRY_UNSUPPORTED');
    }
    const path = decoder.decode(bytes.subarray(cursor + 46, cursor + 46 + nameLength));
    if (!path || path.startsWith('/') || path.includes('\\') || path.includes(':')
        || path.split('/').some(part => !part || part === '.' || part === '..') || path.endsWith('/')) {
      throw new WorkspaceError('IMPORT_ZIP_PATH_INVALID');
    }
    if (((externalAttributes >>> 16) & 0xF000) === 0xA000) throw new WorkspaceError('IMPORT_ZIP_SYMLINK_REJECTED');
    if (entries.has(path)) throw new WorkspaceError('IMPORT_ZIP_DUPLICATE_PATH');
    if (localOffset + 30 > directoryOffset || view.getUint32(localOffset, true) !== 0x04034B50) {
      throw new WorkspaceError('IMPORT_ZIP_LOCAL_HEADER_INVALID');
    }
    const localFlags = view.getUint16(localOffset + 6, true);
    const localMethod = view.getUint16(localOffset + 8, true);
    const localCrc = view.getUint32(localOffset + 14, true);
    const localCompressed = view.getUint32(localOffset + 18, true);
    const localUncompressed = view.getUint32(localOffset + 22, true);
    const localNameLength = view.getUint16(localOffset + 26, true);
    const localExtraLength = view.getUint16(localOffset + 28, true);
    const localName = decoder.decode(bytes.subarray(localOffset + 30, localOffset + 30 + localNameLength));
    const dataStart = localOffset + 30 + localNameLength + localExtraLength;
    const dataEnd = dataStart + compressedSize;
    if (localFlags !== flags || localMethod !== method || localCrc !== checksum
        || localCompressed !== compressedSize || localUncompressed !== uncompressedSize
        || localName !== path || dataEnd > directoryOffset) throw new WorkspaceError('IMPORT_ZIP_LOCAL_HEADER_MISMATCH');
    let content = bytes.subarray(dataStart, dataEnd);
    if (method === 8) {
      if (typeof DecompressionStream !== 'function') throw new WorkspaceError('IMPORT_ZIP_DEFLATE_UNAVAILABLE');
      try {
        const stream = new Blob([content]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
        content = await readStreamBounded(stream, Math.min(uncompressedSize, MAX_FILE_BYTES));
      } catch (error) {
        if (error instanceof WorkspaceError) throw error;
        throw new WorkspaceError('IMPORT_ZIP_DEFLATE_INVALID');
      }
    }
    if (content.byteLength !== uncompressedSize || crc32(content) !== checksum) {
      throw new WorkspaceError('IMPORT_ZIP_CHECKSUM_MISMATCH');
    }
    expandedSize += content.byteLength;
    if (expandedSize > MAX_FILE_BYTES) throw new WorkspaceError('IMPORT_ZIP_EXPANSION_LIMIT');
    entries.set(path, content);
    cursor = recordEnd;
  }
  if (cursor !== endOffset) throw new WorkspaceError('IMPORT_ZIP_DIRECTORY_TRAILING_DATA');
  return entries;
}

function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = '';
  let quoted = false;
  let afterQuote = false;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (quoted) {
      if (char === '"' && text[index + 1] === '"') { cell += '"'; index += 1; }
      else if (char === '"') { quoted = false; afterQuote = true; }
      else cell += char;
    } else if (char === '"') {
      if (cell !== '' || afterQuote) throw new WorkspaceError('IMPORT_CSV_INVALID');
      quoted = true;
    } else if (afterQuote && char !== ',' && char !== '\n' && char !== '\r') {
      throw new WorkspaceError('IMPORT_CSV_INVALID');
    } else if (char === ',') { row.push(cell); cell = ''; afterQuote = false; }
    else if (char === '\n' || char === '\r') {
      if (char === '\r' && text[index + 1] === '\n') index += 1;
      row.push(cell); rows.push(row); row = []; cell = ''; afterQuote = false;
    } else { cell += char; afterQuote = false; }
  }
  if (quoted) throw new WorkspaceError('IMPORT_CSV_INVALID');
  if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
  while (rows.length && rows.at(-1).every(value => value === '')) rows.pop();
  if (!rows.length || rows.length > MAX_RECORDS + 1) throw new WorkspaceError('IMPORT_ROW_LIMIT');
  const headers = rows[0];
  if (headers.length < 2 || headers.length > 100 || new Set(headers).size !== headers.length
      || headers.some(header => !header.startsWith('field:'))) {
    throw new WorkspaceError('IMPORT_CSV_HEADER_INVALID');
  }
  const keys = headers.map(header => header.slice('field:'.length));
  return rows.slice(1).map(fields => {
    if (fields.length !== headers.length) throw new WorkspaceError('IMPORT_CSV_ROW_INVALID');
    let values;
    try { values = fields.map(field => field === '' ? undefined : JSON.parse(field)); }
    catch (_) { throw new WorkspaceError('IMPORT_CSV_VALUE_INVALID'); }
    return Object.fromEntries(keys.flatMap((key, index) =>
      values[index] === undefined ? [] : [[key, values[index]]]));
  });
}

async function sha256Hex(bytes, cryptoImpl) {
  const digest = await cryptoImpl.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}

async function parseBackupZip(bytes, cryptoImpl) {
  const entries = await readZip(bytes);
  const workspaceBytes = entries.get('workspace.json');
  const backupBytes = entries.get('backup_manifest.json');
  if (!workspaceBytes || !backupBytes) throw new WorkspaceError('IMPORT_ZIP_MANIFEST_MISSING');
  let workspace;
  let backup;
  try {
    workspace = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(workspaceBytes));
    backup = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(backupBytes));
  } catch (_) { throw new WorkspaceError('IMPORT_ZIP_MANIFEST_INVALID'); }
  if (!validWorkspaceManifest(workspace)
      || !isObject(backup) || backup.schema !== 'trendscout.backup.v1'
      || backup.source_workspace_id !== workspace.workspace_id
      || typeof backup.exported_at !== 'string' || !Number.isFinite(Date.parse(backup.exported_at))
      || !Array.isArray(backup.files) || !Number.isInteger(backup.record_count)
      || backup.record_count < 0 || backup.files.length > ZIP_MAX_ENTRIES - 2) {
    throw new WorkspaceError('IMPORT_ZIP_MANIFEST_INVALID');
  }
  const expectedPaths = new Set(['workspace.json', 'backup_manifest.json']);
  const records = [];
  for (const file of backup.files) {
    if (!isObject(file) || typeof file.path !== 'string'
        || !/^records\/[a-z][a-z0-9_-]{0,47}\.jsonl$/.test(file.path)
        || !/^[a-f0-9]{64}$/.test(file.sha256 || '')
        || !Number.isInteger(file.byte_length) || file.byte_length < 0
        || !Number.isInteger(file.record_count) || file.record_count < 0
        || expectedPaths.has(file.path)) throw new WorkspaceError('IMPORT_ZIP_MANIFEST_INVALID');
    expectedPaths.add(file.path);
    const content = entries.get(file.path);
    if (!content || content.byteLength !== file.byte_length
        || await sha256Hex(content, cryptoImpl) !== file.sha256) {
      throw new WorkspaceError('IMPORT_ZIP_FILE_CHECKSUM_MISMATCH');
    }
    let text;
    try { text = new TextDecoder('utf-8', { fatal: true }).decode(content); }
    catch (_) { throw new WorkspaceError('IMPORT_ENCODING_INVALID'); }
    const lines = text.split(/\r?\n/).filter(line => line.length > 0);
    if (lines.length !== file.record_count) throw new WorkspaceError('IMPORT_ZIP_RECORD_COUNT_MISMATCH');
    for (const line of lines) {
      let record;
      try { record = JSON.parse(line); }
      catch (_) { throw new WorkspaceError('IMPORT_JSONL_INVALID'); }
      const type = file.path.slice('records/'.length, -'.jsonl'.length);
      if (!isObject(record) || record.type !== type || typeof record.id !== 'string') {
        throw new WorkspaceError('IMPORT_RECORD_IDENTITY_INVALID');
      }
      records.push(record);
      if (records.length > MAX_RECORDS) throw new WorkspaceError('IMPORT_ROW_LIMIT');
    }
  }
  if (expectedPaths.size !== entries.size || [...entries.keys()].some(path => !expectedPaths.has(path))
      || records.length !== backup.record_count) throw new WorkspaceError('IMPORT_ZIP_CONTENT_MISMATCH');
  const identities = new Map();
  for (const record of records) {
    const key = `${record.type}\u0000${record.id}`;
    const encoded = stableJson(record);
    if (identities.has(key) && identities.get(key) !== encoded) throw new WorkspaceError('IMPORT_DUPLICATE_CONFLICT');
    if (identities.has(key)) throw new WorkspaceError('IMPORT_DUPLICATE_CONFLICT');
    identities.set(key, encoded);
  }
  return {
    records, duplicate_count: 0, file_sha256: await sha256Hex(bytes, cryptoImpl), format: 'ZIP',
  };
}

export async function parseWorkspaceImport(file, { cryptoImpl = globalThis.crypto } = {}) {
  if (!file || !Number.isInteger(file.size) || file.size < 1 || file.size > MAX_FILE_BYTES) {
    throw new WorkspaceError('IMPORT_FILE_SIZE_INVALID');
  }
  const extension = String(file.name || '').toLowerCase().split('.').at(-1);
  if (!['json', 'jsonl', 'csv', 'zip'].includes(extension)) throw new WorkspaceError('IMPORT_FORMAT_UNSUPPORTED');
  if (extension === 'zip') return parseBackupZip(new Uint8Array(await file.arrayBuffer()), cryptoImpl);
  let text;
  try { text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()); }
  catch (_) { throw new WorkspaceError('IMPORT_ENCODING_INVALID'); }
  let records;
  if (extension === 'json') {
    let payload;
    try { payload = JSON.parse(text); }
    catch (_) { throw new WorkspaceError('IMPORT_JSON_INVALID'); }
    records = Array.isArray(payload) ? payload : payload?.schema === 'trendscout.records.v1' ? payload.records : null;
  } else if (extension === 'jsonl') {
    try { records = text.split(/\r?\n/).filter(line => line.trim()).map(line => JSON.parse(line)); }
    catch (_) { throw new WorkspaceError('IMPORT_JSONL_INVALID'); }
  } else {
    records = parseCsv(text);
  }
  if (!Array.isArray(records) || records.length > MAX_RECORDS) throw new WorkspaceError('IMPORT_RECORDS_INVALID');
  const identities = new Map();
  const unique = [];
  let duplicate_count = 0;
  for (const record of records) {
    if (!isObject(record) || typeof record.type !== 'string' || typeof record.id !== 'string') {
      throw new WorkspaceError('IMPORT_RECORD_IDENTITY_INVALID');
    }
    const key = `${record.type}\u0000${record.id}`;
    const encoded = stableJson(record);
    if (identities.has(key)) {
      if (identities.get(key) !== encoded) throw new WorkspaceError('IMPORT_DUPLICATE_CONFLICT');
      duplicate_count += 1;
      continue;
    }
    identities.set(key, encoded);
    unique.push(record);
  }
  const digest = await cryptoImpl.subtle.digest('SHA-256', new TextEncoder().encode(text));
  const file_sha256 = [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
  return { records: unique, duplicate_count, file_sha256, format: extension.toUpperCase() };
}

async function existingRecordsByType(root, type, cryptoImpl) {
  const existing = new Map();
  let after_id = null;
  do {
    const page = await queryWorkspaceRecords(root, { type, limit: 500, after_id, cryptoImpl });
    for (const record of page.items) existing.set(record.id, stableJson(record));
    after_id = page.next_after_id;
  } while (after_id !== null);
  return existing;
}

export async function importWorkspaceRecords(root, parsed, {
  cryptoImpl = globalThis.crypto, lockManager = globalThis.navigator?.locks, now = () => new Date(),
} = {}) {
  if (!parsed || !Array.isArray(parsed.records) || !/^[a-f0-9]{64}$/.test(parsed.file_sha256 || '')) {
    throw new WorkspaceError('IMPORT_REQUEST_INVALID');
  }
  const existing = new Map();
  const recordsByType = new Map();
  for (const record of parsed.records) {
    if (!recordsByType.has(record.type)) recordsByType.set(record.type, []);
    recordsByType.get(record.type).push(record);
  }
  for (const type of recordsByType.keys()) existing.set(type, await existingRecordsByType(root, type, cryptoImpl));
  const ready = [];
  let unchanged_count = 0;
  for (const [type, records] of recordsByType) {
    for (const record of records) {
      const current = existing.get(type).get(record.id);
      if (current === undefined) ready.push(record);
      else if (current === stableJson(record)) unchanged_count += 1;
      else throw new WorkspaceError('IMPORT_IDENTITY_COLLISION');
    }
  }
  const chunks = [];
  let chunk = [];
  let chunkBytes = 0;
  for (const record of ready) {
    const size = new TextEncoder().encode(stableJson(record)).byteLength;
    if (size > 1024 * 1024) throw new WorkspaceError('RECORD_TOO_LARGE');
    if (chunk.length && (chunk.length >= MAX_CHUNK_RECORDS || chunkBytes + size > MAX_CHUNK_BYTES)) {
      chunks.push(chunk); chunk = []; chunkBytes = 0;
    }
    chunk.push(record); chunkBytes += size;
  }
  if (chunk.length) chunks.push(chunk);

  let imported_count = 0;
  let last_generation_id = null;
  for (let index = 0; index < chunks.length; index += 1) {
    // Derive the operation ID from stable record identities, not the chunk's
    // current position. A retry omits already committed records, so positional
    // IDs can otherwise collide with the successful prefix after a partial import.
    const chunkIdentity = chunks[index].map(record => [record.type, record.id]);
    const operationDigest = await cryptoImpl.subtle.digest('SHA-256',
      new TextEncoder().encode(`${parsed.file_sha256}:${stableJson(chunkIdentity)}`));
    const operation_id = [...new Uint8Array(operationDigest)].slice(0, 16)
      .map(byte => byte.toString(16).padStart(2, '0')).join('');
    let result;
    try {
      result = await commitWorkspaceRecords(root, {
        puts: chunks[index], operation_id, now: now(), cryptoImpl, lockManager,
      });
    } catch (error) {
      error.import_report = {
        status: imported_count ? 'PARTIAL_FAILURE' : 'REJECTED',
        imported_count, unchanged_count, duplicate_count: parsed.duplicate_count,
        failed_chunk: index, total_chunks: chunks.length,
        generation_id: last_generation_id,
        error_code: error.code || 'IMPORT_COMMIT_FAILED',
      };
      throw error;
    }
    if (!result.readback_verified) throw new WorkspaceError('IMPORT_READBACK_FAILED');
    last_generation_id = result.generation_id;
    imported_count += chunks[index].length;
  }
  return {
    status: imported_count ? 'IMPORTED' : 'ALREADY_PRESENT',
    total_count: parsed.records.length + parsed.duplicate_count,
    imported_count,
    unchanged_count,
    duplicate_count: parsed.duplicate_count,
    generation_id: last_generation_id,
    readback_verified: imported_count === 0 || Boolean(last_generation_id),
    format: parsed.format,
  };
}

async function exportCollectionRecords(root, records, collectionId) {
  const byType = new Map();
  for (const record of records) {
    if (!byType.has(record.type)) byType.set(record.type, []);
    byType.get(record.type).push(record);
  }
  const ofType = type => byType.get(type) || [];
  const collection = ofType('collection').find(item => item.id === collectionId);
  if (!collection) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  const memberships = ofType('collection_membership').filter(item => item.collection_id === collectionId);
  if (new Set(memberships.map(item => item.keyword_id)).size !== memberships.length) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_MEMBERSHIP_CONFLICT');
  }
  const keywordById = new Map(ofType('keyword').map(item => [item.id, item]));
  const keywordIds = new Set(memberships.map(item => item.keyword_id));
  if ([...keywordIds].some(id => !keywordById.has(id))) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  const relatedProposals = ofType('collection_proposal').filter(item => item.accepted_collection_id === collectionId);
  for (const proposal of relatedProposals) {
    if (proposal.status !== 'ACCEPTED' || !Array.isArray(proposal.support_ids)) {
      throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    }
    for (const id of proposal.support_ids) keywordIds.add(id);
  }
  if ([...keywordIds].some(id => !keywordById.has(id))) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  const keywordKey = (source, keyword) => `${String(source || '').trim().toLocaleLowerCase('en-US')}\u0000${String(keyword || '').normalize('NFKC').trim().toLocaleLowerCase('en-US')}`;
  const memberKeys = new Set([...keywordIds].map(id => {
    const item = keywordById.get(id);
    return keywordKey(item.source_id, item.keyword);
  }));
  const relatedResults = ofType('algorithm_result').filter(item => memberKeys.has(
    keywordKey(item.data_source_id || item.source_id, item.keyword)));
  const observationRecords = [...ofType('source_observation'), ...ofType('observation'), ...ofType('youtube_query')];
  const observationById = new Map();
  for (const item of observationRecords) {
    if (observationById.has(item.id)) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    observationById.set(item.id, item);
  }
  const observationIds = new Set();
  for (const result of relatedResults) {
    if (!Array.isArray(result.input_observation_ids) || !result.input_observation_ids.length
        || !Array.isArray(result.cohort_observation_ids)) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    for (const id of [...result.input_observation_ids, ...result.cohort_observation_ids]) {
      if (!observationById.has(id)) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
      observationIds.add(id);
    }
  }
  for (const proposal of relatedProposals) {
    for (const id of Array.isArray(proposal.evidence_ids) ? proposal.evidence_ids : []) {
      if (!observationById.has(id)) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
      observationIds.add(id);
    }
  }
  for (const id of observationIds) {
    const observation = observationById.get(id);
    if (observation.type === 'source_observation') {
      if (!observation.keyword_id || !keywordById.has(observation.keyword_id)) {
        throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
      }
      keywordIds.add(observation.keyword_id);
    } else if (typeof observation.keyword === 'string') {
      const relatedKeyword = [...keywordById.values()].find(item => keywordKey(item.source_id, item.keyword)
        === keywordKey(observation.data_source_id || observation.source_id, observation.keyword));
      if (!relatedKeyword) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
      keywordIds.add(relatedKeyword.id);
    }
  }
  const keywords = [...keywordIds].map(id => keywordById.get(id));
  for (const item of keywords) memberKeys.add(keywordKey(item.source_id, item.keyword));
  const observations = observationRecords.filter(item => item.type === 'source_observation'
    ? keywordIds.has(item.keyword_id)
    : memberKeys.has(keywordKey(item.data_source_id || item.source_id, item.keyword)) || observationIds.has(item.id));
  for (const id of observationIds) if (!observations.some(item => item.id === id)) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  }
  const fetchIds = new Set([...keywords, ...observations].map(item => item.fetch_id).filter(Boolean));
  const fetchRuns = ofType('fetch_run').filter(item => fetchIds.has(item.fetch_id || item.id));
  const foundFetchIds = new Set(fetchRuns.flatMap(item => [item.fetch_id, item.id]).filter(Boolean));
  if ([...fetchIds].some(id => !foundFetchIds.has(id))) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  const snapshotIds = new Set([
    ...keywords.map(item => item.source_snapshot_id).filter(Boolean),
    ...observations.map(item => item.source_snapshot_id).filter(Boolean),
    ...fetchRuns.flatMap(item => Array.isArray(item.source_snapshot_ids) ? item.source_snapshot_ids : []),
  ]);
  const snapshots = ofType('source_snapshot').filter(item => snapshotIds.has(item.id) || fetchIds.has(item.fetch_id));
  if ([...snapshotIds].some(id => !snapshots.some(item => item.id === id))) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  }
  const selected = [collection, ...memberships, ...keywords, ...observations, ...relatedResults, ...fetchRuns,
    ...snapshots, ...ofType('collection_top_hot').filter(item => item.collection_id === collectionId), ...relatedProposals];
  const unique = new Map();
  for (const item of selected) {
    const key = `${item.type}\u0000${item.id}`;
    const previous = unique.get(key);
    if (previous && stableJson(previous) !== stableJson(item)) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    unique.set(key, item);
  }
  return [...unique.values()].sort((a, b) => a.type < b.type ? -1 : a.type > b.type ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

export async function exportWorkspaceRecords(root, { format = 'JSONL', collectionId = null, cryptoImpl = globalThis.crypto } = {}) {
  const normalizedFormat = format.toUpperCase();
  if (!['JSON', 'JSONL', 'CSV', 'ZIP'].includes(normalizedFormat)) throw new WorkspaceError('EXPORT_FORMAT_UNSUPPORTED');
  const recordsDirectory = await root.getDirectoryHandle('records');
  const records = [];
  let encodedRecordBytes = 0;
  for await (const [type, directory] of recordsDirectory.entries()) {
    if (directory.kind !== 'directory') continue;
    let after_id = null;
    do {
      const page = await queryWorkspaceRecords(root, { type, limit: 500, after_id, cryptoImpl });
      records.push(...page.items);
      for (const record of page.items) encodedRecordBytes += new TextEncoder().encode(stableJson(record)).byteLength;
      if (records.length > MAX_RECORDS || encodedRecordBytes > MAX_FILE_BYTES) {
        throw new WorkspaceError('EXPORT_SIZE_LIMIT');
      }
      after_id = page.next_after_id;
    } while (after_id !== null);
  }
  if (collectionId !== null) {
    if (normalizedFormat !== 'ZIP') throw new WorkspaceError('EXPORT_COLLECTION_ZIP_REQUIRED');
    records.splice(0, records.length, ...await exportCollectionRecords(root, records, collectionId));
  }
  records.sort((a, b) => a.type < b.type ? -1 : a.type > b.type ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  if (normalizedFormat === 'ZIP') {
    const types = new Map();
    for (const record of records) {
      if (!types.has(record.type)) types.set(record.type, []);
      types.get(record.type).push(record);
    }
    const payloadFiles = [];
    for (const [type, items] of [...types].sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0)) {
      const path = `records/${type}.jsonl`;
      const content = items.map(item => JSON.stringify(item)).join('\n') + '\n';
      const bytes = new TextEncoder().encode(content);
      payloadFiles.push({ path, content, bytes, record_count: items.length,
        sha256: await sha256Hex(bytes, cryptoImpl) });
    }
    const workspaceHandle = await root.getFileHandle('workspace.json');
    const workspaceText = await (await workspaceHandle.getFile()).text();
    let workspace;
    try { workspace = JSON.parse(workspaceText); }
    catch (_) { throw new WorkspaceError('WORKSPACE_MANIFEST_INVALID'); }
    if (!validWorkspaceManifest(workspace)) throw new WorkspaceError('WORKSPACE_MANIFEST_INVALID');
    const sanitizedWorkspaceText = JSON.stringify({
      schema: workspace.schema,
      workspace_id: workspace.workspace_id,
      name: workspace.name,
      created_at: workspace.created_at,
      app_version: workspace.app_version,
    }, null, 2);
    const backupManifest = {
      schema: 'trendscout.backup.v1',
      exported_at: new Date().toISOString(),
      source_workspace_id: workspace.workspace_id,
      record_count: records.length,
      files: payloadFiles.map(({ path, bytes, record_count, sha256 }) => ({
        path, byte_length: bytes.byteLength, record_count, sha256,
      })),
    };
    const entries = [
      ['workspace.json', sanitizedWorkspaceText],
      ...payloadFiles.map(file => [file.path, file.content]),
      ['backup_manifest.json', JSON.stringify(backupManifest, null, 2)],
    ];
    const bytes = createStoredZip(entries);
    return { bytes, records_count: records.length, extension: 'zip', media_type: 'application/zip' };
  }
  if (normalizedFormat === 'JSON') {
    const text = JSON.stringify({ schema: 'trendscout.records.v1', records }, null, 2);
    if (new TextEncoder().encode(text).byteLength > MAX_FILE_BYTES) throw new WorkspaceError('EXPORT_SIZE_LIMIT');
    return { text, records_count: records.length, extension: 'json' };
  }
  if (normalizedFormat === 'JSONL') {
    const text = records.map(record => JSON.stringify(record)).join('\n') + (records.length ? '\n' : '');
    if (new TextEncoder().encode(text).byteLength > MAX_FILE_BYTES) throw new WorkspaceError('EXPORT_SIZE_LIMIT');
    return { text, records_count: records.length, extension: 'jsonl' };
  }
  const keys = records.length ? [...new Set(records.flatMap(record => Object.keys(record)))].sort() : ['type', 'id'];
  if (keys.length > 100) throw new WorkspaceError('EXPORT_COLUMN_LIMIT');
  const header = keys.map(key => csvEscape(`field:${key}`)).join(',');
  const lines = [header, ...records.map(record => keys.map(key => csvEscape(
    Object.hasOwn(record, key) ? JSON.stringify(record[key]) : '',
  )).join(','))];
  const text = lines.join('\r\n') + '\r\n';
  if (new TextEncoder().encode(text).byteLength > MAX_FILE_BYTES) throw new WorkspaceError('EXPORT_SIZE_LIMIT');
  return { text, records_count: records.length, extension: 'csv' };
}
