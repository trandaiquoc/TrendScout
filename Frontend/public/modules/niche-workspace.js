import { getJson, requestJson } from './api.js';
import { formatTimestamp } from './format.js';
import { getLocale, t } from './i18n.js';
import { followEntity, watchlistLabel } from './watchlist-actions.js';

const $ = (selector) => document.querySelector(selector);
const make = (tag, value = '', className = '') => {
  const node = document.createElement(tag);
  if (value !== '') node.textContent = String(value);
  if (className) node.className = className;
  return node;
};
const label = (key, fallback = key) => t(key) === key ? fallback : t(key);
const sourceLabel = (source) => {
  const key = ({
    wikimedia_pageviews_top_per_country: 'source.name.wikimedia',
    youtube_video_search: 'source.name.youtube',
    youtube_search_trends: 'source.name.youtube-search-trends',
    google_web_serp: 'source.name.google',
    bing_web_serp: 'source.name.bing',
  })[source];
  return key ? label(key, source) : source || label('common.unavailable', 'Unavailable');
};

export function initializeNicheWorkspace({ announce = () => {} } = {}) {
  const form = $('#niche-form');
  const list = $('#niche-list');
  const status = $('#niche-status');
  let niches = [];
  let keywords = [];
  let collections = [];

  function options(root, items, selected, title) {
    root.replaceChildren();
    if (!items.length) {
      root.append(make('p', label('niches.no-options', 'No saved items are available yet.'), 'fine-print'));
      return;
    }
    for (const item of items) {
      const id = item.id;
      const name = item.keyword || item.name;
      const row = make('label', '', 'niche-option');
      const input = make('input'); input.type = 'checkbox'; input.name = title; input.value = id;
      input.checked = selected.includes(id);
      row.append(input, make('span', name));
      if (item.source) row.append(make('small', `${item.source} · ${item.observed_at || '—'}`, 'fine-print'));
      root.append(row);
    }
  }

  function edit(item = null) {
    form.hidden = false;
    $('#niche-id').value = item?.id || '';
    $('#niche-name').value = item?.name || '';
    $('#niche-description').value = item?.description || '';
    $('#niche-consumer-segment').value = item?.consumer_segment || '';
    options($('#niche-keyword-options'), keywords, item?.keyword_ids || [], 'keyword_ids');
    options($('#niche-collection-options'), collections, item?.collection_ids || [], 'collection_ids');
    $('#niche-name').focus();
  }

  function render(item) {
    const card = make('article', '', 'panel niche-card');
    const heading = make('div', '', 'panel-heading');
    heading.append(make('h2', item.name));
    const editButton = make('button', label('niches.edit', 'Edit'), 'button button-secondary');
    editButton.type = 'button'; editButton.addEventListener('click', () => edit(item));
    heading.append(editButton);
    card.append(heading);
    if (item.description) card.append(make('p', item.description));
    if (item.consumer_segment) {
      card.append(make('p', `${label('niches.segment-hypothesis', 'Consumer segment hypothesis')}: ${item.consumer_segment}`, 'fine-print'));
    }
    const linkedKeywords = item.keyword_ids.map((id) => keywords.find((entry) => entry.id === id)).filter(Boolean);
    const linkedCollections = item.collection_ids.map((id) => collections.find((entry) => entry.id === id)).filter(Boolean);
    card.append(make('h3', `${label('niches.keywords', 'Related keywords')} (${item.keyword_ids.length})`));
    if (!linkedKeywords.length) card.append(make('p', label('niches.no-keywords', 'No retained keyword evidence is linked yet.'), 'fine-print'));
    else {
      const ul = make('ul', '', 'niche-evidence-list');
      for (const keyword of linkedKeywords) {
        const li = make('li');
        const link = make('a', keyword.keyword); link.href = `/collections?keyword_id=${encodeURIComponent(keyword.id)}`; link.dataset.route = 'collections'; link.dataset.deepRoute = 'true';
        li.append(link, make('span', `${sourceLabel(keyword.source)} · ${formatTimestamp(keyword.observed_at, getLocale())}`, 'fine-print'));
        ul.append(li);
      }
      card.append(ul);
    }
    card.append(make('h3', `${label('niches.collections', 'Collections')} (${item.collection_ids.length})`));
    if (linkedCollections.length) card.append(make('p', linkedCollections.map((entry) => entry.name).join(', ')));
    else card.append(make('p', label('niches.no-collections', 'No Collections are linked.'), 'fine-print'));
    const actions = make('div', '', 'panel-actions');
    const follow = make('button', watchlistLabel('watchlist.follow-niche', 'Follow niche'), 'button button-secondary');
    follow.type = 'button'; follow.addEventListener('click', async () => {
      follow.disabled = true;
      try { await followEntity('NICHE', item.id, item.name); announce(watchlistLabel('watchlist.saved', 'Added to Watchlist.')); }
      catch (error) { announce(error?.message || label('watchlist.error', 'Could not update Watchlist.'), true); }
      finally { follow.disabled = false; }
    });
    const products = make('a', label('niches.explore-products', 'Explore product opportunities'), 'button button-primary');
    products.href = `/products${item.keyword_ids.length ? `?keyword_ids=${encodeURIComponent(item.keyword_ids.join(','))}` : ''}`;
    products.dataset.route = 'products';
    products.dataset.deepRoute = 'true';
    const remove = make('button', label('niches.delete', 'Delete'), 'text-button'); remove.type = 'button';
    remove.addEventListener('click', async () => {
      remove.disabled = true;
      try { await requestJson(`/api/v1/niches/${encodeURIComponent(item.id)}`, { method: 'DELETE', locale: getLocale() }); await load(); }
      catch (error) { remove.disabled = false; announce(error?.message || label('niches.error', 'Could not update niches.'), true); }
    });
    actions.append(follow, products, remove); card.append(actions);
    return card;
  }

  async function load() {
    if (status) status.textContent = label('common.loading', 'Loading…');
    list?.replaceChildren();
    try {
      const [nicheResult, keywordResult, collectionResult] = await Promise.all([
        getJson('/api/v1/niches', { locale: getLocale() }),
        getJson('/api/v1/datasets/latest/keywords?limit=100&offset=0', { locale: getLocale() }),
        getJson('/api/v1/collections', { locale: getLocale() }),
      ]);
      niches = Array.isArray(nicheResult.items) ? nicheResult.items : [];
      keywords = Array.isArray(keywordResult.items) ? keywordResult.items : [];
      collections = Array.isArray(collectionResult.items) ? collectionResult.items : [];
      if (status) status.textContent = label('niches.count', '{count} saved niches').replace('{count}', String(niches.length));
      if (list) {
        if (!niches.length) list.append(make('p', label('niches.empty', 'Create a niche to connect saved market evidence to a product area.')));
        else niches.forEach((item) => list.append(render(item)));
      }
      const params = new URLSearchParams(window.location.search);
      const id = params.get('niche_id');
      if (id || params.get('q')) {
        const selected = niches.find((item) => item.id === id)
          || niches.find((item) => item.name.toLocaleLowerCase() === (params.get('q') || id || '').toLocaleLowerCase());
        if (selected) list?.querySelectorAll('.niche-card').forEach((card) => { if (card.querySelector('h2')?.textContent === selected.name) card.scrollIntoView({ block: 'center' }); });
      }
    } catch (error) {
      if (status) status.textContent = error?.message || label('niches.error', 'Could not load niches.');
    }
  }

  $('#niche-create')?.addEventListener('click', () => edit());
  $('#niche-cancel')?.addEventListener('click', () => { form.hidden = true; });
  form?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const id = $('#niche-id').value;
    const body = {
      name: $('#niche-name').value, description: $('#niche-description').value,
      consumer_segment: $('#niche-consumer-segment').value,
      keyword_ids: [...form.querySelectorAll('[name="keyword_ids"]:checked')].map((input) => input.value),
      collection_ids: [...form.querySelectorAll('[name="collection_ids"]:checked')].map((input) => input.value),
    };
    try {
      await requestJson(id ? `/api/v1/niches/${encodeURIComponent(id)}` : '/api/v1/niches', {
        method: id ? 'PATCH' : 'POST', body, locale: getLocale(),
      });
      form.hidden = true; form.reset(); await load();
    } catch (error) { announce(error?.message || label('niches.error', 'Could not update niches.'), true); }
  });
  document.addEventListener('trendscout:locale', () => {
    if (document.querySelector('[data-view="niches"]:not([hidden])')) void load();
  });
  return { load };
}
