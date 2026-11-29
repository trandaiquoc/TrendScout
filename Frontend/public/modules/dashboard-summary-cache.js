const KEY = 'trendscout.dashboard-summary.v1';
const MAX_AGE_MS = 5 * 60 * 1000;
const count = (value) => Number.isSafeInteger(value) && value >= 0 ? value : null;

export function saveDashboardSummary(storage, analytics, now = Date.now()) {
  const totals = analytics?.keyword_totals;
  if (!totals || count(totals.unique) === null || !Number.isFinite(now)) return false;
  const lastFetch = analytics.last_successful_fetch?.created_at || analytics.last_successful_fetch?.fetched_at;
  const value = {
    cachedAt: now,
    unique: count(totals.unique),
    classified: count(totals.classified),
    unclassified: count(totals.unclassified),
    ambiguous: count(totals.ambiguous),
    unknown: count(totals.unknown),
    lastFetch: typeof lastFetch === 'string' && Number.isFinite(Date.parse(lastFetch)) ? lastFetch : null,
  };
  try { storage.setItem(KEY, JSON.stringify(value)); return true; } catch { return false; }
}

export function readDashboardSummary(storage, now = Date.now()) {
  try {
    const value = JSON.parse(storage.getItem(KEY));
    if (!value || !Number.isFinite(value.cachedAt) || !Number.isFinite(now)
        || now < value.cachedAt || now - value.cachedAt > MAX_AGE_MS
        || count(value.unique) === null
        || ['classified', 'unclassified', 'ambiguous', 'unknown'].some(
          (key) => value[key] !== null && count(value[key]) === null,
        )
        || (value.lastFetch !== null && (typeof value.lastFetch !== 'string'
          || !Number.isFinite(Date.parse(value.lastFetch))))) return null;
    return value;
  } catch { return null; }
}
