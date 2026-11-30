import { getJson, requestJson } from './api.js';
import { formatTimestamp } from './format.js';
import { getLocale, t } from './i18n.js';

const $ = (selector) => document.querySelector(selector);
const node = (tag, value = '', className = '') => {
  const element = document.createElement(tag);
  if (value !== '') element.textContent = String(value);
  if (className) element.className = className;
  return element;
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

export function initializeSeasonalCalendar({ announce = () => {} } = {}) {
  const yearSelect = $('#calendar-year');
  const root = $('#calendar-events');
  const status = $('#calendar-status');
  const dialog = $('#calendar-config-dialog');
  const form = $('#calendar-config-form');
  let events = [];
  let keywords = [];
  let collections = [];
  let products = [];
  let currentYear = new Date().getUTCFullYear();

  for (let year = currentYear - 1; year <= currentYear + 5; year += 1) {
    const option = node('option', year); option.value = String(year); yearSelect.append(option);
  }
  yearSelect.value = String(currentYear);

  function formattedDate(value) {
    if (!value) return label('calendar.date-unannounced', 'Date not announced');
    const date = new Date(`${value}T00:00:00Z`);
    return new Intl.DateTimeFormat(getLocale() === 'vi' ? 'vi-VN' : 'en-US', {
      dateStyle: 'long', timeZone: 'UTC',
    }).format(date);
  }

  function checkboxOptions(rootElement, items, selected, group, nameOf) {
    rootElement.replaceChildren();
    if (!items.length) {
      rootElement.append(node('p', label('calendar.no-items', 'No saved items available.'), 'fine-print'));
      return;
    }
    for (const item of items) {
      const entry = node('label', '', 'calendar-option');
      const input = node('input'); input.type = 'checkbox'; input.name = group; input.value = item.id;
      input.checked = selected.includes(item.id);
      entry.append(input, node('span', nameOf(item)));
      if (item.source || item.updated_at) entry.append(node('small', [item.source, item.observed_at || item.updated_at].filter(Boolean).join(' · '), 'fine-print'));
      rootElement.append(entry);
    }
  }

  function linkedLabels(ids, records, renderLink) {
    const wrap = node('div', '', 'calendar-linked-items');
    const resolved = ids.map((id) => records.find((item) => item.id === id)).filter(Boolean);
    for (const item of resolved) wrap.append(renderLink(item));
    const missing = ids.filter((id) => !records.some((item) => item.id === id));
    if (missing.length) wrap.append(node('span', label('calendar.unavailable-links', '{count} linked item(s) no longer available').replace('{count}', String(missing.length)), 'fine-print'));
    return wrap;
  }

  function render(event) {
    const card = node('article', '', 'panel calendar-event');
    card.dataset.eventId = event.id;
    const head = node('div', '', 'calendar-event-heading');
    const copy = node('div');
    copy.append(node('p', label('calendar.event-kicker', 'US PLANNING EVENT'), 'section-kicker'));
    copy.append(node('h2', label(event.name_key, event.id)));
    copy.append(node('p', event.type === 'WINDOW'
      ? `${formattedDate(event.date)} – ${formattedDate(event.end_date)}`
      : formattedDate(event.date), 'calendar-event-date'));
    if (event.date_note_key) copy.append(node('p', label(event.date_note_key), 'fine-print'));
    if (event.source_url) {
      const source = node('a', label('calendar.official-source', 'Official schedule'));
      source.href = event.source_url; source.target = '_blank'; source.rel = 'noopener noreferrer';
      copy.append(source);
    }
    head.append(copy);
    const countdown = event.date == null
      ? label('calendar.date-unannounced', 'Date not announced')
      : event.days_remaining < 0
        ? label('calendar.days-past', 'Passed {days} days ago').replace('{days}', String(Math.abs(event.days_remaining)))
        : label('calendar.days-remaining', '{days} days remaining').replace('{days}', String(event.days_remaining));
    head.append(node('span', countdown, event.status === 'UNANNOUNCED' ? 'pill pill--gray' : 'pill pill--blue'));
    card.append(head);

    const planning = node('dl', '', 'calendar-planning-grid');
    planning.append(node('dt', label('calendar.production-lead', 'Production lead time')),
      node('dd', `${event.production_lead_days} ${label('calendar.days', 'days')}`),
      node('dt', label('calendar.shipping-lead', 'Shipping lead time')),
      node('dd', `${event.shipping_lead_days} ${label('calendar.days', 'days')}`),
      node('dt', label('calendar.preparation-start', 'Start preparing by')),
      node('dd', event.preparation_start ? formattedDate(event.preparation_start) : label('common.unavailable', 'Unavailable')));
    card.append(planning);

    if (event.industry_labels.length) card.append(node('p', `${label('calendar.industries', 'Your industry labels')}: ${event.industry_labels.join(', ')}`));
    const evidence = node('div', '', 'calendar-evidence');
    evidence.append(node('h3', `${label('calendar.keywords', 'Related keywords')} (${event.keyword_ids.length})`));
    evidence.append(linkedLabels(event.keyword_ids, keywords, (item) => {
      const link = node('a', item.keyword || item.id); link.href = `/collections?keyword_id=${encodeURIComponent(item.id)}`; link.dataset.route = 'collections'; link.dataset.deepRoute = 'true';
      const itemWrap = node('div', '', 'calendar-keyword-evidence');
      itemWrap.append(link, node('small', `${sourceLabel(item.source)} · ${formatTimestamp(item.observed_at, getLocale())}`, 'fine-print'));
      return itemWrap;
    }));
    evidence.append(node('h3', `${label('calendar.collections', 'Related Collections')} (${event.collection_ids.length})`));
    evidence.append(linkedLabels(event.collection_ids, collections, (item) => {
      const link = node('a', item.name || item.id); link.href = `/collections/${encodeURIComponent(item.id)}`; link.dataset.route = 'collections'; link.dataset.deepRoute = 'true'; return link;
    }));
    evidence.append(node('h3', `${label('calendar.products', 'Product opportunities')} (${event.product_idea_ids.length})`));
    evidence.append(linkedLabels(event.product_idea_ids, products, (item) => {
      const link = node('a', item.display?.product_name || item.id); link.href = `/products?idea_id=${encodeURIComponent(item.id)}`; link.dataset.route = 'products'; link.dataset.deepRoute = 'true'; return link;
    }));
    card.append(evidence);

    const explore = node('button', label('calendar.explore-products', 'Explore product opportunities'), 'button button-primary');
    explore.type = 'button';
    explore.addEventListener('click', () => {
      const context = { seasonalEventId: event.id, seasonalEventYear: Number(yearSelect.value) };
      if (event.keyword_ids.length) {
        document.dispatchEvent(new CustomEvent('trendscout:recommend-keywords', {
          detail: { keywordIds: event.keyword_ids, ...context },
        }));
      } else if (event.collection_ids.length) {
        document.dispatchEvent(new CustomEvent('trendscout:product-ideas-collection', {
          detail: { collectionId: event.collection_ids[0], ...context },
        }));
      } else {
        document.dispatchEvent(new CustomEvent('trendscout:seasonal-event-products', {
          detail: context,
        }));
      }
    });
    card.append(explore);

    const configure = node('button', label('calendar.configure', 'Configure planning'), 'button button-secondary');
    configure.type = 'button'; configure.dataset.eventId = event.id;
    configure.addEventListener('click', () => openEditor(event));
    card.append(configure);
    return card;
  }

  function openEditor(event) {
    $('#calendar-config-event-id').value = event.id;
    $('#calendar-config-title').textContent = label(event.name_key, event.id);
    $('#calendar-production-days').value = String(event.production_lead_days || 0);
    $('#calendar-shipping-days').value = String(event.shipping_lead_days || 0);
    $('#calendar-industry-labels').value = event.industry_labels.join(', ');
    checkboxOptions($('#calendar-keyword-options'), keywords, event.keyword_ids, 'keyword_ids', (item) => item.keyword || item.id);
    checkboxOptions($('#calendar-collection-options'), collections, event.collection_ids, 'collection_ids', (item) => item.name || item.id);
    checkboxOptions($('#calendar-product-options'), products, event.product_idea_ids, 'product_idea_ids', (item) => item.display?.product_name || item.id);
    dialog.showModal();
  }

  async function load() {
    status.textContent = label('common.loading', 'Loading…');
    root.replaceChildren();
    const year = Number(yearSelect.value || currentYear);
    try {
      const [calendarResult, keywordResult, collectionResult, productResult] = await Promise.all([
        getJson(`/api/v1/seasonal-calendar?year=${year}`, { locale: getLocale() }),
        getJson('/api/v1/datasets/latest/keywords?limit=100&offset=0', { locale: getLocale() }),
        getJson('/api/v1/collections', { locale: getLocale() }),
        getJson('/api/v1/ai/product-ideas?limit=100&offset=0', { locale: getLocale() }).catch(() => ({ items: [] })),
      ]);
      events = Array.isArray(calendarResult.items) ? calendarResult.items : [];
      keywords = Array.isArray(keywordResult.items) ? keywordResult.items : [];
      const knownKeywordIds = new Set(keywords.map((item) => item.id));
      const linkedKeywordIds = [...new Set(events.flatMap((event) =>
        Array.isArray(event.keyword_ids) ? event.keyword_ids : []))]
        .filter((id) => typeof id === 'string' && id && !knownKeywordIds.has(id));
      for (let offset = 0; offset < linkedKeywordIds.length; offset += 8) {
        const linkedItems = await Promise.all(linkedKeywordIds.slice(offset, offset + 8).map(async (id) => {
          try {
            return await getJson(`/api/v1/collections/keywords/${encodeURIComponent(id)}`, { locale: getLocale() });
          } catch { return null; }
        }));
        linkedItems.filter((item) => item && typeof item.id === 'string').forEach((item) => {
          knownKeywordIds.add(item.id);
          keywords.push(item);
        });
      }
      collections = Array.isArray(collectionResult.items) ? collectionResult.items : [];
      products = Array.isArray(productResult.items) ? productResult.items : [];
      events.forEach((event) => root.append(render(event)));
      status.textContent = t('calendar.count', { count: events.length, year });
    } catch (error) {
      status.textContent = error?.message || label('calendar.error', 'Could not load the calendar.');
      root.replaceChildren(node('p', label('calendar.error-help', 'Try again later.'), 'fine-print'));
    }
  }

  yearSelect.addEventListener('change', () => void load());
  $('#calendar-config-close').addEventListener('click', () => dialog.close());
  $('#calendar-cancel').addEventListener('click', () => dialog.close());
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const id = $('#calendar-config-event-id').value;
    const body = {
      production_lead_days: Number($('#calendar-production-days').value),
      shipping_lead_days: Number($('#calendar-shipping-days').value),
      industry_labels: $('#calendar-industry-labels').value.split(',').map((value) => value.trim()).filter(Boolean),
      keyword_ids: [...form.querySelectorAll('[name="keyword_ids"]:checked')].map((input) => input.value),
      collection_ids: [...form.querySelectorAll('[name="collection_ids"]:checked')].map((input) => input.value),
      product_idea_ids: [...form.querySelectorAll('[name="product_idea_ids"]:checked')].map((input) => input.value),
    };
    try {
      await requestJson(`/api/v1/seasonal-calendar/${encodeURIComponent(id)}`, {
        method: 'PATCH', body, locale: getLocale(),
      });
      dialog.close(); await load();
      root.querySelector(`[data-event-id="${CSS.escape(id)}"] button`)?.focus();
    } catch (error) { announce(error?.message || label('calendar.error', 'Could not save event planning.'), true); }
  });
  document.addEventListener('trendscout:locale', () => {
    if (document.querySelector('[data-view="calendar"]:not([hidden])')) void load();
  });
  return { load };
}
