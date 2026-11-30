import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const publicUrl = new URL('../public/', import.meta.url);

test('seasonal and Social standalone screens are removed while old links resolve safely', async () => {
  const [router, html, app] = await Promise.all([
    readFile(new URL('modules/router.js', publicUrl), 'utf8'),
    readFile(new URL('index.html', publicUrl), 'utf8'),
    readFile(new URL('app.js', publicUrl), 'utf8'),
  ]);
  assert.match(router, /\['\/seasonal-calendar', '\/'\]/);
  assert.match(router, /\['\/social', '\/sources'\]/);
  assert.doesNotMatch(html, /data-view="social"|data-view="seasonal-calendar"/);
  assert.doesNotMatch(app, /initializeSocialWorkspace|loadSeasonalEventContextFromRoute/);
  assert.doesNotMatch(html, /ai-product-seasonal-context/);
});

test('product suggestions remain in the product workflow without seasonal event APIs', async () => {
  const [ai, html] = await Promise.all([
    readFile(new URL('modules/ai-ui.js', publicUrl), 'utf8'),
    readFile(new URL('index.html', publicUrl), 'utf8'),
  ]);
  assert.match(html, /id="ai-product-generate-form"/);
  assert.match(ai, /\/api\/v1\/ai\/recommendations/);
  assert.doesNotMatch(ai, /seasonal-calendar\?year=|seasonal_event_id|trendscout:seasonal-event-products/);
});
