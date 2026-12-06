import test from 'node:test';
import assert from 'node:assert/strict';
import { pathForView, resolveLocation } from '../public/modules/router.js';

test('clean routes resolve to a page and active navigation destination', () => {
  assert.deepEqual(resolveLocation({ pathname: '/' }), {
    page: 'overview', nav: 'overview', tab: 'overview', pathname: '/', search: '', replace: false,
  });
  assert.equal(resolveLocation({ pathname: '/trends' }).pathname, '/');
  assert.equal(resolveLocation({ pathname: '/keywords' }).focus, 'discover-results-heading');
  assert.equal(resolveLocation({ pathname: '/collections' }).mode, 'collections');
  assert.deepEqual(resolveLocation({ pathname: '/industries/entertainment.film' }), {
    page: 'overview', nav: 'keywords', tab: 'overview', focus: 'discover-results-heading',
    pathname: '/keywords', search: '?topic_category_id=entertainment.film', replace: true, legacy: true,
  });
  assert.equal(resolveLocation({ pathname: '/industries' }).pathname, '/keywords');
  assert.equal(resolveLocation({ pathname: '/watchlist' }).pathname, '/keywords');
  assert.equal(resolveLocation({ pathname: '/niches' }).pathname, '/products');
  assert.equal(resolveLocation({ pathname: '/social' }).pathname, '/sources');
  assert.equal(resolveLocation({ pathname: '/seasonal-calendar' }).pathname, '/');
  assert.equal(resolveLocation({ pathname: '/quality' }).pathname, '/runs');
  assert.deepEqual(resolveLocation({ pathname: '/research', search: '?keyword_id=abc&collection_id=collection-a' }), {
    page: 'products', nav: 'products', pathname: '/products', search: '?keyword_id=abc&collection_id=collection-a',
    replace: true, legacy: true,
  });
  assert.equal(resolveLocation({ pathname: '/sources/google_trends_bulk' }).itemId, 'google_trends_bulk');
  const report = resolveLocation({ pathname: '/reports', search: '?job_id=ai_example' });
  assert.equal(report.page, 'reports');
  assert.equal(report.nav, 'reports');
  assert.equal(report.pathname, '/reports');
  assert.equal(report.search, '?job_id=ai_example');
  assert.equal(pathForView('reports'), '/reports');
});

test('legacy hashes migrate to clean paths while preserving query parameters', () => {
  const route = resolveLocation({ pathname: '/', search: '?q=coffee', hash: '#keywords' });
  assert.equal(route.pathname, '/keywords');
  assert.equal(route.search, '?q=coffee');
  assert.equal(route.replace, true);
  assert.equal(resolveLocation({ pathname: '/', hash: '#analysis' }).pathname, '/');
  assert.equal(resolveLocation({ pathname: '/', hash: '#results' }).pathname, '/keywords');
  assert.equal(resolveLocation({ pathname: '/', hash: '#research', search: '?keyword_id=abc' }).pathname, '/products');
});

test('Analysis uses the dashboard tab query and legacy Trends URLs preserve it', () => {
  const route = resolveLocation({ pathname: '/', search: '?source=google_trends_bulk&tab=analysis' });
  assert.equal(route.page, 'overview');
  assert.equal(route.nav, 'overview');
  assert.equal(route.tab, 'analysis');
  assert.equal(resolveLocation({ pathname: '/trends' }).search, '?tab=analysis');
  assert.equal(resolveLocation({ pathname: '/trends', search: '?from=2026-01-01' }).search,
    '?from=2026-01-01&tab=analysis');
  const hashRoute = resolveLocation({ pathname: '/', hash: '#analysis' });
  assert.equal(hashRoute.tab, 'analysis');
  assert.equal(hashRoute.search, '?tab=analysis');
});

test('unknown paths fall back to overview without dropping the query', () => {
  const route = resolveLocation({ pathname: '/not-a-view', search: '?source=google_trends_bulk' });
  assert.equal(route.pathname, '/');
  assert.equal(route.search, '?source=google_trends_bulk');
  assert.equal(route.invalid, true);
});

test('route names have no dashboard prefix', () => {
  for (const name of ['overview', 'keywords', 'collections', 'products', 'sources', 'algorithms', 'runs', 'reports', 'settings']) {
    assert.equal(pathForView(name).includes('dashboard'), false);
  }
});

test('malformed encoded item routes fall back without throwing', () => {
  const route = resolveLocation({ pathname: '/sources/%E0%A4%A' });
  assert.equal(route.page, 'overview');
  assert.equal(route.invalid, true);
});
