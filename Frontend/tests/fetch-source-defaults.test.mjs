import assert from 'node:assert/strict';
import test from 'node:test';

import {
  cacheOnlySourceIds,
  canStartCacheOnly,
  canStartFetch,
  defaultFetchSourceIds,
  initialFetchDefaultSourceIds,
  sourceAvailableForOperation,
} from '../public/modules/capabilities.js';

const KEY = 'trendscout.fetch-default-sources.v1';
const caps = {
  sources: [
    { source_id: 'wikimedia_pageviews_top_per_country', enabled_for_current_operation: true },
    { source_id: 'google_web_serp', enabled_for_current_operation: true },
    { source_id: 'bing_web_serp', enabled_for_current_operation: false },
    { source_id: 'youtube_video_search', enabled_for_current_operation: true },
  ],
};

function withStorage(value, run) {
  const previous = globalThis.localStorage;
  const entries = new Map(value === null ? [] : [[KEY, value]]);
  globalThis.localStorage = {
    getItem: (key) => entries.get(key) ?? null,
    setItem: (key, item) => entries.set(key, item),
  };
  try { return run(); } finally { globalThis.localStorage = previous; }
}

test('no saved preference leaves server enabled-source defaults in control', () => {
  withStorage(null, () => assert.equal(defaultFetchSourceIds(caps), null));
});

test('Vercel Shared LIVE settings initially select all four approved sources', () => {
  const vercelCaps = {
    ...caps,
    sources: caps.sources.map((source) => ({ ...source, enabled_for_current_operation: true })),
    youtube_workflow: { approval_status: 'APPROVED_FOR_VERCEL_SHARED_RUNTIME' },
  };
  assert.deepEqual(initialFetchDefaultSourceIds(vercelCaps), [
    'wikimedia_pageviews_top_per_country',
    'google_web_serp',
    'bing_web_serp',
    'youtube_video_search',
  ]);
});

test('Vercel PostgreSQL approval includes YouTube in initial Fetch defaults', () => {
  const vercelCaps = {
    ...caps,
    sources: caps.sources.map((source) => ({ ...source, enabled_for_current_operation: true })),
    youtube_workflow: { approval_status: 'APPROVED_FOR_VERCEL_POSTGRES_RUNTIME' },
  };
  assert.deepEqual(initialFetchDefaultSourceIds(vercelCaps), [
    'wikimedia_pageviews_top_per_country',
    'google_web_serp',
    'bing_web_serp',
    'youtube_video_search',
  ]);
});

test('unapproved YouTube stays out of initial Fetch defaults', () => {
  assert.deepEqual(initialFetchDefaultSourceIds(caps), [
    'wikimedia_pageviews_top_per_country',
    'google_web_serp',
  ]);
});

test('saved defaults are restricted to sources the server currently enables', () => {
  withStorage(JSON.stringify(['bing_web_serp', 'google_web_serp']), () => {
    assert.deepEqual(defaultFetchSourceIds(caps), ['google_web_serp']);
  });
});

test('YouTube can be explicitly included in saved Fetch defaults', () => {
  const approvedCaps = {
    ...caps,
    youtube_workflow: { approval_status: 'APPROVED_FOR_VERCEL_POSTGRES_RUNTIME' },
  };
  withStorage(JSON.stringify(['youtube_video_search', 'google_web_serp']), () => {
    assert.deepEqual(defaultFetchSourceIds(approvedCaps), ['youtube_video_search', 'google_web_serp']);
  });
});

test('saved YouTube defaults are dropped when runtime approval is missing', () => {
  withStorage(JSON.stringify(['youtube_video_search', 'google_web_serp']), () => {
    assert.deepEqual(defaultFetchSourceIds(caps), ['google_web_serp']);
  });
});

test('blocked sources are excluded from the selectable Fetch list', () => {
  const blockedCaps = {
    ...caps,
    sources: caps.sources.map((source) => source.source_id === 'google_web_serp'
      ? { ...source, operational_readiness: 'BLOCKED' }
      : source),
  };
  assert.deepEqual(initialFetchDefaultSourceIds(blockedCaps), [
    'wikimedia_pageviews_top_per_country',
  ]);
});

test('Sources screen locks YouTube until approval and operational readiness are both true', () => {
  const youtube = caps.sources.find((source) => source.source_id === 'youtube_video_search');
  assert.equal(sourceAvailableForOperation(youtube, caps), false);

  const approved = {
    ...caps,
    youtube_workflow: { approval_status: 'APPROVED_FOR_LOCAL_RUNTIME' },
  };
  assert.equal(sourceAvailableForOperation(youtube, approved), true);

  const blocked = { ...youtube, operational_readiness: 'BLOCKED' };
  assert.equal(sourceAvailableForOperation(blocked, approved), false);
});

test('invalid saved data fails back to server defaults', () => {
  withStorage('{broken', () => assert.equal(defaultFetchSourceIds(caps), null));
});

test('quota-blocked Vercel LIVE can expose cache-only sources without enabling LIVE Fetch', () => {
  const quotaBlocked = {
    ...caps,
    environment_mode: 'vercel',
    read_only: false,
    data_mode: 'LIVE',
    vercel_shared_live: true,
    authentication_required: false,
    public_fetch_enabled: false,
    fetch_enabled: false,
    fetch_block_reason: 'QUOTA_UNKNOWN',
    cache_only_enabled: true,
    cache_only_source_ids: ['wikimedia_pageviews_top_per_country'],
  };
  assert.equal(canStartFetch(quotaBlocked), false);
  assert.equal(canStartCacheOnly(quotaBlocked), true);
  assert.deepEqual(cacheOnlySourceIds(quotaBlocked), ['wikimedia_pageviews_top_per_country']);
});

test('cache-only source options must belong to the server capability source catalog', () => {
  const malformed = {
    ...caps,
    environment_mode: 'vercel',
    read_only: false,
    data_mode: 'LIVE',
    vercel_shared_live: true,
    authentication_required: false,
    cache_only_enabled: true,
    cache_only_source_ids: ['unknown_provider', 'wikimedia_pageviews_top_per_country'],
  };
  assert.deepEqual(cacheOnlySourceIds(malformed), ['wikimedia_pageviews_top_per_country']);
});
