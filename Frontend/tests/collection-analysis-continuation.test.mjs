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
  assert.match(poller, /if \(retryable\)[\s\S]*poll\(attempt \+ 1, true\)/);
});

test('Production startup discovers and resumes the latest persisted processing Fetch', () => {
  const start = app.indexOf('async function resumeLatestPendingVercelCollectionJob(');
  const end = app.indexOf('\nfunction liveFetchMessage', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const recovery = app.slice(start, end);
  assert.match(recovery, /runs\/history\?limit=12/);
  assert.match(recovery, /item\?\.run_type === 'FETCH'[\s\S]*item\.status === 'PROCESSING'/);
  assert.match(recovery, /refreshCollectionJob\(latest\.fetch_id, latest, \{ force: true \}\)/);
  assert.match(app, /startupCapabilities\.then\(\(\) => resumeLatestPendingVercelCollectionJob\(\)\)/);
});
