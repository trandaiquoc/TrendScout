import { requestJson } from './api.js';
import { WorkspaceError, commitWorkspaceRecords, queryWorkspaceRecords,
  validateWorkspaceRecordBatch } from './workspace-storage.js';
import { getLocale } from './i18n.js';

const SOURCES = new Set(['google_trends_bulk', 'wikimedia_pageviews_top_per_country']);
const TERMINAL = new Set(['COMPLETED', 'PARTIAL', 'FAILED', 'ABORTED', 'EXPIRED']);
const MAX_CHUNK_BYTES = 3_500_000;

function id(prefix, value) {
  return crypto.subtle.digest('SHA-256', new TextEncoder().encode(value)).then(bytes => {
    const digest = [...new Uint8Array(bytes)].map(byte => byte.toString(16).padStart(2, '0')).join('');
    return `${prefix}-${digest.slice(0, 32)}`;
  });
}

function randomOperationId() {
  return crypto.randomUUID().replaceAll('-', '');
}

async function commit(root, puts, deletes = []) {
  const result = await commitWorkspaceRecords(root, {
    puts, deletes, operation_id: randomOperationId(),
  });
  if (!result.readback_verified) throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
  return result;
}

function stableTime(value, fallback) {
  return typeof value === 'string' && Number.isFinite(Date.parse(value)) ? value : fallback;
}

function providerObservationDate(value) {
  if (typeof value !== 'string' || !value.trim()) {
    return { date: null, quality_flag: 'OBSERVATION_DATE_UNAVAILABLE' };
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const parsed = new Date(`${value}T00:00:00.000Z`);
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value
      ? { date: value, quality_flag: null }
      : { date: null, quality_flag: 'INVALID_PROVIDER_OBSERVATION_DATE' };
  }
  const parsed = Date.parse(value);
  return Number.isFinite(parsed)
    ? { date: new Date(parsed).toISOString().slice(0, 10), quality_flag: null }
    : { date: null, quality_flag: 'INVALID_PROVIDER_OBSERVATION_DATE' };
}

function withDateQuality(flags, date) {
  return [...(Array.isArray(flags) ? flags : []), ...(date.quality_flag ? [date.quality_flag] : [])];
}

function sourceMetric(sourceId, item) {
  if (sourceId === 'wikimedia_pageviews_top_per_country') {
    return { metric: 'views_ceil', unit: 'approx_pageviews_upper_bound', value: item.views_ceil };
  }
  return {};
}

async function googleObservations(item, keywordId, sourceId, fetchId, collectedAt, dataMode) {
  const observations = [];
  const datasets = item.google_trends_datasets && typeof item.google_trends_datasets === 'object'
    ? item.google_trends_datasets : {};
  for (const [datasetId, dataset] of Object.entries(datasets)) {
    for (const point of dataset.historical_weekly_scores || []) {
      if (!point || typeof point.week !== 'string') continue;
      const observedDate = providerObservationDate(point.week);
      const signalId = `history:${datasetId}:${point.week}`;
      const observationId = await id('obs', `${fetchId}\n${sourceId}\n${item.canonical_keyword_identity}\n${signalId}`);
      observations.push({
        type: 'source_observation', id: observationId,
        source_id: sourceId, provider_id: 'google_trends_public_bigquery',
        data_mode: dataMode,
        provider_metric_source: datasetId, keyword_id: keywordId, fetch_id: fetchId,
        geography: 'US', geography_scope: 'US_DMA_AGGREGATE',
        observation_date: observedDate.date, collected_at: collectedAt,
        metric: 'relative_search_interest', unit: 'index_0_100',
        value: Number.isFinite(point.mean_relative_interest) ? point.mean_relative_interest : null,
        provider_evidence: point,
        quality_flags: withDateQuality([], observedDate),
        source_url: 'https://console.cloud.google.com/marketplace/product/bigquery-public-data/google-trends',
      });
    }
    for (const point of dataset.current_dma_observations || []) {
      if (!point || !point.dma_id) continue;
      const period = point.observation_week || dataset.latest_observation_week || null;
      const observedDate = providerObservationDate(period);
      const signalId = `dma:${datasetId}:${point.dma_id}:${period || 'undated'}`;
      const observationId = await id('obs', `${fetchId}\n${sourceId}\n${item.canonical_keyword_identity}\n${signalId}`);
      observations.push({
        type: 'source_observation', id: observationId,
        source_id: sourceId, provider_id: 'google_trends_public_bigquery',
        data_mode: dataMode,
        provider_metric_source: datasetId, keyword_id: keywordId, fetch_id: fetchId,
        geography: `DMA:${point.dma_id}`, geography_scope: 'US_DMA',
        observation_date: observedDate.date, collected_at: collectedAt,
        metric: 'relative_search_interest', unit: 'index_0_100',
        value: Number.isFinite(point.score) ? point.score : null,
        provider_rank: Number.isFinite(point.rank) ? point.rank : null,
        increase_percentage: Number.isFinite(point.percent_gain) ? point.percent_gain : null,
        provider_evidence: point,
        quality_flags: withDateQuality([], observedDate),
        source_url: 'https://console.cloud.google.com/marketplace/product/bigquery-public-data/google-trends',
      });
    }
  }
  for (const cluster of item.trend_clusters || []) {
    const published = cluster.rss_published_at;
    const observedDate = providerObservationDate(published);
    const signalId = `rss:${cluster.trend_cluster_id || cluster.source_item_url || published || 'undated'}`;
    const observationId = await id('obs', `${fetchId}\n${sourceId}\n${item.canonical_keyword_identity}\n${signalId}`);
    observations.push({
      type: 'source_observation', id: observationId,
      source_id: sourceId, provider_id: 'google_trends_rss',
      data_mode: dataMode,
      keyword_id: keywordId, fetch_id: fetchId,
      geography: 'US', geography_scope: 'PROVIDER_FEED_REGION',
      observation_date: observedDate.date, collected_at: collectedAt,
      metric: 'approx_traffic_bucket', unit: 'provider_display_bucket', value: null,
      provider_display_value: cluster.search_volume_display ?? null,
      provider_evidence: cluster,
      quality_flags: withDateQuality(['LIMITED_FEED_SAMPLE', 'TRAFFIC_BUCKET_NOT_SEARCH_VOLUME'], observedDate),
      source_url: cluster.source_item_url || 'https://trends.google.com/trending/rss?geo=US',
    });
  }
  return observations;
}

async function workspaceSourceRecords(source, fetchId, startedAt, dataMode) {
  const sourceId = source.source_id;
  if (!SOURCES.has(sourceId)) throw new WorkspaceError('WORKSPACE_FETCH_SOURCE_INVALID');
  const records = Array.isArray(source.records) ? source.records : [];
  const collectedAt = stableTime(source.fetched_at, startedAt);
  const snapshotId = `snapshot-${fetchId}-${sourceId}`;
  const keywords = [];
  const keywordIds = new Set();
  const observations = [];
  for (const item of records) {
    const keyword = typeof item.canonical_keyword === 'string'
      ? item.canonical_keyword : typeof item.article_display === 'string' ? item.article_display : '';
    if (!keyword.trim()) continue;
    const canonical = item.canonical_keyword_identity || keyword.normalize('NFKC').trim().toLocaleLowerCase();
    const keywordId = await id('keyword', `${sourceId}\n${canonical}`);
    const evidence = sourceMetric(sourceId, item);
    const date = providerObservationDate(item.observation_date || item.observation_week || item.refresh_date);
    const base = {
      type: 'keyword', id: keywordId, keyword,
      data_mode: dataMode,
      source_id: sourceId,
      provider_id: sourceId === 'wikimedia_pageviews_top_per_country'
        ? 'wikimedia_aqs' : 'google_trends_public_bigquery',
      geography: sourceId === 'wikimedia_pageviews_top_per_country' ? 'US' : 'US',
      observation_date: date.date,
      collected_at: stableTime(item.fetched_at, collectedAt),
      fetch_id: fetchId, source_snapshot_id: snapshotId,
      source_url: item.source_url || null,
      evidence: { ...evidence, provider_record: item },
      quality_flags: withDateQuality(item.quality_flags, date),
    };
    // A source can return multiple observations for one canonical keyword
    // (for example the same Wikimedia page in different projects). Keep one
    // workspace keyword record while retaining every project-level observation.
    if (!keywordIds.has(keywordId)) {
      keywordIds.add(keywordId);
      keywords.push(base);
    }
    if (sourceId === 'wikimedia_pageviews_top_per_country') {
      const observationScope = [item.project, item.article_original]
        .map(value => typeof value === 'string' ? value.normalize('NFKC').trim() : '')
        .join('\n');
      const observationId = await id('obs', `${fetchId}\n${sourceId}\n${canonical}\n${date || 'undated'}\n${observationScope}`);
      observations.push({
        type: 'source_observation', id: observationId, source_id: sourceId,
        provider_id: 'wikimedia_aqs', keyword_id: keywordId, fetch_id: fetchId,
        data_mode: dataMode,
        geography: 'US', geography_scope: item.country_scope || 'US_TOP_PAGES',
        observation_date: date.date, collected_at: stableTime(item.fetched_at, collectedAt),
        metric: 'views_ceil', unit: 'approx_pageviews_upper_bound',
        value: Number.isFinite(item.views_ceil) ? item.views_ceil : null,
        provider_rank: Number.isFinite(item.provider_rank) ? item.provider_rank : null,
        project: item.project || null, article: item.article_original || null,
        source_url: item.source_url || null,
        quality_flags: withDateQuality(item.quality_flags, date),
      });
    } else {
      observations.push(...await googleObservations(
        item, keywordId, sourceId, fetchId, collectedAt, dataMode,
      ));
    }
  }
  const sourceSnapshot = {
    type: 'source_snapshot', id: snapshotId, source_id: sourceId,
    provider_id: sourceId === 'wikimedia_pageviews_top_per_country'
      ? 'wikimedia_aqs'
      : source.coverage?.provider_scope === 'BIGQUERY_ONLY'
        ? 'google_trends_public_bigquery' : 'google_trends_public_bigquery+google_trends_rss',
    data_mode: dataMode, geography: 'US',
    fetch_status: source.status, collected_at: collectedAt,
    item_count: source.record_count ?? records.length,
    rejected_count: source.coverage?.rejected_record_count ?? 0,
    request_count: source.provider_request_count ?? null,
    quality_flags: Array.isArray(source.quality_flags) ? [...source.quality_flags] : [],
    coverage: source.coverage || {},
    source_manifest: source.source_manifest || null,
  };
  return { sourceSnapshot, keywords, observations };
}

function batchBySize(records) {
  const batches = [];
  let batch = [];
  let bytes = 2;
  for (const record of records) {
    const size = new TextEncoder().encode(JSON.stringify(record)).length + (batch.length ? 1 : 0);
    if (size > MAX_CHUNK_BYTES) throw new WorkspaceError('WORKSPACE_RECORD_TOO_LARGE');
    if (batch.length && (batch.length >= 1000 || bytes + size > MAX_CHUNK_BYTES)) {
      batches.push(batch);
      batch = [];
      bytes = 2;
    }
    batch.push(record);
    bytes += size;
  }
  if (batch.length) batches.push(batch);
  return batches;
}

export async function persistWorkspaceFetchResult(root, result, fetchId, startedAt) {
  if (!result || typeof result !== 'object') {
    throw new WorkspaceError('WORKSPACE_FETCH_RESPONSE_INVALID');
  }
  const sources = result.sources;
  if (!TERMINAL.has(String(result.status || '').toUpperCase())
      || !['LIVE', 'SYNTHETIC'].includes(result.data_mode)
      || !Array.isArray(sources)
      || new Set(sources.filter(source => source && typeof source === 'object')
        .map(source => source.source_id)).size !== sources.length
      || sources.some(source => !source || typeof source !== 'object' || Array.isArray(source)
        || !SOURCES.has(source.source_id) || typeof source.status !== 'string'
        || (source.records !== undefined && !Array.isArray(source.records))
        || (source.record_count !== undefined
          && (!Number.isInteger(source.record_count) || source.record_count < 0))
        || source.data_mode && source.data_mode !== result.data_mode)) {
    throw new WorkspaceError('WORKSPACE_FETCH_RESPONSE_INVALID');
  }
  const dataMode = result.data_mode;
  const manifest = [];
  const run = {
    type: 'fetch_run', id: fetchId, fetch_id: fetchId,
    run_type: 'FETCH', status: 'PROCESSING', outcome_status: 'PROCESSING',
    data_mode: dataMode, mode: dataMode,
    sources: sources.map(source => source.source_id),
    source_ids: sources.map(source => source.source_id),
    quality_flags: [...new Set(sources.flatMap(source => (
      Array.isArray(source.quality_flags) ? source.quality_flags : []
    )))],
    started_at: startedAt, run_at: startedAt, observation_start: null, observation_end: null,
    source_snapshot_ids: [], source_manifest: [], received_record_count: 0,
    retained_record_count: 0, request_count: 0,
    ...(result.provider_scope === 'BIGQUERY_ONLY'
      ? { provider_scope: result.provider_scope } : {}),
  };

  // Fully map and validate the terminal response before publishing a PROCESSING receipt.
  // Deterministic response errors must not leave a run that can only fail on every resume.
  const preparedSources = [];
  const identities = new Set();
  for (const source of sources) {
    const mapped = await workspaceSourceRecords(source, fetchId, startedAt, dataMode);
    const rows = [mapped.sourceSnapshot, ...mapped.keywords, ...mapped.observations];
    const batches = batchBySize(rows);
    for (const record of rows) {
      const identity = `${record.type}\u0000${record.id}`;
      if (identities.has(identity)) throw new WorkspaceError('DUPLICATE_RECORD_IDENTITY');
      identities.add(identity);
    }
    for (const batch of batches) validateWorkspaceRecordBatch(batch);
    preparedSources.push({ source, mapped, batches });
  }

  await commit(root, [run]);
  let totalRecords = 0;
  let receivedRecords = 0;
  let providerRequests = 0;
  const snapshots = [];
  for (const { source, mapped, batches } of preparedSources) {
    snapshots.push(mapped.sourceSnapshot);
    for (const batch of batches) {
      await commit(root, batch);
    }
    totalRecords += mapped.keywords.length;
    receivedRecords += Number.isInteger(source.record_count) && source.record_count >= 0
      ? source.record_count : (Array.isArray(source.records) ? source.records.length : 0);
    if (Number.isInteger(source.provider_request_count)) providerRequests += source.provider_request_count;
    manifest.push({
      source_id: source.source_id, status: source.status,
      record_count: Number.isInteger(source.record_count) && source.record_count >= 0
        ? source.record_count : mapped.keywords.length,
      coverage: source.coverage || {},
      source_snapshot_id: mapped.sourceSnapshot.id,
      error_code: source.error_code || null,
      quality_flags: Array.isArray(source.quality_flags) ? [...source.quality_flags] : [],
    });
  }
  const completedAt = stableTime(result.completed_at, new Date().toISOString());
  Object.assign(run, {
    status: result.status, outcome_status: result.status,
    completed_at: completedAt, run_at: completedAt,
    processed: totalRecords, available: receivedRecords,
    received_record_count: receivedRecords,
    retained_record_count: totalRecords, retained_keyword_count: totalRecords,
    request_count: providerRequests, source_manifest: manifest,
    source_snapshot_ids: snapshots.map(snapshot => snapshot.id),
  });
  await commit(root, [run]);
  return { ...result, fetch_id: fetchId, stored_record_count: totalRecords };
}

async function pollWorkspaceFetch(root, fetchId, startedAt, {
  locale = getLocale(), pollMs = 1200, maxPolls = 250, request = requestJson,
  sleep = milliseconds => new Promise(resolve => globalThis.setTimeout(resolve, milliseconds)),
  fallbackDataMode = 'LIVE',
} = {}) {
  if (!Number.isInteger(pollMs) || pollMs < 250 || pollMs > 10_000
      || !Number.isInteger(maxPolls) || maxPolls < 1 || maxPolls > 600) {
    throw new WorkspaceError('WORKSPACE_FETCH_OPTIONS_INVALID');
  }
  for (let attempt = 0; attempt < maxPolls; attempt += 1) {
    const result = await request(`/api/v1/local-workspace/fetches/${fetchId}`, {
      locale, timeoutMs: 25_000,
    });
    if (result?.terminal === true || TERMINAL.has(String(result?.status || '').toUpperCase())) {
      return persistWorkspaceFetchResult(root, {
        ...result,
        data_mode: ['LIVE', 'SYNTHETIC'].includes(result.data_mode) ? result.data_mode : fallbackDataMode,
      }, fetchId, startedAt);
    }
    await sleep(pollMs);
  }
  throw new WorkspaceError('WORKSPACE_FETCH_STATUS_PENDING', `Fetch ${fetchId} remains available in Run History`);
}

export async function resumeWorkspaceFetchIntoWorkspace(root, fetchId, options = {}) {
  if (typeof fetchId !== 'string' || !/^[a-f0-9]{32}$/.test(fetchId)) {
    throw new WorkspaceError('WORKSPACE_FETCH_RUN_NOT_FOUND');
  }
  let after_id = null;
  let run = null;
  do {
    const page = await queryWorkspaceRecords(root, { type: 'fetch_run', limit: 500, after_id });
    run = page.items.find(item => (item.fetch_id || item.id) === fetchId) || run;
    after_id = page.next_after_id;
  } while (after_id !== null && !run);
  if (!run || run.run_type !== 'FETCH') {
    throw new WorkspaceError('WORKSPACE_FETCH_RUN_NOT_RESUMABLE');
  }
  if (String(run.status).toUpperCase() === 'SUBMITTING'
      && /^[a-f0-9]{32}$/.test(run.idempotency_key || '')) {
    return submitPendingWorkspaceFetch(root, run, options);
  }
  if (!['PROCESSING', 'QUEUED', 'RUNNING'].includes(String(run.status).toUpperCase())) {
    throw new WorkspaceError('WORKSPACE_FETCH_RUN_NOT_RESUMABLE');
  }
  return pollWorkspaceFetch(root, fetchId, run.started_at || run.run_at, {
    fallbackDataMode: run.data_mode || 'LIVE', ...options,
  });
}

async function submitPendingWorkspaceFetch(root, pending, {
  locale = getLocale(), pollMs = 1200, maxPolls = 250, request = requestJson,
  providerScope = pending.provider_scope || null,
  sleep = milliseconds => new Promise(resolve => globalThis.setTimeout(resolve, milliseconds)),
} = {}) {
  const accepted = await request('/api/v1/local-workspace/fetches', {
    method: 'POST', body: { idempotency_key: pending.idempotency_key,
      ...(providerScope === 'BIGQUERY_ONLY' ? { provider_scope: providerScope } : {}) },
    locale, timeoutMs: 25_000,
  });
  if (!accepted || !/^[a-f0-9]{32}$/.test(accepted.fetch_id || '')
      || accepted.data_mode !== 'LIVE' || !['QUEUED', 'RUNNING', 'COMPLETED', 'PARTIAL', 'FAILED'].includes(accepted.status)
      || !Array.isArray(accepted.sources) || accepted.sources.some(source => !SOURCES.has(source))) {
    throw new WorkspaceError('WORKSPACE_FETCH_RESPONSE_INVALID');
  }
  const fetchId = accepted.fetch_id;
  const run = {
    ...pending, id: fetchId, fetch_id: fetchId, status: accepted.status,
    outcome_status: accepted.status, data_mode: 'LIVE', mode: 'LIVE',
    sources: accepted.sources, source_ids: accepted.sources,
    ...(accepted.provider_scope === 'BIGQUERY_ONLY'
      ? { provider_scope: accepted.provider_scope } : {}),
    source_manifest: [], source_snapshot_ids: [], received_record_count: 0,
    retained_record_count: 0,
  };
  await commit(root, [run], fetchId === pending.id ? [] : [{ type: 'fetch_run', id: pending.id }]);
  return pollWorkspaceFetch(root, fetchId, pending.started_at || pending.run_at, {
    locale, pollMs, maxPolls, request, sleep, fallbackDataMode: accepted.data_mode,
  });
}

export async function fetchSourcesIntoWorkspace(root, {
  locale = getLocale(), pollMs = 1200, maxPolls = 250, request = requestJson,
  providerScope = null,
  sleep = milliseconds => new Promise(resolve => globalThis.setTimeout(resolve, milliseconds)),
} = {}) {
  if (!Number.isInteger(pollMs) || pollMs < 250 || pollMs > 10_000
      || !Number.isInteger(maxPolls) || maxPolls < 1 || maxPolls > 600) {
    throw new WorkspaceError('WORKSPACE_FETCH_OPTIONS_INVALID');
  }
  if (providerScope !== null && providerScope !== 'BIGQUERY_ONLY') {
    throw new WorkspaceError('WORKSPACE_FETCH_OPTIONS_INVALID');
  }
  const startedAt = new Date().toISOString();
  const idempotencyKey = randomOperationId();
  const pending = {
    type: 'fetch_run', id: idempotencyKey, idempotency_key: idempotencyKey,
    run_type: 'FETCH', status: 'SUBMITTING', outcome_status: 'SUBMITTING',
    ...(providerScope === 'BIGQUERY_ONLY' ? { provider_scope: providerScope } : {}),
    data_mode: null, mode: null, sources: [], source_ids: [],
    started_at: startedAt, run_at: startedAt,
    source_manifest: [], source_snapshot_ids: [], received_record_count: 0,
    retained_record_count: 0,
  };
  await commit(root, [pending]);
  return submitPendingWorkspaceFetch(root, pending, {
    locale, pollMs, maxPolls, request, sleep, providerScope,
  });
}
