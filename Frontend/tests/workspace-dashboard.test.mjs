import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { commitWorkspaceRecords, createWorkspace } from '../public/modules/workspace-storage.js';
import { summarizeWorkspace } from '../public/modules/workspace-dashboard.js';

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

test('workspace dashboard summarizes saved records without treating source metrics as interchangeable', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  await commitWorkspaceRecords(root, {
    operation_id: webcrypto.randomUUID().replaceAll('-', ''),
    puts: [
      { type: 'keyword', id: 'kw-a', keyword: 'ceramic travel mug', source_id: 'google_trends_youtube_search',
        evidence: { top: { relative_search_interest: 82 }, rising: { growth: 'Breakout' } } },
      { type: 'keyword', id: 'kw-b', keyword: 'camping lantern', source_id: 'wikimedia_pageviews_top_per_country',
        classification_status: 'CLASSIFIED' },
      { type: 'youtube_import', id: 'import-a', query_count: 1 },
      { type: 'algorithm_result', id: 'v5-a', algorithm_id: 'source-trend-state',
        result: { status: 'COMPLETED', state: 'RISING' } },
      { type: 'collection', id: 'collection-a', name: 'Outdoor' },
      { type: 'collection_membership', id: 'member-a', collection_id: 'collection-a', keyword_id: 'kw-b' },
      { type: 'product_idea', id: 'idea-a', display: { product_name: 'Portable camp lantern' } },
      { type: 'report', id: 'report-a', status: 'SAVED' },
      { type: 'ai_job', id: 'job-a', task: 'recommendations', workspace_id: 'workspace-a', status: 'COMPLETED' },
      { type: 'ai_job', id: 'job-b', task: 'classification', workspace_id: 'workspace-a', status: 'COMPLETED' },
      { type: 'fetch_run', id: 'fetch-a', fetch_id: 'fetch-a', status: 'COMPLETED',
        run_at: '2026-12-03T00:00:00Z', received_record_count: 2,
        source_manifest: [{ source_id: 'wikimedia_pageviews_top_per_country', status: 'SUCCESS', record_count: 2 }] },
      { type: 'source_observation', id: 'obs-a', source_id: 'wikimedia_pageviews_top_per_country',
        keyword_id: 'kw-b', metric: 'views_ceil', unit: 'approx_pageviews_upper_bound', value: 0,
        geography: 'US', observation_date: '2026-12-02', collected_at: '2026-12-03T02:00:00+02:00', data_mode: 'LIVE' },
      { type: 'source_observation', id: 'obs-b', source_id: 'wikimedia_pageviews_top_per_country',
        keyword_id: 'kw-b', metric: 'views_ceil', unit: 'approx_pageviews_upper_bound', value: null,
        geography: 'US', observation_date: '2026-12-02', collected_at: '2026-12-03T00:30:00Z', data_mode: 'LIVE' },
    ],
  });

  const summary = await summarizeWorkspace(root);
  assert.equal(summary.keyword_count, 2);
  assert.equal(summary.youtube_import_count, 1);
  assert.equal(summary.algorithm_result_count, 1);
  assert.equal(summary.collection_count, 1);
  assert.equal(summary.membership_count, 1);
  assert.equal(summary.product_idea_count, 1);
  assert.equal(summary.report_count, 2);
  assert.equal(summary.recommendation_job_count, 1);
  assert.equal(summary.classification_job_count, 1);
  assert.equal(summary.fetch_run_count, 1);
  assert.equal(summary.latest_fetch.fetch_id, 'fetch-a');
  assert.equal(summary.source_observation_count, 2);
  assert.deepEqual(summary.source_observation_counts, [{
    source_id: 'wikimedia_pageviews_top_per_country', records: 2,
    latest_observation_date: '2026-12-02', latest_collected_at: '2026-12-03T00:30:00Z',
    data_modes: ['LIVE'],
  }]);
  assert.deepEqual(summary.source_counts, [
    { source_id: 'google_trends_youtube_search', records: 1 },
    { source_id: 'wikimedia_pageviews_top_per_country', records: 1 },
  ]);
  assert.deepEqual(summary.keyword_totals, { unique: 2, classified: 1, ambiguous: 0, unknown: 0, unclassified: 1 });
  assert.deepEqual(summary.metric_profiles.map(({ source_id, metric, unit, observations, observed_values,
    unavailable_values, keyword_count, geography_count, data_modes }) => ({ source_id, metric, unit, observations,
    observed_values, unavailable_values, keyword_count, geography_count, data_modes })), [{
    source_id: 'wikimedia_pageviews_top_per_country', metric: 'views_ceil',
    unit: 'approx_pageviews_upper_bound', observations: 2, observed_values: 1,
    unavailable_values: 1, keyword_count: 1, geography_count: 1, data_modes: ['LIVE'],
  }]);
  assert.deepEqual(summary.observations_over_time, [{ source: 'wikimedia_pageviews_top_per_country',
    metric: 'views_ceil', unit: 'approx_pageviews_upper_bound',
    observation_date: '2026-12-02', observed: 1, unavailable: 1 }]);
  assert.deepEqual(summary.algorithm_distribution, [{ algorithm_id: 'source-trend-state', status: 'COMPLETED', count: 1 }]);
  assert.deepEqual(summary.multi_source_coverage.sources, [{ source: 'wikimedia_pageviews_top_per_country',
    keywords: 1, first_seen: '2026-12-02', last_seen: '2026-12-02' }]);
  assert.equal(summary.source_operations[0].source_manifest[0].record_count, 2);
  assert.equal(summary.keywords[0].evidence.top.relative_search_interest, 82);
  assert.equal(summary.keywords[0].evidence.rising.growth, 'Breakout');
});

test('workspace observation history keeps different metrics and units in separate rows', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  await commitWorkspaceRecords(root, {
    operation_id: webcrypto.randomUUID().replaceAll('-', ''),
    puts: [
      { type: 'source_observation', id: 'views-a', source_id: 'source-a', keyword_id: 'keyword-a',
        metric: 'page_views', unit: 'views', value: 0, observation_date: '2026-12-14' },
      { type: 'source_observation', id: 'interest-a', source_id: 'source-a', keyword_id: 'keyword-a',
        metric: 'relative_interest', unit: 'index', value: null, observation_date: '2026-12-14' },
    ],
  });

  const summary = await summarizeWorkspace(root);
  assert.deepEqual(summary.observations_over_time, [
    { source: 'source-a', metric: 'page_views', unit: 'views', observation_date: '2026-12-14', observed: 1, unavailable: 0 },
    { source: 'source-a', metric: 'relative_interest', unit: 'index', observation_date: '2026-12-14', observed: 0, unavailable: 1 },
  ]);
});

test('workspace dashboard includes source observations beyond the former 5000-record scan limit', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  const total = 5001;
  for (let start = 0; start < total; start += 900) {
    const end = Math.min(total, start + 900);
    const puts = Array.from({ length: end - start }, (_, offset) => ({
      type: 'source_observation', id: `observation-${String(start + offset).padStart(5, '0')}`,
      source_id: 'fixture-source', keyword_id: `keyword-${start + offset}`,
      metric: 'relative_interest', unit: 'index', value: 0,
      observation_date: '2026-12-15', data_mode: 'SYNTHETIC',
    }));
    await commitWorkspaceRecords(root, {
      operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts,
    });
  }

  const summary = await summarizeWorkspace(root);
  assert.equal(summary.source_observation_count, total);
  assert.equal(summary.source_observation_counts[0].records, total);
  assert.equal(summary.metric_profiles[0].observations, total);
  assert.equal(summary.metric_profiles[0].observed_values, total);
  assert.equal(summary.multi_source_coverage.sources[0].keywords, total);
});
