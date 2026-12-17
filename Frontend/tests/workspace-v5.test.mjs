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
  observations.push({
    type: 'observation', id: 'other-source-same-keyword',
    source_id: 'wikimedia_pageviews_top_per_country', metric: 'pageviews',
    unit: 'approx_pageviews_upper_bound', date: '2026-11-29', geography: 'US',
    keyword: 'term', value: 900,
  }, {
    type: 'observation', id: 'other-metric-peer', source_id: 'google_trends_top_terms',
    metric: 'search_volume', unit: 'searches_per_month', date: '2026-11-29',
    geography: 'US', keyword: 'peer-volume', value: 9000,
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
    assert.equal(saved.items[0].data_mode, 'UNKNOWN');
    assert.equal(saved.items[0].input_observation_ids.length, 8);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('workspace v5 streams a large source workspace and admits a bounded DMA cohort', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, options);
  await commitWorkspaceRecords(root, { puts: [{ type: 'keyword', id: 'keyword-target',
    keyword: 'term', source_id: 'google_trends_top_terms', data_mode: 'LIVE' }],
  operation_id: 'a'.repeat(32), ...options });

  const bulkRecords = Array.from({ length: 5001 }, (_, index) => ({
    type: 'source_observation', id: `irrelevant-${index}`, source_id: 'wikimedia_pageviews_top_per_country',
    keyword_id: 'keyword-target', data_mode: 'SYNTHETIC', geography: 'US',
    observation_date: '2026-11-29', collected_at: '2026-11-30T00:00:00.000Z',
    metric: 'views_ceil', unit: 'approx_pageviews_upper_bound', value: index,
  }));
  const v5Rows = Array.from({ length: 10_550 }, (_, index) => ({
    type: 'observation', id: `peer-${index}`, source_id: 'google_trends_top_terms',
    metric: 'relative_search_interest', unit: 'index_0_100', date: '2026-11-29',
    geography: `DMA:${index}`, keyword: `peer ${index}`, value: index % 100, data_mode: 'LIVE',
  }));
  v5Rows.push(...Array.from({ length: 8 }, (_, index) => ({
    type: 'observation', id: `target-${index}`, source_id: 'google_trends_top_terms',
    metric: 'relative_search_interest', unit: 'index_0_100',
    date: new Date(Date.parse('2026-11-29T00:00:00.000Z') - (7 * (7 - index) * 86400000))
      .toISOString().slice(0, 10),
    geography: 'DMA:602', keyword: 'term', value: 10 + index, data_mode: 'LIVE',
  })));
  const rows = [...bulkRecords, ...v5Rows];
  for (let offset = 0, batch = 0; offset < rows.length; offset += 1000, batch += 1) {
    await commitWorkspaceRecords(root, {
      puts: rows.slice(offset, offset + 1000), operation_id: String(batch + 1).padStart(32, '0'), ...options,
    });
  }

  const originalFetch = globalThis.fetch;
  let submitted;
  globalThis.fetch = async (_url, request) => {
    submitted = JSON.parse(request.body);
    return new Response(JSON.stringify({ status: 'COMPLETED', algorithm_id: 'source-trend-state',
      algorithm_version: '5', storage: 'NONE', result: { status: 'COMPLETED', state: 'INSUFFICIENT_DATA',
        algorithm_version: '5' } }), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const result = await replayWorkspaceV5(root, {
      keyword: 'term', source_id: 'google_trends_top_terms',
      metric: 'relative_search_interest', unit: 'index_0_100',
      analysis_date: '2026-11-29', top_list_censored: true,
    }, options);
    assert.equal(submitted.observations.length, 8);
    assert.equal(submitted.cohort_observations.length, 10_551);
    assert.equal(result.record.data_mode, 'LIVE');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('workspace v5 adapts Fetch source observations to the unchanged source metric profiles', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, options);
  const dates = ['2026-10-11', '2026-10-18', '2026-10-25', '2026-11-01', '2026-11-08', '2026-11-15', '2026-11-22', '2026-11-29'];
  const keywords = [
    { type: 'keyword', id: 'kw-google', keyword: 'term', source_id: 'google_trends_bulk' },
    { type: 'keyword', id: 'kw-wiki', keyword: 'page', source_id: 'wikimedia_pageviews_top_per_country' },
  ];
  const observations = dates.flatMap((date, index) => [
    { type: 'source_observation', id: `google-${index}`, source_id: 'google_trends_bulk',
      provider_metric_source: 'google_trends_top_terms', keyword_id: 'kw-google', fetch_id: 'fetch-google',
      metric: 'relative_search_interest', unit: 'index_0_100', observation_date: date,
      geography: 'US', value: index + 10 },
    { type: 'source_observation', id: `wiki-${index}`, source_id: 'wikimedia_pageviews_top_per_country',
      keyword_id: 'kw-wiki', fetch_id: 'fetch-wiki', metric: 'views_ceil', unit: 'approx_pageviews_upper_bound',
      observation_date: date, geography: 'US', value: index + 100 },
  ]);
  const snapshots = [
    { type: 'source_snapshot', id: 'snapshot-google', fetch_id: 'fetch-google', data_mode: 'LIVE' },
    { type: 'source_snapshot', id: 'snapshot-wiki', fetch_id: 'fetch-wiki', data_mode: 'SYNTHETIC' },
  ];
  await commitWorkspaceRecords(root, { puts: [...keywords, ...observations, ...snapshots], operation_id: '8'.repeat(32), ...options });
  const originalFetch = globalThis.fetch;
  const submitted = [];
  globalThis.fetch = async (_url, request) => {
    submitted.push(JSON.parse(request.body));
    return new Response(JSON.stringify({ status: 'COMPLETED', algorithm_id: 'source-trend-state',
      algorithm_version: '5', storage: 'NONE', result: { status: 'COMPLETED', state: 'RISING' } }),
    { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    await replayWorkspaceV5(root, { keyword: 'TERM', source_id: 'google_trends_top_terms',
      metric: 'relative_search_interest', unit: 'index_0_100', analysis_date: '2026-11-29' }, options);
    await replayWorkspaceV5(root, { keyword: 'page', source_id: 'wikimedia_pageviews_top_per_country',
      metric: 'pageviews', unit: 'approx_pageviews_upper_bound', analysis_date: '2026-11-29' }, options);
    assert.equal(submitted.length, 2);
    assert.equal(submitted[0].observations.length, 8);
    assert.equal(submitted[0].observations[0].source_id, 'google_trends_top_terms');
    assert.equal(submitted[1].observations.length, 8);
    assert.equal(submitted[1].observations[0].metric, 'pageviews');
    assert.equal(submitted[1].observations[0].source_id, 'wikimedia_pageviews_top_per_country');
    const results = await queryWorkspaceRecords(root, { type: 'algorithm_result', cryptoImpl });
    assert.deepEqual(results.items.map(item => item.data_mode).sort(), ['LIVE', 'SYNTHETIC']);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('workspace v5 turns repeated official YouTube Top imports into dated input observations', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root, options);
  const dates = ['2026-10-11', '2026-10-18', '2026-10-25', '2026-11-01', '2026-11-08', '2026-11-15', '2026-11-22', '2026-11-29'];
  const queries = dates.map((date, index) => ({ type: 'youtube_query', id: `youtube-${index}`,
    source_id: 'google_trends_youtube_search', keyword: 'video topic', geography: 'US',
    observation_date: date, top: { relative_search_interest: index * 10 } }));
  await commitWorkspaceRecords(root, { puts: queries, operation_id: '7'.repeat(32), ...options });
  const originalFetch = globalThis.fetch;
  let submitted;
  globalThis.fetch = async (_url, request) => {
    submitted = JSON.parse(request.body);
    return new Response(JSON.stringify({ status: 'COMPLETED', algorithm_id: 'source-trend-state',
      algorithm_version: '5', storage: 'NONE', result: { status: 'COMPLETED', state: 'RISING' } }),
    { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    await replayWorkspaceV5(root, { keyword: 'VIDEO TOPIC', source_id: 'google_trends_youtube_search',
      metric: 'relative_search_interest', unit: 'index_0_100', analysis_date: '2026-11-29' }, options);
    assert.equal(submitted.observations.length, 8);
    assert.equal(submitted.observations[0].metric, 'relative_search_interest');
    assert.ok(submitted.observations.every(item => item.geography === 'US'));
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('workspace v5 can replay the same scope again without an idempotency conflict or duplicate result', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root, options);
  const dates = ['2026-10-11', '2026-10-18', '2026-10-25', '2026-11-01',
    '2026-11-08', '2026-11-15', '2026-11-22', '2026-11-29'];
  await commitWorkspaceRecords(root, { puts: dates.map((date, index) => ({
    type: 'observation', id: `repeat-${index}`, source_id: 'google_trends_top_terms',
    metric: 'relative_search_interest', unit: 'index_0_100', date, geography: 'US',
    keyword: 'repeat topic', value: index * 10,
  })), operation_id: '6'.repeat(32), ...options });
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({ status: 'COMPLETED',
    algorithm_id: 'source-trend-state', algorithm_version: '5', storage: 'NONE',
    result: { status: 'COMPLETED', state: 'RISING' } }),
  { status: 200, headers: { 'content-type': 'application/json' } });
  let timestamp = 0;
  const now = () => new Date(`2026-12-14T01:00:${String(timestamp++).padStart(2, '0')}.000Z`);
  const scope = { keyword: 'repeat topic', source_id: 'google_trends_top_terms',
    metric: 'relative_search_interest', unit: 'index_0_100', analysis_date: '2026-11-29' };
  try {
    await replayWorkspaceV5(root, scope, { ...options, now });
    await replayWorkspaceV5(root, scope, { ...options, now });
  } finally {
    globalThis.fetch = originalFetch;
  }

  const saved = await queryWorkspaceRecords(root, { type: 'algorithm_result', cryptoImpl });
  assert.equal(saved.total, 1);
  assert.equal(saved.items[0].completed_at, '2026-12-14T01:00:02.000Z');
});

test('workspace v5 rejects a different algorithm or persistence boundary before saving', async () => {
  for (const response of [
    { algorithm_id: 'other-algorithm', algorithm_version: '5', storage: 'NONE' },
    { algorithm_id: 'source-trend-state', algorithm_version: '5', storage: 'DATABASE' },
  ]) {
    const root = new MemoryDirectory(); await createWorkspace(root, options);
    await commitWorkspaceRecords(root, { puts: [{ type: 'observation', id: 'single-input',
      source_id: 'google_trends_top_terms', metric: 'relative_search_interest', unit: 'index_0_100',
      date: '2026-12-14', geography: 'US', keyword: 'term', value: 25 }],
    operation_id: 'a'.repeat(32), ...options });
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => new Response(JSON.stringify({ status: 'COMPLETED', ...response,
      result: { status: 'COMPLETED', state: 'RISING' } }),
    { status: 200, headers: { 'content-type': 'application/json' } });
    try {
      await assert.rejects(replayWorkspaceV5(root, { keyword: 'term',
        source_id: 'google_trends_top_terms', metric: 'relative_search_interest',
        unit: 'index_0_100', analysis_date: '2026-12-14' }, options),
      error => error.code === 'WORKSPACE_V5_OUTPUT_INVALID');
    } finally {
      globalThis.fetch = originalFetch;
    }
    assert.equal((await queryWorkspaceRecords(root, { type: 'algorithm_result', cryptoImpl })).total, 0);
  }
});
