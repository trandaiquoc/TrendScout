import assert from 'node:assert/strict';
import { webcrypto } from 'node:crypto';
import test from 'node:test';
import { commitWorkspaceRecords, createWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import { continueWorkspaceV5Batch } from '../public/modules/workspace-v5-batch.js';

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

test('LIVE v5 batch reuses one scan, persists bounded outcomes together, and resumes idempotently', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root, options);
  const keywords = ['alpha', 'beta', 'short', 'unsupported'].map((keyword, index) => ({ type: 'keyword', id: `kw-${index}`,
    keyword, data_mode: 'LIVE', source_id: 'google_trends_bulk' }));
  const dates = Array.from({ length: 8 }, (_, index) => new Date(Date.UTC(2026, 0, 1 + index * 7)).toISOString().slice(0, 10));
  const observations = keywords.slice(0, 2).flatMap(keyword => dates.map((date, index) => ({ type: 'source_observation',
    id: `${keyword.id}-${index}`, source_id: 'google_trends_bulk', provider_metric_source: 'google_trends_top_terms',
    keyword_id: keyword.id, data_mode: 'LIVE', metric: 'relative_search_interest', unit: 'index_0_100',
    observation_date: date, geography: 'US', value: index * 10 })));
  observations.push(...keywords.slice(2, 3).flatMap(keyword => dates.slice(0, 2).map((date, index) => ({ type: 'source_observation',
    id: `${keyword.id}-${index}`, source_id: 'google_trends_bulk', provider_metric_source: 'google_trends_top_terms',
    keyword_id: keyword.id, data_mode: 'LIVE', metric: 'relative_search_interest', unit: 'index_0_100',
    observation_date: date, geography: 'US', value: index * 10 }))));
  await commitWorkspaceRecords(root, { puts: [...keywords, ...observations], operation_id: 'b'.repeat(32), ...options });
  const originalFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async (url, request) => {
    if (String(url).includes('product-eligibility/batch')) {
      const body = JSON.parse(request.body);
      return new Response(JSON.stringify({ status: 'COMPLETED', items: body.items.map(item => ({
        id: item.id, status: 'REVIEW_REQUIRED', reason_code: 'NO_DIRECT_TANGIBLE_PRODUCT_CLASSIFICATION',
        version: 'product-opportunity-v8', supporting_categories: [], opportunity_type: null,
      })) }), { status: 200, headers: { 'content-type': 'application/json' } });
    }
    calls += 1;
    const payload = JSON.parse(request.body);
    assert.equal(payload.observations.length, 8);
    return new Response(JSON.stringify({ status: 'COMPLETED', algorithm_id: 'source-trend-state',
      algorithm_version: '5', storage: 'NONE', result: { status: 'COMPLETED', state: 'RISING', algorithm_version: '5' } }),
    { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const first = await continueWorkspaceV5Batch(root, { ...options });
    assert.equal(first.scope, 4);
    assert.equal(first.processed, 4);
    assert.equal(first.pending, 0);
    assert.equal(calls, 2);
    assert.ok(first.generation_id);
    const second = await continueWorkspaceV5Batch(root, { ...options });
    assert.equal(second.batch_size, 0);
    assert.equal(calls, 2);
    const statuses = await queryWorkspaceRecords(root, { type: 'trend_analysis_status', cryptoImpl });
    const results = await queryWorkspaceRecords(root, { type: 'algorithm_result', cryptoImpl });
    assert.equal(statuses.total, 4);
    assert.equal(statuses.items.filter(row => row.reason_code === 'INSUFFICIENT_HISTORICAL_BASELINE').length, 1);
    assert.equal(statuses.items.filter(row => row.reason_code === 'NO_COMPATIBLE_METRIC_PROFILE').length, 1);
    assert.ok(statuses.items.every(row => row.schema_version === 4 && /^[a-f0-9]{64}$/.test(row.input_sha256)
      && row.geography_count !== undefined && row.cohort_size !== undefined && row.product_relevance === 'REVIEW_REQUIRED'));
    assert.equal(results.items.filter(row => row.algorithm_id === 'source-trend-state').length, 2);
  } finally { globalThis.fetch = originalFetch; }
});
