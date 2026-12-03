export const ROUTE_PATHS = Object.freeze({
  overview: '/',
  keywords: '/keywords',
  collections: '/collections',
  products: '/products',
  sources: '/sources',
  algorithms: '/algorithms',
  runs: '/runs',
  reports: '/reports',
  settings: '/settings',
});

const ROUTES = new Map([
  ['/', { page: 'overview', nav: 'overview', tab: 'overview' }],
  ['/keywords', { page: 'overview', nav: 'keywords', tab: 'overview', focus: 'discover-results-heading' }],
  ['/collections', { page: 'collections', nav: 'collections', mode: 'collections' }],
  ['/products', { page: 'products', nav: 'products' }],
  ['/sources', { page: 'sources', nav: 'sources' }],
  ['/algorithms', { page: 'algorithms', nav: 'algorithms' }],
  ['/runs', { page: 'runs', nav: 'runs' }],
  ['/reports', { page: 'reports', nav: 'reports' }],
  ['/settings', { page: 'settings', nav: 'settings' }],
]);

const LEGACY_PATHS = new Map([
  ['/industries', '/keywords'],
  ['/niches', '/products'],
  ['/social', '/sources'],
  ['/seasonal-calendar', '/'],
  ['/watchlist', '/keywords'],
  ['/research', '/products'],
  ['/trends', '/'],
  ['/quality', '/runs'],
]);

const LEGACY_HASHES = new Map([
  ['overview', '/'],
  ['analysis', '/'],
  ['keywords', '/keywords'],
  ['results', '/keywords'],
  ['collections', '/collections'],
  ['social', '/sources'],
  ['products', '/products'],
  ['research', '/products'],
  ['trends', '/'],
  ['sources', '/sources'],
  ['algorithms', '/algorithms'],
  ['runs', '/runs'],
  ['quality', '/runs'],
  ['settings', '/settings'],
]);

function normalizedPath(pathname) {
  if (typeof pathname !== 'string' || !pathname.startsWith('/')) return null;
  if (pathname === '/') return '/';
  return pathname.replace(/\/+$/, '') || '/';
}

function matchRoute(pathname) {
  const route = ROUTES.get(pathname);
  if (route) return { ...route, pathname };

  const [base, ...segments] = pathname.split('/').filter(Boolean);
  if (segments.length === 1 && ['sources', 'collections'].includes(base)) {
    try {
      return { ...ROUTES.get(`/${base}`), pathname, itemId: decodeURIComponent(segments[0]) };
    } catch {
      return null;
    }
  }
  return null;
}

function legacyRedirect(pathname) {
  const exact = LEGACY_PATHS.get(pathname);
  if (exact) return { pathname: exact };
  const [base, ...segments] = pathname.split('/').filter(Boolean);
  if (base === 'industries' && segments.length === 1
      && /^[a-z0-9_.-]{1,100}$/i.test(segments[0])) {
    return { pathname: '/keywords', topicCategoryId: segments[0] };
  }
  return null;
}

export function resolveLocation({ pathname = '/', search = '', hash = '' } = {}) {
  const normalized = normalizedPath(pathname);
  if (normalized === null) {
    return { ...ROUTES.get('/'), pathname: '/', search: '', replace: true };
  }

  if (hash) {
    const legacyHash = hash.replace(/^#/, '').split(/[?&]/, 1)[0];
    const legacyPath = LEGACY_HASHES.get(legacyHash);
    if (legacyPath) {
      const route = matchRoute(legacyPath);
      const params = new URLSearchParams(search);
      if (legacyHash === 'analysis') params.set('tab', 'analysis');
      const query = params.toString();
      return { ...route, pathname: legacyPath, search: query ? `?${query}` : '',
        ...(legacyHash === 'analysis' ? { tab: 'analysis' } : {}), replace: true, legacy: true };
    }
    return { ...ROUTES.get('/'), pathname: '/', search, replace: true, legacy: true };
  }

  const route = matchRoute(normalized);
  if (route) {
    const tab = normalized === '/' && new URLSearchParams(search).get('tab') === 'analysis'
      ? 'analysis' : route.tab;
    return { ...route, tab, search, replace: normalized !== pathname };
  }
  const legacy = legacyRedirect(normalized);
  if (legacy) {
    const params = new URLSearchParams(search);
    if (legacy.topicCategoryId) params.set('topic_category_id', legacy.topicCategoryId);
    if (normalized === '/trends') params.set('tab', 'analysis');
    const query = params.toString();
    return {
      ...matchRoute(legacy.pathname),
      pathname: legacy.pathname,
      search: query ? `?${query}` : '',
      replace: true,
      legacy: true,
    };
  }
  return { ...ROUTES.get('/'), pathname: '/', search, replace: true, invalid: true };
}

export function pathForView(view) {
  return ROUTE_PATHS[view] || ROUTE_PATHS.overview;
}
