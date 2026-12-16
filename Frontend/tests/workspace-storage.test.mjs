import assert from 'node:assert/strict';
import { webcrypto } from 'node:crypto';
import test from 'node:test';
import {
  WorkspaceError, commitWorkspaceRecords, createWorkspace, createWorkspaceRecordReader, openWorkspace, requestWorkspacePermission,
  queryWorkspaceRecords, workspaceCapabilities,
} from '../public/modules/workspace-storage.js';

class MemoryFile {
  constructor() { this.value = ''; this.kind = 'file'; }
  async getFile() { return { text: async () => this.value }; }
  async createWritable() {
    let value = '';
    return {
      write: async data => { value += data; },
      close: async () => { this.value = value; },
      abort: async () => {},
    };
  }
}

class MemoryDirectory {
  constructor() { this.kind = 'directory'; this.entriesMap = new Map(); }
  async getDirectoryHandle(name, { create = false } = {}) {
    let entry = this.entriesMap.get(name);
    if (!entry && create) { entry = new MemoryDirectory(); this.entriesMap.set(name, entry); }
    if (!(entry instanceof MemoryDirectory)) throw Object.assign(new Error('Not found'), { name: 'NotFoundError' });
    return entry;
  }
  async getFileHandle(name, { create = false } = {}) {
    let entry = this.entriesMap.get(name);
    if (!entry && create) { entry = new MemoryFile(); this.entriesMap.set(name, entry); }
    if (!(entry instanceof MemoryFile)) throw Object.assign(new Error('Not found'), { name: 'NotFoundError' });
    return entry;
  }
  async *entries() { yield* this.entriesMap.entries(); }
}

const lockManager = { request: (_name, _options, callback) => callback() };
const cryptoImpl = { subtle: webcrypto.subtle, randomUUID: () => webcrypto.randomUUID() };
const lockOptions = { lockManager };
const envelope = (root, overrides = {}) => ({ root, cryptoImpl, ...lockOptions, ...overrides });

test('workspace capabilities distinguish picker support from persistent prerequisites', () => {
  assert.equal(workspaceCapabilities({ isSecureContext: true, showDirectoryPicker() {}, lockManager, cryptoImpl }).persistent_local_workspace, true);
  assert.equal(workspaceCapabilities({ isSecureContext: true, showDirectoryPicker() {}, lockManager: null, cryptoImpl }).reason, 'CONCURRENCY_CONTROL_UNAVAILABLE');
});

test('workspace creation refuses a non-empty folder without modifying it', async () => {
  const root = new MemoryDirectory();
  const file = await root.getFileHandle('owner-notes.txt', { create: true });
  file.value = 'preserve';
  await assert.rejects(createWorkspace(root, { cryptoImpl, ...lockOptions }), error => error.code === 'WORKSPACE_DIRECTORY_NOT_EMPTY');
  assert.deepEqual([...root.entriesMap.keys()], ['owner-notes.txt']);
  assert.equal(file.value, 'preserve');
});

test('revoked workspace access blocks reads and explicit user-gesture regrant restores access', async () => {
  const root = new MemoryDirectory();
  let permission = 'granted';
  const queriedModes = [];
  root.queryPermission = async ({ mode }) => { queriedModes.push(mode); return permission; };
  root.requestPermission = async () => { permission = 'granted'; return permission; };
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  permission = 'prompt';
  await assert.rejects(openWorkspace(root, { cryptoImpl }), error => error.code === 'WORKSPACE_PERMISSION_DENIED');
  assert.equal(await requestWorkspacePermission(root, 'readwrite'), true);
  assert.equal((await openWorkspace(root, { cryptoImpl, mode: 'read' })).generation_id, null);
  assert.equal(queriedModes.at(-1), 'read');
  assert.equal((await openWorkspace(root, { cryptoImpl })).generation_id, null);
  assert.equal(queriedModes.at(-1), 'readwrite');
  await assert.rejects(openWorkspace(root, { cryptoImpl, mode: 'delete' }),
    error => error.code === 'WORKSPACE_PERMISSION_MODE_INVALID');
});

test('workspace records commit with verified readback and survive reopening', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const result = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'k-1', fetched_at: '2026-12-11T12:00:00Z', value: 0 }],
    operation_id: '1'.repeat(32), ...lockOptions, cryptoImpl,
  });
  assert.equal(result.status, 'COMMITTED');
  assert.equal(result.readback_verified, true);
  assert.equal((await openWorkspace(root, { cryptoImpl })).generation_id, result.generation_id);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items, [
    { type: 'keyword', id: 'k-1', fetched_at: '2026-12-11T12:00:00Z', value: 0 },
  ]);
});

test('record reader caches fetch lookup without duplicates and invalidates after generation changes', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await commitWorkspaceRecords(root, {
    puts: [
      { type: 'source_observation', id: 'obs-1', fetch_id: 'fetch-1', value: 1 },
      { type: 'source_observation', id: 'obs-2', fetch_id: 'fetch-1', value: 2 },
    ],
    operation_id: 'c'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const reader = await createWorkspaceRecordReader(root, { cryptoImpl });
  for await (const _page of reader.iterate('source_observation', { page_size: 1 })) { /* build lookup */ }
  assert.deepEqual((await reader.findByFetchId('fetch-1')).map(item => item.id), ['obs-1', 'obs-2']);
  for await (const _page of reader.iterate('source_observation', { page_size: 1 })) { /* repeat scan */ }
  assert.deepEqual((await reader.findByFetchId('fetch-1')).map(item => item.id), ['obs-1', 'obs-2']);

  await commitWorkspaceRecords(root, {
    puts: [{ type: 'source_observation', id: 'obs-3', fetch_id: 'fetch-1', value: 3 }],
    operation_id: 'd'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const refreshedReader = await createWorkspaceRecordReader(root, { cryptoImpl });
  assert.notEqual(refreshedReader, reader);
  for await (const _page of refreshedReader.iterate('source_observation', { page_size: 2 })) { /* build lookup */ }
  assert.deepEqual((await refreshedReader.findByFetchId('fetch-1')).map(item => item.id), ['obs-1', 'obs-2', 'obs-3']);
});

test('record reader resolves keyword observations without loading the whole record type into the caller', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  let summaryCalls = 0;
  root.summarizeSourceObservations = async operations => {
    summaryCalls += 1;
    return { records: operations.map(item => ({ id: item.record_id,
      keyword_id: item.record_id === 'obs-other' ? 'keyword-b' : 'keyword-a' })) };
  };
  await commitWorkspaceRecords(root, {
    puts: [
      { type: 'source_observation', id: 'obs-match', keyword_id: 'keyword-a', fetch_id: 'fetch-a' },
      { type: 'source_observation', id: 'obs-other', keyword_id: 'keyword-b', fetch_id: 'fetch-b' },
    ],
    operation_id: 'b'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const reader = await createWorkspaceRecordReader(root, { cryptoImpl });
  assert.deepEqual((await reader.findSourceObservationsByKeyword('keyword-a'))
    .map(item => item.id), ['obs-match']);
  assert.deepEqual(await reader.findSourceObservationsByKeyword('keyword-missing'), []);
  assert.equal(summaryCalls, 1);

  await commitWorkspaceRecords(root, {
    puts: [{ type: 'source_observation', id: 'obs-new', keyword_id: 'keyword-a' }],
    operation_id: 'c'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const refreshedReader = await createWorkspaceRecordReader(root, { cryptoImpl });
  assert.deepEqual((await refreshedReader.findSourceObservationsByKeyword('keyword-a'))
    .map(item => item.id), ['obs-match', 'obs-new']);
  assert.equal(summaryCalls, 2);
});

test('indexed record queries reuse the validated open state and reload it after a commit', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'one', value: 1 }],
    operation_id: 'e'.repeat(32), ...lockOptions, cryptoImpl,
  });
  await openWorkspace(root, { cryptoImpl });
  const generations = await root.getDirectoryHandle('generations');
  const originalGetFileHandle = generations.getFileHandle.bind(generations);
  let generationReads = 0;
  generations.getFileHandle = async (...args) => {
    generationReads += 1;
    return originalGetFileHandle(...args);
  };

  await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl });
  await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl });
  assert.equal(generationReads, 0);

  await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'two', value: 2 }],
    operation_id: 'f'.repeat(32), ...lockOptions, cryptoImpl,
  });
  generationReads = 0;
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).total, 2);
  assert.ok(generationReads > 0);
});

test('record updates keep a stable identity and deletes hide the committed record', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const first = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'stable-key', value: 'first' }],
    operation_id: '0'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const updatedCommit = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'stable-key', value: 'updated' }],
    operation_id: 'a'.repeat(32), ...lockOptions, cryptoImpl,
  });
  assert.notEqual(updatedCommit.generation_id, first.generation_id);
  const updated = await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl });
  assert.deepEqual(updated.items, [{ type: 'keyword', id: 'stable-key', value: 'updated' }]);
  assert.equal(updated.total, 1);

  await commitWorkspaceRecords(root, {
    deletes: [{ type: 'keyword', id: 'stable-key' }],
    operation_id: 'b'.repeat(32), ...lockOptions, cryptoImpl,
  });
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items, []);
});

test('same operation retry is idempotent and key reuse with different content is rejected', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const input = { puts: [{ type: 'keyword', id: 'k-1', value: 'first' }], operation_id: '2'.repeat(32), ...lockOptions, cryptoImpl };
  const first = await commitWorkspaceRecords(root, input);
  const retry = await commitWorkspaceRecords(root, input);
  assert.equal(retry.status, 'ALREADY_COMMITTED');
  assert.equal(retry.generation_id, first.generation_id);
  await assert.rejects(
    commitWorkspaceRecords(root, { ...input, puts: [{ type: 'keyword', id: 'k-1', value: 'changed' }] }),
    error => error instanceof WorkspaceError && error.code === 'IDEMPOTENCY_KEY_REUSED',
  );
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items.length, 1);
});

test('batch rejects duplicate and conflicting identities before publishing a generation', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'same' }, { type: 'keyword', id: 'same' }],
    operation_id: '3'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'DUPLICATE_RECORD_IDENTITY');
  assert.equal((await openWorkspace(root, { cryptoImpl })).generation_id, null);
});

test('workspace rejects credential-like fields instead of serializing secrets', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'config', id: 'unsafe', provider: { refresh_token: 'never-store-this' } }],
    operation_id: '8'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'CREDENTIAL_FIELD_FORBIDDEN');
  assert.equal((await openWorkspace(root, { cryptoImpl })).generation_id, null);
});

test('invalid later record rejects the whole batch before creating record files', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [
      { type: 'keyword', id: 'valid-first', value: 'would have become an orphan' },
      { type: 'config', id: 'invalid-second', provider: { refresh_token: 'never-store-this' } },
    ],
    operation_id: 'f'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'CREDENTIAL_FIELD_FORBIDDEN');
  const records = await root.getDirectoryHandle('records');
  assert.deepEqual([...records.entriesMap.keys()], []);
  const opened = await openWorkspace(root, { cryptoImpl });
  assert.equal(opened.generation_id, null);
  assert.deepEqual(opened.recovery.uncommitted_generations, []);
});

test('record and batch byte limits reject before writing records', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const recordLimit = 1024 * 1024;
  const oversizedBase = { type: 'keyword', id: 'oversized', value: '' };
  const baseBytes = new TextEncoder().encode(JSON.stringify(oversizedBase)).byteLength;
  const oversized = { ...oversizedBase, value: 'x'.repeat(recordLimit - baseBytes + 1) };
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [oversized], operation_id: 'c'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'RECORD_TOO_LARGE');
  assert.deepEqual([...root.entriesMap.get('records').entriesMap.keys()], []);

  const exactRecord = (id) => {
    const record = { type: 'keyword', id, value: '' };
    const emptyBytes = new TextEncoder().encode(JSON.stringify(record)).byteLength;
    record.value = 'x'.repeat(recordLimit - emptyBytes);
    return record;
  };
  const atLimit = exactRecord('at-limit');
  assert.equal(new TextEncoder().encode(JSON.stringify(atLimit)).byteLength, recordLimit);
  const accepted = await commitWorkspaceRecords(root, {
    puts: [atLimit], operation_id: 'd'.repeat(32), ...lockOptions, cryptoImpl,
  });
  assert.equal(accepted.readback_verified, true);

  const separateRoot = new MemoryDirectory();
  await createWorkspace(separateRoot, { cryptoImpl, ...lockOptions });
  const oversizedBatch = Array.from({ length: 9 }, (_, index) => exactRecord(`batch-${index}`));
  await assert.rejects(commitWorkspaceRecords(separateRoot, {
    puts: oversizedBatch, operation_id: 'e'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'COMMIT_BATCH_TOO_LARGE');
  assert.deepEqual([...separateRoot.entriesMap.get('records').entriesMap.keys()], []);
  assert.equal((await openWorkspace(separateRoot, { cryptoImpl })).generation_id, null);
});

test('operation-count limit rejects before writing records', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await assert.rejects(commitWorkspaceRecords(root, {
    deletes: Array.from({ length: 1001 }, (_, index) => ({ type: 'keyword', id: `delete-${index}` })),
    operation_id: 'f'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'COMMIT_BATCH_TOO_LARGE');
  assert.deepEqual([...root.entriesMap.get('records').entriesMap.keys()], []);
  assert.equal((await openWorkspace(root, { cryptoImpl })).generation_id, null);
});

test('workspace lock request failure does not mutate state and a later commit succeeds', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const failingLockManager = { request: async () => { throw new Error('simulated lock denial'); } };
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'blocked' }], operation_id: '1'.repeat(32),
    lockManager: failingLockManager, cryptoImpl,
  }), /simulated lock denial/);
  assert.deepEqual([...root.entriesMap.get('records').entriesMap.keys()], []);
  assert.equal((await openWorkspace(root, { cryptoImpl })).generation_id, null);

  const committed = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'after-lock-failure' }], operation_id: '2'.repeat(32),
    ...lockOptions, cryptoImpl,
  });
  assert.equal(committed.readback_verified, true);
});

test('workspace rejects invalid dates and non-JSON numeric values', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'observation', id: 'bad-date', date: '2026-99-99' }],
    operation_id: 'd'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'RECORD_DATE_INVALID');
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'observation', id: 'bad-value', value: Number.NaN }],
    operation_id: 'e'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'RECORD_NUMBER_INVALID');
  assert.equal((await openWorkspace(root, { cryptoImpl })).generation_id, null);
});

test('pagination is deterministic and delete is represented by a new generation', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await commitWorkspaceRecords(root, {
    puts: ['a', 'b', 'c'].map(id => ({ type: 'keyword', id, value: id })),
    operation_id: '4'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const first = await queryWorkspaceRecords(root, { type: 'keyword', limit: 2, cryptoImpl });
  assert.deepEqual(first.items.map(item => item.id), ['a', 'b']);
  assert.equal(first.next_after_id, 'b');
  await commitWorkspaceRecords(root, {
    deletes: [{ type: 'keyword', id: 'b' }], operation_id: '5'.repeat(32), ...lockOptions, cryptoImpl,
  });
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items.map(item => item.id), ['a', 'c']);
});

test('checksum damage is reported, preserves files, and blocks later writes', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const committed = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'safe', value: 'preserved' }],
    operation_id: '6'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const commits = await root.getDirectoryHandle('commits');
  const marker = await commits.getFileHandle(`${committed.generation_id}.json`);
  marker.value = '{"generation_id":"' + committed.generation_id + '","manifest_sha256":"' + '0'.repeat(64) + '"}';
  const opened = await openWorkspace(root, { cryptoImpl });
  assert.equal(opened.recovery.invalid_generations[0].code, 'GENERATION_CHECKSUM_MISMATCH');
  assert.ok(root.entriesMap.has('records'));
  await assert.rejects(queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl }), error => error.code === 'WORKSPACE_RECOVERY_REQUIRED');
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'new' }], operation_id: '7'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'WORKSPACE_RECOVERY_REQUIRED');
  assert.ok(await commits.getFileHandle(`${committed.generation_id}.json`));
});

test('a corrupt parent opens in recovery mode and blocks business reads and writes', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const first = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'first', value: 'preserve' }],
    operation_id: '8'.repeat(32), ...lockOptions, cryptoImpl,
  });
  await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'second', value: 'preserve' }],
    operation_id: '9'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const generations = await root.getDirectoryHandle('generations');
  const firstManifest = await generations.getFileHandle(`${first.generation_id}.json`);
  firstManifest.value = '{"damaged":true}';

  const opened = await openWorkspace(root, { cryptoImpl });
  assert.equal(opened.generation_id, null);
  assert.equal(opened.recovery.invalid_generations[0].generation_id, first.generation_id);
  assert.equal(opened.recovery.integrity_error, 'GENERATION_PARENT_MISSING');
  await assert.rejects(queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl }),
    error => error.code === 'WORKSPACE_RECOVERY_REQUIRED');
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'third', value: 'blocked' }],
    operation_id: 'c'.repeat(32), ...lockOptions, cryptoImpl,
  }), error => error.code === 'WORKSPACE_RECOVERY_REQUIRED');
  assert.equal(firstManifest.value, '{"damaged":true}');
  assert.ok(await generations.getFileHandle(`${opened.recovery.invalid_generations[0].generation_id}.json`));
});

test('workspace index serves reads and rebuilds from committed history when damaged', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'one', value: 1 }, { type: 'keyword', id: 'two', value: 2 }],
    operation_id: 'd'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const indexes = await root.getDirectoryHandle('indexes');
  const indexFile = await indexes.getFileHandle('current.json');
  const savedIndex = JSON.parse(indexFile.value);
  assert.equal(savedIndex.schema, 'trendscout.index.v1');
  assert.equal(savedIndex.record_count, 2);
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).total, 2);

  indexFile.value = '{"corrupt":true}';
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items
    .map(item => item.id), ['one', 'two']);
  indexes.entriesMap.delete('current.json');
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items
    .map(item => item.id), ['one', 'two']);
  const missingIndexFile = await indexes.getFileHandle('current.json', { create: true });
  missingIndexFile.value = '{"missing-index-recreated-for-marker-check":true}';
  const commits = await root.getDirectoryHandle('commits');
  const markerFile = await commits.getFileHandle(`${savedIndex.generation_id}.json`);
  const marker = JSON.parse(markerFile.value);
  marker.index_sha256 = 'malformed-index-digest';
  markerFile.value = JSON.stringify(marker);
  assert.equal((await openWorkspace(root, { cryptoImpl })).recovery.invalid_generations.length, 0);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items
    .map(item => item.id), ['one', 'two']);
  await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'three', value: 3 }],
    operation_id: 'e'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const rebuiltIndex = JSON.parse(missingIndexFile.value);
  assert.equal(rebuiltIndex.record_count, 3);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items
    .map(item => item.id), ['one', 'three', 'two']);
});

test('interrupted commit leaves an uncommitted generation invisible and later commits recover safely', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, { cryptoImpl, ...lockOptions });
  const base = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'base', value: 'committed' }],
    operation_id: '7'.repeat(32), ...lockOptions, cryptoImpl,
  });
  const commits = await root.getDirectoryHandle('commits');
  const originalGetFileHandle = commits.getFileHandle.bind(commits);
  commits.getFileHandle = async (name, options) => {
    if (options?.create) throw Object.assign(new Error('simulated interrupted marker write'), { name: 'NotAllowedError' });
    return originalGetFileHandle(name, options);
  };
  await assert.rejects(commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'interrupted', value: 'not visible' }],
    operation_id: 'a'.repeat(32), ...lockOptions, cryptoImpl,
  }));
  commits.getFileHandle = originalGetFileHandle;
  const opened = await openWorkspace(root, { cryptoImpl });
  assert.equal(opened.generation_id, base.generation_id);
  assert.equal(opened.recovery.uncommitted_generations.length, 1);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items
    .map(item => item.id), ['base']);
  const committed = await commitWorkspaceRecords(root, {
    puts: [{ type: 'keyword', id: 'after-recovery', value: 'committed' }],
    operation_id: 'b'.repeat(32), ...lockOptions, cryptoImpl,
  });
  assert.equal(committed.readback_verified, true);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items
    .map(item => item.id), ['after-recovery', 'base']);
});
