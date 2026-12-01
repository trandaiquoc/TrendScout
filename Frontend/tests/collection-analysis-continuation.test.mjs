import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const app = await readFile(new URL('../public/app.js', import.meta.url), 'utf8');

test('Collection polling resumes saved semantic-analysis batches automatically', () => {
  const start = app.indexOf('function refreshCollectionJob(');
  const end = app.indexOf('\nfunction liveFetchMessage', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const poller = app.slice(start, end);
  assert.match(poller, /job\.stage === 'ANALYZING_SEMANTIC_MEANING_CONTINUATION'/);
  assert.match(poller, /ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION/);
  assert.match(poller, /ANALYZING_SEMANTIC_MEANING_BATCH'/);
  assert.match(poller, /job\.stage === 'ANALYZING_SEMANTIC_MEANING'[\s\S]*job\.recovery_available === true/);
  assert.match(poller, /\/api\/v1\/collections\/jobs\/\$\{encodeURIComponent\(fetchId\)\}\/resume/);
  assert.match(poller, /result\?\.continuation_required === true \? 250 : 1000/);
});
