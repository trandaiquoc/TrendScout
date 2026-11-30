import assert from 'node:assert/strict';
import test from 'node:test';
import { buildProviderGrowthSummary } from '../public/modules/dashboard-growth.js';

const validId = digit => String(digit).repeat(64);
const row = (id, increase, { active = true, source = 'GOOGLE_TRENDS', observedAt = '2026-11-29' } = {}) => ({
  id: validId(id), keyword: `term ${id}`, observed_at: observedAt,
  evidence: { data_source: source, trend_clusters: [{ active, increase_percentage: increase }] },
});

test('Dashboard provider growth uses only active finite Google Trends increases', () => {
  const rows = buildProviderGrowthSummary([
    row(1, 600),
    row(2, 500),
    row(3, 900, { active: false }),
    row(4, 700, { source: 'GOOGLE_SEARCH' }),
    row(5, Number.NaN),
    row(6, -10),
  ]);
  assert.deepEqual(rows.map(item => [item.id[0], item.increase_percentage]), [
    ['1', 600], ['2', 500], ['6', -10],
  ]);
});

test('Dashboard provider growth deduplicates by keyword and sorts ties deterministically', () => {
  const first = row(1, 100, { observedAt: '2026-11-28' });
  const duplicate = { ...row(1, 900), keyword: 'duplicate record' };
  const newer = row(2, 100, { observedAt: '2026-11-29' });
  assert.deepEqual(buildProviderGrowthSummary([first, duplicate, newer]).map(item => item.id[0]), ['2', '1']);
  assert.deepEqual(buildProviderGrowthSummary([row(1, 50), row(2, 40)], 1).map(item => item.id[0]), ['1']);
  assert.deepEqual(buildProviderGrowthSummary({ items: [row(1, 50)] }), []);
});
