import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const htmlUrl = new URL('../public/index.html', import.meta.url);
const appUrl = new URL('../public/app.js', import.meta.url);
const keywordUrl = new URL('../public/modules/keyword-workbench.js', import.meta.url);

test('saved keyword and Collection contexts enter the single Product recommendations workflow', async () => {
  const [app, keyword, html] = await Promise.all([
    readFile(appUrl, 'utf8'), readFile(keywordUrl, 'utf8'), readFile(htmlUrl, 'utf8'),
  ]);
  assert.match(app, /trendscout:recommend-keywords/);
  assert.match(keyword, /trendscout:recommend-keywords/);
  assert.match(keyword, /trendscout:product-ideas-collection/);
  assert.match(html, /id="ai-product-generate-form"/);
  assert.match(html, /data-i18n="products\.title"|id="products-heading"/);
  assert.doesNotMatch(app + keyword + html, /\/research\?keyword_id|\/research\?collection_id|id="research-link-context"/);
});

test('legacy Research route redirects into Product recommendations', async () => {
  const [router, html] = await Promise.all([
    readFile(new URL('../public/modules/router.js', import.meta.url), 'utf8'), readFile(htmlUrl, 'utf8'),
  ]);
  assert.match(router, /\['\/research', '\/products'\]/);
  assert.match(html, /data-view="products"/);
  assert.doesNotMatch(html, /data-view="research"/);
});
