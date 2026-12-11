import assert from 'node:assert/strict';
import test from 'node:test';
import { createWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import { fetchWikimediaIntoWorkspace } from '../public/modules/workspace-fetch.js';

class MemoryFile {
  constructor() { this.kind = 'file'; this.value = ''; }
  async getFile() { return { text: async () => this.value }; }
  async createWritable() {
    let value = '';
    return { write: async chunk => { value += chunk; }, close: async () => { this.value = value; }, abort: async () => {} };
  }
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

test('workspace fetch saves synthetic fixture output with source metrics and readback', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const day = '2026-12-10';
  const fixture = {
    status: 'SUCCESS', data_mode: 'SYNTHETIC', storage: 'NONE',
    fetch_run: { type: 'fetch_run', id: 'f'.repeat(32), data_mode: 'SYNTHETIC', status: 'SUCCESS' },
    source_snapshot: { type: 'source_snapshot', id: `wikimedia-snapshot-${'f'.repeat(32)}`, data_mode: 'SYNTHETIC' },
    keywords: [{ type: 'keyword', id: 'wikimedia-term', keyword: 'Term', source_id: 'wikimedia_pageviews_top_per_country',
      observation_date: day, evidence: { metric: 'views_ceil', unit: 'approx_pageviews_upper_bound', value: 20 } }],
    source_observations: [{ type: 'source_observation', id: 'wikimedia-observation-term', keyword_id: 'wikimedia-term' }],
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, request) => {
    assert.equal(url, '/api/v1/stateless/sources/wikimedia/daily');
    assert.equal(JSON.parse(request.body).observation_date, day);
    return new Response(JSON.stringify(fixture), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const result = await fetchWikimediaIntoWorkspace(root, day);
    assert.equal(result.data_mode, 'SYNTHETIC');
    assert.equal(result.keyword_count, 1);
    assert.equal(result.committed.readback_verified, true);
    const saved = await queryWorkspaceRecords(root, { type: 'keyword' });
    assert.equal(saved.items[0].evidence.value, 20);
    assert.equal((await queryWorkspaceRecords(root, { type: 'fetch_run' })).items[0].data_mode, 'SYNTHETIC');
  } finally { globalThis.fetch = originalFetch; }
});

test('workspace fetch rejects malformed or inconsistent provider responses before committing', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({
    status: 'SUCCESS', data_mode: 'LIVE', storage: 'NONE',
    fetch_run: { type: 'fetch_run', id: 'a'.repeat(32), data_mode: 'SYNTHETIC' },
    source_snapshot: { type: 'source_snapshot', id: 'snapshot', data_mode: 'LIVE' },
    keywords: [], source_observations: [],
  }), { status: 200, headers: { 'content-type': 'application/json' } });
  try {
    await assert.rejects(fetchWikimediaIntoWorkspace(root, '2026-12-10'), error => error.code === 'WORKSPACE_FETCH_SCOPE_MISMATCH');
    assert.equal((await queryWorkspaceRecords(root, { type: 'fetch_run' })).total, 0);
  } finally { globalThis.fetch = originalFetch; }
});
