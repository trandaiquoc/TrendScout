import assert from 'node:assert/strict';
import { webcrypto } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { commitWorkspaceRecords, createWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import { exportWorkspaceRecords, importWorkspaceRecords, parseWorkspaceImport } from '../public/modules/workspace-transfer.js';
import { en } from '../public/modules/i18n/en.js';
import { vi } from '../public/modules/i18n/vi.js';

class MemoryFile {
  constructor() { this.kind = 'file'; this.value = ''; }
  async getFile() { return { text: async () => this.value }; }
  async createWritable() {
    let next = '';
    return { write: async value => { next += value; }, close: async () => { this.value = next; }, abort: async () => {} };
  }
}
class MemoryDirectory {
  constructor() { this.kind = 'directory'; this.entriesMap = new Map(); }
  async getDirectoryHandle(name, { create = false } = {}) {
    let value = this.entriesMap.get(name);
    if (!value && create) { value = new MemoryDirectory(); this.entriesMap.set(name, value); }
    if (!(value instanceof MemoryDirectory)) throw Object.assign(new Error('Missing directory'), { name: 'NotFoundError' });
    return value;
  }
  async getFileHandle(name, { create = false } = {}) {
    let value = this.entriesMap.get(name);
    if (!value && create) { value = new MemoryFile(); this.entriesMap.set(name, value); }
    if (!(value instanceof MemoryFile)) throw Object.assign(new Error('Missing file'), { name: 'NotFoundError' });
    return value;
  }
  async *entries() { yield* this.entriesMap.entries(); }
}

const cryptoImpl = { subtle: webcrypto.subtle, randomUUID: () => webcrypto.randomUUID() };
const lockManager = { request: (_name, _options, callback) => callback() };
const options = { cryptoImpl, lockManager };
const makeFile = (name, text) => ({ name, size: new TextEncoder().encode(text).byteLength, arrayBuffer: async () => new TextEncoder().encode(text).buffer });
const makeBinaryFile = (name, bytes) => ({ name, size: bytes.byteLength, arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) });

test('transfer validation errors have specific Vietnamese and English UI messages', async () => {
  const source = await readFile(new URL('../public/modules/workspace-transfer.js', import.meta.url), 'utf8');
  const codes = [...source.matchAll(/new WorkspaceError\('([A-Z0-9_]+)'/g)].map((match) => match[1]);
  for (const code of [...new Set([...codes, 'RECORD_TOO_LARGE', 'CREDENTIAL_FIELD_FORBIDDEN'])]) {
    const key = `workspace.error.${code}`;
    assert.ok(vi[key], `Missing Vietnamese message for ${code}`);
    assert.ok(en[key], `Missing English message for ${code}`);
  }
  assert.match(vi['workspace.error.IMPORT_ZIP_FILE_CHECKSUM_MISMATCH'], /SHA-256/);
  assert.match(en['workspace.error.IMPORT_ZIP_FILE_CHECKSUM_MISMATCH'], /SHA-256/);
});

test('JSONL export and import are exact and repeat imports do not duplicate records', async () => {
  const source = new MemoryDirectory();
  await createWorkspace(source, options);
  const record = { type: 'observation', id: 'obs-1', source_id: 'wikimedia_pageviews_top_per_country', keyword: 'term', value: 0, date: '2026-12-11' };
  await commitWorkspaceRecords(source, { puts: [record], operation_id: 'a'.repeat(32), ...options });
  const exported = await exportWorkspaceRecords(source, { format: 'JSONL', cryptoImpl });
  const parsed = await parseWorkspaceImport(makeFile(`backup.${exported.extension}`, exported.text), { cryptoImpl });
  const target = new MemoryDirectory();
  await createWorkspace(target, options);
  const imported = await importWorkspaceRecords(target, parsed, options);
  assert.equal(imported.imported_count, 1);
  assert.equal(imported.readback_verified, true);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'observation', cryptoImpl })).items, [record]);
  const repeated = await importWorkspaceRecords(target, parsed, options);
  assert.equal(repeated.status, 'ALREADY_PRESENT');
  assert.equal(repeated.imported_count, 0);
});

test('CSV roundtrip retains quoted strings, numbers, zero, and omitted values', async () => {
  const source = new MemoryDirectory();
  await createWorkspace(source, options);
  const record = { type: 'keyword', id: 'k-1', keyword: 'quoted, "term"\nnext line', value: 0 };
  await commitWorkspaceRecords(source, { puts: [record], operation_id: 'b'.repeat(32), ...options });
  const exported = await exportWorkspaceRecords(source, { format: 'CSV', cryptoImpl });
  const parsed = await parseWorkspaceImport(makeFile('backup.csv', exported.text), { cryptoImpl });
  const target = new MemoryDirectory();
  await createWorkspace(target, options);
  await importWorkspaceRecords(target, parsed, options);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'keyword', cryptoImpl })).items, [record]);
});

test('import conflicts reject before changing the existing record', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, options);
  const record = { type: 'keyword', id: 'k-1', value: 1 };
  await commitWorkspaceRecords(root, { puts: [record], operation_id: 'c'.repeat(32), ...options });
  const text = JSON.stringify([{ ...record, value: 2 }]);
  const parsed = await parseWorkspaceImport(makeFile('collision.json', text), { cryptoImpl });
  await assert.rejects(importWorkspaceRecords(root, parsed, options), error => error.code === 'IMPORT_IDENTITY_COLLISION');
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword', cryptoImpl })).items, [record]);
});

test('duplicate identities with different contents and malformed CSV are rejected', async () => {
  const conflicting = JSON.stringify([
    { type: 'keyword', id: 'same', value: 1 },
    { type: 'keyword', id: 'same', value: 2 },
  ]);
  await assert.rejects(parseWorkspaceImport(makeFile('conflict.json', conflicting), { cryptoImpl }), error => error.code === 'IMPORT_DUPLICATE_CONFLICT');
  await assert.rejects(parseWorkspaceImport(makeFile('broken.csv', 'field:type,field:id\nkeyword,k1\n'), { cryptoImpl }), error => error.code === 'IMPORT_CSV_VALUE_INVALID');
  await assert.rejects(parseWorkspaceImport(makeFile('broken-quote.csv', 'field:type,field:id\n"keyword"tail,"k1"\n'), { cryptoImpl }), error => error.code === 'IMPORT_CSV_INVALID');
});

test('ZIP backup restores records into a new workspace and repeat restore stays idempotent', async () => {
  const source = new MemoryDirectory();
  await createWorkspace(source, options);
  const records = [
    { type: 'observation', id: 'obs-a', source_id: 'wikimedia_pageviews_top_per_country', keyword: 'alpha', value: 0, date: '2026-12-11' },
    { type: 'collection', id: 'collection-a', name: 'Home goods', member_ids: ['obs-a'] },
  ];
  await commitWorkspaceRecords(source, { puts: records, operation_id: 'f'.repeat(32), ...options });
  const backup = await exportWorkspaceRecords(source, { format: 'ZIP', cryptoImpl });
  assert.equal(backup.extension, 'zip');
  const parsed = await parseWorkspaceImport(makeBinaryFile('trendscout.zip', backup.bytes), { cryptoImpl });
  assert.equal(parsed.records.length, 2);
  const target = new MemoryDirectory();
  await createWorkspace(target, options);
  const restored = await importWorkspaceRecords(target, parsed, options);
  assert.equal(restored.status, 'IMPORTED');
  assert.equal(restored.imported_count, 2);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'observation', cryptoImpl })).items, [records[0]]);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'collection', cryptoImpl })).items, [records[1]]);
  assert.equal((await importWorkspaceRecords(target, parsed, options)).status, 'ALREADY_PRESENT');
});

test('Collection ZIP includes its relationship closure and repeat import preserves unrelated records', async () => {
  const source = new MemoryDirectory();
  await createWorkspace(source, options);
  const selected = [
    { type: 'collection', id: 'collection-selected', name: 'Selected' },
    { type: 'collection_membership', id: 'membership-selected', collection_id: 'collection-selected', keyword_id: 'keyword-selected' },
    { type: 'keyword', id: 'keyword-selected', source_id: 'synthetic', keyword: 'alpha', fetch_id: 'fetch-selected', source_snapshot_id: 'snapshot-selected' },
    { type: 'source_observation', id: 'source-observation-selected', keyword_id: 'keyword-selected', fetch_id: 'fetch-selected', source_snapshot_id: 'snapshot-selected' },
    { type: 'observation', id: 'observation-selected', source_id: 'synthetic', keyword: 'alpha', fetch_id: 'fetch-selected', source_snapshot_id: 'snapshot-selected' },
    { type: 'algorithm_result', id: 'algorithm-selected', data_source_id: 'synthetic', keyword: 'alpha', input_observation_ids: ['observation-selected'], cohort_observation_ids: ['observation-selected'] },
    { type: 'fetch_run', id: 'fetch-selected', fetch_id: 'fetch-selected', source_snapshot_ids: ['snapshot-selected'] },
    { type: 'source_snapshot', id: 'snapshot-selected', fetch_id: 'fetch-selected' },
    { type: 'collection_top_hot', id: 'top-hot-selected', collection_id: 'collection-selected' },
  ];
  const unrelated = [
    { type: 'collection', id: 'collection-other', name: 'Other' },
    { type: 'keyword', id: 'keyword-other', source_id: 'synthetic', keyword: 'unrelated' },
  ];
  await commitWorkspaceRecords(source, { puts: [...selected, ...unrelated], operation_id: '2'.repeat(32), ...options });
  const backup = await exportWorkspaceRecords(source, { format: 'ZIP', collectionId: 'collection-selected', cryptoImpl });
  const parsed = await parseWorkspaceImport(makeBinaryFile('selected-collection.zip', backup.bytes), { cryptoImpl });
  assert.deepEqual(new Set(parsed.records.map(record => record.id)), new Set(selected.map(record => record.id)));

  const target = new MemoryDirectory();
  await createWorkspace(target, options);
  const preserved = { type: 'keyword', id: 'target-only', source_id: 'target', keyword: 'keep-me' };
  await commitWorkspaceRecords(target, { puts: [preserved], operation_id: '3'.repeat(32), ...options });
  const imported = await importWorkspaceRecords(target, parsed, options);
  assert.equal(imported.status, 'IMPORTED');
  assert.equal(imported.readback_verified, true);
  const repeated = await importWorkspaceRecords(target, parsed, options);
  assert.equal(repeated.status, 'ALREADY_PRESENT');
  assert.equal(repeated.imported_count, 0);
  assert.equal(repeated.unchanged_count, selected.length);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'keyword', cryptoImpl })).items.sort((a, b) => a.id.localeCompare(b.id)),
    [selected[2], preserved].sort((a, b) => a.id.localeCompare(b.id)));
  assert.equal((await queryWorkspaceRecords(target, { type: 'collection_membership', cryptoImpl })).total, 1);
  assert.equal((await queryWorkspaceRecords(target, { type: 'algorithm_result', cryptoImpl })).total, 1);
});

test('partial import resumes after a later chunk fails without reusing an earlier operation ID', async () => {
  const target = new MemoryDirectory();
  await createWorkspace(target, options);
  const records = Array.from({ length: 501 }, (_, index) => ({
    type: 'keyword', id: `resume-${String(index).padStart(3, '0')}`, value: index,
  }));
  const parsed = await parseWorkspaceImport(makeFile('large.json', JSON.stringify(records)), { cryptoImpl });
  const commits = await target.getDirectoryHandle('commits');
  const originalGetFileHandle = commits.getFileHandle.bind(commits);
  let createCount = 0;
  commits.getFileHandle = async (name, options_) => {
    if (options_?.create && ++createCount === 2) {
      throw Object.assign(new Error('simulated interruption in chunk two'), { name: 'NotAllowedError' });
    }
    return originalGetFileHandle(name, options_);
  };
  await assert.rejects(importWorkspaceRecords(target, parsed, options), error => {
    assert.equal(error.import_report.status, 'PARTIAL_FAILURE');
    assert.equal(error.import_report.imported_count, 500);
    assert.equal(error.import_report.failed_chunk, 1);
    return true;
  });
  commits.getFileHandle = originalGetFileHandle;

  const resumed = await importWorkspaceRecords(target, parsed, options);
  assert.equal(resumed.status, 'IMPORTED');
  assert.equal(resumed.imported_count, 1);
  const page = await queryWorkspaceRecords(target, { type: 'keyword', limit: 1000, cryptoImpl });
  assert.equal(page.total, 501);
  assert.equal(page.items[500].id, 'resume-500');
});

test('ZIP rejects traversal paths and content with a bad CRC', async () => {
  const source = new MemoryDirectory();
  await createWorkspace(source, options);
  await commitWorkspaceRecords(source, {
    puts: [{ type: 'keyword', id: 'zip-k', keyword: 'safe-term' }], operation_id: '1'.repeat(32), ...options,
  });
  const backup = await exportWorkspaceRecords(source, { format: 'ZIP', cryptoImpl });
  const traversal = backup.bytes.slice();
  const path = new TextEncoder().encode('records/keyword.jsonl');
  let changed = 0;
  for (let offset = 0; offset <= traversal.length - path.length; offset += 1) {
    if (path.every((byte, index) => traversal[offset + index] === byte)) {
      traversal[offset + 'records'.length] = '\\'.charCodeAt(0);
      changed += 1;
    }
  }
  assert.equal(changed, 3);
  await assert.rejects(parseWorkspaceImport(makeBinaryFile('traversal.zip', traversal), { cryptoImpl }), error => error.code === 'IMPORT_ZIP_PATH_INVALID');

  const corrupted = backup.bytes.slice();
  const marker = new TextEncoder().encode('safe-term');
  let modified = false;
  for (let offset = 0; offset <= corrupted.length - marker.length; offset += 1) {
    if (marker.every((byte, index) => corrupted[offset + index] === byte)) {
      corrupted[offset] = 'X'.charCodeAt(0); modified = true; break;
    }
  }
  assert.equal(modified, true);
  await assert.rejects(parseWorkspaceImport(makeBinaryFile('corrupt.zip', corrupted), { cryptoImpl }), error => error.code === 'IMPORT_ZIP_CHECKSUM_MISMATCH');
});

test('workspace credentials or unknown manifest fields cannot enter a ZIP backup', async () => {
  const source = new MemoryDirectory();
  await createWorkspace(source, options);
  const manifest = await source.getFileHandle('workspace.json');
  const writable = await manifest.createWritable();
  await writable.write(JSON.stringify({
    schema: 'trendscout.workspace.v1',
    workspace_id: 'a'.repeat(32),
    name: 'Local workspace',
    created_at: '2026-12-11T00:00:00.000Z',
    app_version: '1',
    api_key: 'must-not-be-exported',
  }));
  await writable.close();
  await assert.rejects(exportWorkspaceRecords(source, { format: 'ZIP', cryptoImpl }),
    error => error.code === 'WORKSPACE_MANIFEST_INVALID');
});
