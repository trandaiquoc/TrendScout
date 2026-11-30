import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { t } from '../public/modules/i18n.js';

const publicUrl = new URL('../public/', import.meta.url);

test('seasonal events preserve linked keyword or Collection IDs and date context on Product handoff', async () => {
  const [calendar, aiUi, html, english, vietnamese] = await Promise.all([
    readFile(new URL('modules/seasonal-calendar.js', publicUrl), 'utf8'),
    readFile(new URL('modules/ai-ui.js', publicUrl), 'utf8'),
    readFile(new URL('index.html', publicUrl), 'utf8'),
    readFile(new URL('modules/i18n/en.js', publicUrl), 'utf8'),
    readFile(new URL('modules/i18n/vi.js', publicUrl), 'utf8'),
  ]);

  assert.match(calendar, /const context = \{ seasonalEventId: event\.id, seasonalEventYear: Number\(yearSelect\.value\) \}/);
  assert.match(calendar, /keywordIds: event\.keyword_ids, \.\.\.context/);
  assert.match(calendar, /collectionId: event\.collection_ids\[0\], \.\.\.context/);
  assert.match(calendar, /trendscout:seasonal-event-products/);
  assert.doesNotMatch(calendar, /if \(event\.keyword_ids\.length \|\| event\.collection_ids\.length\)/);
  assert.match(calendar, /formatTimestamp\(item\.observed_at, getLocale\(\)\)/);
  assert.match(calendar, /sourceLabel\(item\.source\)/);
  assert.match(calendar, /link\.href = `\/collections\?keyword_id=/);
  assert.match(calendar, /link\.dataset\.deepRoute = 'true'/);
  assert.match(calendar, /link\.href = `\/products\?idea_id=.*?link\.dataset\.deepRoute = 'true'/);

  assert.match(aiUi, /function navigateToProducts\(ids, \{ seasonalEventId = '', seasonalEventYear = null \} = \{\}\)/);
  assert.match(aiUi, /url\.searchParams\.append\('keyword_id', id\)/);
  assert.match(aiUi, /url\.searchParams\.set\('seasonal_event_id', seasonalEventId\)/);
  assert.match(aiUi, /url\.searchParams\.set\('seasonal_event_year', String\(seasonalEventYear\)\)/);
  assert.match(aiUi, /seasonal-calendar\?year=\$\{year\}/);
  assert.match(aiUi, /loadSeasonalEventContextFromRoute\(\)/);
  assert.match(aiUi, /ai-product-seasonal-context/);
  assert.match(aiUi, /trendscout:seasonal-event-products/);
  assert.doesNotMatch(aiUi.slice(aiUi.indexOf('function loadSeasonalEventContextFromRoute'), aiUi.indexOf('async function loadSelectedIdsFromRoute')),
    /submitRecommendation|requestJson/);

  assert.match(html, /id="ai-product-seasonal-context"[^>]*hidden/);
  assert.match(english, /"ai\.products\.seasonal-context":/);
  assert.match(vietnamese, /"ai\.products\.seasonal-context":/);
});

test('seasonal calendar event count preserves localized count and year values', async () => {
  const calendar = await readFile(new URL('modules/seasonal-calendar.js', publicUrl), 'utf8');
  assert.match(calendar, /status\.textContent = t\('calendar\.count', \{ count: events\.length, year \}\)/);
  assert.equal(t('calendar.count', { count: 13, year: 2026 }), '13 sự kiện trong năm 2026');
});

test('seasonal calendar resolves linked keywords outside the first saved-keyword page', async () => {
  const calendar = await readFile(new URL('modules/seasonal-calendar.js', publicUrl), 'utf8');
  assert.match(calendar, /const linkedKeywordIds = \[\.\.\.new Set\(events\.flatMap/);
  assert.match(calendar, /linkedKeywordIds\.slice\(offset, offset \+ 8\)/);
  assert.match(calendar, /\/api\/v1\/collections\/keywords\/\$\{encodeURIComponent\(id\)\}/);
  assert.match(calendar, /keywords\.push\(item\)/);
  assert.match(calendar, /sourceLabel\(item\.source\).*formatTimestamp\(item\.observed_at/);
});
