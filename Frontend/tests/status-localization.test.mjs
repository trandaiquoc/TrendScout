import assert from 'node:assert/strict';
import test from 'node:test';

import { en } from '../public/modules/i18n/en.js';
import { vi } from '../public/modules/i18n/vi.js';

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
