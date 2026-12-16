"""The bulk handler reuses durable receipts across job continuation."""

import json
import unittest
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from app.algorithms.trend_state import ALGORITHM_VERSION as TREND_ALGORITHM_VERSION
from app.jobs.public_admission import AdmissionDenied
from app.jobs.shared_cache import CacheGrant, SharedCache, _safe_payload
from app.sources.catalog import GOOGLE_SOURCE_ID
from app.sources.gateway_contracts import GatewayError
from app.sources.google_trends.bigquery import BigQuerySnapshot
from app.sources.google_trends.bulk_handler import (
    LEGACY_PARSER_VERSIONS,
    PARSER_VERSION,
    GoogleTrendsBulkHandler,
    _checkpoint_safe_result,
    _combine,
    _combine_cached_bigquery_with_rss,
)


class _Context:
    source_id = GOOGLE_SOURCE_ID
    job_id = "job-1"
    owner = "owner-1"
    fence = 1

    def __init__(self, resume_snapshot=None, request_metadata=None):
        self.resume_snapshot = resume_snapshot or {}
        self.request_metadata = request_metadata or {}
        self.checkpoints = []
        self.heartbeats = 0

    def checkpoint(self, value):
        self.checkpoints.append(value)

    def heartbeat(self):
        self.heartbeats += 1


class _Atomic:
    def __init__(self):
        self.states = {}

    def transact(self, key, operation):
        replacement, result = operation(deepcopy(self.states.get(key, {})))
        self.states[key] = deepcopy(replacement)
        return deepcopy(result)


class _BigQuery:
    def __init__(self):
        self.calls = 0

    def fetch(self):
        self.calls += 1
        return SimpleNamespace(
            rows=(), provider_request_count=2, provider_rows_by_source=(),
            current_dma_records_by_source=(), unique_keywords_by_source=(),
            dmas_by_source=(), refresh_date=date(2026, 12, 4),
            observation_week=date(2026, 11, 29), query_rows_received=0,
            bytes_processed=100, cache_hit=False,
        )


class _Runner:
    async def run(self, *, request, before_settle, **_kwargs):
        value = await request()
        before_settle(value)
        return SimpleNamespace(status="COMPLETED", value=value)


class _FailedBigQueryRunner:
    async def run(self, **_kwargs):
        return SimpleNamespace(
            status="UPSTREAM_ERROR", value=None,
            failure_phase="PROVIDER_REQUEST", failure_reason="REQUEST_EXCEPTION",
            exception_class="BigQueryError", diagnostic_code="BIGQUERY_HTTP_403",
        )


class _QuotaDeniedBigQueryRunner:
    async def run(self, **_kwargs):
        raise AdmissionDenied("QUOTA_EXHAUSTED", diagnostic={
            "source_id": GOOGLE_SOURCE_ID,
            "blocked_buckets": [{"pool": "google_bigquery", "period": "daily",
                                 "window": "google_bigquery:day:2026-12-06",
                                 "requests_used": 10, "requests_limit": 10,
                                 "cost_used": 10, "cost_limit": 10,
                                 "attempt_cost": 1,
                                 "request_limit_reached": True,
                                 "cost_limit_exceeded": True}],
        })


def create_handler(**kwargs):
    kwargs.setdefault("runner", _Runner())
    return GoogleTrendsBulkHandler(**kwargs)


class _Page:
    provider_record_count = 0
    rejected_record_count = 0
    provider_data_at = None
    http_status = 200
    records = ()


class _RSS:
    def __init__(self):
        self.calls = 0

    async def fetch_page(self, **kwargs):
        self.calls += 1
        kwargs["on_page_receipt"](SimpleNamespace(page=_Page()))


class _DiagnosticRSS:
    def __init__(self):
        self.calls = 0
        self.last_provider_request_started_at = datetime(2026, 12, 5, tzinfo=timezone.utc)

    async def fetch_page(self, **_kwargs):
        self.calls += 1
        raise GatewayError("UPSTREAM_ERROR", diagnostic={
            "error_code": "UPSTREAM_ERROR", "phase": "REQUEST_DISPATCH",
            "http_status": None, "exception_class": "ConnectError",
            "bytes_received": 0, "response_size_limit": 1_000_000,
        })


class GoogleBulkHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_bigquery_failure_preserves_safe_provider_diagnostic(self):
        handler = create_handler(
            bigquery_adapter=_BigQuery(), rss_gateway=_RSS(),
            runner=_FailedBigQueryRunner(),
        )

        failure = await handler._fetch_bigquery(_Context())

        self.assertEqual(failure["error_code"], "BIGQUERY_HTTP_403")
        self.assertEqual(failure["failure_reason"], "REQUEST_EXCEPTION")
        self.assertEqual(failure["exception_class"], "BigQueryError")

    async def test_bigquery_quota_failure_exposes_blocking_internal_bucket(self):
        handler = create_handler(
            bigquery_adapter=_BigQuery(), rss_gateway=_RSS(),
            runner=_QuotaDeniedBigQueryRunner(),
        )

        failure = await handler._fetch_bigquery(_Context())

        self.assertEqual(failure["error_code"], "BIGQUERY_QUOTA_EXHAUSTED")
        self.assertEqual(failure["provider_request_count"], 0)
        self.assertEqual(failure["admission_diagnostic"]["blocked_buckets"][0], {
            "pool": "google_bigquery", "period": "daily",
            "window": "google_bigquery:day:2026-12-06",
            "requests_used": 10, "requests_limit": 10,
            "cost_used": 10, "cost_limit": 10,
            "attempt_cost": 1, "request_limit_reached": True,
            "cost_limit_exceeded": True,
        })

    async def test_rss_failure_retains_safe_transport_diagnostics(self):
        result = await create_handler(
            bigquery_adapter=_BigQuery(), rss_gateway=_DiagnosticRSS(),
        )(_Context())

        coverage = result["coverage"]["providers"]["google_trends_rss"]
        self.assertEqual(coverage["status"], "FAILED")
        self.assertEqual(coverage["failure_phase"], "REQUEST_DISPATCH")
        self.assertEqual(coverage["exception_class"], "ConnectError")
        self.assertEqual(coverage["failure_reason"], "UPSTREAM_ERROR")
        self.assertEqual(coverage["bytes_received"], 0)

    def test_checkpoint_receipt_is_json_safe_for_tuple_aggregates(self):
        snapshot = _BigQuery().fetch()
        result = _checkpoint_safe_result({
            "status": "SUCCESS", "provider_request_count": 2, "snapshot": snapshot,
        })

        self.assertIsInstance(result["snapshot"]["provider_rows_by_source"], list)
        self.assertTrue(all(isinstance(row, list)
                            for row in result["snapshot"]["provider_rows_by_source"]))

    def test_checkpoint_accepts_complete_history_above_legacy_five_thousand_cap(self):
        snapshot = _BigQuery().fetch()
        week = date(2026, 11, 29)
        row = {
            "source_id": "google_trends_top_terms", "term": "bulk term",
            "week": week, "latest_week": week, "refresh_date": date(2026, 12, 4),
            "dma_count": 1, "provider_row_count": 1, "scored_dma_count": 1,
            "ranked_dma_count": 1, "mean_relative_interest": 20,
            "min_relative_interest": 20, "max_relative_interest": 20,
            "mean_provider_rank": 1, "best_provider_rank": 1,
            "worst_provider_rank": 1, "percent_gain_dma_count": 0,
            "min_provider_percent_gain": None, "max_provider_percent_gain": None,
            "duplicate_rows": 0, "conflicting_dma_observations": 0,
            "current_dma_rows": (),
        }
        snapshot = SimpleNamespace(**{**vars(snapshot), "rows": tuple(row.copy() for _ in range(6001))})
        payload = _checkpoint_safe_result({
            "status": "SUCCESS", "provider_request_count": 2, "snapshot": snapshot,
        })

        _safe_payload(payload, max_items=100_000)
        self.assertEqual(len(payload["snapshot"]["rows"]), 6001)

    def test_cache_scope_versions_provider_payload_independently_of_algorithm(self):
        now = datetime(2026, 12, 5, tzinfo=timezone.utc)
        handler = create_handler(
            cache=SharedCache(_Atomic()),
            resolve_cache_grant=lambda source_id, _now: CacheGrant(
                source_id, "google-cache-v1", now + timedelta(days=7),
                max_fresh_seconds=3600, max_stale_seconds=7 * 86400,
                max_retention_seconds=7 * 86400, allowed=True,
            ),
            policy_fingerprint="a" * 64,
            utcnow=lambda: now,
        )

        scope, _grant = handler._cache_scope(now)

        self.assertEqual(scope.parser_version, PARSER_VERSION)
        self.assertNotIn(str(TREND_ALGORITHM_VERSION), scope.parser_version)

    def test_partial_live_receipt_retains_bigquery_cache_provenance(self):
        now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        cache = SharedCache(_Atomic())
        def grant(source_id, _now):
            return CacheGrant(
                source_id, "google-cache-v1", now + timedelta(days=7),
                max_fresh_seconds=3600, max_stale_seconds=7 * 86400,
                max_retention_seconds=7 * 86400, allowed=True,
            )
        handler = create_handler(
            cache=cache, resolve_cache_grant=grant,
            policy_fingerprint="a" * 64, utcnow=lambda: now,
        )
        result = _combine(
            {"status": "SUCCESS", "provider_request_count": 2,
             "snapshot": _BigQuery().fetch()},
            {"status": "FAILED", "provider_request_count": 1, "records": []},
            fetched_at=now,
        )
        self.assertEqual(result["status"], "PARTIAL")

        handler._cache_result(result)
        replay = handler._cached_result()

        self.assertEqual(replay["delivery_state"], "CACHED")
        self.assertEqual(replay["coverage"]["providers"]["google_bigquery"][
            "cached_provider_request_count"], 2)
        self.assertEqual(replay["coverage"]["providers"]["google_bigquery"][
            "provider_request_count"], 0)

    async def test_legacy_algorithm_cache_replays_saved_history_without_provider_calls(self):
        now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        latest = date(2026, 11, 29)
        rows = []
        for index in range(8):
            week = latest - timedelta(days=7 * (7 - index))
            value = 10 if index < 4 else 30
            rows.append({
                "source_id": "google_trends_top_terms",
                "term": "cached trend",
                "week": week,
                "latest_week": latest,
                "refresh_date": date(2026, 12, 4),
                "dma_count": 1,
                "provider_row_count": 1,
                "scored_dma_count": 1,
                "ranked_dma_count": 1,
                "mean_relative_interest": value,
                "min_relative_interest": value,
                "max_relative_interest": value,
                "mean_provider_rank": 1,
                "best_provider_rank": 1,
                "worst_provider_rank": 1,
                "percent_gain_dma_count": 0,
                "min_provider_percent_gain": None,
                "max_provider_percent_gain": None,
                "duplicate_rows": 0,
                "conflicting_dma_observations": 0,
                "current_dma_rows": ([{
                    "dma_id": 1, "dma_name": "DMA-1", "score": value,
                    "rank": 1, "percent_gain": None, "provider_rows": 1,
                    "conflicting_duplicate": False,
                }] if week == latest else []),
            })
        snapshot = BigQuerySnapshot(
            refresh_date=date(2026, 12, 4), observation_week=latest,
            rows=tuple(rows), query_rows_received=8,
            provider_rows_by_source=(("google_trends_top_terms", 8),),
            current_dma_records_by_source=(("google_trends_top_terms", 1),),
            unique_keywords_by_source=(("google_trends_top_terms", 1),),
            dmas_by_source=(("google_trends_top_terms", 1),),
            bytes_processed=100, provider_request_count=2, cache_hit=False,
        )
        combined_result = _combine(
            {"status": "SUCCESS", "provider_request_count": 2, "snapshot": snapshot},
            {"status": "SUCCESS", "provider_request_count": 1, "records": []},
            fetched_at=now,
        )
        _safe_payload(combined_result, max_items=100_000)
        saved_result = json.loads(json.dumps(combined_result))
        old_analysis = saved_result["records"][0]["trend_analyses"][0]
        old_analysis["algorithm_version"] = "2"
        old_analysis["state"] = "STABLE"
        cache = SharedCache(_Atomic())

        def grant(source_id, _now):
            return CacheGrant(
                source_id, "google-cache-v1", now + timedelta(days=7),
                max_fresh_seconds=3600, max_stale_seconds=7 * 86400,
                max_retention_seconds=7 * 86400, allowed=True,
            )

        seed_handler = create_handler(
            cache=cache, resolve_cache_grant=grant, policy_fingerprint="a" * 64,
            utcnow=lambda: now,
        )
        legacy_scope, legacy_grant = seed_handler._cache_scope(
            now, parser_version=LEGACY_PARSER_VERSIONS[0],
        )
        cache.put(
            legacy_scope, grant=legacy_grant, origin="LIVE",
            payload={"result": saved_result}, fetched_at=now, now=now,
        )
        bigquery, rss = _BigQuery(), _RSS()
        handler = create_handler(
            bigquery_adapter=bigquery, rss_gateway=rss, cache=cache,
            resolve_cache_grant=grant, policy_fingerprint="a" * 64,
            utcnow=lambda: now,
        )

        replay = await handler(_Context())

        analysis = replay["records"][0]["trend_analyses"][0]
        self.assertEqual(replay["delivery_state"], "CACHED")
        self.assertEqual(analysis["algorithm_version"], TREND_ALGORITHM_VERSION)
        self.assertEqual(analysis["state"], "RISING")
        self.assertNotIn("analysis_replayed_from_bulk_history", replay)
        self.assertEqual(bigquery.calls, 0)
        self.assertEqual(rss.calls, 0)

    def test_bulk_result_contains_hot_and_rising_classifications(self):
        latest = date(2026, 11, 29)
        terms = {
            "popular stable": [90] * 8,
            "low rising": [10] * 4 + [25] * 4,
            "peer a": [80] * 8,
            "peer b": [70] * 8,
            "peer c": [60] * 8,
            "peer d": [50] * 8,
        }
        rows = []
        for term, values in terms.items():
            for index, value in enumerate(values):
                week = latest - timedelta(days=7 * (7 - index))
                current = week == latest
                rows.append({
                    "source_id": "google_trends_top_terms",
                    "refresh_date": date(2026, 12, 4),
                    "term": term,
                    "week": week,
                    "latest_week": latest,
                    "dma_count": 1,
                    "provider_row_count": 1,
                    "scored_dma_count": 1,
                    "ranked_dma_count": 1,
                    "mean_relative_interest": float(value),
                    "min_relative_interest": float(value),
                    "max_relative_interest": float(value),
                    "mean_provider_rank": 1.0,
                    "best_provider_rank": 1,
                    "worst_provider_rank": 1,
                    "percent_gain_dma_count": 0,
                    "min_provider_percent_gain": None,
                    "max_provider_percent_gain": None,
                    "duplicate_rows": 0,
                    "conflicting_dma_observations": 0,
                    "current_dma_rows": ([{
                        "dma_id": 1, "dma_name": "DMA-1", "score": value,
                        "rank": 1, "percent_gain": None,
                        "provider_rows": 1, "conflicting_duplicate": False,
                    }] if current else []),
                })
        snapshot = BigQuerySnapshot(
            refresh_date=date(2026, 12, 4), observation_week=latest,
            rows=tuple(rows), query_rows_received=len(rows),
            provider_rows_by_source=(("google_trends_top_terms", len(rows)),),
            current_dma_records_by_source=(("google_trends_top_terms", 6),),
            unique_keywords_by_source=(("google_trends_top_terms", 6),),
            dmas_by_source=(("google_trends_top_terms", 1),),
            bytes_processed=1000, provider_request_count=2, cache_hit=False,
        )

        result = _combine(
            {"status": "SUCCESS", "provider_request_count": 2, "snapshot": snapshot},
            {"status": "NOT_CONFIGURED", "provider_request_count": 0, "records": []},
            fetched_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
        )
        records = {item["canonical_keyword"]: item for item in result["records"]}
        popular = records["popular stable"]["trend_analyses"][0]
        rising = records["low rising"]["trend_analyses"][0]

        self.assertEqual(popular["state"], "STABLE")
        self.assertIn("HOT", popular["labels"])
        self.assertEqual(rising["state"], "RISING")
        self.assertNotIn("HOT", rising["labels"])
        self.assertGreater(rising["trend_score"], popular["trend_score"])
        self.assertIsNone(rising["product_opportunity_score"])

    async def test_resume_after_bigquery_receipt_does_not_fetch_bigquery_again(self):
        bigquery, rss = _BigQuery(), _RSS()
        context = _Context({"progress": {"google_bulk_receipt": {
            "bigquery": {"status": "SUCCESS", "provider_request_count": 2,
                         "snapshot": bigquery.fetch()},
        }}})
        bigquery.calls = 0

        result = await create_handler(
            bigquery_adapter=bigquery, rss_gateway=rss,
            utcnow=lambda: datetime(2026, 12, 5, tzinfo=timezone.utc),
        )(context)

        self.assertEqual(bigquery.calls, 0)
        self.assertEqual(rss.calls, 1)
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["coverage"]["providers"]["google_bigquery"]["bytes_processed"], 100)
        serialized_receipts = json.loads(json.dumps(context.checkpoints))
        replay_context = _Context({"progress": serialized_receipts[-1]})
        replay_bigquery, replay_rss = _BigQuery(), _RSS()
        replay = await create_handler(
            bigquery_adapter=replay_bigquery, rss_gateway=replay_rss,
        )(replay_context)
        self.assertEqual(replay["status"], "SUCCESS")
        self.assertEqual(replay_bigquery.calls, 0)
        self.assertEqual(replay_rss.calls, 0)

    async def test_complete_receipt_is_replayed_without_provider_calls(self):
        snapshot = _BigQuery().fetch()
        saved = {"progress": {"google_bulk_receipt": {
            "bigquery": {"status": "SUCCESS", "provider_request_count": 2,
                         "snapshot": snapshot},
            "rss": {"status": "SUCCESS", "provider_request_count": 1,
                    "records": [], "provider_record_count": 0,
                    "rejected_record_count": 0},
        }}}
        bigquery, rss = _BigQuery(), _RSS()
        result = await create_handler(
            bigquery_adapter=bigquery, rss_gateway=rss,
        )(_Context(saved))

        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(bigquery.calls, 0)
        self.assertEqual(rss.calls, 0)

    async def test_bigquery_only_fetch_skips_rss_and_resumes_saved_receipt(self):
        bigquery, rss = _BigQuery(), _RSS()
        metadata = {"sources": [GOOGLE_SOURCE_ID],
                    "google_provider_scope": "BIGQUERY_ONLY"}
        context = _Context(request_metadata=metadata)

        result = await create_handler(
            bigquery_adapter=bigquery, rss_gateway=rss,
        )(context)

        self.assertEqual(result["status"], "SUCCESS")
        self.assertNotIn("provider_scope", result)
        self.assertEqual(result["coverage"]["provider_scope"], "BIGQUERY_ONLY")
        self.assertEqual(result["coverage"]["providers"]["google_bigquery"]["status"],
                         "SUCCESS")
        self.assertEqual(result["coverage"]["providers"]["google_trends_rss"]["status"],
                         "NOT_REQUESTED")
        self.assertEqual(result["provider_request_count"], 2)
        self.assertEqual(bigquery.calls, 1)
        self.assertEqual(rss.calls, 0)
        self.assertGreaterEqual(len(context.checkpoints), 1)
        self.assertTrue(all(
            "bigquery" in checkpoint["google_bulk_receipt"]
            and "rss" not in checkpoint["google_bulk_receipt"]
            for checkpoint in context.checkpoints
        ))

        bigquery.calls = 0
        resumed = await create_handler(
            bigquery_adapter=bigquery, rss_gateway=rss,
        )(_Context({"progress": context.checkpoints[-1]}, metadata))
        self.assertEqual(resumed["status"], "SUCCESS")
        self.assertEqual(bigquery.calls, 0)
        self.assertEqual(rss.calls, 0)

    async def test_cache_only_miss_makes_no_provider_calls(self):
        bigquery, rss = _BigQuery(), _RSS()
        result = await create_handler(
            bigquery_adapter=bigquery, rss_gateway=rss,
        )(_Context(request_metadata={"cache_only": True}))

        self.assertEqual(result["error_code"], "CACHE_ONLY_MISS")
        self.assertEqual(bigquery.calls, 0)
        self.assertEqual(rss.calls, 0)

    async def test_fresh_live_result_is_reused_without_provider_calls(self):
        now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        bigquery, rss = _BigQuery(), _RSS()
        cache = SharedCache(_Atomic())

        def grant(source_id, _now):
            return CacheGrant(
                source_id, "google-cache-v1", now + timedelta(days=7),
                max_fresh_seconds=3600, max_stale_seconds=7 * 86400,
                max_retention_seconds=7 * 86400, allowed=True,
            )

        handler = create_handler(
            bigquery_adapter=bigquery, rss_gateway=rss, cache=cache,
            resolve_cache_grant=grant, policy_fingerprint="a" * 64,
            utcnow=lambda: now,
        )
        first = await handler(_Context())
        second = await handler(_Context(request_metadata={"cache_only": True}))

        self.assertEqual(first["status"], "SUCCESS")
        self.assertEqual(second["delivery_state"], "CACHED")
        self.assertEqual(second["provider_request_count"], 0)
        self.assertEqual(second["coverage"]["provider_request_count"], 0)
        self.assertEqual(bigquery.calls, 1)
        self.assertEqual(rss.calls, 1)

    async def test_fresh_bigquery_cache_retries_failed_rss_without_refetching_bigquery(self):
        now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        cache = SharedCache(_Atomic())
        rss = _DiagnosticRSS()

        def grant(source_id, _now):
            return CacheGrant(
                source_id, "google-cache-v1", now + timedelta(days=7),
                max_fresh_seconds=3600, max_stale_seconds=7 * 86400,
                max_retention_seconds=7 * 86400, allowed=True,
            )

        first_bigquery = _BigQuery()
        first = await create_handler(
            bigquery_adapter=first_bigquery, rss_gateway=rss, cache=cache,
            resolve_cache_grant=grant, policy_fingerprint="a" * 64,
            utcnow=lambda: now,
        )(_Context())
        self.assertEqual(first["status"], "PARTIAL")

        second_bigquery, second_rss = _BigQuery(), _DiagnosticRSS()
        second = await create_handler(
            bigquery_adapter=second_bigquery, rss_gateway=second_rss, cache=cache,
            resolve_cache_grant=grant, policy_fingerprint="a" * 64,
            utcnow=lambda: now + timedelta(minutes=1),
        )(_Context())

        self.assertEqual(second["status"], "PARTIAL")
        self.assertEqual(second_bigquery.calls, 0)
        self.assertEqual(second_rss.calls, 1)
        providers = second["coverage"]["providers"]
        self.assertEqual(providers["google_bigquery"]["delivery_state"], "CACHED")
        self.assertEqual(providers["google_bigquery"]["provider_request_count"], 0)
        self.assertEqual(providers["google_trends_rss"]["failure_phase"],
                         "REQUEST_DISPATCH")

    async def test_live_rss_success_clears_cached_unavailable_flag(self):
        fetched_at = datetime(2026, 12, 6, tzinfo=timezone.utc)
        cached = {
            "records": [],
            "coverage": {"providers": {"google_bigquery": {"status": "SUCCESS"}}},
            "quality_flags": ["RSS_DATA_UNAVAILABLE", "HISTORICAL_SCORE_NULLS_PRESERVED"],
        }
        rss_result = {
            "status": "SUCCESS", "records": [], "provider_record_count": 0,
            "provider_request_count": 1, "fetched_at": fetched_at.isoformat(),
        }

        combined = _combine_cached_bigquery_with_rss(
            cached, rss_result, fetched_at=fetched_at,
        )

        self.assertEqual(combined["status"], "SUCCESS")
        self.assertNotIn("RSS_DATA_UNAVAILABLE", combined["quality_flags"])
        self.assertIn("RSS_LIMITED_COVERAGE", combined["quality_flags"])
        self.assertIn("HISTORICAL_SCORE_NULLS_PRESERVED", combined["quality_flags"])


if __name__ == "__main__":
    unittest.main()
