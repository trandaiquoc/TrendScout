import { requestJson } from './api.js';
import { commitWorkspaceRecords, createWorkspaceRecordReader, WorkspaceError } from './workspace-storage.js';

const PAGE = 5000;
const BATCH = 200;
const SUPPORTED = new Map([
  ['google_trends_top_terms|relative_search_interest|index_0_100', true],
  ['google_trends_top_rising_terms|relative_search_interest|index_0_100', true],
  ['google_trends_youtube_related|relative_search_interest|index_0_100', true],
  ['google_trends_youtube_search|relative_search_interest|index_0_100', true],
  ['microsoft_advertising_search_network|monthly_search_count|searches_per_month', true],
  ['wikimedia_pageviews_top_per_country|pageviews|approx_pageviews_upper_bound', true],
]);
const norm = value => String(value || '').normalize('NFKC').trim().toLocaleLowerCase('en-US');
const dateOk = value => /^\d{4}-\d{2}-\d{2}$/.test(value || '') && !Number.isNaN(Date.parse(`${value}T00:00:00Z`));
async function hash(text, cryptoImpl) {
  const bytes = await cryptoImpl.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map(value => value.toString(16).padStart(2, '0')).join('');
}
async function all(reader, type) {
  const rows = [];
  for await (const page of reader.iterate(type, { page_size: PAGE })) rows.push(...page.items);
  return rows;
}
async function allSourceSummaries(reader) {
  const rows = [];
  for await (const page of reader.iterateSourceObservationSummaries({ page_size: 5000 })) rows.push(...page.items);
  return rows;
}

// One bounded continuation scans source evidence once, groups compatible profiles, and
// publishes at most 25 keyword outcomes in one workspace generation.
export async function continueWorkspaceV5Batch(root, { locale = 'vi', cryptoImpl = globalThis.crypto,
  lockManager = globalThis.navigator?.locks, now = () => new Date(), batchSize = BATCH,
  maxBatches = 1, onProgress = () => {} } = {}) {
  if (!Number.isInteger(batchSize) || batchSize < 1 || batchSize > BATCH
      || !Number.isInteger(maxBatches) || maxBatches < 1 || maxBatches > 100) throw new WorkspaceError('WORKSPACE_V5_BATCH_LIMIT');
  const reader = await createWorkspaceRecordReader(root, { cryptoImpl });
  const [keywords, sourceRows, legacyRows, snapshots, priorStatuses, savedResults, youtube] = await Promise.all([
    all(reader, 'keyword'), allSourceSummaries(reader), all(reader, 'observation'),
    all(reader, 'source_snapshot'), all(reader, 'trend_analysis_status'), all(reader, 'algorithm_result'), all(reader, 'youtube_query'),
  ]);
  const live = new Map(keywords.filter(row => row.data_mode === 'LIVE').map(row => [row.id, row]));
  const productAssessments = new Map();
  const liveKeywords = [...live.values()].sort((a, b) => a.id.localeCompare(b.id));
  for (let offset = 0; offset < liveKeywords.length; offset += 250) {
    const screened = await requestJson('/api/v1/stateless/product-eligibility/batch', { method: 'POST', locale,
      body: { items: liveKeywords.slice(offset, offset + 250).map(item => ({ id: item.id, keyword: item.keyword,
        categories: Array.isArray(item.classified_topic_categories) ? item.classified_topic_categories : [] })) } });
    if (screened.status !== 'COMPLETED' || !Array.isArray(screened.items)) throw new WorkspaceError('PRODUCT_ELIGIBILITY_OUTPUT_INVALID');
    screened.items.forEach(item => productAssessments.set(item.id, item));
  }
  const snapshotMode = new Map(snapshots.map(row => [row.fetch_id, row.data_mode]));
  const groups = new Map();
  const add = (keyword, row, source, metric, unit, date, value, mode) => {
    if (!keyword || !dateOk(date) || !SUPPORTED.has(`${source}|${metric}|${unit}`)) return;
    const profile = `${source}\u0000${metric}\u0000${unit}`;
    const key = `${profile}\u0000${keyword.id}`;
    const group = groups.get(key) || { keyword, source, metric, unit, rows: [] };
    group.rows.push({ id: row.id, date, geography: row.geography || 'UNKNOWN', value: value ?? null,
      source_id: source, metric, unit, data_mode: mode || keyword.data_mode });
    groups.set(key, group);
  };
  for (const row of sourceRows) {
    const keyword = live.get(row.keyword_id);
    if (!keyword) continue;
    const metric = row.metric;
    const source = metric === 'relative_search_interest'
      ? (row.provider_metric_source || '') : row.source_id;
    const normalizedSource = source === 'google_trends_top_rising_terms' ? source
      : source === 'google_trends_top_terms' ? source : row.source_id;
    // The source profile key is the provider metric source for Trends, while the raw
    // ingestion source remains in lineage. Wikimedia keeps its public metric adapter.
    const mappedSource = normalizedSource === 'google_trends_top_rising_terms' ? normalizedSource
      : normalizedSource === 'google_trends_top_terms' ? normalizedSource : row.source_id;
    const mappedMetric = row.source_id === 'wikimedia_pageviews_top_per_country' && metric === 'views_ceil' ? 'pageviews' : metric;
    if (row.source_id === 'google_trends_bulk'
        && ['google_trends_top_terms', 'google_trends_top_rising_terms'].includes(row.provider_metric_source)) {
      add(keyword, row, row.provider_metric_source, row.metric, row.unit, row.observation_date, row.value,
        row.data_mode || snapshotMode.get(row.fetch_id));
    } else if (row.source_id === 'wikimedia_pageviews_top_per_country') {
      add(keyword, row, row.source_id, mappedMetric, row.unit, row.observation_date, row.value,
        row.data_mode || snapshotMode.get(row.fetch_id));
    } else if (SUPPORTED.has(`${row.source_id}|${row.metric}|${row.unit}`)) {
      add(keyword, row, row.source_id, row.metric, row.unit, row.observation_date, row.value,
        row.data_mode || snapshotMode.get(row.fetch_id));
    }
  }
  for (const row of legacyRows) {
    if (row.data_mode !== 'LIVE' || !row.keyword) continue;
    const keyword = keywords.find(item => norm(item.keyword) === norm(row.keyword) && item.data_mode === 'LIVE');
    if (keyword) add(keyword, row, row.source_id, row.metric, row.unit, row.date, row.value, row.data_mode);
  }
  for (const row of youtube) {
    if (!Number.isFinite(row.top?.relative_search_interest) || row.data_mode !== 'LIVE') continue;
    const keyword = keywords.find(item => norm(item.keyword) === norm(row.keyword) && item.data_mode === 'LIVE');
    if (keyword) add(keyword, row, row.source_id, 'relative_search_interest', 'index_0_100', row.observation_date,
      row.top.relative_search_interest, row.data_mode);
  }
  const oldById = new Map(priorStatuses.map(item => [item.id, item]));
  const candidates = await Promise.all([...groups.entries()].map(async ([key, group]) => {
    const dates = [...new Set(group.rows.map(row => row.date))].sort();
    const analysisDate = dates.at(-1);
    const inputIdentity = group.rows.map(row => row.id).sort().join('|');
    const id = `v5batch_${(await hash(`${key}|${inputIdentity}`, cryptoImpl)).slice(0, 48)}`;
    return { id, group, dates, analysisDate, resultKey: `${group.source}\u0000${group.metric}\u0000${group.unit}\u0000${norm(group.keyword.keyword)}\u0000${analysisDate}` };
  })).then(rows => rows.sort((a, b) => a.id.localeCompare(b.id)));
  const coveredKeywordIds = new Set([...groups.values()].map(group => group.keyword.id));
  for (const keyword of live.values()) {
    if (coveredKeywordIds.has(keyword.id)) continue;
    const id = `v5batch_${(await hash(`unsupported|${keyword.id}|${keyword.source_id || ''}`, cryptoImpl)).slice(0, 48)}`;
    candidates.push({ id, group: { keyword, rows: [], source: keyword.source_id || 'UNKNOWN', metric: 'UNKNOWN', unit: 'UNKNOWN' },
      dates: [], analysisDate: null, unsupported: true });
  }
  candidates.sort((a, b) => a.id.localeCompare(b.id));
  const cohortByProfileDate = new Map();
  for (const item of candidates) {
    const k = `${item.group.source}\u0000${item.group.metric}\u0000${item.group.unit}\u0000${item.analysisDate}`;
    const rows = item.group.rows.filter(row => row.date === item.analysisDate);
    cohortByProfileDate.set(k, [...(cohortByProfileDate.get(k) || []), ...rows.map(row => ({ ...row, keyword: item.group.keyword.keyword }))]);
  }
  for (const candidate of candidates) {
    const { group, analysisDate } = candidate;
    const cohortKey = `${group.source}\u0000${group.metric}\u0000${group.unit}\u0000${analysisDate}`;
    const target = group.rows.filter(row => row.date <= analysisDate);
    const cohort = cohortByProfileDate.get(cohortKey) || [];
    candidate.payload = candidate.unsupported ? null : { source_id: group.source, keyword: group.keyword.keyword,
      metric: group.metric, unit: group.unit, analysis_date: analysisDate,
      observations: target.map(row => ({ date: row.date, geography: row.geography, value: row.value,
        source_id: group.source, metric: group.metric, unit: group.unit })),
      cohort_observations: cohort.map(row => ({ date: row.date, geography: row.geography, value: row.value,
        source_id: group.source, metric: group.metric, unit: group.unit, keyword: row.keyword })),
      top_list_censored: group.source.startsWith('google_trends_') || group.source.startsWith('wikimedia_') };
    candidate.input_sha256 = await hash(JSON.stringify(candidate.payload || {
      keyword_id: group.keyword.id, profile: [group.source, group.metric, group.unit], row_ids: group.rows.map(row => row.id),
    }), cryptoImpl);
  }
  const resultByKey = new Map();
  for (const item of savedResults.filter(row => row.algorithm_id === 'source-trend-state'
      && row.algorithm_version === '5' && row.data_mode === 'LIVE')) {
    const candidate = candidates.find(row => row.group.source === item.source_id && row.group.metric === item.metric
      && row.group.unit === item.unit && norm(row.group.keyword.keyword) === norm(item.keyword) && row.analysisDate === item.analysis_date);
    if (!candidate) continue;
    const targetIds = candidate.group.rows.filter(row => row.date <= candidate.analysisDate).map(row => row.id).sort();
    const cohortKey = `${candidate.group.source}\u0000${candidate.group.metric}\u0000${candidate.group.unit}\u0000${candidate.analysisDate}`;
    const cohortIds = (cohortByProfileDate.get(cohortKey) || []).map(row => row.id).sort();
    if (targetIds.join('|') === [...(item.input_observation_ids || [])].sort().join('|')
        && cohortIds.join('|') === [...(item.cohort_observation_ids || [])].sort().join('|')
        && candidate.input_sha256 === item.input_sha256) {
      resultByKey.set(candidate.resultKey, item);
    }
  }
  const pending = candidates.filter(item => {
    const prior = oldById.get(item.id);
    const assessment = productAssessments.get(item.group.keyword.id);
    return (prior?.schema_version || 0) < 4 || prior.input_sha256 !== item.input_sha256
      || prior.product_relevance_version !== assessment?.version;
  });
  const selected = pending.slice(0, batchSize * maxBatches);
  const puts = [];
  const statusOutcomes = new Map(priorStatuses.map(item => [item.id, item]));
  let eligible = 0;
  let generationId = null;
  const flush = async () => {
    if (!puts.length) return;
    const operation_id = (await hash(`trend-analysis-batch:${puts.map(row => row.id).join('|')}:${now().toISOString()}`, cryptoImpl)).slice(0, 32);
    const saved = await commitWorkspaceRecords(root, { puts: [...puts], operation_id, now: now(), cryptoImpl, lockManager });
    if (!saved.readback_verified) throw new WorkspaceError('WORKSPACE_V5_READBACK_FAILED');
    generationId = saved.generation_id;
    for (const row of puts) if (row.type === 'trend_analysis_status') statusOutcomes.set(row.id, row);
    puts.length = 0;
  };
  for (let itemIndex = 0; itemIndex < selected.length; itemIndex += 1) {
    const item = selected[itemIndex];
    const { group, dates, analysisDate } = item;
    const target = group.rows.filter(row => row.date <= analysisDate);
    const reason = item.unsupported ? 'NO_COMPATIBLE_METRIC_PROFILE'
      : dates.length < 8 ? 'INSUFFICIENT_HISTORICAL_BASELINE'
      : !target.some(row => row.value !== null && Number.isFinite(row.value)) ? 'NO_NUMERIC_OBSERVATIONS' : null;
    const cohortKey = `${group.source}\u0000${group.metric}\u0000${group.unit}\u0000${analysisDate}`;
    const cohort = cohortByProfileDate.get(cohortKey) || [];
    const latestRows = target.filter(row => row.date === analysisDate).sort((left, right) => left.id.localeCompare(right.id));
    const currentObservation = latestRows.at(-1) || null;
    const productAssessment = productAssessments.get(group.keyword.id) || null;
    const ageDays = analysisDate ? Math.max(0, Math.floor((Date.parse(`${now().toISOString().slice(0, 10)}T00:00:00Z`)
      - Date.parse(`${analysisDate}T00:00:00Z`)) / 86_400_000)) : null;
    const evidenceDetails = { current_observation: currentObservation
      ? { date: currentObservation.date, value: currentObservation.value, geography: currentObservation.geography } : null,
      historical_date_count: dates.length, geography_count: new Set(target.map(row => row.geography)).size,
      cohort_size: cohort.length, cohort_compatibility: !item.unsupported && cohort.length > 0,
      observation_age_days: ageDays };
    if (reason) {
      puts.push({ type: 'trend_analysis_status', id: item.id, schema_version: 4, input_sha256: item.input_sha256, keyword_id: group.keyword.id,
        keyword: group.keyword.keyword, data_mode: 'LIVE', profile: { source_id: group.source, metric: group.metric, unit: group.unit },
        analysis_date: analysisDate, status: 'INSUFFICIENT_EVIDENCE', reason_code: reason, eligibility: 'INELIGIBLE',
        observation_count: target.length, ...evidenceDetails,
        product_relevance: productAssessment?.status || 'REVIEW_REQUIRED', product_relevance_reason: productAssessment?.reason_code || 'SCREEN_UNAVAILABLE',
        product_relevance_version: productAssessment?.version || null, product_opportunity_type: productAssessment?.opportunity_type || null,
        product_relevance_categories: productAssessment?.supporting_categories || [],
        completed_at: now().toISOString() });
      onProgress({ processed: itemIndex + 1, batch_count: Math.ceil(selected.length / batchSize),
        selected: selected.length, keyword: group.keyword.keyword });
      if ((itemIndex + 1) % batchSize === 0 || itemIndex + 1 === selected.length) await flush();
      continue;
    }
    const previousResult = resultByKey.get(item.resultKey);
    if (previousResult) {
      puts.push({ type: 'trend_analysis_status', id: item.id, schema_version: 4, input_sha256: item.input_sha256, keyword_id: group.keyword.id,
        keyword: group.keyword.keyword, data_mode: 'LIVE', profile: { source_id: group.source, metric: group.metric, unit: group.unit },
        analysis_date: analysisDate, status: previousResult.result?.status || 'COMPLETED', eligibility: 'ELIGIBLE',
        algorithm_result_id: previousResult.id, observation_count: target.length, ...evidenceDetails,
        product_relevance: productAssessment?.status || 'REVIEW_REQUIRED', product_relevance_reason: productAssessment?.reason_code || 'SCREEN_UNAVAILABLE',
        product_relevance_version: productAssessment?.version || null, product_opportunity_type: productAssessment?.opportunity_type || null,
        product_relevance_categories: productAssessment?.supporting_categories || [], completed_at: now().toISOString() });
      onProgress({ processed: itemIndex + 1, batch_count: Math.ceil(selected.length / batchSize), selected: selected.length, keyword: group.keyword.keyword });
      if ((itemIndex + 1) % batchSize === 0 || itemIndex + 1 === selected.length) await flush();
      continue;
    }
    const cohorts = cohort;
    if (target.length > 15000 || cohorts.length > 15000) throw new WorkspaceError('WORKSPACE_V5_INPUT_LIMIT');
    const payload = item.payload;
    const computed = await requestJson('/api/v1/stateless/algorithms/source-trend-state', { method: 'POST', body: payload, locale });
    if (computed.status !== 'COMPLETED' || computed.algorithm_id !== 'source-trend-state' || computed.algorithm_version !== '5'
        || computed.storage !== 'NONE' || !computed.result) throw new WorkspaceError('WORKSPACE_V5_OUTPUT_INVALID');
    const input_sha256 = await hash(JSON.stringify(payload), cryptoImpl);
    const id = await hash(`${input_sha256}:source-trend-state:5`, cryptoImpl);
    puts.push({ type: 'algorithm_result', id, schema_version: 1, algorithm_id: computed.algorithm_id,
      algorithm_version: computed.algorithm_version, run_id: id, dataset_id: input_sha256,
      source_id: group.source, data_source_id: group.source, keyword: group.keyword.keyword,
      keyword_id: group.keyword.id, metric: group.metric, unit: group.unit, analysis_date: analysisDate,
      data_mode: 'LIVE', input_observation_ids: target.map(row => row.id),
      cohort_observation_ids: cohorts.map(row => row.id), result: computed.result, completed_at: now().toISOString(), input_sha256 });
    puts.push({ type: 'trend_analysis_status', id: item.id, schema_version: 4, input_sha256: item.input_sha256, keyword_id: group.keyword.id,
      keyword: group.keyword.keyword, data_mode: 'LIVE', profile: { source_id: group.source, metric: group.metric, unit: group.unit },
      analysis_date: analysisDate, status: computed.result.status || 'COMPLETED', reason_code: computed.result.reason_code || null,
      eligibility: 'ELIGIBLE', algorithm_result_id: id, observation_count: target.length, ...evidenceDetails,
      product_relevance: productAssessment?.status || 'REVIEW_REQUIRED', product_relevance_reason: productAssessment?.reason_code || 'SCREEN_UNAVAILABLE',
      product_relevance_version: productAssessment?.version || null, product_opportunity_type: productAssessment?.opportunity_type || null,
      product_relevance_categories: productAssessment?.supporting_categories || [], completed_at: now().toISOString() });
    eligible += 1;
    onProgress({ processed: itemIndex + 1, batch_count: Math.ceil(selected.length / batchSize),
      selected: selected.length, keyword: group.keyword.keyword });
    if ((itemIndex + 1) % batchSize === 0 || itemIndex + 1 === selected.length) await flush();
  }
  const totals = { scope: candidates.length, processed: statusOutcomes.size,
    eligible: resultByKey.size + eligible,
    insufficient: [...statusOutcomes.values()].filter(row => ['INSUFFICIENT_EVIDENCE', 'INSUFFICIENT_DATA', 'INSUFFICIENT_BASELINE'].includes(row.status)).length,
    review: candidates.length, failed: 0, pending: Math.max(0, pending.length - selected.length) };
  return { ...totals, batch_size: selected.length, generation_id: generationId };
}
