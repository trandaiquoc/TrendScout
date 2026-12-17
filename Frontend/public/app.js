import { ApiError, getJson, requestJson } from './modules/api.js';
import { readDashboardSummary, saveDashboardSummary } from './modules/dashboard-summary-cache.js';
import { buildProviderGrowthSummary } from './modules/dashboard-growth.js';
import { acceptsDiscovery, cacheOnlySourceIds, canStartCacheOnly, canStartFetch, capabilityRetryDelayMs, defaultFetchSourceIds, enabledFetchSourceIds, isLocalLiveDemo, isRetryableCapabilityCheckError, isVercelSharedLive, loadCapabilities, readLastKnownCapabilities, renderFetchDefaults, renderSourceCapabilities, saveLastKnownCapabilities, showSourceDetail } from './modules/capabilities.js';
import {
  PublicFetchController,
  liveFetchMessageKey,
  relocalizeFetchSourceOptions,
} from './modules/fetch.js';
import { normalizeFetchProgress } from './modules/fetch-progress.js';
import { formatDate, formatNumber, formatTimestamp } from './modules/format.js';
import { applyLocale, getLocale, initializeLocale, t } from './modules/i18n.js';
import { initializeTheme } from './modules/theme.js';
import { initializeSettingsTabs, setSettingsScheduleAvailable } from './modules/settings-tabs.js';
import { initializeAiUi } from './modules/ai-ui.js';
import { initializeRunHistory } from './modules/run-history.js';
import { initializeReports } from './modules/reports.js';
import { pathForView, resolveLocation } from './modules/router.js';
import { createSourceMark } from './modules/source-brand.js';
import { currentWorkspace, initializeWorkspaceManager, refreshCurrentWorkspace } from './modules/workspace-manager.js';
import { initializeWorkspaceCollections, readWorkspaceCollections } from './modules/workspace-collections.js';
import { summarizeWorkspace } from './modules/workspace-dashboard.js';
import { queryWorkspaceKeywords } from './modules/workspace-keywords.js';
import { createWorkspaceRecordReader, queryWorkspaceRecords } from './modules/workspace-storage.js';
import { replayWorkspaceV5 } from './modules/workspace-v5.js';
import { continueWorkspaceV5Batch } from './modules/workspace-v5-batch.js';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const WIKIMEDIA_SOURCE_ID = 'wikimedia_pageviews_top_per_country';
const GOOGLE_SOURCE_ID = 'google_trends_bulk';
const activeStatuses = new Set(['QUEUED', 'FETCHING', 'NORMALIZING', 'ANALYZING', 'PERSISTING']);
let keywordWorkbenchPromise = null;
let workspaceCollections = null;
let workspaceCollectionsActive = false;
let productLibrary = null;
let productLibraryPromise = null;
const state = {
  runId: null,
  dataRunId: null,
  run: null,
  category: 'all',
  query: '',
  sort: 'recent',
  datasetSource: '',
  datasetCategoryId: '',
  datasetTopicCategoryId: '',
  topicCategories: [],
  topicCategoriesLoaded: false,
  datasetClassification: 'all',
  datasetEvidence: 'all',
  datasetDateFrom: '',
  datasetDateTo: '',
  offset: 0,
  limit: 20,
  next: null,
  pollTimer: null,
  pollCount: 0,
  runSequence: 0,
  keywordSequence: 0,
  detailSequence: 0,
  pendingKeywordId: '',
  detail: null,
  capabilityRetryTimer: null,
  capabilityRetryAttempt: 0,
  capabilities: null,
  capabilitiesStale: false,
  capabilityCheckFailed: false,
  fetchCapabilitiesLoading: true,
  fetchReady: false,
  fetchBlockReason: null,
  fetchPresentation: { kind: 'disabled', busy: false },
  collections: [],
  collectionsLoaded: false,
  collectionInbox: [],
  collectionSuggestions: [],
  collectionQuery: '',
  collectionSelectedId: null,
  collectionJobStatus: null,
  collectionInboxTotal: 0,
  activeView: null,
  activeNav: null,
  collectionSelected: new Set(),
  collectionMembershipSelected: {},
  algorithmCatalog: null,
  algorithmResults: null,
  persistedDataset: null,
  persistedDatasetAvailable: false,
  collectionFilters: new Set(),
  selectedKeywordIds: new Set(),
  selectAllFiltered: false,
  latestKeywordTotal: 0,
  analytics: null,
  analysisHistorySource: '',
  analysisHistoryDays: 'all',
  backendConnected: null,
  backendFailureCode: null,
  cachedDashboardSummary: null,
  workspaceSummary: null,
  workspaceSummaryId: '',
};
let schedulerListSequence = 0;
let schedulerEditId = null;
let analyticsSequence = 0;
let dashboardHighlightsSequence = 0;
let startupCapabilities = null;
const collectionRecoveryInFlight = new Map();
const collectionRecoverySucceeded = new Set();
let collectionFiltersPromise = null;
let topicCategoriesPromise = null;
const initialQuery = new URLSearchParams(window.location.search);
state.query = initialQuery.get('q') || '';
state.sort = initialQuery.get('sort') || 'recent';
state.collectionFilters = new Set(initialQuery.getAll('collection_ids').filter((value) => value.length <= 64));
state.datasetSource = initialQuery.get('source') || '';
state.datasetCategoryId = initialQuery.get('category_id') || '';
state.datasetTopicCategoryId = initialQuery.get('topic_category_id') || '';
state.datasetClassification = initialQuery.get('classification') || 'all';
state.datasetEvidence = initialQuery.get('evidence') || 'all';
state.datasetDateFrom = initialQuery.get('date_from') || initialQuery.get('from') || '';
state.datasetDateTo = initialQuery.get('date_to') || initialQuery.get('to') || '';
state.pendingKeywordId = initialQuery.get('keyword_id') || '';

function number(value) {
  return formatNumber(value, getLocale());
}

function date(value) {
  return formatDate(value, getLocale());
}

function setKeywordResultCount(value) {
  $('#results-count').textContent = value;
  $('#keyword-page-count').textContent = value;
}

function timestamp(value) {
  const rendered = formatTimestamp(value, getLocale());
  return rendered === '—' ? rendered : rendered + ' · ' + t('time.local');
}

function renderBackendConnection() {
  const connected = state.backendConnected === true;
  const disconnected = state.backendConnected === false;
  const checkingWithStaleCapabilities = state.backendConnected === null && state.capabilitiesStale;
  const dot = $('#connection-dot');
  const text = $('#connection-text');
  if (dot && text) {
    dot.className = `status-dot ${connected ? 'status-dot--green' : disconnected ? 'status-dot--red' : 'status-dot--muted'}`;
    text.textContent = t(connected ? 'connection.online' : disconnected ? 'connection.offline' : 'connection.checking');
  }
  const messageKey = state.backendFailureCode === 'POSTGRES_RUNTIME_UNAVAILABLE'
    ? 'connection.database-unavailable-detail'
    : disconnected ? 'connection.offline-detail' : 'connection.stale-checking-detail';
  const message = disconnected || checkingWithStaleCapabilities ? t(messageKey) : '';
  setNotice('#backend-status-banner', message,
    state.backendFailureCode === 'POSTGRES_RUNTIME_UNAVAILABLE' ? 'error'
      : disconnected ? 'warning' : 'info');
}

function recordBackendProbe(name, connected, code = null) {
  state.backendConnected = connected;
  state.backendFailureCode = connected ? null : code;
  renderBackendConnection();
}

document.addEventListener('trendscout:locale', renderBackendConnection);
document.addEventListener('trendscout:api-connection', (event) => {
  if (typeof event.detail?.connected === 'boolean') {
    recordBackendProbe('api', event.detail.connected, event.detail.code);
  }
});

function compactTimestamp(value) {
  const instant = new Date(value);
  if (!Number.isFinite(instant.valueOf())) return '—';
  return new Intl.DateTimeFormat(getLocale(), { dateStyle: 'short', timeStyle: 'short' }).format(instant);
}

function googleFetchSummary(source) {
  if (source.source_id !== 'google_trends_bulk' || !source.coverage
      || typeof source.coverage !== 'object') return '';
  const coverage = source.coverage;
  const providers = coverage.providers && typeof coverage.providers === 'object'
    ? coverage.providers : {};
  const bigquery = providers.google_bigquery && typeof providers.google_bigquery === 'object'
    ? providers.google_bigquery : {};
  const rss = providers.google_trends_rss && typeof providers.google_trends_rss === 'object'
    ? providers.google_trends_rss : {};
  const keywordCounts = bigquery.unique_keywords && typeof bigquery.unique_keywords === 'object'
    ? bigquery.unique_keywords : {};
  const count = (value) => Number.isInteger(value) && value >= 0
    ? number(value) : t('common.unavailable');
  return t('fetch.google-bulk-summary', {
    keywords: count(coverage.unique_keyword_count),
    top_terms: count(keywordCounts.google_trends_top_terms),
    rising_terms: count(keywordCounts.google_trends_top_rising_terms),
    refresh_date: bigquery.refresh_date || t('common.unavailable'),
    observation_week: bigquery.observation_week || t('common.unavailable'),
    rss_keywords: count(rss.unique_keywords),
    rss_source_time: rss.provider_data_at ? timestamp(rss.provider_data_at) : t('common.unavailable'),
    rss_fetched_at: rss.fetched_at ? timestamp(rss.fetched_at) : t('common.unavailable'),
    requests: count(coverage.provider_request_count),
    delivery: t(`fetch.delivery.${['SUCCESS', 'PARTIAL'].includes(source.status)
      ? source.delivery_state || 'UNKNOWN' : 'UNKNOWN'}`),
  });
}

function element(tagName, text = null, className = '') {
  const node = document.createElement(tagName);
  if (text !== null && text !== undefined) {
    node.textContent = String(text);
  }
  if (className) {
    node.className = className;
  }
  return node;
}

function setNotice(target, message, kind = 'warning') {
  const box = $(target);
  if (!box) {
    return;
  }
  box.hidden = !message;
  box.classList.remove('notice--warning', 'notice--error', 'notice--info');
  box.classList.add('notice--' + kind);
  box.replaceChildren();
  if (!message) {
    return;
  }
  box.append(element('span', kind === 'error' ? '!' : 'i', 'notice-icon'));
  box.append(element('p', message));
}

function renderDataTable(root, headers, rows, note = '') {
  if (!root) return;
  root.replaceChildren();
  if (note) root.append(element('p', note, 'fine-print'));
  if (!rows.length) {
    root.append(element('p', t('analysis.no-data'), 'analysis-state--empty'));
    return;
  }
  const table = element('table', null, 'data-table');
  const head = element('thead'); const headRow = element('tr');
  headers.forEach((label) => headRow.append(element('th', label)));
  head.append(headRow); table.append(head);
  const body = element('tbody');
  rows.forEach((values) => {
    const tr = element('tr');
    values.forEach((value, index) => {
      const cell = element('td', value == null ? t('common.unavailable') : value);
      cell.dataset.label = headers[index] || '';
      tr.append(cell);
    });
    body.append(tr);
  });
  table.append(body); const wrap=element('div',null,'table-wrap'); wrap.append(table); root.append(wrap);
}

function renderDashboardSourceCoverage(rows) {
  const root = $('#dashboard-source-coverage');
  if (!root) return;
  const sources = (Array.isArray(rows) ? rows : []).filter((row) =>
    typeof row?.source === 'string' && row.source.length > 0);
  if (!sources.length) {
    root.replaceChildren(element('p', t('analysis.no-data'), 'analysis-state--empty'));
    return;
  }
  const list = element('ul', null, 'dashboard-source-list');
  for (const source of sources) {
    const item = element('li');
    const link = element('a', null, 'dashboard-source-link');
    link.href = `/keywords?source=${encodeURIComponent(source.source)}`;
    link.append(element('strong', localizedSourceName(source.source)),
      element('span', t('overview.coverage-keywords', { count: number(source.keywords) })),
      element('span', t('overview.coverage-last', {
        date: source.last_seen ? date(source.last_seen) : t('common.unavailable'),
      })));
    item.append(link);
    list.append(item);
  }
  root.replaceChildren(list);
}

function renderDashboardIndustryDistribution(rows) {
  const root = $('#dashboard-industry-distribution');
  if (!root) return;
  const categories = (Array.isArray(rows) ? rows : []).filter((row) =>
    typeof row?.category_id === 'string' && /^[a-z0-9_.]+$/.test(row.category_id)
      && Number.isFinite(row.keywords) && row.keywords > 0);
  if (!categories.length) {
    root.replaceChildren(element('p', t('analysis.no-data'), 'analysis-state--empty'));
    return;
  }
  const list = element('ul', null, 'dashboard-source-list');
  for (const category of categories) {
    const item = element('li');
    const link = element('a', null, 'dashboard-source-link');
    link.href = `/keywords?topic_category_id=${encodeURIComponent(category.category_id)}`;
    link.dataset.deepRoute = 'true';
    const parent = category.parent_id ? t(`topic.${category.parent_id}`) : '';
    const name = t(`topic.${category.category_id}`);
    link.append(element('strong', name === `topic.${category.category_id}`
      ? category.name : name),
    element('span', t('overview.industry-keywords', { count: number(category.keywords) })));
    if (parent) link.append(element('span', parent));
    item.append(link);
    list.append(item);
  }
  root.replaceChildren(list);
}

function renderDashboardRecentKeywords(result) {
  const root = $('#dashboard-recent-keywords');
  if (!root) return;
  const rows = Array.isArray(result?.items) ? result.items : [];
  root.replaceChildren();
  if (!rows.length) {
    root.append(element('li', t('analysis.no-data'), 'analysis-state--empty'));
    return;
  }
  const sorted = [...rows].sort((a, b) => String(b.observed_at || '').localeCompare(String(a.observed_at || '')));
  for (const row of sorted.slice(0, 8)) {
    const item = element('li', null, 'dashboard-recent-keyword');
    const link = element('a', row.keyword || t('common.unavailable'));
    if (typeof row.id === 'string' && /^[a-f0-9]{64}$/i.test(row.id)) {
      link.href = `/keywords?keyword_id=${encodeURIComponent(row.id)}&q=${encodeURIComponent(row.keyword || '')}`;
      link.dataset.deepRoute = 'true';
    }
    const sourceKey = evidenceSourceKey(row.source, row.evidence);
    const source = sourceKey ? t(sourceKey) : t('overview.other-source');
    const evidence = row.evidence && typeof row.evidence === 'object' ? row.evidence : {};
    const trendCluster = Array.isArray(evidence.trend_clusters) ? evidence.trend_clusters[0] : null;
    let metric = '';
    if (Number.isFinite(evidence.views_ceil)) metric = t('overview.views-evidence', { value: number(evidence.views_ceil) });
    else if (Number.isFinite(evidence.approximate_views)) metric = t('overview.approximate-views-evidence', { value: number(evidence.approximate_views) });
    else if (Number.isInteger(evidence.provider_rank)) metric = t('overview.rank-evidence', { rank: number(evidence.provider_rank) });
    else if (typeof evidence.search_volume_display === 'string' && evidence.search_volume_display) {
      metric = t('overview.search-evidence', { value: evidence.search_volume_display });
    } else {
      const searchVolume = trendCluster?.search_volume ?? evidence.search_volume;
      const approximateBucket = evidence.data_source === 'GOOGLE_TRENDS'
        && (evidence.search_volume_semantics || trendCluster?.search_volume_semantics)
          === 'PROVIDER_REPORTED_APPROXIMATE_BUCKET';
      if (Number.isFinite(searchVolume) && approximateBucket) {
        metric = t('overview.search-bucket-evidence', { value: number(searchVolume) });
      } else if (Number.isFinite(searchVolume)) {
        metric = t('overview.search-evidence', { value: number(searchVolume) });
      }
    }
    const providerIncrease = evidence.data_source === 'GOOGLE_TRENDS'
      && trendCluster?.active === true
      && Number.isFinite(trendCluster.increase_percentage)
      ? t('overview.provider-increase-evidence', {
        value: `${trendCluster.increase_percentage > 0 ? '+' : ''}${number(trendCluster.increase_percentage)}`,
      })
      : '';
    const metadata = [source, observationDateLabel(row.observed_at), metric, providerIncrease]
      .filter(Boolean).join(' · ');
    item.append(link, element('span', metadata));
    root.append(item);
  }
}

function renderDashboardProviderGrowth(result) {
  const root = $('#dashboard-provider-growth');
  if (!root) return;
  const rows = buildProviderGrowthSummary(result?.items);
  root.replaceChildren();
  if (!rows.length) {
    root.append(element('li', t('overview.growth-empty'), 'analysis-state--empty'));
    return;
  }
  for (const row of rows) {
    const item = element('li', null, 'dashboard-recent-keyword');
    const link = element('a', row.keyword);
    link.href = `/keywords?keyword_id=${encodeURIComponent(row.id)}&q=${encodeURIComponent(row.keyword)}`;
    link.dataset.deepRoute = 'true';
    const increase = t('overview.provider-increase-evidence', {
      value: `${row.increase_percentage > 0 ? '+' : ''}${number(row.increase_percentage)}`,
    });
    item.append(link, element('span', `${t('source.name.google-trends')} · ${observationDateLabel(row.observed_at)} · ${increase}`));
    root.append(item);
  }
}

async function renderDashboardYouTubeTrends() {
  const meta = $('#dashboard-youtube-trends-meta');
  const topRoot = $('#dashboard-youtube-top');
  const risingRoot = $('#dashboard-youtube-rising');
  if (!meta || !topRoot || !risingRoot) return;
  topRoot.replaceChildren();
  risingRoot.replaceChildren();
  meta.textContent = t('common.loading');
  try {
    const response = await getJson('/api/v1/youtube-trends/imports/latest', { locale: getLocale() });
    const item = response?.item;
    if (!item) {
      meta.textContent = t('youtube.no-import');
      topRoot.append(element('li', t('analysis.no-data'), 'analysis-state--empty'));
      risingRoot.append(element('li', t('analysis.no-data'), 'analysis-state--empty'));
      return;
    }
    if (!item || item.delivery_mode !== 'OFFICIAL_CSV_IMPORT' || item.automatic_fetch !== false) {
      throw new Error(t('youtube.readback-error'));
    }
    const period = item.observation_period || {};
    const fetched = item.fetched_at ? timestamp(item.fetched_at) : t('common.unavailable');
    const coverage = item.coverage || {};
    meta.textContent = t('youtube.meta', {
      geography: item.geography || t('common.unavailable'),
      start: period.start || t('common.unavailable'),
      end: period.end || t('common.unavailable'),
      freshness: fetched,
      top: number(coverage.top_rows),
      rising: number(coverage.rising_rows),
      language: item.language_scope === 'English requested; provider language unfiltered'
        ? t('youtube.english-unfiltered') : t('youtube.language-unknown'),
    });
    const renderRows = (root, rows, section) => {
      const values = (Array.isArray(rows) ? [...rows] : [])
        .sort((left, right) => (left?.[section]?.provider_rank ?? Number.MAX_SAFE_INTEGER)
          - (right?.[section]?.provider_rank ?? Number.MAX_SAFE_INTEGER))
        .slice(0, 8);
      if (!values.length) {
        root.append(element('li', t('analysis.no-data'), 'analysis-state--empty'));
        return;
      }
      for (const row of values) {
        const value = section === 'top'
          ? (Number.isInteger(row.top?.relative_search_interest)
            ? t('youtube.top-evidence', {
              rank: number(row.top.provider_rank),
              value: number(row.top.relative_search_interest),
            })
            : t('common.unavailable'))
          : row.rising?.breakout === true
            ? t('youtube.rising-breakout', { rank: number(row.rising.provider_rank) })
            : Number.isFinite(row.rising?.provider_growth_percent)
              ? t('youtube.rising-evidence', {
                rank: number(row.rising.provider_rank),
                value: (row.rising.provider_growth_percent > 0 ? '+' : '')
                  + number(row.rising.provider_growth_percent),
              }) : t('common.unavailable');
        root.append(element('li', (row.query || t('common.unavailable')) + ' · ' + value));
      }
    };
    renderRows(topRoot, item.queries?.filter((row) => row.top), 'top');
    renderRows(risingRoot, item.queries?.filter((row) => row.rising), 'rising');
  } catch {
    meta.textContent = t('youtube.readback-error');
    topRoot.append(element('li', t('youtube.readback-error'), 'analysis-state--empty'));
    risingRoot.append(element('li', t('youtube.readback-error'), 'analysis-state--empty'));
  }
}

function renderDashboardNewKeywords(summary) {
  const count = $('#dashboard-new-keywords-count');
  const root = $('#dashboard-new-keywords');
  if (!count || !root) return;
  root.replaceChildren();
  if (!summary?.available || !Number.isInteger(summary.total) || summary.total < 0) {
    count.textContent = t('overview.new-keywords-unavailable');
    root.append(element('li', t('analysis.no-data'), 'analysis-state--empty'));
    return;
  }
  count.textContent = t('overview.new-keywords-count', {
    count: number(summary.total), days: number(summary.window_days || 7),
  });
  const rows = Array.isArray(summary.items) ? summary.items : [];
  const validRows = rows.filter(row => row && typeof row.id === 'string'
    && /^[a-f0-9]{64}$/i.test(row.id) && typeof row.keyword === 'string'
    && row.keyword.trim() && typeof row.first_saved_at === 'string');
  if (!validRows.length) {
    root.append(element('li', t('overview.new-keywords-empty'), 'analysis-state--empty'));
    return;
  }
  for (const row of validRows.slice(0, 5)) {
    const item = element('li', null, 'dashboard-recent-keyword');
    const link = element('a', row.keyword.trim());
    link.href = `/keywords?keyword_id=${encodeURIComponent(row.id)}&q=${encodeURIComponent(row.keyword.trim())}`;
    link.dataset.deepRoute = 'true';
    const source = localizedSourceName(row.source);
    item.append(link, element('span', `${source} · ${observationDateLabel(row.first_saved_at)}`));
    root.append(item);
  }
}

function evidenceSourceKey(source, evidence) {
  if (evidence?.data_source === 'GOOGLE_TRENDS') return 'source.name.google-trends';
  return ({
      wikimedia_pageviews_top_per_country: 'source.name.wikimedia',
      google_trends_bulk: 'source.name.google-trends',
      google_trends: 'source.name.google-trends',
      google_trends_youtube_search: 'source.name.youtube-trends',
  })[source];
}

function observationDateLabel(value) {
  return typeof value === 'string' ? date(value.slice(0, 10)) : t('common.unavailable');
}

function renderDashboardHighlight(id, rows, { emptyKey, getTitle, getMeta, getHref, getRoute }) {
  const root = $(`#${id}`);
  if (!root) return;
  root.replaceChildren();
  if (!rows.length) {
    const item = element('li', t(emptyKey), 'analysis-state--empty');
    if (emptyKey === 'overview.summary-unavailable') {
      const retry = element('button', t('overview.retry'), 'text-button');
      retry.type = 'button';
      retry.addEventListener('click', () => void loadDashboardHighlights());
      item.append(' ', retry);
    }
    root.append(item);
    return;
  }
  for (const row of rows) {
    const item = element('li');
    const link = element('a');
    const href = new URL(getHref(row), window.location.href);
    link.href = href.href;
    link.dataset.route = getRoute;
    if (href.pathname !== pathForView(getRoute) || href.search || href.hash) {
      link.dataset.deepRoute = 'true';
    }
    link.append(element('strong', getTitle(row)));
    const meta = getMeta(row);
    if (meta) link.append(element('span', meta));
    item.append(link);
    root.append(item);
  }
}

async function loadDashboardHighlights() {
  const workspace = currentWorkspace();
  if (workspace) {
    const summary = await summarizeWorkspace(workspace.root);
    renderDashboardHighlight('dashboard-collections', summary.collections, {
      emptyKey: 'overview.collections-empty',
      getTitle: (item) => item.name || t('common.unavailable'),
      getMeta: (item) => t('overview.collection-keywords', {
        count: number(summary.memberships.filter((membership) => membership.collection_id === item.id).length),
      }),
      getHref: (item) => `/collections/${encodeURIComponent(item.id)}`,
      getRoute: 'collections',
    });
    renderDashboardHighlight('dashboard-opportunities', summary.product_ideas, {
      emptyKey: 'overview.opportunities-empty',
      getTitle: (item) => item.display?.product_name || item.recommendation?.product_name || item.product_name || t('common.unavailable'),
      getMeta: () => '',
      getHref: (item) => `/products?idea_id=${encodeURIComponent(item.id)}`,
      getRoute: 'products',
    });
    return;
  }
  const sequence = ++dashboardHighlightsSequence;
  for (const id of ['dashboard-collections', 'dashboard-opportunities']) {
    const root = $(`#${id}`);
    root?.replaceChildren(element('li', t('common.loading')));
  }
  const results = await Promise.allSettled([
    getJson('/api/v1/collections?view=highlights', { locale: getLocale() }),
    getJson('/api/v1/ai/product-ideas?limit=5&offset=0', { locale: getLocale() }),
  ]);
  if (sequence !== dashboardHighlightsSequence || state.activeView !== 'overview') return;
  const [collectionsResult, productsResult] = results;
  const collections = collectionsResult.status === 'fulfilled'
    ? (Array.isArray(collectionsResult.value.items) ? collectionsResult.value.items : []).filter((item) => typeof item.id === 'string')
      .sort((a, b) => (b.membership_count || 0) - (a.membership_count || 0)).slice(0, 5)
    : [];
  const products = productsResult.status === 'fulfilled'
    ? (Array.isArray(productsResult.value.items) ? productsResult.value.items : []).slice(0, 5)
    : [];
  renderDashboardHighlight('dashboard-collections', collections, {
    emptyKey: collectionsResult.status === 'fulfilled' ? 'overview.collections-empty' : 'overview.summary-unavailable',
    getTitle: (item) => item.name || t('common.unavailable'),
    getMeta: (item) => t('overview.collection-keywords', { count: number(item.membership_count || 0) }),
    getHref: (item) => `/collections/${encodeURIComponent(item.id)}`,
    getRoute: 'collections',
  });
  renderDashboardHighlight('dashboard-opportunities', products, {
    emptyKey: productsResult.status === 'fulfilled' ? 'overview.opportunities-empty' : 'overview.summary-unavailable',
    getTitle: (item) => item.display?.product_name || item.recommendation?.product_name || t('common.unavailable'),
    getMeta: () => '',
    getHref: (item) => `/products?idea_id=${encodeURIComponent(item.id)}`,
    getRoute: 'products',
  });
}

async function loadAnalytics(preloadedData = null, { includeDetails = true } = {}) {
  const workspace = currentWorkspace();
  if (workspace) {
    try {
      const summary = await summarizeWorkspace(workspace.root);
      const classified = summary.keywords.filter((item) =>
        typeof item.classification_status === 'string'
        && ['CLASSIFIED', 'AMBIGUOUS', 'UNKNOWN'].includes(item.classification_status.toUpperCase()));
      const classifiedCount = classified.filter((item) => item.classification_status.toUpperCase() === 'CLASSIFIED').length;
      $('#metric-records-stored').textContent = number(summary.keyword_count);
      $('#metric-records-stored-note').textContent = getLocale() === 'vi' ? 'Keyword trong workspace' : 'Keywords in workspace';
      $('#metric-topics-found').textContent = number(classifiedCount);
      $('#metric-topics-found-note').textContent = getLocale() === 'vi' ? 'Keyword có phân loại đã lưu' : 'Keywords with saved classification';
      $('#metric-unclassified').textContent = number(Math.max(0, summary.keyword_count - classifiedCount));
      $('#metric-unclassified-note').textContent = getLocale() === 'vi' ? 'Chưa có phân loại đã lưu' : 'Without saved classification';
      const latestFetch = summary.latest_fetch;
      const latestFetchAt = latestFetch?.completed_at || latestFetch?.run_at || latestFetch?.started_at;
      const received = latestFetch?.received_record_count ?? latestFetch?.available;
      $('#metric-last-fetch').textContent = latestFetchAt ? compactTimestamp(latestFetchAt) : '—';
      $('#metric-last-fetch-note').textContent = latestFetch
        ? `${localizedStatus('status.', latestFetch.outcome_status || latestFetch.status || 'UNKNOWN')} · ${latestFetch.data_mode || 'UNKNOWN'}`
        : (getLocale() === 'vi' ? 'Chưa có Fetch được lưu trong workspace' : 'No saved workspace Fetch');
      $('#metric-records-returned').textContent = Number.isFinite(received) ? number(received) : '—';
      $('#metric-records-returned-note').textContent = getLocale() === 'vi'
        ? `${summary.fetch_run_count} lần Fetch đã lưu · ${summary.source_observation_count} quan sát nguồn`
        : `${summary.fetch_run_count} saved Fetch runs · ${summary.source_observation_count} source observations`;
      const workspaceAnalytics = {
        view: 'workspace', keyword_totals: summary.keyword_totals,
        source_volume: summary.source_volume,
        algorithm_distribution: summary.algorithm_distribution,
        algorithm_effectiveness: summary.algorithm_effectiveness,
        source_operations: summary.source_operations,
        multi_source_coverage: summary.multi_source_coverage,
        observations_over_time: summary.observations_over_time,
      };
      state.analytics = workspaceAnalytics;
      renderDashboardSourceCoverage(summary.source_volume);
      renderDashboardIndustryDistribution([]);
      renderDataTable($('#analysis-source-volume'),
        [t('analysis.source'), t('analysis.keyword-count'), t('analysis.period')],
        summary.source_volume.map(row => [localizedSourceName(row.source), number(row.keywords),
          `${row.first_seen ? date(row.first_seen) : '—'} – ${row.last_seen ? date(row.last_seen) : '—'}`]),
        t('analysis.source-volume-note'));
      renderCountChart($('#analysis-source-volume-chart'), summary.source_volume, 'source', 'keywords', 'analysis.source-volume-title');
      renderDataTable($('#analysis-source-roles'), [t('analysis.source'), t('analysis.measurement'),
        t('analysis.keyword-count'), t('analysis.geography-count'), t('analysis.data-mode'),
        t('analysis.observed'), t('analysis.unavailable'), t('analysis.period')],
      summary.metric_profiles.map(profile => [localizedSourceName(profile.source_id),
        `${profile.metric} (${profile.unit})`, number(profile.keyword_count), number(profile.geography_count),
        profile.data_modes.join(', ') || t('common.unavailable'), number(profile.observed_values),
        number(profile.unavailable_values), `${profile.first_seen ? date(profile.first_seen) : '—'} – ${profile.last_seen ? date(profile.last_seen) : '—'}`]),
      getLocale() === 'vi'
        ? 'Metric và unit được giữ riêng; số quan sát không được quy đổi thành nhu cầu.'
        : 'Metrics and units stay separate; observation counts are not demand estimates.');
      renderDataTable($('#analysis-algorithms'), [t('analysis.algorithm'), t('analysis.result-state'), t('analysis.count')],
        summary.algorithm_distribution.map(row => [localizedAlgorithmName(row.algorithm_id),
          translatedAlgorithmCode('result', row.status), number(row.count)]), t('analysis.algorithm-distribution-note'));
      renderAlgorithmDistributionChart(summary.algorithm_distribution.filter(row =>
        ['COMPLETED', 'INSUFFICIENT_DATA', 'SKIPPED', 'FAILED'].includes(row.status)));
      const effectiveness = summary.algorithm_effectiveness;
      renderDataTable($('#analysis-effectiveness'), [t('analysis.evaluation'), t('analysis.reason')],
        [[translatedAlgorithmCode('evaluation', effectiveness.status), t('analysis.no-comparable-evaluation')]],
        t('analysis.effectiveness-note'));
      renderDataTable($('#analysis-source-operations'), [t('analysis.fetch-time'), t('analysis.source'),
        t('analysis.result-state'), t('analysis.records')],
      summary.source_operations.flatMap(run => (run.source_manifest || []).map(source => [
        run.completed_at || run.run_at || run.started_at ? timestamp(run.completed_at || run.run_at || run.started_at) : '—',
        localizedSourceName(source.source_id), localizedStatus('status.', source.status || run.status),
        source.record_count == null ? '—' : number(source.record_count),
      ])), t('analysis.source-operations-note'));
      renderSourceOperationsChart(summary.source_operations);
      renderDataTable($('#analysis-coverage'), [t('analysis.source'), t('analysis.keyword-count'), t('analysis.period')],
        summary.multi_source_coverage.sources.map(row => [localizedSourceName(row.source), number(row.keywords),
          `${row.first_seen ? date(row.first_seen) : '—'} – ${row.last_seen ? date(row.last_seen) : '—'}`]),
        summary.multi_source_coverage.status === 'INSUFFICIENT_SOURCES'
          ? t('analysis.coverage-insufficient') : t('analysis.coverage-caveat'));
      renderAnalysisHistoryFilters(workspaceAnalytics);
      renderFilteredAnalysisHistory(workspaceAnalytics);
    } catch (error) {
      for (const id of ['metric-records-stored', 'metric-topics-found', 'metric-unclassified', 'metric-last-fetch']) {
        const value = $('#' + id);
        if (value) value.textContent = '—';
      }
      const root = $('#analysis-source-volume');
      if (root) root.replaceChildren(element('p', getErrorMessage(error, 'analysis.error')));
    }
    return;
  }
  const sequence = ++analyticsSequence;
  try {
    const data = preloadedData ?? await getJson('/api/v1/analytics/overview', { locale: getLocale() });
    if (sequence !== analyticsSequence) return;
    state.analytics = data;
    const totals = data.keyword_totals || {};
    $('#metric-records-stored').textContent = number(totals.unique);
    $('#metric-records-stored-note').textContent = t('analysis.unique-keywords');
    $('#metric-topics-found').textContent = number(totals.classified);
    $('#metric-topics-found-note').textContent = t('analysis.classified-keywords');
    $('#metric-unclassified').textContent = number(totals.unclassified);
    $('#metric-unclassified-note').textContent = t('analysis.unclassified-breakdown',{ambiguous:number(totals.ambiguous),unknown:number(totals.unknown)});
    renderDashboardSourceCoverage(data.source_volume);
    renderDashboardIndustryDistribution(data.industry_distribution);
    if (data.keywords) {
      renderDashboardRecentKeywords(data.keywords);
      renderDashboardProviderGrowth(data.keywords);
    }
    const successful = data.last_successful_fetch;
    const lastFetchAt = successful?.created_at || successful?.fetched_at;
    if (lastFetchAt) {
      $('#metric-last-fetch').textContent = compactTimestamp(lastFetchAt);
      $('#metric-last-fetch-note').textContent = t('analysis.latest-fetch-status', {
        status: localizedStatus('status.', successful.status || 'UNKNOWN'),
      })
        + ' · ' + t('analysis.fetch-age',{age:formatAge(successful.age_seconds)});
    }
    // The Overview tab already has its persisted summary. Defer the larger
    // analysis tables and charts until the user opens the Analysis tab.
    if (!includeDetails) return;
    renderDataTable($('#analysis-source-volume'), [t('analysis.source'), t('analysis.keyword-count'), t('analysis.period')],
      (data.source_volume || []).map(row => [localizedSourceName(row.source), number(row.keywords), `${row.first_seen || '—'} – ${row.last_seen || '—'}`]), t('analysis.source-volume-note'));
    renderCountChart($('#analysis-source-volume-chart'), data.source_volume || [], 'source', 'keywords', 'analysis.source-volume-title');
    renderAnalysisHistoryFilters(data);
    renderDataTable($('#analysis-source-roles'), [t('analysis.source'), t('analysis.source-role'),
      t('analysis.measurement'), t('analysis.keyword-count'), t('analysis.verification-count'),
      t('analysis.persisted-methods'), t('analysis.scope-limits')], (data.source_roles || []).map(profile => [
      profile.source_id === 'google_trends_bulk'
        ? t('analysis.source-role-name.google') : localizedSourceName(profile.source_id),
      t(`analysis.source-role.${profile.role}`),
      t(`analysis.measurement.${profile.measurement}`),
      profile.keyword_records == null ? t('common.unavailable') : number(profile.keyword_records),
      profile.verification_candidate_records == null ? t('common.unavailable') : number(profile.verification_candidate_records),
      profile.persisted_algorithm_ids?.length
        ? profile.persisted_algorithm_ids.map(localizedAlgorithmName).join(', ')
        : t('analysis.no-persisted-methods'),
      [profile.market_scope, ...(profile.limitations || []).map(code => {
        const key = `analysis.source-limit.${code}`;
        const translated = t(key);
        return translated === key ? code.replaceAll('_', ' ').toLowerCase() : translated;
      })].filter(Boolean).join(' · '),
    ]), t('analysis.source-role-note'));
    renderDataTable($('#analysis-algorithms'), [t('analysis.algorithm'), t('analysis.result-state'), t('analysis.count')],
      (data.algorithm_distribution || []).map(row => [localizedAlgorithmName(row.algorithm_id), translatedAlgorithmCode('result', row.status), number(row.count)]), t('analysis.algorithm-distribution-note'));
    renderAlgorithmDistributionChart(data.algorithm_distribution || []);
    const effectivenessStatus=data.algorithm_effectiveness?.status || 'NOT_YET_EVALUATED';
    renderDataTable($('#analysis-effectiveness'), [t('analysis.evaluation'), t('analysis.reason')],
      [[translatedAlgorithmCode('evaluation',effectivenessStatus), effectivenessStatus==='NOT_YET_EVALUATED'
        ? t('analysis.no-comparable-evaluation') : (data.algorithm_effectiveness?.reason || t('analysis.no-comparable-evaluation'))]], t('analysis.effectiveness-note'));
    renderDataTable($('#analysis-source-operations'), [t('analysis.fetch-time'), t('analysis.source'), t('analysis.result-state'), t('analysis.records')],
      (data.source_operations || []).flatMap(run => (run.source_manifest || []).map(source => [run.fetched_at ? timestamp(run.fetched_at) : '—', localizedSourceName(source.source_id), localizedStatus('status.',source.status || run.status), source.accepted_records ?? source.record_count ?? '—'])), t('analysis.source-operations-note'));
    renderSourceOperationsChart(data.source_operations || []);
    renderDataTable($('#analysis-coverage'), [t('analysis.source'), t('analysis.keyword-count'), t('analysis.period')],
      (data.multi_source_coverage?.sources || []).map(row => [localizedSourceName(row.source), number(row.keywords), `${row.first_seen || '—'} – ${row.last_seen || '—'}`]),
      data.multi_source_coverage?.status === 'INSUFFICIENT_SOURCES' ? t('analysis.coverage-insufficient') : t('analysis.coverage-caveat'));
    renderFilteredAnalysisHistory(data);
  } catch (error) {
    if (sequence !== analyticsSequence) return;
    for (const id of ['metric-records-stored','metric-topics-found','metric-unclassified','metric-last-fetch']) {
      const value=$('#'+id),note=$('#'+id+'-note');
      if(value)value.textContent='—';
      if(note)note.textContent=getErrorMessage(error,'analysis.error');
    }
    renderDashboardSourceCoverage(null);
    renderDashboardIndustryDistribution(null);
    renderAnalysisHistoryFilters(null);
    renderFilteredAnalysisHistory(null);
    for (const id of ['analysis-source-volume','analysis-source-roles','analysis-algorithms','analysis-effectiveness','analysis-source-operations','analysis-coverage','analysis-history']) {
      const root = $('#' + id); if (root) root.replaceChildren(element('p', getErrorMessage(error, 'analysis.error')));
    }
    for (const id of ['analysis-source-volume-chart','analysis-algorithm-chart','analysis-operations-chart','analysis-coverage-chart','analysis-history-chart']) {
      const root = $('#' + id); if (root) root.replaceChildren();
    }
  }
}

function renderCachedDashboardSummary(summary, unavailable = false) {
  const notice = $('#dashboard-cache-state');
  if (!summary || !notice) return;
  $('#metric-records-stored').textContent = number(summary.unique);
  $('#metric-records-stored-note').textContent = t('analysis.unique-keywords');
  $('#metric-topics-found').textContent = number(summary.classified);
  $('#metric-topics-found-note').textContent = t('analysis.classified-keywords');
  $('#metric-unclassified').textContent = number(summary.unclassified);
  $('#metric-unclassified-note').textContent = t('analysis.unclassified-breakdown', {
    ambiguous: number(summary.ambiguous), unknown: number(summary.unknown),
  });
  $('#metric-last-fetch').textContent = summary.lastFetch ? compactTimestamp(summary.lastFetch) : '—';
  $('#metric-last-fetch-note').textContent = t('dashboard.cached-summary');
  notice.hidden = false;
  notice.textContent = t(unavailable ? 'dashboard.cached-unavailable' : 'dashboard.cached-refreshing', {
    time: compactTimestamp(summary.cachedAt),
  });
}

async function loadDashboardBootstrap() {
  if (!datasetFiltersAreValid()) return null;
  const query = currentDatasetQuery().toString();
  try {
    const data = await getJson('/api/v1/dashboard/bootstrap?' + query, { locale: getLocale() });
    recordBackendProbe('dashboard', true);
    if (!data?.analytics || !data?.keywords) throw new Error(t('analysis.error'));
    state.persistedDataset = data.item || null;
    state.persistedDatasetAvailable = Boolean(data.item);
    if (data.keywords) {
      renderDashboardRecentKeywords(data.keywords);
      renderDashboardProviderGrowth(data.keywords);
    }
    renderDashboardNewKeywords(data.new_keywords);
    renderDatasetFilterAvailability();
    if (data.item) {
      renderPersistedDataset(data.item);
    }
    else renderAnalysisSourceVolume(null);
    void renderDashboardYouTubeTrends();
    if (state.activeRoute?.tab !== 'analysis') {
      await loadAnalytics(data.analytics, { includeDetails: false });
    }
    try { saveDashboardSummary(sessionStorage, data.analytics); } catch { /* Storage may be unavailable. */ }
    state.cachedDashboardSummary = null;
    $('#dashboard-cache-state').hidden = true;
    if (query === currentDatasetQuery().toString()) await loadKeywords(data.keywords);
    return data;
  } catch (error) {
    recordBackendProbe('dashboard', false, error?.body?.detail?.code || null);
    if (state.cachedDashboardSummary) renderCachedDashboardSummary(state.cachedDashboardSummary, true);
    setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'), 'error');
    return null;
  }
}

function loadDashboardView() {
  const workspace = currentWorkspace();
  state.workspaceMode = Boolean(workspace);
  if (workspace) {
    return summarizeWorkspace(workspace.root).then((summary) => {
      state.workspaceSummary = summary;
      state.workspaceSummaryId = workspace.workspace_id;
      const classifiedCount = summary.keywords.filter((item) =>
        item.classification_status?.toUpperCase?.() === 'CLASSIFIED').length;
      $('#metric-records-stored').textContent = number(summary.keyword_count);
      $('#metric-records-stored-note').textContent = getLocale() === 'vi' ? 'Keyword trong workspace' : 'Keywords in workspace';
      $('#metric-topics-found').textContent = number(classifiedCount);
      $('#metric-topics-found-note').textContent = getLocale() === 'vi' ? 'Keyword có phân loại đã lưu' : 'Keywords with saved classification';
      $('#metric-unclassified').textContent = number(Math.max(0, summary.keyword_count - classifiedCount));
      $('#metric-unclassified-note').textContent = getLocale() === 'vi' ? 'Chưa có phân loại đã lưu' : 'Without saved classification';
      const latestFetch = summary.latest_fetch;
      const received = latestFetch?.received_record_count ?? latestFetch?.available;
      $('#metric-records-returned').textContent = Number.isFinite(received) ? number(received) : '—';
      $('#metric-records-returned-note').textContent = latestFetch
        ? `${localizedStatus('status.', latestFetch.outcome_status || latestFetch.status || 'UNKNOWN')} · ${latestFetch.data_mode || 'UNKNOWN'}`
        : (getLocale() === 'vi' ? 'Chưa có Fetch được lưu trong workspace' : 'No saved workspace Fetch');
      $('#metric-active-sources').textContent = number(summary.source_counts.filter((item) => item.source_id !== 'UNKNOWN_SOURCE').length);
      $('#metric-active-sources-note').textContent = getLocale() === 'vi' ? 'Nguồn có record đã lưu' : 'Sources with saved records';
      const lastFetchAt = latestFetch?.completed_at || latestFetch?.run_at || latestFetch?.started_at;
      $('#metric-last-fetch').textContent = lastFetchAt ? compactTimestamp(lastFetchAt) : '—';
      $('#metric-last-fetch-note').textContent = latestFetch
        ? `${localizedStatus('status.', latestFetch.outcome_status || latestFetch.status || 'UNKNOWN')} · ${latestFetch.data_mode || 'UNKNOWN'}`
        : (getLocale() === 'vi' ? 'Chưa có Fetch được lưu trong workspace' : 'No saved workspace Fetch');
      const dashboardKeywords = summary.keywords.map((item) => ({
        ...item,
        source: item.source_id,
        observed_at: item.observation_date || item.observed_at,
      }));
      renderDashboardRecentKeywords({ items: dashboardKeywords });
      renderDashboardProviderGrowth({ items: dashboardKeywords });
      renderDashboardNewKeywords({ available: false });
      renderDashboardSourceCoverage(summary.source_counts.map((item) => ({
        source: item.source_id,
        keywords: item.records,
        last_seen: summary.keywords.filter((keyword) => keyword.source_id === item.source_id)
          .map((keyword) => keyword.observation_date || keyword.observed_at || '')
          .sort().at(-1) || null,
      })));
      renderDashboardIndustryDistribution([]);
      renderWorkspaceYoutubeTrends(summary.keywords);
      renderDatasetFilterAvailability();
      const notice = $('#dashboard-cache-state');
      if (notice) {
        notice.hidden = false;
        notice.textContent = getLocale() === 'vi'
          ? `Workspace cục bộ · ${summary.youtube_import_count} lần import YouTube · ${summary.algorithm_result_count} kết quả v5 đã lưu · ${summary.report_count} report/job gợi ý · ${summary.source_observation_count} quan sát nguồn.`
          : `Local workspace · ${summary.youtube_import_count} YouTube imports · ${summary.algorithm_result_count} saved v5 results · ${summary.report_count} reports/recommendation jobs · ${summary.source_observation_count} source observations.`;
      }
      if (state.activeNav === 'keywords') void loadKeywords();
      else void loadDashboardHighlights();
      return;
    }).catch((error) => {
      setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'), 'error');
    });
  }
  return loadDashboardBootstrap().then((data) => {
    void loadDashboardHighlights();
    if (!data || !data.item) {
      void startupCapabilities?.then(() => recoverLatestVercelCollectionSnapshot());
    }
  });
}

function renderWorkspaceYoutubeTrends(keywords) {
  const meta = $('#dashboard-youtube-trends-meta');
  const topRoot = $('#dashboard-youtube-top');
  const risingRoot = $('#dashboard-youtube-rising');
  if (!meta || !topRoot || !risingRoot) return;
  const youtube = keywords.filter((item) => item.source_id === 'google_trends_youtube_search');
  const top = youtube.filter((item) => Number.isFinite(item.evidence?.top?.relative_search_interest))
    .sort((a, b) => b.evidence.top.relative_search_interest - a.evidence.top.relative_search_interest);
  const rising = youtube.filter((item) => item.evidence?.rising !== null && item.evidence?.rising !== undefined);
  meta.textContent = getLocale() === 'vi'
    ? `${youtube.length} query đã import thủ công · Top là relative interest; Rising là metric tăng trưởng do provider báo cáo.`
    : `${youtube.length} manually imported queries · Top is relative interest; Rising is provider-reported growth.`;
  const fill = (root, rows, value) => {
    root.replaceChildren();
    if (!rows.length) {
      root.append(element('li', t('analysis.no-data'), 'analysis-state--empty'));
      return;
    }
    for (const item of rows.slice(0, 8)) {
      const line = element('li', null, 'dashboard-recent-keyword');
      const link = element('a', item.keyword || t('common.unavailable'));
      link.href = `/keywords?q=${encodeURIComponent(item.keyword || '')}`;
      link.dataset.route = 'keywords';
      const evidence = value(item);
      line.append(link, element('span', evidence));
      root.append(line);
    }
  };
  fill(topRoot, top, (item) => Number.isInteger(item.evidence.top.provider_rank)
    ? t('youtube.top-evidence', {
      rank: number(item.evidence.top.provider_rank),
      value: number(item.evidence.top.relative_search_interest),
    })
    : `${getLocale() === 'vi' ? 'Top' : 'Top'} · relative interest ${number(item.evidence.top.relative_search_interest)}/100`);
  fill(risingRoot, rising, (item) => item.evidence.rising.breakout === true
    ? t('youtube.rising-breakout', { rank: number(item.evidence.rising.provider_rank) })
    : Number.isFinite(item.evidence.rising.provider_growth_percent)
      ? t('youtube.rising-evidence', {
        rank: number(item.evidence.rising.provider_rank),
        value: `${item.evidence.rising.provider_growth_percent > 0 ? '+' : ''}${number(item.evidence.rising.provider_growth_percent)}`,
      })
      : JSON.stringify(item.evidence.rising));
}

function localizedAlgorithmName(id) {
  const method = state.algorithmCatalog?.algorithms?.find((item) => item.algorithm_id === id);
  const key = `algorithms.name.${String(id || '').toLowerCase()}`;
  const translated = t(key);
  if (translated !== key) return translated;
  return method?.name || id || t('algorithms.unknown-name');
}

function localizedAlgorithmMetadata(item, field) {
  const key=`algorithms.meta.${item.algorithm_id}.${item.version}.${field}`;
  const translated=t(key);
  if(translated!==key)return translated;
  const value=item[field];
  return Array.isArray(value)?value.join(' '):value || t('common.unavailable');
}

function localizedAlgorithmMetric(metric) {
  if(!metric)return t('common.unavailable');
  const key=`algorithms.metric.${String(metric).toLowerCase().replaceAll(' ','_')}`;
  const translated=t(key);
  return translated===key?String(metric).replaceAll('_',' '):translated;
}

function formatWindowRanges(values) {
  const sorted=[...new Set((Array.isArray(values)?values:[]).filter(Number.isInteger))].sort((a,b)=>a-b);
  const ranges=[];
  for(let i=0;i<sorted.length;i++){
    const start=sorted[i];let end=start;
    while(i+1<sorted.length&&sorted[i+1]===end+1)end=sorted[++i];
    ranges.push(start===end?number(start):`${number(start)}–${number(end)}`);
  }
  return ranges.join(', ') || t('common.unavailable');
}

function localizedSourceName(id) {
  const keys = {
    wikimedia_pageviews_top_per_country: 'source.name.wikimedia',
    google_trends_bulk: 'source.name.google-trends',
    google_trends_youtube_search: 'source.name.youtube-trends',
  };
  return keys[id] ? t(keys[id]) : String(id || t('common.unavailable')).replaceAll('_', ' ');
}

function localizedRunType(type) {
  const labels = {
    FETCH: t('runs.type.fetch'),
    MANUAL_ANALYSIS: t('runs.type.manual-analysis'),
    COLLECTION_PROCESSING: t('runs.type.collection-processing'),
    COLLECTION_RECONCILIATION: t('runs.type.collection-reconciliation'),
  };
  return labels[type] || t('common.unavailable');
}

function localizedRunMode(mode) {
  const normalized = String(mode || '').toLowerCase();
  const labels = { live: t('settings.mode.live'), synthetic: t('settings.mode.synthetic'), replay: t('settings.mode.replay') };
  return labels[normalized] || t('common.unavailable');
}

function localizedRunOutcome(run) {
  const codes = {
    SOURCE_COVERAGE_PARTIAL: t('runs.outcome.partial-coverage'),
    SOURCE_PARTIAL: t('runs.outcome.partial-coverage'),
    FETCH_FAILED: t('runs.outcome.fetch-failed'),
    SOURCE_EXECUTION_FAILED: t('runs.outcome.source-failed'),
    SOURCE_NOT_APPROVED: t('runs.outcome.source-not-approved'),
    COLLECTION_PROCESSING_FAILED: t('runs.outcome.collection-failed'),
    FETCH_ABORTED: t('runs.outcome.interrupted'),
    RETRY_OUTSIDE_DEADLINE: t('runs.outcome.retry-deadline'),
    RETENTION_POLICY_UNAVAILABLE: t('runs.outcome.retention-unavailable'),
    RESULT_UNAVAILABLE: t('runs.outcome.result-unavailable'),
    RATE_LIMITED: t('runs.outcome.rate-limited'),
    PROVIDER_RATE_LIMITED: t('runs.outcome.rate-limited'),
  };
  if (codes[run.error_code]) return codes[run.error_code];
  if (run.error_code) return t('runs.outcome.review-details');
  if (Array.isArray(run.quality_flags) && run.quality_flags.length) {
    return t('runs.outcome.quality-notes', { count: number(run.quality_flags.length) });
  }
  return t('runs.outcome.no-notes');
}

function renderCountChart(chart, rows, labelField, valueField, ariaKey) {
  if (!chart) return;
  chart.replaceChildren();
  chart.setAttribute('aria-label', t(ariaKey));
  const valid = rows.filter(row => typeof row[labelField] === 'string' && Number.isFinite(row[valueField]) && row[valueField] >= 0);
  if (!valid.length) { chart.append(element('li', t('analysis.no-data'), 'chart-empty')); return; }
  const maximum = Math.max(1, ...valid.map(row => row[valueField]));
  for (const item of valid.slice(0, 12)) {
    const row = element('li', null, 'chart-row');
    const label = element('span', item[labelField], 'chart-label');
    const track = element('span', null, 'chart-track');
    const bar = element('span', null, 'chart-bar');
    bar.setAttribute('aria-hidden', 'true');
    bar.style.width = `${Math.max(item[valueField] > 0 ? 2 : 0, (item[valueField] / maximum) * 100)}%`;
    track.append(bar);
    const displayLabel = labelField === 'source' ? localizedSourceName(item[labelField]) : item[labelField];
    label.textContent = displayLabel;
    row.append(label, track, element('strong', number(item[valueField]), 'chart-value'));
    row.title = `${displayLabel} · ${number(item[valueField])}`;
    chart.append(row);
  }
}

function renderAlgorithmDistributionChart(rows) {
  const chart = $('#analysis-algorithm-chart');
  if (!chart) return;
  chart.replaceChildren();
  const legendRoot = $('[data-chart-legend="algorithms"]');
  if (legendRoot) legendRoot.replaceChildren();
  chart.setAttribute('aria-label', t('analysis.algorithm-chart-label'));
  const methods = new Map();
  for (const item of rows) {
    if (typeof item.algorithm_id !== 'string' || !Number.isFinite(item.count) || item.count < 0) continue;
    const counts = methods.get(item.algorithm_id) || { COMPLETED: 0, INSUFFICIENT_DATA: 0, SKIPPED: 0, FAILED: 0 };
    if (Object.hasOwn(counts, item.status)) counts[item.status] += item.count;
    methods.set(item.algorithm_id, counts);
  }
  const values = [...methods.entries()];
  if (!values.length) { chart.append(element('li', t('analysis.no-data'), 'chart-empty')); return; }
  for (const status of ['COMPLETED', 'INSUFFICIENT_DATA', 'SKIPPED', 'FAILED']) {
    const legend = element('span', operationStatusLabel(status), 'chart-legend-item');
    legend.prepend(element('i', null, `chart-legend-swatch chart-segment--${status.toLowerCase()}`));
    $('[data-chart-legend="algorithms"]')?.append(legend);
  }
  const maximum = Math.max(1, ...values.map(([, counts]) => Object.values(counts).reduce((sum, value) => sum + value, 0)));
  for (const [id, counts] of values.slice(0, 12)) {
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
    const row = element('li', null, 'chart-row chart-row--stacked');
    const track = element('span', null, 'chart-track chart-track--stacked');
    for (const status of ['COMPLETED', 'INSUFFICIENT_DATA', 'SKIPPED', 'FAILED']) {
      const segment = element('span', null, `chart-bar chart-segment--${status.toLowerCase()}`);
      segment.style.width = `${(counts[status] / maximum) * 100}%`;
      segment.setAttribute('aria-hidden', 'true');
      if (counts[status]) segment.title = `${operationStatusLabel(status)}: ${number(counts[status])}`;
      track.append(segment);
    }
    row.append(element('span', localizedAlgorithmName(id), 'chart-label'), track, element('strong', number(total), 'chart-value'));
    row.setAttribute('aria-label', `${localizedAlgorithmName(id)}: ${['COMPLETED','INSUFFICIENT_DATA','SKIPPED','FAILED'].map(status => `${operationStatusLabel(status)} ${number(counts[status])}`).join(', ')}`);
    chart.append(row);
  }
}

function renderSourceOperationsChart(runs) {
  const chart = $('#analysis-operations-chart');
  const legendRoot = $('[data-chart-legend="operations"]');
  if (!chart) return;
  chart.replaceChildren();
  if (legendRoot) legendRoot.replaceChildren();
  chart.setAttribute('aria-label', t('analysis.operations-chart-label'));
  const sources = new Map();
  for (const run of runs) for (const source of run.source_manifest || []) {
    if (typeof source.source_id !== 'string') continue;
    const rawStatus = String(source.status || run.status || 'UNKNOWN').toUpperCase();
    const status = rawStatus === 'SUCCESS' ? 'COMPLETED' : rawStatus;
    const counts = sources.get(source.source_id) || { COMPLETED: 0, PARTIAL: 0, FAILED: 0, UNAVAILABLE: 0, OTHER: 0 };
    if (Object.hasOwn(counts, status)) counts[status] += 1; else counts.OTHER += 1;
    sources.set(source.source_id, counts);
  }
  const rows = [...sources.entries()];
  if (!rows.length) { chart.append(element('li', t('analysis.no-data'), 'chart-empty')); return; }
  for (const status of ['COMPLETED', 'PARTIAL', 'FAILED', 'UNAVAILABLE', 'OTHER']) {
    const legend = element('span', operationStatusLabel(status), 'chart-legend-item');
    legend.prepend(element('i', null, `chart-legend-swatch chart-segment--${status.toLowerCase()}`));
    legendRoot?.append(legend);
  }
  const statuses = ['COMPLETED','PARTIAL','FAILED','UNAVAILABLE','OTHER'];
  const maximum = Math.max(1, ...rows.map(([, counts]) => Object.values(counts).reduce((sum, value) => sum + value, 0)));
  for (const [sourceId, counts] of rows.slice(0, 8)) {
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
    const row = element('li', null, 'chart-row chart-row--stacked');
    const track = element('span', null, 'chart-track chart-track--stacked');
    for (const status of statuses) {
      const segment = element('span', null, `chart-bar chart-segment--${status.toLowerCase()}`);
      segment.style.width = `${(counts[status] / maximum) * 100}%`;
      segment.setAttribute('aria-hidden', 'true');
      if (counts[status]) segment.title = `${operationStatusLabel(status)}: ${number(counts[status])}`;
      track.append(segment);
    }
    row.append(element('span', localizedSourceName(sourceId), 'chart-label'), track, element('strong', number(total), 'chart-value'));
    row.setAttribute('aria-label', `${localizedSourceName(sourceId)}: ${statuses.map(status => `${operationStatusLabel(status)} ${number(counts[status])}`).join(', ')}`);
    chart.append(row);
  }
}

function operationStatusLabel(status) {
  const labels = {
    COMPLETED: t('analysis.ops.completed'),
    INSUFFICIENT_DATA: t('analysis.ops.insufficient'),
    SKIPPED: t('analysis.ops.skipped'),
    PARTIAL: t('analysis.ops.partial'),
    FAILED: t('analysis.ops.failed'),
    UNAVAILABLE: t('analysis.ops.unavailable'),
    OTHER: t('analysis.ops.other'),
  };
  return labels[status] || labels.OTHER;
}

function renderCoverageHeatmap(rows) {
  const chart = $('#analysis-coverage-chart');
  const legendRoot = $('[data-chart-legend="coverage"]');
  if (!chart) return;
  chart.replaceChildren();
  if (legendRoot) legendRoot.replaceChildren();
  chart.setAttribute('aria-label', t('analysis.coverage-chart-label'));
  const bySource = new Map(); const dates = new Set();
  for (const item of rows) {
    if (typeof item.source !== 'string' || typeof item.observation_date !== 'string') continue;
    dates.add(item.observation_date);
    const source = bySource.get(item.source) || new Map();
    source.set(item.observation_date, {
      observed: Number.isFinite(item.observed) && item.observed >= 0 ? item.observed : null,
      unavailable: Number.isFinite(item.unavailable) && item.unavailable >= 0 ? item.unavailable : null,
    });
    bySource.set(item.source, source);
  }
  const dateList = [...dates].sort().slice(-14);
  const sources = [...bySource.keys()].sort();
  if (!dateList.length || !sources.length) { chart.append(element('p', t('analysis.no-data'), 'chart-empty')); return; }
  for (const [key, className] of [['analysis.observed','coverage-cell--observed'],['analysis.unavailable','coverage-cell--unavailable']]) {
    const legend = element('span', t(key), 'chart-legend-item');
    legend.prepend(element('i', null, `chart-legend-swatch ${className}`));
    legendRoot?.append(legend);
  }
  chart.style.setProperty('--coverage-columns', dateList.length);
  const header = element('div', null, 'coverage-heatmap-row coverage-heatmap-header');
  header.append(element('span', t('analysis.source'), 'coverage-source-label'));
  for (const date of dateList) header.append(element('span', date.slice(5), 'coverage-date'));
  chart.append(header);
  for (const sourceId of sources) {
    const row = element('div', null, 'coverage-heatmap-row');
    row.append(element('span', localizedSourceName(sourceId), 'coverage-source-label'));
    for (const date of dateList) {
      const counts = bySource.get(sourceId).get(date);
      const cell = element('span', '—', 'coverage-cell coverage-cell--missing');
      if (counts) {
        const status = counts.observed === null || counts.unavailable === null
          ? 'incomplete'
          : counts.observed && counts.unavailable ? 'mixed' : counts.observed ? 'observed' : counts.unavailable ? 'unavailable' : 'missing';
        cell.className = `coverage-cell coverage-cell--${status}`;
        cell.textContent = `${number(counts.observed)}/${number(counts.unavailable)}`;
        const label = counts.observed === null || counts.unavailable === null
          ? 'analysis.coverage-cell-incomplete' : 'analysis.coverage-cell';
        cell.title = t(label,{source:localizedSourceName(sourceId),date,observed:number(counts.observed),unavailable:number(counts.unavailable)});
      } else cell.title = t('analysis.coverage-missing-cell',{source:localizedSourceName(sourceId),date});
      cell.setAttribute('aria-label', cell.title);
      row.append(cell);
    }
    chart.append(row);
  }
}

function renderObservationHistoryChart(rows) {
  const chart = $('#analysis-history-chart');
  if (!chart) return;
  chart.replaceChildren();
  chart.setAttribute('aria-label', t('analysis.history-chart-label'));
  const byDate = new Map();
  for (const row of Array.isArray(rows) ? rows : []) {
    if (typeof row.observation_date !== 'string') continue;
    const counts = byDate.get(row.observation_date) || { observed: 0, unavailable: 0, observedComplete: true, unavailableComplete: true };
    if (Number.isFinite(row.observed) && row.observed >= 0) counts.observed += row.observed;
    else counts.observedComplete = false;
    if (Number.isFinite(row.unavailable) && row.unavailable >= 0) counts.unavailable += row.unavailable;
    else counts.unavailableComplete = false;
    byDate.set(row.observation_date, counts);
  }
  const dates = [...byDate.entries()].sort(([left], [right]) => left.localeCompare(right)).slice(-30);
  if (!dates.length) {
    chart.append(element('li', t('analysis.history-empty'), 'chart-empty'));
    return;
  }
  for (const [, counts] of dates) {
    if (!counts.observedComplete) counts.observed = null;
    if (!counts.unavailableComplete) counts.unavailable = null;
  }
  const maximum = Math.max(1, ...dates.map(([, value]) => (value.observed || 0) + (value.unavailable || 0)));
  chart.classList.toggle('pageviews-chart--history', true);
  for (const [date, counts] of dates) {
    const row = element('li', null, 'chart-row');
    const label = element('span', date, 'chart-label');
    const track = element('span', null, 'chart-track chart-track--stacked');
    const observed = element('span', null, 'chart-bar');
    observed.style.width = counts.observed === null ? '0%' : `${(counts.observed / maximum) * 100}%`;
    const unavailable = element('span', null, 'chart-bar chart-bar--unavailable');
    unavailable.style.width = counts.unavailable === null ? '0%' : `${(counts.unavailable / maximum) * 100}%`;
    observed.setAttribute('aria-hidden', 'true');
    unavailable.setAttribute('aria-hidden', 'true');
    track.append(observed, unavailable);
    const value = element('strong', t('analysis.history-chart-value', {
      observed: number(counts.observed), unavailable: number(counts.unavailable),
    }), 'chart-value');
    row.title = `${date} · ${t('analysis.observed')}: ${number(counts.observed)} · ${t('analysis.unavailable')}: ${number(counts.unavailable)}`;
    row.append(label, track, value);
    chart.append(row);
  }
}

function renderAnalysisHistoryFilters(data) {
  const sourceSelect = $('#analysis-source-filter');
  const periodSelect = $('#analysis-period-filter');
  const unavailable = $('#analysis-filters-unavailable');
  const coverage = $('#analysis-filter-coverage');
  if (!sourceSelect || !periodSelect || !unavailable || !coverage) return;
  const rows = Array.isArray(data?.observations_over_time) ? data.observations_over_time : [];
  const sourceIds = [...new Set([
    ...(Array.isArray(data?.source_volume) ? data.source_volume.map((row) => row.source) : []),
    ...rows.map((row) => row.source),
  ].filter((source) => typeof source === 'string' && source.length))].sort();
  const dates = [...new Set(rows.map((row) => row.observation_date)
    .filter((value) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)))].sort();
  sourceSelect.replaceChildren(new Option(t('analysis.all-sources'), ''));
  for (const source of sourceIds) sourceSelect.add(new Option(localizedSourceName(source), source));
  if (!sourceIds.includes(state.analysisHistorySource)) state.analysisHistorySource = '';
  sourceSelect.value = state.analysisHistorySource;
  sourceSelect.disabled = sourceIds.length < 2;
  periodSelect.replaceChildren(new Option(t('analysis.available-window'), 'all'));
  if (dates.length > 1) {
    for (const days of [7, 30, 90]) {
      periodSelect.add(new Option(t(`analysis.period-${days}`), String(days)));
    }
  }
  if (state.analysisHistoryDays !== 'all'
      && ![...periodSelect.options].some((option) => option.value === state.analysisHistoryDays)) {
    state.analysisHistoryDays = 'all';
  }
  periodSelect.value = state.analysisHistoryDays;
  periodSelect.disabled = dates.length < 2;
  const filtersAvailable = !sourceSelect.disabled || !periodSelect.disabled;
  unavailable.hidden = filtersAvailable;
  coverage.textContent = dates.length
    ? t('analysis.filter-coverage', {
      start: date(dates[0]), end: date(dates.at(-1)), sources: number(sourceIds.length),
    }) : t('analysis.no-data');
}

function filteredAnalysisHistoryRows(data) {
  let rows = Array.isArray(data?.observations_over_time) ? [...data.observations_over_time] : [];
  if (state.analysisHistorySource) {
    rows = rows.filter((row) => row.source === state.analysisHistorySource);
  }
  if (state.analysisHistoryDays !== 'all' && rows.length) {
    const latest = rows.map((row) => row.observation_date).filter(Boolean).sort().at(-1);
    const cutoff = new Date(`${latest}T00:00:00Z`);
    cutoff.setUTCDate(cutoff.getUTCDate() - (Number(state.analysisHistoryDays) - 1));
    const cutoffDate = cutoff.toISOString().slice(0, 10);
    rows = rows.filter((row) => typeof row.observation_date === 'string'
      && row.observation_date >= cutoffDate);
  }
  return rows;
}

function renderFilteredAnalysisHistory(data) {
  const rows = filteredAnalysisHistoryRows(data);
  renderCoverageHeatmap(rows);
  renderObservationHistoryChart(rows);
  renderDataTable($('#analysis-history'), [t('analysis.date'), t('analysis.source'), t('analysis.measurement'),
    t('analysis.observed'), t('analysis.unavailable')],
    rows.map((row) => [row.observation_date, localizedSourceName(row.source), `${row.metric} (${row.unit})`,
      number(row.observed), number(row.unavailable)]),
    t('analysis.history-note'));
}

function formatAge(seconds) {
  if (!Number.isFinite(seconds)) return t('common.unavailable');
  if (seconds < 3600) return t('time.age-minutes',{count:Math.floor(seconds/60)});
  if (seconds < 86400) return t('time.age-hours',{count:Math.floor(seconds/3600)});
  return t('time.age-days',{count:Math.floor(seconds/86400)});
}

async function loadRuntimeStatus() {
  const root=$('#settings-runtime-details'); if (!root) return;
  try {
    const data=await getJson('/api/v1/runtime',{locale:getLocale()});
    const l=data.llm || {}; const s=data.scheduler || {};
    setSettingsScheduleAvailable(Boolean(s.enabled && s.worker_running));
    root.replaceChildren();
    const fields=[
      [t('settings.llm-state'),l.status], [t('settings.ai-usage'),l.usage_instrumented ? t('settings.measured') : t('settings.not-measured')],
    ];
    for(const [label,value] of fields){const row=element('div');row.append(element('dt',label),element('dd',value ?? t('common.unavailable')));root.append(row);}
    const systemRoot=$('#settings-system-details');
    if(systemRoot){
      const system=data.system || {}; const storage=data.storage || {};
      const profileLabels={local:t('settings.profile.local'),test:t('settings.profile.test'),vercel:t('settings.profile.vercel')};
      const modeLabels={live:t('settings.mode.live'),synthetic:t('settings.mode.synthetic'),replay:t('settings.mode.replay')};
      const systemFields=[
        [t('settings.system-status'),system.status?t(system.status==='AVAILABLE'?'settings.system-available':'settings.system-unavailable'):t('common.unavailable')],
        [t('settings.environment'),profileLabels[system.environment_profile]||t('common.unavailable')],
        [t('settings.execution-mode'),modeLabels[system.run_mode]||t('common.unavailable')],
        [t('settings.source-count'),number(system.configured_sources)],
        [t('settings.storage-status'),storage.status?t(storage.status==='AVAILABLE'?'settings.system-available':'settings.system-unavailable'):t('common.unavailable')],
        [t('settings.storage-engine'),storage.engine==='SQLITE'?'SQLite':t('common.unavailable')],
        [t('settings.storage-integrity'),storage.integrity?t(storage.integrity==='OK'?'settings.integrity-ok':'settings.integrity-check'):t('common.unavailable')],
        [t('settings.storage-records'),number(storage.keyword_records)],
        [t('settings.storage-size'),formatBytes(storage.database_size_bytes)],
        [t('settings.storage-access'),typeof storage.read_only==='boolean'?t(storage.read_only?'settings.read-only':'settings.read-write-configured'):t('common.unavailable')],
      ];
      systemRoot.replaceChildren();
      for(const [label,value] of systemFields){const row=element('div');row.append(element('dt',label),element('dd',value));systemRoot.append(row);}
    }
    const schedulerStatus=$('#settings-scheduler-status');
    schedulerStatus.textContent=t(s.worker_running?'settings.scheduler-running':'settings.scheduler-disabled');
    schedulerStatus.classList.toggle('pill--green',Boolean(s.worker_running));
    schedulerStatus.classList.toggle('pill--gray',!s.worker_running);
    $('#settings-scheduler-reason').textContent=t(s.worker_running?'settings.scheduler-running-help':s.enabled?'settings.scheduler-configured-help':'settings.scheduler-help');
    await loadSchedulerList();
  } catch(error) {
    setSettingsScheduleAvailable(false);
    root.replaceChildren(element('div',getErrorMessage(error,'settings.runtime-error')));
  }
}

async function loadSchedulerList() {
  const root=$('#settings-schedules'); if(!root)return;
  const sequence=++schedulerListSequence;
  root.replaceChildren();
  try {
    const data=await getJson('/api/v1/scheduler');
    if(sequence!==schedulerListSequence)return;
    const form=$('#settings-schedule-form');
    const canToggle=Boolean(data.enabled&&data.worker_running);
    const items=Array.isArray(data.items)?data.items:[];
    if(!items.length){root.append(element('li',t('settings.scheduler-no-items'),'schedule-empty'));}
    for(const item of items){
      const card=element('li',null,'schedule-item');
      const heading=element('div',null,'schedule-item-heading');
      heading.append(element('strong',item.name || t('common.unavailable')),
        element('span',t(item.enabled?'settings.schedule-enabled':'settings.schedule-disabled'),'pill '+(item.enabled?'pill--green':'pill--gray')));
      const edit=element('button',t('settings.schedule-edit'),'button button-secondary schedule-edit');
      edit.type='button';edit.addEventListener('click',()=>beginScheduleEdit(item));heading.append(edit);
      const details=element('dl',null,'schedule-item-details');
      const values=[
        [t('settings.schedule-frequency'),t(item.frequency==='WEEKLY'?'settings.schedule-weekly':'settings.schedule-daily')],
        [t('settings.schedule-timezone'),item.timezone],
        [t('settings.schedule-next'),item.enabled?formatScheduleTime(item.next_run_at,item.timezone):t('settings.schedule-not-enabled')],
        [t('settings.schedule-last'),item.last_run_at?`${formatScheduleTime(item.last_run_at,item.timezone)} · ${localizedStatus('status.',item.last_status || 'UNKNOWN')}`:t('common.unavailable')],
        [t('settings.schedule-missed'),number(item.missed_runs || 0)],
      ];
      for(const [label,value] of values){const row=element('div');row.append(element('dt',label),element('dd',value));details.append(row);}
      const action=element('button',t(item.enabled?'settings.schedule-disable':'settings.schedule-enable'),'button button-secondary schedule-action');
      action.type='button';action.disabled=item.enabled?false:!canToggle;action.addEventListener('click',async()=>{
        try{await protectedScheduleRequest(`/api/v1/scheduler/${encodeURIComponent(item.id)}`,'PATCH',{enabled:!item.enabled});await loadSchedulerList();setScheduleFeedback(t('settings.schedule-updated'));}
        catch(error){setScheduleFeedback(error.message || t('settings.schedule-action-failed'));}
      });
      card.append(heading,details,action);root.append(card);
    }
    if(items.length&&!canToggle)root.append(element('li',t(data.enabled?'settings.schedule-worker-stopped':'settings.schedule-global-off'),'schedule-empty'));
    if(form){form.querySelector('[name="name"]').disabled=false;form.querySelector('[name="frequency"]').disabled=false;form.querySelector('[name="timezone"]').disabled=false;form.querySelector('[name="time"]').disabled=false;}
  } catch {
    if(sequence!==schedulerListSequence)return;
    root.append(element('li',t('settings.scheduler-list-unavailable'),'schedule-empty'));
  }
}

function setScheduleFeedback(message){const target=$('#settings-schedule-feedback');if(target)target.textContent=message;}

function beginScheduleEdit(item){
  const form=$('#settings-schedule-form');
  schedulerEditId=item.id;
  form.elements.namedItem('name').value=item.name||'';
  form.elements.namedItem('frequency').value=item.frequency;
  form.elements.namedItem('timezone').value=item.timezone;
  form.elements.namedItem('time').value=String(item.hour).padStart(2,'0')+':'+String(item.minute).padStart(2,'0');
  form.querySelector('[type="submit"]').textContent=t('settings.schedule-update');
  $('#settings-schedule-cancel').hidden=false;
  setScheduleFeedback('');
  form.scrollIntoView({behavior:'smooth',block:'start'});
  form.elements.namedItem('name').focus();
}

function cancelScheduleEdit(){
  schedulerEditId=null;
  const form=$('#settings-schedule-form');
  form.reset();
  form.elements.namedItem('timezone').value=Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Ho_Chi_Minh';
  form.querySelector('[type="submit"]').textContent=t('settings.schedule-create');
  $('#settings-schedule-cancel').hidden=true;
  setScheduleFeedback('');
}

async function protectedScheduleRequest(path,method,body){
  const form=$('#settings-schedule-form');
  const key=form?.elements.namedItem('operator-key');
  const token=key?.value.trim()||'';
  if(token.length<24){setScheduleFeedback(t('settings.schedule-key-required'));key?.focus();throw new Error(t('settings.schedule-key-required'));}
  try{
    return await requestJson(path,{method,body,locale:getLocale(),headers:{Authorization:`Bearer ${token}`}});
  }catch(error){
    if(error.status===401){setScheduleFeedback(t('settings.schedule-auth-failed'));throw new Error(t('settings.schedule-auth-failed'));}
    throw error;
  }finally{if(key)key.value='';}
}

function initializeScheduleForm(){
  const form=$('#settings-schedule-form');if(!form)return;
  const timezone=form.elements.namedItem('timezone');
  timezone.value=Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Ho_Chi_Minh';
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    if(!form.reportValidity())return;
    const [hour,minute]=form.elements.namedItem('time').value.split(':').map(Number);
    const body={name:form.elements.namedItem('name').value.trim(),frequency:form.elements.namedItem('frequency').value,
      timezone:timezone.value.trim(),hour,minute};
    try{
      const editId=schedulerEditId;
      await protectedScheduleRequest(editId?'/api/v1/scheduler/'+encodeURIComponent(editId):'/api/v1/scheduler',editId?'PATCH':'POST',body);
      if(editId)cancelScheduleEdit();
      else form.elements.namedItem('name').value='';
      setScheduleFeedback(t(editId?'settings.schedule-updated':'settings.schedule-created-disabled'));
      await loadSchedulerList();
    }catch(error){setScheduleFeedback(error.message||t('settings.schedule-create-failed'));}
  });
}

function formatScheduleTime(value,timezone) {
  const date=new Date(value);
  if(!Number.isFinite(date.getTime()))return t('common.unavailable');
  try { return new Intl.DateTimeFormat(getLocale()==='vi'?'vi-VN':'en-US',{dateStyle:'medium',timeStyle:'short',timeZone:timezone}).format(date); }
  catch { return t('common.unavailable'); }
}

function formatBytes(value) {
  if(!Number.isFinite(value)||value<0)return t('common.unavailable');
  if(value<1024)return `${number(value)} B`;
  const units=['KB','MB','GB'];let size=value/1024,index=0;
  while(size>=1024&&index<units.length-1){size/=1024;index+=1;}
  return `${new Intl.NumberFormat(getLocale()==='vi'?'vi-VN':'en-US',{maximumFractionDigits:1}).format(size)} ${units[index]}`;
}

function announce(message, error = false) {
  setNotice('#global-notice', message, error ? 'error' : 'warning');
}

function getErrorMessage(error, fallbackKey) {
  return error && typeof error.message === 'string' ? error.message : t(fallbackKey);
}

const FETCH_BLOCK_MESSAGES = {
  FEATURE_DISABLED: 'fetch.disabled',
  POLICY_MISMATCH: 'fetch.policy-mismatch',
  LIVE_FETCH_NOT_APPROVED: 'fetch.live-not-approved',
  READ_ONLY_DEPLOYMENT: 'fetch.read-only',
  CLOUD_STORAGE_NOT_ALLOWED: 'fetch.not-enabled',
  OFFLINE_FAKE_STORAGE_REQUIRED: 'fetch.offline-unavailable',
  OFFLINE_FIXTURE_ADAPTER_REQUIRED: 'fetch.offline-unavailable',
  SYNTHETIC_RUNTIME_UNAVAILABLE: 'fetch.offline-unavailable',
  ADMISSION_STATE_UNAVAILABLE: 'fetch.offline-unavailable',
  MULTI_PROCESS_RUNTIME_UNSUPPORTED: 'fetch.multi-process-unavailable',
  SOURCE_NOT_ENABLED: 'fetch.source-unavailable',
  FETCH_ALREADY_RUNNING: 'fetch.busy',
  PUBLIC_FETCH_RATE_LIMITED: 'fetch.rate-limited',
  RUN_COOLDOWN_ACTIVE: 'fetch.rate-limited',
};

const FETCH_STATE_MESSAGES = {
  submitting: 'fetch.submitting',
  queued: 'fetch.queued',
  running: 'fetch.running',
  completed: 'fetch.completed',
  partial: 'fetch.partial',
  failed: 'fetch.failed',
  aborted: 'fetch.aborted',
  'rate-limited': 'fetch.rate-limited',
  'busy-error': 'fetch.busy',
  retryable: 'fetch.retryable',
  'submission-rejected': 'fetch.submission-rejected',
  'poll-limit': 'fetch.poll-limit',
  'poll-retrying': 'fetch.poll-retrying',
  'poll-error': 'fetch.poll-error',
  'recovery-available': 'fetch.recovery-available',
  'auto-resuming': 'fetch.auto-resuming',
  'retry-wait': 'fetch.retry-waiting',
  expired: 'fetch.expired',
  'cache-only-unavailable': 'fetch.cache-only-unavailable',
};
const FETCH_SOURCE_LABELS = {
  wikimedia_pageviews_top_per_country: 'fetch.source.wikimedia',
  google_trends_bulk: 'fetch.source.google',
};
function renderFetchSourceOutcomes(fetchStatus) {
  const progress = normalizeFetchProgress(fetchStatus);
  if (!progress || (!progress.selectedSources.length && !progress.outcomes.length)) return null;
  const outcomes = new Map(progress.outcomes.map((item) => [item.sourceId, item.value]));
  const order = new Map((state.capabilities?.sources || []).map((source, index) => [source.source_id, index]));
  const sourceIds = [...new Set([...progress.selectedSources, ...outcomes.keys()])]
    .sort((left, right) => (order.get(left) ?? Number.MAX_SAFE_INTEGER)
      - (order.get(right) ?? Number.MAX_SAFE_INTEGER) || left.localeCompare(right));
  const list = document.createElement('ul');
  list.className = 'fetch-source-outcomes';
  for (const sourceId of sourceIds) {
    const source = outcomes.get(sourceId);
    const coverage = source?.coverage && typeof source.coverage === 'object'
      ? source.coverage : {};
    const statusKey = `fetch.source-status.${source?.status || ''}`;
    const errorKey = `fetch.source-error.${source?.error_code || ''}`;
    const fields = [];
    if (source) {
      fields.push(t(statusKey) !== statusKey ? t(statusKey) : t('source.status-unknown'));
      if (source.phase) {
        const phaseKey = `fetch.source-phase.${source.phase}`;
        const phase = t(phaseKey) !== phaseKey ? t(phaseKey) : null;
        if (phase) fields.push(t('fetch.source-phase-label', { phase }));
      }
      if (source.delivery_state) {
        const deliveryKey = `fetch.delivery.${source.delivery_state}`;
        fields.push(t(deliveryKey) !== deliveryKey ? t(deliveryKey) : source.delivery_state);
      }
      if (Number.isSafeInteger(source.record_count) && source.record_count >= 0) {
        fields.push(t('fetch.source-record-count', { count: number(source.record_count) }));
      }
      if (source.error_code) {
        fields.push(t(errorKey) !== errorKey ? t(errorKey) : t('fetch.source-error-unknown'));
      }
      const technicalDetails = [];
      const requestCount = Number.isSafeInteger(source.provider_request_count)
        ? source.provider_request_count : coverage.provider_request_count;
      if (Number.isSafeInteger(requestCount) && requestCount >= 0) {
        technicalDetails.push(t('fetch.source-request-count', { count: number(requestCount) }));
      }
      const observedAt = coverage.source_fetched_at || coverage.fetched_at
        || coverage.provider_data_at || coverage.cache_fetched_at;
      if (typeof observedAt === 'string') {
        technicalDetails.push(t('fetch.source-observation-time', { time: timestamp(observedAt) }));
      }
      if (typeof coverage.cache_delivery_at === 'string') {
        technicalDetails.push(t('fetch.source-cache-delivery-time', {
          time: timestamp(coverage.cache_delivery_at),
        }));
      }
      if (typeof coverage.cache_freshness === 'string') {
        const freshnessKey = `fetch.delivery.${coverage.cache_freshness}`;
        const freshness = t(freshnessKey) !== freshnessKey ? t(freshnessKey) : coverage.cache_freshness;
        technicalDetails.push(t('fetch.source-freshness', { state: freshness }));
      }
      if (typeof coverage.next_eligible_at === 'string') {
        technicalDetails.push(t('fetch.source-next-refresh', {
          time: timestamp(coverage.next_eligible_at),
        }));
      }
      const diagnostic = coverage.persistence_diagnostic
        || coverage.worker_failure_diagnostic || coverage.transport_diagnostic;
      if (diagnostic && typeof diagnostic === 'object') {
        const diagnosticParts = [diagnostic.failure_phase, diagnostic.failure_reason,
          diagnostic.exception_class].filter((value) => typeof value === 'string'
          && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(value));
        if (diagnosticParts.length) {
          technicalDetails.push(t('fetch.source-diagnostic', { details: diagnosticParts.join(' · ') }));
        }
      }
      const googleSummary = googleFetchSummary(source);
      if (googleSummary) technicalDetails.push(googleSummary);
      if (Number.isInteger(source.retry_after_seconds)) {
        fields.push(t('fetch.retry-after', { seconds: source.retry_after_seconds }));
      }
      if (source.error_code) technicalDetails.push(`${t('fetch.source-error-code')}: ${source.error_code}`);
      if (technicalDetails.length) {
        const details = document.createElement('details');
        details.className = 'fetch-source-technical-details';
        const summary = document.createElement('summary');
        summary.textContent = t('fetch.source-details');
        const content = document.createElement('span');
        content.textContent = technicalDetails.join(' · ');
        details.append(summary, content);
        fields.push(details);
      }
    } else {
      fields.push(t('fetch.source-no-outcome'));
    }
    const row = document.createElement('li');
    row.className = `fetch-source-outcome${source?.delivery_state === 'STALE_CACHE'
      ? ' fetch-source-outcome--stale' : ''}`;
    const name = document.createElement('strong');
    const labelKey = FETCH_SOURCE_LABELS[sourceId];
    const registryEntry = state.capabilities?.sources?.find((item) => item.source_id === sourceId);
    name.textContent = labelKey ? t(labelKey) : registryEntry?.display_name || source?.display_name || sourceId.replaceAll('_', ' ');
    const details = document.createElement('span');
    const primaryFields = fields.filter((field) => typeof field === 'string');
    details.textContent = primaryFields.join(' · ');
    row.append(createSourceMark(sourceId), name, details);
    fields.filter((field) => field instanceof HTMLElement).forEach((field) => row.append(field));
    list.append(row);
  }
  return list;
}

function renderFetchProgressSummary(fetchStatus) {
  const progress = normalizeFetchProgress(fetchStatus);
  if (!progress || !Number.isInteger(progress.totalSources) || progress.totalSources < 1
      || !Number.isInteger(progress.completedSources)) return null;
  const root = document.createElement('section');
  root.className = 'fetch-progress-summary';
  const heading = document.createElement('p');
  heading.className = 'fetch-progress-count';
  heading.textContent = t('fetch.progress-count', {
    completed: number(progress.completedSources), total: number(progress.totalSources),
  });
  const bar = document.createElement('progress');
  bar.max = progress.totalSources;
  bar.value = progress.completedSources;
  bar.setAttribute('aria-label', t('fetch.progress-aria', {
    completed: number(progress.completedSources), total: number(progress.totalSources),
  }));
  root.append(heading, bar);

  const tally = { success: 0, partial: 0, failed: 0, unavailable: 0 };
  for (const item of progress.outcomes) {
    const key = item.status.toLowerCase();
    if (Object.hasOwn(tally, key)) tally[key] += 1;
  }
  if (progress.outcomes.length) {
    const outcomes = document.createElement('p');
    outcomes.className = 'fetch-progress-outcomes';
    outcomes.textContent = t('fetch.progress-outcomes', {
      success: number(tally.success), partial: number(tally.partial),
      failed: number(tally.failed), unavailable: number(tally.unavailable),
    });
    root.append(outcomes);
  }
  const start = progress.startedAt ? Date.parse(progress.startedAt) : null;
  const end = progress.finishedAt ? Date.parse(progress.finishedAt) : Date.now();
  if (Number.isFinite(start) && end >= start) {
    const seconds = Math.floor((end - start) / 1000);
    const minutes = Math.floor(seconds / 60);
    const elapsed = document.createElement('p');
    elapsed.className = 'fetch-progress-elapsed';
    elapsed.textContent = t('fetch.progress-elapsed', {
      duration: minutes ? t('fetch.duration-minutes-seconds', {
        minutes: number(minutes), seconds: number(seconds % 60),
      }) : t('fetch.duration-seconds', { seconds: number(seconds) }),
    });
    root.append(elapsed);
  }
  return root;
}

function aiProcessingState(value) {
  if (typeof value !== 'string') return t('common.unavailable');
  const key = `ai.fetch.status.${value}`;
  return t(key) === key ? value : t(key);
}

function renderFetchAiStatus(job, terminalFetch) {
  const root = $('#fetch-ai-status');
  if (!root) return;
  root.replaceChildren();
  root.hidden = !job;
  if (!job) return;
  root.append(element('h3', t('ai.fetch.title')));
  const aiJobs = Array.isArray(job.ai_jobs) ? job.ai_jobs : [];
  const processed = aiJobs.reduce((sum, item) => sum + (Number.isInteger(item?.processed) ? item.processed : 0), 0);
  const eligible = Number.isInteger(job.eligible) ? job.eligible : null;
  const restrictedKeywords = Number.isInteger(job.policy_restricted_keyword_count)
    ? job.policy_restricted_keyword_count : 0;
  const pending = eligible === null ? null : Math.max(0, eligible - processed - restrictedKeywords);
  const countBy = (predicate) => aiJobs.filter(predicate).length;
  const deferred = countBy((item) => item?.status === 'DEFERRED')
    + (job.ai_classification_status === 'DEFERRED' && !aiJobs.length ? 1 : 0);
  const policyRestricted = countBy((item) => item?.error_code === 'AI_POLICY_DENIED')
    + (restrictedKeywords || (job.ai_classification_status === 'POLICY_RESTRICTED'
      && !aiJobs.length ? 1 : 0));
  const rateLimited = countBy((item) => item?.error_code === 'AI_RATE_LIMITED')
    + (job.ai_classification_status === 'RATE_LIMITED' && !aiJobs.length ? 1 : 0);
  const unavailable = countBy((item) => ['MODEL_UNAVAILABLE', 'AI_DISABLED', 'AI_STORAGE_UNAVAILABLE',
    'AI_MODEL_UNAVAILABLE', 'AI_KEY_MISSING', 'AI_PROVIDER_UNAVAILABLE'].includes(item?.error_code)
    || item?.status === 'MODEL_UNAVAILABLE');
  const retryAt = aiJobs.map((item) => item?.retry_at).find((value) => typeof value === 'string')
    || job.retry_at || null;
  const fields = [
    [t('ai.fetch.source-fetch'), aiProcessingState(terminalFetch?.status)],
    [t('ai.fetch.materialization'), aiProcessingState(job.materialization_status)],
    [t('ai.fetch.algorithms'), aiProcessingState(job.algorithm_processing_status)],
    [t('ai.fetch.classification'), aiProcessingState(job.ai_classification_status)],
    [t('ai.fetch.processed-total'), eligible === null ? t('common.unavailable')
      : t('ai.fetch.processed-total-value', { processed: number(processed), total: number(eligible) })],
    [t('ai.fetch.pending'), number(pending)],
    [t('ai.fetch.deferred'), number(deferred)],
    [t('ai.fetch.policy-restricted'), number(policyRestricted)],
    [t('ai.fetch.unavailable'), number(unavailable)],
    [t('ai.fetch.rate-limited'), number(rateLimited)],
    [t('ai.fetch.retry-at'), retryAt ? formatTimestamp(retryAt) : t('common.unavailable')],
  ];
  const dl = document.createElement('dl');
  for (const [term, value] of fields) {
    const row = document.createElement('div');
    row.append(element('dt', term), element('dd', value));
    dl.append(row);
  }
  root.append(dl);
}

function renderFetchPresentation() {
  const presentation = state.fetchPresentation;
  const messageKey = FETCH_STATE_MESSAGES[presentation.kind];
  const blockKey = FETCH_BLOCK_MESSAGES[state.fetchBlockReason] || 'fetch.disabled';
  const capabilityCheckPending = state.fetchCapabilitiesLoading && !state.capabilities;
  const capabilityRetryPending = state.capabilityRetryTimer !== null && !state.capabilities;
  const isActionState = Boolean(messageKey);
  const button = $('#open-fetch');
  const cacheOnlyButton = $('#open-cache-only-fetch');
  const historyButton = $('#open-history-fetch');
  const badge = $('#fetch-badge');
  const readiness = $('#fetch-readiness');
  const status = $('#fetch-status');
  const capabilityNote = $('#fetch-capabilities-note');
  const capabilityRetry = $('#fetch-capabilities-retry');
  const canRetry = ['retryable', 'submission-rejected', 'poll-limit', 'poll-error', 'recovery-available'].includes(presentation.kind);
  const canResume = ['poll-limit', 'poll-error', 'recovery-available'].includes(presentation.kind);
  const busy = Boolean(presentation.busy);
  const cacheOnlyReady = canStartCacheOnly(state.capabilities);

  const showCapabilityNote = state.capabilitiesStale || state.capabilityCheckFailed;
  if (busy) {
    const aiStatus = $('#fetch-ai-status');
    if (aiStatus) { aiStatus.hidden = true; aiStatus.replaceChildren(); }
  }
  if (capabilityNote) {
    capabilityNote.hidden = !showCapabilityNote;
    capabilityNote.textContent = showCapabilityNote
      ? t(state.capabilityCheckFailed
        ? (state.capabilities ? 'fetch.capabilities-stale-error' : 'fetch.capability-unavailable')
        : state.fetchCapabilitiesLoading
          ? 'fetch.capabilities-stale-checking' : 'fetch.capabilities-stale')
      : '';
  }
  if (capabilityRetry) {
    capabilityRetry.hidden = !state.capabilityCheckFailed;
    capabilityRetry.disabled = state.fetchCapabilitiesLoading;
  }

  button.disabled = !state.fetchReady || busy || presentation.kind === 'rate-limited';
  const sourceSelect = $('#fetch-source-select');
  if (sourceSelect) sourceSelect.disabled = !(state.fetchReady || cacheOnlyReady) || busy;
  const buttonKey = ['retryable', 'submission-rejected'].includes(presentation.kind)
    ? 'fetch.retry'
    : canResume ? 'fetch.resume'
    : state.capabilities?.shared_policy_reconciliation_required === true
      && presentation.kind === 'disabled' ? 'fetch.sync-and-fetch'
      : canRetry ? 'fetch.check-status' : 'fetch.cta';
  button.querySelector('[data-i18n="fetch.cta"]').textContent = t(buttonKey);
  const liveFetch = isLocalLiveDemo(state.capabilities) || isVercelSharedLive(state.capabilities);
  if (cacheOnlyButton) {
    cacheOnlyButton.hidden = !liveFetch;
    cacheOnlyButton.disabled = !cacheOnlyReady || busy || presentation.kind === 'rate-limited';
  }
  historyButton.hidden = !isLocalLiveDemo(state.capabilities);
  historyButton.disabled = !state.fetchReady || busy || presentation.kind === 'rate-limited';
  const historyStateKey = presentation.requestKind === 'history'
    ? ({
      submitting: 'fetch.history-submitting-live', queued: 'fetch.history-queued-live',
      running: 'fetch.history-running-live', partial: 'fetch.history-partial-live',
      completed: 'fetch.history-completed-live', failed: 'fetch.history-failed-live',
    })[presentation.kind]
    : null;
  const historyButtonKey = presentation.requestKind === 'history' && canResume
    ? 'fetch.resume' : presentation.requestKind === 'history' && canRetry
      ? 'fetch.check-status' : historyStateKey || 'fetch.history-cta';
  historyButton.textContent = t(historyButtonKey);
  const policySyncRequired = state.capabilities?.shared_policy_reconciliation_required === true;
  badge.textContent = t(policySyncRequired ? 'fetch.policy-sync-label'
    : capabilityCheckPending || capabilityRetryPending ? 'fetch.checking'
      : state.fetchReady ? (liveFetch ? 'fetch.live-label' : 'fetch.synthetic-label')
        : cacheOnlyReady ? 'fetch.cache-only-label' : 'fetch.unavailable');
  badge.classList.toggle('pill--green', (state.fetchReady || cacheOnlyReady) && !policySyncRequired);
  badge.classList.toggle('pill--amber', !(state.fetchReady || cacheOnlyReady) || policySyncRequired);
  readiness.textContent = capabilityRetryPending ? t('fetch.capabilities-retrying')
    : capabilityCheckPending ? t('fetch.capabilities-loading')
    : state.capabilityCheckFailed && !state.capabilities ? t('fetch.capability-unavailable')
    : !state.fetchReady && cacheOnlyReady ? t('fetch.cache-only-ready')
        : state.fetchReady ? t(policySyncRequired
        ? 'fetch.policy-sync-ready'
        : liveFetch ? 'fetch.live-ready' : 'fetch.ready') : t(blockKey);
  status.hidden = !isActionState;
  status.replaceChildren();
  if (isActionState) {
    const message = document.createElement('p');
    const cacheOnlyMessage = presentation.fetchMode === 'CACHE_ONLY'
      ? ({
        submitting: 'fetch.cache-only-submitting', queued: 'fetch.cache-only-queued',
        running: 'fetch.cache-only-running', completed: 'fetch.cache-only-completed',
        partial: 'fetch.cache-only-partial', failed: 'fetch.cache-only-failed',
        'auto-resuming': 'fetch.cache-only-resuming',
        'retry-wait': 'fetch.cache-only-resuming',
        'poll-retrying': 'fetch.cache-only-running',
      })[presentation.kind]
      : null;
    message.textContent = presentation.kind === 'submission-rejected'
      ? presentation.error?.message || t(messageKey)
      : t(cacheOnlyMessage || (liveFetch
        ? liveFetchMessage(presentation.kind, presentation.requestKind) || messageKey : messageKey));
    status.append(message);
    const progressSummary = renderFetchProgressSummary(presentation.fetch);
    if (progressSummary) status.append(progressSummary);
    const sourceOutcomes = renderFetchSourceOutcomes(presentation.fetch);
    if (sourceOutcomes) status.append(sourceOutcomes);
  }
}

function renderCollectionRecoveryState(stateKey) {
  const root = $('#fetch-ai-status');
  if (!root) return;
  root.hidden = false;
  root.replaceChildren(element('p', t(`fetch.collections-${stateKey}`)));
  if (stateKey === 'unavailable') {
    const link = element('a', t('overview.open-runs'), 'text-link');
    link.href = '/runs';
    root.append(link);
  }
}

function refreshCollectionJob(fetchId, terminalFetch = null, options = {}) {
  if ((!options.force && !isLocalLiveDemo(state.capabilities) && !isVercelSharedLive(state.capabilities))
      || !fetchId) return;
  const poll = async (attempt = 0, viewsAlreadyRefreshed = false) => {
    try {
      const job = await getJson(`/api/v1/collections/jobs/${encodeURIComponent(fetchId)}`, { locale: getLocale() });
      renderFetchAiStatus(job, terminalFetch);
      if (job.status === 'NOT_PROCESSED' && isVercelSharedLive(state.capabilities)
          && terminalFetch?.fetch_id === fetchId) {
        const recovered = await recoverLatestVercelCollectionSnapshot(terminalFetch);
        if (recovered === 'REUSED') {
          if (terminalFetch?.fetch_mode === 'CACHE_ONLY') {
            await Promise.all([loadDashboardBootstrap(), loadCollections()]);
          }
          return;
        }
        if (recovered === 'CONTINUE') {
          window.setTimeout(() => refreshCollectionJob(fetchId, terminalFetch), 250);
          return;
        }
        if (recovered && attempt < 120) window.setTimeout(() => poll(attempt + 1, true), 250);
        else if (!recovered) {
          $('#workbench-status').textContent = t('runs.outcome.collection-failed');
          renderCollectionRecoveryState('unavailable');
        }
        return;
      }
      if (job.status === 'MODEL_UNAVAILABLE' && job.retry_available === true) {
        const result = await requestJson(
          `/api/v1/collections/jobs/${encodeURIComponent(fetchId)}/resume`,
          { method: 'POST', locale: getLocale() },
        );
        if (result?.continuation_required === true || result?.status === 'PROCESSING') {
          window.setTimeout(() => poll(attempt + 1, true), 250);
        } else {
          window.setTimeout(() => poll(attempt + 1, true), 1000);
        }
        return;
      }
      if (job.status === 'PROCESSING'
          && job.stage === 'ANALYZING_SEMANTIC_MEANING_CONTINUATION') {
        const result = await requestJson(
          `/api/v1/collections/jobs/${encodeURIComponent(fetchId)}/resume`,
          { method: 'POST', locale: getLocale() },
        );
        window.setTimeout(() => poll(attempt + 1, true),
          result?.continuation_required === true ? 250 : 1000);
        return;
      }
      if (job.status === 'PROCESSING'
          && (job.stage === 'ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION'
              || job.stage === 'ANALYZING_SEMANTIC_MEANING_BATCH')) {
        const result = await requestJson(
          `/api/v1/collections/jobs/${encodeURIComponent(fetchId)}/resume`,
          { method: 'POST', locale: getLocale() },
        );
        window.setTimeout(() => poll(attempt + 1, true),
          result?.continuation_required === true ? 250 : 1000);
        return;
      }
      if (job.status === 'PROCESSING'
          && job.stage === 'ANALYZING_SEMANTIC_MEANING'
          && job.recovery_available === true) {
        const result = await requestJson(
          `/api/v1/collections/jobs/${encodeURIComponent(fetchId)}/resume`,
          { method: 'POST', locale: getLocale() },
        );
        window.setTimeout(() => poll(attempt + 1, true),
          result?.continuation_required === true ? 250 : 1000);
        return;
      }
      if (job.status === 'PROCESSING' && job.stage === 'CLASSIFYING_AI_CONTINUATION') {
        const result = await requestJson(
          `/api/v1/collections/jobs/${encodeURIComponent(fetchId)}/resume`,
          { method: 'POST', locale: getLocale() },
        );
        window.setTimeout(() => poll(attempt + 1, true),
          result?.continuation_required === true ? 250 : 1000);
        return;
      }
      const dueAiRetry = Array.isArray(job.ai_jobs) && job.ai_jobs.some((item) =>
        item?.status === 'DEFERRED' && typeof item.retry_at === 'string'
          && Number.isFinite(Date.parse(item.retry_at))
          && Date.parse(item.retry_at) <= Date.now());
      if (job.status === 'PROCESSING' && dueAiRetry) {
        const result = await requestJson(
          `/api/v1/collections/jobs/${encodeURIComponent(fetchId)}/resume`,
          { method: 'POST', locale: getLocale() },
        );
        window.setTimeout(() => poll(attempt + 1, true),
          result?.continuation_required === true ? 250 : 1000);
        return;
      }
      if (job.status === 'PROCESSING' && job.recovery_available === true
          && terminalFetch?.fetch_id === fetchId) {
        const recovered = await recoverLatestVercelCollectionSnapshot(terminalFetch);
        if (recovered === 'CONTINUE') {
          window.setTimeout(() => refreshCollectionJob(fetchId, terminalFetch), 250);
        } else if (recovered) {
          window.setTimeout(() => poll(0, true), 1000);
        } else {
          renderCollectionRecoveryState('unavailable');
        }
        return;
      }
      if (job.status === 'PROCESSING' && attempt < 120) {
        $('#workbench-status').textContent = t('collections.progress', {
        stage: t(`collections.stage-${job.stage || 'CLEANING'}`), eligible: number(job.eligible),
        processed: number(job.processed), cached: number(job.cached_embeddings),
        inferred: number(job.inferred_embeddings), assigned: number(job.assigned),
        created: number(job.created_collections), unassigned: number(job.unassigned),
        rejected: number(job.skipped),
        });
        window.setTimeout(() => poll(attempt + 1, viewsAlreadyRefreshed), 1000);
        return;
      }
      if (job.status === 'PROCESSING') {
        window.setTimeout(() => poll(0, true), 30_000);
        return;
      }
      state.collectionJobStatus = job;
      if (state.activeView === 'collections' || terminalFetch?.fetch_mode === 'CACHE_ONLY') {
        await loadCollections();
      }
      if (job.status === 'MODEL_UNAVAILABLE') {
        $('#workbench-status').textContent = t('collections.model-unavailable');
      } else if (job.status === 'COMPLETED') {
        const summary = $('#workbench-status');
        summary.replaceChildren(element('span', t('collections.completed', {
          assigned: number(job.assigned), collections: state.collections.filter((item) => item.membership_count > 0).length,
          created: number(job.created_collections), eligible: number(job.eligible),
          processed: number(job.processed), cached: number(job.cached_embeddings),
          unassigned: number(job.unassigned), rejected: number(job.skipped),
        })));
      }
      if (!viewsAlreadyRefreshed) {
        if (state.activeView !== 'collections') await loadDashboardBootstrap();
      }
      if (typeof options.onFinish === 'function') options.onFinish(job);
    } catch (error) {
      const retryable = error instanceof ApiError
        && (error.status === null || [408, 425, 500, 502, 503, 504].includes(error.status));
      if (retryable) {
        const delay = Math.min(30_000, 2_000 * (1 + Math.min(attempt, 14)));
        window.setTimeout(() => poll(attempt + 1, true), delay);
        return;
      }
      renderCollectionRecoveryState('unavailable');
      if (typeof options.onFinish === 'function') options.onFinish(null);
    }
  };
  if (isVercelSharedLive(state.capabilities)
      && state.capabilities.deployment_environment === 'production'
      && terminalFetch?.fetch_id === fetchId
      && terminalFetch?.data_mode === 'LIVE'
      && ['COMPLETED', 'PARTIAL'].includes(terminalFetch.status)) {
    // The Vercel worker persists source checkpoints first; Collections is
    // recovered by this idempotent endpoint. Avoid restoring the same SQLite
    // snapshot merely to discover that the new job has not been processed.
    renderCollectionRecoveryState('updating');
    void recoverLatestVercelCollectionSnapshot(terminalFetch, { replayTerminal: true })
      .then((recovered) => {
        if (recovered === 'REUSED') {
          renderCollectionRecoveryState('unchanged');
          return;
        }
        if (recovered === 'CONTINUE') {
          window.setTimeout(() => refreshCollectionJob(fetchId, terminalFetch), 250);
          return;
        }
        if (recovered) void poll(0, true);
        else {
          $('#workbench-status').textContent = t('runs.outcome.collection-failed');
          renderCollectionRecoveryState('unavailable');
        }
      });
  } else {
    void poll();
  }
}

async function resumeLatestPendingVercelCollectionJob(attempt = 0) {
  if (!isVercelSharedLive(state.capabilities)
      || state.capabilities.deployment_environment !== 'production') return;
  try {
    const history = await getJson('/api/v1/runs/history?limit=12&cursor=', {
      locale: getLocale(),
    });
    const latest = history.items?.find((item) => item?.run_type === 'FETCH'
      && item.status === 'PROCESSING' && typeof item.fetch_id === 'string');
    if (!latest) return;
    const job = await getJson(
      `/api/v1/collections/jobs/${encodeURIComponent(latest.fetch_id)}`,
      { locale: getLocale() },
    );
    if (job.status === 'PROCESSING' || job.retry_available === true) {
      refreshCollectionJob(latest.fetch_id, latest, { force: true });
    }
  } catch {
    if (attempt < 12) {
      window.setTimeout(() => resumeLatestPendingVercelCollectionJob(attempt + 1), 10_000);
    }
  }
}

function liveFetchMessage(kind, requestKind = 'latest') {
  return liveFetchMessageKey(kind, requestKind, effectiveFetchSourceIds());
}

function effectiveFetchSourceIds() {
  const selectedSource = $('#fetch-source-select')?.value;
  if (selectedSource) return [selectedSource];
  const savedDefaults = defaultFetchSourceIds(state.capabilities);
  if (Array.isArray(savedDefaults) && savedDefaults.length) return savedDefaults;
  const enabledSources = enabledFetchSourceIds(state.capabilities);
  if (enabledSources.length) return enabledSources;
  const cachedSources = canStartCacheOnly(state.capabilities)
    ? cacheOnlySourceIds(state.capabilities) : [];
  if (cachedSources.includes(WIKIMEDIA_SOURCE_ID)) return [WIKIMEDIA_SOURCE_ID];
  return cachedSources.slice(0, 1);
}

function activateFetchWhenReady(controller) {
  const cacheOnlyReady = controller?.fetchMode === 'CACHE_ONLY'
    && canStartCacheOnly(state.capabilities);
  if (!state.fetchReady && !cacheOnlyReady) return;
  void controller.activate();
}

function scheduleCapabilityRefresh(delayMs) {
  clearTimeout(state.capabilityRetryTimer);
  state.capabilityRetryTimer = window.setTimeout(() => {
    state.capabilityRetryTimer = null;
    loadPublicCapabilities();
  }, delayMs);
}

function applyPublicCapabilities(capabilities) {
  state.capabilities = capabilities;
  renderDatasetSourceOptions();
  state.fetchBlockReason = capabilities.fetch_block_reason || null;
  state.fetchReady = canStartFetch(capabilities);
  if (!state.fetchReady && !state.fetchBlockReason) {
    state.fetchBlockReason = 'FEATURE_DISABLED';
  }
  const sourceSelect = $('#fetch-source-select');
  const sourceControl = $('#fetch-source-control');
  const enabledSources = enabledFetchSourceIds(capabilities);
  const cachedSources = canStartCacheOnly(capabilities)
    ? cacheOnlySourceIds(capabilities) : [];
  const selectableSources = state.fetchReady ? enabledSources : cachedSources;
  if (sourceSelect && sourceControl) {
    const previous = sourceSelect.value;
    sourceSelect.replaceChildren(new Option(t('fetch.source-all'), ''));
    for (const sourceId of selectableSources) {
      const key = FETCH_SOURCE_LABELS[sourceId];
      sourceSelect.add(new Option(key ? t(key) : sourceId, sourceId));
    }
    sourceSelect.value = selectableSources.includes(previous) ? previous
      : !state.fetchReady && cachedSources.includes(WIKIMEDIA_SOURCE_ID)
        ? WIKIMEDIA_SOURCE_ID : '';
    sourceControl.hidden = capabilities.source_selection_supported !== true
      || selectableSources.length < 2;
  }
  if (state.fetchReady) {
    clearTimeout(state.capabilityRetryTimer);
    state.capabilityRetryTimer = null;
    if (state.fetchPresentation.kind === 'rate-limited') {
      state.fetchPresentation = { kind: 'disabled', busy: false };
    }
  } else if ([
    'FETCH_ALREADY_RUNNING',
    'PUBLIC_FETCH_RATE_LIMITED',
    'RUN_COOLDOWN_ACTIVE',
  ].includes(state.fetchBlockReason)) {
    scheduleCapabilityRefresh(60000);
  }
  if (state.fetchPresentation.kind === 'policy-not-approved'
      || state.fetchPresentation.kind === 'policy-consent-required') {
    state.fetchPresentation = { kind: 'disabled', busy: false };
  }
  renderSourceCapabilities(capabilities, t, {
    stale: state.capabilitiesStale, workspaceSummary: state.workspaceSummary,
  });
  if (currentWorkspace()) void loadWorkspaceSourceEvidence();
  openSourceDetail(state.activeRoute);
  renderFetchDefaults(capabilities, t);
  renderFetchPresentation();
}

async function loadPublicCapabilities() {
  applyLastKnownCapabilities();
  state.fetchCapabilitiesLoading = true;
  state.capabilityCheckFailed = false;
  renderFetchPresentation();
  try {
    const capabilities = await loadCapabilities(getLocale());
    state.fetchCapabilitiesLoading = false;
    state.capabilityCheckFailed = false;
    state.capabilitiesStale = false;
    state.capabilityRetryAttempt = 0;
    saveLastKnownCapabilities(capabilities);
    applyPublicCapabilities(capabilities);
    recordBackendProbe('capabilities', true);
    return capabilities;
  } catch (error) {
    state.fetchCapabilitiesLoading = false;
    state.capabilityCheckFailed = true;
    state.capabilitiesStale = Boolean(state.capabilities);
    if (!state.capabilities) {
      state.fetchReady = false;
      state.fetchBlockReason = null;
      renderSourceCapabilities(null, t);
      renderFetchDefaults(null, t);
    }
    const retryDelay = isRetryableCapabilityCheckError(error)
      ? capabilityRetryDelayMs(state.capabilityRetryAttempt)
      : null;
    if (retryDelay !== null) {
      state.capabilityRetryAttempt += 1;
      scheduleCapabilityRefresh(retryDelay);
    }
    renderFetchPresentation();
    recordBackendProbe('capabilities', false, error?.body?.detail?.code || null);
    return state.capabilities;
  }
}

function applyLastKnownCapabilities() {
  if (state.capabilities) return;
  const cached = readLastKnownCapabilities();
  if (!cached) return;
  state.capabilitiesStale = true;
  applyPublicCapabilities(cached.capabilities);
}

function retryCapabilityCheck() {
  clearTimeout(state.capabilityRetryTimer);
  state.capabilityRetryTimer = null;
  state.capabilityRetryAttempt = 0;
  return loadPublicCapabilities();
}

function handleFetchState(presentation) {
    state.fetchPresentation = presentation;
    renderFetchPresentation();
    if (['retryable', 'poll-error', 'poll-limit'].includes(presentation.kind)
        && isVercelSharedLive(state.capabilities) && !state.persistedDatasetAvailable) {
      void recoverLatestVercelCollectionSnapshot(presentation.fetch || null);
    }
    if (presentation.kind === 'policy-not-approved'
        || presentation.kind === 'policy-consent-required') {
      void loadPublicCapabilities();
    }
    if (presentation.kind === 'busy-error' || presentation.kind === 'rate-limited') {
      const delay = presentation.error?.retryAfterSeconds || 5;
      scheduleCapabilityRefresh(Math.min(delay, 60) * 1000);
    }
}

function handleFetchTerminal(runId, fetchStatus) {
    const cacheOnlySharedLive = fetchStatus?.fetch_mode === 'CACHE_ONLY'
      && isVercelSharedLive(state.capabilities);
    let dashboardRefreshHandled = false;
    if (runId) {
      loadRun(runId);
    } else if (isVercelSharedLive(state.capabilities)) {
      const unchangedDataset = fetchStatus?.collection_input_unchanged === true;
      const missingPersistedDataset = !state.persistedDatasetAvailable;
      if (!unchangedDataset && fetchStatus?.fetch_id) {
        refreshCollectionJob(fetchStatus?.fetch_id, fetchStatus);
      } else if (unchangedDataset && (!missingPersistedDataset
          || state.capabilities.deployment_environment === 'production')) {
        void loadDashboardBootstrap();
      } else if (!fetchStatus?.fetch_id) {
        void loadDashboardBootstrap();
      }
      state.runId = null;
      state.dataRunId = null;
      state.run = null;
      state.offset = 0;
      showView('overview', { loadDashboard: false });
      dashboardRefreshHandled = true;
      if (unchangedDataset && missingPersistedDataset
          && state.capabilities.deployment_environment !== 'production') {
        void loadDashboardBootstrap().then((data) => {
          if (!data?.item) return recoverLatestVercelCollectionSnapshot(fetchStatus);
          return null;
        }).then((recovered) => {
          if (recovered && recovered !== 'REUSED') {
            refreshCollectionJob(fetchStatus.fetch_id, fetchStatus);
          }
        });
      }
    } else if (acceptsDiscovery(state.capabilities, fetchStatus?.discovery)) {
      refreshCollectionJob(fetchStatus.fetch_id, fetchStatus);
      state.runId = null;
      state.dataRunId = null;
      state.run = null;
      state.offset = 0;
      showView('overview', { loadDashboard: false });
      dashboardRefreshHandled = true;
      void loadDashboardBootstrap();
    }
    if (cacheOnlySharedLive) {
      if (!dashboardRefreshHandled) void loadDashboardBootstrap();
      if (runId || fetchStatus?.collection_input_unchanged === true || !fetchStatus?.fetch_id) {
        void loadCollections();
      }
    }
    if (!dashboardRefreshHandled && (!isVercelSharedLive(state.capabilities)
        || state.capabilities.deployment_environment !== 'production')) void loadAnalytics();
    scheduleCapabilityRefresh(100);
}

const fetchController = new PublicFetchController({
  onState: handleFetchState, onTerminal: handleFetchTerminal, locale: getLocale,
  sourceIds: () => effectiveFetchSourceIds(),
  runtimeScope: () => isVercelSharedLive(state.capabilities)
    ? 'VERCEL_SHARED_LIVE' : 'LOCAL',
});
const historyFetchController = new PublicFetchController({
  onState: handleFetchState, onTerminal: handleFetchTerminal, locale: getLocale, historyDays: 2,
});
const cacheOnlyFetchController = new PublicFetchController({
  onState: handleFetchState, onTerminal: handleFetchTerminal, locale: getLocale,
  fetchMode: 'CACHE_ONLY',
  sourceIds: () => effectiveFetchSourceIds(),
  runtimeScope: () => isVercelSharedLive(state.capabilities)
    ? 'VERCEL_SHARED_LIVE' : 'LOCAL',
});

async function resumeRecoveredFetch(run) {
  if (fetchController.busy || cacheOnlyFetchController.busy || historyFetchController.busy
      || run?.recovery_available !== true) return;
  const requestKind = run.request_kind || 'LATEST';
  const controller = requestKind === 'WIKIMEDIA_HISTORY' ? historyFetchController
    : run.fetch_mode === 'CACHE_ONLY' ? cacheOnlyFetchController : fetchController;
  showView('overview', { loadDashboard: false });
  void controller.resumeAvailableJob({
    sources: run.sources,
    requestKind,
    historyDays: run.history_days,
      fetchMode: run.fetch_mode,
    fetchId: requestKind === 'WIKIMEDIA_HISTORY' ? null : run.fetch_id,
  });
}

function localizedStatus(prefix, status) {
  if (typeof status !== 'string' || !status) {
    return '—';
  }
  const key = prefix + status;
  const value = t(key);
  return value === key ? status : value;
}

function safeEvidenceUrl(value) {
  try {
    const url = new URL(value);
    const trustedHost = /^(?:[a-z0-9-]+\.)*(?:wikipedia|wikimedia|wiktionary|wikiquote|wikibooks|wikinews|wikisource|wikiversity|wikivoyage|wikidata|mediawiki|wikifunctions)\.org$/i;
    return url.protocol === 'https:' && !url.username && !url.password && trustedHost.test(url.hostname)
      ? url.href
      : null;
  } catch {
    return null;
  }
}

function safeExternalEvidenceUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password
      && !url.port && url.href.length <= 2048 ? url.href : null;
  } catch {
    return null;
  }
}

function updateRun(run) {
  state.run = run;
  const status = typeof run.status === 'string' ? run.status : '';
  $('#run-status').textContent = t('status.' + status) === 'status.' + status
    ? (status || t('common.unavailable'))
    : t('status.' + status);
  $('#run-note').textContent = run.run_id
    ? t('run.selected', { id: run.run_id.slice(0, 10) + '…' })
    : t('run.none');
  $('#data-date').textContent = date(run.data_date);
  $('#keyword-count').textContent = number(run.keyword_count);
  $('#scored-count').textContent = number(run.scored_count);
  $('#runs-current').textContent = run.run_id || t('common.unavailable');
  $('#runs-state').textContent = status ? localizedStatus('status.', status) : t('common.unavailable');
  $('#runs-count').textContent = run.keyword_count == null ? t('common.unavailable') : number(run.keyword_count);
  $('#metric-records-returned').textContent = '—';
  $('#metric-records-returned-note').textContent = t('metric.not-reported');
  $('#metric-records-stored').textContent = '—';
  $('#metric-records-stored-note').textContent = t('metric.not-reported');
  $('#metric-topics-found').textContent = number(run.keyword_count);
  $('#metric-topics-found-note').textContent = t('metric.from-analysis');
  $('#metric-last-fetch').textContent = run.fetched_at ? compactTimestamp(run.fetched_at) : '—';
  $('#metric-last-fetch-note').textContent = run.fetched_at ? t('metric.from-analysis') : t('metric.not-reported');

  const coverage = Array.isArray(run.coverage)
    ? run.coverage.map((item) => (item.date || '—') + ': ' + localizedStatus('status.',item.status)
      + (item.http_status ? ' (' + item.http_status + ')' : '')).join(' · ') || t('common.unavailable')
    : t('quality.not-measured');
  $('#runs-coverage').textContent = coverage;

  const mode = run.mode === 'live' ? 'LIVE'
    : run.mode === 'synthetic' ? 'SYNTHETIC'
      : run.mode === 'replay' ? 'REPLAY'
        : 'UNKNOWN';

  const warnings = [];
  if (run.mode === 'synthetic' || run.mode === 'replay') {
    warnings.push(t('quality.synthetic', { mode }));
  } else if (!['live', 'synthetic', 'replay'].includes(run.mode)) {
    warnings.push(t('quality.unknown-mode'));
  }
  if (status === 'PARTIAL') {
    warnings.push(t('quality.partial'));
  }
  if (status === 'FAILED' || status === 'ABORTED') {
    warnings.push(t('error.run-failed', {
      status: t('status.' + status).toLowerCase(),
      message: typeof run.error === 'string' && run.error ? run.error : t('error.empty-detail'),
    }));
  }
  const observationTime = Date.parse(String(run.data_date || '') + 'T00:00:00Z');
  const isStale = Number.isFinite(observationTime) && Date.now() - observationTime > 3 * 86400000;
  if (isStale) {
    warnings.push(t('quality.stale'));
  }
  const incomplete = Array.isArray(run.coverage)
    ? run.coverage.filter((item) => item.status !== 'SUCCESS')
    : [];
  if (incomplete.length) {
    warnings.push(t('quality.coverage-missing', {
      days: incomplete.map((item) => (item.date || '—') + ' (' + (item.http_status ?? item.status) + ')').join(', '),
    }));
  }
  if (state.dataRunId && state.dataRunId !== state.runId) {
    warnings.push(t('error.old-table'));
  }
  announce(warnings.join(' '), status === 'FAILED' || status === 'ABORTED');
}

async function loadRun(id, { poll = false } = {}) {
  const runId = String(id || '').trim().toLowerCase();
  if (!/^[a-f0-9]{32}$/i.test(runId)) {
    announce(t('error.run-id'), true);
    return;
  }
  if (!poll) {
    clearTimeout(state.pollTimer);
    state.pollCount = 0;
    state.runSequence += 1;
    state.detailSequence += 1;
    announce('');
  }
  const sequence = ++state.runSequence;
  try {
    const run = await getJson('/api/runs/' + encodeURIComponent(runId), { locale: getLocale() });
    if (sequence !== state.runSequence) {
      return;
    }
    if (!run || typeof run.status !== 'string') {
      throw new Error(t('error.run-invalid'));
    }
    state.runId = runId;
    $('#run-id').value = runId;
    updateRun(run);
    if (activeStatuses.has(run.status)) {
      if (state.pollCount >= 30) {
        announce(t('error.run-timeout', { count: state.pollCount }));
        return;
      }
      state.pollCount += 1;
      state.pollTimer = setTimeout(() => loadRun(runId, { poll: true }), 2000);
      return;
    }
    if ((run.status === 'COMPLETED' || run.status === 'PARTIAL') && Number.isInteger(run.keyword_count)) {
      state.dataRunId = runId;
      state.offset = 0;
      renderRows([]);
      showEmpty(t('keywords.empty-title'), t('keywords.page-empty'));
      await loadKeywords();
    }
  } catch (error) {
    if (sequence === state.runSequence) {
      announce(getErrorMessage(error, 'error.run-fetch'), true);
    }
  }
}

function appendCell(row, value, className = '', label = '') {
  const cell = element('td');
  if (label) cell.dataset.label = label;
  cell.append(element('span', value, className));
  row.append(cell);
}

function renderRows(items) {
  const body = $('#rows');
  body.replaceChildren();
  for (const item of items) {
    const row = element('tr');
    const selectCell = element('td');
    const checkbox = element('input');
    checkbox.type = 'checkbox';
    const keywordId = item.id || item.keyword_id;
    checkbox.dataset.keywordId = keywordId || '';
    checkbox.disabled = !keywordId;
    checkbox.checked = Boolean(keywordId && state.selectedKeywordIds.has(keywordId));
    checkbox.setAttribute('aria-label', `Select ${item.display_keyword || item.keyword || 'keyword'}`);
    checkbox.addEventListener('change', () => {
      const id = item.id || item.keyword_id;
      if (checkbox.checked) state.selectedKeywordIds.add(id);
      else state.selectedKeywordIds.delete(id);
      state.selectAllFiltered = false;
      updateKeywordBulkUi();
    });
    selectCell.append(checkbox);
    row.append(selectCell);
    const title = element('td');
    title.dataset.label = t('table.topic');
    title.append(element('strong', item.display_keyword || item.canonical_keyword || item.keyword || '—'));
    title.append(element('small', item.project || '—'));
    row.append(title);
    const category = Array.isArray(item.memberships) && item.memberships.length
      ? item.memberships.map((membership) => `${membership.name} (${t(membership.origin === 'LOCAL_AI' ? 'workbench.auto-assigned' : 'workbench.user-added')})`).join(', ')
      : Array.isArray(item.categories) && item.categories.length
        ? item.categories.map((value) => t('category.' + value)).join(', ')
        : item.classification_status === 'INELIGIBLE'
          ? t('dataset.non-topic') : t(item.eligible === 0 ? 'dataset.excluded' : 'dataset.unassigned');
    appendCell(row, category, '', t('table.category'));
    const youtube = item.source === 'google_trends_youtube_search'
      ? (item.evidence && typeof item.evidence === 'object' ? item.evidence : {}) : null;
    const youtubeMetrics = youtube ? [
      Number.isInteger(youtube.top?.relative_search_interest)
        ? t('youtube.top-evidence', {
          rank: number(youtube.top.provider_rank),
          value: number(youtube.top.relative_search_interest),
        }) : null,
      youtube.rising?.breakout === true
        ? t('youtube.rising-breakout', { rank: number(youtube.rising.provider_rank) })
        : Number.isFinite(youtube.rising?.provider_growth_percent)
          ? t('youtube.rising-evidence', {
            rank: number(youtube.rising.provider_rank),
            value: (youtube.rising.provider_growth_percent > 0 ? '+' : '')
              + number(youtube.rising.provider_growth_percent),
          }) : null,
    ].filter(Boolean).join(' · ') : '';
    const evidence = youtubeMetrics || (item.current_views_ceil != null
      ? t('table.views-evidence', { value: number(item.current_views_ceil), rank: item.provider_rank ?? '—' })
      : item.score == null ? t('table.no-comparable-evidence') : number(item.score) + ' / 100');
    appendCell(row, evidence, 'score-cell', t('table.evidence'));
    appendCell(row, date(item.observation_date), '', t('table.date'));
    const status = item.status || '—';
    appendCell(row, localizedStatus('keywordstatus.', status), 'pill table-status ' + (
      ['EMERGING', 'STABLE', 'FALLING', 'INSUFFICIENT_DATA'].includes(status) ? 'pill--' + status.toLowerCase() : ''
    ), t('table.status'));
    const action = element('td');
    const button = element('button', '↗', 'icon-button row-detail');
    button.type = 'button';
    button.setAttribute('aria-label', t('table.open-detail', {
      name: item.display_keyword || item.canonical_keyword || t('common.keyword'),
    }));
    button.disabled = !state.dataRunId && !state.persistedDatasetAvailable && state.workspaceMode !== true;
    if (button.disabled) button.title = t('table.detail-unavailable');
    button.addEventListener('click', () => openDetail(item.keyword_id || item.id));
    action.append(button);
    row.append(action);
    body.append(row);
  }
  const selectPage = $('#keyword-select-page');
  if (selectPage) selectPage.checked = items.length > 0 && items.every((item) => state.selectedKeywordIds.has(item.id || item.keyword_id));
  updateKeywordBulkUi();
}

function currentDatasetQuery() {
  const params = new URLSearchParams({ q: state.query, state: $('#keyword-state-filter')?.value || 'all',
    classification: state.datasetClassification, evidence: state.datasetEvidence,
    sort: state.sort === 'score' ? 'recent' : state.sort, limit: String(state.limit), offset: String(state.offset),
    include_algorithm_results: 'false' });
  if (state.datasetSource) params.set('source', state.datasetSource);
  if (state.datasetDateFrom) params.set('date_from', state.datasetDateFrom);
  if (state.datasetDateTo) params.set('date_to', state.datasetDateTo);
  if (state.datasetTopicCategoryId) params.set('topic_category_id', state.datasetTopicCategoryId);
  for (const id of new Set([...state.collectionFilters, state.datasetCategoryId].filter(Boolean))) {
    params.append('collection_ids', id);
  }
  return params;
}

function renderDatasetSourceOptions() {
  const select = $('#keyword-source-filter');
  if (!select) return;
  const selected = state.datasetSource;
  select.replaceChildren(new Option(t('dataset.source-all'), ''));
  const sources = [
    ...(Array.isArray(state.capabilities?.sources) ? state.capabilities.sources : []),
    ...(Array.isArray(state.capabilities?.manual_import_sources)
      ? state.capabilities.manual_import_sources : []),
  ];
  const listedIds = new Set();
  for (const source of sources) {
    const sourceId = source?.source_id;
    if (typeof sourceId !== 'string' || !sourceId || listedIds.has(sourceId)) continue;
    listedIds.add(sourceId);
    const labelKey = FETCH_SOURCE_LABELS[sourceId];
    const label = labelKey ? t(labelKey) : source.display_name || localizedSourceName(sourceId);
    select.add(new Option(label, sourceId));
  }
  if (selected && !listedIds.has(selected)) {
    select.add(new Option(t('dataset.source-unlisted', { source: selected }), selected));
  }
  select.value = selected;
}

function renderDatasetFilterAvailability() {
  const unavailable = !state.persistedDatasetAvailable && state.workspaceMode !== true;
  $$('#keyword-advanced-filter-toggle select, #keyword-advanced-filter-toggle input, #keyword-filter-reset')
    .forEach((control) => { control.disabled = unavailable; });
  const note = $('#keyword-filter-availability');
  if (note) note.hidden = !unavailable;
}

function renderTopicCategoryOptions() {
  const select = $('#keyword-category-filter');
  if (!select) return;
  const selected = state.datasetTopicCategoryId;
  select.replaceChildren(new Option(t('dataset.category-all'), ''));
  for (const category of state.topicCategories) {
    if (!category?.id || category.id === 'unclassified' || typeof category.name !== 'string') continue;
    const key = `topic.${category.id}`;
    const name = t(key) === key ? category.name : t(key);
    select.add(new Option(category.parent_id ? `↳ ${name}` : name, category.id));
  }
  select.value = state.topicCategories.some((category) => category.id === selected) ? selected : '';
}

function syncDatasetFiltersToUrl() {
  const params = new URLSearchParams(window.location.search);
  for (const key of ['q', 'state', 'sort', 'source', 'category_id', 'topic_category_id', 'classification', 'evidence', 'date_from', 'date_to', 'from', 'to', 'collection_ids']) {
    params.delete(key);
  }
  if (state.query) params.set('q', state.query);
  const keywordState = $('#keyword-state-filter')?.value || 'all';
  if (keywordState !== 'all') params.set('state', keywordState);
  if (state.sort !== 'recent') params.set('sort', state.sort);
  if (state.datasetSource) params.set('source', state.datasetSource);
  if (state.datasetCategoryId) params.set('category_id', state.datasetCategoryId);
  if (state.datasetTopicCategoryId) params.set('topic_category_id', state.datasetTopicCategoryId);
  if (state.datasetClassification !== 'all') params.set('classification', state.datasetClassification);
  if (state.datasetEvidence !== 'all') params.set('evidence', state.datasetEvidence);
  if (state.datasetDateFrom) params.set('date_from', state.datasetDateFrom);
  if (state.datasetDateTo) params.set('date_to', state.datasetDateTo);
  for (const id of state.collectionFilters) params.append('collection_ids', id);
  const search = params.toString();
  window.history.replaceState(null, '', `${window.location.pathname}${search ? `?${search}` : ''}`);
}

function datasetFiltersAreValid() {
  if (state.datasetDateFrom && state.datasetDateTo && state.datasetDateFrom > state.datasetDateTo) {
    setNotice('#keyword-notice', t('dataset.invalid-date-range'), 'error');
    $('#keyword-date-from')?.setAttribute('aria-invalid', 'true');
    $('#keyword-date-to')?.setAttribute('aria-invalid', 'true');
    return false;
  }
  $('#keyword-date-from')?.removeAttribute('aria-invalid');
  $('#keyword-date-to')?.removeAttribute('aria-invalid');
  if (new Set([...state.collectionFilters, state.datasetCategoryId].filter(Boolean)).size > 20) {
    setNotice('#keyword-notice', t('dataset.too-many-collections', { max: 20 }), 'error');
    return false;
  }
  return true;
}

function resetDatasetFilters() {
  state.query = '';
  state.sort = 'recent';
  state.datasetSource = '';
  state.datasetCategoryId = '';
  state.datasetTopicCategoryId = '';
  state.datasetClassification = 'all';
  state.datasetEvidence = 'all';
  state.datasetDateFrom = '';
  state.datasetDateTo = '';
  state.collectionFilters.clear();
  $('#search').value = '';
  $('#sort').value = 'recent';
  $('#keyword-state-filter').value = 'all';
  $('#keyword-source-filter').value = '';
  $('#keyword-category-filter').value = '';
  $('#keyword-classification-filter').value = 'all';
  $('#keyword-evidence-filter').value = 'all';
  $('#keyword-date-from').value = '';
  $('#keyword-date-to').value = '';
  renderCollectionFilters();
  state.offset = 0;
  state.selectedKeywordIds.clear();
  state.selectAllFiltered = false;
  syncDatasetFiltersToUrl();
  loadKeywords();
}

function applyOverviewDatasetFilters() {
  state.datasetSource = $('#keyword-source-filter').value;
  state.datasetTopicCategoryId = $('#keyword-category-filter').value;
  state.datasetClassification = $('#keyword-classification-filter').value;
  state.datasetEvidence = $('#keyword-evidence-filter').value;
  state.datasetDateFrom = $('#keyword-date-from').value;
  state.datasetDateTo = $('#keyword-date-to').value;
  state.offset = 0;
  state.selectedKeywordIds.clear();
  state.selectAllFiltered = false;
  syncDatasetFiltersToUrl();
  if (datasetFiltersAreValid()) loadKeywords();
}

function updateKeywordBulkUi() {
  const toolbar = $('#keyword-bulk-toolbar');
  if (!toolbar) return;
  toolbar.hidden = !state.persistedDatasetAvailable || state.workspaceMode === true;
  const count = state.selectAllFiltered ? state.latestKeywordTotal : state.selectedKeywordIds.size;
  const hasSelection = Number.isInteger(count) && count > 0;
  const selectionCount = $('#keyword-selection-count');
  selectionCount.hidden = !hasSelection;
  selectionCount.textContent = hasSelection ? t('dataset.selected', { count }) : '';
  for (const selector of ['#keyword-recommend', '#keyword-bulk-action', '#keyword-bulk-target', '#keyword-bulk-apply']) {
    const control = $(selector);
    if (control) control.hidden = !hasSelection;
  }
  $('#keyword-filter-total').textContent = state.selectAllFiltered
    ? t('dataset.all-filtered-selected', { count: number(state.latestKeywordTotal) }) : '';
  $('#keyword-select-page').disabled = state.selectAllFiltered;
}

function renderCollectionFilters() {
  const box = $('#keyword-collection-filters');
  if (!box) return;
  box.replaceChildren();
  for (const collection of state.collections) {
    const label = element('label');
    const checkbox = element('input');
    checkbox.type = 'checkbox';
    checkbox.value = collection.id;
    checkbox.checked = state.collectionFilters.has(collection.id);
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) state.collectionFilters.add(collection.id);
      else state.collectionFilters.delete(collection.id);
      state.offset = 0;
      state.selectedKeywordIds.clear();
      state.selectAllFiltered = false;
      syncDatasetFiltersToUrl();
      if (datasetFiltersAreValid()) loadKeywords();
    });
    label.append(checkbox, element('span', collection.name));
    box.append(label);
  }
  renderTopicCategoryOptions();
}

async function loadCollectionFilters() {
  if (currentWorkspace()) {
    const data = await readWorkspaceCollections(currentWorkspace().root);
    state.collections = data.collections;
    state.collectionsLoaded = true;
    renderCollectionFilters();
    return;
  }
  if (state.collectionsLoaded) {
    renderCollectionFilters();
    void loadTopicCategories();
    return;
  }
  if (collectionFiltersPromise) return collectionFiltersPromise;
  collectionFiltersPromise = (async () => {
    try {
      const [response] = await Promise.all([
        getJson('/api/v1/collections', { locale: getLocale() }),
        loadTopicCategories(),
      ]);
      if (!Array.isArray(response.items)) throw new Error(t('error.keyword-invalid'));
      state.collections = response.items;
      state.collectionsLoaded = true;
      renderCollectionFilters();
    } catch (error) {
      setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'));
    } finally {
      collectionFiltersPromise = null;
    }
  })();
  return collectionFiltersPromise;
}

async function loadTopicCategories() {
  if (currentWorkspace()) {
    state.topicCategories = [];
    state.topicCategoriesLoaded = true;
    renderTopicCategoryOptions();
    return;
  }
  if (state.topicCategoriesLoaded) return;
  if (topicCategoriesPromise) return topicCategoriesPromise;
  topicCategoriesPromise = (async () => {
    try {
      const response = await getJson('/api/v1/taxonomy/categories', { locale: getLocale() });
      if (!Array.isArray(response.items)) throw new Error(t('error.keyword-invalid'));
      state.topicCategories = response.items;
      state.topicCategoriesLoaded = true;
      renderTopicCategoryOptions();
    } catch (error) {
      setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'));
    } finally {
      topicCategoriesPromise = null;
    }
  })();
  return topicCategoriesPromise;
}

async function loadLatestDataset() {
  try {
    const response = await getJson('/api/v1/datasets/latest', { locale: getLocale() });
    state.persistedDataset = response.item || null;
    state.persistedDatasetAvailable = Boolean(response.item);
    renderDatasetFilterAvailability();
    if (response.item) {
      const item = response.item;
      renderPersistedDataset(item);
      return item;
    }
    renderAnalysisSourceVolume(null);
    return null;
  } catch (error) {
    state.persistedDatasetAvailable = false;
    renderDatasetFilterAvailability();
    $('#analysis-source-volume').replaceChildren(element('p', t('analysis.error')));
    setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'));
    return null;
  }
}

async function recoverLatestVercelCollectionSnapshot(terminalFetch = null, { replayTerminal = false } = {}) {
  if (!isVercelSharedLive(state.capabilities)
      || state.capabilities.deployment_environment !== 'production'
      || state.persistedDatasetAvailable && !terminalFetch?.fetch_id) return;
  try {
    const terminalStatuses = new Set(['COMPLETED', 'PARTIAL', 'FAILED', 'ABORTED', 'EXPIRED']);
    let latest = terminalFetch;
    if (!latest?.fetch_id) {
      const history = await getJson('/api/v1/runs/history?limit=1&cursor=', {
        locale: getLocale(),
      });
      latest = history.items?.[0];
      if (latest?.run_type !== 'FETCH') return false;
    }
    const fetchId = latest?.fetch_id;
    const status = latest?.outcome_status || latest?.status;
    if (!fetchId || latest.data_mode !== 'LIVE' || !terminalStatuses.has(status)) return false;
    if (latest.collection_input_unchanged === true) {
      collectionRecoverySucceeded.add(fetchId);
      if (!state.persistedDatasetAvailable) await loadDashboardBootstrap();
      return 'REUSED';
    }
    if (collectionRecoverySucceeded.has(fetchId)) {
      // Another fetch or an edit may have changed the current dataset since
      // this recovery completed, even though this fetch needs no replay.
      await loadDashboardBootstrap();
      return true;
    }
    const inFlight = collectionRecoveryInFlight.get(fetchId);
    if (inFlight) return await inFlight;

    const recovery = (async () => {
      const shouldReplay = replayTerminal && terminalFetch?.fetch_id === fetchId
        && ['COMPLETED', 'PARTIAL'].includes(terminalFetch.status);
      const job = shouldReplay ? null : await getJson(
        `/api/v1/collections/jobs/${encodeURIComponent(fetchId)}`,
        { locale: getLocale() },
      );
      let continuationRequired = false;
      if (shouldReplay || job.status === 'NOT_PROCESSED'
          || job.status === 'PROCESSING' && job.recovery_available === true) {
        // This endpoint only replays the already retained LIVE source checkpoints.
        // It does not admit a Fetch, reserve quota, or contact a provider.
        let recovered = false;
        let collectionReused = false;
        for (let attempt = 0; attempt < 3 && !recovered; attempt += 1) {
          try {
            const result = await requestJson(
              `/api/v1/fetches/${encodeURIComponent(fetchId)}/collections`,
              { method: 'POST', locale: getLocale() },
            );
            collectionReused = result?.collection_input_unchanged === true;
            continuationRequired = result?.continuation_required === true;
            recovered = true;
          } catch (error) {
            const code = error?.body?.detail?.code || error?.body?.code;
            const transient = error instanceof ApiError
              && (error.status === null || [408, 425, 500, 502, 503, 504].includes(error.status)
                || error.status === 409
                  && code === 'COLLECTIONS_CONCURRENT_UPDATE');
            // A failed snapshot commit is not made more likely to succeed by
            // replaying the same expensive processing immediately.
            if (code === 'COLLECTIONS_PERSISTENCE_FAILED') throw error;
            if (!transient || attempt === 2) throw error;
            await new Promise((resolve) => window.setTimeout(resolve, (attempt + 1) * 1000));
          }
        }
        if (collectionReused) {
          collectionRecoverySucceeded.add(fetchId);
          if (!state.persistedDatasetAvailable) await loadDashboardBootstrap();
          return 'REUSED';
        }
      }
      await loadDashboardBootstrap();
      if (continuationRequired) return 'CONTINUE';
      if (state.persistedDatasetAvailable) {
        collectionRecoverySucceeded.add(fetchId);
        return true;
      }
      return false;
    })();
    collectionRecoveryInFlight.set(fetchId, recovery);
    try {
      return await recovery;
    } finally {
      if (collectionRecoveryInFlight.get(fetchId) === recovery) {
        collectionRecoveryInFlight.delete(fetchId);
      }
    }
  } catch {
    // A later bounded continuation or page load can retry without a new source Fetch.
    return false;
  }
}

function renderPersistedDataset(item) {
  renderAnalysisSourceVolume(item);
  const collectionAt = item.fetched_at || item.created_at;
  const eligible = item.eligible_keyword_count;
  const providerCountAvailable = item.status !== 'FAILED'
    && Number.isInteger(item.provider_record_count);
  $('#metric-records-returned').textContent = providerCountAvailable
    ? number(item.provider_record_count) : t('common.unavailable');
  $('#metric-records-returned-note').textContent = item.status === 'LEGACY_CACHED'
    ? t('metric.legacy-fetch-count') : providerCountAvailable
      ? t('metric.provider-snapshot') : t('metric.not-reported');
  $('#metric-records-stored').textContent = item.retained_keyword_count == null ? t('common.unavailable') : number(item.retained_keyword_count);
  $('#metric-records-stored-note').textContent = t('metric.ledger-stored');
  // Classification totals belong to analytics; eligible/assigned Collection
  // counts are different measures and must not overwrite the classified metric.
  $('#metric-last-fetch').textContent = collectionAt ? compactTimestamp(collectionAt) : '—';
  $('#metric-last-fetch-note').textContent = collectionAt
    ? t('metric.cached-snapshot-note') : t('metric.cached-time-unavailable');
  $('#keyword-count').textContent = item.retained_keyword_count == null ? t('common.unavailable') : number(item.retained_keyword_count);
  $('#scored-count').textContent = item.assigned_keyword_count == null ? t('common.unavailable') : number(item.assigned_keyword_count);
  setKeywordResultCount(eligible);
}

function renderAnalysisSourceVolume(dataset) {
  const root = $('#analysis-source-volume');
  if (!dataset) {
    root.replaceChildren(element('p', t('analysis.no-snapshot')));
    return;
  }
  if (dataset.status === 'FAILED') {
    root.replaceChildren(element('p', t('analysis.source-volume-unavailable')));
    return;
  }
  const sources = Array.isArray(dataset.sources) ? dataset.sources : [];
  if (sources.length !== 1 || dataset.snapshot_retained_keyword_count == null) {
    root.replaceChildren(element('p', t('analysis.insufficient-source-volume')));
    return;
  }
  const sourceId = sources[0];
  const sourceNames = {
    wikimedia_pageviews_top_per_country: 'source.name.wikimedia',
    google_trends_bulk: 'source.name.google-trends',
  };
  root.replaceChildren(
    element('strong', number(dataset.snapshot_retained_keyword_count), 'analysis-value'),
    element('p', t('analysis.source-volume-note', { source: t(sourceNames[sourceId] || 'source.status-unknown') })),
  );
}

function showEmpty(title, detail) {
  const box = $('#empty');
  box.hidden = false;
  $('strong', box).textContent = title;
  $('p', box).textContent = detail;
}

async function loadKeywords(preloadedResult = null) {
  if (!datasetFiltersAreValid()) return;
  $('#candidate-coverage-note').hidden = true;
  const workspace = currentWorkspace();
  state.workspaceMode = Boolean(workspace);
  for (const value of ['views', 'rank']) {
    const option = $('#sort option[value="' + value + '"]');
    if (option) option.disabled = Boolean(workspace);
  }
  if (workspace) {
    if (['views', 'rank'].includes(state.sort)) {
      state.sort = 'recent';
      $('#sort').value = 'recent';
    }
    const sequence = ++state.keywordSequence;
    try {
      const result = await queryWorkspaceKeywords(workspace.root, {
        query: state.query,
        state: $('#keyword-state-filter')?.value || 'all',
        source: state.datasetSource,
        classification: state.datasetClassification,
        evidence: state.datasetEvidence,
        date_from: state.datasetDateFrom,
        date_to: state.datasetDateTo,
        topic_category_id: state.datasetTopicCategoryId,
        collection_ids: [...new Set([...state.collectionFilters, state.datasetCategoryId].filter(Boolean))],
        sort: state.sort,
        limit: state.limit,
        offset: state.offset,
      });
      if (sequence !== state.keywordSequence || currentWorkspace()?.root !== workspace.root) return;
      const rows = result.items.map((item) => ({
        ...item,
        keyword_id: item.id,
        display_keyword: item.keyword,
        canonical_keyword: item.keyword,
        source: item.source_id,
        project: [item.provider_id, item.property, item.geography].filter(Boolean).join(' · '),
        observation_date: item.observation_date || item.observed_at?.slice(0, 10),
        status: 'INSUFFICIENT_DATA',
        current_views_ceil: item.source_id === 'google_trends_youtube_search'
          ? (item.evidence?.top?.relative_search_interest ?? null)
          : item.evidence?.views_ceil ?? item.evidence?.approximate_views ?? null,
        provider_rank: item.evidence?.top?.provider_rank ?? item.evidence?.provider_rank ?? null,
      }));
      renderRows(rows);
      state.next = result.next_offset;
      state.latestKeywordTotal = result.total;
      setKeywordResultCount(number(result.total));
      $('#pagination-info').textContent = result.total ? t('table.range', {
        start: number(state.offset + 1), end: number(state.offset + rows.length), total: number(result.total),
      }) : t('table.zero-results');
      $('#prev').disabled = state.offset === 0;
      $('#next').disabled = result.next_offset == null;
      if (!rows.length) showEmpty(t('keywords.empty-title'), t('keywords.page-empty'));
      else $('#empty').hidden = true;
      setNotice('#keyword-notice', getLocale() === 'vi'
        ? 'Đọc record workspace cục bộ; metric và phạm vi nguồn được giữ nguyên.'
        : 'Reading local workspace records; source metrics and scope are preserved.');
      if (state.pendingKeywordId) {
        const target = result.items.find((item) => item.id === state.pendingKeywordId);
        if (target) {
          state.pendingKeywordId = '';
          void openDetail(target.id);
        }
      }
    } catch (error) {
      if (sequence === state.keywordSequence) {
        renderRows([]);
        setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'), 'error');
      }
    }
    return;
  }
  if (state.persistedDatasetAvailable && !state.dataRunId) {
    const sequence = ++state.keywordSequence;
    try {
      const result = preloadedResult ?? await getJson('/api/v1/datasets/latest/keywords?' + currentDatasetQuery(), { locale: getLocale() });
      if (sequence !== state.keywordSequence) return;
      const rows = result.items.map((item) => {
        const evidence = item.evidence && typeof item.evidence === 'object' ? item.evidence : {};
        const evidenceItems = Array.isArray(evidence.evidence) ? evidence.evidence : [];
        const primary = evidenceItems.find((entry) => entry.source_id === 'wikimedia_pageviews_top_per_country') || evidenceItems[0] || evidence;
        const sources = [...new Set([item.source, ...evidenceItems.map((entry) => entry.source_id)].filter(Boolean))];
        return {
          ...item,
          keyword_id: item.id,
          display_keyword: item.keyword,
          canonical_keyword: item.keyword,
          project: [sources.join(' · '), item.project].filter(Boolean).join(' · '),
          observation_date: item.observed_at?.slice(0, 10),
          score: null,
          status: item.eligible === 0 ? 'EXCLUDED' : 'INSUFFICIENT_DATA',
          current_views_ceil: item.source === 'google_trends_youtube_search'
            ? (evidence.top?.relative_search_interest ?? null)
            : primary.views_ceil ?? primary.approximate_views ?? null,
          provider_rank: primary.provider_rank ?? null,
        };
      });
      renderRows(rows);
      if (state.pendingKeywordId) {
        const target = result.items.find((item) => item.id === state.pendingKeywordId);
        if (target) {
          const keywordId = state.pendingKeywordId;
          state.pendingKeywordId = '';
          void openDetail(keywordId);
        }
      }
      state.next = result.next_offset;
      state.latestKeywordTotal = result.total;
      updateKeywordBulkUi();
      setKeywordResultCount(number(result.total));
      $('#pagination-info').textContent = result.total ? t('table.range', {
        start: number(state.offset + 1), end: number(state.offset + rows.length), total: number(result.total),
      }) : t('table.zero-results');
      $('#prev').disabled = state.offset === 0;
      $('#next').disabled = result.next_offset == null;
      if (!rows.length) showEmpty(t('keywords.empty-title'), t('keywords.page-empty'));
      else $('#empty').hidden = true;
      setNotice('#keyword-notice', '');
    } catch (error) {
      if (sequence === state.keywordSequence) {
        renderRows([]);
        setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'), 'error');
      }
    }
    return;
  }
  if (!state.dataRunId) {
    renderRows([]);
    showEmpty(t('keywords.empty-title'), t('keywords.no-run'));
    setKeywordResultCount('—');
    $('#pagination-info').textContent = t('keywords.no-results');
    $('#prev').disabled = true;
    $('#next').disabled = true;
    return;
  }
  const sequence = ++state.keywordSequence;
  const params = new URLSearchParams({
    q: state.query,
    category: state.category,
    sort: state.sort,
    limit: String(state.limit),
    offset: String(state.offset),
  });
  try {
    const result = await getJson('/api/runs/' + encodeURIComponent(state.dataRunId) + '/keywords?' + params, {
      locale: getLocale(),
    });
    if (sequence !== state.keywordSequence) {
      return;
    }
    if (!result || !Array.isArray(result.items) || !Number.isInteger(result.total)) {
      throw new Error(t('error.keyword-invalid'));
    }
    renderRows(result.items);
    state.next = result.next_offset;
    setKeywordResultCount(number(result.total));
    const shown = result.items.length;
    if (!result.total) {
      $('#pagination-info').textContent = t('table.zero-results');
    } else {
      $('#pagination-info').textContent = t('table.range', {
        start: number(state.offset + 1),
        end: number(state.offset + shown),
        total: number(result.total),
      });
    }
    $('#prev').disabled = state.offset === 0;
    $('#next').disabled = result.next_offset == null;
    if (!result.items.length) {
      showEmpty(result.empty_reason ? t('keywords.none-match') : t('keywords.page-empty'), t('keywords.empty-help'));
    } else {
      $('#empty').hidden = true;
    }
    setNotice('#keyword-notice', '');
  } catch (error) {
    if (sequence === state.keywordSequence) {
      renderRows([]);
      setNotice('#keyword-notice', getErrorMessage(error, 'error.keyword-fetch'), 'error');
      showEmpty(t('error.keyword-fetch'), t('keywords.empty-help'));
    }
  }
}

function detailField(container, label, value, full = false) {
  const field = element('div', null, 'detail-item' + (full ? ' detail-item--wide' : ''));
  field.append(element('small', label));
  field.append(element('div', value));
  container.append(field);
}

async function readWorkspaceType(root, type) {
  const items = [];
  let after_id = null;
  do {
    const page = await queryWorkspaceRecords(root, { type, limit: 500, after_id });
    items.push(...page.items);
    if (items.length > 5000) throw new Error('WORKSPACE_DETAIL_LIMIT');
    after_id = page.next_after_id;
  } while (after_id !== null);
  return items;
}

async function readWorkspaceKeywordObservations(root, keywordId) {
  const reader = await createWorkspaceRecordReader(root);
  return reader.findSourceObservationsByKeyword(keywordId);
}

function workspaceV5Profile(record) {
  let source_id = record.source_id;
  let metric = record.metric;
  if (source_id === 'google_trends_bulk'
      && ['google_trends_top_terms', 'google_trends_top_rising_terms'].includes(record.provider_metric_source)) {
    source_id = record.provider_metric_source;
  } else if (source_id === 'google_trends_bulk') {
    return null;
  } else if (source_id === 'wikimedia_pageviews_top_per_country' && metric === 'views_ceil') {
    metric = 'pageviews';
  }
  const profile = { source_id, metric, unit: record.unit };
  const supported = new Set([
    'google_trends_top_terms\u0000relative_search_interest\u0000index_0_100',
    'google_trends_top_rising_terms\u0000relative_search_interest\u0000index_0_100',
    'google_trends_youtube_related\u0000relative_search_interest\u0000index_0_100',
    'google_trends_youtube_search\u0000relative_search_interest\u0000index_0_100',
    'wikimedia_pageviews_top_per_country\u0000pageviews\u0000approx_pageviews_upper_bound',
    'microsoft_advertising_search_network\u0000monthly_search_count\u0000searches_per_month',
  ]);
  return [profile.source_id, profile.metric, profile.unit].every(value => typeof value === 'string' && value)
      && supported.has(`${profile.source_id}\u0000${profile.metric}\u0000${profile.unit}`)
    ? profile : null;
}

function renderWorkspaceAlgorithmResults(container, results) {
  const section = element('section', null, 'detail-item detail-item--wide workspace-keyword-v5-results');
  section.append(element('small', t('workspace.v5.saved-results')));
  if (!results.length) {
    section.append(element('p', t('workspace.v5.no-results')));
  }
  results.forEach(item => {
    const result = item.result && typeof item.result === 'object' ? item.result : {};
    const article = element('article', null, 'workspace-keyword-v5-result');
    article.append(element('strong', `source-trend-state v${item.algorithm_version || '?'}`));
    article.append(element('p', [item.source_id, item.metric, item.unit, item.analysis_date].filter(Boolean).join(' · ')));
    article.append(element('p', `${result.status || 'UNKNOWN'} · ${result.state || t('workspace.v5.no-classification')}${result.hot_status ? ` · ${result.hot_status}` : ''}`));
    if (Array.isArray(result.labels) && result.labels.length) {
      article.append(element('p', `${t('workspace.v5.labels')}: ${result.labels.join(' · ')}`));
    }
    if (result.trend_score !== null && result.trend_score !== undefined) {
      article.append(element('p', `Trend Score: ${number(result.trend_score)}${result.trend_score_metric ? ` · ${result.trend_score_metric}` : ''}`));
    }
    if (result.reason_code) article.append(element('p', `${t('workspace.v5.reason')}: ${result.reason_code}`));
    if (result.explanation) article.append(element('p', result.explanation));
    if (Array.isArray(result.quality_flags) && result.quality_flags.length) {
      article.append(element('p', `${t('detail.quality-flags')}: ${result.quality_flags.join(' · ')}`));
    }
    article.append(element('p', `${t('workspace.v5.mode')}: ${item.data_mode || 'UNKNOWN'}`));
    article.append(element('p', `${t('workspace.v5.lineage')}: ${item.input_observation_ids?.length || 0} / ${item.cohort_observation_ids?.length || 0} · SHA-256 ${item.input_sha256 || '—'}`));
    section.append(article);
  });
  container.append(section);
}

function renderWorkspaceTrendAnalysisStatuses(container, statuses) {
  if (!statuses.length) return;
  const section = element('section', null, 'detail-item detail-item--wide workspace-keyword-v5-results');
  section.append(element('small', getLocale() === 'vi' ? 'Phân tích xu hướng và trạng thái evidence' : 'Trend analysis and evidence status'));
  statuses.forEach(item => {
    const article = element('article', null, 'workspace-keyword-v5-result');
    article.append(element('strong', `${item.status || 'UNKNOWN'} · ${item.eligibility || '—'} · ${item.reason_code || '—'}`));
    article.append(element('p', [item.profile?.source_id, item.profile?.metric, item.profile?.unit, item.analysis_date].filter(Boolean).join(' · ')));
    article.append(element('p', `${getLocale() === 'vi' ? 'Lịch sử' : 'History'} ${item.historical_date_count ?? '—'} · ${getLocale() === 'vi' ? 'địa lý' : 'geographies'} ${item.geography_count ?? '—'} · cohort ${item.cohort_size ?? '—'} (${item.cohort_compatibility ? (getLocale() === 'vi' ? 'tương thích' : 'compatible') : (getLocale() === 'vi' ? 'chưa xác lập' : 'not established')}) · ${getLocale() === 'vi' ? 'tuổi quan sát (ngày)' : 'observation age (days)'} ${item.observation_age_days ?? '—'}`));
    const current = item.current_observation;
    if (current) article.append(element('p', `${getLocale() === 'vi' ? 'Quan sát hiện tại' : 'Current observation'}: ${current.date} · ${current.value ?? '—'} · ${current.geography || '—'}`));
    article.append(element('p', `${getLocale() === 'vi' ? 'Liên quan sản phẩm' : 'Product relevance'}: ${item.product_relevance || 'REVIEW_REQUIRED'}`));
    section.append(article);
  });
  container.append(section);
}

function renderWorkspaceV5Runner(container, detail) {
  const records = Array.isArray(detail.source_observations) ? detail.source_observations : [];
  const profiles = new Map();
  records.forEach(record => {
    const profile = workspaceV5Profile(record);
    if (!profile) return;
    const key = JSON.stringify(profile);
    const profileRows = profiles.get(key) || { ...profile, rows: [] };
    profileRows.rows.push({ id: record.id, date: record.observation_date, geography: record.geography,
      value: record.value, record });
    profiles.set(key, profileRows);
  });
  (Array.isArray(detail.youtube_queries) ? detail.youtube_queries : []).forEach(record => {
    if (!Number.isFinite(record.top?.relative_search_interest)) return;
    const profile = { source_id: record.source_id, metric: 'relative_search_interest', unit: 'index_0_100' };
    const key = JSON.stringify(profile);
    const profileRows = profiles.get(key) || { ...profile, rows: [] };
    profileRows.rows.push({ id: record.id, date: record.observation_date, geography: record.geography,
      value: record.top.relative_search_interest, record });
    profiles.set(key, profileRows);
  });

  const evidenceSection = element('section', null, 'detail-item detail-item--wide workspace-keyword-source-evidence');
  evidenceSection.append(element('small', t('workspace.v5.source-evidence')));
  if (!records.length && !(detail.youtube_queries || []).length) {
    evidenceSection.append(element('p', t('workspace.v5.no-source-evidence')));
  }
  const snapshotByFetch = new Map((detail.source_snapshots || []).map(item => [item.fetch_id, item]));
  const snapshotById = new Map((detail.source_snapshots || []).map(item => [item.id, item]));
  [...records.map(record => ({ ...record, metric: record.metric, date: record.observation_date })),
    ...(detail.youtube_queries || []).map(record => ({ ...record, metric: 'relative_search_interest',
      unit: 'index_0_100', date: record.observation_date, value: record.top?.relative_search_interest }))]
    .forEach(record => {
      const snapshot = (record.source_snapshot_id && snapshotById.get(record.source_snapshot_id))
        || snapshotByFetch.get(record.fetch_id);
      const mode = snapshot?.data_mode || record.data_mode || 'UNKNOWN';
      const value = record.value === null || record.value === undefined ? t('workspace.v5.unavailable') : number(record.value);
      const summary = [record.source_id, record.provider_id, `${record.metric || 'UNKNOWN'} (${record.unit || 'UNKNOWN'})`,
        `${record.date || '—'} · ${record.collected_at || '—'}`, `${value}`, record.geography || 'UNKNOWN',
        record.query || record.cohort || record.project || record.article
          || (record.provenance && JSON.stringify(record.provenance)) || '', mode,
        ...(record.quality_flags || [])].filter(Boolean).join(' · ');
      evidenceSection.append(element('p', summary));
      const lineage = [record.id, record.keyword_id, record.fetch_id, snapshot?.id].filter(Boolean).join(' → ');
      if (lineage) evidenceSection.append(element('small', lineage));
    });
  container.append(evidenceSection);

  const profilesList = [...profiles.values()].map(profile => ({ ...profile,
    rows: profile.rows.filter(row => typeof row.date === 'string' && row.date <= new Date().toISOString().slice(0, 10)),
  })).filter(profile => profile.rows.length);
  if (!profilesList.length) {
    container.append(element('p', t('workspace.v5.no-compatible-evidence'), 'detail-item detail-item--wide'));
    return;
  }
  const section = element('section', null, 'detail-item detail-item--wide workspace-keyword-v5-runner');
  section.append(element('h3', t('workspace.v5.run-from-detail')));
  const form = element('form');
  const fieldset = element('fieldset');
  const profileLabel = element('label');
  profileLabel.append(element('span', t('workspace.v5.profile')));
  const profileSelect = element('select');
  profilesList.forEach((profile, index) => {
    const option = element('option', `${profile.source_id} · ${profile.metric} · ${profile.unit}`);
    option.value = String(index);
    profileSelect.append(option);
  });
  profileLabel.append(profileSelect);
  const dateLabel = element('label');
  dateLabel.append(element('span', t('workspace.v5.analysis-date')));
  const dateSelect = element('select');
  dateLabel.append(dateSelect);
  const censoredLabel = element('label', null, 'workspace-v5-censored');
  const censored = document.createElement('input');
  censored.type = 'checkbox';
  censoredLabel.append(censored, element('span', t('workspace.v5.top-list-censored')));
  const run = element('button', t('workspace.v5.run'), 'button button-primary');
  run.type = 'submit';
  const status = element('p', '', 'workspace-keyword-v5-status');
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  const refreshDates = () => {
    const profile = profilesList[Number(profileSelect.value)];
    censored.checked = profile.source_id.startsWith('google_trends_')
      || profile.source_id === 'wikimedia_pageviews_top_per_country';
    const dates = [...new Set(profile.rows.map(row => row.date))].sort((left, right) => right.localeCompare(left));
    dateSelect.replaceChildren(...dates.map(value => {
      const option = element('option', value);
      option.value = value;
      return option;
    }));
  };
  profileSelect.addEventListener('change', refreshDates);
  refreshDates();
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (run.disabled) return;
    const profile = profilesList[Number(profileSelect.value)];
    run.disabled = true;
    status.textContent = t('workspace.v5.processing');
    try {
      const workspace = currentWorkspace();
      const outcome = await replayWorkspaceV5(workspace.root, {
        keyword: detail.keyword, source_id: profile.source_id, metric: profile.metric, unit: profile.unit,
        analysis_date: dateSelect.value, top_list_censored: censored.checked,
      }, { locale: getLocale() });
      await refreshCurrentWorkspace();
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      detail.algorithm_results = [outcome.record,
        ...(detail.algorithm_results || []).filter(item => item.id !== outcome.record.id)];
      status.textContent = t('workspace.v5.complete', {
        version: outcome.computation.algorithm_version,
        status: outcome.computation.result.status || 'UNKNOWN',
        state: outcome.computation.result.state || '—',
        generation: outcome.persisted.generation_id,
      });
      container.querySelectorAll('.workspace-keyword-v5-results').forEach(node => node.remove());
      renderWorkspaceAlgorithmResults(container, detail.algorithm_results);
    } catch (error) {
      status.textContent = error?.code || error?.message || t('workspace.v5.failed');
    } finally {
      run.disabled = false;
    }
  });
  fieldset.append(profileLabel, dateLabel, censoredLabel, run, status);
  form.append(fieldset);
  section.append(form);
  container.append(section);
}

function appendKeywordHistory(container, label, observations, emptyText) {
  const entries = Array.isArray(observations) ? observations.filter((item) => (
    typeof item?.date === 'string' && Number.isFinite(Date.parse(item.date))
    && Number.isFinite(item.views_ceil) && item.views_ceil >= 0
  )) : [];
  const field = element('div', null, 'detail-item detail-item--wide detail-history');
  field.append(element('small', label));
  if (!entries.length) {
    field.append(element('div', emptyText));
    container.append(field);
    return;
  }
  if (entries.length >= 2) {
    const sorted = [...entries].sort((left, right) => left.date.localeCompare(right.date));
    const min = Math.min(...sorted.map((item) => item.views_ceil));
    const max = Math.max(...sorted.map((item) => item.views_ceil));
    const firstTime = Date.parse(sorted[0].date);
    const lastTime = Date.parse(sorted[sorted.length - 1].date);
    const timeRange = lastTime - firstTime;
    const points = sorted.map((item, index) => {
      const x = timeRange > 0 ? ((Date.parse(item.date) - firstTime) / timeRange) * 380 + 10
        : (index / (sorted.length - 1)) * 380 + 10;
      const y = max > min ? 100 - ((item.views_ceil - min) / (max - min)) * 88 : 56;
      return { item, x, y };
    });
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 400 112');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', `${label}: ${sorted[0].date} – ${sorted[sorted.length - 1].date}`);
    svg.classList.add('detail-history-chart');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
    path.setAttribute('points', points.map(({ x, y }) => `${x},${y}`).join(' '));
    path.setAttribute('fill', 'none');
    path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', '3');
    path.setAttribute('stroke-linecap', 'round');
    path.setAttribute('stroke-linejoin', 'round');
    svg.append(path);
    points.forEach(({ item, x, y }) => {
      const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      circle.setAttribute('cx', String(x));
      circle.setAttribute('cy', String(y));
      circle.setAttribute('r', '4');
      circle.setAttribute('fill', 'currentColor');
      svg.append(circle);
    });
    field.append(svg);
  }
  const list = element('ol', null, 'detail-history-values');
  entries.forEach((item) => {
    list.append(element('li', `${item.date}: ${number(item.views_ceil)}`));
  });
  field.append(list);
  container.append(field);
}

function renderDetail(detail) {
  if (detail?.__persistedKeyword === true) {
    renderPersistedKeywordDetail(detail);
    return;
  }
  const content = $('#detail-content');
  content.replaceChildren();
  $('#detail-title').textContent = detail.display_keyword || detail.canonical_keyword || t('detail.title-fallback');
  $('#detail-subtitle').textContent = [detail.source || '—', detail.project || '—', date(detail.observation_date)].join(' · ');
  detailField(content, t('detail.score-status'), (detail.score == null
    ? t('detail.insufficient')
    : number(detail.score) + ' / 100') + ' · ' + localizedStatus('keywordstatus.', detail.status));
  detailField(content, t('detail.views-baseline'), number(detail.current_views_ceil) + ' / ' + number(detail.baseline));
  detailField(content, t('detail.ratio-date'), (detail.ratio == null ? '—' : number(detail.ratio) + '×')
    + ' · ' + number(detail.observed_baseline_days) + ' / 7');
  detailField(content, t('detail.algorithm'), detail.algorithm_version || '—');
  detailField(content, t('detail.categories'), Array.isArray(detail.categories) && detail.categories.length
    ? detail.categories.join(' · ')
    : 'NOT_AVAILABLE');
  detailField(content, t('detail.entity-commercial'), (typeof detail.entity_type === 'string' ? detail.entity_type : 'NOT_AVAILABLE')
    + ' · ' + (typeof detail.commercial_relevance === 'string' ? detail.commercial_relevance : 'NOT_ASSESSED'));
  detailField(content, t('detail.article-scope'), (typeof detail.article_original === 'string' ? detail.article_original : 'NOT_AVAILABLE')
    + ' · ' + (typeof detail.country_scope === 'string' ? detail.country_scope : 'NOT_AVAILABLE')
    + ' / ' + (typeof detail.access === 'string' ? detail.access : 'NOT_AVAILABLE'), true);
  const components = detail.score_components;
  detailField(content, t('detail.score-components'), components
    ? t('detail.components', {
      growth: number(components.growth),
      volume: number(components.volume),
      views: number(components.max_views_ceil),
    })
    : t('detail.not-enough-score'), true);
  const missing = Array.isArray(detail.missing_baseline_dates)
    ? detail.missing_baseline_dates.map((item) => item.date + ': ' + item.reason).join(' · ')
    : '';
  detailField(content, t('detail.missing-dates'), missing || t('detail.no-missing'), true);
  appendKeywordHistory(content, t('detail.observations'), detail.baseline_observations,
    t('detail.no-observations'));
  const classification = Array.isArray(detail.classification_evidence)
    ? detail.classification_evidence.map((item) => item.category + ': ' + item.matched_text + ' (' + item.rule_id + ')').join(' · ')
    : '';
  detailField(content, t('detail.classification'), classification || t('detail.no-classification'), true);
  detailField(content, t('detail.quality-flags'), Array.isArray(detail.quality_flags) && detail.quality_flags.length
    ? detail.quality_flags.join(' · ')
    : t('detail.no-flags'), true);
  const sourceUrl = safeEvidenceUrl(detail.evidence_url || detail.source_url);
  if (sourceUrl) {
    const evidence = element('div', null, 'detail-item detail-item--wide');
    evidence.append(element('small', t('detail.evidence-source')));
    const link = element('a', t('detail.open-wikimedia'));
    link.href = sourceUrl;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    evidence.append(link);
    content.append(evidence);
  }
}

function renderPersistedKeywordDetail(detail) {
  const content = $('#detail-content');
  content.replaceChildren();
  const keyword = detail.keyword || t('detail.title-fallback');
  $('#detail-title').textContent = keyword;
  const evidence = detail.evidence && typeof detail.evidence === 'object' ? detail.evidence : {};
  const sourceLabel = evidence.data_source === 'GOOGLE_TRENDS'
    ? t('source.name.google-trends') : localizedSourceName(detail.source);
  $('#detail-subtitle').textContent = [sourceLabel, detail.project,
    observationDateLabel(detail.observed_at)].filter(Boolean).join(' · ');
  const metrics = [];
  if (detail.source === 'google_trends_youtube_search') {
    if (Number.isInteger(evidence.top?.relative_search_interest)) {
      metrics.push(t('youtube.top-evidence', {
        rank: number(evidence.top.provider_rank),
        value: number(evidence.top.relative_search_interest),
      }));
    }
    if (evidence.rising?.breakout === true) {
      metrics.push(t('youtube.rising-breakout', { rank: number(evidence.rising.provider_rank) }));
    }
    else if (Number.isFinite(evidence.rising?.provider_growth_percent)) {
      const growth = evidence.rising.provider_growth_percent;
      metrics.push(t('youtube.rising-evidence', {
        rank: number(evidence.rising.provider_rank),
        value: (growth > 0 ? '+' : '') + number(growth),
      }));
    }
    const period = evidence.observation_period || {};
    detailField(content, t('youtube.scope'), [
      evidence.geography,
      period.start && period.end ? period.start + ' — ' + period.end : null,
      evidence.language_scope === 'English requested; provider language unfiltered'
        ? t('youtube.english-unfiltered') : t('youtube.language-unknown'),
    ].filter(Boolean).join(' · ') || t('common.unavailable'), true);
  }
  if (Number.isFinite(evidence.views_ceil)) metrics.push(t('detail.metric-pageviews', { value: number(evidence.views_ceil) }));
  if (Number.isFinite(evidence.approximate_views)) metrics.push(t('detail.metric-approximate-views', { value: number(evidence.approximate_views) }));
  if (Number.isInteger(evidence.provider_rank)) metrics.push(t('detail.metric-provider-rank', { value: number(evidence.provider_rank) }));
  if (typeof evidence.search_volume_display === 'string' && evidence.search_volume_display) {
    metrics.push(t('detail.metric-search-volume', { value: evidence.search_volume_display }));
  } else {
    const trendCluster = Array.isArray(evidence.trend_clusters) ? evidence.trend_clusters[0] : null;
    const searchVolume = trendCluster?.search_volume ?? evidence.search_volume;
    if (Number.isFinite(searchVolume)) {
      const approximateBucket = evidence.data_source === 'GOOGLE_TRENDS'
        && (evidence.search_volume_semantics || trendCluster?.search_volume_semantics)
          === 'PROVIDER_REPORTED_APPROXIMATE_BUCKET';
      metrics.push(t(approximateBucket ? 'detail.metric-approximate-search-bucket' : 'detail.metric-search-volume', {
        value: number(searchVolume),
      }));
    }
  }
  detailField(content, t('detail.source-evidence'), metrics.length
    ? metrics.join(' · ') : t('detail.no-observations'), true);
  const savedAlgorithmResults = Array.isArray(detail.algorithm_results) ? detail.algorithm_results : [];
  renderWorkspaceAlgorithmResults(content, savedAlgorithmResults);
  renderWorkspaceTrendAnalysisStatuses(content, Array.isArray(detail.trend_analysis_statuses) ? detail.trend_analysis_statuses : []);
  renderWorkspaceV5Runner(content, detail);
  const categories = Array.isArray(detail.classified_topic_categories)
    ? detail.classified_topic_categories.map((item) => item.name || item.id)
    : [];
  const classification = [
    detail.classification_status
      ? t(`classification.${detail.classification_status}`) : '',
    ...categories,
    ...(Array.isArray(detail.classification_rule_evidence)
      ? detail.classification_rule_evidence.map((item) => item.matched_text || item.rule_id).filter(Boolean)
      : []),
  ].filter(Boolean);
  detailField(content, t('detail.classification'), classification.join(' · ')
    || t('detail.no-classification'), true);
  const memberships = Array.isArray(detail.memberships) ? detail.memberships : [];
  detailField(content, t('detail.collections'), memberships.map((item) => item.name)
    .filter(Boolean).join(' · ') || t('detail.no-collections'), true);
  if (detail.__persistedKeyword && /^[a-f0-9]{64}$/i.test(detail.id || '')) {
    const explore = element('button', t('detail.explore-products'), 'button button-secondary');
    explore.type = 'button';
    explore.addEventListener('click', () => {
      $('#detail-dialog').close();
      document.dispatchEvent(new CustomEvent('trendscout:recommend-keywords', {
        detail: { keywordIds: [detail.id] },
      }));
    });
    content.append(explore);
    const recommend = element('a', t('ai.products.from-keyword'), 'button button-secondary');
    recommend.href = `/products?keyword_id=${encodeURIComponent(detail.id)}`;
    recommend.dataset.deepRoute = 'true';
    recommend.addEventListener('click', () => $('#detail-dialog').close());
    content.append(recommend);
  }
  if (detail.user_decision?.decision) {
    detailField(content, t('detail.user-decision'), detail.user_decision.decision);
  }
}

async function openDetail(id) {
  const workspace = currentWorkspace();
  if (workspace) {
    const sequence = ++state.detailSequence;
    const dialog = $('#detail-dialog');
    const content = $('#detail-content');
    state.detail = null;
    $('#detail-title').textContent = t('detail.loading');
    $('#detail-subtitle').textContent = '';
    content.replaceChildren();
    if (!dialog.open) dialog.showModal();
    try {
      let record = null;
      let after_id = null;
      do {
        const page = await queryWorkspaceRecords(workspace.root, { type: 'keyword', limit: 500, after_id });
        record = page.items.find((item) => item.id === id) || record;
        after_id = page.next_after_id;
      } while (after_id !== null && !record);
      if (!record) throw new Error('WORKSPACE_KEYWORD_NOT_FOUND');
      if (sequence !== state.detailSequence || !dialog.open || currentWorkspace()?.root !== workspace.root) return;
      const [sourceObservations, sourceSnapshots, youtubeQueries, allResults, allTrendStatuses] = await Promise.all([
        readWorkspaceKeywordObservations(workspace.root, record.id),
        readWorkspaceType(workspace.root, 'source_snapshot'),
        readWorkspaceType(workspace.root, 'youtube_query'),
        readWorkspaceType(workspace.root, 'algorithm_result'),
        readWorkspaceType(workspace.root, 'trend_analysis_status'),
      ]);
      const normalizeKeyword = value => String(value || '').normalize('NFKC').trim().toLocaleLowerCase('en-US');
      const relatedObservations = sourceObservations.filter(item => item.keyword_id === record.id);
      const relatedYoutube = youtubeQueries.filter(item => item.source_id === record.source_id
        && normalizeKeyword(item.keyword) === normalizeKeyword(record.keyword));
      const fetchIds = new Set([...relatedObservations, ...relatedYoutube].map(item => item.fetch_id).filter(Boolean));
      const relatedSnapshots = sourceSnapshots.filter(item => fetchIds.has(item.fetch_id)
        && item.source_id === record.source_id);
      const relatedResults = allResults.filter(item => normalizeKeyword(item.keyword) === normalizeKeyword(record.keyword)
        && (item.data_source_id || item.source_id) === record.source_id);
      const observationById = new Map([...relatedObservations, ...relatedYoutube].map(item => [item.id, item]));
      relatedResults.forEach(result => {
        if (result.data_mode) return;
        const modes = new Set((result.input_observation_ids || []).map(id => {
          const observation = observationById.get(id);
          const snapshot = observation && relatedSnapshots.find(item => item.fetch_id === observation.fetch_id);
          return snapshot?.data_mode || observation?.data_mode || null;
        }).filter(Boolean));
        result.data_mode = modes.size > 1 ? 'MIXED' : modes.values().next().value || 'UNKNOWN';
      });
      if (sequence !== state.detailSequence || !dialog.open || currentWorkspace()?.root !== workspace.root) return;
      state.detail = {
        ...record,
        display_keyword: record.keyword,
        canonical_keyword: record.keyword,
        source: record.source_id,
        project: [record.provider_id, record.property].filter(Boolean).join(' · '),
        observed_at: record.observation_date || record.observed_at,
        source_observations: relatedObservations,
        source_snapshots: relatedSnapshots,
        youtube_queries: relatedYoutube,
        algorithm_results: relatedResults,
        trend_analysis_statuses: allTrendStatuses.filter(item => item.keyword_id === record.id),
        __persistedKeyword: true,
      };
      renderDetail(state.detail);
    } catch (error) {
      if (sequence === state.detailSequence && dialog.open) {
        $('#detail-title').textContent = t('detail.load-error');
        detailField(content, t('detail.load-error'), error?.message || t('common.unavailable'), true);
      }
    }
    return;
  }
  if (!/^[a-f0-9]{64}$/i.test(id || '')) {
    return;
  }
  const persistedKeyword = state.persistedDatasetAvailable && !state.dataRunId;
  if (!state.dataRunId && !persistedKeyword) return;
  const runId = state.dataRunId;
  const sequence = ++state.detailSequence;
  const dialog = $('#detail-dialog');
  const content = $('#detail-content');
  state.detail = null;
  $('#detail-title').textContent = t('detail.loading');
  $('#detail-subtitle').textContent = '';
  content.replaceChildren();
  if (!dialog.open) {
    dialog.showModal();
  }
  try {
    if (state.persistedDatasetAvailable && !state.dataRunId) {
      const detail = await getJson('/api/v1/collections/keywords/' + encodeURIComponent(id), {
        locale: getLocale(),
      });
      if (sequence !== state.detailSequence || !dialog.open
          || !state.persistedDatasetAvailable || state.dataRunId) return;
      state.detail = { ...detail, __persistedKeyword: true };
      renderDetail(state.detail);
      return;
    }
    const detail = await getJson('/api/runs/' + encodeURIComponent(runId) + '/keywords/' + encodeURIComponent(id), {
      locale: getLocale(),
    });
    if (sequence !== state.detailSequence || !dialog.open || state.dataRunId !== runId) {
      return;
    }
    state.detail = detail;
    renderDetail(detail);
  } catch (error) {
    if (sequence === state.detailSequence && dialog.open) {
      state.detail = null;
      $('#detail-title').textContent = t('detail.load-error');
      detailField(content, t('detail.load-error'), getErrorMessage(error, 'error.detail-fetch'), true);
    }
  }
}

function syncKeywordRouteFilters(url) {
  if (url.pathname !== '/keywords') {
    state.query = '';
    state.sort = 'recent';
    state.datasetSource = '';
    state.datasetCategoryId = '';
    state.datasetTopicCategoryId = '';
    state.collectionFilters = new Set();
    state.datasetClassification = 'all';
    state.datasetEvidence = 'all';
    state.datasetDateFrom = '';
    state.datasetDateTo = '';
    state.pendingKeywordId = '';
    state.offset = 0;
    if ($('#search')) $('#search').value = '';
    if ($('#sort')) $('#sort').value = 'recent';
    if ($('#keyword-state-filter')) $('#keyword-state-filter').value = 'all';
    if ($('#keyword-source-filter')) $('#keyword-source-filter').value = '';
    if ($('#keyword-category-filter')) $('#keyword-category-filter').value = '';
    if ($('#keyword-classification-filter')) $('#keyword-classification-filter').value = 'all';
    if ($('#keyword-evidence-filter')) $('#keyword-evidence-filter').value = 'all';
    if ($('#keyword-date-from')) $('#keyword-date-from').value = '';
    if ($('#keyword-date-to')) $('#keyword-date-to').value = '';
    return;
  }
  const params = url.searchParams;
  state.query = params.get('q') || '';
  state.sort = params.get('sort') || 'recent';
  state.datasetSource = params.get('source') || '';
  state.datasetCategoryId = params.get('category_id') || '';
  state.datasetTopicCategoryId = params.get('topic_category_id') || '';
  state.collectionFilters = new Set(params.getAll('collection_ids').filter((value) => value.length <= 64));
  state.datasetClassification = params.get('classification') || 'all';
  state.datasetEvidence = params.get('evidence') || 'all';
  state.datasetDateFrom = params.get('date_from') || params.get('from') || '';
  state.datasetDateTo = params.get('date_to') || params.get('to') || '';
  state.pendingKeywordId = params.get('keyword_id') || '';
  state.offset = Number(params.get('offset') || 0) || 0;
  const keywordState = params.get('state') || 'all';
  if ($('#keyword-state-filter')) {
    $('#keyword-state-filter').value = ['all', 'unassigned', 'ai', 'manual', 'needs_review', 'excluded', 'non_topic']
      .includes(keywordState) ? keywordState : 'all';
  }
  if ($('#search')) $('#search').value = state.query;
  if ($('#sort')) $('#sort').value = state.sort;
  if ($('#keyword-source-filter')) $('#keyword-source-filter').value = state.datasetSource;
  if ($('#keyword-category-filter')) $('#keyword-category-filter').value = state.datasetTopicCategoryId;
  if ($('#keyword-classification-filter')) $('#keyword-classification-filter').value = state.datasetClassification;
  if ($('#keyword-evidence-filter')) $('#keyword-evidence-filter').value = state.datasetEvidence;
  if ($('#keyword-date-from')) $('#keyword-date-from').value = state.datasetDateFrom;
  if ($('#keyword-date-to')) $('#keyword-date-to').value = state.datasetDateTo;
}

function showView(name, { refresh = true, loadDashboard = true, updateRoute = true, replace = false } = {}) {
  if (name === 'main-content') {
    closeMobileNav();
    $('#main-content').focus();
    return;
  }
  const view = name === 'analysis' ? 'overview' : name === 'results' ? 'keywords' : name;
  const pathname = pathForView(view);
  const params = new URLSearchParams(window.location.search);
  if (name === 'analysis') params.set('tab', 'analysis');
  else if (name === 'overview') params.delete('tab');
  const search = params.toString() ? `?${params}` : '';
  if (updateRoute && (window.location.pathname !== pathname || window.location.search !== search || window.location.hash)) {
    const method = replace ? 'replaceState' : 'pushState';
    window.history[method](null, '', `${pathname}${search}`);
  }
  const route = resolveLocation({ pathname: window.location.pathname, search: window.location.search, hash: window.location.hash });
  if (route.replace || route.invalid) window.history.replaceState(null, '', `${route.pathname}${route.search}`);
  renderRoute(route, { refresh, loadDashboard });
}

function renderRoute(route, { refresh = true, loadDashboard = true } = {}) {
  const selected = route.page;
  const dashboardTab = route.tab || 'overview';
  const viewChanged = state.activeView !== selected || state.activeNav !== route.nav;
  document.documentElement.classList.toggle(
    'keyword-discovery-route', selected === 'overview' && route.nav === 'keywords',
  );
  $('[data-view="overview"]')?.setAttribute('aria-labelledby',
    route.nav === 'keywords' ? 'keyword-page-title' : 'overview-heading');
  state.activeView = selected;
  state.activeNav = route.nav;
  state.activeRoute = route;
  $$('[data-view]').forEach((panel) => { panel.hidden = panel.dataset.view !== selected; });
  $$('[data-nav]').forEach((link) => {
    const active = link.dataset.nav === route.nav;
    link.classList.toggle('active', active);
    if (active) {
      link.setAttribute('aria-current', 'page');
    } else {
      link.removeAttribute('aria-current');
    }
  });
  const advancedNavigation = $('.nav-advanced');
  if (advancedNavigation) advancedNavigation.open = ['runs', 'reports', 'algorithms'].includes(route.nav);
  $('#breadcrumb-current').textContent = t(route.nav === 'overview' && selected === 'overview'
    ? `dashboard.${dashboardTab}` : 'nav.' + route.nav);
  setDashboardTab(dashboardTab, false);
  document.dispatchEvent(new CustomEvent('trendscout:route', { detail: route }));
  if (selected === 'products') void loadProductLibrary();
  if (selected === 'sources' && route.itemId) openSourceDetail(route);
  else if (selected === 'sources') {
    state.sourceDetailPath = null;
    $$('#source-registry-list .source-capability-details').forEach((details) => { details.open = false; });
  } else state.sourceDetailPath = null;
  if (selected === 'sources') void loadWorkspaceSourceEvidence();
  const shouldLoadView = viewChanged || refresh;
  if (shouldLoadView && selected === 'overview' && loadDashboard) loadDashboardView();
  if (shouldLoadView && selected === 'collections') loadCollections();
  if (shouldLoadView && selected === 'algorithms') loadAlgorithmCatalog();
  if (shouldLoadView && selected === 'runs') runHistory.load();
  if (shouldLoadView && selected === 'reports') void reports.load();
  if (shouldLoadView && selected === 'settings') loadRuntimeStatus();
  if (route.focus) document.getElementById(route.focus)?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  closeMobileNav();
}

function openSourceDetail(route = state.activeRoute) {
  if (route?.page !== 'sources' || typeof route.itemId !== 'string') return false;
  const card = [...($('#source-registry-list')?.children || [])]
    .find((item) => item.dataset.sourceId === route.itemId);
  if (!card || !showSourceDetail(route.itemId, t, state.workspaceSummary)) return false;
  if (state.sourceDetailPath !== route.pathname) {
    state.sourceDetailPath = route.pathname;
    $('#source-center-detail')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  return true;
}

async function loadWorkspaceSourceEvidence() {
  const workspace = currentWorkspace();
  if (!workspace) {
    state.workspaceSummary = null;
    state.workspaceSummaryId = '';
    if (state.capabilities) renderSourceCapabilities(state.capabilities, t, { stale: state.capabilitiesStale });
    openSourceDetail(state.activeRoute);
    return;
  }
  try {
    const summary = await summarizeWorkspace(workspace.root);
    if (currentWorkspace()?.workspace_id !== workspace.workspace_id) return;
    state.workspaceSummary = summary;
    state.workspaceSummaryId = workspace.workspace_id;
    if (state.capabilities) renderSourceCapabilities(state.capabilities, t, {
      stale: state.capabilitiesStale, workspaceSummary: summary,
    });
    openSourceDetail(state.activeRoute);
  } catch (error) {
    setNotice('#keyword-notice', getErrorMessage(error, 'analysis.error'));
  }
}

function setDashboardTab(tab, updateRoute = true, focus = false) {
  const selected = tab === 'analysis' ? 'analysis' : 'overview';
  $$('[data-dashboard-tab]').forEach((button) => {
    const active = button.dataset.dashboardTab === selected;
    button.setAttribute('aria-selected', String(active));
    button.tabIndex = active ? 0 : -1;
    if (focus && active) button.focus();
  });
  $$('[data-dashboard-panel]').forEach((panel) => {
    panel.hidden = panel.dataset.dashboardPanel !== selected;
  });
  if (selected === 'analysis' && state.analytics?.view !== 'full') void loadAnalytics();
  if (updateRoute) {
    const pathname = pathForView('overview');
    const params = new URLSearchParams(window.location.search);
    if (selected === 'analysis') params.set('tab', 'analysis');
    else params.delete('tab');
    const search = params.toString() ? `?${params}` : '';
    if (window.location.pathname !== pathname || window.location.search !== search || window.location.hash) {
      window.history.pushState(null, '', `${pathname}${search}`);
      const route = resolveLocation({ pathname, search });
      renderRoute(route, { refresh: false });
    }
  }
  $('#breadcrumb-current').textContent = t(
    state.activeNav === 'overview' && state.activeView === 'overview'
      ? `dashboard.${selected}`
      : 'nav.' + (state.activeNav || 'overview'),
  );
}

function updateNavigationLabels() {
  $$('[data-nav]').forEach((link) => {
    const label = t('nav.' + link.dataset.nav);
    link.setAttribute('aria-label', label);
    link.title = label;
  });
  const advanced = $('.nav-advanced summary');
  if (advanced) {
    advanced.setAttribute('aria-label', t('nav.advanced'));
    advanced.title = t('nav.advanced');
  }
  const collapsed = $('#app-shell').classList.contains('sidebar-collapsed');
  $('#sidebar-collapse').setAttribute('aria-label', t(collapsed ? 'a11y.expand-nav' : 'a11y.collapse-nav'));
}

async function loadCollections({ appendInbox = false } = {}) {
  const activeWorkspace = currentWorkspace();
  if (activeWorkspace) {
    $('#collection-create').hidden = true;
    if (!workspaceCollections) {
      workspaceCollections = initializeWorkspaceCollections($('#workbench-root'), currentWorkspace);
    }
    workspaceCollectionsActive = true;
    await workspaceCollections.refresh();
    state.collections = workspaceCollections.items();
    state.collectionsLoaded = true;
    renderCollectionFilters();
    return;
  }
  $('#collection-create').hidden = false;
  if (!keywordWorkbenchPromise) {
    keywordWorkbenchPromise = import('./modules/keyword-workbench.js')
      .then(({ initializeKeywordWorkbench }) => initializeKeywordWorkbench())
      .catch((error) => {
        keywordWorkbenchPromise = null;
        throw error;
      });
  }
  const workbench = await keywordWorkbenchPromise;
  if (workspaceCollectionsActive && typeof workbench.rebuild === 'function') workbench.rebuild();
  workspaceCollectionsActive = false;
  await workbench.refresh();
  state.collections = workbench.items();
  state.collectionsLoaded = true;
  renderCollectionFilters();
}

function loadProductLibrary() {
  if (productLibrary) return productLibrary.load();
  if (!productLibraryPromise) {
    productLibraryPromise = import('./modules/product-library.js')
      .then(({ initializeProductLibrary }) => {
        productLibrary = initializeProductLibrary();
        return productLibrary.load();
      })
      .catch((error) => {
        productLibraryPromise = null;
        const message = $('#product-library-status-message');
        if (message) message.textContent = error?.message || t('product-library.load-error');
      });
  }
  return productLibraryPromise;
}

function isMobileNav() {
  return window.matchMedia('(max-width: 900px)').matches;
}

function setMobileNav(open) {
  const shell = $('#app-shell');
  const panel = $('#workspace-nav-panel');
  const toggle = $('#menu-toggle');
  const scrim = $('#nav-scrim');
  const visible = isMobileNav() && open;
  shell.classList.toggle('menu-open', visible);
  toggle.setAttribute('aria-expanded', String(visible));
  toggle.setAttribute('aria-label', t(visible ? 'a11y.close-nav' : 'a11y.open-nav'));
  scrim.hidden = !visible;
  panel.inert = isMobileNav() && !visible;
  if (visible) {
    const firstLink = panel.querySelector('a[href], button:not(:disabled), summary');
    firstLink?.focus();
  }
}

function closeMobileNav() {
  if (isMobileNav()) {
    const wasOpen = $('#app-shell').classList.contains('menu-open');
    setMobileNav(false);
    if (wasOpen) $('#menu-toggle').focus();
  }
}

async function loadAlgorithmCatalog() {
  renderWorkspaceV5Batch();
  const root = $('#algorithm-catalog');
  root.replaceChildren(element('p', t('algorithms.loading-catalog')));
  try {
    const workspace = currentWorkspace();
    let executionResult;
    let catalogResult;
    let runtimeCapabilities;
    if (workspace) {
      const [catalog, records] = await Promise.all([
        getJson('/api/v1/algorithms', { locale: getLocale() }),
        readWorkspaceType(workspace.root, 'algorithm_result'),
      ]);
      const items = records.map(record => {
        const result = record.result && typeof record.result === 'object' ? record.result : {};
        const status = String(result.status || record.status || 'COMPLETED').toUpperCase();
        return { algorithm_id: record.algorithm_id || 'UNKNOWN_ALGORITHM', status,
          keyword: record.keyword || '', value: result.trend_score ?? result.value ?? null,
          unit: result.trend_score_metric || result.unit || null,
          reason_code: result.reason_code || null, result_json: JSON.stringify(result) };
      });
      const summaries = new Map();
      for (const item of items) {
        const summary = summaries.get(item.algorithm_id) || { algorithm_id: item.algorithm_id,
          completed: 0, insufficient_data: 0, skipped: 0, failed: 0 };
        const countKey = ({ COMPLETED: 'completed', INSUFFICIENT_DATA: 'insufficient_data',
          SKIPPED: 'skipped' })[item.status] || 'failed';
        summary[countKey] += 1;
        summaries.set(item.algorithm_id, summary);
      }
      catalogResult = catalog;
      executionResult = { items, summary: [...summaries.values()] };
      runtimeCapabilities = startupCapabilities
        ? await startupCapabilities.then(() => state.capabilities) : state.capabilities;
    } else {
      const [execution, capabilities] = await Promise.all([
        getJson('/api/v1/algorithms/results', { locale: getLocale() }).catch(() => null),
        startupCapabilities
          ? startupCapabilities.then(() => state.capabilities)
          : Promise.resolve(state.capabilities),
      ]);
      executionResult = execution;
      runtimeCapabilities = capabilities;
    }
    // The results response carries the immutable registry catalogue. Keep the
    // small registry-only request as a resilience fallback when storage is
    // unavailable or an older backend is still serving the page.
    catalogResult = catalogResult || executionResult?.catalog
      || await getJson('/api/v1/algorithms', { locale: getLocale() });
    state.algorithmCatalog = catalogResult;
    state.algorithmResults = executionResult;
    state.runtimeCapabilities = runtimeCapabilities;
    populateAlgorithmFilters(state.algorithmCatalog.algorithms || []);
    renderAlgorithmCatalog();
    $('#algorithm-evaluation-status').textContent = `${translatedAlgorithmCode('evaluation',state.algorithmCatalog.evaluation_status)} · ${t('algorithms.evaluation-note')}`;
  } catch (error) {
    root.replaceChildren(element('p', getErrorMessage(error, 'error.detail-fetch')));
  }
}

function renderWorkspaceV5Batch() {
  const panel = $('#workspace-v5-batch');
  if (!panel) return;
  panel.replaceChildren();
  panel.append(element('h2', t('workspace.v5.batch-title')));
  panel.append(element('p', t('workspace.v5.batch-description')));
  const status = element('p', '', 'workspace-v5-batch-status');
  const button = element('button', t('workspace.v5.batch-continue'), 'button button-primary');
  button.type = 'button';
  button.addEventListener('click', async () => {
    const workspace = currentWorkspace();
    if (!workspace || button.disabled) return;
    let exhausted = false;
    button.disabled = true;
    status.textContent = getLocale() === 'vi' ? 'Đang đọc và nhóm evidence đã lưu…' : 'Reading and grouping saved evidence…';
    try {
      const totals = await continueWorkspaceV5Batch(workspace.root, { locale: getLocale(), maxBatches: 100,
        onProgress: progress => { status.textContent = `${getLocale() === 'vi' ? 'Đã xử lý' : 'Processed'} ${progress.processed}/${progress.selected} · ${progress.keyword}`; } });
      exhausted = totals.pending === 0;
      await refreshCurrentWorkspace();
      const livePanel = $('#workspace-v5-batch');
      const liveStatus = livePanel?.querySelector('.workspace-v5-batch-status') || status;
      const liveButton = livePanel?.querySelector('button') || button;
      liveStatus.textContent = `${getLocale() === 'vi' ? 'Trong phạm vi' : 'Scope'} ${totals.scope} · ${getLocale() === 'vi' ? 'đã xử lý' : 'processed'} ${totals.processed} · ${getLocale() === 'vi' ? 'đủ evidence' : 'eligible'} ${totals.eligible} · ${getLocale() === 'vi' ? 'thiếu evidence' : 'insufficient'} ${totals.insufficient} · ${getLocale() === 'vi' ? 'cần review' : 'review'} ${totals.review} · ${getLocale() === 'vi' ? 'lỗi' : 'failed'} ${totals.failed} · ${getLocale() === 'vi' ? 'còn chờ' : 'pending'} ${totals.pending}`;
      liveButton.disabled = exhausted;
    } catch (error) {
      status.textContent = error?.code || error?.message || (getLocale() === 'vi' ? 'Batch thất bại.' : 'Batch failed.');
    } finally {
      if (currentWorkspace()) {
        const liveButton = $('#workspace-v5-batch button') || button;
        liveButton.disabled = exhausted;
      }
    }
  });
  panel.append(button, status);
}

function populateAlgorithmFilters(items) {
  const family = $('#algorithm-family-filter');
  const source = $('#algorithm-source-filter');
  const priorFamily = family.value;
  const priorSource = source.value;
  const families = [...new Set(items.map((item) => item.family))].sort();
  const sources = [...new Set(items.flatMap((item) => item.sources.map((entry) => entry.source_id)))].sort();
  family.replaceChildren(new Option(t('algorithms.all-families'), ''), ...families.map((value) => new Option(translatedAlgorithmCode('family',value), value)));
  source.replaceChildren(new Option(t('algorithms.all-sources'), ''), ...sources.map((value) => new Option(localizedSourceName(value), value)));
  family.value = priorFamily;
  source.value = priorSource;
}

function renderAlgorithmCatalog() {
  const root = $('#algorithm-catalog');
  const all = state.algorithmCatalog?.algorithms || [];
  renderAlgorithmSignalStatus(all);
  const family = $('#algorithm-family-filter').value;
  const source = $('#algorithm-source-filter').value;
  const status = $('#algorithm-status-filter').value;
  const query = $('#algorithm-search').value.trim().toLocaleLowerCase();
  const methods = all.filter((item) => (!family || item.family === family)
    && ((!source && !status) || item.sources.some((entry) => (!source || entry.source_id === source) && (!status || entry.status === status)))
    && (!query || `${item.algorithm_id} ${item.name || ''} ${localizedAlgorithmName(item.algorithm_id)} ${item.description || ''} ${localizedAlgorithmMetadata(item,'description')}`.toLocaleLowerCase().includes(query)));
  $('#algorithm-filter-count').textContent=t('workbench.results-count',{count:number(methods.length)});
  root.replaceChildren();
  if (!methods.length) {
    root.append(element('p', t('algorithms.filter-empty')));
    return;
  }
  methods.forEach((item) => {
    const card = element('article', null, 'panel algorithm-card');
    const heading = element('div', null, 'panel-heading');
    const title = element('div');
    title.append(element('p', translatedAlgorithmCode('family', item.family), 'section-kicker'));
    const nameKey = `algorithms.name.${item.algorithm_id}`;
    const translatedName = t(nameKey);
    title.append(element('h2', translatedName === nameKey ? item.name : translatedName));
    heading.append(title);
    const compatible = item.sources.filter((entry) => entry.status !== 'INCOMPATIBLE');
    heading.append(element('span', translatedAlgorithmCode('status', compatible.length ? compatible[0].status : 'INCOMPATIBLE'), 'pill pill--gray'));
    card.append(heading);
    card.append(element('p', localizedAlgorithmMetadata(item,'description')));
    const counts = (state.algorithmResults?.summary || []).find((entry) => entry.algorithm_id === item.algorithm_id);
    card.append(element('p', counts
      ? t('algorithms.execution-summary', {
        completed: number(counts.completed), insufficient: number(counts.insufficient_data || 0),
        skipped: number(counts.skipped), failed: number(counts.failed),
      })
      : t(state.algorithmResults ? 'algorithms.no-results' : 'phoenix.algorithm-results-unavailable'), 'algorithm-execution-summary'));
    const examples = (state.algorithmResults?.items || []).filter((entry) => entry.algorithm_id === item.algorithm_id).slice(0, 3);
    if (examples.length) {
      const outputDetails = element('details', null, 'algorithm-details');
      outputDetails.append(element('summary', t('algorithms.latest-results')));
      const outputList = element('div', null, 'algorithm-result-examples');
      examples.forEach((entry) => {
        let result = {};
        try { result = JSON.parse(entry.result_json || '{}'); } catch { /* malformed old rows remain display-safe */ }
        const flags = Array.isArray(result.quality_flags)
          ? result.quality_flags.map((flag) => translatedAlgorithmCode('quality', flag)).join(', ') : '';
        const example = element('article', null, 'algorithm-result-example');
        example.append(element('h3', entry.keyword || t('common.unavailable')));
        const resultFields = element('dl', null, 'detail-list');
        addAlgorithmDetail(resultFields, t('algorithms.result-status'), translatedAlgorithmCode('result', entry.status));
        const value = entry.value == null
          ? translatedAlgorithmCode('reason', entry.reason_code)
          : `${number(entry.value)}${entry.unit ? ` ${localizedAlgorithmUnit(entry.unit)}` : ''}`;
        addAlgorithmDetail(resultFields, t('algorithms.result-value'), value);
        if (flags) addAlgorithmDetail(resultFields, t('algorithms.result-data-note'), flags);
        example.append(resultFields);
        outputList.append(example);
      });
      outputDetails.append(outputList);
      card.append(outputDetails);
    }
    const sourceRow = element('div', null, 'algorithm-source-icons');
    item.sources.forEach((entry) => {
      const sourceBadge = element('span', null, 'algorithm-source-badge');
      const sourceName = entry.display_name || entry.source_id.replaceAll('_', ' ');
      const currentSource = state.runtimeCapabilities?.sources?.find((source) => source.source_id === entry.source_id);
      const activeLive = state.runtimeCapabilities?.data_mode === 'LIVE'
        && state.runtimeCapabilities?.local_live_demo === true
        && currentSource?.enabled_for_current_operation === true;
      const glyph = createSourceMark(entry.source_id);
      glyph.classList.add('algorithm-source-glyph');
      glyph.classList.toggle('algorithm-source-glyph--active', activeLive);
      sourceBadge.append(glyph);
      sourceBadge.append(element('span', sourceName));
      sourceBadge.append(element('span', translatedAlgorithmCode('status', entry.status), 'algorithm-source-status'));
      sourceRow.append(sourceBadge);
    });
    card.append(sourceRow);
    const detail = element('details', null, 'algorithm-details');
    detail.append(element('summary', t('algorithms.requirements')));
    const list = element('dl', null, 'detail-list');
    addAlgorithmDetail(list, t('algorithms.input'), `${localizedAlgorithmMetric(item.input_metric)} (${localizedAlgorithmUnit(item.input_unit)})`);
    addAlgorithmDetail(list, t('algorithms.output'), `${localizedAlgorithmMetric(item.metric)} (${localizedAlgorithmUnit(item.unit)})`);
    addAlgorithmDetail(list, t('algorithms.minimum-samples'), item.minimum_samples);
    addAlgorithmDetail(list, t('algorithms.windows'), formatWindowRanges(item.supported_windows));
      addAlgorithmDetail(list, t('algorithms.execution-path'), localizedAlgorithmExecution(item.execution));
    addAlgorithmDetail(list, t('algorithms.missing-data'), localizedAlgorithmMetadata(item,'missing_data'));
    addAlgorithmDetail(list, t('algorithms.runtime'), localizedAlgorithmMetadata(item,'runtime_limit'));
    addAlgorithmDetail(list, t('algorithms.interpretation'), localizedAlgorithmMetadata(item,'interpretation'));
    addAlgorithmDetail(list, t('algorithms.limitations'), localizedAlgorithmMetadata(item,'limitations'));
    detail.append(list);
    card.append(detail);
    root.append(card);
  });
}

function translatedAlgorithmCode(kind, code) {
  if (!code) return t('common.unavailable');
  const key = `algorithms.${kind}.${String(code).toLowerCase()}`;
  const translated = t(key);
  return translated === key ? String(code).toLowerCase().replaceAll('_', ' ') : translated;
}

function localizedAlgorithmExecution(execution) {
  if (!execution || typeof execution.status !== 'string') return t('common.unavailable');
  const code = execution.status.toLowerCase();
  const label = translatedAlgorithmCode('execution', execution.status);
  const reasonKey = `algorithms.execution-reason.${code}`;
  const translatedReason = t(reasonKey);
  const reason = translatedReason === reasonKey ? execution.reason : translatedReason;
  return reason ? `${label} · ${reason}` : label;
}

function localizedAlgorithmUnit(unit) {
  if (!unit) return '';
  const key = `algorithms.unit.${String(unit).toLowerCase().replaceAll(' ','_')}`;
  const translated = t(key);
  return translated === key ? String(unit).replaceAll('_', ' ') : translated;
}

function renderAlgorithmSignalStatus(algorithms) {
  const root = $('#algorithm-signal-status');
  if (!root) return;
  if (!state.algorithmResults) { root.replaceChildren(element('p',t('phoenix.algorithm-results-unavailable'))); return; }
  const summaries = new Map((state.algorithmResults?.summary || [])
    .map((item) => [item.algorithm_id, item]));
  const groups = [
    { key: 'popularity', family: 'popularity' },
    { key: 'growth', family: 'growth' },
    { key: 'anomaly', family: 'anomaly' },
    { key: 'seasonality', family: 'seasonality' },
  ];
  const cards = groups.map(({ key, family }) => {
    const methods = algorithms.filter((item) => item.family === family);
    const totals = methods.reduce((sum, item) => {
      const result = summaries.get(item.algorithm_id);
      return {
        completed: sum.completed + (result?.completed || 0),
        insufficient: sum.insufficient + (result?.insufficient_data || 0),
        skipped: sum.skipped + (result?.skipped || 0),
        failed: sum.failed + (result?.failed || 0),
      };
    }, { completed: 0, insufficient: 0, skipped: 0, failed: 0 });
    const status = !methods.length || (!totals.completed && (totals.insufficient || totals.skipped))
      ? 'INSUFFICIENT_DATA' : totals.completed ? 'OBSERVED' : 'NOT_RUN';
    const card = element('article', null, 'algorithm-signal-card');
    card.append(element('h2', t(`algorithms.signal.${key}`)));
    card.append(element('strong', translatedAlgorithmCode('evaluation',status), `algorithm-signal-status algorithm-signal-status--${status.toLowerCase()}`));
    card.append(element('p', t(`algorithms.signal-counts.${key}`, {
      methods: methods.length, completed: totals.completed,
      insufficient: totals.insufficient, skipped: totals.skipped,
    })));
    return card;
  });
  const skipped = [...summaries.values()].reduce((total, item) =>
    total + (item.skipped || 0) + (item.insufficient_data || 0), 0);
  const insufficient = element('article', null, 'algorithm-signal-card algorithm-signal-card--wide');
  insufficient.append(element('h2', t('algorithms.signal.insufficient')));
  insufficient.append(element('strong', translatedAlgorithmCode('evaluation', 'INSUFFICIENT_DATA'), 'algorithm-signal-status algorithm-signal-status--insufficient_data'));
  insufficient.append(element('p', t('algorithms.signal-counts.insufficient', { skipped })));
  root.replaceChildren(...cards, insufficient);
}

function addAlgorithmDetail(list, label, value) {
  const row = element('div');
  row.append(element('dt', label), element('dd', value));
  list.append(row);
}

function bindEvents() {
  document.addEventListener('trendscout:organize-unclassified', async (event) => {
    const button = event.detail?.button;
    if (!(button instanceof HTMLButtonElement) || button.disabled) return;
    button.disabled = true;
    try {
      const result = await requestJson('/api/v1/collections/organize', {
        method: 'POST', locale: getLocale(),
      });
      if (typeof result?.fetch_id !== 'string' || !result.fetch_id) {
        throw new Error(t('runs.outcome.collection-failed'));
      }
      refreshCollectionJob(result.fetch_id, null, {
        force: true,
        onFinish: (job) => {
          button.disabled = false;
          if (job?.status === 'COMPLETED') void workbench.refresh();
        },
      });
    } catch (error) {
      button.disabled = false;
      $('#workbench-status').textContent = error.message || t('runs.outcome.collection-failed');
      $('#workbench-status').classList.add('notice--error');
    }
  });
  $('#analysis-source-filter').addEventListener('change', (event) => {
    state.analysisHistorySource = event.currentTarget.value;
    if (state.analytics) renderFilteredAnalysisHistory(state.analytics);
  });
  $('#analysis-period-filter').addEventListener('change', (event) => {
    state.analysisHistoryDays = event.currentTarget.value;
    if (state.analytics) renderFilteredAnalysisHistory(state.analytics);
  });
  renderDatasetSourceOptions();
  $('#keyword-state-filter').value = ['all', 'unassigned', 'ai', 'manual', 'needs_review', 'excluded', 'non_topic']
    .includes(initialQuery.get('state')) ? initialQuery.get('state') : 'all';
  $('#sort').value = ['recent', 'views', 'keyword', 'rank'].includes(state.sort) ? state.sort : 'recent';
  $('#keyword-classification-filter').value = state.datasetClassification;
  $('#keyword-evidence-filter').value = state.datasetEvidence;
  $('#keyword-date-from').value = state.datasetDateFrom;
  $('#keyword-date-to').value = state.datasetDateTo;
  renderDatasetFilterAvailability();
  $('#source-capabilities-retry').addEventListener('click', () => retryCapabilityCheck());
  $('#fetch-capabilities-retry').addEventListener('click', () => retryCapabilityCheck());
  $('#keyword-collection-filter-toggle').addEventListener('toggle', (event) => {
    if (event.currentTarget.open) void loadCollectionFilters();
  });
  $('#keyword-advanced-filter-toggle').addEventListener('toggle', (event) => {
    if (event.currentTarget.open) void loadCollectionFilters();
  });
  ['#keyword-source-filter', '#keyword-category-filter', '#keyword-classification-filter',
    '#keyword-evidence-filter', '#keyword-date-from', '#keyword-date-to']
    .forEach((selector) => $(selector).addEventListener('change', applyOverviewDatasetFilters));
  $('#keyword-filter-reset').addEventListener('click', resetDatasetFilters);
  $('#menu-toggle').addEventListener('click', () => setMobileNav(!$('#app-shell').classList.contains('menu-open')));
  $('#sidebar-collapse').addEventListener('click', () => {
    if (isMobileNav()) return;
    const shell = $('#app-shell');
    const collapsed = shell.classList.toggle('sidebar-collapsed');
    $('#sidebar-collapse').setAttribute('aria-expanded', String(!collapsed));
    $('#sidebar-collapse').setAttribute('aria-label', t(collapsed ? 'a11y.expand-nav' : 'a11y.collapse-nav'));
    try { localStorage.setItem('trendscout.sidebar-collapsed', String(collapsed)); } catch {}
    updateNavigationLabels();
  });
  try {
    const collapsed = localStorage.getItem('trendscout.sidebar-collapsed') === 'true';
    $('#app-shell').classList.toggle('sidebar-collapsed', collapsed);
    $('#sidebar-collapse').setAttribute('aria-expanded', String(!collapsed));
    $('#sidebar-collapse').setAttribute('aria-label', t(collapsed ? 'a11y.expand-nav' : 'a11y.collapse-nav'));
  } catch {}
  updateNavigationLabels();
  $('#nav-scrim').addEventListener('click', closeMobileNav);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeMobileNav();
    }
    if (event.key === 'Tab') {
      const dialog = $$('dialog[open]').at(-1);
      if (dialog) {
        const focusable = $$('a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary, [tabindex]:not([tabindex="-1"])', dialog)
          .filter((node) => !node.closest('[hidden]') && node.getClientRects().length > 0);
        if (!focusable.length) {
          event.preventDefault();
          dialog.focus();
          return;
        }
        const first = focusable[0];
        const last = focusable.at(-1);
        const focusOutside = !dialog.contains(document.activeElement);
        if (event.shiftKey && (focusOutside || document.activeElement === first)) {
          event.preventDefault();
          last.focus();
          return;
        }
        if (!event.shiftKey && (focusOutside || document.activeElement === last)) {
          event.preventDefault();
          first.focus();
          return;
        }
      }
    }
    if (isMobileNav() && $('#app-shell').classList.contains('menu-open') && event.key === 'Tab') {
      const focusable = $$('a[href], button:not(:disabled), summary', $('#workspace-nav-panel'))
        .filter((node) => !node.closest('[hidden]') && node.getClientRects().length > 0);
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });
  window.addEventListener('resize', () => setMobileNav($('#app-shell').classList.contains('menu-open')));
  const handleViewNavigation = () => {
    const url = new URL(window.location.href);
    syncKeywordRouteFilters(url);
    const route = resolveLocation({ pathname: url.pathname, search: url.search, hash: url.hash });
    if (route.replace || route.invalid) window.history.replaceState(null, '', `${route.pathname}${route.search}`);
    renderRoute(route, { refresh: false });
  };
  window.addEventListener('hashchange', handleViewNavigation);
  window.addEventListener('popstate', handleViewNavigation);
  document.addEventListener('click', (event) => {
    const link = event.target instanceof Element
      ? event.target.closest('a[data-route], a[data-goto], a[data-nav], a[data-source-detail-route], a[data-deep-route]')
      : null;
    if (!link) return;
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const url = new URL(link.href, window.location.href);
    if (url.origin !== window.location.origin) return;
    event.preventDefault();
    if (link.dataset.deepRoute) {
      window.history.pushState(null, '', `${url.pathname}${url.search}${url.hash}`);
      syncKeywordRouteFilters(url);
      renderRoute(resolveLocation({ pathname: url.pathname, search: url.search, hash: url.hash }));
      return;
    }
    if (link.dataset.sourceDetailRoute) {
      window.history.pushState(null, '', `${url.pathname}${url.search}${url.hash}`);
      renderRoute(resolveLocation({ pathname: url.pathname, search: url.search, hash: url.hash }));
      return;
    }
    syncKeywordRouteFilters(url);
    showView(link.dataset.route || link.dataset.goto || link.dataset.nav);
  });
  $$('[data-dashboard-tab]').forEach((button) => {
    button.addEventListener('click', () => setDashboardTab(button.dataset.dashboardTab));
    button.addEventListener('keydown', (event) => {
      const buttons = $$('[data-dashboard-tab]');
      const index = buttons.indexOf(button);
      let target = null;
      if (event.key === 'ArrowRight') target = buttons[(index + 1) % buttons.length];
      if (event.key === 'ArrowLeft') target = buttons[(index - 1 + buttons.length) % buttons.length];
      if (event.key === 'Home') target = buttons[0];
      if (event.key === 'End') target = buttons.at(-1);
      if (target) {
        event.preventDefault();
        setDashboardTab(target.dataset.dashboardTab, true, true);
      }
    });
  });
  $$('[data-nav]').forEach((link) => link.addEventListener('click', closeMobileNav));
  $$('[data-goto]').forEach((link) => link.addEventListener('click', closeMobileNav));
  $$('[data-close]').forEach((button) => {
    button.addEventListener('click', () => document.getElementById(button.dataset.close).close());
  });

  $('#load-run').addEventListener('click', () => loadRun($('#run-id').value));
  $('#settings-schedule-cancel').addEventListener('click',cancelScheduleEdit);
  $('#open-fetch').addEventListener('click', () => {
    activateFetchWhenReady(fetchController);
  });
  $('#open-cache-only-fetch').addEventListener('click', () => {
    activateFetchWhenReady(cacheOnlyFetchController);
  });
  $('#open-history-fetch').addEventListener('click', () => {
    if (state.fetchReady) historyFetchController.activate();
  });
  $('#empty-fetch').addEventListener('click', () => {
    if (state.fetchReady) activateFetchWhenReady(fetchController);
    else showView('overview');
  });
  $('#fetch-source-select').addEventListener('change', renderFetchPresentation);
  $('#run-id').addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      loadRun(event.currentTarget.value);
    }
  });

  $$('.filter-tab').forEach((button) => button.addEventListener('click', () => {
    $$('.filter-tab').forEach((tab) => {
      tab.classList.remove('active');
      tab.setAttribute('aria-pressed', 'false');
    });
    button.classList.add('active');
    button.setAttribute('aria-pressed', 'true');
    state.category = button.dataset.category;
    state.offset = 0;
    loadKeywords();
  }));
  let searchTimer;
  $('#search').value = state.query;
  $('#search').addEventListener('input', (event) => {
    clearTimeout(searchTimer);
    const query = event.currentTarget.value;
    searchTimer = setTimeout(() => {
      state.query = query;
      syncDatasetFiltersToUrl();
      state.offset = 0;
      state.selectedKeywordIds.clear();
      state.selectAllFiltered = false;
      loadKeywords();
    }, 350);
  });
  $('#sort').addEventListener('change', (event) => {
    state.sort = event.currentTarget.value;
    state.offset = 0;
    syncDatasetFiltersToUrl();
    loadKeywords();
  });
  $('#keyword-state-filter').addEventListener('change', () => {
    state.offset = 0;
    state.selectedKeywordIds.clear();
    state.selectAllFiltered = false;
    syncDatasetFiltersToUrl();
    loadKeywords();
  });
  $('#keyword-select-page').addEventListener('change', (event) => {
    state.selectAllFiltered = false;
    for (const row of $$('#rows tr')) {
      const checkbox = $('input[type="checkbox"]', row);
      if (!checkbox || checkbox.disabled) continue;
      const id = checkbox.dataset.keywordId;
      if (event.currentTarget.checked) state.selectedKeywordIds.add(id);
      else state.selectedKeywordIds.delete(id);
    }
    updateKeywordBulkUi();
  });
  $('#keyword-select-filtered').addEventListener('click', () => {
    state.selectAllFiltered = true;
    state.selectedKeywordIds.clear();
    updateKeywordBulkUi();
  });
  $('#keyword-recommend').addEventListener('click', () => {
    if (state.selectAllFiltered) {
      announce(t('ai.products.select-explicitly'), true);
      return;
    }
    const keywordIds = [...state.selectedKeywordIds];
    if (!keywordIds.length) {
      announce(t('ai.products.select-keywords'), true);
      return;
    }
    document.dispatchEvent(new CustomEvent('trendscout:recommend-keywords', { detail: { keywordIds } }));
  });
  $('#keyword-bulk-action').addEventListener('change', (event) => {
    const target = $('#keyword-bulk-target');
    target.disabled = ['EXCLUDE', 'RESTORE'].includes(event.currentTarget.value);
    target.required = !target.disabled;
  });
  $('#keyword-bulk-apply').addEventListener('click', async () => {
    if (!state.selectAllFiltered && !state.selectedKeywordIds.size) return;
    const action = $('#keyword-bulk-action').value;
    if (!['EXCLUDE', 'RESTORE'].includes(action) && !$('#keyword-bulk-target').value) {
      announce(t('dataset.choose-collection-error'));
      return;
    }
    const body = { action, keyword_ids: state.selectAllFiltered ? [] : [...state.selectedKeywordIds],
      all_filtered: state.selectAllFiltered };
    if (!['EXCLUDE', 'RESTORE'].includes(action)) body.collection_id = $('#keyword-bulk-target').value;
    const params = currentDatasetQuery();
    body.query = params.get('q');
    body.state = params.get('state');
    body.source = params.get('source') || '';
    body.collection_ids = params.getAll('collection_ids');
    const result = await requestJson('/api/v1/collections/bulk', {
      method: 'POST', body, locale: getLocale(),
    });
    state.selectedKeywordIds.clear();
    state.selectAllFiltered = false;
    $('#keyword-filter-total').textContent = `${result.updated} updated · ${result.skipped} skipped`;
    await loadLatestDataset();
    await loadKeywords();
  });
  $('#prev').addEventListener('click', () => {
    state.offset = Math.max(0, state.offset - state.limit);
    loadKeywords();
  });
  $('#next').addEventListener('click', () => {
    if (state.next !== null && state.next !== undefined) {
      state.offset = state.next;
      loadKeywords();
    }
  });
  ['#algorithm-family-filter', '#algorithm-source-filter', '#algorithm-status-filter']
    .forEach((selector) => $(selector).addEventListener('change', renderAlgorithmCatalog));
  $('#algorithm-search').addEventListener('input', renderAlgorithmCatalog);
  $('#detail-dialog').addEventListener('close', () => {
    state.detailSequence += 1;
    state.detail = null;
  });
  window.addEventListener('pagehide', () => {
    clearTimeout(state.pollTimer);
    clearTimeout(searchTimer);
    clearTimeout(state.capabilityRetryTimer);
    fetchController.dispose();
  });
  document.addEventListener('trendscout:locale', () => {
    updateNavigationLabels();
    relocalizeFetchSourceOptions($('#fetch-source-select'), t);
    renderTopicCategoryOptions();
    if (state.activeView === 'overview') void loadDashboardHighlights();
    if (state.activeNav === 'algorithms') loadAlgorithmCatalog();
    if (state.dataRunId || state.persistedDatasetAvailable) {
      loadKeywords();
    }
    if ($('#detail-dialog').open && state.detail) {
      renderDetail(state.detail);
    }
    if (state.capabilities) {
      renderSourceCapabilities(state.capabilities, t, {
        stale: state.capabilitiesStale, workspaceSummary: state.workspaceSummary,
      });
    }
    if (state.persistedDataset) renderPersistedDataset(state.persistedDataset);
    if (state.run) updateRun(state.run);
    if (state.analytics) {
      void loadAnalytics(state.analytics, { includeDetails: state.analytics.view === 'full' });
    }
    runHistory.relocalize();
    reports.relocalize();
    if (state.activeNav === 'settings') loadRuntimeStatus();
    renderFetchPresentation();
    $('#breadcrumb-current').textContent = t(state.activeNav === 'overview' && state.activeView === 'overview'
      ? 'dashboard.overview' : 'nav.' + (state.activeNav || 'overview'));
  });
}

function refreshWorkspaceBoundView() {
  window.setTimeout(() => {
    state.workspaceSummary = null;
    state.workspaceSummaryId = '';
    if (state.activeNav === 'collections') void loadCollections();
    if (state.activeView === 'overview') {
      void loadDashboardView();
      if (state.activeRoute?.tab === 'analysis') void loadAnalytics();
    }
    if (state.activeNav === 'keywords') void loadKeywords();
    if (state.activeNav === 'products') void loadProductLibrary();
    if (state.activeNav === 'sources') void loadWorkspaceSourceEvidence();
    if (state.activeNav === 'runs') runHistory.load();
    if (state.activeNav === 'reports') void reports.load();
    if (state.activeNav === 'algorithms') void loadAlgorithmCatalog();
  }, 0);
}

initializeLocale();
document.addEventListener('trendscout:workspace', refreshWorkspaceBoundView);
document.addEventListener('trendscout:workspace-cache-invalidated', () => {
  if (currentWorkspace()) void refreshCurrentWorkspace().catch(() => {});
});
// The initial route and the asynchronous local workspace config can resolve in either order.
document.addEventListener('trendscout:route', () => {
  if (currentWorkspace()) refreshWorkspaceBoundView();
});
initializeTheme();
initializeSettingsTabs();
initializeScheduleForm();
initializeAiUi();
const runHistory = initializeRunHistory({
  localizedRunType, localizedRunMode, localizedRunOutcome, localizedSourceName, localizedStatus,
  onResumeRecovery: resumeRecoveredFetch,
});
const reports = initializeReports();
bindEvents();
initializeWorkspaceManager();
setMobileNav(false);
document.documentElement.classList.remove('js-pending');
applyLastKnownCapabilities();
renderBackendConnection();
try { state.cachedDashboardSummary = readDashboardSummary(sessionStorage); } catch { /* Storage may be unavailable. */ }
if (state.cachedDashboardSummary) {
  const cached = state.cachedDashboardSummary;
  renderCachedDashboardSummary(cached);
  window.setTimeout(() => {
    if (state.cachedDashboardSummary !== cached) return;
    state.cachedDashboardSummary = null;
    try { sessionStorage.removeItem('trendscout.dashboard-summary.v1'); } catch { /* Storage may be unavailable. */ }
    for (const id of ['metric-records-stored', 'metric-topics-found', 'metric-unclassified', 'metric-last-fetch']) {
      $('#' + id).textContent = '—';
      $('#' + id + '-note').textContent = t('common.unavailable');
    }
    $('#dashboard-cache-state').textContent = t('dashboard.cache-expired');
  }, Math.max(0, cached.cachedAt + 300000 - Date.now()));
}
startupCapabilities = loadPublicCapabilities();
void startupCapabilities.then(() => resumeLatestPendingVercelCollectionJob());
const initialRoute = resolveLocation({ pathname: window.location.pathname, search: window.location.search, hash: window.location.hash });
if (initialRoute.replace || initialRoute.invalid) window.history.replaceState(null, '', `${initialRoute.pathname}${initialRoute.search}`);
renderRoute(initialRoute);
