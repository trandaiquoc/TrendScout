import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

import { en } from '../public/modules/i18n/en.js';
import { vi } from '../public/modules/i18n/vi.js';
import { decodeProviderText } from '../public/modules/social-workspace.js';

const workspaceUrl = new URL('../public/modules/social-workspace.js', import.meta.url);
const htmlUrl = new URL('../public/index.html', import.meta.url);
const appUrl = new URL('../public/app.js', import.meta.url);

test('Social workspace reads persisted evidence and has no mutation or AI handoff', async () => {
  const [workspace, html, app] = await Promise.all([
    readFile(workspaceUrl, 'utf8'), readFile(htmlUrl, 'utf8'), readFile(appUrl, 'utf8'),
  ]);
  assert.match(app, /selected === 'social'[\s\S]*?initializeSocialWorkspace/);
  assert.match(html, /data-view="social"/);
  assert.match(html, /id="social-videos"/);
  assert.match(html, /id="social-topics"/);
  assert.match(workspace, /getJson\(`\/api\/v1\/social\/bootstrap\?/);
  assert.match(workspace, /https:\/\/www\.youtube\.com\/watch\?v=\$\{video\.video_id\}/);
  assert.match(workspace, /topic_category_id: topic\.category_id/);
  assert.match(workspace, /source: source\.source_id/);
  assert.doesNotMatch(workspace, /requestJson|\/api\/v1\/ai|method:\s*['"]POST/);
  assert.match(workspace, /result\.textContent = String\(value\)/);
});

test('Social metadata decodes common HTML entities and keeps rendering text-only', () => {
  assert.equal(decodeProviderText('Food &amp; Drink &#39;trends&#39;'), "Food & Drink 'trends'");
  assert.equal(decodeProviderText('&lt;script&gt;safe text&lt;/script&gt;'), '<script>safe text</script>');
  assert.equal(decodeProviderText('&unknown;'), '&unknown;');
  assert.equal(decodeProviderText('plain text'), 'plain text');
});

test('Social workspace labels and states are localized in Vietnamese and English', async () => {
  const [workspace, html] = await Promise.all([
    readFile(workspaceUrl, 'utf8'), readFile(htmlUrl, 'utf8'),
  ]);
  const keys = new Set([
    ...[...workspace.matchAll(/t\('((?:social|common)\.[a-z0-9.-]+)'/g)].map((match) => match[1]),
    ...[...html.matchAll(/data-i18n="(social\.[a-z0-9.-]+)"/g)].map((match) => match[1]),
  ]);
  for (const key of keys) {
    assert.notEqual(vi[key], undefined, `missing Vietnamese string: ${key}`);
    assert.notEqual(en[key], undefined, `missing English string: ${key}`);
  }
  assert.match(vi['social.videos-empty'], /metadata video YouTube LIVE/);
  assert.match(vi['social.topics-limit'], /không phải chỉ số nhu cầu/);
});
