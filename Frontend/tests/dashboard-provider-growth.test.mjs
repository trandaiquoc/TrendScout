import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const appUrl = new URL('../public/app.js', import.meta.url);
const viUrl = new URL('../public/modules/i18n/vi.js', import.meta.url);
const enUrl = new URL('../public/modules/i18n/en.js', import.meta.url);

test('Dashboard labels only active provider-reported Google Trends increases', async () => {
  const [app, vi, en] = await Promise.all([
    readFile(appUrl, 'utf8'),
    readFile(viUrl, 'utf8'),
    readFile(enUrl, 'utf8'),
  ]);
  assert.match(app, /evidence\.data_source === 'GOOGLE_TRENDS'[\s\S]*?trendCluster\?\.active === true[\s\S]*?Number\.isFinite\(trendCluster\.increase_percentage\)/);
  assert.match(app, /overview\.provider-increase-evidence/);
  assert.match(vi, /'overview\.provider-increase-evidence': 'mức tăng do Google Trends báo cáo: \{value\}%'/);
  assert.match(en, /'overview\.provider-increase-evidence': 'increase reported by Google Trends: \{value\}%'/);
});
