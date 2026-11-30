const KEYWORD_ID = /^[a-f0-9]{64}$/i;

export function buildProviderGrowthSummary(items, limit = 5) {
  if (!Array.isArray(items) || !Number.isInteger(limit) || limit < 1) return [];
  const seen = new Set();
  const rows = [];
  for (const item of items) {
    if (!item || typeof item.id !== 'string' || !KEYWORD_ID.test(item.id)
        || seen.has(item.id) || typeof item.keyword !== 'string' || !item.keyword.trim()) continue;
    const evidence = item.evidence;
    if (!evidence || evidence.data_source !== 'GOOGLE_TRENDS'
        || !Array.isArray(evidence.trend_clusters)) continue;
    const cluster = evidence.trend_clusters.find(candidate =>
      candidate?.active === true && Number.isFinite(candidate.increase_percentage));
    if (!cluster) continue;
    seen.add(item.id);
    rows.push({
      id: item.id,
      keyword: item.keyword.trim(),
      observed_at: typeof item.observed_at === 'string' ? item.observed_at : '',
      increase_percentage: cluster.increase_percentage,
    });
  }
  return rows.sort((a, b) =>
    b.increase_percentage - a.increase_percentage
      || b.observed_at.localeCompare(a.observed_at)
      || a.id.localeCompare(b.id)).slice(0, limit);
}
