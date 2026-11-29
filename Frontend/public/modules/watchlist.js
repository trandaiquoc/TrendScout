import { getJson, requestJson } from './api.js';
import { getLocale, t } from './i18n.js';

const $ = (selector) => document.querySelector(selector);
const text = (tag, value = '', className = '') => {
  const node = document.createElement(tag);
  if (value !== '') node.textContent = String(value);
  if (className) node.className = className;
  return node;
};
const label = (key, fallback = key) => t(key) === key ? fallback : t(key);
const FIELD_LABELS = {
  observed_at: 'watchlist.observed-at', metric: 'watchlist.metric', provider_rank: 'watchlist.rank',
  updated_at: 'watchlist.updated-at', keyword_count: 'watchlist.keyword-count', status: 'watchlist.product-status',
  evidence_status: 'watchlist.evidence-status',
};

export function initializeWatchlist({ announce = () => {} } = {}) {
  const form = $('#watchlist-follow-form');
  const root = $('#watchlist-records');
  const status = $('#watchlist-status');
  let sequence = 0;

  function entityHref(item) {
    if (item.entity_type === 'KEYWORD') return `/collections?keyword_id=${encodeURIComponent(item.entity_id)}`;
    if (item.entity_type === 'COLLECTION') return `/collections/${encodeURIComponent(item.entity_id)}`;
    if (item.entity_type === 'NICHE') return `/niches?niche_id=${encodeURIComponent(item.entity_id)}`;
    if (item.entity_type === 'PRODUCT_OPPORTUNITY') return `/products?idea_id=${encodeURIComponent(item.entity_id)}`;
    return `/products?q=${encodeURIComponent(item.label)}`;
  }

  function render(item) {
    const card = text('article', '', 'watchlist-entry');
    const heading = text('div', '', 'watchlist-entry-heading');
    const title = text('h3', item.label);
    const link = text('a', label('watchlist.open-item', 'Open item'));
    link.href = entityHref(item);
    link.dataset.route = item.entity_type === 'KEYWORD' ? 'collections'
      : item.entity_type === 'COLLECTION' ? 'collections'
        : item.entity_type === 'NICHE' ? 'niches'
          : item.entity_type === 'PRODUCT_OPPORTUNITY' ? 'products' : '';
    if (item.entity_type === 'COLLECTION') link.dataset.deepRoute = 'true';
    heading.append(title, link);
    card.append(heading, text('p', `${label(`watchlist.type.${item.entity_type.toLowerCase()}`, item.entity_type)} · ${label('watchlist.followed-at', 'Following since')} ${item.created_at || '—'}`, 'fine-print'));
    const observation = item.change_state === 'CHANGED'
      ? label('watchlist.changed', 'Observed values changed since you followed this item.')
      : item.change_state === 'UNCHANGED'
        ? label('watchlist.unchanged', 'No observed change since you followed this item.')
        : item.entity_type === 'NICHE'
          ? label('watchlist.niche-unavailable', 'This user-defined niche has no direct source observation.')
          : label('watchlist.unavailable', 'The current observation is unavailable.');
    card.append(text('p', observation, 'watchlist-change-state'));
    if (item.change_state === 'CHANGED' && item.baseline && item.current) {
      const details = text('dl', '', 'watchlist-change-details');
      for (const [key, value] of Object.entries(item.current)) {
        if (key === 'label' || item.baseline[key] === value) continue;
        const row = text('div');
        row.append(text('dt', label(FIELD_LABELS[key] || `watchlist.field.${key}`, key.replaceAll('_', ' '))));
        const before = item.baseline[key] == null ? label('common.unavailable', 'Unavailable') : item.baseline[key];
        const after = value == null ? label('common.unavailable', 'Unavailable') : value;
        row.append(text('dd', `${before} → ${after}`)); details.append(row);
      }
      if (details.childElementCount) card.append(details);
    }
    const remove = text('button', label('watchlist.unfollow', 'Unfollow'), 'text-button');
    remove.type = 'button';
    remove.addEventListener('click', async () => {
      remove.disabled = true;
      try {
        await requestJson(`/api/v1/watchlist/${encodeURIComponent(item.id)}`, { method: 'DELETE', locale: getLocale() });
        await load();
      } catch (error) {
        remove.disabled = false;
        announce(error?.message || label('watchlist.error', 'Could not update the Watchlist.'), true);
      }
    });
    card.append(remove);
    return card;
  }

  async function load() {
    const current = ++sequence;
    root?.replaceChildren();
    if (status) status.textContent = label('watchlist.loading', 'Loading followed items…');
    try {
      const result = await getJson('/api/v1/watchlist?limit=200', { locale: getLocale() });
      if (current !== sequence || !root) return;
      root.replaceChildren();
      const items = Array.isArray(result.items) ? result.items : [];
      if (!items.length) root.append(text('p', label('watchlist.empty', 'No followed items yet.')));
      else items.forEach((item) => root.append(render(item)));
      if (status) status.textContent = label('watchlist.count', '{count} followed items').replace('{count}', String(result.total ?? items.length));
    } catch (error) {
      if (current !== sequence || !root) return;
      root.replaceChildren(text('p', error?.message || label('watchlist.error', 'Could not load the Watchlist.')));
      if (status) status.textContent = '';
    }
  }

  form?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(form));
    const message = $('#watchlist-form-status');
    const submit = form.querySelector('[type="submit"]');
    submit.disabled = true;
    if (message) message.textContent = label('watchlist.saving', 'Saving followed item…');
    try {
      await requestJson('/api/v1/watchlist', { method: 'POST', body, locale: getLocale() });
      form.reset();
      if (message) message.textContent = label('watchlist.saved', 'Item added to the Watchlist.');
      await load();
    } catch (error) {
      if (message) message.textContent = error?.message || label('watchlist.error', 'Could not update the Watchlist.');
    } finally {
      submit.disabled = false;
    }
  });
  document.addEventListener('trendscout:watchlist-changed', () => {
    if (!document.querySelector('[data-view="watchlist"]:not([hidden])')) return;
    void load();
  });
  document.addEventListener('trendscout:locale', () => {
    if (!document.querySelector('[data-view="watchlist"]:not([hidden])')) return;
    void load();
  });
  return { load };
}
