import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const moduleUrl = new URL('../public/modules/niche-workspace.js', import.meta.url);
const appUrl = new URL('../public/app.js', import.meta.url);

test('niche recommendation handoff keeps saved keyword IDs in the Product route', async () => {
  const [workspace, app] = await Promise.all([
    readFile(moduleUrl, 'utf8'),
    readFile(appUrl, 'utf8'),
  ]);
  assert.match(workspace, /products\.href = `\/products\$\{item\.keyword_ids\.length \? `\?keyword_ids=/);
  assert.match(workspace, /products\.dataset\.deepRoute = 'true'/);
  assert.match(workspace, /formatTimestamp\(keyword\.observed_at, getLocale\(\)\)/);
  assert.match(workspace, /sourceLabel\(keyword\.source\)/);
  assert.match(workspace, /link\.href = `\/collections\?keyword_id=/);
  assert.match(workspace, /link\.dataset\.deepRoute = 'true'/);
  assert.match(app, /if \(link\.dataset\.deepRoute\) \{[\s\S]*?window\.history\.pushState\(null, '', `\$\{url\.pathname\}\$\{url\.search\}\$\{url\.hash\}`\)/);
});
