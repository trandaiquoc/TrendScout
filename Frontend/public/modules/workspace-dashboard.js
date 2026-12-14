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
  const metricProfiles = new Map();
  const historyBuckets = new Map();
  for (const observation of sourceObservations) {
    const source = observation.source_id;
    const metric = typeof observation.metric === 'string' ? observation.metric : 'UNKNOWN_METRIC';
    const unit = typeof observation.unit === 'string' ? observation.unit : 'UNKNOWN_UNIT';
    if (typeof source !== 'string' || !source.trim()) continue;
    const profileKey = `${source}\u0000${metric}\u0000${unit}`;
    const profile = metricProfiles.get(profileKey) || {
      source_id: source, metric, unit, observations: 0, observed_values: 0,
      unavailable_values: 0, keyword_ids: new Set(), geographies: new Set(),
      first_seen: null, last_seen: null, data_modes: new Set(),
    };
    profile.observations += 1;
    if (typeof observation.value === 'number' && Number.isFinite(observation.value)) profile.observed_values += 1;
    else profile.unavailable_values += 1;
    if (typeof observation.keyword_id === 'string') profile.keyword_ids.add(observation.keyword_id);
    if (typeof observation.geography === 'string') profile.geographies.add(observation.geography);
    if (typeof observation.observation_date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(observation.observation_date)) {
      if (!profile.first_seen || observation.observation_date < profile.first_seen) profile.first_seen = observation.observation_date;
      if (!profile.last_seen || observation.observation_date > profile.last_seen) profile.last_seen = observation.observation_date;
      const historyKey = `${source}\u0000${metric}\u0000${unit}\u0000${observation.observation_date}`;
      const history = historyBuckets.get(historyKey) || {
        source, metric, unit, observation_date: observation.observation_date, observed: 0, unavailable: 0,
      };
      if (typeof observation.value === 'number' && Number.isFinite(observation.value)) history.observed += 1;
      else history.unavailable += 1;
      historyBuckets.set(historyKey, history);
    }
    if (typeof observation.data_mode === 'string') profile.data_modes.add(observation.data_mode);
    metricProfiles.set(profileKey, profile);
  }
  const algorithmCounts = new Map();
  for (const record of algorithmResults) {
    const algorithmId = typeof record.algorithm_id === 'string' ? record.algorithm_id : 'UNKNOWN_ALGORITHM';
    const resultStatus = record.result?.status || record.status || 'UNKNOWN';
    const key = `${algorithmId}\u0000${resultStatus}`;
    algorithmCounts.set(key, (algorithmCounts.get(key) || 0) + 1);
  }
  const keywordTotals = {
    unique: keywords.length,
    classified: keywords.filter(item => String(item.classification_status || '').toUpperCase() === 'CLASSIFIED').length,
    ambiguous: keywords.filter(item => String(item.classification_status || '').toUpperCase() === 'AMBIGUOUS').length,
    unknown: keywords.filter(item => String(item.classification_status || '').toUpperCase() === 'UNKNOWN').length,
    unclassified: keywords.filter(item => !item.classification_status).length,
  };
  const keywordDatesBySource = new Map();
  for (const keyword of keywords) {
    const source = keyword.source_id;
    const date = keyword.observation_date || keyword.observed_at;
    if (typeof source !== 'string' || typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
    const value = keywordDatesBySource.get(source) || { first_seen: date, last_seen: date };
    if (date < value.first_seen) value.first_seen = date;
    if (date > value.last_seen) value.last_seen = date;
    keywordDatesBySource.set(source, value);
  }
  const sourceVolume = [...sourceCounts.entries()].map(([source, records]) => ({
    source, keywords: records,
    first_seen: keywordDatesBySource.get(source)?.first_seen || null,
    last_seen: keywordDatesBySource.get(source)?.last_seen || null,
  })).sort((a, b) => a.source.localeCompare(b.source));
  const coverageBySource = new Map();
  for (const item of sourceObservations) {
    if (typeof item.source_id !== 'string' || typeof item.keyword_id !== 'string') continue;
    const current = coverageBySource.get(item.source_id) || {
      source: item.source_id, keywords: 0, first_seen: null, last_seen: null, keyword_ids: new Set(),
    };
    current.keyword_ids.add(item.keyword_id);
    const date = item.observation_date;
    if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
      if (!current.first_seen || date < current.first_seen) current.first_seen = date;
      if (!current.last_seen || date > current.last_seen) current.last_seen = date;
    }
    coverageBySource.set(item.source_id, current);
  }
  const multiSourceCoverage = [...coverageBySource.values()].map(({ keyword_ids, ...item }) => ({
    ...item, keywords: keyword_ids.size,
  }));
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
    keyword_totals: keywordTotals,
    source_volume: sourceVolume,
    metric_profiles: [...metricProfiles.values()].map(({ keyword_ids, geographies, data_modes, ...item }) => ({
      ...item, keyword_count: keyword_ids.size, geography_count: geographies.size,
      data_modes: [...data_modes].sort(),
    })).sort((a, b) => `${a.source_id}\u0000${a.metric}\u0000${a.unit}`
      .localeCompare(`${b.source_id}\u0000${b.metric}\u0000${b.unit}`)),
    observations_over_time: [...historyBuckets.values()].sort((a, b) =>
      a.observation_date.localeCompare(b.observation_date) || a.source.localeCompare(b.source)
        || a.metric.localeCompare(b.metric) || a.unit.localeCompare(b.unit)),
    algorithm_distribution: [...algorithmCounts.entries()].map(([key, count]) => {
      const [algorithm_id, status] = key.split('\u0000');
      return { algorithm_id, status, count };
    }).sort((a, b) => a.algorithm_id.localeCompare(b.algorithm_id) || a.status.localeCompare(b.status)),
    algorithm_effectiveness: { status: 'NOT_YET_EVALUATED' },
    source_operations: sortedFetchRuns,
    multi_source_coverage: {
      status: multiSourceCoverage.length < 2 ? 'INSUFFICIENT_SOURCES' : 'RECORDED',
      sources: multiSourceCoverage.sort((a, b) => a.source.localeCompare(b.source)),
    },
    keywords,
    collections,
    memberships,
    product_ideas: productIdeas,
    fetch_runs: sortedFetchRuns,
  };
}
