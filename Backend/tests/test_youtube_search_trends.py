"""DataForSEO YouTube Search Trends request and response contracts."""

import base64
import json
import unittest
from datetime import date, datetime, timezone

import httpx

from app.collections.store import keyword_record, saved_source_record
from app.jobs.public_admission import SOURCE_POOLS
from app.normal_wikimedia_live_policy import normal_google_live_policy
from app.sources.catalog import YOUTUBE_SEARCH_TRENDS_SOURCE_ID
from app.sources.guarded_collector import CollectionLimits
from app.sources.query_plan import DEFAULT_QUERY_PLAN
from app.sources.youtube_search_trends import (
    DataForSEOYouTubeTrendsClient,
    YouTubeTrendsRequest,
    build_request_payload,
    parse_related_query_response,
)
from app.sources.youtube_search_trends.handler import (
    DataForSEOYouTubeTrendsHandler,
    _records,
)
from app.workers.d5_source_handlers import D5SourceHandlers

FETCHED_AT = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


def provider_response(*, location_code=2840, query_type="google_trends_queries_list"):
    return {
        "status_code": 20000,
        "tasks": [{
            "status_code": 20000,
            "cost": 0.0027,
            "result": [{
                "type": "trends",
                "location_code": location_code,
                "keywords": ["coffee grinder"],
                "datetime": "2026-11-30 11:59:00 +00:00",
                "items": [{
                    "type": query_type,
                    "data": {
                        "top": [
                            {"query": "burr coffee grinder", "value": "100"},
                            {"query": "quiet coffee grinder", "value": "42"},
                        ],
                        "rising": [
                            {"query": "burr coffee grinder", "value": "Breakout"},
                            {"query": "portable coffee grinder", "value": "180"},
                        ],
                    },
                }],
            }],
        }],
    }


class YouTubeTrendsRequestTests(unittest.TestCase):
    def test_builds_fixed_us_youtube_request_with_one_seed_and_two_item_types(self):
        request = YouTubeTrendsRequest(
            seed="coffee grinder",
            seed_keyword_id="keyword-123",
            seed_origin="SAVED_KEYWORD",
            start_date=date(2025, 1, 1),
            end_date=date(2026, 11, 30),
        )

        self.assertEqual(build_request_payload(request), [{
            "keywords": ["coffee grinder"],
            "location_code": 2840,
            "language_code": "en",
            "type": "youtube",
            "item_types": ["google_trends_queries_list", "google_trends_graph"],
            "date_from": "2025-01-01",
            "date_to": "2026-11-30",
        }])

    def test_rejects_seed_text_that_provider_silently_rewrites(self):
        for seed in ("two, seeds", "quoted \"query\"", "coffee grinder+review"):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                YouTubeTrendsRequest(seed=seed)

    def test_preserves_basic_auth_as_transport_header_without_embedding_credentials_in_body(self):
        requests = []

        async def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"ok": True})

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                adapter = DataForSEOYouTubeTrendsClient(
                    client=client, username="demo-login", password="demo-secret"
                )
                await adapter.related_queries(YouTubeTrendsRequest(seed="coffee grinder"))

        import asyncio
        asyncio.run(run())
        self.assertEqual(len(requests), 1)
        self.assertEqual(
            requests[0].headers["Authorization"],
            "Basic " + base64.b64encode(b"demo-login:demo-secret").decode("ascii"),
        )
        self.assertNotIn("demo-secret", requests[0].content.decode("utf-8"))


class YouTubeTrendsResponseTests(unittest.TestCase):
    def test_normalizes_and_deduplicates_without_losing_rising_semantics_or_seed(self):
        request = YouTubeTrendsRequest(
            seed="coffee grinder", seed_keyword_id="kw-1", seed_origin="SAVED_COLLECTION"
        )
        response = httpx.Response(200, json=provider_response())

        result = parse_related_query_response(response, request, fetched_at=FETCHED_AT)

        self.assertEqual(result.source_id, "youtube_search_trends")
        self.assertEqual(result.provider_id, "dataforseo_google_trends")
        self.assertEqual(result.property, "youtube")
        self.assertEqual(result.market_evidence, "US_COUNTRY_SCOPED")
        self.assertEqual(result.request_count, 1)
        self.assertEqual(result.reported_cost_usd, 0.0027)
        self.assertEqual(result.observed_at.isoformat(), "2026-11-30T11:59:00+00:00")
        self.assertEqual(len(result.queries), 3)
        burr = next(item for item in result.queries if item.keyword == "burr coffee grinder")
        self.assertEqual(burr.top_relative_value, "100")
        self.assertEqual(burr.rising_percentage, "Breakout")
        self.assertEqual(burr.seed_keyword_id, "kw-1")
        self.assertEqual(burr.seed_origin, "SAVED_COLLECTION")
        portable = next(item for item in result.queries if item.keyword == "portable coffee grinder")
        self.assertIsNone(portable.top_relative_value)
        self.assertEqual(portable.rising_percentage, "180")

    def test_fails_closed_on_wrong_market_property_seed_or_missing_query_list(self):
        request = YouTubeTrendsRequest(seed="coffee grinder")
        for body in (
            provider_response(location_code=2840 + 1),
            provider_response(query_type="google_trends_graph"),
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                parse_related_query_response(
                    httpx.Response(200, json=body), request, fetched_at=FETCHED_AT
                )

    def test_rejects_failed_or_oversized_response_without_fabricating_empty_success(self):
        request = YouTubeTrendsRequest(seed="coffee grinder")
        failed = {"status_code": 50000, "tasks": []}
        with self.assertRaises(ValueError):
            parse_related_query_response(
                httpx.Response(200, json=failed), request, fetched_at=FETCHED_AT
            )
        oversized = httpx.Response(200, content=b" " * 2_000_001)
        with self.assertRaises(ValueError):
            parse_related_query_response(oversized, request, fetched_at=FETCHED_AT)

    def test_missing_provider_list_values_remain_unavailable(self):
        body = provider_response()
        body["tasks"][0]["result"][0]["items"][0]["data"]["top"] = []
        body["tasks"][0]["result"][0]["items"][0]["data"]["rising"] = []
        result = parse_related_query_response(
            httpx.Response(200, content=json.dumps(body).encode()),
            YouTubeTrendsRequest(seed="coffee grinder"), fetched_at=FETCHED_AT,
        )
        self.assertEqual(result.queries, ())
        self.assertEqual(result.rejected_count, 0)

    def test_candidate_records_use_existing_keyword_and_source_evidence_contracts(self):
        request = YouTubeTrendsRequest(
            seed="coffee grinder", seed_keyword_id="saved-seed-1",
            seed_source_id="wikimedia_pageviews_top_per_country",
            seed_origin="SAVED_KEYWORD",
        )
        result = parse_related_query_response(
            httpx.Response(200, json=provider_response()), request, fetched_at=FETCHED_AT
        )
        source_records = _records(result)
        self.assertEqual(len(source_records), 3)
        first = source_records[0]
        record = keyword_record(first, "youtube_search_trends", "LIVE")
        self.assertIsNotNone(record)
        self.assertEqual(record["source"], "youtube_search_trends")
        self.assertEqual(record["observed_at"], "2026-11-30T11:59:00+00:00")
        restored = saved_source_record(record)
        self.assertEqual(restored["canonical_keyword"], first["canonical_keyword"])
        self.assertEqual(restored["evidence"]["seed_keyword_id"], "saved-seed-1")
        self.assertEqual(restored["evidence"]["seed_source_id"],
                         "wikimedia_pageviews_top_per_country")
        self.assertEqual(restored["evidence"]["provider_rising_percentage"], "Breakout")

    def test_keyword_persistence_rejects_market_or_platform_scope_mismatch(self):
        request = YouTubeTrendsRequest(seed="coffee grinder")
        result = parse_related_query_response(
            httpx.Response(200, json=provider_response()), request, fetched_at=FETCHED_AT
        )
        record = _records(result)[0]
        record["property"] = "web"
        self.assertIsNone(keyword_record(record, "youtube_search_trends", "LIVE"))


class YouTubeTrendsHandlerResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_checkpointed_seed_is_replayed_without_provider_request_or_losing_records(self):
        requests = []

        async def transport(request):
            requests.append(request)
            return httpx.Response(200, json=provider_response())

        seed = YouTubeTrendsRequest(
            seed="coffee grinder", seed_keyword_id="saved-keyword-id",
            seed_source_id="wikimedia_pageviews_top_per_country",
        )

        class Context:
            def __init__(self, snapshot=None):
                self.resume_snapshot = snapshot
                self.saved = []

            def heartbeat(self):
                return "alive"

            def checkpoint(self, value):
                self.saved.append(value)
                return len(self.saved)

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            handler = DataForSEOYouTubeTrendsHandler(
                client=DataForSEOYouTubeTrendsClient(
                    client=client, username="demo-login", password="demo-secret"
                ),
                seed_provider=lambda _context: [seed],
                utcnow=lambda: FETCHED_AT,
            )
            first_context = Context()
            first = await handler(first_context)
            self.assertEqual(first["record_count"], 3)
            saved = first_context.saved[-1]["youtube_search_trends"]
            digest = next(iter(saved["completed"]))
            self.assertEqual(len(requests), 1)

            resumed_context = Context({"progress": {"youtube_search_trends": saved}})
            resumed = await handler(resumed_context)
            self.assertEqual(resumed["status"], "SUCCESS")
            self.assertEqual(resumed["record_count"], 3)
            self.assertEqual(resumed["records"], first["records"])
            self.assertEqual(len(requests), 1)
            self.assertIn(digest, saved["completed"])

    async def test_cache_only_registry_never_calls_provider(self):
        called = []

        async def handler(_context):
            called.append(True)
            raise AssertionError("CACHE_ONLY called the provider")

        handler.__call_mode__ = lambda: "LIVE"
        registry = D5SourceHandlers(
            query_collectors={
                "google_web_serp": None,
                "bing_web_serp": None,
                "youtube_video_search": None,
            },
            wikimedia=None,
            plan=DEFAULT_QUERY_PLAN,
            limits=CollectionLimits(max_queries=1, max_pages_per_query=1, max_requests=1),
            unavailable_mode="LIVE",
            youtube_search_trends_handler=handler,
        )
        cache_handler = registry.build_cache_only()[YOUTUBE_SEARCH_TRENDS_SOURCE_ID]

        class Context:
            def heartbeat(self):
                return "alive"

        result = await cache_handler(Context())
        self.assertEqual(result["error_code"], "CACHE_ONLY_MISS")
        self.assertEqual(result["provider_request_count"], 0)
        self.assertEqual(called, [])


class YouTubeTrendsAdmissionTests(unittest.TestCase):
    def test_uses_a_distinct_provider_pool_when_enabled(self):
        policy = normal_google_live_policy(youtube_search_trends_enabled=True)
        pool = SOURCE_POOLS[YOUTUBE_SEARCH_TRENDS_SOURCE_ID]

        self.assertIn(YOUTUBE_SEARCH_TRENDS_SOURCE_ID, policy.enabled_sources)
        self.assertIn(pool, policy.pools)
        self.assertNotEqual(pool, SOURCE_POOLS["google_web_serp"])
        self.assertNotEqual(pool, SOURCE_POOLS["bing_web_serp"])
        self.assertEqual(policy.pools[pool].max_inflight, 1)


if __name__ == "__main__":
    unittest.main()
