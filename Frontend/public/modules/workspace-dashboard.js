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

export async function summarizeWorkspace(root) {
  const [keywords, collections, memberships, productIdeas, algorithmResults, reports, imports,
    aiJobs, fetchRuns, sourceObservations] = await Promise.all([
    readAll(root, 'keyword'),
    readAll(root, 'collection'),
    readAll(root, 'collection_membership'),
    readAll(root, 'product_idea'),
    readAll(root, 'algorithm_result'),
    readAll(root, 'report'),
    readAll(root, 'youtube_import'),
    readAll(root, 'ai_job'),
    readAll(root, 'fetch_run'),
    readAll(root, 'source_observation'),
  ]);
  const sourceCounts = new Map();
  for (const record of keywords) {
    const source = typeof record.source_id === 'string' && record.source_id.trim()
      ? record.source_id : 'UNKNOWN_SOURCE';
    sourceCounts.set(source, (sourceCounts.get(source) || 0) + 1);
  }
  const observationsBySource = new Map();
  const latestCollectedAtBySource = new Map();
  for (const observation of sourceObservations) {
    if (typeof observation.source_id !== 'string' || !observation.source_id.trim()) continue;
    const current = observationsBySource.get(observation.source_id) || {
      source_id: observation.source_id, records: 0, latest_observation_date: null,
      latest_collected_at: null, data_modes: [],
    };
    current.records += 1;
    if (typeof observation.observation_date === 'string'
        && (!current.latest_observation_date || observation.observation_date > current.latest_observation_date)) {
      current.latest_observation_date = observation.observation_date;
    }
    const collectedAt = typeof observation.collected_at === 'string'
      ? Date.parse(observation.collected_at) : Number.NaN;
    if (Number.isFinite(collectedAt)
        && (!latestCollectedAtBySource.has(observation.source_id)
          || collectedAt > latestCollectedAtBySource.get(observation.source_id))) {
      current.latest_collected_at = observation.collected_at;
      latestCollectedAtBySource.set(observation.source_id, collectedAt);
    }
    if (typeof observation.data_mode === 'string' && !current.data_modes.includes(observation.data_mode)) {
      current.data_modes.push(observation.data_mode);
    }
    observationsBySource.set(observation.source_id, current);
  }
  const sortedFetchRuns = fetchRuns.sort((a, b) => String(b.run_at || b.completed_at || b.started_at || '')
    .localeCompare(String(a.run_at || a.completed_at || a.started_at || '')));
  const recommendationJobs = aiJobs.filter(job => job.task === 'recommendations');
  return {
    keyword_count: keywords.length,
    collection_count: collections.length,
    membership_count: memberships.length,
    product_idea_count: productIdeas.length,
    algorithm_result_count: algorithmResults.length,
    report_count: reports.length + recommendationJobs.length,
    recommendation_job_count: recommendationJobs.length,
    classification_job_count: aiJobs.filter(job => job.task === 'classification').length,
    youtube_import_count: imports.length,
    fetch_run_count: fetchRuns.length,
    latest_fetch: sortedFetchRuns[0] || null,
    source_observation_count: sourceObservations.length,
    source_observation_counts: [...observationsBySource.values()]
      .map(item => ({ ...item, data_modes: item.data_modes.sort() }))
      .sort((a, b) => a.source_id.localeCompare(b.source_id)),
    source_counts: [...sourceCounts.entries()]
      .map(([source_id, records]) => ({ source_id, records }))
      .sort((a, b) => a.source_id.localeCompare(b.source_id)),
    keywords,
    collections,
    memberships,
    product_ideas: productIdeas,
    fetch_runs: sortedFetchRuns,
  };
}
