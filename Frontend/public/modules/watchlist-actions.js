import { requestJson } from './api.js';
import { getLocale, t } from './i18n.js';

export async function followEntity(entityType, entityId, label) {
  const result = await requestJson('/api/v1/watchlist', {
    method: 'POST', locale: getLocale(),
    body: { entity_type: entityType, entity_id: entityId, label },
  });
  document.dispatchEvent(new CustomEvent('trendscout:watchlist-changed', { detail: result }));
  return result;
}

export function watchlistLabel(key, fallback) {
  return t(key) === key ? fallback : t(key);
}
