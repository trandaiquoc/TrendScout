import { getJson, requestJson } from './api.js';
import { formatTimestamp } from './format.js';
import { getLocale, t } from './i18n.js';
import { safeMarketplaceUrl } from './ai-ui.js';
import { followEntity, watchlistLabel } from './watchlist-actions.js';

const $ = (selector) => document.querySelector(selector);
const create = (tag, value = '', className = '') => {
  const node = document.createElement(tag);
  if (value !== '') node.textContent = String(value);
  if (className) node.className = className;
  return node;
};
const label = (key, fallback = key) => t(key) === key ? fallback : t(key);
const statusValues = ['SAVED', 'SHORTLIST', 'RESEARCHING', 'NEEDS_REVIEW', 'VALIDATED', 'ARCHIVED'];
const editableFields = [
  ['product_name', 'product-library.product-name', 120],
  ['product_category', 'product-library.product-category', 120],
  ['consumer_segment', 'product-library.consumer-segment', 300],
  ['why_this_product', 'product-library.rationale', 700],
];

export function initializeProductLibrary() {
  const state = { items: [], nextOffset: null, selectedIds: new Set(), researchCreated: new Set(), sequence: 0, timer: null };
  const root = $('#product-library-records');
  const routeIndustry = new URLSearchParams(window.location.search).get('industry');
  const industryFilter = $('#product-library-industry');
  if (routeIndustry && industryFilter && !industryFilter.value) industryFilter.value = routeIndustry;

  function requestParams(offset = 0) {
    const params = new URLSearchParams({ limit: '50', offset: String(offset) });
    const ideaId = new URLSearchParams(window.location.search).get('idea_id');
    const query = $('#product-library-search')?.value.trim();
    const category = $('#product-library-category')?.value.trim();
    const industry = $('#product-library-industry')?.value.trim()
      || new URLSearchParams(window.location.search).get('industry')?.trim();
    const collection = $('#product-library-collection')?.value.trim();
    const createdFrom = $('#product-library-created-from')?.value;
    const createdTo = $('#product-library-created-to')?.value;
    const updatedFrom = $('#product-library-updated-from')?.value;
    const updatedTo = $('#product-library-updated-to')?.value;
    const status = $('#product-library-status')?.value;
    if (query) params.set('q', query);
    if (/^[a-f0-9]{32}$/i.test(ideaId || '')) params.set('idea_id', ideaId);
    if (category) params.set('category', category);
    if (industry) params.set('industry', industry);
    if (collection) params.set('collection', collection);
    if (createdFrom) params.set('created_from', createdFrom);
    if (createdTo) params.set('created_to', createdTo);
    if (updatedFrom) params.set('updated_from', updatedFrom);
    if (updatedTo) params.set('updated_to', updatedTo);
    if (status) params.set('status', status);
    if ($('#product-library-favorites')?.checked) params.set('favorite', 'true');
    return params;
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

  async function patchIdea(item, updates, statusNode) {
    if (statusNode) statusNode.textContent = label('product-library.saving', 'Saving…');
    try {
      await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}`, {
        method: 'PATCH', body: updates, locale: getLocale(),
      });
      if (statusNode) statusNode.textContent = label('product-library.saved', 'Saved');
      await load();
    } catch (error) {
      if (statusNode) statusNode.textContent = error?.message || label('product-library.save-error', 'Could not save changes.');
    }
  }

  async function createResearch(item, statusNode, button) {
    const recommendation = item.recommendation || {};
    const subject = String(recommendation.product_name || '').trim();
    const hypothesis = String(recommendation.why_this_product || '').trim();
    if (!subject || !hypothesis) {
      statusNode.textContent = label('product-library.research-invalid', 'This saved idea needs a product name and rationale before it can be researched.');
      return;
    }
    const relatedIds = Array.isArray(recommendation.related_keyword_ids)
      ? [...new Set(recommendation.related_keyword_ids.filter((id) => typeof id === 'string' && id.length > 0 && id.length <= 128))]
      : [];
    const collectionIds = [...new Set((Array.isArray(recommendation.related_context) ? recommendation.related_context : [])
      .flatMap((context) => Array.isArray(context?.collections) ? context.collections : [])
      .map((collection) => collection?.id)
      .filter((id) => typeof id === 'string' && id.trim() && id.length <= 128))].slice(0, 20);
    const evidence = [
      `Saved product idea: ${item.id}`,
      relatedIds.length ? `Related keyword IDs: ${relatedIds.join(', ')}` : '',
      Array.isArray(recommendation.supporting_evidence_ids) && recommendation.supporting_evidence_ids.length
        ? `Evidence IDs: ${recommendation.supporting_evidence_ids.join(', ')}` : '',
      item.lineage ? `AI provenance: ${JSON.stringify(item.lineage).slice(0, 1500)}` : '',
      ...(item.user_edits?.marketplace_references || []).map((reference) => [
        `Marketplace reference: ${reference.title} — ${reference.retailer}`,
        reference.price == null ? '' : `Observed price: ${reference.price} ${reference.currency || ''}`,
        `Listing URL: ${reference.listing_url}`,
        `Observed: ${reference.observed_at}`,
        reference.evidence ? `Evidence: ${reference.evidence}` : '',
        reference.competitor_notes ? `Competitor notes: ${reference.competitor_notes}` : '',
      ].filter(Boolean).join('\n')),
    ].filter(Boolean).join('\n');
    const joinText = (value) => Array.isArray(value) ? value.join('\n') : String(value || '');
    const payload = {
      keyword_id: relatedIds.length === 1 ? relatedIds[0] : null,
      product_idea_id: item.id,
      collection_ids: collectionIds,
      subject,
      hypothesis,
      product_category: String(recommendation.product_category || '').slice(0, 160),
      niche: String(recommendation.consumer_segment || '').slice(0, 160),
      competitor_notes: joinText(recommendation.competition_risks).slice(0, 4000),
      market_evidence: evidence.slice(0, 4000),
      ip_notes: joinText(recommendation.ip_risks).slice(0, 3000),
      risk_notes: [
        recommendation.uncertainty ? `Uncertainty: ${recommendation.uncertainty}` : '',
        recommendation.regulatory_risks ? `Regulatory risks: ${joinText(recommendation.regulatory_risks)}` : '',
      ].filter(Boolean).join('\n\n').slice(0, 3000),
      findings: [
        recommendation.possible_materials ? `Materials: ${joinText(recommendation.possible_materials)}` : '',
        recommendation.manufacturing_considerations ? `Manufacturing considerations: ${joinText(recommendation.manufacturing_considerations)}` : '',
        recommendation.export_considerations ? `Export considerations: ${joinText(recommendation.export_considerations)}` : '',
        recommendation.research_steps ? `Research steps: ${joinText(recommendation.research_steps)}` : '',
      ].filter(Boolean).join('\n\n').slice(0, 4000),
      status: 'DRAFT',
    };
    button.disabled = true;
    statusNode.textContent = label('product-library.research-saving', 'Saving a draft to Product Research…');
    try {
      await requestJson('/api/v1/research', { method: 'POST', body: payload, locale: getLocale() });
      state.researchCreated.add(item.id);
      button.textContent = label('product-library.research-saved', 'Saved to Product Research');
      statusNode.replaceChildren();
      const link = create('a', label('product-library.open-research', 'Open Product Research'));
      link.href = '/research'; link.dataset.route = 'research'; statusNode.append(link);
    } catch (error) {
      button.disabled = false;
      statusNode.textContent = error?.message || label('product-library.research-error', 'Could not save this idea to Product Research.');
    }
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
    const errorStatus = create('p', '', 'product-idea-meta'); errorStatus.setAttribute('role', 'status');
    references.forEach((reference) => {
      const form = create('form', '', 'product-reference-form');
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const fields = Object.fromEntries(new FormData(form));
        fields.price = fields.price === '' ? null : Number(fields.price);
        fields.currency = fields.currency.trim().toUpperCase();
        try {
          await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}/references/${encodeURIComponent(reference.id)}`, {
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
          await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}/references/${encodeURIComponent(reference.id)}`, { method: 'DELETE', locale: getLocale() });
          await load();
        } catch (error) { errorStatus.textContent = error?.message || label('product-library.reference-error', 'Could not remove reference.'); }
      });
      form.append(save, remove); list.append(form);
    });
    const add = create('form', '', 'product-reference-form product-reference-add');
    add.append(create('h4', label('product-library.reference.add', 'Add a checked listing')));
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
        await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}/references`, { method: 'POST', body, locale: getLocale() });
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
    const status = create('select');
    status.setAttribute('aria-label', t('product-library.status-for', { name: display.product_name || '' }));
    statusValues.forEach((value) => status.add(new Option(label(`product-library.status.${value.toLowerCase()}`, value), value)));
    status.value = item.status;
    status.addEventListener('change', () => void patchIdea(item, { status: status.value }));
    header.append(status); card.append(header);
    card.append(create('p', display.product_category || label('common.unavailable', 'Unavailable'), 'product-idea-meta'));
    const meta = create('p', '', 'product-idea-meta');
    meta.textContent = t('product-library.dates', {
      created: item.created_at ? formatTimestamp(item.created_at, getLocale()) : label('common.unavailable', 'Unavailable'),
      updated: item.updated_at ? formatTimestamp(item.updated_at, getLocale()) : label('common.unavailable', 'Unavailable'),
    });
    card.append(meta);
    const freshness = create('p', t(`product-library.evidence.${(item.evidence_status || 'unknown').toLowerCase()}`), 'product-idea-meta');
    card.append(freshness);
    const details = create('details'); details.append(create('summary', label('product-library.open-details', 'Open saved idea')));
    const summary = create('div', '', 'ai-product-output-section');
    for (const [key, value] of [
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
    details.append(summary); card.append(details);
    card.append(renderMarketplaceReferences(item));

    const marketplaceLinks = Array.isArray(item.recommendation?.marketplace_research_links)
      ? item.recommendation.marketplace_research_links : [];
    const marketplace = create('section', '', 'ai-product-output-section');
    const marketplaceList = create('ul');
    marketplaceLinks.forEach((itemLink) => {
      const href = safeMarketplaceUrl(itemLink?.url);
      if (!href) return;
      const link = create('a', itemLink.marketplace || href);
      link.href = href; link.target = '_blank'; link.rel = 'noopener noreferrer';
      const entry = create('li'); entry.append(link); marketplaceList.append(entry);
    });
    if (marketplaceList.childElementCount) {
      marketplace.append(create('h4', label('ai.products.marketplace-links', 'Marketplace research links')));
      marketplace.append(marketplaceList, create('p', label('ai.products.links-not-visited', 'These research links have not been visited or verified.'), 'fine-print'));
      card.append(marketplace);
    }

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
    const followStatus = create('p', '', 'product-idea-meta');
    followStatus.setAttribute('role', 'status');
    const watchActions = create('div', '', 'product-idea-watch-actions');
    const followProduct = create('button', label('watchlist.follow-product', 'Follow Product Opportunity'), 'button button-secondary');
    followProduct.type = 'button';
    followProduct.addEventListener('click', async () => {
      followProduct.disabled = true;
      try {
        await followEntity('PRODUCT_OPPORTUNITY', item.id, display.product_name || 'Product Opportunity');
        followStatus.textContent = watchlistLabel('watchlist.saved', 'Item added to the Watchlist.');
      } catch (error) {
        followProduct.disabled = false;
        followStatus.textContent = error?.message || watchlistLabel('watchlist.error', 'Could not update the Watchlist.');
      }
    });
    watchActions.append(followProduct);
    if (typeof display.consumer_segment === 'string' && display.consumer_segment.trim()) {
      const followNiche = create('button', label('watchlist.follow-niche', 'Follow niche'), 'button button-secondary');
      followNiche.type = 'button';
      followNiche.addEventListener('click', async () => {
        followNiche.disabled = true;
        try {
          await followEntity('NICHE', display.consumer_segment, display.consumer_segment.trim());
          followStatus.textContent = watchlistLabel('watchlist.saved', 'Item added to the Watchlist.');
        } catch (error) {
          followNiche.disabled = false;
          followStatus.textContent = error?.message || watchlistLabel('watchlist.error', 'Could not update the Watchlist.');
        }
      });
      watchActions.append(followNiche);
    }
    const researchStatus = create('p', '', 'product-idea-meta');
    researchStatus.setAttribute('role', 'status'); researchStatus.setAttribute('aria-live', 'polite');
    const research = create('button', state.researchCreated.has(item.id)
      ? label('product-library.research-saved', 'Saved to Product Research')
      : label('product-library.create-research', 'Save to Research'), 'button button-secondary');
    research.type = 'button'; research.disabled = state.researchCreated.has(item.id);
    research.setAttribute('aria-label', t('product-library.create-research-named', { name: display.product_name || '' }));
    research.addEventListener('click', () => void createResearch(item, researchStatus, research));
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
    actions.append(research, favorite, compare, remove); card.append(actions, watchActions, followStatus, researchStatus);
    return card;
  }

  async function removeIdea(item) {
    const message = $('#product-library-status-message');
    try {
      await requestJson(`/api/v1/ai/product-ideas/${encodeURIComponent(item.id)}`, { method: 'DELETE', locale: getLocale() });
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
    const createdFrom = $('#product-library-created-from')?.value;
    const createdTo = $('#product-library-created-to')?.value;
    const updatedFrom = $('#product-library-updated-from')?.value;
    const updatedTo = $('#product-library-updated-to')?.value;
    if ((createdFrom && createdTo && createdFrom > createdTo)
      || (updatedFrom && updatedTo && updatedFrom > updatedTo)) {
      $('#product-library-status-message').textContent = label('product-library.invalid-date-range', 'The start date must be on or before the end date.');
      return;
    }
    if (!append) $('#product-library-status-message').textContent = label('product-library.loading', 'Loading saved ideas…');
    try {
      const result = await getJson(`/api/v1/ai/product-ideas?${requestParams(offset)}`, { locale: getLocale() });
      if (sequence !== state.sequence) return;
      state.items = append ? [...state.items, ...(result.items || [])] : (result.items || []);
      state.nextOffset = result.next_offset ?? null;
      $('#product-library-status-message').textContent = '';
      render(state.items, result.total || 0);
    } catch (error) {
      if (sequence !== state.sequence) return;
      root?.replaceChildren(create('p', error?.message || label('product-library.load-error', 'The product library could not be loaded.')));
      $('#product-library-count').textContent = '';
      $('#product-library-more').hidden = true;
      const message = $('#product-library-status-message');
      if (message) {
        message.replaceChildren();
        const retry = create('button', label('product-library.retry', 'Try again'), 'button button-secondary');
        retry.type = 'button'; retry.addEventListener('click', () => void load());
        message.append(retry);
      }
    }
  }

  function scheduleLoad() {
    clearTimeout(state.timer);
    state.timer = setTimeout(() => void load(), 220);
  }

  $('#product-library-search')?.addEventListener('input', scheduleLoad);
  $('#product-library-category')?.addEventListener('input', scheduleLoad);
  $('#product-library-industry')?.addEventListener('input', scheduleLoad);
  $('#product-library-collection')?.addEventListener('input', scheduleLoad);
  $('#product-library-created-from')?.addEventListener('change', () => void load());
  $('#product-library-created-to')?.addEventListener('change', () => void load());
  $('#product-library-updated-from')?.addEventListener('change', () => void load());
  $('#product-library-updated-to')?.addEventListener('change', () => void load());
  $('#product-library-status')?.addEventListener('change', () => void load());
  $('#product-library-favorites')?.addEventListener('change', () => void load());
  $('#product-library-more')?.addEventListener('click', () => void load({ append: true }));
  document.addEventListener('trendscout:route', (event) => {
    if (event.detail?.page === 'products') {
      const industry = new URLSearchParams(window.location.search).get('industry');
      const field = $('#product-library-industry');
      if (industry && field) field.value = industry;
      void load();
    }
  });
  document.addEventListener('trendscout:product-idea-saved', () => void load());
  document.addEventListener('trendscout:locale', () => {
    if (document.querySelector('[data-view="products"]:not([hidden])')) void load();
  });
  return { load };
}
