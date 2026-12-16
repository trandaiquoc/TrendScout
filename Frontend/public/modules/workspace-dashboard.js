import { createWorkspaceRecordReader, registerWorkspaceCacheInvalidator } from './workspace-storage.js';

const PAGE_SIZE = 5000;
let summariesInFlight = new WeakMap();
let summariesByWorkspace = new WeakMap();
let summaryVersions = new WeakMap();
let summaryEpoch = 0;

registerWorkspaceCacheInvalidator(root => {
  if (root) {
    summariesInFlight.delete(root);
    summariesByWorkspace.delete(root);
    summaryVersions.set(root, (summaryVersions.get(root) || 0) + 1);
    return;
  }
  summariesInFlight = new WeakMap();
  summariesByWorkspace = new WeakMap();
  summaryVersions = new WeakMap();
  summaryEpoch += 1;
});

async function readAll(reader, type) {
  const items = [];
  for await (const page of reader.iterate(type, { page_size: PAGE_SIZE })) {
    items.push(...page.items);
  }
  return items;
}

async function forEachWorkspaceRecord(reader, type, visit) {
  const pages = type === 'source_observation'
    ? reader.iterateSourceObservationSummaries({ page_size: PAGE_SIZE })
    : reader.iterate(type, { page_size: PAGE_SIZE });
  for await (const page of pages) {
    for (const item of page.items) visit(item);
  }
}

async function buildWorkspaceSummary(root) {
  const reader = await createWorkspaceRecordReader(root);
  const [keywords, collections, memberships, productIdeas, algorithmResults, reports, imports,
    aiJobs, fetchRuns] = await Promise.all([
    readAll(reader, 'keyword'),
    readAll(reader, 'collection'),
    readAll(reader, 'collection_membership'),
    readAll(reader, 'product_idea'),
    readAll(reader, 'algorithm_result'),
    readAll(reader, 'report'),
    readAll(reader, 'youtube_import'),
    readAll(reader, 'ai_job'),
    readAll(reader, 'fetch_run'),
  ]);
  const sourceCounts = new Map();
  for (const record of keywords) {
    const source = typeof record.source_id === 'string' && record.source_id.trim()
      ? record.source_id : 'UNKNOWN_SOURCE';
    sourceCounts.set(source, (sourceCounts.get(source) || 0) + 1);
  }
  const observationsBySource = new Map();
  const latestCollectedAtBySource = new Map();
  const metricProfiles = new Map();
  const historyBuckets = new Map();
  const coverageBySource = new Map();
  let sourceObservationCount = 0;
  await forEachWorkspaceRecord(reader, 'source_observation', observation => {
    sourceObservationCount += 1;
    const source = observation.source_id;
    if (typeof source !== 'string' || !source.trim()) return;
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
    const metric = typeof observation.metric === 'string' ? observation.metric : 'UNKNOWN_METRIC';
    const unit = typeof observation.unit === 'string' ? observation.unit : 'UNKNOWN_UNIT';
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
    const date = observation.observation_date;
    if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
      if (!profile.first_seen || date < profile.first_seen) profile.first_seen = date;
      if (!profile.last_seen || date > profile.last_seen) profile.last_seen = date;
      const historyKey = `${source}\u0000${metric}\u0000${unit}\u0000${date}`;
      const history = historyBuckets.get(historyKey) || {
        source, metric, unit, observation_date: date, observed: 0, unavailable: 0,
      };
      if (typeof observation.value === 'number' && Number.isFinite(observation.value)) history.observed += 1;
      else history.unavailable += 1;
      historyBuckets.set(historyKey, history);
    }
    if (typeof observation.data_mode === 'string') profile.data_modes.add(observation.data_mode);
    metricProfiles.set(profileKey, profile);
    if (typeof observation.keyword_id === 'string') {
      const coverage = coverageBySource.get(source) || {
        source, keywords: 0, first_seen: null, last_seen: null, keyword_ids: new Set(),
      };
      coverage.keyword_ids.add(observation.keyword_id);
      if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
        if (!coverage.first_seen || date < coverage.first_seen) coverage.first_seen = date;
        if (!coverage.last_seen || date > coverage.last_seen) coverage.last_seen = date;
      }
      coverageBySource.set(source, coverage);
    }
  });
  const sortedFetchRuns = fetchRuns.sort((a, b) => String(b.run_at || b.completed_at || b.started_at || '')
    .localeCompare(String(a.run_at || a.completed_at || a.started_at || '')));
  const recommendationJobs = aiJobs.filter(job => job.task === 'recommendations');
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
    source_observation_count: sourceObservationCount,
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
      geographies: [...geographies].sort(), data_modes: [...data_modes].sort(),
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

export function summarizeWorkspace(root) {
  if (!root || (typeof root !== 'object' && typeof root !== 'function')) {
    return Promise.reject(new TypeError('Workspace root is required'));
  }
  const cachedSummary = summariesByWorkspace.get(root);
  if (cachedSummary) return Promise.resolve(cachedSummary);
  const pending = summariesInFlight.get(root);
  if (pending) return pending;
  const version = summaryVersions.get(root) || 0;
  const epoch = summaryEpoch;
  const request = buildWorkspaceSummary(root).then(summary => {
    if ((summaryVersions.get(root) || 0) !== version || summaryEpoch !== epoch) {
      if (summariesInFlight.get(root) === request) summariesInFlight.delete(root);
      return summarizeWorkspace(root);
    }
    summariesByWorkspace.set(root, summary);
    return summary;
  }).finally(() => {
    if (summariesInFlight.get(root) === request) summariesInFlight.delete(root);
  });
  summariesInFlight.set(root, request);
  return request;
}
