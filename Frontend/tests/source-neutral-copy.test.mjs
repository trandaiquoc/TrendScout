import test from 'node:test';
import assert from 'node:assert/strict';
import { en } from '../public/modules/i18n/en.js';
import { vi } from '../public/modules/i18n/vi.js';

test('empty Keywords and Collection error copy works across enabled sources in both locales', () => {
  for (const catalog of [en, vi]) {
    assert.match(catalog['keywords.empty-help'], /source|nguồn/i);
    assert.match(catalog['collections.error'], /connection|kết nối/i);
    assert.doesNotMatch(catalog['keywords.empty-help'], /Wikimedia/i);
    assert.doesNotMatch(catalog['collections.error'], /Wikimedia/i);
  }
});

test('general Fetch and research copy stays source and runtime neutral in both locales', () => {
  const keys = [
    'fetch.policy-mismatch', 'fetch.policy-sync-ready', 'fetch.sync-and-fetch',
    'fetch.live-ready', 'fetch.live-label', 'fetch.cta', 'fetch.cache-only-cta',
    'fetch.source-label', 'fetch.source-all', 'fetch.live-submitting', 'fetch.live-queued',
    'fetch.live-running', 'fetch.live-partial', 'fetch.live-completed', 'fetch.live-failed',
    'fetch.live-auto-resuming', 'fetch.live-retry-wait', 'ai.products.instructions',
    'settings.profile.vercel', 'source.status.approved_for_vercel_shared_runtime',
  ];
  for (const catalog of [en, vi]) {
    for (const key of keys) {
      assert.equal(typeof catalog[key], 'string', `${key} should be translated`);
      assert.doesNotMatch(catalog[key], /Firestore|Vercel|Wikimedia|LOCAL\s*[·|]/i, key);
    }
    assert.match(catalog['fetch.live-ready'], /provider|nhà cung cấp/i);
    assert.doesNotMatch(catalog['fetch.live-ready'], /configured limits|giới hạn cấu hình/i);
  }
});

test('source copy stays focused on active provider state', () => {
  assert.equal(vi['fetch.source.google'], 'Google Trends hàng loạt');
  for (const catalog of [en, vi]) {
    assert.match(catalog['sources.fetch-defaults-help'], /provider|nhà cung cấp/i);
    assert.doesNotMatch(catalog['sources.fetch-defaults-help'], /quota limits|giới hạn ngân sách/i);
    assert.equal(Object.hasOwn(catalog, 'source.google-serpapi-budget'), false);
    assert.equal(Object.hasOwn(catalog, 'source.bing-serpapi-budget'), false);
    assert.equal(typeof catalog['source.google-refresh-date'], 'string');
    assert.equal(Object.hasOwn(catalog, 'sources.youtube-policy-note'), false);
    assert.equal(Object.hasOwn(catalog, 'fetch.youtube-consent-required'), false);
  }
});
