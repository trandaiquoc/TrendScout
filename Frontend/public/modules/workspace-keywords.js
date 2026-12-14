import { WorkspaceError, queryWorkspaceRecords } from './workspace-storage.js';

const MAX_RECORDS = 5000;

async function readAll(root, type) {
  const items = [];
  let after_id = null;
  do {
    const page = await queryWorkspaceRecords(root, { type, limit: 500, after_id });
    items.push(...page.items);
    if (items.length > MAX_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
    after_id = page.next_after_id;
  } while (after_id !== null);
  return items;
}

function observedDate(record) {
  return String(record.observation_date || record.observed_at || '').slice(0, 10);
}

export async function queryWorkspaceKeywords(root, filters = {}) {
  const keywords = await readAll(root, 'keyword');
  const [memberships, algorithmResults] = await Promise.all([
    filters.collection_ids?.length ? readAll(root, 'collection_membership') : Promise.resolve([]),
    filters.evidence === 'algorithm' || filters.evidence === 'missing'
      ? readAll(root, 'algorithm_result') : Promise.resolve([]),
  ]);
  const algorithmScopes = new Set(algorithmResults.map((item) => typeof item.keyword === 'string'
    ? `${item.data_source_id || item.source_id || ''}\u0000${item.keyword.normalize('NFKC').trim().toLocaleLowerCase('en-US')}` : '').filter(Boolean));
  const collectionKeywordIds = new Set(memberships
    .filter((item) => filters.collection_ids?.includes(item.collection_id))
    .map((item) => item.keyword_id));
  const query = String(filters.query || '').trim().toLocaleLowerCase();
  const classification = String(filters.classification || 'all').toUpperCase();
  let rows = keywords.filter((record) => {
    const date = observedDate(record);
    const recordState = String(filters.state || 'all').toLowerCase();
    const classificationSource = String(record.classification_source || '').toUpperCase();
    if (recordState === 'unassigned' && record.classification_status) return false;
    if (recordState === 'ai' && classificationSource !== 'AI') return false;
    if (recordState === 'manual' && classificationSource !== 'MANUAL') return false;
    if (recordState === 'needs_review' && record.review_status !== 'NEEDS_REVIEW') return false;
    if (recordState === 'excluded' && record.eligible !== 0) return false;
    if (recordState === 'non_topic' && record.classification_status !== 'INELIGIBLE') return false;
    if (query && !`${record.keyword || ''} ${record.source_id || ''} ${record.provider_id || ''}`
      .toLocaleLowerCase().includes(query)) return false;
    if (filters.source && record.source_id !== filters.source) return false;
    if (classification !== 'ALL' && String(record.classification_status || '').toUpperCase() !== classification) return false;
    if (filters.date_from && (!date || date < filters.date_from)) return false;
    if (filters.date_to && (!date || date > filters.date_to)) return false;
    if (filters.topic_category_id
        && !(Array.isArray(record.categories) && record.categories.includes(filters.topic_category_id))) return false;
    if (filters.collection_ids?.length && !collectionKeywordIds.has(record.id)) return false;
    const hasMetric = Boolean(record.evidence && typeof record.evidence === 'object'
      && Object.keys(record.evidence).length);
    if (filters.evidence === 'metric' && !hasMetric) return false;
    const algorithmKey = `${record.source_id || ''}\u0000${String(record.keyword || '').normalize('NFKC').trim().toLocaleLowerCase('en-US')}`;
    const hasAlgorithm = algorithmScopes.has(algorithmKey);
    if (filters.evidence === 'algorithm' && !hasAlgorithm) return false;
    if (filters.evidence === 'missing' && (hasMetric || hasAlgorithm)) return false;
    return true;
  });
  if (filters.sort === 'keyword') {
    rows.sort((a, b) => String(a.keyword || '').localeCompare(String(b.keyword || '')) || a.id.localeCompare(b.id));
  } else {
    rows.sort((a, b) => observedDate(b).localeCompare(observedDate(a)) || a.id.localeCompare(b.id));
  }
  const total = rows.length;
  const limit = Number.isInteger(filters.limit) && filters.limit > 0 && filters.limit <= 100
    ? filters.limit : 25;
  const offset = Number.isInteger(filters.offset) && filters.offset >= 0
    ? Math.min(filters.offset, total) : 0;
  rows = rows.slice(offset, offset + limit);
  return {
    items: rows,
    total,
    next_offset: offset + rows.length < total ? offset + rows.length : null,
  };
}
