import { requestJson } from './api.js';
import { commitWorkspaceRecords, queryWorkspaceRecords, WorkspaceError } from './workspace-storage.js';

const MAX_INPUT_ROWS = 2048;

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
  let after_id = null;
  do {
    const page = await queryWorkspaceRecords(root, {
      type: 'observation', limit: 500, after_id, cryptoImpl,
    });
    for (const record of page.items) {
      if (record.source_id === source_id && record.metric === metric && record.unit === unit
          && isCalendarDate(record.date) && record.date <= analysis_date
          && typeof record.geography === 'string' && record.geography) {
        observationRows.push({
          id: record.id,
          source_id: record.source_id,
          metric: record.metric,
          unit: record.unit,
          date: record.date,
          geography: record.geography,
          value: record.value === undefined ? null : record.value,
          ...(record.geography_count === undefined ? {} : { geography_count: record.geography_count }),
          ...(typeof record.keyword === 'string' ? { keyword: record.keyword } : {}),
        });
      }
    }
    if (observationRows.length > MAX_INPUT_ROWS * 2) throw new WorkspaceError('WORKSPACE_V5_INPUT_LIMIT');
    after_id = page.next_after_id;
  } while (after_id !== null);

  const normalizedKeyword = normalizeComparison(keyword);
  const targetRows = observationRows.filter(row => normalizeComparison(row.keyword) === normalizedKeyword);
  const cohortRows = observationRows.filter(row => row.date === analysis_date && typeof row.keyword === 'string');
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
  if (computation.status !== 'COMPLETED' || computation.algorithm_version !== '5'
      || !computation.result || typeof computation.result !== 'object') {
    throw new WorkspaceError('WORKSPACE_V5_OUTPUT_INVALID');
  }

  const requestHash = await digestText(JSON.stringify(payload), cryptoImpl);
  const id = await digestText(`${requestHash}:source-trend-state:5`, cryptoImpl);
  const record = {
    type: 'algorithm_result', id,
    schema_version: 1,
    algorithm_id: computation.algorithm_id,
    algorithm_version: computation.algorithm_version,
    run_id: id,
    dataset_id: requestHash,
    source_id, keyword, metric, unit, analysis_date,
    input_observation_ids: targetRows.map(row => row.id),
    cohort_observation_ids: cohortRows.map(row => row.id),
    result: computation.result,
    completed_at: now().toISOString(),
    input_sha256: requestHash,
  };
  const operation_id = requestHash.slice(0, 32);
  const persisted = await commitWorkspaceRecords(root, {
    puts: [record], operation_id, now: now(), cryptoImpl, lockManager,
  });
  if (!persisted.readback_verified) throw new WorkspaceError('WORKSPACE_V5_READBACK_FAILED');
  return { computation, persisted, record };
}
