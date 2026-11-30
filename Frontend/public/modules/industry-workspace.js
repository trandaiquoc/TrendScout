import { getJson } from './api.js';
import { formatDate, formatNumber } from './format.js';
import { getLocale, t } from './i18n.js';

const $ = (selector) => document.querySelector(selector);
const make = (tag, value = '', className = '') => {
  const node = document.createElement(tag);
  if (value !== '') node.textContent = String(value);
  if (className) node.className = className;
  return node;
};
const label = (key, fallback = key) => t(key) === key ? fallback : t(key);
const number = (value) => formatNumber(value, getLocale());
const categoryName = (category) => label(`topic.${category.id}`, category.name);
const sourceName = (source) => {
  const key = ({
    wikimedia_pageviews_top_per_country: 'source.name.wikimedia',
    youtube_video_search: 'source.name.youtube',
    youtube_search_trends: 'source.name.youtube-search-trends',
    google_web_serp: 'source.name.google',
    google_trends: 'source.name.google-trends',
    bing_web_serp: 'source.name.bing',
  })[source];
  return key ? label(key, source) : label('industry.other-source', 'Other source');
};
const state = { sequence: 0, categories: [] };

function list(root, rows, emptyText) {
  root.replaceChildren();
  if (!rows.length) {
    root.append(make('p', emptyText, 'analysis-state--empty'));
    return;
  }
  const ul = make('ul', '', 'dashboard-highlight-list');
  for (const row of rows) {
    const li = make('li');
    li.append(row);
    ul.append(li);
  }
  root.append(ul);
}

function link(text, href) {
  const node = make('a', text);
  node.href = href;
  node.dataset.deepRoute = 'true';
  return node;
}

function renderCategoryIndex() {
  $('#industry-detail').hidden = true;
  $('#industry-category-list').hidden = false;
  $('#industry-category-list').replaceChildren();
  const groups = new Map();
  for (const category of state.categories) {
    const parent = category.parent_id || '';
    if (!groups.has(parent)) groups.set(parent, []);
    groups.get(parent).push(category);
  }
  const listRoot = document.createDocumentFragment();
  for (const [parentId, categories] of groups) {
    const section = make('section', '', 'industry-category-group');
    if (parentId) section.append(make('h2', categoryName(state.categories.find((item) => item.id === parentId)
      || { id: parentId, name: parentId })));
    const ul = make('ul', '', 'dashboard-highlight-list');
    categories.forEach((category) => {
      const li = make('li');
      li.append(link(categoryName(category), `/industries/${encodeURIComponent(category.id)}`));
      ul.append(li);
    });
    section.append(ul);
    listRoot.append(section);
  }
  $('#industry-category-list').append(listRoot);
}

function evidenceLabel(row) {
  const evidence = row.evidence && typeof row.evidence === 'object' ? row.evidence : {};
  if (Number.isFinite(evidence.views_ceil)) {
    return `${number(evidence.views_ceil)} ${label('industry.views', 'views')}`;
  }
  if (Number.isInteger(evidence.provider_rank)) {
    return label('industry.provider-rank', 'Provider rank {rank}').replace('{rank}', number(evidence.provider_rank));
  }
  return label('common.unavailable', '—');
}

function renderTable(rows, categoryId) {
  const root = $('#industry-keywords');
  root.replaceChildren();
  if (!rows.length) {
    root.append(make('p', label('industry.no-keywords', 'No saved keywords in this topic.'), 'analysis-state--empty'));
    return;
  }
  const table = make('table', '', 'data-table');
  const head = make('thead');
  const headings = [
    label('industry.keyword', 'Keyword'), label('industry.source', 'Source'),
    label('industry.observed', 'Observed'), label('industry.evidence', 'Provider evidence'),
  ];
  const headRow = make('tr');
  headings.forEach((value) => headRow.append(make('th', value)));
  head.append(headRow); table.append(head);
  const body = make('tbody');
  rows.slice(0, 20).forEach((row) => {
    const tr = make('tr');
    const keywordCell = make('td');
    keywordCell.append(link(row.keyword, `/keywords?topic_category_id=${encodeURIComponent(categoryId)}&keyword_id=${encodeURIComponent(row.id)}&q=${encodeURIComponent(row.keyword)}`));
    tr.append(keywordCell,
      make('td', sourceName(row.source)),
      make('td', row.observed_at ? formatDate(row.observed_at, getLocale()) : label('common.unavailable', '—')),
      make('td', evidenceLabel(row)));
    body.append(tr);
  });
  table.append(body);
  const wrap = make('div', '', 'table-wrap');
  wrap.append(table); root.append(wrap);
  if (rows.length > 20) {
    root.append(link(label('industry.view-all', 'View all saved keywords'),
      `/keywords?topic_category_id=${encodeURIComponent(categoryId)}`));
  }
}

function renderCoverage(rows, categoryId) {
  const counts = new Map();
  for (const row of rows) {
    if (row.source) counts.set(row.source, (counts.get(row.source) || 0) + 1);
  }
  const items = [...counts].sort((a, b) => b[1] - a[1]).map(([source, count]) => {
    const a = link(sourceName(source), `/keywords?topic_category_id=${encodeURIComponent(categoryId)}&source=${encodeURIComponent(source)}`);
    a.append(make('span', label('industry.coverage-count', '{count} saved keywords').replace('{count}', number(count))));
    return a;
  });
  const note = make('p', label('industry.coverage-sample', 'Counts use the latest 100 matching saved keyword records.'), 'fine-print');
  list($('#industry-coverage'), items, label('industry.no-coverage', 'No source evidence is available.'));
  $('#industry-coverage').prepend(note);
}

function renderCollections(rows) {
  const counts = new Map();
  for (const row of rows) {
    for (const collection of Array.isArray(row.memberships) ? row.memberships : []) {
      if (!collection?.id || !collection?.name) continue;
      const previous = counts.get(collection.id) || { name: collection.name, count: 0 };
      previous.count += 1;
      counts.set(collection.id, previous);
    }
  }
  const items = [...counts].sort((a, b) => b[1].count - a[1].count).slice(0, 10).map(([id, item]) => {
    const a = link(item.name, `/collections/${encodeURIComponent(id)}`);
    a.append(make('span', label('industry.collection-count', '{count} matching keywords').replace('{count}', number(item.count))));
    return a;
  });
  list($('#industry-collections'), items, label('industry.no-collections', 'No linked Collections in these saved results.'));
}

function renderHistory(rows) {
  const grouped = new Map();
  for (const row of rows) {
    if (!row.source || !row.observed_at) continue;
    if (!grouped.has(row.source)) grouped.set(row.source, new Set());
    grouped.get(row.source).add(row.observed_at);
  }
  const items = [...grouped].map(([source, dates]) => {
    const ordered = [...dates].sort();
    return make('p', `${sourceName(source)} · ${formatDate(ordered[0], getLocale())} – ${formatDate(ordered.at(-1), getLocale())}`);
  });
  list($('#industry-history'), items, label('industry.no-history', 'No dated observations are available.'));
  $('#industry-history').append(make('p', label('industry.history-scope', 'Observation dates present in the current saved result set; missing dates are not filled.'), 'fine-print'));
}

function renderOpportunities(ideas) {
  const items = (Array.isArray(ideas) ? ideas : []).slice(0, 5).map((idea) =>
    link(idea.display?.product_name || idea.recommendation?.product_name || label('common.unavailable', '—'),
      `/products?idea_id=${encodeURIComponent(idea.id)}`));
  list($('#industry-opportunities'), items, label('industry.no-opportunities', 'No saved product opportunities match this industry yet.'));
}

export function initializeIndustryWorkspace() {
  const heading = $('#industries-heading');
  const error = $('#industry-error');
  let activeCategoryId = '';
  async function load(categoryId = '') {
    activeCategoryId = categoryId;
    const sequence = ++state.sequence;
    error.hidden = true;
    $('#industry-detail').hidden = true;
    $('#industry-category-list').hidden = false;
    $('#industry-category-list').replaceChildren(make('p', label('common.loading', 'Loading…')));
    try {
      const categoryResponse = await getJson('/api/v1/taxonomy/categories', { locale: getLocale() });
      if (sequence !== state.sequence) return;
      state.categories = Array.isArray(categoryResponse.items) ? categoryResponse.items : [];
      if (!categoryId) {
        heading.textContent = label('industry.title', 'Industries');
        $('#industry-scope-note').textContent = label('industry.index-note', 'Choose a saved taxonomy topic to inspect its keywords and evidence.');
        renderCategoryIndex();
        return;
      }
      const category = state.categories.find((item) => item.id === categoryId);
      if (!category) throw new Error(label('industry.invalid-category', 'This industry topic is unavailable.'));
      heading.textContent = categoryName(category);
      $('#industry-scope-note').textContent = label('industry.scope-note', 'Taxonomy labels organize saved classifications; they do not measure market demand.');
      const [keywordsResult, ideasResult] = await Promise.allSettled([
        getJson(`/api/v1/datasets/latest/keywords?topic_category_id=${encodeURIComponent(categoryId)}&sort=recent&limit=100&include_algorithm_results=false`, { locale: getLocale() }),
        getJson(`/api/v1/ai/product-ideas?industry=${encodeURIComponent(category.name)}&limit=5&offset=0`, { locale: getLocale() }),
      ]);
      if (sequence !== state.sequence) return;
      if (keywordsResult.status !== 'fulfilled') throw keywordsResult.reason;
      const result = keywordsResult.value;
      const rows = Array.isArray(result.items) ? result.items : [];
      $('#industry-category-list').hidden = true;
      $('#industry-detail').hidden = false;
      const productQuery = new URLSearchParams({
        industry: category.name,
        topic_category_id: categoryId,
      });
      $('#industry-product-link').href = `/products?${productQuery}`;
      renderTable(rows, categoryId);
      renderCoverage(rows, categoryId);
      renderCollections(rows);
      renderHistory(rows);
      renderOpportunities(ideasResult.status === 'fulfilled' ? ideasResult.value.items : []);
      if (result.total > rows.length) {
        $('#industry-keywords').append(make('p', label('industry.sample-note', 'Showing {shown} of {total} matching keywords.').replace('{shown}', number(rows.length)).replace('{total}', number(result.total)), 'fine-print'));
      }
    } catch (caught) {
      if (sequence !== state.sequence) return;
      error.hidden = false;
      error.replaceChildren(make('span', caught?.message || label('industry.load-error', 'Industry data could not be loaded.')));
      const retry = make('button', label('industry.retry', 'Try again'), 'button button-secondary');
      retry.type = 'button';
      retry.addEventListener('click', () => void load(categoryId));
      error.append(' ', retry);
      $('#industry-category-list').hidden = true;
    }
  }
  document.addEventListener('trendscout:locale', () => {
    if (document.querySelector('[data-view="industries"]:not([hidden])')) void load(activeCategoryId);
  });
  return { load };
}
