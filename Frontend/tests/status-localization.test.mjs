import assert from 'node:assert/strict';
import test from 'node:test';

import { en } from '../public/modules/i18n/en.js';
import { vi } from '../public/modules/i18n/vi.js';
import { relocalizeFetchSourceOptions } from '../public/modules/fetch.js';

test('selected-source filter relocalizes its all-sources option', () => {
  const option = { value: '', textContent: vi['fetch.source-all'] };
  const source = { value: 'wikimedia_pageviews_top_per_country', textContent: 'Wikimedia' };
  const select = { options: [option, source] };

  relocalizeFetchSourceOptions(select, (key) => en[key] || key);
  assert.equal(option.textContent, en['fetch.source-all']);
  assert.equal(source.textContent, 'Wikimedia');

  relocalizeFetchSourceOptions(select, (key) => vi[key] || key);
  assert.equal(option.textContent, vi['fetch.source-all']);
});

test('persisted run statuses have translated labels in both supported locales', () => {
  for (const [locale, dictionary] of [['vi', vi], ['en', en]]) {
    for (const status of ['SUCCESS', 'UNKNOWN']) {
      assert.equal(typeof dictionary[`status.${status}`], 'string', `${locale} ${status}`);
      assert.notEqual(dictionary[`status.${status}`], `status.${status}`);
    }
  }
  assert.equal(vi['status.SUCCESS'], 'Thành công');
  assert.equal(en['status.SUCCESS'], 'Success');
});

test('policy-limited AI completion is translated in both supported locales', () => {
  assert.equal(typeof vi['ai.fetch.status.PARTIAL_POLICY_RESTRICTED'], 'string');
  assert.notEqual(vi['ai.fetch.status.PARTIAL_POLICY_RESTRICTED'],
    'ai.fetch.status.PARTIAL_POLICY_RESTRICTED');
  assert.equal(typeof en['ai.fetch.status.PARTIAL_POLICY_RESTRICTED'], 'string');
  assert.notEqual(en['ai.fetch.status.PARTIAL_POLICY_RESTRICTED'],
    'ai.fetch.status.PARTIAL_POLICY_RESTRICTED');
});

test('source delivery state is translated in both supported locales', () => {
  assert.equal(vi['source.latest-delivery'], 'Trạng thái phân phối gần nhất');
  assert.equal(en['source.latest-delivery'], 'Latest delivery state');
  for (const catalog of [vi, en]) {
    for (const state of ['FRESH', 'CACHED', 'STALE_CACHE']) {
      assert.equal(typeof catalog[`fetch.delivery.${state}`], 'string');
    }
  }
});

test('provider-only AI admission mode does not render as blocked', () => {
  assert.equal(vi['ai.settings.admission-provider-guards'],
    'Chỉ áp dụng giới hạn nhà cung cấp và chính sách dữ liệu');
  assert.equal(en['ai.settings.admission-provider-guards'],
    'Provider limits and data policy only');
});
