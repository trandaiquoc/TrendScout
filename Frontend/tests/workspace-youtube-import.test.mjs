import assert from 'node:assert/strict';
import test from 'node:test';
import { importOfficialYoutubeTrendsCsv, looksLikeOfficialYoutubeTrendsCsv } from '../public/modules/workspace-youtube-import.js';

const content = 'Category: all\nTOP\nterm,25\nRISING\nterm,+50%\n';
const hash = 'a'.repeat(64);
const response = {
  status: 'PARSED', storage: 'NONE', delivery_mode: 'OFFICIAL_CSV_IMPORT', automatic_fetch: false,
  source_id: 'google_trends_youtube_search', provider_id: 'google_trends_explore_csv',
  property: 'YOUTUBE_SEARCH', geography: 'US', language_scope: 'unknown',
  observation_period: { start: '2026-12-04', end: '2026-12-10' },
  csv_sha256: hash, query_count: 1, top_row_count: 1, rising_row_count: 1,
  records: [{ type: 'youtube_query', id: 'b'.repeat(32), keyword: 'term', delivery_state: 'IMPORTED',
    source_id: 'google_trends_youtube_search', provider_id: 'google_trends_explore_csv',
    property: 'YOUTUBE_SEARCH', geography: 'US', language_scope: 'unknown',
    observation_period: { start: '2026-12-04', end: '2026-12-10' }, observation_date: '2026-12-10',
    delivery_mode: 'OFFICIAL_CSV_IMPORT', csv_sha256: hash, source_url: 'https://trends.google.com/trends/explore',
    top: { relative_search_interest: 25, provider_rank: 1 },
    rising: { provider_growth_percent: 50, provider_rank: 1 },
    metric_definitions: { top: 'relative interest, not search volume', rising: 'provider reported change' } }],
};
const file = { name: 'youtube-trends.csv', size: new TextEncoder().encode(content).length, text: async () => content };

test('official YouTube CSV is distinguished from the generic record CSV format', () => {
  assert.equal(looksLikeOfficialYoutubeTrendsCsv(content), true);
  assert.equal(looksLikeOfficialYoutubeTrendsCsv('field:type,field:id\nkeyword,k1'), false);
});

test('official YouTube import calls the stateless parser and persists readback-verified records', async () => {
  const calls = [];
  const result = await importOfficialYoutubeTrendsCsv({}, file, {
    period_start: '2026-12-04', period_end: '2026-12-10', language_scope: 'unknown',
  }, {
    locale: 'en', now: () => new Date('2026-12-11T12:00:00.000Z'),
    request: async (path, options) => { calls.push({ path, options }); return response; },
    query: async () => ({ items: [], next_after_id: null }),
    persist: async (_root, parsed) => {
      assert.equal(parsed.format, 'OFFICIAL_YOUTUBE_TRENDS_CSV');
      assert.equal(parsed.file_sha256, hash);
      assert.equal(parsed.records[0].delivery_state, 'IMPORTED');
      assert.equal(parsed.records[0].imported_at, undefined);
      assert.equal(parsed.records[1].type, 'keyword');
      assert.equal(parsed.records[1].evidence.top.relative_search_interest, 25);
      assert.equal(parsed.records[2].type, 'youtube_import');
      assert.equal(parsed.records[2].imported_at, '2026-12-11T12:00:00.000Z');
      return { readback_verified: true, imported_count: 3, unchanged_count: 0 };
    },
  });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, '/api/v1/stateless/imports/youtube-trends-csv');
  assert.equal(calls[0].options.body.period_start, '2026-12-04');
  assert.equal(result.persisted.imported_count, 3);
  assert.match(result.import_id, /^[a-f0-9]{32}$/);
});

test('repeat import keeps its original receipt time and accepts idempotent readback', async () => {
  let receipt = null;
  const importOnce = importedAt => importOfficialYoutubeTrendsCsv({}, file, {
    period_start: '2026-12-04', period_end: '2026-12-10', language_scope: 'unknown',
  }, {
    now: () => new Date(importedAt), request: async () => response,
    query: async () => ({ items: receipt ? [receipt] : [], next_after_id: null }),
    persist: async (_root, parsed) => {
      receipt = parsed.records.find(record => record.type === 'youtube_import');
      const repeated = receipt.imported_at === '2026-12-11T12:00:00.000Z';
      return { readback_verified: true, imported_count: repeated ? 0 : 3,
        unchanged_count: repeated ? 3 : 0 };
    },
  });
  const first = await importOnce('2026-12-11T12:00:00.000Z');
  const second = await importOnce('2026-12-12T12:00:00.000Z');
  assert.equal(second.import_id, first.import_id);
  assert.equal(second.imported_at, '2026-12-11T12:00:00.000Z');
});

test('official YouTube import rejects a bad scope before sending or persisting', async () => {
  let called = false;
  await assert.rejects(importOfficialYoutubeTrendsCsv({}, file, {
    period_start: '2026-12-04', period_end: '2026-12-10', language_scope: 'English',
  }, { request: async () => { called = true; }, persist: async () => { called = true; } }),
  error => error.code === 'YOUTUBE_IMPORT_SCOPE_INVALID');
  assert.equal(called, false);
});
