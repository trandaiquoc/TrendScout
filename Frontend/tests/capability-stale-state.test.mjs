import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { localizedStatus, sourceCapabilityDisplay, workspaceSourceFetch } from '../public/modules/capabilities.js';
import { en } from '../public/modules/i18n/en.js';
import { vi } from '../public/modules/i18n/vi.js';

test('stale capabilities stay in last-known groups and never appear current or green', () => {
  for (const enabled of [true, false]) {
    const state = sourceCapabilityDisplay(enabled, true);
    assert.match(state.groupKey, /^sources\.last-known-/);
    assert.match(state.statusKey, /^sources\.status-last-known-/);
    assert.match(state.badgeKey, /^source\.last-known-/);
    assert.equal(state.active, false);
  }
});

test('fresh capability states keep current ready and unavailable labels', () => {
  assert.deepEqual(sourceCapabilityDisplay(true, false), {
    groupKey: 'sources.ready',
    statusKey: 'sources.status-ready',
    badgeKey: 'source.enabled',
    active: true,
  });
  assert.deepEqual(sourceCapabilityDisplay(false, false), {
    groupKey: 'sources.locked',
    statusKey: 'sources.status-locked',
    badgeKey: 'source.disabled',
    active: false,
  });
});

test('saved provider outcomes use localized fetch status labels', () => {
  assert.equal(localizedStatus('SUCCESS', key => en[key] ?? key), 'Success');
  assert.equal(localizedStatus('SUCCESS', key => vi[key] ?? key), 'Thành công');
});

test('workspace source history supplies source-specific status and cache delivery', () => {
  const summary = { fetch_runs: [
    {
      completed_at: '2026-12-16T01:57:24.846Z', data_mode: 'LIVE',
      source_manifest: [{
        source_id: 'google_trends_bulk', status: 'SUCCESS', record_count: 50,
        coverage: { provider_request_count: 3, providers: { google_bigquery: {
          status: 'SUCCESS', query_rows_received: 13100, bytes_processed: 10485760,
          cache_hit: true, refresh_date: '2026-12-14', observation_week: '2026-12-13',
        }, google_trends_rss: { status: 'NOT_REQUESTED', provider_request_count: 0 } } },
      }],
    },
    {
      completed_at: '2026-12-15T08:49:20.275Z', data_mode: 'LIVE',
      source_manifest: [{
        source_id: 'wikimedia_pageviews_top_per_country', status: 'SUCCESS', record_count: 1000,
        coverage: { provider_request_count: 0, cache_freshness: 'CACHED',
          cache_delivery_at: '2026-12-15T08:48:24.256Z' },
      }],
    },
  ] };

  assert.deepEqual(workspaceSourceFetch(summary, 'google_trends_bulk'), {
    status: 'SUCCESS', record_count: 50, fetched_at: '2026-12-16T01:57:24.846Z',
    delivery_state: 'FRESH', data_mode: 'LIVE', google_coverage: {
      refresh_date: '2026-12-14', observation_week: '2026-12-13',
      query_rows_received: 13100, bytes_processed: 10485760, cache_hit: true,
      rss_status: 'NOT_REQUESTED', rss_provider_data_at: null,
      rss_provider_request_count: 0, delivery_state: 'FRESH',
    },
  });
  assert.deepEqual(workspaceSourceFetch(summary, 'wikimedia_pageviews_top_per_country'), {
    status: 'SUCCESS', record_count: 1000, fetched_at: '2026-12-15T08:48:24.256Z',
    delivery_state: 'CACHED', data_mode: 'LIVE',
  });
  assert.equal(workspaceSourceFetch(summary, 'google_trends_youtube_search'), null);
});

test('source cards, Fetch outcomes, and Algorithms use provider logo assets', async () => {
  const [capabilities, app] = await Promise.all([
    readFile(new URL('../public/modules/capabilities.js', import.meta.url), 'utf8'),
    readFile(new URL('../public/app.js', import.meta.url), 'utf8'),
  ]);

  assert.match(capabilities, /createSourceMark\(descriptor\.source_id\)/);
  assert.doesNotMatch(capabilities, /showExistingLogo:\s*false/);
  assert.match(app, /row\.append\(createSourceMark\(sourceId\), name, details\)/);
  assert.match(app, /const glyph = createSourceMark\(entry\.source_id\)/);
});

test('stale source status copy is present in Vietnamese and English', () => {
  const required = [
    'sources.last-known-ready', 'sources.last-known-locked', 'sources.last-known-state',
    'sources.status-last-known-ready', 'sources.status-last-known-locked',
    'source.last-known-enabled', 'source.last-known-disabled',
    'source.sidebar-last-known-summary', 'metric.active-sources-last-known',
  ];
  for (const catalog of [en, vi]) {
    for (const key of required) assert.equal(typeof catalog[key], 'string', `${key} translation exists`);
  }
  assert.equal(typeof en['source.google-bq-cache-hit'], 'string');
  assert.equal(typeof vi['source.google-bq-cache-hit'], 'string');
  assert.equal(typeof en['source.status.not_requested'], 'string');
  assert.equal(typeof vi['source.status.not_requested'], 'string');
  assert.equal(typeof en['fetch.source-status.SUCCESS'], 'string');
  assert.equal(typeof vi['fetch.source-status.SUCCESS'], 'string');
});
