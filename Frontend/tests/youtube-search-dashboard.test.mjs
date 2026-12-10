import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const app = await readFile(new URL('../public/app.js', import.meta.url), 'utf8');
const capabilities = await readFile(new URL('../public/modules/capabilities.js', import.meta.url), 'utf8');
const index = await readFile(new URL('../public/index.html', import.meta.url), 'utf8');
const vi = await readFile(new URL('../public/modules/i18n/vi.js', import.meta.url), 'utf8');
const en = await readFile(new URL('../public/modules/i18n/en.js', import.meta.url), 'utf8');

test('Dashboard reads the latest persisted official CSV import and shows Top and Rising separately', () => {
  const start = app.indexOf('async function renderDashboardYouTubeTrends() {');
  const end = app.indexOf('\nfunction renderDashboardNewKeywords', start);
  assert.notEqual(start, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /youtube-trends\/imports\/latest/);
  assert.match(renderer, /item\.delivery_mode !== 'OFFICIAL_CSV_IMPORT'/);
  assert.match(renderer, /item\.automatic_fetch !== false/);
  assert.match(renderer, /relative_search_interest/);
  assert.match(renderer, /provider_growth_percent/);
  assert.match(renderer, /observation_period/);
  assert.match(index, /id="dashboard-youtube-top"/);
  assert.match(index, /id="dashboard-youtube-rising"/);
});

test('Sources keeps YouTube Search visible as a manual import, outside active Fetch controls', () => {
  assert.match(capabilities, /MANUAL_IMPORT_SOURCE_IDS = new Set\(\['google_trends_youtube_search'\]\)/);
  assert.match(capabilities, /manual_import_sources/);
  assert.match(capabilities, /ACTIVE_FETCH_SOURCE_IDS\.has\(source\?\.source_id\)\s*\n\s*\|\| MANUAL_IMPORT_SOURCE_IDS\.has/);
  assert.match(capabilities, /sources\.official-csv-import/);
});

test('Vietnamese and English copy label relative interest, provider growth, and language limits', () => {
  for (const locale of [vi, en]) {
    assert.match(locale, /youtube\.top-evidence/);
    assert.match(locale, /youtube\.rising-evidence/);
    assert.match(locale, /youtube\.rising-breakout/);
    assert.match(locale, /youtube\.english-unfiltered/);
    assert.match(locale, /youtube\.language-unknown/);
  }
});
