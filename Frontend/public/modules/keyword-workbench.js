import { getJson, requestJson } from './api.js';
import { formatDate, formatNumber, formatTimestamp } from './format.js';
import { getLocale, t } from './i18n.js';

const $ = (selector, root = document) => root.querySelector(selector);
const make = (tag, value = '', className = '') => {
  const node = document.createElement(tag);
  if (value !== '') node.textContent = String(value);
  if (className) node.className = className;
  return node;
};
const labels = (key, fallback = key) => { const value = t(key); return value === key ? fallback : value; };
const formatted = (key, values, fallback = key) => { const value = t(key, values); return value === key ? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (_, name) => String(values[name] ?? '')) : value; };
function labelDialog(dialog, heading) {
  heading.id = `${dialog.id}-title`;
  dialog.setAttribute('aria-labelledby', heading.id);
  return heading;
}
const number = (value) => formatNumber(value, getLocale());
const date = (value) => value ? formatDate(value, getLocale()) : labels('common.unavailable', '—');
const state = { items: [], suggestions: [], summary: null, rows: [], total: null, offset: 0, limit: 25, sequence: 0, treeRenderSequence: 0,
  selected: new Set(), allFiltered: false, mode: 'AUTO_CREATE', expanded: new Set(), query: '',
  collectionId: '', filterState: 'all', classification: 'all', source: '', evidence: 'all', sort: 'recent',
  dateFrom: '', dateTo: '', pendingKeywordId: '', detailSequence: 0, detailTrigger: null, detailId: null, collectionSequence: 0,
  topHotSequence: 0, mobileOpen: false };
let aiPreview = null;
let aiPreviewRequestDigest = null;
let aiPreviewRequestKey = null;

function option(select, value, key, fallback = key) {
  const node = make('option', labels(key, fallback)); node.value = value; select.append(node); return node;
}
function safeEvidenceUrl(value) { try { const url=new URL(value);return url.protocol==='https:'&&!url.username&&!url.password&&/^(?:[a-z0-9-]+\.)*(?:wikipedia|wikimedia|wiktionary|wikiquote|wikibooks|wikinews|wikisource|wikiversity|wikivoyage|wikidata|mediawiki|wikifunctions)\.org$/i.test(url.hostname)?url.href:null; } catch { return null; } }
function sourceName(value) { const keys={wikimedia_pageviews_top_per_country:'source.name.wikimedia',youtube_video_search:'source.name.youtube',google_web_serp:'source.name.google',bing_web_serp:'source.name.bing'};return keys[value]?labels(keys[value],value):value||labels('common.unavailable','—'); }
function safeGoogleTrendsUrl(value) { try { const url=new URL(value);return url.protocol==='https:'&&!url.username&&!url.password&&url.hostname==='trends.google.com'?url.href:null; } catch { return null; } }
function safeSerpResultUrl(value) { try { const url=new URL(value);const host=url.hostname.toLowerCase();return url.protocol==='https:'&&!url.username&&!url.password&&!url.port&&host.includes('.')&&!host.endsWith('.localhost')&&host!=='localhost'&&!/^\d+(?:\.\d+){3}$/.test(host)?url.href:null; } catch { return null; } }
function googleTimestamp(value) { return value ? formatTimestamp(value, getLocale()) : labels('common.unavailable', 'â€”'); }
function appendGoogleTrendDetails(inspector, evidence, detail) {
  if (evidence.data_source !== 'GOOGLE_TRENDS') return;
  const clusters = Array.isArray(evidence.trend_clusters) ? evidence.trend_clusters : [];
  const panel = make('details', '', 'google-trend-evidence');
  panel.open = true;
  panel.append(make('summary', labels('workbench.google-details', 'Google Trends evidence')));
  const addRows = (target, rows) => {
    const grid = make('dl', '', 'workbench-detail-grid');
    for (const [key, value] of rows) {
      const item = make('div');
      item.append(make('dt', labels(key, key)), make('dd', value ?? labels('common.unavailable', 'Unavailable')));
      grid.append(item);
    }
    target.append(grid);
  };
  const modeKey = evidence.discovery_mode === 'RSS_LIMITED_DISCOVERY'
    ? 'fetch.discovery.rss-limited' : 'fetch.discovery.trending-now';
  addRows(panel, [
    ['workbench.google-discovery', labels(modeKey, evidence.discovery_mode || 'Unknown')],
    ['workbench.google-scope', labels('fetch.google-scope', 'US target, English')],
    ['workbench.google-data-mode', detail.data_mode || labels('common.unavailable', 'Unavailable')],
    ['workbench.google-window', Number.isInteger(evidence.time_window_hours)
      ? formatted('workbench.google-hours', { hours: evidence.time_window_hours }, '{hours} hours')
      : labels('workbench.google-window-unavailable', 'Not reported by this source')],
    ['workbench.google-delivery', labels(`fetch.delivery.${evidence.delivery_state || 'UNKNOWN'}`, evidence.delivery_state || 'Unknown')],
    ['workbench.google-source-time', googleTimestamp(evidence.provider_data_at || evidence.provider_created_at)],
    ['workbench.google-fetched-at', googleTimestamp(evidence.fetched_at)],
    ['workbench.google-cluster-count', number(clusters.length)],
  ]);
  const clusterList = make('div', '', 'google-trend-clusters');
  const visibleClusters = clusters.slice(0, 20);
  visibleClusters.forEach((cluster, index) => {
    const section = make('section', '', 'google-trend-cluster');
    section.append(make('h3', formatted('workbench.google-cluster-title', { index: number(index + 1) }, `Trend group ${index + 1}`)));
    const categories = Array.isArray(cluster.categories)
      ? cluster.categories.map((item) => typeof item?.name === 'string'
        ? `${item.name}${Number.isInteger(item.id) ? ` (${item.id})` : ''}`
        : labels('workbench.google-unknown-category', 'Unknown')).join(', ')
      : labels('workbench.google-unknown-category', 'Unknown');
    const related = Array.isArray(cluster.related_queries)
      ? (cluster.related_queries.map((item) => typeof item === 'string' ? item : item?.query)
        .filter((item) => typeof item === 'string' && item).join(', ')
        || labels('workbench.google-no-related', 'None reported'))
      : labels('common.unavailable', 'Unavailable');
    const bucket = typeof cluster.search_volume_display === 'string'
      ? cluster.search_volume_display
      : Number.isFinite(cluster.search_volume) ? number(cluster.search_volume) : labels('common.unavailable', 'Unavailable');
    const increase = Number.isFinite(cluster.increase_percentage)
      ? `${number(cluster.increase_percentage)}%` : labels('common.unavailable', 'Unavailable');
    const active = cluster.active === true ? labels('workbench.google-active', 'Active')
      : cluster.active === false ? labels('workbench.google-ended', 'Ended')
        : labels('common.unavailable', 'Unavailable');
    addRows(section, [
      ['workbench.google-traffic-bucket', formatted('workbench.google-bucket', { bucket }, '{bucket} (approximate provider bucket)')],
      ['workbench.google-increase', increase],
      ['workbench.google-active-status', active],
      ['workbench.google-categories', categories],
      ['workbench.google-related-queries', related],
      ['workbench.google-observed-from', googleTimestamp(cluster.started_at)],
      ['workbench.google-observed-to', googleTimestamp(cluster.ended_at)],
    ]);
    clusterList.append(section);
  });
  if (clusters.length > visibleClusters.length) {
    clusterList.append(make('p', formatted('workbench.google-cluster-limit', {
      shown: number(visibleClusters.length), total: number(clusters.length),
    }, 'Showing {shown} of {total} groups; all groups remain in source evidence.'), 'fine-print'));
  }
  panel.append(clusterList);
  const verification = evidence.serp_verification;
  if (verification && typeof verification === 'object') {
    const results = Array.isArray(verification.results) ? verification.results : [];
    const verificationPanel = make('section', '', 'google-serp-verification');
    verificationPanel.append(make('h3', labels('workbench.google-serp-title', 'Google Search verification')));
    addRows(verificationPanel, [
      ['workbench.google-serp-status', labels(`workbench.google-serp-status.${verification.status || 'UNKNOWN'}`, verification.status || 'Unknown')],
      ['workbench.google-serp-query', verification.query || labels('common.unavailable', 'Unavailable')],
      ['workbench.google-serp-result-count', Number.isInteger(verification.result_count)
        ? number(verification.result_count) : labels('common.unavailable', 'Unavailable')],
      ['workbench.google-serp-fetched-at', googleTimestamp(verification.fetched_at)],
    ]);
    const resultList = make('ol', '', 'google-serp-results');
    results.slice(0, 10).forEach((result) => {
      const item = make('li');
      const url = safeSerpResultUrl(result.canonical_url);
      if (url) {
        const link = make('a', result.title || result.canonical_url);
        link.href = url; link.target = '_blank'; link.rel = 'noopener noreferrer'; item.append(link);
      } else {
        item.append(make('span', result.title || labels('common.unavailable', 'Unavailable')));
      }
      if (Number.isInteger(result.provider_rank)) {
        item.append(make('small', formatted('workbench.google-serp-rank', {
          rank: number(result.provider_rank),
        }, 'Provider result position {rank}; not search volume.')));
      }
      resultList.append(item);
    });
    if (results.length > 10) {
      resultList.append(make('li', formatted('workbench.google-serp-limit', {
        shown: number(10), total: number(results.length),
      }, 'Showing {shown} of {total} results.'), 'fine-print'));
    }
    if (results.length) verificationPanel.append(resultList);
    panel.append(verificationPanel);
  }
  const bingVerification = evidence.bing_verification;
  if (bingVerification && typeof bingVerification === 'object') {
    const results = Array.isArray(bingVerification.results) ? bingVerification.results : [];
    const verificationPanel = make('section', '', 'bing-serp-verification');
    verificationPanel.append(make('h3', labels('workbench.bing-serp-title', 'Bing Search verification')));
    addRows(verificationPanel, [
      ['workbench.bing-serp-status', labels(
        `workbench.bing-serp-status.${bingVerification.status || 'UNKNOWN'}`,
        bingVerification.status || 'Unknown',
      )],
      ['workbench.bing-serp-query', bingVerification.query || labels('common.unavailable', 'Unavailable')],
      ['workbench.bing-serp-delivery', labels(
        `fetch.delivery.${bingVerification.delivery_state || 'UNKNOWN'}`,
        bingVerification.delivery_state || 'Unknown',
      )],
      ['workbench.bing-serp-result-count', Number.isInteger(bingVerification.result_count)
        ? number(bingVerification.result_count) : labels('common.unavailable', 'Unavailable')],
      ['workbench.bing-serp-provider-count', Number.isInteger(bingVerification.provider_result_count)
        ? number(bingVerification.provider_result_count) : labels('common.unavailable', 'Unavailable')],
      ['workbench.bing-serp-market', bingVerification.market || labels('common.unavailable', 'Unavailable')],
      ['workbench.bing-serp-language', bingVerification.language || labels('common.unavailable', 'Unavailable')],
      ['workbench.bing-serp-provider-time', googleTimestamp(bingVerification.provider_created_at)],
      ['workbench.bing-serp-fetched-at', googleTimestamp(bingVerification.fetched_at)],
      ['workbench.bing-serp-cache-state', results.find((result) => result?.cache_state)?.cache_state
        || labels('common.unavailable', 'Unavailable')],
    ]);
    const resultList = make('ol', '', 'bing-serp-results');
    results.slice(0, 10).forEach((result) => {
      const item = make('li');
      const url = safeSerpResultUrl(result.canonical_url);
      if (url) {
        const link = make('a', result.title || result.canonical_url);
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        item.append(link);
      } else {
        item.append(make('span', result.title || labels('common.unavailable', 'Unavailable')));
      }
      if (typeof result.snippet === 'string' && result.snippet) {
        item.append(make('p', result.snippet, 'fine-print'));
      }
      if (Number.isInteger(result.provider_rank)) {
        item.append(make('small', formatted('workbench.bing-serp-rank', {
          rank: number(result.provider_rank),
        }, 'Bing result position {rank}; not search volume.')));
      }
      resultList.append(item);
    });
    if (results.length > 10) {
      resultList.append(make('li', formatted('workbench.bing-serp-limit', {
        shown: number(10), total: number(results.length),
      }, 'Showing {shown} of {total} results.'), 'fine-print'));
    }
    if (results.length) verificationPanel.append(resultList);
    if (Array.isArray(bingVerification.limitations) && bingVerification.limitations.length) {
      verificationPanel.append(make('p', labels('workbench.bing-serp-limitations',
        'Bing SERP rank is a localized result position, not search volume or customer demand.'), 'fine-print'));
    }
    panel.append(verificationPanel);
  }
  inspector.append(panel);
}
function labelled(select, key, options, fallback = key) {
  const label = make('label', labels(key, fallback), 'workbench-filter'); label.append(select); return label;
}
function button(text, className = 'button button-secondary') { const node = make('button', text, className); node.type = 'button'; return node; }
let collectionPickerSequence = 0;
// Lucian UX/UI Prompt #031 · MIT · Copyright (c) 2026 Seokwoooo
// https://lucianlabs.dev/uxui-prompt/#031 · license: /dashboard/licenses/lucian-mit.txt
function collectionPicker(options, label) {
  const root = make('div', '', 'collection-picker');
  const trigger = button(labels('workbench.choose-target', 'Choose a target Collection'), 'collection-picker-trigger');
  trigger.setAttribute('role', 'combobox');
  trigger.setAttribute('aria-haspopup', 'listbox');
  trigger.setAttribute('aria-expanded', 'false');
  trigger.setAttribute('aria-label', label);
  const id = `collection-picker-${++collectionPickerSequence}`;
  const list = make('ul', '', 'collection-picker-list');
  list.id = id;
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', label);
  list.hidden = true;
  trigger.setAttribute('aria-controls', id);
  const choices = options.map((item, index) => {
    const optionNode = make('li', '', 'collection-picker-option');
    optionNode.setAttribute('role', 'option');
    optionNode.setAttribute('aria-selected', 'false');
    optionNode.tabIndex = -1;
    optionNode.dataset.value = item.value;
    optionNode.textContent = item.label;
    optionNode.addEventListener('pointermove', () => setActive(index));
    optionNode.addEventListener('click', () => choose(index));
    list.append(optionNode);
    return optionNode;
  });
  let value = '';
  let active = 0;
  let typeahead = '';
  let typeaheadTimer;
  const setActive = (index) => {
    if (!choices.length) return;
    active = (index + choices.length) % choices.length;
    choices.forEach((node, position) => {
      node.classList.toggle('is-active', position === active);
      if (position === active) list.setAttribute('aria-activedescendant', node.id || (node.id = `${id}-${position}`));
    });
    const choice = choices[active];
    if (choice.offsetTop < list.scrollTop) list.scrollTop = choice.offsetTop;
    else if (choice.offsetTop + choice.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = choice.offsetTop + choice.offsetHeight - list.clientHeight;
  };
  const close = (restoreFocus = false) => {
    list.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
    root.classList.remove('is-open');
    if (restoreFocus) trigger.focus();
  };
  const open = () => {
    if (!choices.length) return;
    list.hidden = false;
    const dialog = root.closest('dialog');
    const bounds = dialog?.getBoundingClientRect() || { top: 0, bottom: window.innerHeight };
    const triggerBounds = trigger.getBoundingClientRect();
    const configuredMax = Number.parseFloat(getComputedStyle(list).maxHeight) || 240;
    const desiredHeight = Math.min(list.scrollHeight, configuredMax);
    const aboveSpace = Math.max(0, triggerBounds.top - bounds.top - 12);
    const belowSpace = Math.max(0, bounds.bottom - triggerBounds.bottom - 12);
    const openAbove = belowSpace < desiredHeight && aboveSpace > belowSpace;
    const availableSpace = openAbove ? aboveSpace : belowSpace;
    list.style.maxHeight = `${Math.max(72, Math.min(configuredMax, availableSpace - 6))}px`;
    root.classList.toggle('opens-above', openAbove);
    trigger.setAttribute('aria-expanded', 'true');
    root.classList.add('is-open');
    const selectedIndex = options.findIndex((item) => item.value === value);
    setActive(selectedIndex >= 0 ? selectedIndex : 0);
    choices[active].focus();
  };
  const choose = (index) => {
    const item = options[index];
    if (!item) return;
    value = item.value;
    trigger.textContent = item.label;
    trigger.setAttribute('aria-label', `${label}: ${item.label}`);
    choices.forEach((node, position) => node.setAttribute('aria-selected', String(position === index)));
    close(true);
  };
  trigger.addEventListener('click', () => list.hidden ? open() : close());
  trigger.addEventListener('keydown', (event) => {
    if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key)) { event.preventDefault(); open(); }
  });
  list.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); setActive(active + (event.key === 'ArrowDown' ? 1 : -1)); choices[active].focus(); }
    else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); setActive(event.key === 'Home' ? 0 : choices.length - 1); choices[active].focus(); }
    else if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); choose(active); }
    else if (event.key === 'Escape') { event.preventDefault(); close(true); }
    else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
      typeahead += event.key.toLocaleLowerCase();
      clearTimeout(typeaheadTimer);
      typeaheadTimer = setTimeout(() => { typeahead = ''; }, 650);
      const start = active + 1;
      const match = [...options.slice(start), ...options.slice(0, start)].findIndex((item) => item.label.toLocaleLowerCase().startsWith(typeahead));
      if (match >= 0) { setActive((start + match) % options.length); choices[active].focus(); }
    }
  });
  root.addEventListener('keydown', (event) => { if (event.key === 'Escape' && !list.hidden) { event.preventDefault(); close(true); } });
  root.append(trigger, list);
  queueMicrotask(() => {
    const dialog = root.closest('dialog');
    if (!dialog) return;
    const dismissOutside = (event) => { if (!root.contains(event.target)) close(); };
    const cleanup = () => { dialog.removeEventListener('pointerdown', dismissOutside); clearTimeout(typeaheadTimer); };
    dialog.addEventListener('pointerdown', dismissOutside);
    dialog.addEventListener('close', cleanup, { once: true });
  });
  Object.defineProperty(root, 'value', { get: () => value });
  root.focus = () => trigger.focus();
  return root;
}
function status(text, error = false) { const node = $('#workbench-status'); node.textContent = text; node.classList.toggle('notice--error', error); }
function idsInQuery() { return state.collectionId ? [state.collectionId] : []; }

function sendProductRecommendationRequest(ids) {
  const keywordIds = [...new Set(ids)].filter((id) => typeof id === 'string' && id.length <= 64);
  if (!keywordIds.length) {
    status(labels('ai.products.select-keywords', 'Select at least one keyword.'), true);
    return;
  }
  document.dispatchEvent(new CustomEvent('trendscout:recommend-keywords', { detail: { keywordIds } }));
}

function buildAiReclassificationControls() {
  const details = make('details', '', 'workbench-ai-tools');
  details.append(make('summary', labels('ai.reclassify.title', 'AI reclassification')));
  const content = make('div', '', 'workbench-ai-tools-content');
  const scopeLabel = make('label', '', 'workbench-ai-field');
  scopeLabel.append(make('span', labels('ai.reclassify.scope', 'Keywords to review')));
  const scope = make('select'); scope.id = 'workbench-ai-scope';
  option(scope, 'selected', 'ai.reclassify.selected', 'Selected keywords');
  option(scope, 'collection', 'ai.reclassify.collection', 'A selected Collection');
  option(scope, 'unassigned', 'ai.reclassify.unassigned', 'Unassigned keywords');
  scopeLabel.append(scope);
  const collectionLabel = make('label', '', 'workbench-ai-field');
  collectionLabel.id = 'workbench-ai-collection-field'; collectionLabel.hidden = true;
  collectionLabel.append(make('span', labels('ai.reclassify.choose-collection', 'Choose Collection')));
  const collection = make('select'); collection.id = 'workbench-ai-collection';
  option(collection, '', 'dataset.choose-collection', 'Choose Collection');
  collectionLabel.append(collection);
  scope.addEventListener('change', () => { collectionLabel.hidden = scope.value !== 'collection'; });
  const previewButton = button(labels('ai.reclassify.preview', 'Preview AI changes'), 'button button-secondary');
  previewButton.id = 'workbench-ai-preview-trigger';
  previewButton.addEventListener('click', () => startAiPreview());
  const ideasButton = button(labels('ai.products.open-selected', 'Explore product ideas from selected keywords'));
  ideasButton.addEventListener('click', () => sendProductRecommendationRequest([...state.selected]));
  content.append(scopeLabel, collectionLabel, previewButton, ideasButton);
  const preview = make('div', '', 'workbench-ai-preview');
  preview.id = 'workbench-ai-preview'; preview.hidden = true;
  preview.setAttribute('role', 'status'); preview.setAttribute('aria-live', 'polite');
  content.append(preview); details.append(content);
  return details;
}

function classificationRequestError(error) {
  const code = error?.body?.detail?.code || error?.body?.code;
  const known = {
    AI_INPUT_CHANGED: 'ai.reclassify.stale', AI_PREVIEW_EXPIRED: 'ai.reclassify.expired',
    AI_QUOTA_EXHAUSTED: 'ai.error.quota', AI_RATE_LIMITED: 'ai.error.rate-limited',
    AI_POLICY_DENIED: 'ai.error.restricted', AI_DISABLED: 'ai.error.unavailable',
  };
  if (known[code]) return labels(known[code], code);
  if (error?.status === 429) return labels('ai.error.rate-limited', 'AI provider rate limited the request.');
  return labels('ai.error.request', 'The AI request could not be completed. Existing data was kept.');
}

function renderAiPreview() {
  const root = $('#workbench-ai-preview');
  if (!root) return;
  const trigger = $('#workbench-ai-preview-trigger');
  if (trigger) trigger.disabled = aiPreview?.loading === true;
  root.replaceChildren(); root.hidden = !aiPreview;
  if (!aiPreview) return;
  if (aiPreview.loading) { root.append(make('p', labels('ai.reclassify.loading', 'Preparing the classification preview…'))); return; }
  if (aiPreview.error) { root.append(make('p', aiPreview.error, 'notice notice--error')); return; }
  const result = aiPreview.result || {};
  root.append(make('h3', labels('ai.reclassify.preview-title', 'Review before applying')));
  if (aiPreview.applied) root.append(make('p', labels('ai.reclassify.applied', 'The saved preview was applied.')));
  if (aiPreview.rolledBack) root.append(make('p', labels('ai.reclassify.rolled-back', 'The AI membership change was rolled back.')));
  const statusCounts = new Map();
  for (const row of Array.isArray(result.classification_statuses) ? result.classification_statuses : []) {
    if (typeof row?.status === 'string') statusCounts.set(row.status, (statusCounts.get(row.status) || 0) + 1);
  }
  const changed = Array.isArray(result.changed_assignments) ? result.changed_assignments : [];
  const entries = [
    ['ai.reclassify.unchanged', 'Unchanged', result.unchanged_memberships?.length ?? statusCounts.get('UNCHANGED_MEMBERSHIP') ?? 0],
    ['ai.reclassify.new', 'New assignments', result.new_assignments?.length ?? statusCounts.get('NEW_AI_ASSIGNMENT') ?? 0],
    ['ai.reclassify.changed', 'Changed AI assignments', changed.filter((item) => item.collection_id !== null).length || statusCounts.get('AI_ASSIGNMENT_CHANGE') || 0],
    ['ai.reclassify.removed', 'Removed AI assignments', changed.filter((item) => item.collection_id === null).length || statusCounts.get('AI_ASSIGNMENT_REMOVAL') || 0],
    ['ai.reclassify.proposals', 'New proposals', result.proposals?.length ?? 0],
    ['ai.reclassify.unassigned-count', 'Unassigned', result.unassigned_keyword_ids?.length ?? 0],
    ['ai.reclassify.protected', 'User-protected', result.user_protected_keyword_ids?.length ?? statusCounts.get('USER_PROTECTED') ?? 0],
    ['ai.reclassify.skipped', 'Skipped', result.skipped_keyword_ids?.length ?? statusCounts.get('SKIPPED') ?? 0],
  ];
  const list = make('ul');
  for (const [key, fallback, value] of entries) {
    list.append(make('li', formatted('ai.reclassify.count', { label: labels(key, fallback), count: number(value) }, '{label}: {count}')));
  }
  root.append(list);
  for (const proposal of Array.isArray(result.proposals) ? result.proposals : []) {
    if (typeof proposal?.name === 'string') root.append(make('p', proposal.name));
  }
  const actions = make('div', '', 'workbench-proposal-actions');
  if (result.status === 'COMPLETED' && result.mode === 'PREVIEW' && !aiPreview.applied) {
    const apply = button(labels('ai.reclassify.apply', 'Apply this saved preview'), 'button button-primary');
    apply.addEventListener('click', () => applyAiPreview(aiPreview.job_id)); actions.append(apply);
  }
  if (!['COMPLETED', 'RUNNING'].includes(result.status) && aiPreview.job_id) {
    const resume = button(labels('ai.reclassify.resume', 'Resume deferred classification'));
    resume.addEventListener('click', () => resumeAiPreview(aiPreview.job_id)); actions.append(resume);
  }
  if (aiPreview.applied && result.membership_reconciliation_id && !aiPreview.rolledBack) {
    const rollback = button(labels('ai.reclassify.rollback', 'Roll back AI assignments'));
    rollback.addEventListener('click', () => rollbackAiPreview(result.membership_reconciliation_id)); actions.append(rollback);
  }
  if (actions.childElementCount) root.append(actions);
}

async function startAiPreview({ keywordIds = null } = {}) {
  if (aiPreview?.loading) return;
  let disclosure = $('#workbench-ai-preview')?.closest('details');
  while (disclosure) {
    disclosure.open = true;
    disclosure = disclosure.parentElement?.closest('details') || null;
  }
  const selectedScope = $('#workbench-ai-scope')?.value || 'selected';
  const body = { keyword_ids: [], collection_ids: [], include_unassigned: false, preview: true };
  if (Array.isArray(keywordIds)) body.keyword_ids = [...new Set(keywordIds)];
  else if (selectedScope === 'selected') {
    if (state.allFiltered) { status(labels('ai.reclassify.select-explicitly', 'Select up to 200 visible keywords; select-all-filtered is not a bounded AI scope.'), true); return; }
    body.keyword_ids = [...state.selected];
  } else if (selectedScope === 'collection') {
    const id = $('#workbench-ai-collection')?.value;
    const item = state.items.find((value) => value.id === id);
    if (!id || !item) { status(labels('ai.reclassify.choose-collection', 'Choose Collection first.'), true); return; }
    const size = item.subtree_unique_keyword_count ?? item.membership_count;
    body.collection_ids = [id];
  } else {
    const size = state.summary?.unclassified_keywords;
    if (!Number.isInteger(size)) { status(labels('ai.reclassify.scope-unavailable', 'The unassigned keyword count is unavailable. Reload Collections before continuing.'), true); return; }
    body.include_unassigned = true;
  }
  if (!body.keyword_ids.length && !body.collection_ids.length && !body.include_unassigned) { status(labels('ai.reclassify.no-selection', 'Select keywords or choose a Collection scope.'), true); return; }
  const requestDigest = JSON.stringify(body);
  if (requestDigest !== aiPreviewRequestDigest) {
    aiPreviewRequestDigest = requestDigest;
    aiPreviewRequestKey = `ui-${crypto.randomUUID()}`;
  }
  aiPreview = { loading: true }; renderAiPreview();
  try {
    const result = await requestJson('/api/v1/ai/classifications/reclassify', {
      method: 'POST', body, locale: getLocale(), headers: { 'Idempotency-Key': aiPreviewRequestKey },
    });
    aiPreview = { job_id: result.job_id, result }; renderAiPreview();
  } catch (error) { aiPreview = { error: classificationRequestError(error) }; renderAiPreview(); }
}

async function resumeAiPreview(jobId) {
  try {
    const result = await requestJson(`/api/v1/ai/jobs/${encodeURIComponent(jobId)}/resume`, { method: 'POST', locale: getLocale() });
    aiPreview = { ...aiPreview, result };
  } catch (error) { aiPreview = { ...aiPreview, error: classificationRequestError(error) }; }
  renderAiPreview();
}

async function applyAiPreview(jobId) {
  if (!jobId) return;
  try {
    const result = await requestJson(`/api/v1/ai/classifications/previews/${encodeURIComponent(jobId)}/apply`, { method: 'POST', locale: getLocale() });
    aiPreview = { ...aiPreview, applied: true, result }; await refresh();
  } catch (error) { aiPreview = { ...aiPreview, error: classificationRequestError(error) }; }
  renderAiPreview();
}

async function rollbackAiPreview(runId) {
  if (!runId || !window.confirm(labels('ai.reclassify.confirm-rollback', 'Roll back the AI assignment change?'))) return;
  try {
    await requestJson(`/api/v1/collections/reconciliation/${encodeURIComponent(runId)}/rollback`, { method: 'POST', locale: getLocale() });
    aiPreview = { ...aiPreview, rolledBack: true }; await refresh();
  } catch (error) { aiPreview = { ...aiPreview, error: classificationRequestError(error) }; }
  renderAiPreview();
}

function build() {
  const root = $('#workbench-root'); root.replaceChildren();
  const toolbar = make('div', '', 'workbench-toolbar');
  const toggle = button(labels('workbench.filters', 'Collections and filters'), 'button button-secondary workbench-menu-toggle');
  toggle.id = 'workbench-filter-toggle'; toggle.setAttribute('aria-expanded', 'false'); toggle.setAttribute('aria-controls', 'workbench-sidebar');
  toggle.addEventListener('click', () => setMobileOpen(!state.mobileOpen));
  const modeLabel = make('label', labels('collections.mode', 'Automatic classification'), 'workbench-mode');
  const mode = make('select'); mode.id = 'workbench-mode';
  option(mode, 'AUTO_CREATE', 'collections.mode-AUTO_CREATE', 'Create Collections');
  option(mode, 'SUGGEST_ONLY', 'collections.mode-SUGGEST_ONLY', 'Suggest only');
  option(mode, 'OFF', 'collections.mode-OFF', 'Off');
  mode.addEventListener('change', async () => {
    try { const result = await requestJson('/api/v1/collections/mode', { method: 'POST', body: { mode: mode.value }, locale: getLocale() }); state.mode = result.mode; status(labels('workbench.mode-saved', 'Classification setting saved')); }
    catch (error) { status(error.message || labels('collections.error', 'Could not save setting'), true); mode.value = state.mode; }
  });
  modeLabel.append(mode);
  const organization = make('details', '', 'workbench-organization');
  organization.append(make('summary', labels('collections.mode', 'Automatic classification')));
  const organizationContent = make('div', '', 'workbench-organization-content');
  organizationContent.append(modeLabel, buildAiReclassificationControls());
  organization.append(organizationContent);
  toolbar.append(toggle, organization);
  root.append(toolbar);
  const statusNode = make('p', '', 'notice notice--info'); statusNode.id = 'workbench-status'; statusNode.setAttribute('role', 'status'); statusNode.setAttribute('aria-live', 'polite'); root.append(statusNode);
  const layout = make('div', '', 'workbench-layout');
  const scrim=button(labels('a11y.close-nav','Close Collection filters'),'workbench-scrim');scrim.setAttribute('aria-label',labels('a11y.close-nav','Close Collection filters'));scrim.hidden=true;scrim.addEventListener('click',()=>setMobileOpen(false));
  const sidebar = make('aside', '', 'panel workbench-sidebar'); sidebar.id = 'workbench-sidebar';
  sidebar.inert=window.innerWidth<=900;
  const sideHead = make('div', '', 'workbench-side-head'); sideHead.append(make('h2', labels('workbench.collections', 'Collections')));
  const treeSearch = make('input'); treeSearch.type = 'search'; treeSearch.maxLength = 100; treeSearch.placeholder = labels('collections.search-placeholder', 'Find a Collection'); treeSearch.setAttribute('aria-label', labels('collections.search', 'Search Collections'));
  treeSearch.addEventListener('input', renderTree);
  sideHead.append(treeSearch); sidebar.append(sideHead);
  const tree = make('nav', '', 'workbench-tree'); tree.id = 'workbench-tree'; tree.setAttribute('aria-label', labels('workbench.collection-tree', 'Collection tree')); sidebar.append(tree);
  const all = button(labels('workbench.all-keywords', 'All keywords'), 'workbench-tree-item'); all.addEventListener('click', () => selectView('', 'all')); all.dataset.virtual = 'all'; tree.append(all);
  const unassigned = button(labels('workbench.unclassified', 'Not in a Collection'), 'workbench-tree-item'); unassigned.addEventListener('click', () => selectView('', 'unassigned')); unassigned.dataset.virtual = 'unassigned'; tree.append(unassigned);
  const proposals=make('details','','workbench-proposals');proposals.id='workbench-proposals';const proposalSummary=make('summary');proposalSummary.id='workbench-proposals-summary';proposals.append(proposalSummary);const proposalList=make('div','','workbench-proposal-list');proposalList.id='workbench-proposal-list';proposals.append(proposalList);sidebar.append(proposals);

  const divider=button('⋮','workbench-divider');
  divider.setAttribute('role','separator');divider.setAttribute('aria-orientation','vertical');
  divider.setAttribute('aria-label',labels('phoenix.resize-collections','Resize the Collection tree'));
  divider.setAttribute('aria-valuemin','210');divider.setAttribute('aria-valuemax','380');divider.setAttribute('aria-valuenow','220');
  let treeWidth=220;
  const setTreeWidth=(value)=>{const maximum=Math.max(210,Math.min(380,layout.getBoundingClientRect().width-816));treeWidth=Math.max(210,Math.min(maximum,Math.round(value)));layout.style.setProperty('--workbench-tree-width',`${treeWidth}px`);divider.setAttribute('aria-valuemax',String(maximum));divider.setAttribute('aria-valuenow',String(treeWidth));};
  divider.addEventListener('focus',()=>setTreeWidth(treeWidth));
  divider.addEventListener('pointerdown',event=>{if(event.button!==0)return;setTreeWidth(treeWidth);divider.setPointerCapture(event.pointerId);});
  divider.addEventListener('pointermove',event=>{if(divider.hasPointerCapture(event.pointerId))setTreeWidth(event.clientX-layout.getBoundingClientRect().left);});
  divider.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End','Escape'].includes(event.key))return;event.preventDefault();setTreeWidth(event.key==='Home'?210:event.key==='End'?380:event.key==='Escape'?220:treeWidth+(event.key==='ArrowLeft'?-10:10));});

  const main = make('div', '', 'workbench-main');
  const summary = make('div', '', 'workbench-summary'); summary.id = 'workbench-summary';
  const context = make('div', '', 'workbench-context');
  const contextTitle = make('h2', '', 'workbench-context-title'); contextTitle.id = 'workbench-context-title';
  const contextCount = make('span', '', 'workbench-context-count'); contextCount.id = 'workbench-context-count'; contextCount.setAttribute('aria-live', 'polite');
  const contextActions = make('div', '', 'workbench-context-actions');
  const productIdeas = button(labels('workbench.product-ideas', 'Explore product opportunities'), 'button button-secondary');
  productIdeas.id = 'workbench-product-ideas'; productIdeas.hidden = true;
  productIdeas.addEventListener('click', () => {
    if (state.collectionId) document.dispatchEvent(new CustomEvent('trendscout:product-ideas-collection', {
      detail: { collectionId: state.collectionId },
    }));
  });
  contextActions.append(contextCount, productIdeas);
  context.append(contextTitle, contextActions); main.append(context);
  const topHotPanel = make('section', '', 'collection-top-hot'); topHotPanel.id = 'collection-top-hot'; topHotPanel.hidden = true;
  const topHotHeading = make('h3', labels('workbench.top-hot-title', 'Top observed keywords'));
  const topHotStatus = make('p', '', 'collection-top-hot-status'); topHotStatus.id = 'collection-top-hot-status'; topHotStatus.setAttribute('aria-live', 'polite');
  const topHotGenerate = button(labels('workbench.top-hot-generate', 'Calculate Top Hot'), 'button button-secondary');
  topHotGenerate.id = 'collection-top-hot-generate'; topHotGenerate.addEventListener('click', generateTopHot);
  const topHotResults = make('div', '', 'collection-top-hot-results'); topHotResults.id = 'collection-top-hot-results';
  const topHotLimits = make('p', labels('workbench.top-hot-limit', 'One snapshot describes observed volume; it does not establish growth.'));
  topHotPanel.append(topHotHeading, topHotStatus, topHotGenerate, topHotResults, topHotLimits); main.append(topHotPanel);
  const filters = make('form', '', 'workbench-filters'); filters.addEventListener('submit', (event) => event.preventDefault());
  const query = make('input'); query.type = 'search'; query.maxLength = 100; query.placeholder = labels('keywords.search-placeholder', 'Search keywords'); query.setAttribute('aria-label', labels('keywords.search-label', 'Search keywords')); query.id = 'workbench-query';
  query.addEventListener('input', debounce(() => { state.query = query.value.trim(); state.offset = 0; changedFilters(); }, 250));
  const statusSelect = make('select'); statusSelect.id = 'workbench-state';
  option(statusSelect, 'all', 'workbench.state-all', 'All placement methods'); option(statusSelect, 'unassigned', 'workbench.unclassified', 'Not in a Collection');
  option(statusSelect, 'ai', 'workbench.auto-assigned', 'Organized automatically'); option(statusSelect, 'manual', 'workbench.user-added', 'Added by you');
  option(statusSelect, 'mixed', 'workbench.state-mixed', 'Mixed'); option(statusSelect, 'excluded', 'dataset.state-excluded', 'Excluded by you');
  option(statusSelect, 'non_topic', 'dataset.state-non-topic', 'Not a topic / system page');
  statusSelect.addEventListener('change', () => { state.filterState = statusSelect.value; state.offset = 0; changedFilters(); });
  const classification = make('select'); classification.id = 'workbench-classification';
  option(classification, 'all', 'workbench.classification-all', 'All classification results');
  option(classification, 'CLASSIFIED', 'workbench.classified', 'Identified'); option(classification, 'AMBIGUOUS', 'workbench.ambiguous', 'Needs review'); option(classification, 'UNKNOWN', 'workbench.unknown', 'Not enough context');
  classification.addEventListener('change', () => { state.classification = classification.value; state.offset = 0; changedFilters(); });
  const source = make('select'); source.id = 'workbench-source'; option(source, '', 'workbench.all-sources', 'All sources');
  source.addEventListener('change', () => { state.source = source.value; state.offset = 0; changedFilters(); });
  const evidence = make('select'); evidence.id = 'workbench-evidence'; option(evidence, 'all', 'workbench.all-evidence', 'All evidence'); option(evidence, 'metric', 'workbench.has-metric', 'Has metric'); option(evidence, 'algorithm', 'workbench.has-algorithm', 'Has algorithm result'); option(evidence, 'missing', 'workbench.missing-evidence', 'No metric or algorithm');
  evidence.addEventListener('change', () => { state.evidence = evidence.value; state.offset = 0; changedFilters(); });
  const sort = make('select'); sort.id = 'workbench-sort'; option(sort, 'recent', 'dataset.sort-recent', 'Most recent'); option(sort, 'keyword', 'sort.keyword', 'Keyword'); option(sort, 'views', 'sort.views', 'Views'); option(sort, 'rank', 'dataset.sort-rank', 'Rank');
  sort.addEventListener('change', () => { state.sort = sort.value; state.offset = 0; changedFilters(); });
  const from = make('input'); from.type = 'date'; from.setAttribute('aria-label', labels('workbench.from', 'Observed from')); from.id = 'workbench-from'; from.addEventListener('change', () => { state.dateFrom = from.value; state.offset = 0; changedFilters(); });
  const to = make('input'); to.type = 'date'; to.setAttribute('aria-label', labels('workbench.to', 'Observed through')); to.id = 'workbench-to'; to.addEventListener('change', () => { state.dateTo = to.value; state.offset = 0; changedFilters(); });
  const advanced=make('details','','workbench-advanced-filters');
  const advancedSummary=make('summary',labels('workbench.more-filters','More filters'));
  const advancedFields=make('div','','workbench-advanced-fields');
  for (const [control, key, fallback] of [[statusSelect,'workbench.assignment','Assignment'],[classification,'workbench.classification','Classification'],[source,'workbench.source','Source'],[evidence,'workbench.evidence','Evidence']]) advancedFields.append(labelled(control,key,null,fallback));
  const dateRange = make('div', '', 'workbench-date-range'); dateRange.append(from,to); advancedFields.append(dateRange);
  advanced.append(advancedSummary,advancedFields);
  const mobileFilterButton=button(labels('phoenix.filter-keywords','Filter keywords'),'button button-secondary workbench-mobile-filter-button');
  const filterDialog=make('dialog','','collection-dialog workbench-filter-sheet');filterDialog.id='workbench-filter-sheet';
  const filterHeading=make('div','','panel-heading');filterHeading.append(labelDialog(filterDialog,make('h2',labels('phoenix.filter-keywords','Filter keywords'))));
  const filterClose=button('×','text-button');filterClose.setAttribute('aria-label',labels('collections.cancel','Close'));filterClose.addEventListener('click',()=>filterDialog.close());filterHeading.append(filterClose);
  const filterCount=make('p','','workbench-filter-sheet-count');filterCount.id='workbench-filter-sheet-count';filterCount.setAttribute('aria-live','polite');
  const filterDone=button(labels('phoenix.show-results','Show results'),'button button-primary');filterDone.addEventListener('click',()=>filterDialog.close());
  filterDialog.append(filterHeading,filterCount,filterDone);root.append(filterDialog);
  mobileFilterButton.setAttribute('aria-haspopup','dialog');mobileFilterButton.setAttribute('aria-controls',filterDialog.id);
  mobileFilterButton.addEventListener('click',()=>{filterDialog.insertBefore(advancedFields,filterDone);filterDialog.showModal();filterClose.focus();});
  filterDialog.addEventListener('close',()=>{advanced.append(advancedFields);if(mobileFilterButton.isConnected&&window.innerWidth<=600)mobileFilterButton.focus();});
  filters.append(labelled(query,'keywords.search-label','Search'),labelled(sort,'keywords.sort-label','Sort'),mobileFilterButton,advanced);
  query.value=state.query;statusSelect.value=state.filterState;classification.value=state.classification;evidence.value=state.evidence;sort.value=state.sort;
  from.value=state.dateFrom;to.value=state.dateTo;
  main.append(filters);
  const activeFilters=make('div','','workbench-active-filters');activeFilters.id='workbench-active-filters';activeFilters.setAttribute('aria-live','polite');main.append(activeFilters);
  const mobilePageLabel = make('label', '', 'workbench-mobile-select');
  const mobilePageCheck = make('input'); mobilePageCheck.type = 'checkbox'; mobilePageCheck.id = 'workbench-mobile-page-check';
  mobilePageLabel.append(mobilePageCheck, make('span', labels('dataset.select-page', 'Select page'))); main.append(mobilePageLabel);
  const bulk = make('div', '', 'workbench-bulk'); bulk.id = 'workbench-bulk';
  const pageCheck = make('input'); pageCheck.type = 'checkbox'; pageCheck.id = 'workbench-page-check'; pageCheck.addEventListener('change', () => { if(pageCheck.checked&&state.selected.size+state.rows.filter(item=>!state.selected.has(item.id)).length>500){pageCheck.checked=false;status(labels('workbench.selection-limit','Select at most 500 rows manually, or use Select all matching for larger results.'),true);return;}state.allFiltered = false; for (const item of state.rows) pageCheck.checked ? state.selected.add(item.id) : state.selected.delete(item.id); renderTable(); });
  mobilePageCheck.addEventListener('change', () => { pageCheck.checked = mobilePageCheck.checked; pageCheck.dispatchEvent(new Event('change')); });
  const pageLabel = make('label', labels('dataset.select-page', 'Select page')); pageLabel.prepend(pageCheck); bulk.append(pageLabel);
  const allButton = button(labels('dataset.select-filtered', 'Select all matching results'), 'text-button'); allButton.addEventListener('click', () => { state.allFiltered = true; state.selected.clear(); renderTable(); }); bulk.append(allButton);
  const clearSelection=button(labels('workbench.clear-selection','Clear selection'),'text-button');clearSelection.addEventListener('click',()=>{state.allFiltered=false;state.selected.clear();renderTable();});bulk.append(clearSelection);
  const count = make('span'); count.id = 'workbench-selection-count'; bulk.append(count);
  const action = make('select'); action.id = 'workbench-action'; option(action, '', 'workbench.choose-action', 'Choose action');
  for (const [value,key,fallback] of [['ADD','dataset.action-add','Add'],['COPY','dataset.action-copy','Copy'],['MOVE','dataset.action-move','Move'],['REMOVE','dataset.action-remove','Remove'],['APPROVE','dataset.action-approve','Approve'],['REJECT','dataset.action-reject','Reject'],['EXCLUDE','dataset.action-exclude','Exclude'],['RESTORE','dataset.action-restore','Restore']]) option(action,value,key,fallback);
  const target = make('select'); target.id = 'workbench-target'; target.hidden = true; option(target, '', 'dataset.choose-collection', 'Choose Collection');
  const sourceTarget = make('select'); sourceTarget.id = 'workbench-source-target'; option(sourceTarget, '', 'workbench.source-collection', 'Source Collection'); sourceTarget.hidden = true;
  action.addEventListener('change', () => { const needs = !['','EXCLUDE','RESTORE'].includes(action.value); target.hidden = !needs; sourceTarget.hidden = action.value !== 'MOVE'; });
  const apply = button(labels('dataset.apply', 'Apply')); apply.addEventListener('click', runBulk);
  bulk.append(action,target,sourceTarget,apply); main.append(bulk);
  const tablePanel = make('div', '', 'panel table-panel workbench-table-panel');
  const tableWrap = make('div', '', 'table-wrap workbench-table-wrap');
  const table = make('table', '', 'workbench-table');
  const head = make('thead'); const header = make('tr');
  const selectionHeading = make('th');
  const headerCheck = make('input'); headerCheck.type = 'checkbox'; headerCheck.id = 'workbench-header-check';
  headerCheck.setAttribute('aria-label', labels('dataset.select-page', 'Select page'));
  headerCheck.addEventListener('change', () => { pageCheck.checked = headerCheck.checked; pageCheck.dispatchEvent(new Event('change')); });
  selectionHeading.append(headerCheck); header.append(selectionHeading);
  for (const key of ['workbench.keyword','workbench.collection','workbench.metric','table.date','workbench.classification']) header.append(make('th', labels(key, key)));
  const actionHead = make('th', labels('table.details','Details')); header.append(actionHead); head.append(header); table.append(head);
  const body = make('tbody'); body.id = 'workbench-rows'; table.append(body); tableWrap.append(table); tablePanel.append(tableWrap);
  const empty = make('div', '', 'empty-state'); empty.id = 'workbench-empty'; tablePanel.append(empty);
  const footer = make('div', '', 'table-footer workbench-footer'); const pageInfo = make('span'); pageInfo.id='workbench-page-info'; footer.append(pageInfo);
  const pager=make('div','','pagination'); const prev=button('←'); prev.id='workbench-prev'; prev.setAttribute('aria-label',labels('a11y.previous-page','Previous page')); prev.addEventListener('click',()=>{state.offset=Math.max(0,state.offset-state.limit);loadRows();});
  const next=button('→'); next.id='workbench-next'; next.setAttribute('aria-label',labels('a11y.next-page','Next page')); next.addEventListener('click',()=>{state.offset+=state.limit;loadRows();}); pager.append(prev,next); footer.append(pager); tablePanel.append(footer); main.append(tablePanel);
  const inspector=make('aside','','workbench-detail'); inspector.id='workbench-detail';inspector.setAttribute('role','region'); renderInspectorEmpty(inspector);
  layout.append(scrim,summary,sidebar,divider,main,inspector); root.append(layout);setTreeWidth(treeWidth);
  const formDialog=make('dialog','','collection-dialog'); formDialog.id='workbench-collection-dialog'; root.append(formDialog);
  renderTree();if(state.detailId)openDetail(state.detailId,null);
}

function debounce(fn, wait) { let timer; return (...args) => { clearTimeout(timer); timer=setTimeout(()=>fn(...args),wait); }; }
function queryParams() {
  const params=new URLSearchParams({q:state.query,state:state.filterState,classification:state.classification,evidence:state.evidence,sort:state.sort,limit:String(state.limit),offset:String(state.offset),include_algorithm_results:'false'});
  if(state.source) params.set('source',state.source); if(state.dateFrom) params.set('date_from',state.dateFrom); if(state.dateTo) params.set('date_to',state.dateTo);
  if(state.collectionId) params.append('collection_ids',state.collectionId); return params;
}
function usesDefaultKeywordPage() {
  return !state.query && state.filterState === 'all' && state.classification === 'all'
    && state.evidence === 'all' && !state.source && !state.dateFrom && !state.dateTo
    && !state.collectionId && state.sort === 'recent' && state.offset === 0
    && state.limit === 25;
}
function updateRoute() {
  const url=new URL(window.location.href); for(const key of ['q','state','classification','source','evidence','sort','from','to','collection_id','collection_ids','offset','keyword_id']) url.searchParams.delete(key);
  const collectionPath = url.pathname === '/collections' || url.pathname.startsWith('/collections/');
  if (collectionPath) {
    url.pathname = state.collectionId ? `/collections/${encodeURIComponent(state.collectionId)}` : '/collections';
  }
  if(state.query) url.searchParams.set('q',state.query); if(state.filterState!=='all') url.searchParams.set('state',state.filterState);
  if(state.classification!=='all') url.searchParams.set('classification',state.classification); if(state.source) url.searchParams.set('source',state.source);
  if(state.evidence!=='all') url.searchParams.set('evidence',state.evidence); if(state.sort!=='recent') url.searchParams.set('sort',state.sort);
  if(state.detailId) url.searchParams.set('keyword_id',state.detailId);
  if(state.dateFrom) url.searchParams.set('from',state.dateFrom); if(state.dateTo) url.searchParams.set('to',state.dateTo); if(state.collectionId&&!collectionPath) url.searchParams.set('collection_id',state.collectionId); if(state.offset) url.searchParams.set('offset',String(state.offset));
  window.history.replaceState(null,'',url.pathname+url.search+url.hash);
}
function changedFilters() { state.selected.clear(); state.allFiltered=false; renderActiveFilters(); updateRoute(); loadRows(); }
function renderActiveFilters() {
  const root=$('#workbench-active-filters');if(!root)return;const focusedKey=root.contains(document.activeElement)?document.activeElement.dataset.filterKey:null;root.replaceChildren();
  const filters=[
    ['filterState','all','#workbench-state',labels('workbench.assignment','Assignment')],
    ['classification','all','#workbench-classification',labels('workbench.classification','Classification')],
    ['source','','#workbench-source',labels('workbench.source','Source')],
    ['evidence','all','#workbench-evidence',labels('workbench.evidence','Evidence')],
    ['dateFrom','','#workbench-from',labels('workbench.from','Observed from')],
    ['dateTo','','#workbench-to',labels('workbench.to','Observed through')],
  ];
  for(const [key,defaultValue,selector,label] of filters){
    if(!state[key]||state[key]===defaultValue)continue;
    const control=$(selector);const value=control?.selectedOptions?.[0]?.textContent||state[key];const text=`${label}: ${value}`;
    const chip=button(`${text} ×`,'workbench-filter-chip');chip.dataset.filterKey=key;chip.setAttribute('aria-label',formatted('phoenix.remove-filter',{filter:text},'Remove filter: {filter}'));
    chip.addEventListener('click',()=>{state[key]=defaultValue;if(control)control.value=defaultValue;state.offset=0;renderTree();changedFilters();const next=root.querySelector('.workbench-filter-chip');(next||(window.innerWidth<=600?$('.workbench-mobile-filter-button'):$('#workbench-query')))?.focus();});root.append(chip);
  }
  root.hidden=!root.childElementCount;
  if(focusedKey)[...root.querySelectorAll('.workbench-filter-chip')].find(chip=>chip.dataset.filterKey===focusedKey)?.focus();
}
function selectView(id, filter) { state.collectionId=id; state.filterState=filter; state.offset=0; $('#workbench-state').value=filter; state.selected.clear(); state.allFiltered=false; if(window.innerWidth<=900&&state.mobileOpen)setMobileOpen(false); renderTree(); updateRoute(); loadRows(); loadTopHot(); }
function renderTopHot(result) {
  const statusNode=$('#collection-top-hot-status'), resultsNode=$('#collection-top-hot-results');
  if(!statusNode||!resultsNode)return;
  resultsNode.replaceChildren();
  if(!result){statusNode.textContent=labels('workbench.top-hot-not-generated','No saved ranking yet. Calculate one to create a snapshot.');return;}
  statusNode.textContent=result.status==='UNAVAILABLE'
    ?labels('workbench.top-hot-unavailable','The saved ranking is unavailable.')
    :result.status==='AVAILABLE'
    ?formatted('workbench.top-hot-support',{count:number(result.counts?.rankable_keywords??0)},'{count} comparable observations · ranked by observed volume')
    :labels('workbench.top-hot-insufficient','There is not enough comparable data to rank this Collection.');
  for(const cohort of Array.isArray(result.cohorts)?result.cohorts:[]){
    const section=make('section','','collection-top-hot-cohort');
    const scope=cohort.scope||{};
    const providerScope=scope.country
      ?formatted('workbench.top-hot-provider-scope',{country:scope.country},'Provider scope: {country}')
      :null;
    const label=[sourceName(scope.source_id),providerScope,scope.project,scope.observation_date].filter(Boolean).join(' · ');
    const unit=scope.unit==='approx_pageviews_upper_bound'
      ?labels('workbench.top-hot-unit-pageviews','approximate pageviews (upper bound)')
      :scope.unit||'';
    section.append(make('h4',label||labels('workbench.top-hot-scope','Observation scope')));
    if(cohort.status!=='AVAILABLE'){
      section.append(make('p',formatted('workbench.top-hot-minimum',{
        minimum:number(cohort.minimum_support),count:number(cohort.support_count),
      },'At least {minimum} comparable keywords are needed; this group has {count}.')));
    }else{
      const list=make('ol');
      for(const item of Array.isArray(cohort.items)?cohort.items:[]){
        const row=make('li');row.append(make('strong',item.keyword||labels('common.unavailable','—')));
        row.append(make('span',` · ${number(item.observed_value)} ${unit}`));list.append(row);
      }
      section.append(list);
    }
    resultsNode.append(section);
  }
  const baseline=make('p',labels('workbench.top-hot-baseline','Trend status: insufficient baseline. A single snapshot cannot show growth.'));
  resultsNode.append(baseline);
}
async function loadTopHot(){
  const panel=$('#collection-top-hot');if(!panel)return;
  const buttonNode=$('#collection-top-hot-generate');
  const sequence=++state.topHotSequence;
  if(!state.collectionId){panel.hidden=true;return;}
  panel.hidden=false;
  try{
    const result=await getJson(`/api/v1/collections/${encodeURIComponent(state.collectionId)}/top-hot`,{locale:getLocale()});
    if(sequence===state.topHotSequence)renderTopHot(result);
  }catch(error){
    if(sequence!==state.topHotSequence)return;
    const code=error?.body?.detail?.code||error?.body?.code;
    if(error?.status===404&&code==='TOP_HOT_NOT_GENERATED')renderTopHot(null);
    else renderTopHot({status:'UNAVAILABLE',cohorts:[],counts:{rankable_keywords:0}});
    if(!(error?.status===404&&code==='TOP_HOT_NOT_GENERATED'))status(error.message||labels('workbench.top-hot-load-error','Could not load the saved Top Hot snapshot.'),true);
  }
  if(buttonNode)buttonNode.disabled=false;
}
async function generateTopHot(){
  if(!state.collectionId)return;
  const buttonNode=$('#collection-top-hot-generate'), statusNode=$('#collection-top-hot-status');
  const sequence=++state.topHotSequence;
  if(buttonNode)buttonNode.disabled=true;
  if(statusNode)statusNode.textContent=labels('workbench.top-hot-calculating','Calculating comparable rankings…');
  try{
    const result=await requestJson(`/api/v1/collections/${encodeURIComponent(state.collectionId)}/top-hot`,{
      method:'POST',locale:getLocale(),
    });
    if(sequence===state.topHotSequence)renderTopHot(result);
  }catch(error){
    if(sequence===state.topHotSequence){
      renderTopHot({status:'UNAVAILABLE',cohorts:[],counts:{rankable_keywords:0}});
      status(error.message||labels('workbench.top-hot-load-error','Could not calculate Top Hot.'),true);
    }
  }finally{if(buttonNode&&sequence===state.topHotSequence)buttonNode.disabled=false;}
}
function nameOf(item) { const local=t(`topic.${item.category_id}`); return item.category_id&&local!==`topic.${item.category_id}`?local:item.name; }
function renderTree() {
  const tree=$('#workbench-tree'); if(!tree) return;
  const contextTitle=$('#workbench-context-title');
  if(contextTitle) contextTitle.textContent=state.collectionId ? nameOf(state.items.find(item=>item.id===state.collectionId)||{name:labels('workbench.collections','Collections')}) : state.filterState==='unassigned' ? labels('workbench.unclassified','Not in a Collection') : labels('workbench.all-keywords','All keywords');
  const productIdeas=$('#workbench-product-ideas'); if(productIdeas) productIdeas.hidden=!state.collectionId;
  const topHotPanel=$('#collection-top-hot'); if(topHotPanel) topHotPanel.hidden=!state.collectionId;
  const sidebar=tree.closest('.workbench-sidebar');const scrollTop=sidebar?.scrollTop??0;const pageX=window.scrollX,pageY=window.scrollY;const renderSequence=++state.treeRenderSequence;
  const focused=document.activeElement;const focusedRow=focused?.closest?.('[data-collection-node]');const focusId=focusedRow?.dataset.collectionId;const focusClass=focused?.classList.contains('workbench-disclosure')?'workbench-disclosure':focused?.classList.contains('workbench-tree-item')?'workbench-tree-item':focused?.classList.contains('workbench-context-button')?'workbench-context-button':'';
  const search=$('input[type="search"]',tree.parentElement)?.value.trim().toLocaleLowerCase()||'';
  for(const node of [...tree.querySelectorAll('[data-collection-node],.workbench-tree-children')]) node.remove();
  const children=new Map(); for(const item of state.items){const key=item.parent_id||''; if(!children.has(key))children.set(key,[]); children.get(key).push(item);}
  if(state.collectionId){const byId=new Map(state.items.map(item=>[item.id,item]));let parent=byId.get(state.collectionId)?.parent_id;const seen=new Set();while(parent&&byId.has(parent)&&!seen.has(parent)){seen.add(parent);state.expanded.add(parent);parent=byId.get(parent).parent_id;}}
  const hasMatch=(item,seen=new Set())=>{if(!search)return false;if(seen.has(item.id))return false;seen.add(item.id);if(`${nameOf(item)} ${item.description||''}`.toLocaleLowerCase().includes(search))return true;return(children.get(item.id)||[]).some(child=>hasMatch(child,seen));};
  const append=(parent,parentId='',depth=0)=>{for(const item of children.get(parentId)||[]){const matches=!search||`${nameOf(item)} ${item.description||''}`.toLocaleLowerCase().includes(search); const descendants=children.get(item.id)||[];
       const row=make('div','','workbench-tree-row'); row.dataset.collectionNode='';row.dataset.collectionId=item.id; row.style.setProperty('--tree-depth',depth); const active=state.collectionId===item.id;const descendantMatch=descendants.some(child=>hasMatch(child));if(search&&descendantMatch)state.expanded.add(item.id);
       if(descendants.length){const disclosure=button(state.expanded.has(item.id)?'⌄':'›','workbench-disclosure'); disclosure.setAttribute('aria-expanded',String(state.expanded.has(item.id))); disclosure.setAttribute('aria-label',labels(state.expanded.has(item.id)?'workbench.collapse':'workbench.expand',state.expanded.has(item.id)?'Collapse':'Expand')); disclosure.addEventListener('click',()=>{state.expanded.has(item.id)?state.expanded.delete(item.id):state.expanded.add(item.id);renderTree();}); row.append(disclosure);} else row.append(make('span','','workbench-disclosure-spacer'));
      const choose=button(nameOf(item),'workbench-tree-item'); choose.classList.toggle('is-active',active); choose.setAttribute('aria-current',active?'page':'false'); choose.addEventListener('click',()=>selectView(item.id,'all'));
       const countValue=item.subtree_unique_keyword_count??item.membership_count??item.direct_membership_count;
       const count=make('span',displayCount(countValue),'workbench-tree-count');
       count.title=countValue===null||countValue===undefined
         ?labels('workbench.count-unavailable','Keyword count unavailable')
         :formatted('workbench.subtree-count',{count:number(countValue)},'{count} unique keywords in this Collection and its subcollections');
       count.setAttribute('aria-label',count.title); choose.append(count); row.append(choose);
      const menu=button('•••','workbench-context-button'); menu.setAttribute('aria-label',labels('workbench.collection-actions','Collection actions')); menu.addEventListener('click',()=>openManageDialog(item)); row.append(menu);
       if(!matches&&search&&!descendantMatch) row.hidden=true; parent.append(row);
       if(descendants.length&&(state.expanded.has(item.id)||search&&descendantMatch)){const group=make('div','','workbench-tree-children');group.setAttribute('role','group');append(group,item.id,depth+1);parent.append(group);}
    }};
  append(tree); for(const node of tree.querySelectorAll('[data-virtual]'))node.classList.toggle('is-active',node.dataset.virtual==='all'?!state.collectionId&&state.filterState==='all':!state.collectionId&&state.filterState==='unassigned');
  const replacement=focusId&&focusClass?[...tree.querySelectorAll('[data-collection-node]')].find(row=>row.dataset.collectionId===focusId)?.querySelector(`.${focusClass}`):null;
  requestAnimationFrame(()=>{if(renderSequence!==state.treeRenderSequence)return;if(sidebar)sidebar.scrollTop=scrollTop;window.scrollTo(pageX,pageY);replacement?.focus({preventScroll:true});});
}
function setMobileOpen(open){state.mobileOpen=open;const sidebar=$('#workbench-sidebar'),toggle=$('#workbench-filter-toggle'),scrim=$('.workbench-scrim'); sidebar?.classList.toggle('is-open',open);if(sidebar)sidebar.inert=window.innerWidth<=900&&!open;if(scrim)scrim.hidden=!open; if(toggle){toggle.setAttribute('aria-expanded',String(open));if(open)sidebar.querySelector('input')?.focus({preventScroll:true});else toggle.focus({preventScroll:true});}}

async function refresh() {
  try {
    const sequence=++state.collectionSequence;
    const response=await getJson('/api/v1/collections',{locale:getLocale()});if(sequence!==state.collectionSequence)return;state.items=response.items||[];state.suggestions=response.suggestions||[];state.summary=response.summary??null;state.mode=response.mode||'AUTO_CREATE';
    const summaryFields=['eligible_keywords','assigned_keywords','unclassified_keywords','excluded_keywords','classified_keywords','ambiguous_keywords','unknown_keywords','ineligible_topic_keywords','ai_assigned_keywords','manually_managed_keywords','ai_created_collections'];
    if(!state.summary||summaryFields.some(key=>typeof state.summary[key]!=='number'))status(labels('workbench.summary-unavailable','Some keyword counts are not available yet. Check the connection and reload.'),true);
    const mode=$('#workbench-mode');if(mode)mode.value=state.mode;
    const source=$('#workbench-source');if(source){const current=state.source;source.replaceChildren();option(source,'','workbench.all-sources','All sources');for(const value of response.summary?.sources||[]){const op=make('option',sourceName(value));op.value=value;source.append(op);}source.value=current;}
    const target=$('#workbench-target'),moveSource=$('#workbench-source-target'); if(target){target.replaceChildren();option(target,'','dataset.choose-collection','Choose Collection');for(const item of state.items){const op=make('option',nameOf(item));op.value=item.id;target.append(op);}}
    const aiTarget=$('#workbench-ai-collection');if(aiTarget){const current=aiTarget.value;aiTarget.replaceChildren();option(aiTarget,'','dataset.choose-collection','Choose Collection');for(const item of state.items){const op=make('option',nameOf(item));op.value=item.id;aiTarget.append(op);}if(state.items.some(item=>item.id===current))aiTarget.value=current;}
    if(moveSource){moveSource.replaceChildren();option(moveSource,'','workbench.source-collection','Source Collection');for(const item of state.items){const op=make('option',nameOf(item));op.value=item.id;moveSource.append(op);}}
    renderTree();renderSuggestions();renderSummary();renderAiPreview();
    await Promise.all([
      loadRows(usesDefaultKeywordPage() ? response.keyword_page : null),
      loadTopHot(),
    ]);
  } catch(error){state.items=[];state.suggestions=[];state.summary=null;state.rows=[];state.total=null;state.selected.clear();state.allFiltered=false;renderTree();renderSuggestions();renderSummary();renderAiPreview();renderTable();status(error.message||labels('collections.error','Could not load Collections'),true);}
}
async function loadRows(preloadedResult = null) {
  const sequence = ++state.sequence;
  if (!$('#workbench-rows')) return;
  try {
    const result = preloadedResult && Array.isArray(preloadedResult.items)
      && Number.isInteger(preloadedResult.total)
      ? preloadedResult
      : await getJson('/api/v1/datasets/latest/keywords?' + queryParams(), { locale: getLocale() });
    if (sequence !== state.sequence) return;
    state.rows = Array.isArray(result.items) ? result.items : [];
    state.total = Number.isInteger(result.total) && result.total >= 0 ? result.total : null;
    renderTable();
    if (state.total === null) {
      status(labels('workbench.rows-unavailable', 'Keyword count is unavailable. Reload to try again.'), true);
    }
    const keywordId = state.pendingKeywordId;
    state.pendingKeywordId = '';
    if (/^[a-f0-9]{64}$/i.test(keywordId)) {
      void openDetail(keywordId, null);
    }
  } catch (error) {
    if (sequence !== state.sequence) return;
    state.rows = [];
    state.total = null;
    renderTable();
    status(error.message || labels('error.keyword-fetch', 'Could not load keywords'), true);
  }
}
function displayCount(value){return value===null||value===undefined?labels('common.unavailable','—'):number(value);}
function renderSummary(){const summary=$('#workbench-summary');if(!summary)return;summary.replaceChildren();const s=state.summary||{};for(const [key,value] of [['workbench.keywords',s.eligible_keywords],['workbench.in-collections',s.assigned_keywords],['workbench.unclassified',s.unclassified_keywords],['workbench.excluded',s.excluded_keywords]]){const card=make('div','','workbench-stat');card.append(make('span',labels(key,key)),make('strong',displayCount(value)));summary.append(card);}const note=make('p','','workbench-summary-note');note.textContent=formatted('workbench.summary-detail',{classified:displayCount(s.classified_keywords),ambiguous:displayCount(s.ambiguous_keywords),unknown:displayCount(s.unknown_keywords),ineligible:displayCount(s.ineligible_topic_keywords),automatic:displayCount(s.ai_assigned_keywords),manual:displayCount(s.manually_managed_keywords),created:displayCount(s.ai_created_collections)},'Classification: {classified} clear, {ambiguous} uncertain, {unknown} lacking context, {ineligible} not a topic. Placed automatically: {automatic}; added by you: {manual}; new Collections: {created}.');summary.append(note);if(Number.isInteger(s.unclassified_keywords)&&s.unclassified_keywords>0){const process=button(labels('workbench.process-unclassified','Classify unassigned keywords'),'button button-primary');process.id='workbench-process-unclassified';process.addEventListener('click',()=>document.dispatchEvent(new CustomEvent('trendscout:organize-unclassified',{detail:{button:process}})));summary.append(process);}}
function renderSuggestions() {
  const details = $('#workbench-proposals');
  const summary = $('#workbench-proposals-summary');
  const list = $('#workbench-proposal-list');
  if (!details || !summary || !list) return;
  summary.textContent = formatted('workbench.proposals', {
    count: number(state.suggestions.length),
  }, 'Suggested topics (' + number(state.suggestions.length) + ')');
  list.replaceChildren();
  details.hidden = !state.suggestions.length;

  state.suggestions.forEach((proposal, index) => {
    const card = make('article', '', 'workbench-proposal');
    const title = make('h3', proposal.name || labels('common.unavailable', 'Unavailable'));
    const description = make('p', proposal.description || labels('common.unavailable', 'Unavailable'));
    card.append(title, description);

    const support = parseSupportIds(proposal.support_ids);
    let supportDetail = null;
    const selectedSupport = new Set(support);
    card.append(make('small', formatted('workbench.proposal-support', {
      count: number(support.length),
    }, 'Supported by ' + number(support.length) + ' keywords')));
    if (typeof proposal.reason === 'string' && proposal.reason.trim()) {
      card.append(make('p', proposal.reason, 'fine-print'));
    } else {
      card.append(make('p', labels('workbench.proposal-reason-unavailable',
        'The proposal reason was not reported.'), 'fine-print'));
    }
    if (typeof proposal.uncertainty === 'string' && proposal.uncertainty.trim()) {
      card.append(make('p', formatted('ai.proposal.uncertainty', { value: proposal.uncertainty }, 'Uncertainty: {value}'), 'fine-print'));
    }
    const sourceIds = Array.isArray(proposal.source_ids) ? proposal.source_ids : [];
    card.append(make('small', formatted('ai.proposal.evidence-meta', {
      sources: sourceIds.map(sourceName).join(', ') || labels('common.unavailable', 'Unavailable'),
      count: number(Array.isArray(proposal.evidence_ids) ? proposal.evidence_ids.length : 0),
    }, 'Sources: {sources} · Evidence references: {count}')));

    const edit = make('details', '', 'workbench-proposal-edit');
    edit.append(make('summary', labels('workbench.proposal-edit', 'Review and edit')));
    const nameLabel = make('label', '', 'workbench-proposal-field');
    const nameCaption = make('span', labels('workbench.proposal-name', 'Collection name'));
    const nameInput = make('input');
    nameInput.id = 'proposal-name-' + index;
    nameInput.maxLength = 80;
    nameInput.required = true;
    nameInput.value = typeof proposal.name === 'string' ? proposal.name : '';
    nameLabel.htmlFor = nameInput.id;
    nameLabel.append(nameCaption, nameInput);
    const descriptionLabel = make('label', '', 'workbench-proposal-field');
    const descriptionCaption = make('span', labels('workbench.proposal-description', 'Description'));
    const descriptionInput = make('textarea');
    descriptionInput.id = 'proposal-description-' + index;
    descriptionInput.maxLength = 1200;
    descriptionInput.rows = 3;
    descriptionInput.value = typeof proposal.description === 'string' ? proposal.description : '';
    descriptionLabel.htmlFor = descriptionInput.id;
    descriptionLabel.append(descriptionCaption, descriptionInput);
    edit.append(nameLabel, descriptionLabel);

    const evidence = make('details', '', 'workbench-proposal-evidence');
    evidence.append(make('summary', labels('workbench.proposal-supporting-keywords',
      'Supporting keywords')));
    const evidenceList = make('ul');
    const evidenceStatus = make('p', labels('ai.proposal.support-prompt',
      'Open to load all saved keywords, sources, and observation dates.'), 'fine-print');
    evidence.append(evidenceList, evidenceStatus);
    async function loadProposalSupport() {
      if (supportDetail) return supportDetail;
      if (evidence.dataset.loaded === 'loading') return null;
      evidence.dataset.loaded = 'loading';
      evidenceStatus.textContent = labels('common.loading', 'Loading');
      const ids = support.filter((id) => typeof id === 'string' && id.length <= 64);
      if (!ids.length) {
        evidenceStatus.textContent = labels('workbench.proposal-support-unavailable',
          'Supporting keyword records are unavailable.');
        evidence.dataset.loaded = 'true';
        return null;
      }
      try {
        supportDetail = await getJson('/api/v1/collections/suggestions/'
          + encodeURIComponent(proposal.id), { locale: getLocale() });
        const records = Array.isArray(supportDetail.keywords) ? supportDetail.keywords : [];
        selectedSupport.clear();
        for (const id of parseSupportIds(supportDetail.support_ids)) selectedSupport.add(id);
        evidenceList.replaceChildren();
        for (const record of records) {
          const item = make('li');
          const label = make('label', '', 'workbench-proposal-keyword');
          const checkbox = make('input'); checkbox.type = 'checkbox'; checkbox.value = record.id || '';
          checkbox.checked = selectedSupport.has(record.id); checkbox.disabled = record.available !== true;
          checkbox.addEventListener('change', () => {
            if (checkbox.checked) selectedSupport.add(record.id);
            else selectedSupport.delete(record.id);
          });
          const observedAt = record.observed_at ? formatTimestamp(record.observed_at, getLocale()) : labels('common.unavailable', 'Unavailable');
          const copy = make('span', [record.keyword || labels('common.unavailable', 'Unavailable'),
            record.source_id ? sourceName(record.source_id) : labels('common.unavailable', 'Unavailable'),
            observedAt].join(' · '));
          label.append(checkbox, copy); item.append(label); evidenceList.append(item);
        }
        evidenceStatus.textContent = supportDetail.expired
          ? labels('ai.proposal.expired', 'Supporting evidence has expired; this proposal cannot be accepted.')
          : records.length < support.length
            ? labels('ai.proposal.support-missing', 'Some supporting keyword records are unavailable.') : '';
        evidence.dataset.loaded = 'true';
        return supportDetail;
      } catch (error) {
        evidenceStatus.textContent = error.message
          || labels('workbench.proposal-support-unavailable', 'Supporting keyword records are unavailable.');
        evidence.dataset.loaded = '';
        return null;
      }
    }
    evidence.addEventListener('toggle', () => {
      if (evidence.open && evidence.dataset.loaded !== 'true' && evidence.dataset.loaded !== 'loading') void loadProposalSupport();
    });
    card.append(edit, evidence);

    const actions = make('div', '', 'workbench-proposal-actions');
    const accept = button(labels('workbench.proposal-accept-edited',
      'Accept with these details'), 'button button-primary');
    const reject = button(labels('collections.reject', 'Dismiss'));
    accept.addEventListener('click', async () => {
      const name = nameInput.value.trim();
      if (!name) {
        nameInput.setCustomValidity(labels('workbench.proposal-name-required',
          'Enter a Collection name before accepting.'));
        nameInput.reportValidity();
        return;
      }
      nameInput.setCustomValidity('');
      accept.disabled = true;
      reject.disabled = true;
      try {
        const detail = await loadProposalSupport();
        if (!detail) throw new Error(labels('ai.proposal.support-unavailable', 'Supporting keyword records are unavailable.'));
        if (detail.expired) throw new Error(labels('ai.proposal.expired', 'Supporting evidence has expired; this proposal cannot be accepted.'));
        const keywordIds = [...selectedSupport];
        if (keywordIds.length < 2) throw new Error(labels('ai.proposal.minimum-keywords', 'Keep at least two supporting keywords selected.'));
        await requestJson('/api/v1/ai/proposals/' + encodeURIComponent(proposal.id), {
          method: 'PATCH', body: { name, description: descriptionInput.value.trim(), keyword_ids: keywordIds },
          locale: getLocale(),
        });
        const accepted = await requestJson('/api/v1/collections/suggestions/' + encodeURIComponent(proposal.id) + '/accept', {
          method: 'POST',
          body: { name, description: descriptionInput.value.trim() },
          locale: getLocale(),
        });
        await refresh();
        const statusNode = $('#workbench-status');
        statusNode.replaceChildren(make('span', labels('workbench.proposal-accepted', 'Topic proposal added as a Collection.')));
        statusNode.classList.remove('notice--error');
        const reclassifyIds = parseSupportIds(accepted.reclassification_keyword_ids);
        if (reclassifyIds.length) {
          statusNode.append(make('span', formatted('ai.proposal.reclass-scope', { count: number(reclassifyIds.length) }, ' Optional reclassification scope: {count} keywords.')));
          const targeted = button(labels('ai.proposal.preview-reclass', 'Preview reclassification for these keywords'));
          targeted.addEventListener('click', () => startAiPreview({ keywordIds: reclassifyIds }));
          statusNode.append(targeted);
        }
      } catch (error) {
        accept.disabled = false;
        reject.disabled = false;
        status(error.message || labels('collections.error', 'Could not accept proposal'), true);
      }
    });
    nameInput.addEventListener('input', () => nameInput.setCustomValidity(''));
    reject.addEventListener('click', async () => {
      accept.disabled = true;
      reject.disabled = true;
      try {
        await requestJson('/api/v1/collections/suggestions/' + encodeURIComponent(proposal.id) + '/reject', {
          method: 'POST', locale: getLocale(),
        });
        await refresh();
        status(labels('workbench.proposal-dismissed', 'Topic proposal dismissed.'));
      } catch (error) {
        accept.disabled = false;
        reject.disabled = false;
        status(error.message || labels('collections.error', 'Could not dismiss proposal'), true);
      }
    });
    actions.append(accept, reject);
    card.append(actions);
    list.append(card);
  });
}

function parseSupportIds(value) {
  if (Array.isArray(value)) return value.filter((item) => typeof item === 'string');
  try {
    const parsed = JSON.parse(value || '[]');
    return Array.isArray(parsed) ? parsed.filter((item) => typeof item === 'string') : [];
  } catch {
    return [];
  }
}
function renderTable(){const body=$('#workbench-rows');if(!body)return;body.replaceChildren();const empty=$('#workbench-empty');empty.replaceChildren();empty.hidden=state.rows.length>0; if(!state.rows.length){const failed=state.total===null;empty.append(make('strong',failed?labels('workbench.rows-unavailable','Keyword count is unavailable. Reload to try again.'):state.total>0?labels('workbench.no-filter-results','No keywords match these filters'):labels('workbench.no-keywords','No stored keywords yet')),make('p',failed?labels('workbench.rows-unavailable-help','The keyword list could not be confirmed. Your saved data has not been changed.'):labels('workbench.empty-help','Change filters or collect data to populate the workbench.')));if(state.total===0&&([state.query,state.source,state.dateFrom,state.dateTo,state.collectionId].some(Boolean)||state.filterState!=='all'||state.classification!=='all'||state.evidence!=='all')){const clear=button(labels('workbench.clear-filters','Clear filters'),'text-button');clear.addEventListener('click',()=>{state.query='';state.source='';state.dateFrom='';state.dateTo='';state.collectionId='';state.filterState='all';state.classification='all';state.evidence='all';state.offset=0;$('#workbench-query').value='';$('#workbench-state').value='all';$('#workbench-classification').value='all';$('#workbench-evidence').value='all';$('#workbench-source').value='';$('#workbench-from').value='';$('#workbench-to').value='';renderTree();changedFilters();});empty.append(clear);}}
  for(const item of state.rows){const row=make('tr');const selection=make('td');selection.dataset.label=labels('dataset.select-page','Select');const check=make('input');check.type='checkbox';check.checked=state.allFiltered||state.selected.has(item.id);check.disabled=state.allFiltered;check.setAttribute('aria-label',`${labels('workbench.select','Select')} ${item.keyword}`);check.addEventListener('change',()=>{if(check.checked&&state.selected.size>=500){check.checked=false;status(labels('workbench.selection-limit','Select at most 500 rows manually, or use Select all matching for larger results.'),true);return;}state.allFiltered=false;check.checked?state.selected.add(item.id):state.selected.delete(item.id);renderSelection();});selection.append(check);row.append(selection);
    const title=make('td');title.dataset.label=labels('workbench.keyword','Keyword');title.append(make('strong',item.keyword),make('small',sourceName(item.source)));row.append(title);
    const collection=make('td');collection.dataset.label=labels('workbench.collection','Collection');const assignedTo=(item.memberships||[]).map(m=>nameOf(m)).join(', ');const collectionState=item.classification_status==='INELIGIBLE'?labels(`classification-reason.${item.classification_reason||'SOURCE_EXCLUDED'}`,item.classification_reason||'Not a topic'):labels(item.eligible===0?'dataset.excluded':'workbench.unclassified',item.eligible===0?'Excluded':'Not in a Collection');collection.append(make('span',assignedTo||collectionState));row.append(collection);
    const metric=make('td');metric.dataset.label=labels('workbench.metric','Metric');const evidence=item.evidence&&typeof item.evidence==='object'?item.evidence:{};const evs=Array.isArray(evidence.evidence)?evidence.evidence:[];const measured=evs.find(e=>e.views_ceil!=null||e.approximate_views!=null)||evidence;const metricValue=measured.views_ceil??measured.approximate_views;metric.textContent=metricValue!=null?`${number(metricValue)} ${labels('workbench.views','views')}`:labels('workbench.no-metric','No metric');row.append(metric);
    const observed=make('td',date(item.observed_at));observed.dataset.label=labels('table.date','Observed');row.append(observed);
    const classificationText=item.classification_reason?labels(`classification-reason.${item.classification_reason}`,item.classification_reason):labels(`classification.${item.classification_status||'UNKNOWN'}`,item.classification_status||'Unknown');const classification=make('td',classificationText);classification.dataset.label=labels('workbench.classification','Classification');row.append(classification);
    const details=make('td');details.dataset.label=labels('table.details','Details');const open=button(labels('workbench.details','Open details'),'text-button');open.addEventListener('click',()=>openDetail(item.id,open));details.append(open);row.append(details);body.append(row);}
  const prev=$('#workbench-prev'),next=$('#workbench-next');prev.disabled=state.total===null||state.offset===0;next.disabled=state.total===null||state.offset+state.rows.length>=state.total;$('#workbench-page-info').textContent=state.total===null?displayCount(null):state.total?`${number(state.offset+1)}–${number(state.offset+state.rows.length)} / ${number(state.total)}`:labels('table.zero-results','No results');$('#workbench-page-check').checked=!!state.rows.length&&state.rows.every(item=>state.selected.has(item.id));$('#workbench-page-check').disabled=state.allFiltered||state.total===null;const headerCheck=$('#workbench-header-check');headerCheck.checked=$('#workbench-page-check').checked;headerCheck.disabled=$('#workbench-page-check').disabled||!state.rows.length;renderSelection();
}
function renderSelection(){const count=state.allFiltered?state.total:state.selected.size;$('#workbench-selection-count').textContent=state.allFiltered?formatted('dataset.all-filtered-selected',{count:number(count)},'All {count} filtered keywords selected'):formatted('dataset.selected',{count:number(count)},'{count} selected');$('#workbench-bulk').classList.toggle('has-selection',count>0);const selectedOnPage=state.rows.filter(item=>state.selected.has(item.id)).length;for(const control of [$('#workbench-page-check'),$('#workbench-header-check'),$('#workbench-mobile-page-check')]){control.checked=state.rows.length>0&&(state.allFiltered||selectedOnPage===state.rows.length);control.indeterminate=!state.allFiltered&&selectedOnPage>0&&selectedOnPage<state.rows.length;control.disabled=state.allFiltered||state.total===null||!state.rows.length;}const resultCount=state.total===null?displayCount(null):formatted('workbench.results-count',{count:number(state.total)},'{count} results');for(const node of [$('#workbench-context-count'),$('#workbench-filter-sheet-count')])if(node)node.textContent=resultCount;renderActiveFilters();}
async function runBulk(){const action=$('#workbench-action').value;if(!action||(!state.allFiltered&&!state.selected.size))return;const body={action,keyword_ids:state.allFiltered?[]:[...state.selected],all_filtered:state.allFiltered};if(!['EXCLUDE','RESTORE'].includes(action)){if(!$('#workbench-target').value){status(labels('dataset.choose-collection-error','Choose a Collection first'),true);return;}body.collection_id=$('#workbench-target').value;}if(state.allFiltered){const p=queryParams();body.query=p.get('q');body.state=p.get('state');body.classification=p.get('classification');body.evidence=p.get('evidence');body.source=p.get('source')||'';body.date_from=p.get('date_from');body.date_to=p.get('date_to');body.collection_ids=p.getAll('collection_ids');}if(action==='MOVE'){if(!$('#workbench-source-target').value){status(labels('workbench.choose-source','Choose the source Collection'),true);return;}body.source_collection_id=$('#workbench-source-target').value;}
  try{const result=await requestJson('/api/v1/collections/bulk',{method:'POST',body,locale:getLocale()});state.selected.clear();state.allFiltered=false;status(formatted('collections.bulk-result',{updated:number(result.updated??0)},'{updated} updated'));await refresh();}catch(error){status(error.message||labels('collections.error','Could not apply action'),true);}}

function renderInspectorEmpty(inspector){inspector.replaceChildren();const heading=make('div','','panel-heading');heading.append(labelDialog(inspector,make('h2',labels('workbench.inspector-title','Keyword evidence'))));const help=make('p',labels('workbench.inspector-help','Select a keyword to inspect its saved source, classification, Collection membership and analysis evidence.'),'workbench-inspector-help');help.id='workbench-inspector-help';inspector.setAttribute('aria-describedby',help.id);inspector.append(heading,help);}
function clearDetail(){const inspector=$('#workbench-detail');const trigger=state.detailTrigger;state.detailSequence++;state.detailId=null;state.detailTrigger=null;updateRoute();renderInspectorEmpty(inspector);if(trigger?.isConnected)requestAnimationFrame(()=>trigger.focus({preventScroll:true}));}

function renderCollectionMembershipLinks(detail) {
  const memberships = Array.isArray(detail.memberships) ? detail.memberships : [];
  const links = make('div', '', 'workbench-detail-collection-links');
  for (const membership of memberships) {
    if (typeof membership?.id !== 'string' || !membership.id) continue;
    const anchor = make('a', nameOf(membership));
    anchor.href = `/collections/${encodeURIComponent(membership.id)}`;
    anchor.dataset.deepRoute = 'true';
    const metadata = [
      labels(membership.origin === 'LOCAL_AI' ? 'workbench.auto-assigned' : 'workbench.user-added',
        membership.origin === 'LOCAL_AI' ? 'Organized automatically' : 'Added by you'),
      membership.pinned ? labels('workbench.pinned', 'Pinned') : null,
    ].filter(Boolean);
    if (metadata.length) anchor.append(make('small', ` · ${metadata.join(' · ')}`));
    links.append(anchor);
  }
  return links.childElementCount ? links : labels('dataset.unassigned', 'Not in a Collection');
}

async function openDetail(id,trigger){const inspector=$('#workbench-detail');state.detailTrigger=trigger?.isConnected?trigger:null;state.detailId=id;updateRoute();const sequence=++state.detailSequence;inspector.replaceChildren();inspector.removeAttribute('aria-describedby');const head=make('div','','panel-heading');head.append(labelDialog(inspector,make('h2',labels('detail.loading','Loading keyword details'))));const close=button('×','text-button');close.setAttribute('aria-label',labels('collections.cancel','Close'));close.addEventListener('click',clearDetail);head.append(close);inspector.append(head);try{const detail=await getJson(`/api/v1/collections/keywords/${encodeURIComponent(id)}`,{locale:getLocale()});if(sequence!==state.detailSequence||!inspector.isConnected)return;inspector.replaceChildren();const title=make('div','','panel-heading');const titleHeading=labelDialog(inspector,make('h2',detail.keyword));titleHeading.tabIndex=-1;title.append(titleHeading);const done=button('×','text-button');done.setAttribute('aria-label',labels('collections.cancel','Close'));done.addEventListener('click',clearDetail);title.append(done);inspector.append(title);
  const recommend=make('a',labels('ai.products.from-keyword','Get product ideas from this keyword'),'button button-secondary');recommend.href=`/products?keyword_id=${encodeURIComponent(id)}`;recommend.dataset.deepRoute='true';inspector.append(recommend);  const index=state.rows.findIndex(item=>item.id===id);
  if(index>=0){const navigation=make('nav','','workbench-detail-navigation');navigation.setAttribute('aria-label',labels('workbench.details','Keyword details'));const previous=button(labels('phoenix.previous-keyword','Previous keyword'),'button button-secondary');const next=button(labels('phoenix.next-keyword','Next keyword'),'button button-secondary');previous.disabled=index===0;next.disabled=index===state.rows.length-1;previous.addEventListener('click',()=>openDetail(state.rows[index-1].id,state.detailTrigger));next.addEventListener('click',()=>openDetail(state.rows[index+1].id,state.detailTrigger));navigation.append(previous,make('span',formatted('phoenix.keyword-position',{current:number(index+1),total:number(state.rows.length)},'{current} / {total} on this page')),next);inspector.append(navigation);}
  const fields=make('dl','','workbench-detail-grid');const add=(label,value)=>{const wrap=make('div');const dd=make('dd');wrap.append(make('dt',label));if(value&&typeof value==='object'&&value.nodeType)dd.append(value);else dd.textContent=value??labels('common.unavailable','Unavailable');wrap.append(dd);fields.append(wrap);};
  const evidenceData=detail.evidence&&typeof detail.evidence==='object'?detail.evidence:{};const evidenceRows=Array.isArray(evidenceData.evidence)?evidenceData.evidence:[];const metricRecord=evidenceRows.find(item=>item.views_ceil!=null||item.approximate_views!=null)||evidenceData;const metricValue=metricRecord.views_ceil??metricRecord.approximate_views;
  const firstTrendCluster=Array.isArray(evidenceData.trend_clusters)?evidenceData.trend_clusters[0]:null;const googleBucket=firstTrendCluster?.search_volume_display??(Number.isFinite(firstTrendCluster?.search_volume)?number(firstTrendCluster.search_volume):null);
  const metricText=evidenceData.data_source==='GOOGLE_TRENDS'
    ? googleBucket==null?labels('workbench.no-metric','No metric'):formatted('workbench.google-bucket',{bucket:googleBucket},'{bucket} (approximate provider bucket)')
    : metricValue==null?labels('workbench.no-metric','No metric'):`${number(metricValue)} ${labels('workbench.views','approx. pageviews')}`;
  const decision=detail.user_decision;const decisionLabel=labels(`workbench.decision-${decision?.decision||'NONE'}`,decision?.decision||labels('workbench.no-decision','No decision recorded'));add(labels('workbench.source','Source'),sourceName(detail.source));add(labels('table.date','Observed'),date(detail.observed_at));add(labels('workbench.metric','Observed metric'),metricText);add(labels('workbench.classification','Classification'),labels(`classification.${detail.classification_status||'UNKNOWN'}`,detail.classification_status||'Unknown'));add(labels('workbench.assignment','Assignment'),renderCollectionMembershipLinks(detail));add(labels('workbench.decision','User decision'),[decisionLabel,decision?.reason].filter(Boolean).join(' · '));if(detail.user_feedback?.length)add(labels('workbench.feedback','User feedback'),detail.user_feedback.map(f=>[labels(`workbench.feedback-${f.action}`,f.action),f.name||labels('workbench.removed-collection','Deleted Collection'),date(f.created_at)].filter(Boolean).join(' · ')).join(' / '));
  const classificationDetails=make('details');classificationDetails.append(make('summary',labels('workbench.classification-evidence','Why this result')));const explanation=make('dl','','workbench-detail-grid');const addExplanation=(label,value)=>{const wrap=make('div');wrap.append(make('dt',label),make('dd',value??labels('common.unavailable','Unavailable')));explanation.append(wrap);};const status=detail.classification_status||'UNKNOWN';const evidenceText=(detail.classification_rule_evidence||[]).map(entry=>entry.matched_text||entry.description).filter(Boolean).join(' · ');const fallbackKey={CLASSIFIED:'workbench.explanation-classified',AMBIGUOUS:'workbench.explanation-ambiguous',UNKNOWN:'workbench.explanation-unknown',INELIGIBLE:'workbench.explanation-ineligible'}[status]||'workbench.explanation-unknown';addExplanation(labels('workbench.reason','Why this result'),evidenceText||labels(fallbackKey,'Saved evidence does not identify a topic. This keyword remains unassigned.'));const entityDescription=detail.classified_entity_description||detail.entity_description;const entityType=detail.classified_entity_type||detail.entity_type;addExplanation(labels('workbench.entity','About this subject'),[entityDescription,entityType&&entityType!=='unknown'?entityType:null].filter(Boolean).join(' · ')||labels('workbench.entity-context-missing','No entity details are available in the saved evidence.'));classificationDetails.append(explanation);
  if(detail.classification_reason)add(labels('workbench.classification','Classification reason'),labels(`classification-reason.${detail.classification_reason}`,detail.classification_reason));
  const sourceUrl=detail.source==='google_web_serp'?safeGoogleTrendsUrl(detail.evidence?.source_url):safeEvidenceUrl(detail.evidence?.source_url||detail.entity_source_url);if(sourceUrl){const link=make('a',labels('workbench.open-source','Open source evidence'));link.href=sourceUrl;link.target='_blank';link.rel='noopener noreferrer';inspector.append(link);}
  appendGoogleTrendDetails(inspector,evidenceData,detail);
  const evidence=make('details');evidence.append(make('summary',labels('workbench.raw-evidence','Source evidence')));const pre=make('pre');pre.textContent=JSON.stringify(detail.evidence||{},null,2);evidence.append(pre);inspector.append(fields,classificationDetails,evidence);
  const algorithm=make('details');algorithm.append(make('summary',labels('workbench.algorithm-evidence','Algorithm results')));const algorithmPre=make('pre');algorithmPre.textContent=JSON.stringify(detail.algorithm_results||[],null,2);algorithm.append(algorithmPre);inspector.append(algorithm);
  const note=make('p',labels('workbench.detail-limit','Classification and algorithm outputs describe stored evidence; they are not validated trend probabilities.'));note.className='detail-limit';const limits=make('details');limits.append(make('summary',labels('workbench.data-limitations','Data coverage limitations')));limits.append(make('p',labels('workbench.metric-limit','Approximate Wikimedia pageviews are not search volume, sales volume, or purchase intent. A single top-list observation does not prove growth. Missing observation days are unavailable, not zero.')));inspector.append(note,limits);titleHeading.focus({preventScroll:true});
 }catch(error){if(sequence===state.detailSequence){const heading=labelDialog(inspector,make('h2',labels('detail.load-error','Unable to load detail')));heading.tabIndex=-1;const dismiss=button(labels('collections.cancel','Close'),'button button-secondary');dismiss.addEventListener('click',clearDetail);inspector.replaceChildren(heading,make('p',error.message||labels('detail.load-error','Unable to load detail')),dismiss);heading.focus({preventScroll:true});}}}

function openCollectionDialog(item=null){const dialog=$('#workbench-collection-dialog');dialog.replaceChildren();const form=make('form');form.addEventListener('submit',async event=>{event.preventDefault();const fields=new FormData(form);const payload={name:String(fields.get('name')||'').trim(),description:String(fields.get('description')||'').trim(),examples:String(fields.get('examples')||'').split(';').map(v=>v.trim()).filter(Boolean),exclusions:String(fields.get('exclusions')||'').split(';').map(v=>v.trim()).filter(Boolean),auto_match:fields.get('auto_match')==='on'};const parent=String(fields.get('parent_id')||'');if(!item&&parent)payload.parent_id=parent;try{await requestJson(item?`/api/v1/collections/${encodeURIComponent(item.id)}`:'/api/v1/collections',{method:item?'PATCH':'POST',body:payload,locale:getLocale()});dialog.close();status(labels('collections.saved','Collection saved'));await refresh();}catch(error){status(error.message||labels('collections.error','Could not save Collection'),true);}});
 const heading=make('div','','panel-heading');heading.append(labelDialog(dialog,make('h2',labels(item?'collections.edit':'collections.create',item?'Edit Collection':'New Collection'))));const close=button('×','text-button');close.setAttribute('aria-label',labels('collections.cancel','Close'));close.addEventListener('click',()=>dialog.close());heading.append(close);form.append(heading);
 const field=(name,key,value='')=>{const label=make('label',labels(key,key));const input=name==='description'||name==='examples'||name==='exclusions'?make('textarea'):make('input');input.name=name;input.value=value;label.append(input);form.append(label);};field('name','collections.name',item?.name||'');form.querySelector('[name="name"]').required=true;field('description','collections.context',item?.description||'');field('examples','collections.examples',(item?.examples||[]).join('; '));field('exclusions','collections.exclusions',(item?.exclusions||[]).join('; '));
 if(!item){const parentLabel=make('label',labels('workbench.parent','Parent Collection'));const parent=make('select');parent.name='parent_id';option(parent,'','workbench.no-parent','No parent');for(const candidate of state.items){const opt=make('option',nameOf(candidate));opt.value=candidate.id;parent.append(opt);}parentLabel.append(parent);form.append(parentLabel);}
 const autoLabel=make('label','','collection-auto-setting');const auto=make('input');auto.type='checkbox';auto.name='auto_match';auto.checked=item?.auto_match??true;autoLabel.append(auto,make('span',labels('collections.enable-auto','Allow automatic matching')));form.append(autoLabel);
 const actions=make('div','','collection-actions');const cancel=button(labels('collections.cancel','Cancel'));cancel.addEventListener('click',()=>dialog.close());const save=make('button',labels('collections.save','Save'),'button button-primary');save.type='submit';actions.append(cancel,save);form.append(actions);dialog.append(form);dialog.showModal();form.querySelector('[name="name"]').focus();}

function openManageDialog(item){
  const dialog=$('#workbench-collection-dialog');dialog.replaceChildren();const panel=make('div','','collection-manage-panel');
  const heading=make('div','','panel-heading');heading.append(labelDialog(dialog,make('h2',nameOf(item))));const close=button('×','text-button');close.setAttribute('aria-label',labels('collections.cancel','Close'));close.addEventListener('click',()=>dialog.close());heading.append(close);panel.append(heading);
  panel.append(make('p',labels(item.created_by==='AI'?'workbench.created-automatically':'workbench.created-by-you',item.created_by==='AI'?'Created automatically':'Created by you'),'workbench-origin-note'));

  const settings=make('section','','collection-manage-section');settings.append(make('h3',labels('workbench.manage-settings','Collection settings')));const settingsActions=make('div','','collection-manage-actions');
  const edit=button(labels('collections.edit','Edit'));edit.addEventListener('click',()=>{dialog.close();openCollectionDialog(item);});settingsActions.append(edit);

  const auto=button(labels(item.auto_match?'workbench.disable-auto':'workbench.enable-auto',item.auto_match?'Stop automatic keyword placement':'Allow automatic keyword placement'));auto.setAttribute('aria-pressed',String(item.auto_match));auto.addEventListener('click',async()=>{try{await requestJson(`/api/v1/collections/${encodeURIComponent(item.id)}`,{method:'PATCH',body:{auto_match:!item.auto_match},locale:getLocale()});dialog.close();await refresh();status(labels('collections.saved','Collection saved'));}catch(error){status(error.message||labels('collections.error','Could not update Collection'),true);}});settingsActions.append(auto);settings.append(settingsActions);panel.append(settings);

  const mergeSection=make('section','','collection-manage-section');mergeSection.append(make('h3',labels('workbench.manage-merge','Merge into another Collection')));
  if(item.category_id){
    mergeSection.append(make('p',labels('workbench.merge-system-help','System Collections cannot be merged. Create a personal Collection to organize keywords separately.')));
  }else{
    const byId=new Map(state.items.map(value=>[value.id,value]));const isDescendant=value=>{let parentId=value.parent_id;const seen=new Set();while(parentId&&byId.has(parentId)&&!seen.has(parentId)){if(parentId===item.id)return true;seen.add(parentId);parentId=byId.get(parentId).parent_id;}return false;};
    const targets=state.items.filter(value=>value.id!==item.id&&!value.category_id&&!isDescendant(value));
    if(!targets.length){
      const empty=make('div','','collection-no-merge-target');empty.append(make('p',labels('workbench.no-merge-target','There is no other Collection available as a destination. Create one first.')));const create=button(labels('collections.create','Create Collection'),'button button-secondary');create.addEventListener('click',()=>{dialog.close();openCollectionDialog();});empty.append(create);mergeSection.append(empty);
    }else{
      mergeSection.append(make('p',labels('workbench.merge-help','Choose where to move keywords and nested Collections. You will review the change before merging.')));
      const mergeControls=make('div','','collection-merge-controls');const mergeLabel=make('div','','collection-manage-label');mergeLabel.append(make('span',labels('workbench.merge-into','Target Collection')));const target=collectionPicker(targets.map((other)=>({value:other.id,label:nameOf(other)})),labels('workbench.merge-into','Target Collection'));mergeLabel.append(target);mergeControls.append(mergeLabel);
      const merge=button(labels('workbench.merge-action','Merge'),'button button-primary');merge.addEventListener('click',()=>{if(!target.value){status(labels('workbench.choose-target-error','Choose a target Collection first.'),true);target.focus();return;}openMergeConfirmation(item,target.value);});mergeControls.append(merge);mergeSection.append(mergeControls);
    }
  }
  panel.append(mergeSection);

  const deleteSection=make('section','','collection-manage-section collection-manage-delete');deleteSection.append(make('h3',labels('workbench.manage-delete','Delete this Collection')),make('p',labels('workbench.delete-description','This removes the Collection and its subcollections. Keywords and their evidence are kept.')));const impact=displayCount(item.subtree_unique_keyword_count??item.membership_count);const remove=button(labels('collections.delete','Delete'),'collection-danger-button');remove.addEventListener('click',()=>openDeleteConfirmation(item,impact));deleteSection.append(remove);panel.append(deleteSection);
  dialog.append(panel);dialog.showModal();
}
function openDeleteConfirmation(item,impact){const dialog=$('#workbench-collection-dialog');dialog.replaceChildren();const title=labelDialog(dialog,make('h2',labels('workbench.delete-title','Delete Collection?')) );const copy=make('p',formatted('workbench.delete-impact',{count:impact},'This removes the Collection and its nested Collections. {count} unique keyword memberships will be removed; source observations and keyword decisions are retained.'));const actions=make('div','','collection-actions');const cancel=button(labels('collections.cancel','Cancel'));cancel.addEventListener('click',()=>dialog.close());const confirm=button(labels('workbench.delete-confirm','Delete Collection'),'button button-primary');confirm.addEventListener('click',async()=>{confirm.disabled=true;try{await requestJson(`/api/v1/collections/${encodeURIComponent(item.id)}`,{method:'DELETE',locale:getLocale()});dialog.close();if(state.collectionId===item.id)state.collectionId='';await refresh();status(labels('collections.deleted','Collection deleted'));}catch(error){confirm.disabled=false;status(error.message||labels('collections.error','Could not delete Collection'),true);}});actions.append(cancel,confirm);dialog.append(title,copy,actions);dialog.showModal();cancel.focus();}

function openMergeConfirmation(item,targetId){const dialog=$('#workbench-collection-dialog');const target=state.items.find(value=>value.id===targetId);dialog.replaceChildren();const title=labelDialog(dialog,make('h2',labels('workbench.merge-title','Merge Collections?')) );const copy=make('p',formatted('workbench.merge-impact',{source:nameOf(item),target:nameOf(target||{name:''})},'Move memberships from “{source}” and its descendants to “{target}”, then remove the source Collections. Keyword evidence and user decisions are retained.'));const actions=make('div','','collection-actions');const cancel=button(labels('collections.cancel','Cancel'));cancel.addEventListener('click',()=>dialog.close());const confirm=button(labels('workbench.merge-confirm','Confirm merge'),'button button-primary');confirm.addEventListener('click',async()=>{confirm.disabled=true;try{const result=await requestJson(`/api/v1/collections/${encodeURIComponent(item.id)}/merge`,{method:'POST',body:{target_id:targetId},locale:getLocale()});state.collectionId=result.target_id;dialog.close();await refresh();status(labels('collections.merged','Collections merged'));}catch(error){confirm.disabled=false;status(error.message||labels('collections.error','Could not merge Collections'),true);}});actions.append(cancel,confirm);dialog.append(title,copy,actions);dialog.showModal();cancel.focus();}
function renderManageActions(){const root=$('#workbench-tree');if(!root)return;}
function syncLocationFilters(event) {
  const params = new URLSearchParams(window.location.search);
  const route = event?.detail;
  const pathCollection = window.location.pathname.match(/^\/collections\/([^/]+)$/)?.[1] || '';
  let pathCollectionId = '';
  try { pathCollectionId = pathCollection ? decodeURIComponent(pathCollection) : ''; } catch { pathCollectionId = ''; }
  state.query = params.get('q') || '';
  state.filterState = params.get('state') || 'all';
  state.classification = params.get('classification') || 'all';
  state.source = params.get('source') || '';
  state.evidence = params.get('evidence') || 'all';
  state.sort = params.get('sort') || 'recent';
  state.dateFrom = params.get('date_from') || params.get('from') || '';
  state.dateTo = params.get('date_to') || params.get('to') || '';
  state.collectionId = (route?.page === 'collections' && route.itemId)
    || pathCollectionId
    || params.get('category_id') || params.get('collection_id') || params.get('collection_ids') || '';
  state.pendingKeywordId = params.get('keyword_id') || '';
  state.offset = Number(params.get('offset') || 0) || 0;
}

export function initializeKeywordWorkbench() {
  syncLocationFilters();
  build();
  $('#collection-create').addEventListener('click', () => openCollectionDialog());
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (state.mobileOpen) {
      setMobileOpen(false);
      return;
    }
    const view = $('[data-view="collections"]');
    if (state.detailId && view && !view.hidden && !event.target.closest('details[open]')) {
      event.preventDefault();
      clearDetail();
    }
  });
  window.addEventListener('resize', () => {
    if (window.innerWidth > 900) setMobileOpen(false);
  });
  document.addEventListener('trendscout:locale', () => {
    if ($('#workbench-root')) {
      build();
      if (!$('[data-view="collections"]')?.hidden) refresh();
    }
  });
  window.addEventListener('popstate', syncLocationFilters);
  document.addEventListener('trendscout:route', syncLocationFilters);
  return { refresh, items: () => state.items };
}
