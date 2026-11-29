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
  assert.match(workspace, /Provider rank/);
  assert.doesNotMatch(workspace, /requestJson|method:\s*['"]POST['"]|inference|fake/i);
});

test('industry taxonomy labels lead to dedicated drill-down and Product Library filters', async () => {
  const [html, app] = await Promise.all([readFile(htmlUrl, 'utf8'), readFile(appUrl, 'utf8')]);
  assert.match(html, /href="\/industries"[^>]*data-nav="industries"/);
  assert.match(html, /data-view="industries"/);
  assert.match(app, /link\.href = `\/industries\/\$\{encodeURIComponent\(category\.category_id\)\}`/);
  assert.match(app, /selected === 'industries'/);
});
