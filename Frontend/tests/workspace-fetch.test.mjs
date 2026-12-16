import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { createWorkspace, queryWorkspaceRecords, WorkspaceError } from '../public/modules/workspace-storage.js';
import { readWorkspaceRunDetail } from '../public/modules/workspace-run-history.js';
import { fetchSourcesIntoWorkspace, persistWorkspaceFetchResult,
  resumeWorkspaceFetchIntoWorkspace } from '../public/modules/workspace-fetch.js';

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

function syntheticFetchResult() {
  return {
    status: 'PARTIAL', data_mode: 'SYNTHETIC', terminal: true,
    completed_at: '2026-12-11T00:00:00Z',
    sources: [
      {
        source_id: 'google_trends_bulk', status: 'SUCCESS', data_mode: 'SYNTHETIC',
        quality_flags: ['RSS_LIMITED_COVERAGE'],
        record_count: 1, provider_request_count: 1,
        coverage: { providers: { google_trends_rss: { status: 'SUCCESS' } } },
        records: [{
          canonical_keyword: 'Reusable bags', canonical_keyword_identity: 'reuse-bags-hash',
          fetched_at: '2026-12-11T00:00:00Z', refresh_date: '2026-12-10',
          observation_week: '2026-12-07', provider_ids: ['google_trends_public_bigquery', 'google_trends_rss'],
          google_trends_datasets: {
            google_trends_top_terms: {
              latest_observation_week: '2026-12-07',
              historical_weekly_scores: [{ week: '2026-12-07', mean_relative_interest: 48.5 }],
              current_dma_observations: [{ dma_id: '501', score: 52, rank: 3, percent_gain: 24 }],
            },
          },
          trend_clusters: [{ trend_cluster_id: 'rss-1', rss_published_at: '2026-12-10T12:00:00Z',
            search_volume_display: '5K+', source_item_url: 'https://trends.google.com/trending/explore?geo=US' }],
        }],
      },
      {
        source_id: 'wikimedia_pageviews_top_per_country', status: 'SUCCESS', data_mode: 'SYNTHETIC',
        record_count: 1, provider_request_count: 1,
        coverage: { source_coverage: 'TOP_PER_COUNTRY_DAILY_LIST' },
        records: [{ canonical_keyword: 'Reusable Bags', observation_date: '2026-12-09',
          fetched_at: '2026-12-11T00:00:00Z', article_display: 'Reusable Bags',
          article_original: 'Reusable_Bags', project: 'en.wikipedia', views_ceil: 1234,
          provider_rank: 2, source_url: 'https://en.wikipedia.org/wiki/Reusable_Bags',
          quality_flags: ['TOP_LIST_ONLY', 'VIEWS_APPROXIMATE'] }],
      },
    ],
  };
}

test('workspace Fetch persists separate Google Trends and Wikimedia evidence from SYNTHETIC fixture', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const result = await persistWorkspaceFetchResult(root, syntheticFetchResult(), 'f'.repeat(32), '2026-12-11T00:00:00Z');

  assert.equal(result.data_mode, 'SYNTHETIC');
  assert.equal(result.stored_record_count, 2);
  const runs = await queryWorkspaceRecords(root, { type: 'fetch_run' });
  assert.equal(runs.total, 1);
  assert.equal(runs.items[0].status, 'PARTIAL');
  assert.equal(runs.items[0].received_record_count, 2);
  assert.equal(runs.items[0].retained_keyword_count, 2);
  assert.deepEqual(runs.items[0].quality_flags, ['RSS_LIMITED_COVERAGE']);
  assert.deepEqual(runs.items[0].sources, [
    'google_trends_bulk', 'wikimedia_pageviews_top_per_country',
  ]);
  const observations = (await queryWorkspaceRecords(root, { type: 'source_observation' })).items;
  assert.ok(observations.some(item => item.metric === 'relative_search_interest'
    && item.unit === 'index_0_100' && item.value === 48.5));
  assert.ok(observations.some(item => item.metric === 'relative_search_interest'
    && item.geography === 'DMA:501' && item.increase_percentage === 24));
  assert.ok(observations.some(item => item.metric === 'approx_traffic_bucket'
    && item.value === null && item.provider_display_value === '5K+'));
  assert.ok(observations.some(item => item.metric === 'views_ceil'
    && item.unit === 'approx_pageviews_upper_bound' && item.value === 1234));
  const detail = await readWorkspaceRunDetail(root, 'f'.repeat(32));
  assert.deepEqual(detail.source_snapshots.map(item => item.source_id).sort(), [
    'google_trends_bulk', 'wikimedia_pageviews_top_per_country',
  ]);
  assert.equal(detail.source_observations.length, observations.length);
  assert.deepEqual(detail.source_manifest[0].quality_flags, ['RSS_LIMITED_COVERAGE']);
  assert.deepEqual(detail.source_snapshots.find(item => item.source_id === 'google_trends_bulk').quality_flags,
    ['RSS_LIMITED_COVERAGE']);
});

test('invalid and missing provider observation dates stay unavailable without aborting Fetch persistence', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const result = {
    status: 'COMPLETED', data_mode: 'SYNTHETIC', terminal: true,
    sources: [{
      source_id: 'google_trends_bulk', status: 'SUCCESS', data_mode: 'SYNTHETIC', record_count: 1,
      records: [{
        canonical_keyword: 'term with partial dates', canonical_keyword_identity: 'partial-dates',
        google_trends_datasets: {
          google_trends_top_terms: {
            historical_weekly_scores: [{ week: '2026-99-99', mean_relative_interest: 25 }],
            current_dma_observations: [{ dma_id: '501', score: 30 }],
          },
        },
        trend_clusters: [{ trend_cluster_id: 'rss-no-date', rss_published_at: 'not-a-provider-date' }],
      }],
    }],
  };

  const persisted = await persistWorkspaceFetchResult(root, result, '9'.repeat(32), '2026-12-14T00:00:00Z');
  assert.equal(persisted.status, 'COMPLETED');
  const observations = (await queryWorkspaceRecords(root, { type: 'source_observation' })).items;
  assert.equal(observations.length, 3);
  assert.ok(observations.every(item => item.observation_date === null));
  assert.ok(observations.some(item => item.quality_flags.includes('INVALID_PROVIDER_OBSERVATION_DATE')));
  assert.ok(observations.some(item => item.quality_flags.includes('OBSERVATION_DATE_UNAVAILABLE')));
});

test('invalid terminal source evidence is rejected before creating a PROCESSING receipt', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const result = {
    status: 'COMPLETED', data_mode: 'SYNTHETIC', terminal: true,
    sources: [{ source_id: 'wikimedia_pageviews_top_per_country', status: 'SUCCESS',
      records: [{ canonical_keyword: 'unsafe record', observation_date: '2026-12-14',
        views_ceil: 10, provider_record: { access_token: 'must-not-enter-workspace' } }] }],
  };
  await assert.rejects(persistWorkspaceFetchResult(root, result, '8'.repeat(32), '2026-12-14T00:00:00Z'),
    error => error.code === 'CREDENTIAL_FIELD_FORBIDDEN');
  assert.equal((await queryWorkspaceRecords(root, { type: 'fetch_run' })).total, 0);
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword' })).total, 0);
  assert.equal((await queryWorkspaceRecords(root, { type: 'source_snapshot' })).total, 0);
});

test('workspace Fetch chunks large terminal responses under the workspace operation count limit', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const records = Array.from({ length: 1001 }, (_, index) => ({
    canonical_keyword: `term-${index}`, article_display: `Term ${index}`,
    observation_date: '2026-12-14', views_ceil: index,
  }));
  await persistWorkspaceFetchResult(root, {
    status: 'COMPLETED', data_mode: 'SYNTHETIC', terminal: true,
    sources: [{ source_id: 'wikimedia_pageviews_top_per_country', status: 'SUCCESS',
      record_count: records.length, records }],
  }, '7'.repeat(32), '2026-12-14T00:00:00Z');
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword', limit: 1000 })).total, 1001);
  assert.equal((await queryWorkspaceRecords(root, { type: 'source_observation', limit: 1000 })).total, 1001);
});

test('Wikimedia repeats across projects retain separate observations under one keyword', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const persisted = await persistWorkspaceFetchResult(root, {
    status: 'COMPLETED', data_mode: 'SYNTHETIC', terminal: true,
    sources: [{ source_id: 'wikimedia_pageviews_top_per_country', status: 'SUCCESS',
      record_count: 2, records: [
        { canonical_keyword: 'Main Page', canonical_keyword_identity: 'main-page',
          observation_date: '2026-12-14', article_display: 'Main Page', article_original: 'Main_Page',
          project: 'en.wikipedia', views_ceil: 100, provider_rank: 1 },
        { canonical_keyword: 'Main Page', canonical_keyword_identity: 'main-page',
          observation_date: '2026-12-14', article_display: 'Main Page', article_original: 'Main_Page',
          project: 'commons.wikimedia', views_ceil: 40, provider_rank: 2 },
      ] }],
  }, '6'.repeat(32), '2026-12-14T00:00:00Z');

  const keywords = await queryWorkspaceRecords(root, { type: 'keyword' });
  const observations = await queryWorkspaceRecords(root, { type: 'source_observation' });
  assert.equal(persisted.stored_record_count, 1);
  assert.equal(keywords.total, 1);
  assert.equal(observations.total, 2);
  assert.equal(new Set(observations.items.map(item => item.id)).size, 2);
  assert.deepEqual(observations.items.map(item => item.project).sort(), [
    'commons.wikimedia', 'en.wikipedia',
  ]);
  const detail = await readWorkspaceRunDetail(root, '6'.repeat(32));
  assert.equal(detail.source_observations.length, 2);
  assert.equal(detail.received_record_count, 2);
  assert.equal(detail.retained_keyword_count, 1);
});

test('workspace resumes a persisted processing Fetch job and commits its terminal result', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const fetchId = 'b'.repeat(32);
  const pending = {
    type: 'fetch_run', id: fetchId, fetch_id: fetchId, run_type: 'FETCH',
    status: 'PROCESSING', outcome_status: 'PROCESSING', data_mode: 'SYNTHETIC',
    sources: ['google_trends_bulk'], started_at: '2026-12-11T00:00:00Z', run_at: '2026-12-11T00:00:00Z',
  };
  const { commitWorkspaceRecords } = await import('../public/modules/workspace-storage.js');
  await commitWorkspaceRecords(root, { puts: [pending], operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  const fixture = syntheticFetchResult();
  const terminal = { ...fixture, sources: [fixture.sources[0]] };
  // Simulate an interrupted browser after records were committed but before final run state.
  await persistWorkspaceFetchResult(root, terminal, fetchId, pending.started_at);
  await commitWorkspaceRecords(root, {
    puts: [{ ...pending, status: 'PROCESSING', outcome_status: 'PROCESSING' }],
    operation_id: webcrypto.randomUUID().replaceAll('-', ''),
  });
  const requests = [];
  const result = await resumeWorkspaceFetchIntoWorkspace(root, fetchId, {
    request: async (path, options) => { requests.push({ path, options }); return terminal; },
    sleep: async () => assert.fail('terminal Fetch must not wait'),
  });
  const run = (await queryWorkspaceRecords(root, { type: 'fetch_run' })).items[0];
  assert.equal(requests[0].path, `/api/v1/local-workspace/fetches/${fetchId}`);
  assert.equal(run.status, 'PARTIAL');
  assert.equal(result.fetch_id, fetchId);
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword' })).total, 1);
});

test('workspace resumes an admitted queued Fetch by polling its existing fetch ID', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const fetchId = '5'.repeat(32);
  const pending = {
    type: 'fetch_run', id: fetchId, fetch_id: fetchId, idempotency_key: '4'.repeat(32),
    run_type: 'FETCH', status: 'QUEUED', outcome_status: 'QUEUED', data_mode: 'LIVE',
    sources: ['google_trends_bulk'], started_at: '2026-12-14T00:00:00Z',
    run_at: '2026-12-14T00:00:00Z',
  };
  const { commitWorkspaceRecords } = await import('../public/modules/workspace-storage.js');
  await commitWorkspaceRecords(root, {
    puts: [pending], operation_id: webcrypto.randomUUID().replaceAll('-', ''),
  });
  const requests = [];
  const result = await resumeWorkspaceFetchIntoWorkspace(root, fetchId, {
    request: async (path, options) => {
      requests.push({ path, method: options?.method || 'GET' });
      return { ...syntheticFetchResult(), fetch_id: fetchId };
    },
    sleep: async () => assert.fail('terminal Fetch must not wait'),
  });

  assert.deepEqual(requests, [{
    path: `/api/v1/local-workspace/fetches/${fetchId}`, method: 'GET',
  }]);
  assert.equal(result.fetch_id, fetchId);
  const runs = (await queryWorkspaceRecords(root, { type: 'fetch_run' })).items;
  assert.equal(runs.length, 1);
  assert.equal(runs[0].status, 'PARTIAL');
  assert.equal(runs[0].fetch_id, fetchId);
});

test('workspace Fetch checkpoints its idempotency key before submit and resumes after a lost response', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  let savedKey;
  await assert.rejects(fetchSourcesIntoWorkspace(root, {
    providerScope: 'BIGQUERY_ONLY',
    request: async (path, options) => {
      assert.equal(path, '/api/v1/local-workspace/fetches');
      savedKey = options.body.idempotency_key;
      assert.equal(options.body.provider_scope, 'BIGQUERY_ONLY');
      throw new Error('simulated lost response after admission');
    },
  }), /simulated lost response/);
  assert.match(savedKey, /^[a-f0-9]{32}$/);
  const pending = (await queryWorkspaceRecords(root, { type: 'fetch_run' })).items[0];
  assert.equal(pending.status, 'SUBMITTING');
  assert.equal(pending.idempotency_key, savedKey);
  assert.equal(pending.provider_scope, 'BIGQUERY_ONLY');

  const fetchId = 'a'.repeat(32);
  const requests = [];
  const resumed = await resumeWorkspaceFetchIntoWorkspace(root, savedKey, {
    request: async (path, options) => {
      requests.push({ path, options });
      if (options?.method === 'POST') return {
        fetch_id: fetchId, status: 'QUEUED', data_mode: 'LIVE', sources: ['google_trends_bulk'],
      };
      return { fetch_id: fetchId, status: 'COMPLETED', terminal: true,
        data_mode: 'SYNTHETIC', sources: [] };
    },
    sleep: async () => assert.fail('terminal Fetch must not wait'),
  });
  assert.equal(requests[0].path, '/api/v1/local-workspace/fetches');
  assert.equal(requests[0].options.body.idempotency_key, savedKey);
  assert.equal(requests[0].options.body.provider_scope, 'BIGQUERY_ONLY');
  assert.equal(resumed.fetch_id, fetchId);
  const runs = (await queryWorkspaceRecords(root, { type: 'fetch_run' })).items;
  assert.equal(runs.length, 1);
  assert.equal(runs[0].id, fetchId);
  assert.equal(runs[0].status, 'COMPLETED');
});

test('BigQuery-only Fetch snapshot records the actual provider scope', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  await persistWorkspaceFetchResult(root, {
    status: 'COMPLETED', data_mode: 'LIVE', provider_scope: 'BIGQUERY_ONLY',
    sources: [{ source_id: 'google_trends_bulk', status: 'SUCCESS', data_mode: 'LIVE',
      record_count: 0, provider_request_count: 1,
      coverage: { provider_scope: 'BIGQUERY_ONLY', providers: {
        google_bigquery: { status: 'SUCCESS', refresh_date: '2026-12-15',
          observation_week: '2026-12-06', provider_request_count: 1 },
        google_trends_rss: { status: 'NOT_REQUESTED', provider_request_count: 0 },
      } }, records: [] }],
  }, 'b'.repeat(32), '2026-12-15T00:00:00Z');
  const run = (await queryWorkspaceRecords(root, { type: 'fetch_run' })).items[0];
  const snapshot = (await queryWorkspaceRecords(root, { type: 'source_snapshot' })).items[0];
  assert.equal(run.provider_scope, 'BIGQUERY_ONLY');
  assert.equal(snapshot.provider_id, 'google_trends_public_bigquery');
  assert.equal(snapshot.coverage.provider_scope, 'BIGQUERY_ONLY');
});

test('workspace Fetch preserves source failure status without inventing records', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const result = {
    status: 'FAILED', data_mode: 'SYNTHETIC', terminal: true,
    sources: [{ source_id: 'google_trends_bulk', status: 'FAILED', data_mode: 'SYNTHETIC',
      error_code: 'FIXTURE_FAILURE', record_count: 0, records: [], coverage: {} }],
  };
  await persistWorkspaceFetchResult(root, result, 'e'.repeat(32), '2026-12-11T00:00:00Z');
  const run = (await queryWorkspaceRecords(root, { type: 'fetch_run' })).items[0];
  const snapshots = await queryWorkspaceRecords(root, { type: 'source_snapshot' });
  assert.equal(run.status, 'FAILED');
  assert.deepEqual(run.sources, ['google_trends_bulk']);
  assert.equal(run.source_manifest[0].error_code, 'FIXTURE_FAILURE');
  assert.equal(snapshots.items[0].fetch_status, 'FAILED');
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword' })).total, 0);
});

test('workspace Fetch keeps provider-received counts separate from retained keyword records', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const result = {
    status: 'PARTIAL', data_mode: 'SYNTHETIC', terminal: true,
    sources: [{ source_id: 'wikimedia_pageviews_top_per_country', status: 'PARTIAL',
      record_count: 2, records: [
        { canonical_keyword: 'valid keyword', observation_date: '2026-12-09', views_ceil: 10 },
        { canonical_keyword: '   ', observation_date: '2026-12-09', views_ceil: 20 },
      ] }],
  };
  const persisted = await persistWorkspaceFetchResult(root, result, 'a'.repeat(32), '2026-12-11T00:00:00Z');
  const run = (await queryWorkspaceRecords(root, { type: 'fetch_run' })).items[0];
  assert.equal(persisted.stored_record_count, 1);
  assert.equal(run.received_record_count, 2);
  assert.equal(run.retained_keyword_count, 1);
  assert.equal((await queryWorkspaceRecords(root, { type: 'keyword' })).total, 1);
});

test('workspace Fetch rejects a missing response with a typed workspace error', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  await assert.rejects(
    persistWorkspaceFetchResult(root, null, 'd'.repeat(32), '2026-12-11T00:00:00Z'),
    error => error instanceof WorkspaceError && error.code === 'WORKSPACE_FETCH_RESPONSE_INVALID',
  );
  await assert.rejects(
    persistWorkspaceFetchResult(root, {
      status: 'COMPLETED', data_mode: 'SYNTHETIC', sources: [null],
    }, 'd'.repeat(32), '2026-12-11T00:00:00Z'),
    error => error instanceof WorkspaceError && error.code === 'WORKSPACE_FETCH_RESPONSE_INVALID',
  );
});

test('workspace Fetch rejects duplicate source IDs before writing a run or snapshot', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const result = syntheticFetchResult();
  result.sources[1].source_id = result.sources[0].source_id;

  await assert.rejects(
    persistWorkspaceFetchResult(root, result, 'c'.repeat(32), '2026-12-11T00:00:00Z'),
    error => error instanceof WorkspaceError && error.code === 'WORKSPACE_FETCH_RESPONSE_INVALID',
  );
  assert.equal((await queryWorkspaceRecords(root, { type: 'fetch_run' })).total, 0);
  assert.equal((await queryWorkspaceRecords(root, { type: 'source_snapshot' })).total, 0);
});
