import assert from 'node:assert/strict';
import test from 'node:test';
import { readDashboardSummary, saveDashboardSummary } from '../public/modules/dashboard-summary-cache.js';

function memoryStorage() {
  const entries = new Map();
  return { getItem: (key) => entries.get(key) ?? null, setItem: (key, value) => entries.set(key, value), entries };
}

test('stores only aggregate summary and preserves zero counts', () => {
  const storage = memoryStorage();
  assert.equal(saveDashboardSummary(storage, {
    keyword_totals: { unique: 4, classified: 0, unclassified: 4, ambiguous: 0, unknown: 4 },
    last_successful_fetch: { fetched_at: '2026-11-29T00:00:00Z' },
    keywords: ['not retained'],
  }, 1000), true);
  const result = readDashboardSummary(storage, 1001);
  assert.equal(result.classified, 0);
  assert.equal(result.lastFetch, '2026-11-29T00:00:00Z');
  assert.equal(JSON.stringify([...storage.entries.values()]).includes('not retained'), false);
  assert.equal(readDashboardSummary(storage, 301001), null);
  assert.equal(readDashboardSummary(storage, 999), null);
});

test('rejects malformed counts and unavailable browser storage', () => {
  const storage = memoryStorage();
  assert.equal(saveDashboardSummary(storage, { keyword_totals: { unique: -1 } }, 1), false);
  storage.setItem('trendscout.dashboard-summary.v1', '{bad json');
  assert.equal(readDashboardSummary(storage, 2), null);
  const unavailable = { getItem() { throw new Error('disabled'); }, setItem() { throw new Error('disabled'); } };
  assert.equal(readDashboardSummary(unavailable, 2), null);
  assert.equal(saveDashboardSummary(unavailable, { keyword_totals: { unique: 0 } }, 2), false);
});
