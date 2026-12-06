import assert from 'node:assert/strict';
import test from 'node:test';

import {
  cacheOnlySourceIds,
  canStartCacheOnly,
  canStartFetch,
  defaultFetchSourceIds,
  initialFetchDefaultSourceIds,
} from '../public/modules/capabilities.js';

const KEY = 'trendscout.fetch-default-sources.v1';
const caps = {
  sources: [
    { source_id: 'wikimedia_pageviews_top_per_country', enabled_for_current_operation: true },
    { source_id: 'google_trends_bulk', enabled_for_current_operation: true },
    { source_id: 'bing_web_serp', enabled_for_current_operation: true },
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

test('retired providers are excluded even from stale capability snapshots', () => {
  assert.deepEqual(initialFetchDefaultSourceIds(caps), [
    'wikimedia_pageviews_top_per_country',
    'google_trends_bulk',
  ]);
  withStorage(JSON.stringify(['youtube_video_search', 'bing_web_serp']), () => {
    assert.deepEqual(defaultFetchSourceIds(caps), null);
  });
});

test('saved defaults are restricted to sources the server currently enables', () => {
  withStorage(JSON.stringify(['bing_web_serp', 'google_trends_bulk']), () => {
    assert.deepEqual(defaultFetchSourceIds(caps), ['google_trends_bulk']);
  });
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
