import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const appUrl = new URL('../public/app.js', import.meta.url);
const indexUrl = new URL('../public/index.html', import.meta.url);

test('initial dashboard uses one bootstrap read and does not preflight a separate dataset read', async () => {
  const app = await readFile(appUrl, 'utf8');
  const bootstrapStart = app.indexOf('async function loadDashboardBootstrap()');
  const bootstrapEnd = app.indexOf('\nfunction localizedAlgorithmName', bootstrapStart);
  assert.notEqual(bootstrapStart, -1);
  assert.notEqual(bootstrapEnd, -1);
  const bootstrap = app.slice(bootstrapStart, bootstrapEnd);
  assert.match(bootstrap, /getJson\('\/api\/v1\/dashboard\/bootstrap\?' \+ query/);
  assert.match(bootstrap, /loadAnalytics\(data\.analytics, \{ includeDetails: false \}\)/);
  assert.match(bootstrap, /state\.activeRoute\?\.tab !== 'analysis'/);
  assert.match(bootstrap, /loadKeywords\(data\.keywords\)/);

  const tabStart = app.indexOf('function setDashboardTab(');
  const tabEnd = app.indexOf('\nfunction updateNavigationLabels', tabStart);
  assert.notEqual(tabStart, -1);
  assert.notEqual(tabEnd, -1);
  assert.match(app.slice(tabStart, tabEnd), /selected === 'analysis' && state\.analytics\?\.view !== 'full'\) void loadAnalytics\(\)/);

  const viewLoaderStart = app.indexOf('function loadDashboardView()');
  const viewLoaderEnd = app.indexOf('\nfunction localizedAlgorithmName', viewLoaderStart);
  assert.notEqual(viewLoaderStart, -1);
  assert.notEqual(viewLoaderEnd, -1);
  const viewLoader = app.slice(viewLoaderStart, viewLoaderEnd);
  assert.match(viewLoader, /return loadDashboardBootstrap\(\)\.then\(\(data\) =>/);
  assert.match(viewLoader, /void loadDashboardHighlights\(\)/);
  assert.doesNotMatch(viewLoader, /await loadDashboardHighlights\(\)/);
  assert.match(viewLoader, /if \(!data \|\| !data\.item\)[\s\S]*startupCapabilities\?\.then\(\(\) => recoverLatestVercelCollectionSnapshot\(\)\)/);

  const highlightsStart = app.indexOf('async function loadDashboardHighlights()');
  const highlightsEnd = app.indexOf('\nasync function loadAnalytics', highlightsStart);
  assert.notEqual(highlightsStart, -1);
  const highlights = app.slice(highlightsStart, highlightsEnd);
  assert.match(highlights, /Promise\.allSettled\(/);
  assert.match(highlights, /\/api\/v1\/collections\?view=highlights/);
  assert.match(highlights, /\/api\/v1\/ai\/product-ideas\?limit=5&offset=0/);
  assert.doesNotMatch(highlights, /\/api\/v1\/seasonal-calendar/);
  assert.doesNotMatch(highlights, /dashboard-events/);
  assert.doesNotMatch(highlights, /method:\s*['"]POST['"]/);
  assert.doesNotMatch(highlights, /inference|generate/);

  const showViewStart = app.indexOf('function showView(');
  const showViewEnd = app.indexOf('\nfunction setDashboardTab', showViewStart);
  assert.notEqual(showViewStart, -1);
  assert.notEqual(showViewEnd, -1);
  assert.match(app.slice(showViewStart, showViewEnd), /selected === 'overview' && loadDashboard\) loadDashboardView\(\)/);

  const startupStart = app.lastIndexOf('applyLastKnownCapabilities();');
  assert.notEqual(startupStart, -1);
  const startup = app.slice(startupStart);
  assert.match(startup, /startupCapabilities = loadPublicCapabilities\(\);/);
  assert.match(startup, /resolveLocation\(\{ pathname: window\.location\.pathname, search: window\.location\.search, hash: window\.location\.hash \}\)/);
  assert.match(startup, /renderRoute\(initialRoute\)/);
  assert.doesNotMatch(startup, /window\.location\.hash\.slice\(1\)/);
  assert.doesNotMatch(startup, /const startupDataset = loadLatestDataset\(\)/);
  assert.doesNotMatch(startup, /void loadAnalytics\(\)/);
  assert.doesNotMatch(startup, /if \(item\) void loadKeywords\(\)/);
});

test('Dashboard shows persisted cross-source observations instead of a Wikimedia-only chart', async () => {
  const [app, html] = await Promise.all([readFile(appUrl, 'utf8'), readFile(indexUrl, 'utf8')]);
  assert.match(html, /id="dashboard-recent-keywords"/);
  assert.match(html, /id="dashboard-provider-growth"/);
  assert.match(html, /id="dashboard-new-keywords"/);
  assert.doesNotMatch(html, /id="pageviews-chart"|id="overview-top-keywords"|id="main-source-status"/);
  assert.doesNotMatch(html, /data-i18n="brand\.demo"/);
  assert.match(html, /href="\/keywords" data-route="keywords"/);
  assert.match(html, /href="\/keywords\?classification=CLASSIFIED" data-deep-route="true"/);
  assert.match(html, /href="\/keywords\?classification=UNKNOWN" data-deep-route="true"/);
  assert.match(html, /href="\/sources" data-route="sources"/);
  assert.match(app, /renderDashboardRecentKeywords\(data\.keywords\)/);
  assert.match(app, /renderDashboardProviderGrowth\(data\.keywords\)/);
  assert.match(app, /renderDashboardNewKeywords\(data\.new_keywords\)/);
  const analyticsStart = app.indexOf('async function loadAnalytics(');
  const analyticsEnd = app.indexOf('\nasync function loadDashboardBootstrap', analyticsStart);
  assert.notEqual(analyticsStart, -1);
  assert.notEqual(analyticsEnd, -1);
  assert.match(app.slice(analyticsStart, analyticsEnd), /if \(data\.keywords\)\s*\{\s*renderDashboardRecentKeywords\(data\.keywords\);\s*renderDashboardProviderGrowth\(data\.keywords\);\s*\}/);
  assert.match(app.slice(analyticsStart, analyticsEnd), /localizedStatus\('status\.', successful\.status \|\| 'UNKNOWN'\)/);
  assert.doesNotMatch(app, /renderObservedVolumeChart|top_observed_context/);
});

test('Keywords route presents a focused heading and hides dashboard-only panels', async () => {
  const [app, html, styles] = await Promise.all([
    readFile(appUrl, 'utf8'), readFile(indexUrl, 'utf8'),
    readFile(new URL('../public/styles.css', import.meta.url), 'utf8'),
  ]);
  assert.match(html, /class="keyword-page-heading"[\s\S]*?id="keyword-page-title"/);
  assert.match(app, /route\.nav === 'keywords' \? 'keyword-page-title' : 'overview-heading'/);
  assert.match(app, /setKeywordResultCount\(number\(result\.total\)\)/);
  assert.match(styles, /html\.keyword-discovery-route \[data-view="overview"\] > \.hero/);
  assert.match(styles, /html\.keyword-discovery-route #dashboard-overview-panel > \.dashboard-snapshot/);
  assert.match(styles, /html\.keyword-discovery-route #dashboard-overview-panel \.table-panel \{ display: block !important; \}/);
});

test('Dashboard defers analysis-only DOM until the Analysis tab is opened', async () => {
  const app = await readFile(appUrl, 'utf8');
  const analyticsStart = app.indexOf('async function loadAnalytics(');
  const analyticsEnd = app.indexOf('\nasync function loadDashboardBootstrap', analyticsStart);
  assert.notEqual(analyticsStart, -1);
  assert.notEqual(analyticsEnd, -1);
  const analytics = app.slice(analyticsStart, analyticsEnd);
  assert.match(analytics, /async function loadAnalytics\(preloadedData = null, \{ includeDetails = true \} = \{\}\)/);
  assert.doesNotMatch(analytics, /renderQualitySnapshot|quality-snapshot/);
  assert.match(analytics, /if \(!includeDetails\) return;[\s\S]*?renderDataTable\(\$\('#analysis-source-volume'\)/);
  const tabStart = app.indexOf('function setDashboardTab(');
  const tabEnd = app.indexOf('\nfunction updateNavigationLabels', tabStart);
  assert.match(app.slice(tabStart, tabEnd), /selected === 'analysis' && state\.analytics\?\.view !== 'full'\) void loadAnalytics\(\)/);
  assert.match(app, /void loadAnalytics\(state\.analytics, \{ includeDetails: state\.analytics\.view === 'full' \}\)/);
});

test('dashboard links a favicon that exists in the staged public assets', async () => {
  const [html, favicon] = await Promise.all([
    readFile(indexUrl, 'utf8'),
    readFile(new URL('../public/favicon.svg', import.meta.url), 'utf8'),
  ]);
  assert.match(html, /<link rel="icon" type="image\/svg\+xml" href="\/favicon\.svg">/);
  assert.match(favicon, /<svg[\s\S]*<path/);
});

test('dashboard recent observations use persisted keyword IDs and source-specific evidence', async () => {
  const app = await readFile(appUrl, 'utf8');
  const start = app.indexOf('function renderDashboardRecentKeywords(');
  const end = app.indexOf('\nfunction renderDashboardHighlight', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const recent = app.slice(start, end);
  assert.match(recent, /result\?\.items/);
  assert.match(recent, /keyword_id=\$\{encodeURIComponent\(row\.id\)\}/);
  assert.match(recent, /source\.name\.wikimedia/);
  assert.match(recent, /source\.name\.google/);
  assert.match(recent, /overview\.views-evidence/);
  assert.match(recent, /trendCluster\?\.search_volume/);
  assert.match(recent, /trendCluster\?\.search_volume_semantics/);
  assert.match(recent, /observationDateLabel\(row\.observed_at\)/);
  assert.match(recent, /evidenceSourceKey\(row\.source, row\.evidence\)/);
  assert.doesNotMatch(recent, /top_observed|trend_score|fake/i);
});

test('dashboard highlight links preserve Collection and product detail context', async () => {
  const app = await readFile(appUrl, 'utf8');
  const start = app.indexOf('function renderDashboardHighlight(');
  const end = app.indexOf('\nasync function loadDashboardHighlights', start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const renderer = app.slice(start, end);
  assert.match(renderer, /const href = new URL\(getHref\(row\), window\.location\.href\)/);
  assert.match(renderer, /href\.pathname !== pathForView\(getRoute\) \|\| href\.search \|\| href\.hash/);
  assert.match(renderer, /link\.dataset\.deepRoute = 'true'/);
  assert.match(app, /`\/collections\/\$\{encodeURIComponent\(item\.id\)\}`/);
  assert.match(app, /`\/products\?idea_id=\$\{encodeURIComponent\(item\.id\)\}`/);
});

test('persisted Google Trends evidence keeps its provider and approximate bucket semantics', async () => {
  const app = await readFile(appUrl, 'utf8');
  const detailStart = app.indexOf('function renderPersistedKeywordDetail(');
  const detailEnd = app.indexOf('\nasync function openDetail', detailStart);
  assert.notEqual(detailStart, -1);
  assert.notEqual(detailEnd, -1);
  const detail = app.slice(detailStart, detailEnd);
  assert.match(detail, /evidence\.data_source === 'GOOGLE_TRENDS'/);
  assert.match(detail, /detail\.metric-approximate-search-bucket/);
  assert.match(detail, /trendCluster\?\.search_volume/);
  assert.match(detail, /trendCluster\?\.search_volume_semantics/);
  assert.match(detail, /observationDateLabel\(detail\.observed_at\)/);
});

test('persisted PostgreSQL keyword rows open the durable keyword detail endpoint', async () => {
  const app = await readFile(appUrl, 'utf8');
  const rowsStart = app.indexOf('function renderRows(');
  const rowsEnd = app.indexOf('\nfunction updateKeywordBulkUi', rowsStart);
  assert.notEqual(rowsStart, -1);
  assert.notEqual(rowsEnd, -1);
  const rows = app.slice(rowsStart, rowsEnd);
  assert.match(rows, /!state\.persistedDatasetAvailable/);
  const detailStart = app.indexOf('async function openDetail(');
  const detailEnd = app.indexOf('\nfunction showView', detailStart);
  const detail = app.slice(detailStart, detailEnd);
  assert.match(detail, /state\.persistedDatasetAvailable && !state\.dataRunId/);
  assert.match(detail, /\/api\/v1\/collections\/keywords\//);
  assert.match(detail, /__persistedKeyword: true/);
  const rendererStart = app.indexOf('function renderPersistedKeywordDetail(');
  const rendererEnd = app.indexOf('\nasync function openDetail', rendererStart);
  const renderer = app.slice(rendererStart, rendererEnd);
  assert.match(renderer, /detail\.evidence/);
  assert.match(renderer, /detail\.algorithm_results/);
  assert.match(renderer, /detail\.memberships/);
  assert.match(renderer, /detail\.__persistedKeyword[\s\S]*?detail\.id/);
  assert.match(renderer, /trendscout:recommend-keywords/);
  assert.match(renderer, /keywordIds: \[detail\.id\]/);
});
