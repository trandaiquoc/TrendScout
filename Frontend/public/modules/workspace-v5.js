import { requestJson } from './api.js';
import { commitWorkspaceRecords, createWorkspaceRecordReader, WorkspaceError } from './workspace-storage.js';

const MAX_INPUT_ROWS = 15_000;
const MAX_JOIN_RECORDS = 15_000;
const MAX_PAGE_SIZE = 5_000;

function isCalendarDate(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(parsed.valueOf()) && parsed.toISOString().slice(0, 10) === value;
}

async function digestText(text, cryptoImpl) {
  const bytes = await cryptoImpl.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}

function normalizeComparison(value) {
  return typeof value === 'string' ? value.normalize('NFKC').trim().toLocaleLowerCase('en-US') : '';
}

function trendObservation(record) {
  return {
    date: record.date,
    geography: record.geography,
    value: record.value === undefined ? null : record.value,
    source_id: record.source_id,
    metric: record.metric,
    unit: record.unit,
    ...(record.geography_count === undefined ? {} : { geography_count: record.geography_count }),
  };
}

async function readAll(reader, type) {
  const items = [];
  for await (const page of reader.iterate(type, { page_size: MAX_PAGE_SIZE })) {
    items.push(...page.items);
    if (items.length > MAX_JOIN_RECORDS) throw new WorkspaceError('WORKSPACE_V5_INPUT_LIMIT');
  }
  return items;
}

async function forEachSourceObservation(reader, visit) {
  for await (const page of reader.iterateSourceObservationSummaries({ page_size: MAX_PAGE_SIZE })) {
    for (const record of page.items) visit(record);
  }
}

export async function replayWorkspaceV5(root, scope, {
  locale = 'vi', cryptoImpl = globalThis.crypto,
  lockManager = globalThis.navigator?.locks, now = () => new Date(),
} = {}) {
  const { keyword, source_id, metric, unit, analysis_date, top_list_censored = false,
    geography_population_size = null } = scope || {};
  if ([keyword, source_id, metric, unit].some(value => typeof value !== 'string' || !value.trim())
      || !isCalendarDate(analysis_date)
      || typeof top_list_censored !== 'boolean') {
    throw new WorkspaceError('WORKSPACE_V5_SCOPE_INVALID');
  }
  const observationRows = [];
  const reader = await createWorkspaceRecordReader(root, { cryptoImpl });
  const keywords = new Map((await readAll(reader, 'keyword')).map(record => [record.id, record]));
  const existingV5Rows = await readAll(reader, 'observation');
  const sourceSnapshots = await readAll(reader, 'source_snapshot');
  const snapshotModes = new Map(sourceSnapshots.map(record => [record.fetch_id, record.data_mode]));
  const youtubeQueries = await readAll(reader, 'youtube_query');
  const addObservation = (record) => {
    if (record.source_id === source_id && record.metric === metric && record.unit === unit
        && isCalendarDate(record.date) && record.date <= analysis_date
        && typeof record.geography === 'string' && record.geography) {
      observationRows.push({
        id: record.id, source_id: record.source_id, metric: record.metric, unit: record.unit,
        data_source_id: record.data_source_id || record.source_id,
        date: record.date, geography: record.geography,
        value: record.value === undefined ? null : record.value,
        data_mode: record.data_mode,
        ...(record.geography_count === undefined ? {} : { geography_count: record.geography_count }),
        ...(typeof record.keyword === 'string' ? { keyword: record.keyword } : {}),
      });
    }
  };
  existingV5Rows.forEach(addObservation);
  const normalizedKeyword = normalizeComparison(keyword);
  await forEachSourceObservation(reader, record => {
    const recordKeyword = keywords.get(record.keyword_id)?.keyword;
    if (typeof recordKeyword !== 'string') return;
    let mappedSource = record.source_id;
    let mappedMetric = record.metric;
    if (record.source_id === 'google_trends_bulk'
        && ['google_trends_top_terms', 'google_trends_top_rising_terms'].includes(record.provider_metric_source)) {
      mappedSource = record.provider_metric_source;
    } else if (record.source_id === 'wikimedia_pageviews_top_per_country'
        && record.metric === 'views_ceil') {
      mappedMetric = 'pageviews';
    }
    const date = record.observation_date;
    if (mappedSource !== source_id || mappedMetric !== metric || record.unit !== unit
        || !isCalendarDate(date) || date > analysis_date
        || (normalizeComparison(recordKeyword) !== normalizedKeyword && date !== analysis_date)) return;
    addObservation({
      id: record.id, source_id: mappedSource, metric: mappedMetric, unit: record.unit,
      data_source_id: record.source_id, date, geography: record.geography,
      value: record.value, keyword: recordKeyword,
      data_mode: record.data_mode || snapshotModes.get(record.fetch_id),
    });
  });
  for (const record of youtubeQueries) {
    if (!Number.isFinite(record.top?.relative_search_interest)) continue;
    addObservation({
      id: record.id, source_id: record.source_id, metric: 'relative_search_interest',
      data_source_id: record.source_id, unit: 'index_0_100', date: record.observation_date, geography: record.geography,
      value: record.top.relative_search_interest, keyword: record.keyword, data_mode: record.data_mode,
    });
  }
  const matchesMetricProfile = row => row.source_id === source_id
    && row.metric === metric && row.unit === unit;
  const targetRows = observationRows.filter(row => matchesMetricProfile(row)
    && normalizeComparison(row.keyword) === normalizedKeyword);
  const cohortRows = observationRows.filter(row => matchesMetricProfile(row)
    && row.date === analysis_date && typeof row.keyword === 'string');
  if (targetRows.length > MAX_INPUT_ROWS || cohortRows.length > MAX_INPUT_ROWS) {
    throw new WorkspaceError('WORKSPACE_V5_INPUT_LIMIT');
  }
  if (!targetRows.length) throw new WorkspaceError('WORKSPACE_V5_NO_MATCHING_OBSERVATIONS');

  const payload = {
    source_id, keyword, metric, unit, analysis_date,
    observations: targetRows.map(trendObservation),
    cohort_observations: cohortRows.map(row => ({ ...trendObservation(row), keyword: row.keyword })),
    top_list_censored,
    ...(geography_population_size === null ? {} : { geography_population_size }),
  };
  const computation = await requestJson('/api/v1/stateless/algorithms/source-trend-state', {
    method: 'POST', body: payload, locale,
  });
  if (computation.status !== 'COMPLETED' || computation.algorithm_id !== 'source-trend-state'
      || computation.algorithm_version !== '5' || computation.storage !== 'NONE'
      || !computation.result || typeof computation.result !== 'object') {
    throw new WorkspaceError('WORKSPACE_V5_OUTPUT_INVALID');
  }

  const requestHash = await digestText(JSON.stringify(payload), cryptoImpl);
  const id = await digestText(`${requestHash}:source-trend-state:5`, cryptoImpl);
  const inputModes = [...targetRows, ...cohortRows].map(row => row.data_mode);
  const supportedInputModes = new Set(['LIVE', 'SYNTHETIC']);
  const knownInputModes = new Set(inputModes.filter(mode => supportedInputModes.has(mode)));
  const record = {
    type: 'algorithm_result', id,
    schema_version: 1,
    algorithm_id: computation.algorithm_id,
    algorithm_version: computation.algorithm_version,
    run_id: id,
    dataset_id: requestHash,
    source_id, data_source_id: targetRows[0].data_source_id || source_id,
    keyword, metric, unit, analysis_date,
    data_mode: inputModes.some(mode => !supportedInputModes.has(mode)) ? 'UNKNOWN'
      : knownInputModes.size > 1 ? 'MIXED' : knownInputModes.values().next().value || 'UNKNOWN',
    input_observation_ids: targetRows.map(row => row.id),
    cohort_observation_ids: cohortRows.map(row => row.id),
    result: computation.result,
    completed_at: now().toISOString(),
    input_sha256: requestHash,
  };
  const operation_id = (await digestText(`${requestHash}:${record.completed_at}`, cryptoImpl)).slice(0, 32);
  const persisted = await commitWorkspaceRecords(root, {
    puts: [record], operation_id, now: now(), cryptoImpl, lockManager,
  });
  if (!persisted.readback_verified) throw new WorkspaceError('WORKSPACE_V5_READBACK_FAILED');
  return { computation, persisted, record };
}
