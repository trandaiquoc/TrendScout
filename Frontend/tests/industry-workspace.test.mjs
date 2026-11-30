import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const moduleUrl = new URL('../public/modules/industry-workspace.js', import.meta.url);
const htmlUrl = new URL('../public/index.html', import.meta.url);
const appUrl = new URL('../public/app.js', import.meta.url);

test('industry view is built from saved taxonomy, keyword, membership, and idea reads', async () => {
  const workspace = await readFile(moduleUrl, 'utf8');
  assert.match(workspace, /getJson\('\/api\/v1\/taxonomy\/categories'/);
  assert.match(workspace, /\/api\/v1\/datasets\/latest\/keywords\?topic_category_id=/);
  assert.match(workspace, /\/api\/v1\/ai\/product-ideas\?industry=/);
  assert.match(workspace, /row\.memberships/);
  assert.match(workspace, /row\.observed_at/);
  assert.match(workspace, /keyword_id=\$\{encodeURIComponent\(row\.id\)\}/);
  assert.match(workspace, /Provider rank/);
  assert.doesNotMatch(workspace, /requestJson|method:\s*['"]POST['"]|inference|fake/i);
});

test('industry recommendation handoff keeps the durable taxonomy scope', async () => {
  const [workspace, ai] = await Promise.all([
    readFile(moduleUrl, 'utf8'),
    readFile(new URL('../public/modules/ai-ui.js', import.meta.url), 'utf8'),
  ]);
  assert.match(workspace, /new URLSearchParams\(\{\s*industry: category\.name,\s*topic_category_id: categoryId/);
  assert.match(workspace, /`\/products\?\$\{productQuery\}`/);
  assert.match(ai, /new URLSearchParams\(window\.location\.search\)\.get\('topic_category_id'\)/);
  assert.match(ai, /select\.value = topicCategoryId/);
  assert.match(ai, /void searchKeywords\(\)/);
});

test('saved keyword deep links open durable detail without requiring a transient run ID', async () => {
  const app = await readFile(appUrl, 'utf8');
  assert.match(app, /state\.pendingKeywordId = initialQuery\.get\('keyword_id'\)/);
  assert.match(app, /if \(target\) \{[\s\S]*?void openDetail\(keywordId\)/);
  const start = app.indexOf('async function openDetail(id)');
  const end = app.indexOf('\nfunction showView', start);
  const detail = app.slice(start, end);
  assert.match(detail, /const persistedKeyword = state\.persistedDatasetAvailable && !state\.dataRunId/);
  assert.match(detail, /if \(!state\.dataRunId && !persistedKeyword\) return/);
  assert.match(detail, /\/api\/v1\/collections\/keywords\//);
});

test('initial Collection deep links retain their ID when the lazy workbench initializes', async () => {
  const workbench = await readFile(new URL('../public/modules/keyword-workbench.js', import.meta.url), 'utf8');
  const start = workbench.indexOf('function syncLocationFilters(event)');
  const end = workbench.indexOf('\nexport function initializeKeywordWorkbench', start);
  assert.notEqual(start, -1);
  assert.match(workbench.slice(start, end), /window\.location\.pathname\.match\(\/\^\\\/collections/);
  assert.match(workbench.slice(start, end), /\|\| pathCollectionId/);
});

test('saved keyword detail deep links keep the durable ID through reload and clear it on close', async () => {
  const workbench = await readFile(new URL('../public/modules/keyword-workbench.js', import.meta.url), 'utf8');
  const updateRoute = workbench.slice(workbench.indexOf('function updateRoute()'), workbench.indexOf('\nfunction changedFilters'));
  const detailLifecycle = workbench.slice(workbench.indexOf('function clearDetail()'));
  const loadRows = workbench.slice(workbench.indexOf('async function loadRows('), workbench.indexOf('\nfunction displayCount'));

  assert.match(updateRoute, /'offset','keyword_id'\]\) url\.searchParams\.delete\(key\)/);
  assert.match(updateRoute, /if\(state\.detailId\) url\.searchParams\.set\('keyword_id',state\.detailId\)/);
  assert.match(detailLifecycle, /state\.detailId=null;state\.detailTrigger=null;updateRoute\(\)/);
  assert.match(detailLifecycle, /async function openDetail\(id,trigger\)[\s\S]*?state\.detailId=id;updateRoute\(\)/);
  assert.doesNotMatch(loadRows, /searchParams\.delete\('keyword_id'\)/);
});

test('deep Keyword links synchronize saved filters before reloading the dashboard view', async () => {
  const app = await readFile(appUrl, 'utf8');
  const start = app.indexOf('function syncKeywordRouteFilters(url)');
  const end = app.indexOf('\nfunction showView', start);
  const filterState = app.slice(start, end);
  assert.match(filterState, /state\.query = params\.get\('q'\)/);
  assert.match(filterState, /state\.datasetTopicCategoryId = params\.get\('topic_category_id'\)/);
  assert.match(filterState, /state\.pendingKeywordId = params\.get\('keyword_id'\)/);
  assert.match(filterState, /keyword-classification-filter'\)\.value = state\.datasetClassification/);
  assert.match(filterState, /keyword-evidence-filter'\)\.value = state\.datasetEvidence/);
  assert.match(filterState, /keyword-date-from'\)\.value = state\.datasetDateFrom/);
  assert.match(filterState, /keyword-state-filter'\)\.value = \['all'/);
  assert.match(app, /syncKeywordRouteFilters\(url\);[\s\S]*renderRoute\(resolveLocation/);
  assert.match(app, /syncKeywordRouteFilters\(url\);\s*showView\(link\.dataset\.route/);
});

test('industry taxonomy labels lead to dedicated drill-down and Product Library filters', async () => {
  const [html, app] = await Promise.all([readFile(htmlUrl, 'utf8'), readFile(appUrl, 'utf8')]);
  assert.match(html, /href="\/industries"[^>]*data-nav="industries"/);
  assert.match(html, /data-view="industries"/);
  assert.match(app, /link\.href = `\/industries\/\$\{encodeURIComponent\(category\.category_id\)\}`/);
  assert.match(app, /link\.dataset\.deepRoute = 'true'/);
  assert.match(app, /selected === 'industries'/);
});
