"""Vercel PostgreSQL Fetch gates and surviving request-routing contracts."""

import unittest
from contextlib import asynccontextmanager
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from starlette.requests import Request

from app.api.capabilities import _read_capability_metadata
from app.api.datasets import latest_dataset
from app.main import (
    VercelSharedLiveMiddleware,
    _vercel_fetch_collection_recovery_read_context_required,
    _vercel_fetch_submission_read_context_required,
)
from app.sources.catalog import (
    BING_SOURCE_ID,
    GOOGLE_SOURCE_ID,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
)

_PROJECT = "trendscout-192e4"
_JOB_ID = "a" * 32


class VercelRequestRoutingTests(unittest.TestCase):
    def test_fetch_collection_recovery_uses_provider_free_context(self):
        self.assertTrue(_vercel_fetch_collection_recovery_read_context_required(
            "POST", f"/api/v1/fetches/{_JOB_ID}/collections",
        ))
        self.assertFalse(_vercel_fetch_collection_recovery_read_context_required(
            "GET", f"/api/v1/fetches/{_JOB_ID}/collections",
        ))
    def test_initial_fetch_submission_uses_provider_free_admission_context(self):
        self.assertTrue(_vercel_fetch_submission_read_context_required(
            "POST", "/api/v1/fetches", [(b"idempotency-key", b"test")],
        ))
        self.assertFalse(_vercel_fetch_submission_read_context_required(
            "POST", "/api/v1/fetches",
            [(b"x-trendscout-fetch-continuation", b"1")],
        ))
        self.assertFalse(_vercel_fetch_submission_read_context_required(
            "POST", "/api/v1/fetches/history", [],
        ))

    def test_latest_dataset_uses_available_summary_without_constructing_service(self):
        request = Request({
            "type": "http",
            "method": "GET",
            "path": "/api/v1/datasets/latest",
            "headers": [],
            "state": {
                "latest_dataset_summary_available": True,
                "latest_dataset_summary": {
                    "dataset_id": "cached-dataset",
                    "status": "PARTIAL",
                    "sources": [WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID,
                                BING_SOURCE_ID, YOUTUBE_SOURCE_ID],
                },
            },
        })

        with patch("app.api.datasets._service",
                   side_effect=AssertionError("summary path must not build a service")):
            response = latest_dataset(request)

        self.assertEqual(response["item"]["dataset_id"], "cached-dataset")
        self.assertEqual(response["item"]["status"], "PARTIAL")
        self.assertEqual(response["item"]["restoration_status"], "CACHED")
        self.assertIsNone(response["item"]["age_seconds"])


class VercelSharedLiveTimingTests(unittest.IsolatedAsyncioTestCase):
    async def test_combined_capability_metadata_uses_one_read_result(self):
        calls = []

        def read_combined():
            calls.append("combined")
            return (
                {"admission_status": "AVAILABLE"},
                {"sources": {WIKIMEDIA_SOURCE_ID: {"status": "AVAILABLE"}}},
            )

        runtime, schedule = await _read_capability_metadata(SimpleNamespace(
            capability_metadata_snapshot=read_combined,
            capability_runtime_metadata=lambda: self.fail("separate runtime read"),
            refresh_schedule_metadata=lambda: self.fail("separate schedule read"),
        ))

        self.assertEqual(calls, ["combined"])
        self.assertEqual(runtime["admission_status"], "AVAILABLE")
        self.assertEqual(schedule["sources"][WIKIMEDIA_SOURCE_ID]["status"], "AVAILABLE")

    async def test_failed_combined_capability_read_falls_back_to_parallel_readers(self):
        barrier = Barrier(2)

        def read_combined():
            raise RuntimeError("batch unavailable")

        def read_runtime():
            barrier.wait(timeout=1)
            return {"admission_status": "AVAILABLE"}

        def read_schedule():
            barrier.wait(timeout=1)
            return {"sources": {WIKIMEDIA_SOURCE_ID: {"status": "AVAILABLE"}}}

        runtime, schedule = await _read_capability_metadata(SimpleNamespace(
            capability_metadata_snapshot=read_combined,
            capability_runtime_metadata=read_runtime,
            refresh_schedule_metadata=read_schedule,
        ))

        self.assertEqual(runtime["admission_status"], "AVAILABLE")
        self.assertEqual(schedule["sources"][WIKIMEDIA_SOURCE_ID]["status"], "AVAILABLE")

    async def test_capability_quota_and_schedule_reads_run_concurrently(self):
        barrier = Barrier(2)

        def read_runtime():
            barrier.wait(timeout=1)
            return {"admission_status": "AVAILABLE"}

        def read_schedule():
            barrier.wait(timeout=1)
            return {"sources": {WIKIMEDIA_SOURCE_ID: {"status": "AVAILABLE"}}}

        runtime, schedule = await _read_capability_metadata(SimpleNamespace(
            capability_runtime_metadata=read_runtime,
            refresh_schedule_metadata=read_schedule,
        ))

        self.assertEqual(runtime["admission_status"], "AVAILABLE")
        self.assertEqual(schedule["sources"][WIKIMEDIA_SOURCE_ID]["status"], "AVAILABLE")


    async def test_postgres_request_timing_log_excludes_query_data(self):
        settings = SimpleNamespace(
            environment_profile="vercel",
            vercel_shared_live_enabled=False,
            vercel_postgres_runtime_enabled=True,
            wikimedia_user_agent="TrendScoutTest/0.1",
        )

        @asynccontextmanager
        async def context_factory(*, user_agent, postgres_environment, postgres_schema,
                                  capability_metadata_request):
            self.assertEqual(user_agent, settings.wikimedia_user_agent)
            self.assertIsNone(postgres_environment)
            self.assertEqual(postgres_schema, "trendscout")
            self.assertFalse(capability_metadata_request)
            yield SimpleNamespace(available_sources=frozenset())

        async def endpoint(scope, _receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

        middleware = VercelSharedLiveMiddleware(
            endpoint,
            settings=settings,
            enabled=True,
            postgres_context_factory=context_factory,
        )
        api = FastAPI()
        api.add_api_route("/api/v1/datasets/latest", lambda: {}, methods=["GET"])
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/datasets/latest",
            "query_string": b"token=secret-query-value",
            "headers": [],
            "app": api,
        }
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        with self.assertLogs("app.main", level="INFO") as captured:
            await middleware(scope, receive, send)

        self.assertEqual(messages[0]["status"], 200)
        self.assertIn((b"cache-control", b"no-store"), messages[0]["headers"])
        timing = next(message for message in captured.output
                      if "Vercel PostgreSQL request timing" in message)
        self.assertIn("route=/api/v1/datasets/latest status_code=200", timing)
        self.assertRegex(timing, r"composition_ms=\d+ handler_ms=\d+ total_ms=\d+")
        self.assertNotIn("secret-query-value", timing)





class PostgresFetchCollectionsReuseTests(unittest.IsolatedAsyncioTestCase):
    async def test_completed_worker_results_feed_collections_without_payload_reread(self):
        from app.api.fetches import _run_fetch_and_collections

        fetch_id = "a" * 32
        source_record = {"keyword": "cached trend", "volume": 42}
        worker_result = {
            "job_id": fetch_id,
            "state": "COMPLETED",
            "sources": {
                GOOGLE_SOURCE_ID: {
                    "status": "SUCCESS",
                    "data_mode": "LIVE",
                    "delivery_state": "CACHED",
                    "record_count": 1,
                    "records": [source_record],
                    "coverage": {},
                },
            },
        }
        processed = []

        class CollectionServiceProbe:
            async def process_fetch(self, current_fetch_id, sources, *,
                                    cached_context_only=False, cache_only_fetch=False):
                processed.append((current_fetch_id, sources, cached_context_only, cache_only_fetch))
                return {"status": "COMPLETED"}

        class Distributed:
            postgres_live = True
            firestore_shared_live = False
            collection_service = CollectionServiceProbe()

            async def run_once(self, _owner):
                return worker_result

            def collection_reuse_for_fetch(self, current_fetch_id):
                self.asserted_reuse_id = current_fetch_id
                return {"terminal": True, "collection_input_unchanged": False}

            def status(self, *_args, **_kwargs):
                raise AssertionError("completed worker results should avoid reloading payloads")

        request = SimpleNamespace(
            state=SimpleNamespace(collection_service=None),
            app=SimpleNamespace(state=SimpleNamespace(collection_service=None)),
        )
        distributed = Distributed()

        result = await _run_fetch_and_collections(
            request, distributed, fetch_id, "worker-owner", cached_context_only=True,
        )

        self.assertIs(result, worker_result)
        self.assertEqual(distributed.asserted_reuse_id, fetch_id)
        self.assertEqual(processed, [(
            fetch_id,
            [{**worker_result["sources"][GOOGLE_SOURCE_ID],
              "source_id": GOOGLE_SOURCE_ID}],
            True, True,
        )])

    async def test_recovery_without_worker_result_reads_durable_terminal_payload(self):
        from app.api.fetches import _run_fetch_and_collections

        fetch_id = "c" * 32
        source = {
            "source_id": GOOGLE_SOURCE_ID,
            "status": "SUCCESS",
            "data_mode": "LIVE",
            "delivery_state": "CACHED",
            "record_count": 1,
            "records": [{"keyword": "recovered trend", "volume": 21}],
            "coverage": {},
        }
        processed = []

        class CollectionServiceProbe:
            async def process_fetch(self, current_fetch_id, sources, *,
                                    cached_context_only=False, cache_only_fetch=False):
                processed.append((current_fetch_id, sources, cached_context_only, cache_only_fetch))
                return {"status": "COMPLETED"}

        class Distributed:
            postgres_live = True
            firestore_shared_live = False
            collection_service = CollectionServiceProbe()

            def collection_reuse_for_fetch(self, _fetch_id):
                return {"terminal": True, "collection_input_unchanged": False}

            def status(self, current_fetch_id, *, include_records, include_discovery):
                self.asserted_status_call = (
                    current_fetch_id, include_records, include_discovery
                )
                return {"terminal": True, "fetch_mode": "CACHE_ONLY", "sources": [source]}

        request = SimpleNamespace(
            state=SimpleNamespace(collection_service=None),
            app=SimpleNamespace(state=SimpleNamespace(collection_service=None)),
        )
        distributed = Distributed()

        result = await _run_fetch_and_collections(
            request, distributed, fetch_id, "recovery-owner", run_worker=False,
        )

        self.assertIsNone(result)
        self.assertEqual(distributed.asserted_status_call, (fetch_id, True, False))
        self.assertEqual(processed, [(fetch_id, [source], True, True)])

    async def test_unchanged_postgres_input_skips_collection_processing_without_snapshot_flags(self):
        from app.api.fetches import _process_fetch_collections

        class Distributed:
            firestore_shared_live = False
            postgres_live = True

            def __init__(self):
                self.reuse_calls = []

            def collection_reuse_for_fetch(self, fetch_id):
                self.reuse_calls.append(fetch_id)
                return {
                    "terminal": True,
                    "collection_input_unchanged": True,
                    "dataset_id": "b" * 32,
                }

            def status(self, *args, **kwargs):
                raise AssertionError("unchanged PostgreSQL input should skip status and processing")

        request = SimpleNamespace(
            state=SimpleNamespace(),
            app=SimpleNamespace(state=SimpleNamespace()),
        )
        distributed = Distributed()

        await _process_fetch_collections(request, distributed, "a" * 32)

        self.assertEqual(distributed.reuse_calls, ["a" * 32])
        self.assertFalse(hasattr(request.state, "vercel_fetch_snapshot_unchanged"))
        self.assertFalse(hasattr(request.state, "vercel_fetch_snapshot_required"))


if __name__ == "__main__":
    unittest.main()
