import { getJson, requestJson } from './api.js';
import { formatTimestamp } from './format.js';
import { getLocale, t } from './i18n.js';
import { buildProductResearchMarkdown } from './product-research.js';
import { currentWorkspace } from './workspace-manager.js';
import {
  addWorkspaceProductReference, createWorkspaceProductIdea, deleteWorkspaceProductIdea, deleteWorkspaceProductReference,
  listWorkspaceProductIdeas, updateWorkspaceProductIdea, updateWorkspaceProductReference,
} from './workspace-products.js';

const $ = (selector) => document.querySelector(selector);
const create = (tag, value = '', className = '') => {
  const node = document.createElement(tag);
  if (value !== '') node.textContent = String(value);
  if (className) node.className = className;
  return node;
};
const label = (key, fallback = key) => t(key) === key ? fallback : t(key);
function appendOpportunityAssessment(parent, assessment) {
  if (!assessment || typeof assessment !== 'object') return;
  const section = create('section', '', 'ai-product-output-section');
  section.append(create('h4', label('reports.assessment-title', 'Product opportunity assessment')));
  const trend = assessment.trend_attention || {};
  const fields = [
    ['reports.trend-attention', [trend.status, trend.interpretation].filter(Boolean).join(' · ')],
    ['reports.trend-sources', [
      ...(Array.isArray(trend.source_ids) ? trend.source_ids : []),
      ...(Array.isArray(trend.evidence_roles) ? trend.evidence_roles : []),
    ].join(' · ')],
    ['reports.physical-relevance', assessment.physical_product_relevance?.hypothesis],
    ['reports.use-case-hypothesis', assessment.consumer_use_case_hypothesis],
    ['reports.commercial-hypothesis', assessment.commercial_opportunity_hypothesis],
    ['reports.evidence-strength', assessment.evidence_strength?.label],
  ];
  fields.forEach(([key, value]) => {
    if (typeof value !== 'string' || !value.trim()) return;
    section.append(create('h5', label(key)), create('p', value));
  });
  const trendEvidence = (trend.evidence || []).map((signal) => [
    signal.source_id, signal.direction, signal.metric,
    signal.value === undefined ? null : `${signal.value}${signal.unit ? ` ${signal.unit}` : ''}`,
    signal.observation_date,
  ].filter(Boolean).join(' · '));
  if (trendEvidence.length) {
    section.append(create('h5', label('reports.trend-results')));
    trendEvidence.forEach((value) => section.append(create('p', value)));
  }
  const scoring = assessment.opportunity_scoring;
  if (scoring && typeof scoring === 'object') {
    section.append(create('h5', label('product-library.opportunity-score', 'Opportunity evidence score')));
    section.append(create('p', `${scoring.status || 'INSUFFICIENT_EVIDENCE'} · ${scoring.score ?? 'UNKNOWN'} · ${scoring.known_weight_percent ?? 0}/100 evidence weight · ${scoring.version || 'method unavailable'}`));
    const dimensions = Array.isArray(scoring.dimensions) ? scoring.dimensions : [];
    dimensions.forEach(item => section.append(create('p', `${item.criterion || 'unknown'} · ${item.weight ?? '—'}% · ${item.score ?? 'UNKNOWN'} · ${item.status || 'UNKNOWN'}`)));
  }
  const exportResearch = assessment.export_research;
  if (exportResearch && typeof exportResearch === 'object') {
    section.append(create('h5', label('product-library.export-research', 'Export research plan')));
    section.append(create('p', `${exportResearch.status || 'UNKNOWN'} · ${exportResearch.origin_country?.value || 'Vietnam'} → ${exportResearch.destination_country?.value || 'United States'} · ${exportResearch.version || ''}`));
    const unknowns = Array.isArray(exportResearch.missing_research) ? exportResearch.missing_research : [];
    unknowns.forEach(item => section.append(create('p', `${item.field || 'research'} · ${item.status || 'UNKNOWN'} · ${item.question || ''}`)));
  }
  for (const [key, values] of [
    ['reports.manufacturing-hypothesis', assessment.manufacturing_feasibility_hypothesis],
    ['reports.export-hypothesis', assessment.export_potential_hypothesis],
    ['reports.ip-trademark-risks', assessment.ip_trademark_risks],
  ]) {
    if (!Array.isArray(values) || !values.length) continue;
    section.append(create('h5', label(key)));
    values.forEach((value) => {
      if (typeof value === 'string' && value.trim()) section.append(create('p', value));
    });
  }
  if (section.childElementCount > 1) parent.append(section);
}
const editableFields = [
  ['product_name', 'product-library.product-name', 120],
  ['product_category', 'product-library.product-category', 120],
  ['consumer_segment', 'product-library.consumer-segment', 300],
  ['why_this_product', 'product-library.rationale', 700],
];

export function initializeProductLibrary() {
  const state = { items: [], nextOffset: null, selectedIds: new Set(), sequence: 0, timer: null };
  const root = $('#product-library-records');
  const createForm = $('#product-library-create-form');
  const syncCreateForm = () => { if (createForm) createForm.hidden = !currentWorkspace(); };
  function requestParams(offset = 0) {
    const params = new URLSearchParams({ limit: '50', offset: String(offset) });
    const ideaId = new URLSearchParams(window.location.search).get('idea_id');
    const query = $('#product-library-search')?.value.trim();
    if (query) params.set('q', query);
    if (/^[a-f0-9]{32}$/i.test(ideaId || '')) params.set('idea_id', ideaId);
    if ($('#product-library-favorites')?.checked) params.set('favorite', 'true');
    return params;
  }

  async function patchIdea(item, updates, statusNode) {
    if (statusNode) statusNode.textContent = label('product-library.saving', 'Saving…');
    try {
      const workspace = currentWorkspace();
      if (workspace) await updateWorkspaceProductIdea(workspace.root, item.id, updates);
      else await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}`, {
        method: 'PATCH', body: updates, locale: getLocale(),
      });
      if (statusNode) statusNode.textContent = label('product-library.saved', 'Saved');
      await load();
    } catch (error) {
      if (statusNode) statusNode.textContent = error?.message || label('product-library.save-error', 'Could not save changes.');
    }
  }

  function appendCompare() {
    const compareRoot = $('#product-library-compare');
    if (!compareRoot) return;
    compareRoot.replaceChildren();
    const selected = state.items.filter((item) => state.selectedIds.has(item.id)).slice(0, 3);
    if (selected.length < 2) return;
    const table = create('table');
    const header = create('tr');
    header.append(create('th', label('product-library.compare-field', 'Compare')));
    selected.forEach((item) => header.append(create('th', item.display?.product_name || '')));
    const head = create('thead'); head.append(header); table.append(head);
    const body = create('tbody');
    const rows = [
      ['product-library.product-category', (item) => item.display?.product_category],
      ['product-library.consumer-segment', (item) => item.display?.consumer_segment],
      ['product-library.rationale', (item) => item.display?.why_this_product],
      ['product-library.references', (item) => (item.user_edits?.marketplace_references || [])
        .map((reference) => `${reference.title} — ${reference.retailer}${reference.price == null ? '' : ` · ${reference.price} ${reference.currency || ''}`}`)
        .join('\n')],
      ['ai.products.seasonality', (item) => item.recommendation?.seasonality],
      ['ai.products.materials', (item) => item.recommendation?.possible_materials],
      ['ai.products.risks', (item) => [
        ...(item.recommendation?.competition_risks || []),
        ...(item.recommendation?.ip_risks || []),
        ...(item.recommendation?.regulatory_risks || []),
      ].join('\n')],
      ['product-library.evidence-freshness', (item) => label(`product-library.evidence.${item.evidence_status?.toLowerCase()}`, item.evidence_status || 'Unknown')],
    ];
    for (const [key, valueFor] of rows) {
      const row = create('tr'); row.append(create('th', label(key)));
      selected.forEach((item) => row.append(create('td', valueFor(item) || label('common.unavailable', 'Unavailable'))));
      body.append(row);
    }
    table.append(body); compareRoot.append(table);
  }

  function referenceUrl(value) {
    try {
      const url = new URL(value);
      return url.protocol === 'https:' && !url.username && !url.password ? url.href : null;
    } catch { return null; }
  }

  function renderMarketplaceReferences(item) {
    const references = Array.isArray(item.user_edits?.marketplace_references)
      ? item.user_edits.marketplace_references : [];
    const details = create('details', '', 'product-reference-list');
    details.append(create('summary', t('product-library.references-count', {
      count: new Intl.NumberFormat(getLocale()).format(references.length),
    })));
    const list = create('div', '', 'product-reference-items');
    list.append(create('p', label('product-library.reference.notice',
      'User-entered marketplace references; not independently verified.'), 'product-idea-meta'));
    const errorStatus = create('p', '', 'product-idea-meta'); errorStatus.setAttribute('role', 'status');
    references.forEach((reference) => {
      const form = create('form', '', 'product-reference-form');
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const fields = Object.fromEntries(new FormData(form));
        fields.price = fields.price === '' ? null : Number(fields.price);
        fields.currency = fields.currency.trim().toUpperCase();
        try {
          const workspace = currentWorkspace();
          if (workspace) await updateWorkspaceProductReference(workspace.root, item.id, reference.id, fields);
          else await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}/references/${encodeURIComponent(reference.id)}`, {
            method: 'PATCH', body: fields, locale: getLocale(),
          });
          await load();
        } catch (error) { errorStatus.textContent = error?.message || label('product-library.reference-error', 'Could not save reference.'); }
      });
      const addField = (key, type, value, required = false) => {
        const wrapper = create('label'); wrapper.append(create('span', label(`product-library.reference.${key}`)));
        const control = type === 'textarea' ? create('textarea') : create('input');
        if (type !== 'textarea') control.type = type;
        control.name = key; control.value = value ?? ''; control.required = required;
        control.setAttribute('aria-label', label(`product-library.reference.${key}`));
        wrapper.append(control); form.append(wrapper); return control;
      };
      const title = addField('title', 'text', reference.title, true); title.maxLength = 120;
      const retailer = addField('retailer', 'text', reference.retailer, true); retailer.maxLength = 80;
      const price = addField('price', 'number', reference.price, false); price.min = '0'; price.step = '0.01';
      const currency = addField('currency', 'text', reference.currency || 'USD', true); currency.maxLength = 3;
      const url = addField('listing_url', 'url', reference.listing_url, true); url.maxLength = 1000;
      addField('observed_at', 'date', String(reference.observed_at || '').slice(0, 10), true);
      addField('evidence', 'textarea', reference.evidence);
      addField('competitor_notes', 'textarea', reference.competitor_notes);
      const safeUrl = referenceUrl(reference.listing_url);
      if (safeUrl) { const open = create('a', label('product-library.reference.open', 'Open listing')); open.href = safeUrl; open.target = '_blank'; open.rel = 'noopener noreferrer'; form.append(open); }
      const save = create('button', label('product-library.reference.save', 'Save reference'), 'button button-secondary'); save.type = 'submit';
      const remove = create('button', label('product-library.reference.remove', 'Remove reference'), 'text-button'); remove.type = 'button';
      remove.addEventListener('click', async () => {
        if (!window.confirm(label('product-library.reference.confirm-remove', 'Remove this marketplace reference?'))) return;
        try {
          const workspace = currentWorkspace();
          if (workspace) await deleteWorkspaceProductReference(workspace.root, item.id, reference.id);
          else await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}/references/${encodeURIComponent(reference.id)}`, { method: 'DELETE', locale: getLocale() });
          await load();
        } catch (error) { errorStatus.textContent = error?.message || label('product-library.reference-error', 'Could not remove reference.'); }
      });
      form.append(save, remove); list.append(form);
    });
    const add = create('form', '', 'product-reference-form product-reference-add');
    add.append(create('h4', label('product-library.reference.heading', 'Add a marketplace reference')));
    add.append(create('p', label('product-library.reference.notice',
      'User-entered marketplace references; not independently verified.'), 'product-idea-meta'));
    const fields = {};
    const addField = (key, type, required = false) => {
      const wrapper = create('label'); wrapper.append(create('span', label(`product-library.reference.${key}`)));
      const control = type === 'textarea' ? create('textarea') : create('input');
      if (type !== 'textarea') control.type = type;
      control.name = key; control.required = required;
      control.setAttribute('aria-label', label(`product-library.reference.${key}`));
      wrapper.append(control); add.append(wrapper); fields[key] = control;
    };
    addField('title', 'text', true); fields.title.maxLength = 120;
    addField('retailer', 'text', true); fields.retailer.maxLength = 80;
    addField('price', 'number'); fields.price.min = '0'; fields.price.step = '0.01';
    addField('currency', 'text', true); fields.currency.value = 'USD'; fields.currency.maxLength = 3;
    addField('listing_url', 'url', true); fields.listing_url.maxLength = 1000;
    addField('observed_at', 'date', true); fields.observed_at.value = new Date().toISOString().slice(0, 10);
    addField('evidence', 'textarea'); addField('competitor_notes', 'textarea');
    const submit = create('button', label('product-library.reference.add', 'Add reference'), 'button button-secondary'); submit.type = 'submit'; add.append(submit);
    add.addEventListener('submit', async (event) => {
      event.preventDefault();
      const body = Object.fromEntries(new FormData(add));
      body.price = body.price === '' ? null : Number(body.price);
      body.currency = body.currency.trim().toUpperCase();
      try {
        const workspace = currentWorkspace();
        if (workspace) await addWorkspaceProductReference(workspace.root, item.id, body);
        else await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}/references`, { method: 'POST', body, locale: getLocale() });
        await load();
      } catch (error) { errorStatus.textContent = error?.message || label('product-library.reference-error', 'Could not add reference.'); }
    });
    list.append(add, errorStatus); details.append(list); return details;
  }

  function renderCard(item) {
    const display = item.display || item.recommendation || {};
    const card = create('article', '', 'product-idea-card');
    const header = create('div', '', 'product-idea-card-header');
    header.append(create('h3', display.product_name || label('common.unavailable', 'Unavailable')));
    card.append(header);
    card.append(create('p', display.product_category || label('common.unavailable', 'Unavailable'), 'product-idea-meta'));
    const meta = create('p', '', 'product-idea-meta');
    meta.textContent = t('product-library.dates', {
      created: item.created_at ? formatTimestamp(item.created_at, getLocale()) : label('common.unavailable', 'Unavailable'),
      updated: item.updated_at ? formatTimestamp(item.updated_at, getLocale()) : label('common.unavailable', 'Unavailable'),
    });
    card.append(meta);
    card.append(create('p', t('product-library.review-status', {
      status: item.status || label('common.unavailable', 'Unavailable'),
    }), 'product-idea-meta'));
    const freshness = create('p', t(`product-library.evidence.${(item.evidence_status || 'unknown').toLowerCase()}`), 'product-idea-meta');
    card.append(freshness);
    const lineage = item.lineage && typeof item.lineage === 'object' ? item.lineage : {};
    const modelProvider = lineage.model_provider && typeof lineage.model_provider === 'object'
      ? lineage.model_provider : {};
    const lineageValue = [
      modelProvider.provider_name,
      modelProvider.resolved_model || modelProvider.requested_model,
      lineage.prompt_version,
    ].filter((value) => typeof value === 'string' && value.trim()).join(' · ');
    card.append(create('p', item.origin === 'USER_CREATED'
      ? label('product-library.user-created', 'Owner-created; no AI evidence is attached.')
      : t('product-library.analysis-lineage', {
        value: lineageValue || label('product-library.lineage-unavailable', 'Unavailable'),
      }), 'product-idea-meta'));
    if (typeof lineage.transfer_policy_version === 'string' && lineage.transfer_policy_version.trim()) {
      card.append(create('p', t('product-library.transfer-policy', {
        version: lineage.transfer_policy_version,
      }), 'product-idea-meta'));
    }
    const details = create('details'); details.append(create('summary', label('product-library.open-details', 'Open saved idea')));
    const summary = create('div', '', 'ai-product-output-section');
    const contract = item.recommendation?.business_contract || {};
    for (const [key, value] of [
      ['ai.products.business-contract', [
        `${label('ai.products.physical-identity', 'Physical identity')}: ${contract.physical_product_identity || 'REVIEW_REQUIRED'}`,
        `${label('ai.products.research-candidate', 'Research candidate')}: ${contract.research_candidate || 'REVIEW_REQUIRED'}`,
        `${label('ai.products.commercial-status', 'Commercial status')}: ${contract.commercial_opportunity || 'NOT_VALIDATED'}`,
        ...(Array.isArray(contract.review_reasons) ? contract.review_reasons : []),
      ]],
      ['ai.products.physical-form', [
        `${item.recommendation?.material_state || 'UNKNOWN'} · ${item.recommendation?.physical_form_type || 'UNKNOWN'}`,
        item.recommendation?.physical_form, item.recommendation?.intended_use,
      ]],
      ['ai.products.assumptions', item.recommendation?.assumptions],
      ['ai.products.unknowns', item.recommendation?.unknowns],
      ['ai.products.research-requirements', item.recommendation?.research_requirements],
      ['product-library.consumer-segment', display.consumer_segment],
      ['product-library.rationale', display.why_this_product],
      ['ai.products.seasonality', item.recommendation?.seasonality],
      ['ai.products.materials', item.recommendation?.possible_materials],
      ['ai.products.manufacturing', item.recommendation?.manufacturing_considerations],
      ['ai.products.export', item.recommendation?.export_considerations],
      ['ai.products.risks', [
        ...(item.recommendation?.competition_risks || []),
        ...(item.recommendation?.ip_risks || []),
        ...(item.recommendation?.regulatory_risks || []),
      ]],
      ['ai.products.uncertainty', item.recommendation?.uncertainty],
      ['ai.products.research-steps', item.recommendation?.research_steps],
    ]) {
      const values = Array.isArray(value) ? value : [value];
      if (!values.some((entry) => typeof entry === 'string' && entry.trim())) continue;
      const section = create('section', '', 'ai-product-output-section');
      section.append(create('h4', label(key)));
      values.filter((entry) => typeof entry === 'string' && entry.trim()).forEach((entry) => section.append(create('p', entry)));
      summary.append(section);
    }
    appendOpportunityAssessment(summary, item.recommendation?.opportunity_assessment);
    details.append(summary); card.append(details);
    const exportBrief = create('button', label('product-library.export-brief', 'Download research brief'), 'button button-secondary');
    exportBrief.type = 'button';
    exportBrief.addEventListener('click', () => {
      const brief = buildProductResearchMarkdown(item);
      const url = URL.createObjectURL(new Blob([brief], { type: 'text/markdown;charset=utf-8' }));
      const anchor = create('a');
      anchor.href = url;
      anchor.download = `${String(display.product_name || item.id).normalize('NFKD')
        .replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '').slice(0, 60) || 'product-research'}-brief.md`;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    card.append(exportBrief);
    card.append(renderMarketplaceReferences(item));

    const related = Array.isArray(item.recommendation?.related_context) ? item.recommendation.related_context : [];
    const relatedKeywords = new Map();
    const relatedCollections = new Map();
    related.forEach((context) => {
      if (!context || typeof context !== 'object') return;
      if (/^[a-f0-9]{64}$/i.test(context.keyword_id || '') && typeof context.keyword === 'string' && context.keyword.trim()) {
        relatedKeywords.set(context.keyword_id, context.keyword.trim());
      }
      (Array.isArray(context.collections) ? context.collections : []).forEach((collection) => {
        if (collection?.id && typeof collection.name === 'string' && collection.name.trim()) {
          relatedCollections.set(collection.id, collection.name.trim());
        }
      });
    });
    if (relatedKeywords.size || relatedCollections.size) {
      const section = create('section', '', 'product-idea-related');
      section.append(create('h4', label('product-library.related', 'Related signals')));
      const list = create('ul');
      relatedKeywords.forEach((name, id) => {
        const link = create('a', name);
        link.href = `/collections?keyword_id=${encodeURIComponent(id)}`;
        link.dataset.deepRoute = 'true';
        const entry = create('li'); entry.append(link); list.append(entry);
      });
      relatedCollections.forEach((name, id) => {
        const link = create('a', name);
        link.href = `/collections/${encodeURIComponent(id)}`;
        link.dataset.deepRoute = 'true';
        const entry = create('li'); entry.append(link); list.append(entry);
      });
      section.append(list); card.append(section);
    }

    const edit = create('details', '', 'product-idea-edit');
    edit.append(create('summary', label('product-library.edit', 'Edit saved fields')));
    const fields = new Map();
    for (const [field, key, maxLength] of editableFields) {
      const wrapper = create('label'); wrapper.append(create('span', label(key)));
      const control = field === 'why_this_product' ? create('textarea') : create('input');
      control.value = display[field] || ''; control.maxLength = maxLength;
      control.setAttribute('aria-label', label(key));
      fields.set(field, control); wrapper.append(control); edit.append(wrapper);
    }
    const editStatus = create('p', '', 'product-idea-meta'); editStatus.setAttribute('role', 'status');
    const save = create('button', label('product-library.save-edits', 'Save edits'), 'button button-secondary');
    save.type = 'button';
    save.addEventListener('click', () => {
      const updates = Object.fromEntries([...fields].map(([field, control]) => [field, control.value.trim()]));
      void patchIdea(item, updates, editStatus);
    });
    edit.append(save, editStatus); card.append(edit);

    const actions = create('div', '', 'product-idea-actions');
    const favorite = create('button', item.is_favorite ? label('product-library.unfavorite', 'Remove favorite') : label('product-library.favorite', 'Add favorite'), 'button button-secondary');
    favorite.type = 'button'; favorite.setAttribute('aria-pressed', String(Boolean(item.is_favorite)));
    favorite.addEventListener('click', () => void patchIdea(item, { is_favorite: !item.is_favorite }));
    const compare = create('label', '', 'product-library-favorite-filter');
    const checkbox = create('input'); checkbox.type = 'checkbox'; checkbox.checked = state.selectedIds.has(item.id);
    checkbox.setAttribute('aria-label', t('product-library.compare-item', { name: display.product_name || '' }));
    checkbox.addEventListener('change', () => {
      if (checkbox.checked && state.selectedIds.size >= 3) { checkbox.checked = false; return; }
      if (checkbox.checked) state.selectedIds.add(item.id); else state.selectedIds.delete(item.id);
      appendCompare();
    });
    compare.append(checkbox, create('span', label('product-library.compare', 'Compare')));
    const remove = create('button', label('product-library.delete', 'Remove from library'), 'text-button');
    remove.type = 'button';
    remove.addEventListener('click', () => {
      if (window.confirm(label('product-library.confirm-delete', 'Remove this saved idea from your library?'))) {
        void removeIdea(item);
      }
    });
    actions.append(favorite, compare, remove); card.append(actions);
    return card;
  }

  async function removeIdea(item) {
    const message = $('#product-library-status-message');
    try {
      const workspace = currentWorkspace();
      if (workspace) await deleteWorkspaceProductIdea(workspace.root, item.id);
      else await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}`, { method: 'DELETE', locale: getLocale() });
      state.selectedIds.delete(item.id);
      if (message) message.textContent = label('product-library.deleted', 'Saved idea removed.');
      await load();
    } catch (error) {
      if (message) message.textContent = error?.message || label('product-library.delete-error', 'Could not remove this idea.');
    }
  }

  function render(items, total) {
    if (!root) return;
    root.replaceChildren();
    $('#product-library-count').textContent = t('product-library.count', { count: total });
    if (!items.length) {
      root.append(create('p', label('product-library.empty', 'No saved product ideas match these filters.')));
    } else items.forEach((item) => root.append(renderCard(item)));
    appendCompare();
    $('#product-library-more').hidden = state.nextOffset === null;
  }

  async function load({ append = false } = {}) {
    const sequence = ++state.sequence;
    const offset = append ? state.nextOffset ?? 0 : 0;
    if (!append) $('#product-library-status-message').textContent = label('product-library.loading', 'Loading saved ideas…');
    try {
      const workspace = currentWorkspace();
      const params = requestParams(offset);
      const result = workspace
        ? await listWorkspaceProductIdeas(workspace.root, {
          query: $('#product-library-search')?.value.trim() || '',
          favorite: Boolean($('#product-library-favorites')?.checked),
          idea_id: params.get('idea_id') || '', limit: 50, offset,
        })
        : await getJson(`/api/v1/ai/product-ideas?${params}`, { locale: getLocale() });
      if (sequence !== state.sequence) return;
      state.items = append ? [...state.items, ...(result.items || [])] : (result.items || []);
      state.nextOffset = result.next_offset ?? null;
      $('#product-library-status-message').textContent = '';
      render(state.items, result.total || 0);
    } catch (error) {
      if (sequence !== state.sequence) return;
      const code = error?.body?.detail?.code || error?.body?.code;
      const unavailable = code === 'LOCAL_ROUTE_NOT_ALLOWED'
        || code === 'LOCAL_WORKSPACE_ROUTE_NOT_FOUND'
        || code === 'AI_STORAGE_UNAVAILABLE';
      const messageText = unavailable
        ? label('product-library.unavailable', 'Saved product ideas are unavailable in this runtime.')
        : error?.message || label('product-library.load-error', 'The product library could not be loaded.');
      root?.replaceChildren(create('p', messageText));
      $('#product-library-count').textContent = '';
      $('#product-library-more').hidden = true;
      const message = $('#product-library-status-message');
      if (message) {
        message.replaceChildren();
        if (!unavailable) {
          const retry = create('button', label('product-library.retry', 'Try again'), 'button button-secondary');
          retry.type = 'button'; retry.addEventListener('click', () => void load());
          message.append(retry);
        }
      }
    }
  }

  function scheduleLoad() {
    clearTimeout(state.timer);
    state.timer = setTimeout(() => void load(), 220);
  }

  $('#product-library-search')?.addEventListener('input', scheduleLoad);
  $('#product-library-favorites')?.addEventListener('change', () => void load());
  $('#product-library-more')?.addEventListener('click', () => void load({ append: true }));
  createForm?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const workspace = currentWorkspace();
    const status = $('#product-library-create-status');
    if (!workspace) return;
    const submit = createForm.querySelector('button[type="submit"]');
    if (submit) submit.disabled = true;
    if (status) status.textContent = label('product-library.saving', 'Saving…');
    try {
      await createWorkspaceProductIdea(workspace.root, Object.fromEntries(new FormData(createForm)));
      createForm.reset();
      if (status) status.textContent = label('product-library.created', 'Idea saved in this workspace.');
      await load();
    } catch (error) {
      if (status) status.textContent = error?.message || label('product-library.save-error', 'Could not save this idea.');
    } finally { if (submit) submit.disabled = false; }
  });
  document.addEventListener('trendscout:route', (event) => {
    if (event.detail?.page === 'products') { syncCreateForm(); void load(); }
  });
  document.addEventListener('trendscout:product-idea-saved', () => void load());
  document.addEventListener('trendscout:locale', () => {
    syncCreateForm();
    if (document.querySelector('[data-view="products"]:not([hidden])')) void load();
  });
  document.addEventListener('trendscout:workspace', syncCreateForm);
  syncCreateForm();
  return { load };
}
