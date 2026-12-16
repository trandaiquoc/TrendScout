import assert from 'node:assert/strict';
import test from 'node:test';
import { commitWorkspaceRecords, createWorkspace } from '../public/modules/workspace-storage.js';
import { listWorkspaceRunHistory, readWorkspaceRunDetail } from '../public/modules/workspace-run-history.js';

class MemoryFile {
  constructor() { this.kind = 'file'; this.value = ''; }
  async getFile() { return { text: async () => this.value }; }
  async createWritable() { let next = ''; return { write: async value => { next += value; }, close: async () => { this.value = next; }, abort: async () => {} }; }
}
class MemoryDirectory {
  constructor() { this.kind = 'directory'; this.items = new Map(); }
  async getDirectoryHandle(name, { create = false } = {}) {
    let item = this.items.get(name);
    if (!item && create) { item = new MemoryDirectory(); this.items.set(name, item); }
    if (!(item instanceof MemoryDirectory)) throw Object.assign(new Error('missing directory'), { name: 'NotFoundError' });
    return item;
  }
  async getFileHandle(name, { create = false } = {}) {
    let item = this.items.get(name);
    if (!item && create) { item = new MemoryFile(); this.items.set(name, item); }
    if (!(item instanceof MemoryFile)) throw Object.assign(new Error('missing file'), { name: 'NotFoundError' });
    return item;
  }
  async *entries() { yield* this.items.entries(); }
}

test('workspace run history sorts, filters and paginates local Fetch receipts', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const runs = [
    { type: 'fetch_run', id: 'run-old', fetch_id: 'run-old', run_at: '2026-12-08T10:00:00Z', status: 'SUCCESS', sources: ['wikimedia_pageviews_top_per_country'] },
    { type: 'fetch_run', id: 'run-new', fetch_id: 'run-new', run_at: '2026-12-10T10:00:00Z', status: 'PARTIAL', sources: ['wikimedia_pageviews_top_per_country'] },
    { type: 'fetch_run', id: 'run-fail', fetch_id: 'run-fail', run_at: '2026-12-09T10:00:00Z', status: 'FAILED', sources: ['google_trends_bulk'] },
  ];
  await commitWorkspaceRecords(root, { puts: runs, operation_id: '1'.repeat(32) });
  const first = await listWorkspaceRunHistory(root, { limit: 2 });
  assert.deepEqual(first.items.map(run => run.id), ['run-new', 'run-fail']);
  assert.equal(first.next_offset, 2);
  assert.deepEqual((await listWorkspaceRunHistory(root, { query: 'google', status: 'FAILED' })).items.map(run => run.id), ['run-fail']);
  assert.deepEqual((await listWorkspaceRunHistory(root, { offset: first.next_offset })).items.map(run => run.id), ['run-old']);
});

test('workspace run detail resolves its snapshot and source-observation lineage', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const run = { type: 'fetch_run', id: 'run-1', fetch_id: 'run-1', source_snapshot_ids: ['snapshot-1'] };
  const snapshot = { type: 'source_snapshot', id: 'snapshot-1', metric: 'views_ceil', unit: 'approx_pageviews_upper_bound' };
  const observations = [
    { type: 'source_observation', id: 'observation-1', fetch_id: 'run-1', value: 0 },
    { type: 'source_observation', id: 'observation-2', fetch_id: 'other-run', value: 1 },
  ];
  await commitWorkspaceRecords(root, { puts: [run, snapshot, ...observations], operation_id: '2'.repeat(32) });
  const detail = await readWorkspaceRunDetail(root, 'run-1');
  assert.deepEqual(detail.source_snapshots, [snapshot]);
  assert.deepEqual(detail.source_observations, [observations[0]]);
  assert.equal(detail.source_observations_status, 'LOADED');
  await assert.rejects(readWorkspaceRunDetail(root, 'missing-run'), error => error.code === 'WORKSPACE_FETCH_RUN_NOT_FOUND');
});

test('workspace Run History bounds observation detail loading in large workspaces', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const records = [{ type: 'fetch_run', id: 'run-large', fetch_id: 'run-large' },
    ...Array.from({ length: 501 }, (_, index) => ({ type: 'source_observation', id: `observation-${index}`,
      fetch_id: 'run-large', value: index }))];
  await commitWorkspaceRecords(root, { puts: records, operation_id: '3'.repeat(32) });
  const detail = await readWorkspaceRunDetail(root, 'run-large');
  assert.deepEqual(detail.source_observations, []);
  assert.equal(detail.source_observations_status, 'OMITTED_WORKSPACE_LIMIT');
});

test('workspace Run History exposes a pre-admission Fetch checkpoint for recovery', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const run = { type: 'fetch_run', id: '3'.repeat(32), idempotency_key: '3'.repeat(32),
    run_type: 'FETCH', status: 'SUBMITTING', outcome_status: 'SUBMITTING',
    started_at: '2026-12-14T00:00:00Z', run_at: '2026-12-14T00:00:00Z', sources: [] };
  await commitWorkspaceRecords(root, { puts: [run], operation_id: '4'.repeat(32) });

  const history = await listWorkspaceRunHistory(root);
  assert.equal(history.items[0].status, 'SUBMITTING');
  assert.equal(history.items[0].idempotency_key, run.idempotency_key);
  const detail = await readWorkspaceRunDetail(root, run.id);
  assert.equal(detail.idempotency_key, run.idempotency_key);
});
