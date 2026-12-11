import assert from 'node:assert/strict';
import { webcrypto } from 'node:crypto';
import test from 'node:test';
import { commitWorkspaceRecords, createWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import { replayWorkspaceV5 } from '../public/modules/workspace-v5.js';

class MemoryFile {
  constructor() { this.kind = 'file'; this.value = ''; }
  async getFile() { return { text: async () => this.value }; }
  async createWritable() { let next = ''; return { write: async value => { next += value; }, close: async () => { this.value = next; }, abort: async () => {} }; }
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

test('workspace v5 replay sends bounded scoped rows to stateless compute and persists verified output', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, options);
  const dates = ['2026-10-11', '2026-10-18', '2026-10-25', '2026-11-01', '2026-11-08', '2026-11-15', '2026-11-22', '2026-11-29'];
  const observations = dates.map((date, index) => ({
    type: 'observation', id: `o-${index}`, source_id: 'google_trends_top_terms',
    metric: 'relative_search_interest', unit: 'index_0_100', date, geography: 'US',
    keyword: 'term', value: index < 4 ? 10 : 15, local_note: 'not sent to API',
  }));
  observations.push({
    type: 'observation', id: 'peer', source_id: 'google_trends_top_terms',
    metric: 'relative_search_interest', unit: 'index_0_100', date: '2026-11-29',
    geography: 'US', keyword: 'peer', value: 12,
  });
  await commitWorkspaceRecords(root, { puts: observations, operation_id: '9'.repeat(32), ...options });

  const originalFetch = globalThis.fetch;
  let submitted;
  globalThis.fetch = async (_url, request) => {
    submitted = JSON.parse(request.body);
    return new Response(JSON.stringify({
      status: 'COMPLETED', algorithm_id: 'source-trend-state', algorithm_version: '5',
      storage: 'NONE', result: { status: 'COMPLETED', state: 'RISING', algorithm_version: '5' },
    }), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const result = await replayWorkspaceV5(root, {
      keyword: 'TERM', source_id: 'google_trends_top_terms',
      metric: 'relative_search_interest', unit: 'index_0_100',
      analysis_date: '2026-11-29', top_list_censored: true,
    }, options);
    assert.equal(submitted.observations.length, 8);
    assert.equal(submitted.cohort_observations.length, 2);
    assert.equal(Object.hasOwn(submitted.observations[0], 'local_note'), false);
    assert.equal(result.computation.result.state, 'RISING');
    assert.equal(result.persisted.readback_verified, true);
    const saved = await queryWorkspaceRecords(root, { type: 'algorithm_result', cryptoImpl });
    assert.equal(saved.items.length, 1);
    assert.equal(saved.items[0].algorithm_version, '5');
    assert.equal(saved.items[0].result.state, 'RISING');
    assert.equal(saved.items[0].input_observation_ids.length, 8);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
