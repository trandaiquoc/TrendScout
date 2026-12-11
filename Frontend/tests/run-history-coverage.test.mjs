import assert from 'node:assert/strict';
import test from 'node:test';

import { extractRunSourceCoverage } from '../public/modules/run-history-coverage.js';
import { collectionProcessingEvidence } from '../public/modules/run-history.js';
import { en } from '../public/modules/i18n/en.js';
import { vi } from '../public/modules/i18n/vi.js';

test('Run History localizes the persisted Collection PROCESSING state', () => {
  assert.equal(vi['status.PROCESSING'], 'Đang xử lý');
  assert.equal(en['status.PROCESSING'], 'Processing');
  assert.equal(vi['runs.collection-phase.ANALYZING_SEMANTIC_MEANING'], 'Phân tích ngữ nghĩa của từ khóa đã lưu');
  assert.equal(en['runs.collection-phase.ANALYZING_SEMANTIC_MEANING'], 'Analyzing saved keyword meaning');
  assert.equal(vi['runs.collection-phase.ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION'], 'Tiếp tục nhóm từ khóa đã lưu');
  assert.equal(en['runs.collection-phase.ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION'], 'Continuing saved keyword batches');
});

test('Run History keeps provider outcome separate from deferred Collection processing', () => {
  assert.deepEqual(collectionProcessingEvidence({
    run_type: 'FETCH',
    status: 'PARTIAL',
    collection_processing_status: 'MODEL_UNAVAILABLE',
    collection_error_code: 'MODEL_INFERENCE_DEFERRED',
  }), {
    status: 'MODEL_UNAVAILABLE', stage: null, errorCode: 'MODEL_INFERENCE_DEFERRED',
  });
  assert.deepEqual(collectionProcessingEvidence({
    run_type: 'COLLECTION_PROCESSING', status: 'MODEL_UNAVAILABLE',
    error_code: 'LOCAL_MODEL_UNAVAILABLE',
  }), {
    status: 'MODEL_UNAVAILABLE', stage: null, errorCode: 'LOCAL_MODEL_UNAVAILABLE',
  });
  assert.equal(collectionProcessingEvidence({ run_type: 'FETCH', status: 'PARTIAL' }), null);
  assert.deepEqual(collectionProcessingEvidence({
    run_type: 'FETCH', status: 'PARTIAL', processing_status: 'PROCESSING',
    stage: 'ANALYZING_SEMANTIC_MEANING',
  }), { status: 'PROCESSING', stage: 'ANALYZING_SEMANTIC_MEANING', errorCode: null });
  assert.deepEqual(collectionProcessingEvidence({
    run_type: 'FETCH', status: 'PARTIAL', processing_status: 'PROCESSING',
    stage: 'ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION',
  }), { status: 'PROCESSING', stage: 'ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION', errorCode: null });
  assert.equal(collectionProcessingEvidence({
    run_type: 'FETCH', status: 'PARTIAL', processing_status: 'PROCESSING',
    stage: 'UNTRUSTED_UNKNOWN_INTERNAL_STAGE',
  }).stage, null);
});

test('uses provider coverage and preserves explicit zero counts', () => {
  const result = extractRunSourceCoverage({
    provider_record_count: 1999,
    source_manifest: [{
      source_id: 'wikimedia_pageviews_top_per_country',
      status: 'SUCCESS',
      record_count: 1999,
      coverage: {
        provider_returned_records: 1999,
        accepted_records: 1999,
        rejected_records: 0,
        explicitly_omitted_records: 0,
      },
    }],
  });

  assert.equal(result.providerRecordCount, 1999);
  assert.deepEqual(result.sources[0], {
    sourceId: 'wikimedia_pageviews_top_per_country',
    status: 'SUCCESS',
    providerReturnedRecords: 1999,
    retainedRecords: 1999,
    rejectedRecords: 0,
    omittedRecords: 0,
    googleTopTermsCount: null,
    googleRisingTermsCount: null,
    googleSnapshotRefreshDate: null,
    googleObservationWeek: null,
    googleRSSKeywordCount: null,
    googleRSSProviderDataAt: null,
    googleRSSFetchedAt: null,
    googleProviderRequestCount: null,
    deliveryState: null,
    sourceFetchedAt: null,
    cacheDeliveryAt: null,
    providerMethod: null,
    query: null,
    queryScopes: [],
    marketFilter: null,
    languageFilter: null,
    metric: null,
    unit: null,
  });
});

test('shows legacy upstream count and storage omissions instead of retained count as provider total', () => {
  const result = extractRunSourceCoverage({
    provider_record_count: 212,
    source_manifest: [{
      source_id: 'wikimedia_pageviews_top_per_country',
      status: 'PARTIAL',
      record_count: 212,
      coverage: {
        item_count: 1000,
        rejected: 0,
        records_omitted_storage_limit: 788,
      },
    }],
  });

  assert.equal(result.providerRecordCount, 1000);
  assert.equal(result.sources[0].retainedRecords, 212);
  assert.equal(result.sources[0].rejectedRecords, 0);
  assert.equal(result.sources[0].omittedRecords, 788);
});

test('keeps unavailable source coverage unknown and uses stored aggregate only as fallback', () => {
  const result = extractRunSourceCoverage({
    provider_record_count: 42,
    source_manifest: [{ source_id: 'legacy-source', status: 'PARTIAL', record_count: 40 }],
  });

  assert.equal(result.providerRecordCount, 42);
  assert.deepEqual(result.sources[0], {
    sourceId: 'legacy-source',
    status: 'PARTIAL',
    providerReturnedRecords: null,
    retainedRecords: 40,
    rejectedRecords: null,
    omittedRecords: null,
    googleTopTermsCount: null,
    googleRisingTermsCount: null,
    googleSnapshotRefreshDate: null,
    googleObservationWeek: null,
    googleRSSKeywordCount: null,
    googleRSSProviderDataAt: null,
    googleRSSFetchedAt: null,
    googleProviderRequestCount: null,
    deliveryState: null,
    sourceFetchedAt: null,
    cacheDeliveryAt: null,
    providerMethod: null,
    query: null,
    queryScopes: [],
    marketFilter: null,
    languageFilter: null,
    metric: null,
    unit: null,
  });
});

test('extracts Google bulk and RSS coverage without blending provider counts', () => {
  const result = extractRunSourceCoverage({ source_manifest: [{
    source_id: 'google_trends_bulk',
    status: 'SUCCESS',
    record_count: 8,
    delivery_state: 'CACHED',
    coverage: {
      provider_request_count: 3,
      providers: {
        google_bigquery: {
          refresh_date: '2026-11-14', observation_week: '2026-11-08',
          unique_keywords: { google_trends_top_terms: 25, google_trends_top_rising_terms: 23 },
        },
        google_trends_rss: {
          unique_keywords: 8, provider_data_at: '2026-11-15T02:00:00Z',
          fetched_at: '2026-11-15T02:03:00Z',
        },
      },
    },
  }] });

  assert.deepEqual(result.sources[0], {
    sourceId: 'google_trends_bulk',
    status: 'SUCCESS',
    providerReturnedRecords: null,
    retainedRecords: 8,
    rejectedRecords: null,
    omittedRecords: null,
    googleTopTermsCount: 25,
    googleRisingTermsCount: 23,
    googleSnapshotRefreshDate: '2026-11-14',
    googleObservationWeek: '2026-11-08',
    googleRSSKeywordCount: 8,
    googleRSSProviderDataAt: '2026-11-15T02:00:00Z',
    googleRSSFetchedAt: '2026-11-15T02:03:00Z',
    googleProviderRequestCount: 3,
    deliveryState: 'CACHED',
    sourceFetchedAt: '2026-11-15T02:03:00Z',
    cacheDeliveryAt: null,
    providerMethod: null,
    providerRequestCount: 3,
    query: null,
    queryScopes: [],
    marketFilter: null,
    languageFilter: null,
    metric: null,
    unit: null,
  });
});

test('keeps source coverage counts explicit and independent from query metadata', () => {
  const result = extractRunSourceCoverage({
    source_manifest: [{
      source_id: 'google_trends_bulk', status: 'PARTIAL', record_count: 47,
      coverage: {
        provider_returned_records: 50,
        accepted_records: 47,
        rejected_records: 0,
        records_omitted_storage_limit: 3,
        query: 'US weekly public trends snapshot',
        query_scopes: ['DMA'],
      },
    }],
  });
  assert.equal(result.providerRecordCount, 50);
  assert.equal(result.sources[0].providerReturnedRecords, 50);
  assert.equal(result.sources[0].retainedRecords, 47);
  assert.equal(result.sources[0].rejectedRecords, 0);
  assert.equal(result.sources[0].omittedRecords, 3);
  assert.equal(result.sources[0].query, 'US weekly public trends snapshot');
  assert.deepEqual(result.sources[0].queryScopes, ['DMA']);
});

test('does not label a failed Bulk source as fresh or cached delivery', () => {
  const result = extractRunSourceCoverage({source_manifest: [{
    source_id: 'google_trends_bulk',
    status: 'FAILED',
    record_count: 0,
    delivery_state: 'FRESH',
    coverage: {providers: {google_bigquery: {status: 'FAILED'}}},
  }]});

  assert.equal(result.sources[0].deliveryState, null);
});

test('preserves unavailable source diagnostics and stale cache delivery', () => {
  const result = extractRunSourceCoverage({ source_manifest: [{
    source_id: 'optional_source',
    status: 'UNAVAILABLE',
    delivery_state: 'NOT_ELIGIBLE',
    error_code: 'NO_CACHE_AVAILABLE',
    provider_request_count: 0,
    coverage: { next_eligible_at: '2026-11-17T08:00:00Z' },
  }, {
    source_id: 'google_trends_bulk',
    status: 'PARTIAL',
    delivery_state: 'STALE_CACHE',
    record_count: 4,
    coverage: { provider_request_count: 0, cache_freshness: 'STALE_CACHE' },
  }] });

  assert.equal(result.sources[0].deliveryState, 'NOT_ELIGIBLE');
  assert.equal(result.sources[0].errorCode, 'NO_CACHE_AVAILABLE');
  assert.equal(result.sources[0].providerRequestCount, 0);
  assert.equal(result.sources[0].nextEligibleAt, '2026-11-17T08:00:00Z');
  assert.equal(result.sources[1].deliveryState, 'STALE_CACHE');
  assert.equal(result.sources[1].cacheFreshness, 'STALE_CACHE');
});

test('projects only safe failure diagnostic fields into Run History', () => {
  const result = extractRunSourceCoverage({ source_manifest: [{
    source_id: 'google_trends_bulk',
    status: 'FAILED',
    error_code: 'RESULT_PERSISTENCE_FAILED',
    coverage: {
      persistence_diagnostic: {
        source_id: 'google_trends_bulk',
        failure_phase: 'RESULT_PERSISTENCE',
        failure_reason: 'CALLBACK_ERROR',
        exception_class: 'OSError',
        attempt_id: 'private-attempt-id',
        message: 'private credential-like text',
      },
    },
  }, {
    source_id: 'optional_source',
    status: 'FAILED',
    coverage: {
      worker_failure_diagnostic: {
        source_id: 'google_trends_bulk',
        failure_phase: 'UNSAFE_PHASE_WITH_SECRET',
        failure_reason: 'CALLBACK_ERROR',
        exception_class: 'RuntimeError',
      },
    },
  }, {
    source_id: 'optional_other_source',
    status: 'FAILED',
    coverage: {
      worker_failure_diagnostic: {
        source_id: 'optional_other_source',
        failure_phase: 'RESULT_SERIALIZATION',
        failure_reason: 'RESULT_NOT_SERIALIZABLE',
        exception_class: 'ValueError',
      },
    },
  }] });

  assert.deepEqual(result.sources[0].failureDiagnostic, {
    failurePhase: 'RESULT_PERSISTENCE',
    failureReason: 'CALLBACK_ERROR',
    exceptionClass: 'OSError',
  });
  assert.equal('failureDiagnostic' in result.sources[1], false);
  assert.deepEqual(result.sources[2].failureDiagnostic, {
    failurePhase: 'RESULT_SERIALIZATION',
    failureReason: 'RESULT_NOT_SERIALIZABLE',
    exceptionClass: 'ValueError',
  });
  assert.equal(JSON.stringify(result).includes('private'), false);
});
