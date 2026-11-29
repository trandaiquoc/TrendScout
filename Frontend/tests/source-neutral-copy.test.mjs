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
