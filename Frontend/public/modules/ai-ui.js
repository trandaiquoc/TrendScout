import { getJson, requestJson } from './api.js';
import { formatNumber, formatTimestamp } from './format.js';
import { getLocale, t } from './i18n.js';
import { currentWorkspace } from './workspace-manager.js';
import {
  classificationFingerprint, loadWorkspaceAIContext, readWorkspaceCollections,
  recommendationIdempotencyKey, workspaceRecommendationBody,
} from './workspace-collections.js';
import { commitWorkspaceRecords } from './workspace-storage.js';
import { saveWorkspaceProductRecommendation } from './workspace-products.js';

const $ = (selector, root = document) => root.querySelector(selector);
const make = (tag, value = '', className = '') => {
  const node = document.createElement(tag);
  if (value !== '') node.textContent = String(value);
  if (className) node.className = className;
  return node;
};
const label = (key, fallback = key) => t(key) === key ? fallback : t(key);
const number = (value) => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value))
  ? formatNumber(Number(value), getLocale()) : label('common.unavailable', 'Unavailable');

let capabilities = null;
let capabilitiesLoadedAt = 0;
let capabilitySequence = 0;
let searchSequence = 0;
let selectionHydrationSequence = 0;
let selectedKeywords = new Map();
let requestKey = null;
let activeRecommendationJob = null;
let productCollectionsLoaded = false;
let productCollectionsLoading = null;
let productTopicsLoaded = false;
let productTopicsLoading = null;
let productWorkspaceCache = null;
const MAX_PRODUCT_RECOMMENDATION_BATCH = 10;

async function getProductWorkspaceState({ refresh = false } = {}) {
  const workspace = currentWorkspace();
  if (!workspace) throw new Error(label('workspace.disconnected', 'Connect the configured workspace first.'));
  if (!refresh && productWorkspaceCache?.workspaceId === workspace.workspace_id
      && productWorkspaceCache?.generationId === workspace.generation_id) {
    return { workspace, state: productWorkspaceCache.state };
  }
  const state = await readWorkspaceCollections(workspace.root);
  productWorkspaceCache = {
    workspaceId: workspace.workspace_id, generationId: workspace.generation_id, state,
  };
  return { workspace, state };
}

async function writeWorkspaceRecords(root, puts) {
  const operation_id = globalThis.crypto?.randomUUID?.().replaceAll('-', '');
  if (!operation_id) throw new Error('CRYPTO_UNAVAILABLE');
  const result = await commitWorkspaceRecords(root, { puts, operation_id });
  if (!result.readback_verified) throw new Error('WORKSPACE_READBACK_FAILED');
  return result;
}

async function saveWorkspaceRecommendationJob(workspace, result, keywordIds, fingerprint) {
  if (typeof result?.job_id !== 'string' || !result.job_id) return;
  let detail = {};
  if (!result.lineage || !Object.keys(result.lineage).length) {
    try {
      detail = await requestJson(`/api/v1/ai/jobs/${encodeURIComponent(result.job_id)}`, { locale: getLocale() });
    } catch { /* Keep the response summary if job readback is temporarily unavailable. */ }
  }
  const job = detail.job && typeof detail.job === 'object' ? detail.job : detail;
  const lineage = result.lineage && Object.keys(result.lineage).length
    ? result.lineage : job.lineage && typeof job.lineage === 'object' ? job.lineage : {};
  const { state } = await getProductWorkspaceState();
  const evidence_scope = keywordIds.map(keywordId => {
    const keyword = state.keywords.find(item => item.id === keywordId);
    const observations = state.source_observations.filter(item => item.keyword_id === keywordId);
    return {
      keyword_id: keywordId,
      keyword: keyword?.keyword || '',
      data_mode: keyword?.data_mode || 'UNKNOWN',
      evidence_context: observations.map(item => ({
        evidence_id: item.id, source_id: item.source_id, metric: item.metric,
        unit: item.unit, data_mode: item.data_mode, geography: item.geography,
        observed_at: item.observation_date || item.observed_at,
        collected_at: item.collected_at,
      })),
    };
  });
  await writeWorkspaceRecords(workspace.root, [{
    type: 'ai_job', id: result.job_id, task: 'recommendations',
    status: job.status || result.status || 'PENDING', mode: 'RECOMMENDATIONS',
    created_at: new Date().toISOString(), processed: result.processed || 0,
    workspace_id: workspace.workspace_id, request_fingerprint: fingerprint,
    recommendation_count: Array.isArray(result.recommendations) ? result.recommendations.length : null,
    lineage,
    error_code: result.error_code || job.error_code || null,
    validation_diagnostics: job.validation_diagnostics || result.validation_diagnostics || null,
    provider_request_count: job.provider_request_count ?? null,
    attempt_count: job.attempt_count ?? null,
    invalid_output_attempt_count: job.invalid_output_attempt_count ?? null,
    result_expires_at: job.result_expires_at || lineage.result_expires_at || null,
    evidence_scope,
    workspace_keyword_ids: keywordIds,
  }]);
}

function setStatus(text, error = false) {
  const node = $('#ai-product-status');
  if (!node) return;
  node.textContent = text;
  node.classList.toggle('notice--error', error);
  node.classList.toggle('notice--info', !error);
}

function localeSource(sourceId) {
  const key = ({
    wikimedia_pageviews_top_per_country: 'source.name.wikimedia',
    google_trends_bulk: 'source.name.google-trends',
    wikimedia_entity_context: 'source.name.wikimedia-content',
  })[sourceId];
  return key && t(key) !== key ? t(key) : sourceId || label('common.unavailable', 'Unavailable');
}

function renderCapabilityPanel() {
  const root = $('#ai-capabilities');
  if (!root) return;
  root.replaceChildren();
  if (!capabilities) {
    root.append(make('div', label('ai.settings.unavailable', 'AI capability status is unavailable.')));
    const badge = $('#settings-llm-state');
    if (badge) {
      badge.textContent = label('settings.llm-unknown', 'Status unavailable');
      badge.classList.remove('pill--green');
      badge.classList.add('pill--gray');
    }
    return;
  }
  const models = capabilities.models || {};
  const quota = capabilities.quota || {};
  const applicationBudget = capabilities.application_budget || {};
  const verification = capabilities.metadata_verification || {};
  const policy = capabilities.source_policy || {};
  const status = capabilities.enabled === true
    ? label('ai.settings.enabled', 'Enabled') : label('ai.settings.disabled', 'Disabled or unavailable');
  const rows = [
    [label('ai.settings.status', 'AI status'), status],
    [label('ai.settings.classification-model', 'Classification model'), models.classification || label('common.unavailable', 'Unavailable')],
    [label('ai.settings.recommendation-model', 'Recommendation model'), models.recommendation || label('common.unavailable', 'Unavailable')],
    [label('ai.settings.provider', 'Provider availability'), `${verification.classification?.status || 'NOT_CHECKED'} / ${verification.recommendation?.status || 'NOT_CHECKED'}`],
    [label('ai.settings.shared-quota', 'Provider quota usage'), `${number(quota.daily_used)} / ${number(quota.daily_limit)} daily · ${number(quota.minute_used)} / ${number(quota.minute_limit)} per minute`],
    [label('ai.settings.application-budget', 'Application requests tracked'), applicationBudget.daily_limit == null && applicationBudget.minute_limit == null
      ? `${number(applicationBudget.daily_used)} ${label('ai.settings.tracked-today', 'tracked today')} · ${number(applicationBudget.minute_used)} ${label('ai.settings.tracked-this-minute', 'tracked in the last minute')}`
      : `${number(applicationBudget.daily_used)} / ${number(applicationBudget.daily_limit)} daily · ${number(applicationBudget.minute_used)} / ${number(applicationBudget.minute_limit)} per minute`],
    [label('ai.settings.admission', 'Admission mode'), capabilities.admission_mode === 'PROVIDER_GUARDS_ONLY'
      ? label('ai.settings.admission-provider-guards', 'Provider limits and data policy only')
      : capabilities.admission_mode === 'BOUNDED_PROVIDER_QUOTA_UNKNOWN'
        ? label('ai.settings.admission-bounded', 'Owner-authorized zero-price model; provider quota unknown')
        : capabilities.admission_mode === 'PROVIDER_QUOTA_VERIFIED'
          ? label('ai.settings.admission-verified', 'Provider quota verified')
          : label('ai.settings.admission-blocked', 'Blocked')],
    [label('ai.settings.provider-quota', 'Provider quota status'), capabilities.provider_quota_status || 'UNKNOWN'],
    [label('ai.settings.cooldown', 'Provider cooldown / retry'), capabilities.provider_retry_at ? formatTimestamp(capabilities.provider_retry_at, getLocale()) : label('common.unavailable', 'Unavailable')],
    [label('ai.settings.eligible-sources', 'AI-eligible sources'), Array.isArray(policy.eligible_sources) ? policy.eligible_sources.map(localeSource).join(', ') || label('common.none', 'None') : label('common.unavailable', 'Unavailable')],
    [label('ai.settings.restricted-sources', 'AI-restricted sources'), Array.isArray(policy.restricted_sources) ? policy.restricted_sources.map(localeSource).join(', ') || label('common.none', 'None') : label('common.unavailable', 'Unavailable')],
  ];
  for (const [term, value] of rows) {
    const row = make('div'); row.append(make('dt', term), make('dd', value)); root.append(row);
  }
  if (capabilities.error_code) {
    const row = make('div'); row.append(make('dt', label('ai.settings.error', 'Availability detail')),
      make('dd', label(`ai.error-code.${capabilities.error_code}`, capabilities.error_code)));
    root.append(row);
  }
  const badge = $('#settings-llm-state');
  if (badge) {
    badge.textContent = status;
    badge.classList.toggle('pill--green', capabilities.enabled === true);
    badge.classList.toggle('pill--gray', capabilities.enabled !== true);
  }
}

async function loadCapabilities(force = false) {
  if (!force && Date.now() - capabilitiesLoadedAt < 30_000 && capabilities) return capabilities;
  const sequence = ++capabilitySequence;
  try {
    const result = await getJson('/api/v1/ai/capabilities', { locale: getLocale() });
    if (sequence !== capabilitySequence) return capabilities;
    capabilities = result;
    capabilitiesLoadedAt = Date.now();
  } catch {
    if (sequence === capabilitySequence) capabilities = null;
  }
  renderCapabilityPanel();
  return capabilities;
}

function navigateToProducts(ids) {
  const unique = [...new Set(ids)].filter((id) => typeof id === 'string' && id.length > 0 && id.length <= 64);
  if (!unique.length) {
    setStatus(t('ai.products.select-keywords'), true);
    return;
  }
  const url = new URL('/products', window.location.origin);
  unique.forEach((id) => url.searchParams.append('keyword_id', id));
  window.history.pushState(null, '', `${url.pathname}${url.search}`);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

function navigateToCollectionProducts(collectionId) {
  if (typeof collectionId !== 'string' || !collectionId || collectionId.length > 128) return;
  const url = new URL('/products', window.location.origin);
  url.searchParams.set('collection_id', collectionId);
  window.history.pushState(null, '', `${url.pathname}${url.search}`);
  window.dispatchEvent(new PopStateEvent('popstate'));
}

function renderSelectedKeywords() {
  const list = $('#ai-product-selected-list');
  const count = $('#ai-product-selection-count');
  if (!list || !count) return;
  list.replaceChildren();
  count.textContent = t('ai.products.selected-count', { count: number(selectedKeywords.size) });
  for (const [id, keyword] of selectedKeywords) {
    const item = make('li', '', 'ai-product-selected-item');
    const title = make('span', keyword.name || id);
    const remove = make('button', label('ai.products.remove-keyword', 'Remove keyword'), 'text-button');
    remove.type = 'button';
    remove.setAttribute('aria-label', t('ai.products.remove-keyword-named', { name: keyword.name || id }));
    remove.addEventListener('click', () => {
      selectedKeywords.delete(id); requestKey = null; activeRecommendationJob = null;
      renderSelectedKeywords(); renderSearchResults([]);
    });
    item.append(title, remove);
    const metadata = [keyword.source ? localeSource(keyword.source) : '', keyword.data_mode || 'UNKNOWN']
      .filter(Boolean).join(' · ');
    if (metadata) item.append(make('small', metadata));
    list.append(item);
  }
  const generate = $('#ai-product-generate');
  if (generate) generate.disabled = selectedKeywords.size < 1;
}

function renderSearchResults(items) {
  const root = $('#ai-product-search-results');
  if (!root) return;
  root.replaceChildren();
  if (!items.length) {
    root.append(make('p', label('ai.products.no-search-results', 'Search saved keywords to select product signals.')));
    return;
  }
  const list = make('ul');
  for (const item of items) {
    const id = item.id || item.keyword_id;
    if (typeof id !== 'string' || !id) continue;
    const name = item.display_keyword || item.keyword || item.canonical_keyword || id;
    const row = make('li');
    const choice = make('label', '', 'ai-product-search-choice');
    const input = make('input'); input.type = 'checkbox'; input.checked = selectedKeywords.has(id);
    input.setAttribute('aria-label', t('ai.products.select-keyword-named', { name }));
    input.addEventListener('change', () => {
      if (input.checked) {
        if (selectedKeywords.size >= MAX_PRODUCT_RECOMMENDATION_BATCH) {
          input.checked = false;
          setStatus(t('ai.products.batch-limit', { count: MAX_PRODUCT_RECOMMENDATION_BATCH }), true);
          return;
        }
        selectedKeywords.set(id, { name, source: item.source || item.source_id || '', data_mode: item.data_mode || 'UNKNOWN' });
      } else selectedKeywords.delete(id);
      requestKey = null; activeRecommendationJob = null;
      renderSelectedKeywords();
    });
    choice.append(input, make('span', name));
    const source = item.source || item.source_id;
    const metadata = [source ? localeSource(source) : '', item.data_mode || 'UNKNOWN',
      item.observation_date || '', item.geography || ''].filter(Boolean).join(' · ');
    if (metadata) choice.append(make('small', metadata));
    row.append(choice); list.append(row);
  }
  root.append(list);
}

async function searchKeywords() {
  const query = ($('#ai-product-query')?.value || '').trim();
  const collectionId = $('#ai-product-collection-scope')?.value || '';
  const sequence = ++searchSequence;
  const root = $('#ai-product-search-results');
  root?.replaceChildren(make('p', label('common.loading', 'Loading')));
  try {
    const topicCategoryId = $('#ai-product-topic-scope')?.value || '';
    const { state } = await getProductWorkspaceState();
    const normalizedQuery = query.toLocaleLowerCase();
    const membershipIds = collectionId ? new Set(state.memberships
      .filter(item => item.collection_id === collectionId).map(item => item.keyword_id)) : null;
    const rows = state.keywords.filter(item => {
      if (normalizedQuery && !`${item.keyword || ''} ${item.source_id || ''} ${item.provider_id || ''}`
        .toLocaleLowerCase().includes(normalizedQuery)) return false;
      if (membershipIds && !membershipIds.has(item.id)) return false;
      if (topicCategoryId && !(Array.isArray(item.categories) && item.categories.includes(topicCategoryId))) return false;
      return true;
    });
    rows.sort((a, b) => String(b.observation_date || b.observed_at || '').slice(0, 10)
      .localeCompare(String(a.observation_date || a.observed_at || '').slice(0, 10))
      || String(a.id).localeCompare(String(b.id)));
    const result = { items: rows.slice(0, 20), total: rows.length };
    if (sequence !== searchSequence) return;
    const items = Array.isArray(result.items) ? result.items : [];
    renderSearchResults(items);
    setStatus(t('ai.products.candidate-count', { shown: number(items.length), count: number(result.total ?? items.length) }), false);
  } catch {
    if (sequence === searchSequence) {
      renderSearchResults([]);
      setStatus(label('ai.products.search-failed', 'Saved keywords could not be loaded.'), true);
    }
  }
}

async function loadProductCollections() {
  const select = $('#ai-product-collection-scope');
  if (!select || productCollectionsLoaded) return;
  if (productCollectionsLoading) return productCollectionsLoading;
  select.setAttribute('aria-busy', 'true');
  productCollectionsLoading = (async () => {
    try {
      const { state } = await getProductWorkspaceState();
      const current = select.value;
      select.replaceChildren(new Option(label('ai.products.all-saved-signals', 'All saved keyword signals'), ''));
      for (const item of Array.isArray(state.collections) ? state.collections : []) {
        if (!item?.id || typeof item.name !== 'string') continue;
        select.add(new Option(item.name, item.id));
      }
      if ([...select.options].some((option) => option.value === current)) select.value = current;
      productCollectionsLoaded = true;
    } catch {
      setStatus(label('ai.products.collections-unavailable', 'Collections could not be loaded. You can still search saved keywords.'), true);
    } finally {
      select.removeAttribute('aria-busy');
      productCollectionsLoading = null;
    }
  })();
  return productCollectionsLoading;
}

async function loadProductTopics() {
  const select = $('#ai-product-topic-scope');
  if (!select || productTopicsLoaded) return;
  if (productTopicsLoading) return productTopicsLoading;
  select.setAttribute('aria-busy', 'true');
  productTopicsLoading = (async () => {
    try {
      const { state } = await getProductWorkspaceState();
      const categories = [...new Set((state.keywords || []).flatMap(item =>
        Array.isArray(item.categories) ? item.categories.filter(value => typeof value === 'string' && value.trim()) : []))]
        .sort((a, b) => a.localeCompare(b));
      const current = select.value;
      select.replaceChildren(new Option(label('ai.products.all-topics', 'All saved topics'), ''));
      for (const id of categories) {
        const name = label(`topic.${id}`, id);
        select.add(new Option(name, id));
      }
      if ([...select.options].some((option) => option.value === current)) select.value = current;
      productTopicsLoaded = true;
    } catch {
      setStatus(label('ai.products.topics-unavailable', 'Topic filters could not be loaded. You can still search saved keywords.'), true);
    } finally {
      select.removeAttribute('aria-busy');
      productTopicsLoading = null;
    }
  })();
  return productTopicsLoading;
}

async function loadCollectionFromRoute() {
  const collectionId = new URLSearchParams(window.location.search).get('collection_id');
  if (!collectionId || collectionId.length > 128) return;
  selectedKeywords.clear(); requestKey = null; activeRecommendationJob = null;
  renderSelectedKeywords(); renderSearchResults([]);
  await loadProductCollections();
  const select = $('#ai-product-collection-scope');
  if (![...select?.options || []].some((option) => option.value === collectionId)) {
    setStatus(label('ai.products.collection-unavailable', 'That Collection is not available.'), true);
    return;
  }
  select.value = collectionId;
  if (!new URLSearchParams(window.location.search).get('topic_category_id')) void searchKeywords();
}

async function loadTopicFromRoute() {
  const topicCategoryId = new URLSearchParams(window.location.search).get('topic_category_id');
  if (!topicCategoryId || topicCategoryId.length > 100) return;
  await Promise.all([loadProductTopics(), loadProductCollections()]);
  const select = $('#ai-product-topic-scope');
  if (![...select?.options || []].some((option) => option.value === topicCategoryId)) {
    setStatus(label('ai.products.topic-unavailable', 'That saved topic is not available.'), true);
    return;
  }
  select.value = topicCategoryId;
  const collectionId = new URLSearchParams(window.location.search).get('collection_id');
  if (collectionId) {
    const collectionSelect = $('#ai-product-collection-scope');
    if ([...collectionSelect?.options || []].some((option) => option.value === collectionId)) {
      collectionSelect.value = collectionId;
    }
  }
  void searchKeywords();
}

async function loadSelectedIdsFromRoute() {
  const sequence = ++selectionHydrationSequence;
  const params = new URLSearchParams(window.location.search);
  const ids = [...params.getAll('keyword_id'), ...params.getAll('keyword_ids').flatMap((value) => value.split(','))]
    .map((value) => value.trim()).filter(Boolean);
  const unique = [...new Set(ids)];
  if (unique.some((id) => id.length > 64) || unique.length > MAX_PRODUCT_RECOMMENDATION_BATCH) {
    setStatus(t('ai.products.select-keywords'), true);
    return;
  }
  let records = [];
  try { records = (await getProductWorkspaceState()).state.keywords || []; }
  catch { records = []; }
  const byId = new Map(records.map(item => [item.id, item]));
  const resolved = unique.map(id => {
    const record = byId.get(id);
    return [id, record
      ? { name: record.keyword || id, source: record.source_id || '', data_mode: record.data_mode || 'UNKNOWN' }
      : null];
  }).filter(([, value]) => value);
  if (sequence !== selectionHydrationSequence) return;
  if (unique.length) selectedKeywords.clear();
  for (const [id, item] of resolved) selectedKeywords.set(id, item);
  if (unique.length && !resolved.length) setStatus(label('ai.products.search-failed', 'Selected keywords are not in the configured workspace.'), true);
  renderSelectedKeywords();
}

function appendSection(card, heading, values) {
  const rows = Array.isArray(values) ? values.filter((value) => typeof value === 'string' && value.trim())
    : typeof values === 'string' && values.trim() ? [values] : [];
  if (!rows.length) return;
  const section = make('section', '', 'ai-product-output-section');
  section.append(make('h4', heading));
  const visible = rows.slice(0, 5);
  if (visible.length === 1 && rows.length === 1) section.append(make('p', visible[0]));
  else {
    const list = make('ul'); visible.forEach((value) => list.append(make('li', value)));
    section.append(list);
  }
  if (rows.length > visible.length) {
    const more = make('details');
    more.append(make('summary', t('ai.products.show-remaining-items', { count: rows.length - visible.length })));
    const list = make('ul'); rows.slice(visible.length).forEach((value) => list.append(make('li', value)));
    more.append(list);
    section.append(more);
  }
  card.append(section);
}

function addSaveToLibraryAction(card, jobId, recommendationIndex, recommendation, lineage = {}) {
  const actions = make('div', '', 'ai-product-card-actions');
  const button = make('button', label('product-library.save', 'Save to Product Library'), 'button button-secondary');
  button.type = 'button';
  button.setAttribute('aria-label', t('product-library.save-named', { name: recommendation.product_name || '' }));
  const status = make('p', '', 'fine-print');
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');
  button.addEventListener('click', async () => {
    button.disabled = true;
    status.textContent = label('product-library.saving', 'Saving…');
    try {
      const { workspace } = await getProductWorkspaceState();
      await saveWorkspaceProductRecommendation(workspace.root, {
        recommendation, lineage, source_job_id: jobId, recommendation_index: recommendationIndex,
      });
      button.textContent = label('product-library.saved', 'Saved to Product Library');
      status.replaceChildren();
      const link = make('a', label('product-library.open', 'Open Product Library'));
      link.href = '/products#product-library';
      link.dataset.route = 'products';
      status.append(link);
      document.dispatchEvent(new CustomEvent('trendscout:product-idea-saved'));
    } catch (error) {
      button.disabled = false;
      status.textContent = error?.message || label('product-library.save-error', 'Could not save this idea.');
    }
  });
  actions.append(button);
  card.append(actions, status);
}

function renderRecommendations(result) {
  const root = $('#ai-product-results');
  if (!root) return;
  root.replaceChildren();
  if (result.cached === true) root.append(make('p', label('ai.products.cache-hit', 'Reused a valid cached recommendation.')));
  else root.append(make('p', label('ai.products.cache-miss', 'New recommendation result.')));
  const lineage = result.lineage?.model_provider || {};
  const lineageFields = [lineage.provider, lineage.model || lineage.model_id].filter((value) => typeof value === 'string');
  if (lineageFields.length) root.append(make('p', t('ai.products.model-lineage', { value: lineageFields.join(' · ') })));
  const scopeRows = Array.isArray(result.evidence_scope) ? result.evidence_scope : [];
  for (const [recommendationIndex, recommendation] of (Array.isArray(result.recommendations) ? result.recommendations : []).entries()) {
    const card = make('article', '', 'ai-product-card');
    card.append(make('span', recommendation.label || label('ai.products.hypothesis', 'AI-generated hypothesis'), 'pill pill--amber'));
    card.append(make('h3', recommendation.product_name || label('common.unavailable', 'Unavailable')));
    card.append(make('p', recommendation.product_category || label('common.unavailable', 'Unavailable'), 'fine-print'));
    const contract = recommendation.business_contract || {};
    appendSection(card, label('ai.products.business-contract', 'Research status'), [
      `${label('ai.products.physical-identity', 'Physical identity')}: ${contract.physical_product_identity || 'REVIEW_REQUIRED'}`,
      `${label('ai.products.research-candidate', 'Research candidate')}: ${contract.research_candidate || 'REVIEW_REQUIRED'}`,
      `${label('ai.products.commercial-status', 'Commercial status')}: ${contract.commercial_opportunity || 'NOT_VALIDATED'}`,
      ...(Array.isArray(contract.review_reasons) ? contract.review_reasons : []),
    ]);
    appendSection(card, label('ai.products.physical-form', 'Physical product identity'), [
      `${recommendation.material_state || 'UNKNOWN'} · ${recommendation.physical_form_type || 'UNKNOWN'}`,
      recommendation.physical_form,
      recommendation.intended_use,
    ]);
    appendSection(card, label('ai.products.assumptions', 'Assumptions'), recommendation.assumptions);
    appendSection(card, label('ai.products.unknowns', 'Unknowns'), recommendation.unknowns);
    appendSection(card, label('ai.products.research-requirements', 'Research requirements'), recommendation.research_requirements);
    appendSection(card, label('ai.products.related-keywords', 'Related keywords'),
      (recommendation.related_keyword_ids || []).map((id) => selectedKeywords.get(id)?.name || id));
    appendSection(card, label('ai.products.rationale', 'Why this product'), recommendation.why_this_product);
    appendSection(card, label('ai.products.consumer-segment', 'Potential US consumer segment'), recommendation.consumer_segment);
    appendSection(card, label('ai.products.use-case-hypothesis', 'Consumer use case hypothesis'), recommendation.consumer_use_case_hypothesis);
    appendSection(card, label('ai.products.commercial-hypothesis', 'Commercial opportunity hypothesis'), recommendation.commercial_opportunity_hypothesis);
    appendSection(card, label('ai.products.seasonality', 'Seasonality'), recommendation.seasonality);
    appendSection(card, label('ai.products.materials', 'Possible materials'), recommendation.possible_materials);
    appendSection(card, label('ai.products.manufacturing', 'Manufacturing considerations'), recommendation.manufacturing_considerations);
    appendSection(card, label('ai.products.export', 'Vietnam-to-US export considerations'), recommendation.export_considerations);
    appendSection(card, label('ai.products.risks', 'Risks'), [
      ...(recommendation.competition_risks || []).map((value) => `${label('ai.products.competition-risk', 'Competition')}: ${value}`),
      ...(recommendation.ip_risks || []).map((value) => `${label('ai.products.ip-risk', 'Intellectual property')}: ${value}`),
      ...(recommendation.regulatory_risks || []).map((value) => `${label('ai.products.regulatory-risk', 'Regulatory')}: ${value}`),
    ]);
    appendSection(card, label('ai.products.uncertainty', 'Uncertainty'), recommendation.uncertainty);
    appendSection(card, label('ai.products.research-steps', 'Market validation questions'), recommendation.research_steps);
    appendSection(card, label('ai.products.target-market', 'Market framing'), recommendation.target_market);
    const evidenceIds = new Set(Array.isArray(recommendation.supporting_evidence_ids) ? recommendation.supporting_evidence_ids : []);
    const evidence = scopeRows.flatMap((row) => Array.isArray(row.evidence_context) ? row.evidence_context.map((item) => ({ ...item, source_id: row.source_id, observed_at: row.observed_at })) : [])
      .filter((item) => evidenceIds.has(item.evidence_id));
    const evidenceLines = evidence.map((item) => [
      item.source_id ? localeSource(item.source_id) : '', item.metric, item.unit, item.scope,
      item.observed_at, item.geography?.country_code || item.geography?.country,
      item.limitations,
    ].filter(Boolean).join(' · '));
    appendSection(card, label('ai.products.evidence', 'Supporting evidence'), evidenceLines.length ? evidenceLines : [...evidenceIds]);
    if (typeof result.job_id === 'string' && result.job_id) {
      addSaveToLibraryAction(card, result.job_id, recommendationIndex, recommendation, result.lineage || {});
    }
    root.append(card);
  }
  if (!Array.isArray(result.recommendations) || !result.recommendations.length) {
    root.append(make('p', label('ai.products.no-recommendations', 'No validated recommendations were returned.')));
  }
}

function safeRecommendationError(error) {
  const code = error?.body?.detail?.code || error?.body?.code;
  const retrySeconds = Number(error?.retryAfterSeconds);
  if (code === 'AI_RATE_LIMITED' || error?.status === 429) {
    return retrySeconds > 0 ? t('ai.error.rate-limited-retry', { seconds: number(retrySeconds) })
      : label('ai.error.rate-limited', 'AI provider rate limited the request. Try again after the reported cooldown.');
  }
  const known = {
    AI_PROVIDER_UNAVAILABLE: 'ai.error.unavailable',
    AI_MODEL_UNAVAILABLE: 'ai.error.unavailable', AI_KEY_MISSING: 'ai.error.unavailable',
    AI_INVALID_OUTPUT: 'ai.error.invalid-output',
    AI_POLICY_DENIED: 'ai.error.restricted', AI_DISABLED: 'ai.error.unavailable',
    AI_STORAGE_UNAVAILABLE: 'ai.error.storage',
  };
  if (known[code]) return label(known[code], code);
  return label('ai.error.request', 'The AI request could not be completed. Existing data was kept.');
}

async function renderJobAction(result) {
  const root = $('#ai-product-results');
  if (!root || !result?.job_id || result.status === 'COMPLETED') return;
  activeRecommendationJob = result.job_id;
  root.append(make('p', t('ai.products.job-state', { status: result.status || 'PENDING', retry: result.retry_at ? formatTimestamp(result.retry_at, getLocale()) : label('common.unavailable', 'Unavailable') })));
  const resume = make('button', label('ai.products.resume', 'Resume saved recommendation'), 'button button-secondary');
  resume.type = 'button'; resume.addEventListener('click', () => submitRecommendation({ resume: true })); root.append(resume);
}

async function submitRecommendation({ resume = false } = {}) {
  const ids = [...selectedKeywords.keys()];
  if (!ids.length || ids.length > MAX_PRODUCT_RECOMMENDATION_BATCH) { setStatus(t('ai.products.select-keywords'), true); return; }
  const formButton = $('#ai-product-generate');
  if (formButton) formButton.disabled = true;
  setStatus(label('ai.products.loading', 'Preparing recommendations…'));
  try {
    const { workspace, state } = await getProductWorkspaceState();
    await loadWorkspaceAIContext(workspace, state, ids);
    if (currentWorkspace()?.workspace_id !== workspace.workspace_id
        || currentWorkspace()?.generation_id !== workspace.generation_id) throw new Error('AI_INPUT_CHANGED');
    const body = workspaceRecommendationBody(workspace, ids, state);
    // The existing system prompt already enforces the G08 hypothesis contract.
    // Keep PUBLIC_DATA transfer constraints empty; custom text is policy-denied.
    body.research_constraints = '';
    body.regenerate = $('#ai-product-regenerate')?.checked === true;
    const fingerprint = await classificationFingerprint(body);
    requestKey ||= recommendationIdempotencyKey(workspace.workspace_id, fingerprint);
    let result;
    if (resume && activeRecommendationJob) {
      result = await requestJson(`/api/v1/ai/jobs/${encodeURIComponent(activeRecommendationJob)}/resume`, {
        method: 'POST', body, locale: getLocale(),
      });
    } else {
      result = await requestJson('/api/v1/ai/recommendations', {
        method: 'POST', locale: getLocale(), headers: { 'Idempotency-Key': requestKey },
        body,
      });
    }
    await saveWorkspaceRecommendationJob(workspace, result, ids, fingerprint);
    if (result.status === 'COMPLETED') {
      requestKey = null; activeRecommendationJob = null;
      renderRecommendations(result);
      setStatus(label('ai.products.complete', 'Recommendation request completed.'), false);
    } else {
      await renderJobAction(result);
      if (result.error_code) setStatus(safeRecommendationError({ body: { code: result.error_code } }), true);
      else setStatus(t('ai.products.pending', { status: result.status || 'PENDING' }), false);
    }
  } catch (error) {
    setStatus(safeRecommendationError(error), true);
    if (activeRecommendationJob) await renderJobAction({ job_id: activeRecommendationJob, status: 'DEFERRED' });
  } finally {
    if (formButton) formButton.disabled = selectedKeywords.size < 1;
    await loadCapabilities(true);
  }
}

function initializeAiUi() {
  $('#ai-product-search-form')?.addEventListener('submit', (event) => { event.preventDefault(); void searchKeywords(); });
  $('#ai-product-collection-scope')?.addEventListener('focus', () => void loadProductCollections());
  $('#ai-product-collection-scope')?.addEventListener('pointerdown', () => void loadProductCollections());
  $('#ai-product-topic-scope')?.addEventListener('focus', () => void loadProductTopics());
  $('#ai-product-topic-scope')?.addEventListener('pointerdown', () => void loadProductTopics());
  $('#ai-product-generate-form')?.addEventListener('submit', (event) => { event.preventDefault(); void submitRecommendation(); });
  $('#ai-product-regenerate')?.addEventListener('change', () => { requestKey = null; activeRecommendationJob = null; });
  document.addEventListener('trendscout:recommend-keywords', (event) => navigateToProducts(
    event.detail?.keywordIds || [],
  ));
  document.addEventListener('trendscout:product-ideas-collection', (event) => navigateToCollectionProducts(
    event.detail?.collectionId,
  ));
  document.addEventListener('trendscout:route', (event) => {
    const page = event.detail?.page;
    if (page === 'products') {
      void loadSelectedIdsFromRoute();
      void loadCollectionFromRoute();
      void loadTopicFromRoute();
    }
    if (page === 'products' || page === 'settings') void loadCapabilities();
  });
  document.addEventListener('trendscout:workspace', () => {
    productWorkspaceCache = null;
    productCollectionsLoaded = false;
    productTopicsLoaded = false;
    if (document.querySelector('[data-view="products"]:not([hidden])')) {
      void loadSelectedIdsFromRoute();
      void loadProductCollections();
      void loadProductTopics();
      void searchKeywords();
    }
  });
  document.addEventListener('trendscout:locale', () => {
    renderCapabilityPanel(); renderSelectedKeywords();
    if (document.querySelector('[data-view="products"]:not([hidden])')) {
      productTopicsLoaded = false;
      void loadProductTopics();
    }
  });
}

export { initializeAiUi };
