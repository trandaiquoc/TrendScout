function count(value) {
  return Number.isSafeInteger(value) && value >= 0 ? value : null;
}

function firstCount(...values) {
  for (const value of values) {
    const parsed = count(value);
    if (parsed !== null) return parsed;
  }
  return null;
}

const FAILURE_PHASES = new Set([
  'REQUEST_DISPATCH', 'RESPONSE_HEADERS', 'BODY_STREAM', 'JSON_DECODE',
  'SCHEMA_VALIDATION', 'RESULT_PERSISTENCE', 'SOURCE_ADMISSION',
  'SOURCE_EXECUTION', 'RESULT_VALIDATION', 'RESULT_SERIALIZATION', 'WORKER_RECOVERY',
]);
const FAILURE_REASONS = new Set([
  'CALLBACK_ERROR', 'CALLBACK_TIMEOUT', 'DEADLINE_EXPIRED', 'ADMISSION_DENIED',
  'HANDLER_EXCEPTION', 'INVALID_SOURCE_RESULT', 'RECOVERY_ATTEMPTS_EXHAUSTED',
  'RESULT_NOT_SERIALIZABLE', 'JOB_DEADLINE_EXPIRED', 'JOB_ABORTED',
  'TERMINAL_RESULT_MISSING',
]);
const SAFE_IDENTIFIER = /^[A-Za-z][A-Za-z0-9_]{0,63}$/;

function failureDiagnostic(sourceId, coverage) {
  for (const key of ['persistence_diagnostic', 'worker_failure_diagnostic', 'transport_diagnostic']) {
    const value = coverage[key];
    if (!value || typeof value !== 'object' || value.source_id !== sourceId) continue;
    const result = {};
    if (FAILURE_PHASES.has(value.failure_phase)) result.failurePhase = value.failure_phase;
    if (FAILURE_REASONS.has(value.failure_reason)) result.failureReason = value.failure_reason;
    if (typeof value.exception_class === 'string' && SAFE_IDENTIFIER.test(value.exception_class)) {
      result.exceptionClass = value.exception_class;
    }
    if (Object.keys(result).length) return result;
  }
  return null;
}

export function extractRunSourceCoverage(item) {
  const manifests = Array.isArray(item?.source_manifest) ? item.source_manifest : [];
  const sources = manifests.map(source => {
    const coverage = source?.coverage && typeof source.coverage === 'object'
      ? source.coverage : {};
    const sourceId = typeof source?.source_id === 'string' ? source.source_id : '';
    const googleProviders = coverage.providers && typeof coverage.providers === 'object'
      ? coverage.providers : {};
    const googleBigQuery = googleProviders.google_bigquery
      && typeof googleProviders.google_bigquery === 'object' ? googleProviders.google_bigquery : {};
    const googleRSS = googleProviders.google_trends_rss
      && typeof googleProviders.google_trends_rss === 'object' ? googleProviders.google_trends_rss : {};
    const googleKeywordCounts = googleBigQuery.unique_keywords
      && typeof googleBigQuery.unique_keywords === 'object' ? googleBigQuery.unique_keywords : {};
    const sourceCoverage = {
      sourceId,
      status: typeof source?.status === 'string' ? source.status : 'UNKNOWN',
      ...(Array.isArray(source?.quality_flags)
        && source.quality_flags.some(value => typeof value === 'string')
        ? { qualityFlags: source.quality_flags.filter(value => typeof value === 'string') } : {}),
      providerReturnedRecords: firstCount(
        coverage.provider_returned_records,
        coverage.item_count,
      ),
      retainedRecords: firstCount(
        coverage.accepted_records,
        source?.record_count,
      ),
      rejectedRecords: firstCount(
        coverage.rejected_records,
        coverage.rejected,
      ),
      omittedRecords: firstCount(
        coverage.explicitly_omitted_records,
        coverage.records_omitted_storage_limit,
      ),
      googleTopTermsCount: sourceId === 'google_trends_bulk'
        ? count(googleKeywordCounts.google_trends_top_terms) : null,
      googleRisingTermsCount: sourceId === 'google_trends_bulk'
        ? count(googleKeywordCounts.google_trends_top_rising_terms) : null,
      googleSnapshotRefreshDate: sourceId === 'google_trends_bulk'
        && typeof googleBigQuery.refresh_date === 'string' ? googleBigQuery.refresh_date : null,
      googleObservationWeek: sourceId === 'google_trends_bulk'
        && typeof googleBigQuery.observation_week === 'string' ? googleBigQuery.observation_week : null,
      googleRSSKeywordCount: sourceId === 'google_trends_bulk'
        ? count(googleRSS.unique_keywords) : null,
      googleRSSProviderDataAt: sourceId === 'google_trends_bulk'
        && typeof googleRSS.provider_data_at === 'string' ? googleRSS.provider_data_at : null,
      googleRSSFetchedAt: sourceId === 'google_trends_bulk'
        && typeof googleRSS.fetched_at === 'string' ? googleRSS.fetched_at : null,
      googleProviderRequestCount: sourceId === 'google_trends_bulk'
        ? count(coverage.provider_request_count) : null,
      deliveryState: (['SUCCESS', 'PARTIAL'].includes(source?.status)
        && ['FRESH', 'CACHED', 'STALE_CACHE'].includes(source?.delivery_state)
        || source?.status === 'UNAVAILABLE' && source?.delivery_state === 'NOT_ELIGIBLE')
        ? source.delivery_state : null,
      sourceFetchedAt: [coverage.source_fetched_at, coverage.fetched_at,
        coverage.provider_data_at, coverage.cache_fetched_at,
        googleRSS.fetched_at]
        .find(value => typeof value === 'string' && !Number.isNaN(Date.parse(value))) || null,
      cacheDeliveryAt: typeof coverage.cache_delivery_at === 'string'
        && !Number.isNaN(Date.parse(coverage.cache_delivery_at))
        ? coverage.cache_delivery_at : null,
      providerMethod: typeof coverage.provider_method === 'string' ? coverage.provider_method : null,
      query: typeof coverage.query === 'string' ? coverage.query : null,
      queryScopes: Array.isArray(coverage.query_scopes)
        ? coverage.query_scopes.filter(value => typeof value === 'string') : [],
      marketFilter: typeof coverage.market_filter === 'string' ? coverage.market_filter : null,
      languageFilter: typeof coverage.language_filter === 'string' ? coverage.language_filter : null,
      metric: typeof coverage.metric === 'string' ? coverage.metric : null,
      unit: typeof coverage.unit === 'string' ? coverage.unit : null,
    };
    const diagnostic = failureDiagnostic(sourceId, coverage);
    if (diagnostic) sourceCoverage.failureDiagnostic = diagnostic;
    if (typeof source?.error_code === 'string') sourceCoverage.errorCode = source.error_code;
    const providerRequestCount = firstCount(
      source?.provider_request_count,
      coverage.provider_request_count,
    );
    if (providerRequestCount !== null) sourceCoverage.providerRequestCount = providerRequestCount;
    if (typeof coverage.next_eligible_at === 'string'
        && !Number.isNaN(Date.parse(coverage.next_eligible_at))) {
      sourceCoverage.nextEligibleAt = coverage.next_eligible_at;
    }
    if (typeof coverage.cache_freshness === 'string') {
      sourceCoverage.cacheFreshness = coverage.cache_freshness;
    }
    return sourceCoverage;
  });

  const providerCounts = sources.map(source => source.providerReturnedRecords);
  const providerRecordCount = providerCounts.length > 0
    && providerCounts.every(value => value !== null)
    ? providerCounts.reduce((sum, value) => sum + value, 0)
    : firstCount(item?.provider_record_count);

  return { providerRecordCount, sources };
}
