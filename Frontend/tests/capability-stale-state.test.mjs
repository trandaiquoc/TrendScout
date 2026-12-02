import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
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
});
