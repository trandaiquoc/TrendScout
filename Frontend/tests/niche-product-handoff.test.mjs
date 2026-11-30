import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const keywordUrl = new URL('../public/modules/keyword-workbench.js', import.meta.url);
const aiUrl = new URL('../public/modules/ai-ui.js', import.meta.url);
const routerUrl = new URL('../public/modules/router.js', import.meta.url);

test('keyword and Collection actions preserve signal IDs when opening Product recommendations', async () => {
  const [keyword, ai, router] = await Promise.all([
    readFile(keywordUrl, 'utf8'), readFile(aiUrl, 'utf8'), readFile(routerUrl, 'utf8'),
  ]);
  assert.match(keyword, /keywordIds\s*\}\s*\}\)/);
  assert.match(keyword, /product-ideas-collection[\s\S]*?collectionId: state\.collectionId/);
  assert.match(ai, /url\.searchParams\.append\('keyword_id', id\)/);
  assert.match(ai, /url\.searchParams\.set\('collection_id', collectionId\)/);
  assert.match(router, /\['\/niches', '\/products'\]/);
});
