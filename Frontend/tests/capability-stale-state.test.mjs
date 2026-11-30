import test from 'node:test';
import assert from 'node:assert/strict';
import { sourceCapabilityDisplay } from '../public/modules/capabilities.js';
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
});
