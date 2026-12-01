import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const app = await readFile(new URL('../public/app.js', import.meta.url), 'utf8');

test('persisted Collection bootstrap metrics use fields from its item scope', () => {
  const start = app.indexOf('function renderPersistedDataset(item) {');
  const end = app.indexOf('\nfunction renderAnalysisSourceVolume', start);
  assert.notEqual(start, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /const collectionAt = item\.fetched_at \|\| item\.created_at;/);
  assert.match(renderer, /const eligible = item\.eligible_keyword_count;/);
  assert.match(renderer, /compactTimestamp\(collectionAt\)/);
  assert.match(renderer, /setKeywordResultCount\(eligible\)/);
});
