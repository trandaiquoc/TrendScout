import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

test('YouTube evidence stays within source details and does not create a Social workspace', async () => {
  const [html, app, source] = await Promise.all([
    readFile(new URL('../public/index.html', import.meta.url), 'utf8'),
    readFile(new URL('../public/app.js', import.meta.url), 'utf8'),
    readFile(new URL('../public/modules/capabilities.js', import.meta.url), 'utf8'),
  ]);
  assert.doesNotMatch(html, /data-view="social"|id="social-videos"|id="social-topics"/);
  assert.doesNotMatch(app, /initializeSocialWorkspace|\/api\/v1\/social\/bootstrap/);
  assert.match(source, /youtube/);
  assert.match(html, /data-view="sources"/);
});
