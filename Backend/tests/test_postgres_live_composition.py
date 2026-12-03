"""PostgreSQL LIVE composition stays explicit and does not fetch on startup."""

import os
import unittest
import uuid
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from app.ai.provider import AIProviderRouter
from app.api.analytics import _history_storage
from app.api.runs import read_storage
from app.collections.postgres_store import PostgresCollectionStore
from app.collections.service import CollectionService
from app.google_live_settings import GoogleLiveSettings
from app.jobs.public_admission import AdmissionDenied, PublicAdmission
from app.main import (
    VercelSharedLiveMiddleware,
    _vercel_postgres_lightweight_read_request,
    create_app,
)
from app.normal_wikimedia_live_policy import GOOGLE_STATE_KEY, normal_google_live_policy
from app.orchestration.normal_google_live_composition import (
    _matches_postgres_previous_policy,
    _prepare_postgres_runtime,
    _serpapi_account_evidence_status,
    _should_run_youtube_retention_cleanup,
    normal_google_live_composition,
)
from app.orchestration.postgres_live_composition import postgres_live_composition
from app.orchestration.vercel_postgres_read_composition import vercel_postgres_read_composition
from app.scheduling.postgres import PostgresScheduleStore
from app.settings import Settings
from app.sources.catalog import GOOGLE_SOURCE_ID, SOURCE_CAPABILITIES
from app.sources.serpapi.account import SerpApiAccountClient
from app.storage.postgres_analysis import PostgresAnalysisStorage
from app.storage.postgres_atomic_state import PostgresAtomicStateStore
from app.storage.postgres_connection import postgres_connection
from app.storage.postgres_migrations import apply_migrations


class _NeverReadCredentials:
    def resolve(self, _reference):
        raise AssertionError("composition must not read provider credentials")


def _seed_cutover_readiness(connection, environment, schema, *, now):
    namespace = sql.Identifier(schema)
    connection.execute(sql.SQL("""INSERT INTO {}.keywords
        (id, keyword, normalized, source, project, observed_at, data_mode, evidence)
        VALUES (%s,%s,%s,%s,%s,%s,'LIVE','{{}}'::jsonb)""").format(namespace),
        ("runtime-readiness", "runtime readiness fixture", "runtime readiness fixture",
         "fixture", "test", now.date().isoformat()),
    )
    connection.execute(sql.SQL("""INSERT INTO {}.dataset_snapshots
        (dataset_id,status,data_mode,source_manifest,provider_record_count,
         received_record_count,retained_keyword_count,rejected_record_count,
         observation_start,observation_end,fetched_at,quality_flags,processing_status,
         eligible_keyword_count,assigned_keyword_count,unassigned_keyword_count,created_at)
        VALUES (%s,'PARTIAL','LIVE','[]'::jsonb,0,0,1,0,%s,%s,%s,'[]'::jsonb,
                'MODEL_UNAVAILABLE',1,0,1,%s)""").format(namespace),
        ("runtime-readiness", now.date().isoformat(), now.date().isoformat(), now, now),
    )

    google = GoogleLiveSettings()
    policy = normal_google_live_policy(
        serpapi_daily_budget=google.serpapi_daily_budget,
        serpapi_monthly_budget=google.serpapi_monthly_budget,
        rss_daily_budget=google.rss_daily_budget,
        rss_monthly_budget=google.rss_monthly_budget,
        fetch_starts_per_hour=google.fetch_starts_per_hour,
        bing_enabled=google.paid_bing_approved,
        bing_daily_budget=google.bing_daily_budget,
        youtube_enabled=True,
    )
    store = PostgresAtomicStateStore(environment, schema=schema)
    admission = PublicAdmission(
        store, policy, state_key=GOOGLE_STATE_KEY, require_quota_evidence=True
    )
    admission.initialize_operational_state(now=now)
    admission.set_serpapi_billing_cycle(
        (now.date() + timedelta(days=15)).isoformat(), now=now
    )
    for pool_name in policy.pools:
        for period in ("daily", "monthly"):
            admission.record_quota_window_evidence(
                pool_name,
                period,
                requests=0,
                cost=0,
                evidence_source="isolated_postgres_test_seed",
                now=now,
            )


class PostgresLiveCompositionTests(unittest.IsolatedAsyncioTestCase):
    def test_unknown_quota_policy_rebind_preserves_unknown_and_rejects_usage(self):
        now = datetime.now(timezone.utc)
        state = {
            "schema": 1,
            "policy_digest": "a" * 64,
            "operational_enabled": True,
            "jobs": {}, "keys": {}, "starts": [], "quota": {}, "inflight": {},
            "quota_verification": {
                "old_pool": {
                    "daily": {"window": "old_pool:day:2026-12-03", "status": "UNKNOWN"},
                    "monthly": {"window": "old_pool:month:2026-12", "status": "UNKNOWN"},
                },
            },
        }

        class MemoryAtomicStore:
            def transact(self, _key, operation):
                nonlocal state
                state, result = operation(state)
                return result

        settings = GoogleLiveSettings()
        policy = normal_google_live_policy(
            serpapi_daily_budget=settings.serpapi_daily_budget,
            serpapi_monthly_budget=settings.serpapi_monthly_budget,
            rss_daily_budget=settings.rss_daily_budget,
            rss_monthly_budget=settings.rss_monthly_budget,
            fetch_starts_per_hour=settings.fetch_starts_per_hour,
            bing_enabled=settings.paid_bing_approved,
            bing_daily_budget=settings.bing_daily_budget,
            youtube_enabled=True,
        )
        admission = PublicAdmission(
            MemoryAtomicStore(), policy, state_key=GOOGLE_STATE_KEY,
            require_quota_evidence=True,
        )
        result = admission.migrate_unobserved_policy_state(
            authorization_note="GOAL_AUTHORIZED_UNKNOWN_QUOTA_REBIND_V1", now=now,
        )
        self.assertTrue(result["migrated"])
        self.assertEqual(state["quota"], {})
        self.assertEqual(state["starts"], [])
        self.assertTrue(state["policy_migration_audit"][-1]["unknown_quota_status_preserved"])
        admission.initialize_operational_state(now=now)
        expected_unknown_pools = {"serpapi", "wikimedia", "youtube", "youtube_other"}
        self.assertEqual(
            admission.quota_unknown_pools(
                source_ids=tuple(sorted(policy.enabled_sources)), now=now,
            ),
            tuple(sorted(expected_unknown_pools)),
        )

        state["quota"]["serpapi:day:2026-12-03"] = {"requests": 1, "cost": 1}
        state["policy_digest"] = "b" * 64
        with self.assertRaises(AdmissionDenied) as denied:
            admission.migrate_unobserved_policy_state(
                authorization_note="GOAL_AUTHORIZED_UNKNOWN_QUOTA_REBIND_V1", now=now,
            )
        self.assertEqual(denied.exception.code, "POLICY_MIGRATION_UNSAFE")

    def test_owner_youtube_policy_matching_skips_predecessors_without_youtube(self):
        settings = GoogleLiveSettings()

        def policy(youtube_enabled):
            return normal_google_live_policy(
                serpapi_daily_budget=settings.serpapi_daily_budget,
                serpapi_monthly_budget=settings.serpapi_monthly_budget,
                rss_daily_budget=settings.rss_daily_budget,
                rss_monthly_budget=settings.rss_monthly_budget,
                fetch_starts_per_hour=settings.fetch_starts_per_hour,
                bing_enabled=settings.paid_bing_approved,
                bing_daily_budget=settings.bing_daily_budget,
                youtube_enabled=youtube_enabled,
            )

        disabled = policy(False)
        self.assertFalse(_matches_postgres_previous_policy(
            object(), disabled, "irrelevant", youtube_manual_live=True,
        ))

        store = SimpleNamespace(transact=lambda _key, operation: operation({}))
        enabled = policy(True)
        digest = PublicAdmission(
            store, enabled, state_key=GOOGLE_STATE_KEY,
            owner_manual_youtube_live=True, require_quota_evidence=True,
        ).policy_digest
        self.assertTrue(_matches_postgres_previous_policy(
            store, enabled, digest, youtube_manual_live=True,
        ))

    def test_capability_get_validates_postgres_without_initializing_source_rows(self):
        environment = {"DATABASE_URL": "masked"}
        with patch(
            "app.storage.postgres_runtime.verify_postgres_runtime"
        ) as verify, patch(
            "app.storage.postgres_runtime.initialize_postgres_runtime_defaults"
        ) as initialize:
            _prepare_postgres_runtime(
                environment, "trendscout", capability_metadata_request=True,
            )

        verify.assert_called_once_with(environment, schema="trendscout")
        initialize.assert_not_called()

    def test_mutating_composition_still_initializes_postgres_source_rows(self):
        environment = {"DATABASE_URL": "masked"}
        with patch(
            "app.storage.postgres_runtime.verify_postgres_runtime"
        ) as verify, patch(
            "app.storage.postgres_runtime.initialize_postgres_runtime_defaults"
        ) as initialize:
            _prepare_postgres_runtime(
                environment, "trendscout", capability_metadata_request=False,
            )

        initialize.assert_called_once_with(environment, schema="trendscout")
        verify.assert_not_called()

    def test_capability_reads_skip_startup_youtube_retention_cleanup(self):
        self.assertFalse(_should_run_youtube_retention_cleanup(
            preserve_expired_data=False, uses_firestore=False,
            capability_metadata_request=True,
        ))
        self.assertTrue(_should_run_youtube_retention_cleanup(
            preserve_expired_data=False, uses_firestore=False,
            capability_metadata_request=False,
        ))
        self.assertFalse(_should_run_youtube_retention_cleanup(
            preserve_expired_data=True, uses_firestore=False,
            capability_metadata_request=False,
        ))
        self.assertFalse(_should_run_youtube_retention_cleanup(
            preserve_expired_data=False, uses_firestore=True,
            capability_metadata_request=False,
        ))

    def test_capability_reads_skip_serpapi_account_evidence_preflight(self):
        admission = SimpleNamespace(
            serpapi_account_evidence_needed=Mock(
                side_effect=AssertionError("capability reads must remain provider-free")
            )
        )

        result = _serpapi_account_evidence_status(
            admission, now=datetime.now(timezone.utc),
            capability_metadata_request=True,
        )

        self.assertEqual(result, (False, False))
        admission.serpapi_account_evidence_needed.assert_not_called()

    def test_invalid_serpapi_account_evidence_does_not_abort_runtime_composition(self):
        admission = SimpleNamespace(
            serpapi_account_evidence_needed=Mock(
                side_effect=AdmissionDenied("STATE_INVALID")
            )
        )

        result = _serpapi_account_evidence_status(
            admission, now=datetime.now(timezone.utc),
            capability_metadata_request=False,
        )

        self.assertEqual(result, (False, True))
        admission.serpapi_account_evidence_needed.assert_called_once()

    async def test_lightweight_read_composition_constructs_only_collection_store(self):
        store = object()
        with patch.dict(os.environ, {"VERCEL": "1"}), patch(
            "app.collections.postgres_store.PostgresCollectionStore", return_value=store,
        ) as create_store:
            async with vercel_postgres_read_composition(
                postgres_environment={"DATABASE_URL": "masked"},
                ai_product_library=False,
            ) as facade:
                self.assertIsInstance(facade.collection_service, CollectionService)
                self.assertIs(facade.collection_service.store, store)
                self.assertFalse(facade.collection_service.fetch_model_inference_enabled)
                self.assertIsNone(facade.collection_service.ai_engine)
                self.assertIsNone(facade.ai_service)
                self.assertEqual(facade.data_mode, "LIVE")
            create_store.assert_called_once_with(
                {"DATABASE_URL": "masked"}, schema="trendscout", data_mode_scope="LIVE",
            )

    async def test_collection_job_read_composition_attaches_shared_ai_state_without_provider_calls(self):
        store = object()
        ai_state_store = SimpleNamespace(transact=lambda operation: operation({}))
        with patch.dict(os.environ, {"VERCEL": "1"}), patch(
            "app.collections.postgres_store.PostgresCollectionStore", return_value=store,
        ), patch(
            "app.storage.postgres_atomic_state.PostgresAtomicStateStore",
            return_value=ai_state_store,
        ):
            async with vercel_postgres_read_composition(
                postgres_environment={"DATABASE_URL": "masked"},
                ai_service_required=True,
            ) as facade:
                self.assertIs(facade.ai_service.state_store, ai_state_store)
                self.assertIsNone(facade.collection_service.ai_engine)
                self.assertFalse(facade.collection_service.fetch_model_inference_enabled)
                self.assertEqual(facade.ai_service.config.data_profile, "PUBLIC_DATA")

    def test_persisted_get_routes_select_provider_free_composition_only(self):
        for path in (
            "/api/v1/dashboard/bootstrap",
            "/api/v1/analytics/overview",
            "/api/v1/collections",
            "/api/v1/collections/topic-123",
            "/api/v1/datasets/latest/keywords",
            "/api/v1/ai/product-ideas",
            "/api/v1/collections/jobs/fetch-123",
        ):
            with self.subTest(path=path):
                self.assertTrue(_vercel_postgres_lightweight_read_request("GET", path))
        for method, path in (
            ("POST", "/api/v1/collections"),
            ("POST", "/api/v1/fetches"),
            ("GET", "/api/v1/capabilities"),
            ("GET", "/api/v1/ai/jobs/job-123"),
        ):
            with self.subTest(method=method, path=path):
                self.assertFalse(_vercel_postgres_lightweight_read_request(method, path))

    async def test_postgres_unavailable_fails_closed_without_firestore_fallback(self):
        settings = Settings.from_environment({
            "VERCEL": "1",
            "TREND_SCOUT_RUN_MODE": "live",
            "TREND_SCOUT_POSTGRES_RUNTIME_ENABLED": "true",
            "DATABASE_URL": "postgresql://runtime.invalid/db",
            "DATABASE_URL_UNPOOLED": "postgresql://runtime.invalid/db",
        })
        firestore_calls = []

        @asynccontextmanager
        async def unavailable_context(**_kwargs):
            raise RuntimeError("connection unavailable")
            yield None

        async def firestore_factory(_token):
            firestore_calls.append(True)
            raise AssertionError("PostgreSQL runtime must not fall back to Firestore")

        async def app(_scope, _receive, _send):
            raise AssertionError("unavailable PostgreSQL request reached the app")

        middleware = VercelSharedLiveMiddleware(
            app,
            settings=settings,
            enabled=True,
            client_factory=firestore_factory,
            postgres_environment={
                "DATABASE_URL": "postgresql://runtime.invalid/db",
                "DATABASE_URL_UNPOOLED": "postgresql://runtime.invalid/db",
            },
            postgres_context_factory=unavailable_context,
        )
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        await middleware({
            "type": "http",
            "method": "GET",
            "path": "/api/v1/collections",
            "headers": [],
            "state": {},
        }, receive, send)
        starts = [item for item in messages if item["type"] == "http.response.start"]
        bodies = [item.get("body", b"") for item in messages if item["type"] == "http.response.body"]
        self.assertEqual(starts[0]["status"], 503)
        self.assertIn(b"POSTGRES_RUNTIME_UNAVAILABLE", b"".join(bodies))
        self.assertEqual(firestore_calls, [])

    async def test_shared_local_and_vercel_composition_reads_and_writes_one_schema(self):
        url = os.environ.get("TRENDSCOUT_TEST_POSTGRES_URL")
        if not url:
            self.skipTest("TRENDSCOUT_TEST_POSTGRES_URL is not configured")
        environment = {"DATABASE_URL": url, "DATABASE_URL_UNPOOLED": url}
        schema = "ts_test_" + uuid.uuid4().hex
        namespace = sql.Identifier(schema)
        schema_created = False
        local_settings = Settings.from_environment({
            "TREND_SCOUT_ENVIRONMENT": "local",
            "TREND_SCOUT_RUN_MODE": "live",
            "TREND_SCOUT_READ_ONLY": "false",
            "TREND_SCOUT_PUBLIC_FETCH_ENABLED": "false",
            "TREND_SCOUT_POSTGRES_RUNTIME_ENABLED": "true",
            "DATABASE_URL": url,
            "DATABASE_URL_UNPOOLED": url,
            "WIKIMEDIA_USER_AGENT": "TrendScoutTest/1.0 (https://example.invalid)",
        })

        @asynccontextmanager
        async def local_context():
            async with postgres_live_composition(
                runtime_scope="LOCAL",
                user_agent=local_settings.wikimedia_user_agent,
                google_settings=GoogleLiveSettings(),
                credential_provider=_NeverReadCredentials(),
                postgres_environment=environment,
                postgres_schema=schema,
            ) as facade:
                yield facade

        safe_provider_environment = {
            "SERPAPI_API_KEY": "",
            "YOUTUBE_API_KEY": "",
            "GROQ_API_KEY": "",
            "CLOUDFLARE_ACCOUNT_ID": "",
            "CLOUDFLARE_API_TOKEN": "",
            "TRENDSCOUT_AI_ENABLED": "false",
            "TRENDSCOUT_AI_DATA_PROFILE": "PUBLIC_DATA",
            "TREND_SCOUT_GOOGLE_TRENDS_APPROVED": "false",
            "TREND_SCOUT_GOOGLE_RSS_APPROVED": "false",
            "TREND_SCOUT_GOOGLE_SERP_APPROVED": "false",
            "TREND_SCOUT_BING_SERP_APPROVED": "false",
            "TREND_SCOUT_SERPAPI_BING_POLICY_MIGRATION_APPROVED": "false",
            "TREND_SCOUT_SERPAPI_ACCOUNT_API_APPROVED": "false",
            "TREND_SCOUT_YOUTUBE_LIVE_APPROVED": "false",
            "TREND_SCOUT_SCHEDULER_ENABLED": "false",
            "TREND_SCOUT_POSTGRES_SCHEMA": schema,
        }

        with postgres_connection(environment, direct=True) as connection:
            connection.autocommit = True
            self.assertFalse(connection.execute(
                "SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname=%s)", (schema,)
            ).fetchone()[0])
            try:
                schema_created = True
                apply_migrations(connection, schema=schema)
                with patch.dict(os.environ, safe_provider_environment, clear=False):
                    local_app = create_app(
                        settings=local_settings,
                        local_live_opt_in=True,
                        local_live_context_factory=local_context,
                        postgres_environment=environment,
                        postgres_schema=schema,
                    )
                    with patch(
                        "app.collections.store.CollectionStore.local",
                        side_effect=AssertionError("PostgreSQL runtime must not open SQLite"),
                    ), patch(
                        "app.orchestration.normal_google_live_composition."
                        "LocalSQLiteAtomicStateStore.for_local_live",
                        side_effect=AssertionError("PostgreSQL runtime must not open SQLite"),
                    ):
                        with TestClient(
                            local_app.app, base_url="http://127.0.0.1:8000"
                        ) as local_client:
                            self.assertEqual(
                                local_app.app.state.distributed_public_fetch.runtime_persistence_backend,
                                "POSTGRESQL",
                            )
                            self.assertIsInstance(
                                local_app.app.state.collection_service.store,
                                PostgresCollectionStore,
                            )
                            self.assertIsInstance(
                                local_app.app.state.ai_service.state_store,
                                PostgresAtomicStateStore,
                            )
                            self.assertEqual(
                                local_app.app.state.ai_service.config.data_profile,
                                "PUBLIC_DATA",
                            )
                            self.assertFalse(
                                local_app.app.state.collection_service.fetch_model_inference_enabled
                            )
                            self.assertIsNone(local_app.app.state.collection_service.ai_engine)
                            self.assertIsInstance(
                                local_app.app.state.postgres_analysis_storage,
                                PostgresAnalysisStorage,
                            )
                            self.assertIsInstance(
                                local_app.app.state.scheduler_store,
                                PostgresScheduleStore,
                            )
                            for table in ("keywords", "dataset_snapshots", "fetch_jobs"):
                                self.assertEqual(connection.execute(
                                    sql.SQL("SELECT COUNT(*) FROM {}.{}").format(
                                        namespace, sql.Identifier(table),
                                    )
                                ).fetchone()[0], 0)
                            latest = local_client.get("/api/v1/datasets/latest")
                            self.assertEqual(latest.status_code, 200, latest.text)
                            self.assertIsNone(latest.json()["item"])
                            keywords = local_client.get("/api/v1/datasets/latest/keywords")
                            self.assertEqual(keywords.status_code, 200, keywords.text)
                            self.assertEqual(keywords.json()["items"], [])
                            for path in (
                                "/api/v1/algorithms/results",
                                "/api/v1/analytics/overview",
                                "/api/v1/ai/capabilities",
                                "/api/v1/runs/history?limit=20",
                                "/api/v1/scheduler",
                            ):
                                read_response = local_client.get(path)
                                self.assertEqual(
                                    read_response.status_code, 200,
                                    f"{path}: {read_response.text}",
                                )
                            self.assertEqual(
                                local_client.get("/api/v1/collections").json()["items"],
                                [],
                            )
                            local_capabilities = local_client.get(
                                "/api/v1/capabilities"
                            )
                            self.assertEqual(
                                local_capabilities.status_code, 200,
                                local_capabilities.text,
                            )
                            self.assertTrue(
                                local_capabilities.json()["fetch_enabled"]
                            )
                            self.assertIsNone(
                                local_capabilities.json()["fetch_block_reason"]
                            )
                            accepted_fetch = local_client.post(
                                "/api/v1/fetches",
                                json={"sources": [GOOGLE_SOURCE_ID]},
                                headers={
                                    "Origin": "http://127.0.0.1:8000",
                                    "Idempotency-Key": "db04-unknown-quota-on-demand-001",
                                },
                            )
                            self.assertEqual(accepted_fetch.status_code, 202)
                            self.assertEqual(accepted_fetch.json()["fetch_mode"], "LIVE")
                            first = local_client.post(
                                "/api/v1/collections",
                                json={"name": "Local PostgreSQL write"},
                                headers={"Origin": "http://127.0.0.1:8000"},
                            )
                            self.assertEqual(first.status_code, 201, first.text)
                            local_store = local_app.app.state.collection_service.store

                vercel_settings = Settings.from_environment({
                    "VERCEL": "1",
                    "TREND_SCOUT_RUN_MODE": "live",
                    "TREND_SCOUT_POSTGRES_RUNTIME_ENABLED": "true",
                    "DATABASE_URL": url,
                    "DATABASE_URL_UNPOOLED": url,
                    "WIKIMEDIA_USER_AGENT": "TrendScoutTest/1.0 (https://example.invalid)",
                })
                with patch.dict(os.environ, {
                    "VERCEL": "1", **safe_provider_environment,
                    "TRENDSCOUT_AI_ENABLED": "true",
                }, clear=False):
                    vercel_app = create_app(
                        settings=vercel_settings,
                        vercel_postgres_environment=environment,
                        vercel_postgres_schema=schema,
                    )
                    vercel_profiles = []
                    vercel_ai_settings = []
                    original_router_init = AIProviderRouter.__init__
                    original_collection_init = CollectionService.__init__

                    def capture_vercel_profile(router, *args, **kwargs):
                        vercel_profiles.append(kwargs.get("data_profile"))
                        original_router_init(router, *args, **kwargs)

                    def capture_collection_profile(collection_service, store,
                                                   entity_context_resolver=None, **kwargs):
                        vercel_ai_settings.append(dict(kwargs))
                        original_collection_init(
                            collection_service, store, entity_context_resolver, **kwargs,
                        )

                    base_url = "https://trend-scout-mu.vercel.app"
                    with patch.object(AIProviderRouter, "__init__", capture_vercel_profile), \
                            patch.object(CollectionService, "__init__", capture_collection_profile):
                        with TestClient(vercel_app, base_url=base_url) as vercel_client:
                            names = [item["name"] for item in vercel_client.get(
                                "/api/v1/collections"
                            ).json()["items"]]
                            self.assertIn("Local PostgreSQL write", names)
                            second = vercel_client.post(
                                "/api/v1/collections",
                                json={"name": "Vercel PostgreSQL write"},
                                headers={"Origin": base_url},
                            )
                            self.assertEqual(second.status_code, 201, second.text)
                    self.assertTrue(vercel_profiles)
                    self.assertEqual(set(vercel_profiles), {"PUBLIC_DATA"})
                    self.assertTrue(any(
                        item.get("fetch_model_inference_enabled") is True
                        and item.get("ai_engine") is not None for item in vercel_ai_settings
                    ))

                with patch.dict(os.environ, {
                    **safe_provider_environment, "TRENDSCOUT_AI_ENABLED": "true",
                }, clear=False):
                    os.environ.pop("VERCEL", None)
                    async with postgres_live_composition(
                        runtime_scope="LOCAL",
                        user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                        google_settings=GoogleLiveSettings(),
                        credential_provider=_NeverReadCredentials(),
                        postgres_environment=environment,
                        postgres_schema=schema,
                    ) as facade:
                        self.assertTrue(facade.collection_service.fetch_model_inference_enabled)
                        self.assertIs(facade.collection_service.ai_engine, facade.ai_service)
                    async with postgres_live_composition(
                        runtime_scope="LOCAL",
                        user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                        google_settings=GoogleLiveSettings(),
                        credential_provider=_NeverReadCredentials(),
                        postgres_environment=environment,
                        postgres_schema=schema,
                        defer_ai_classification=True,
                    ) as facade:
                        self.assertFalse(facade.collection_service.fetch_model_inference_enabled)
                        self.assertIs(facade.collection_service.ai_engine, facade.ai_service)
                self.assertIn(
                    "Vercel PostgreSQL write",
                    [item["name"] for item in local_store.list_collections()],
                )
                with patch.dict(os.environ, safe_provider_environment, clear=False):
                    with TestClient(
                        local_app.app, base_url="http://127.0.0.1:8000"
                    ) as local_client:
                        local_names = [item["name"] for item in local_client.get(
                            "/api/v1/collections"
                        ).json()["items"]]
                self.assertIn("Vercel PostgreSQL write", local_names)
            finally:
                if schema_created:
                    connection.execute(
                        sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(namespace)
                    )

    async def test_unknown_serpapi_cycle_is_reconciled_by_account_api_without_search(self):
        url = os.environ.get("TRENDSCOUT_TEST_POSTGRES_URL")
        if not url:
            self.skipTest("TRENDSCOUT_TEST_POSTGRES_URL is not configured")
        environment = {"DATABASE_URL": url, "DATABASE_URL_UNPOOLED": url}
        schema = "ts_test_" + uuid.uuid4().hex
        created = False
        account_requests = []

        async def account_handler(request):
            account_requests.append(request.url.path)
            return httpx.Response(
                200,
                headers={"Content-Type": "application/json"},
                json={
                    "account_status": "Active",
                    "searches_per_month": 250,
                    "plan_searches_left": 208,
                    "total_searches_left": 208,
                    "this_month_usage": 42,
                    "this_hour_searches": 0,
                    "account_rate_limit_per_hour": 250,
                    "plan_renewal_date": "2026-12-11",
                },
            )

        account_client = SerpApiAccountClient.offline_fixture(
            "offline-account-key", transport=httpx.MockTransport(account_handler),
            clock=lambda: datetime(2026, 11, 26, 8, 5, tzinfo=timezone.utc),
        )

        async def fake_controlled_network(_cls, _key, **_kwargs):
            return account_client

        with postgres_connection(environment, direct=True) as connection:
            connection.autocommit = True
            try:
                apply_migrations(connection, schema=schema)
                created = True
                with patch.object(
                    SerpApiAccountClient,
                    "controlled_network",
                    classmethod(fake_controlled_network),
                ):
                    async with normal_google_live_composition(
                        user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                        google_settings=GoogleLiveSettings(account_api_approved=True),
                        credential_provider=type(
                            "OfflineCredentials", (),
                            {"resolve": lambda self, reference:
                             "offline-serpapi-key" if reference == "SERPAPI_API_KEY" else None},
                        )(),
                        postgres_environment=environment,
                        postgres_schema=schema,
                        utcnow=lambda: datetime(2026, 11, 26, 8, 5, tzinfo=timezone.utc),
                    ) as facade:
                        state = facade.admission.store.read_many(
                            [GOOGLE_STATE_KEY]
                        )[GOOGLE_STATE_KEY]
                        self.assertEqual(facade.google_account_quota_state["status"], "AVAILABLE")
                        self.assertEqual(
                            state["quota"]["serpapi:cycle:2026-12-11"],
                            {"requests": 42, "cost": 42},
                        )
                        self.assertEqual(
                            state["quota_verification"]["serpapi"]["monthly"]["status"],
                            "VERIFIED",
                        )
                        self.assertEqual(
                            state["quota_verification"]["serpapi"]["daily"]["status"],
                            "UNKNOWN",
                        )
                        self.assertFalse(facade.normal_bing_live)
                        self.assertFalse(facade.normal_youtube_live)
                await_account_close = account_client.aclose()
                if hasattr(await_account_close, "__await__"):
                    await await_account_close
                self.assertEqual(account_requests, ["/account.json"])
            finally:
                if created:
                    connection.execute(
                        sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
                    )

    async def test_empty_postgres_fresh_start_serves_empty_reads_and_blocks_live_fetch(self):
        url = os.environ.get("TRENDSCOUT_TEST_POSTGRES_URL")
        if not url:
            self.skipTest("TRENDSCOUT_TEST_POSTGRES_URL is not configured")
        environment = {"DATABASE_URL": url, "DATABASE_URL_UNPOOLED": url}
        schema = "ts_test_" + uuid.uuid4().hex
        namespace = sql.Identifier(schema)
        schema_created = False
        source_id = SOURCE_CAPABILITIES[0].source_id
        source_configuration = {"operator_setting": "keep"}
        settings = Settings.from_environment({
            "VERCEL": "1",
            "TREND_SCOUT_RUN_MODE": "live",
            "TREND_SCOUT_POSTGRES_RUNTIME_ENABLED": "true",
            "DATABASE_URL": url,
            "DATABASE_URL_UNPOOLED": url,
            "TREND_SCOUT_SCHEDULER_ENABLED": "false",
            "WIKIMEDIA_USER_AGENT": "TrendScoutTest/1.0 (https://example.invalid)",
        })
        safe_provider_environment = {
            "VERCEL": "1",
            "SERPAPI_API_KEY": "",
            "YOUTUBE_API_KEY": "",
            "GROQ_API_KEY": "",
            "CLOUDFLARE_ACCOUNT_ID": "",
            "CLOUDFLARE_API_TOKEN": "",
            "TREND_SCOUT_GOOGLE_TRENDS_APPROVED": "false",
            "TREND_SCOUT_GOOGLE_RSS_APPROVED": "false",
            "TREND_SCOUT_GOOGLE_SERP_APPROVED": "false",
            "TREND_SCOUT_BING_SERP_APPROVED": "false",
            "TREND_SCOUT_SERPAPI_BING_POLICY_MIGRATION_APPROVED": "false",
            "TREND_SCOUT_SERPAPI_ACCOUNT_API_APPROVED": "false",
            "TREND_SCOUT_YOUTUBE_LIVE_APPROVED": "false",
            "TREND_SCOUT_SCHEDULER_ENABLED": "false",
        }

        with postgres_connection(environment, direct=True) as connection:
            connection.autocommit = True
            self.assertFalse(connection.execute(
                "SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname=%s)", (schema,)
            ).fetchone()[0])
            try:
                apply_migrations(connection, schema=schema)
                schema_created = True
                with patch.dict(os.environ, safe_provider_environment, clear=False):
                    application = create_app(
                        settings=settings,
                        vercel_postgres_environment=environment,
                        vercel_postgres_schema=schema,
                    )
                    connection.execute(
                        sql.SQL("UPDATE {}.sources SET configuration=%s::jsonb WHERE id=%s")
                        .format(namespace), (Jsonb(source_configuration), source_id),
                    )
                    # A second startup must preserve source configuration and avoid
                    # duplicating the idempotently initialized source catalog.
                    create_app(
                        settings=settings,
                        vercel_postgres_environment=environment,
                        vercel_postgres_schema=schema,
                    )
                    self.assertEqual(connection.execute(
                        sql.SQL("SELECT COUNT(*) FROM {}.sources").format(namespace)
                    ).fetchone()[0], len(SOURCE_CAPABILITIES))
                    self.assertEqual(connection.execute(
                        sql.SQL("SELECT configuration FROM {}.sources WHERE id=%s")
                        .format(namespace), (source_id,),
                    ).fetchone()[0], source_configuration)

                    base_url = "https://trend-scout-mu.vercel.app"
                    with TestClient(application, base_url=base_url) as client:
                        latest = client.get("/api/v1/datasets/latest")
                        self.assertEqual(latest.status_code, 200, latest.text)
                        self.assertIsNone(latest.json()["item"])

                        keywords = client.get("/api/v1/datasets/latest/keywords")
                        self.assertEqual(keywords.status_code, 200, keywords.text)
                        self.assertEqual(keywords.json()["items"], [])
                        self.assertEqual(keywords.json()["total"], 0)

                        collections = client.get("/api/v1/collections")
                        self.assertEqual(collections.status_code, 200, collections.text)
                        self.assertEqual(collections.json()["items"], [])

                        for path in (
                            "/api/v1/runs/history?limit=20",
                            "/api/v1/analytics/overview",
                            "/api/v1/algorithms/results",
                            "/api/v1/dashboard/bootstrap",
                            "/api/v1/scheduler",
                        ):
                            read_response = client.get(path)
                            self.assertEqual(
                                read_response.status_code, 200,
                                f"{path}: {read_response.text}",
                            )

                        capabilities = client.get("/api/v1/capabilities")
                        self.assertEqual(
                            capabilities.status_code, 200, capabilities.text
                        )
                        self.assertFalse(capabilities.json()["fetch_enabled"])
                        self.assertEqual(
                            capabilities.json()["fetch_block_reason"],
                            "QUOTA_UNKNOWN",
                        )

                        blocked_fetch = client.post(
                            "/api/v1/fetches",
                            json={"sources": [GOOGLE_SOURCE_ID]},
                            headers={
                                "Origin": base_url,
                                "Idempotency-Key": "db02-fresh-start-blocked-001",
                            },
                        )
                        self.assertEqual(blocked_fetch.status_code, 503)
                        self.assertEqual(
                            blocked_fetch.json()["detail"]["code"],
                            "QUOTA_UNKNOWN",
                        )

                for table in ("keywords", "dataset_snapshots", "fetch_jobs"):
                    self.assertEqual(
                        connection.execute(
                            sql.SQL("SELECT COUNT(*) FROM {}.{}").format(
                                namespace, sql.Identifier(table),
                            )
                        ).fetchone()[0],
                        0,
                        f"Fresh Start must leave {table} empty",
                    )
                state = PostgresAtomicStateStore(
                    environment, schema=schema
                ).read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
                self.assertEqual(state["jobs"], {})
                self.assertEqual(state["quota"], {})
                self.assertEqual(state["starts"], [])
                self.assertTrue(all(
                    value["daily"]["status"] == "UNKNOWN"
                    and value["monthly"]["status"] == "UNKNOWN"
                    for value in state["quota_verification"].values()
                ))
            finally:
                if schema_created:
                    connection.execute(
                        sql.SQL("DROP SCHEMA {} CASCADE").format(namespace)
                    )

    async def test_explicit_postgres_composition_constructs_without_provider_requests(self):
        url = os.environ.get("TRENDSCOUT_TEST_POSTGRES_URL")
        if not url:
            self.skipTest("TRENDSCOUT_TEST_POSTGRES_URL is not configured")
        environment = {"DATABASE_URL": url, "DATABASE_URL_UNPOOLED": url}
        schema = "ts_test_" + uuid.uuid4().hex
        clock = [datetime.now(timezone.utc)]
        created = False
        with postgres_connection(environment, direct=True) as connection:
            connection.autocommit = True
            self.assertFalse(connection.execute(
                "SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname=%s)", (schema,)
            ).fetchone()[0])
            try:
                apply_migrations(connection, schema=schema)
                created = True
                _seed_cutover_readiness(
                    connection, environment, schema, now=clock[0]
                )
                async with normal_google_live_composition(
                    user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                    google_settings=GoogleLiveSettings(),
                    credential_provider=_NeverReadCredentials(),
                    postgres_environment=environment,
                    postgres_schema=schema,
                    utcnow=lambda: clock[0],
                ) as facade:
                    self.assertTrue(facade.normal_google_live)
                    self.assertTrue(facade.postgres_live)
                    self.assertEqual(facade.data_mode, "LIVE")
                    self.assertIs(type(facade.admission.store), PostgresAtomicStateStore)
                    self.assertIs(type(facade.collection_store), PostgresCollectionStore)
                    self.assertEqual(facade.postgres_schema, schema)
                    self.assertTrue(facade.google_capabilities["local_only"])

                    source_ids = sorted(facade.admission.policy.enabled_sources)
                    handler_calls = []

                    def cached_handler(context):
                        handler_calls.append(context.source_id)
                        return {
                            "status": "SUCCESS",
                            "data_mode": "LIVE",
                            "delivery_state": "CACHED",
                            "provider_request_count": 0,
                            "record_count": 1,
                            "records": [{"keyword": f"cached-{context.source_id}"}],
                            "quality_flags": [],
                            "coverage": {
                                "provider_request_count": 0,
                                "refresh_provider_request_count": 0,
                            },
                        }

                    cached_handler.__trendscout_data_mode__ = "LIVE"
                    facade.worker.handlers = {
                        source_id: cached_handler for source_id in source_ids
                    }
                    facade.worker.source_modes = {
                        source_id: "LIVE" for source_id in source_ids
                    }
                    accepted = facade.submit(
                        "postgres-cached-continuation-0001", source_ids=source_ids,
                    )
                    outcome = await facade.run_slice(
                        "postgres-cache-test-worker", accepted["job_id"], max_sources=1,
                    )
                    self.assertEqual(outcome["state"], "COMPLETED")
                    self.assertEqual(handler_calls, list(facade.worker.source_order))
                    self.assertEqual(set(outcome["sources"]), set(source_ids))
                    self.assertTrue(all(
                        result["delivery_state"] == "CACHED"
                        and result["provider_request_count"] == 0
                        for result in outcome["sources"].values()
                    ))
                    terminal = facade.status(accepted["job_id"], include_records=True)
                    self.assertEqual(terminal["status"], "COMPLETED")
                    self.assertEqual(terminal["fetch_mode"], "LIVE")
                    self.assertEqual(
                        {source["source_id"] for source in terminal["sources"]},
                        set(source_ids),
                    )

                    live_handler_calls = list(handler_calls)
                    cache_only = facade.submit(
                        "postgres-cache-only-0001", source_ids=source_ids,
                        cache_only=True,
                    )
                    cache_only_outcome = await facade.run_slice(
                        "postgres-cache-only-worker", cache_only["job_id"],
                        max_sources=len(source_ids),
                    )
                    self.assertIn(cache_only_outcome["state"], {"COMPLETED", "PARTIAL"})
                    self.assertEqual(handler_calls, live_handler_calls)
                    cache_only_status = facade.status(
                        cache_only["job_id"], include_records=True,
                    )
                    self.assertEqual(cache_only_status["fetch_mode"], "CACHE_ONLY")
                    self.assertTrue(cache_only_status["terminal"])
                    self.assertTrue(all(
                        (source.get("provider_request_count") or 0) == 0
                        for source in cache_only_status["sources"]
                    ))

                    class SimulatedWorkerInterruption(BaseException):
                        pass

                    handler_calls = []
                    provider_attempts = []
                    provider_result = {
                        "status": "SUCCESS",
                        "data_mode": "LIVE",
                        "delivery_state": "FRESH",
                        "provider_request_count": 1,
                        "record_count": 1,
                        "records": [{"keyword": "resumed provider result"}],
                        "quality_flags": [],
                        "coverage": {"provider_request_count": 1},
                    }

                    def interrupted_handler(context):
                        handler_calls.append(context.resume_snapshot is not None)
                        if context.resume_snapshot is None:
                            provider_attempts.append(context.source_id)
                            context.checkpoint({"provider_result": provider_result})
                            raise SimulatedWorkerInterruption()
                        return context.resume_snapshot["progress"]["provider_result"]

                    facade.worker.handlers[GOOGLE_SOURCE_ID] = interrupted_handler
                    recovery_job = facade.submit(
                        "postgres-worker-recovery-0001",
                        source_ids=[GOOGLE_SOURCE_ID],
                    )
                    with self.assertRaises(SimulatedWorkerInterruption):
                        await facade.run_slice(
                            "postgres-interrupted-worker", recovery_job["job_id"],
                            max_sources=1,
                        )
                    running = facade.status(recovery_job["job_id"])
                    self.assertEqual(running["status"], "RUNNING")
                    replay = facade.submit(
                        "postgres-worker-recovery-0001",
                        source_ids=[GOOGLE_SOURCE_ID],
                    )
                    self.assertEqual(replay["job_id"], recovery_job["job_id"])
                    self.assertEqual(replay["result"], "REPLAY")
                    with self.assertRaisesRegex(AdmissionDenied, "LEASE_BUSY"):
                        await facade.run_slice(
                            "postgres-duplicate-worker", recovery_job["job_id"],
                            max_sources=1,
                        )
                    self.assertEqual(provider_attempts, [GOOGLE_SOURCE_ID])
                    clock[0] += timedelta(seconds=facade.admission.policy.lease_seconds + 1)
                    recovered = await facade.run_slice(
                        "postgres-recovered-worker", recovery_job["job_id"],
                        max_sources=1,
                    )
                    self.assertEqual(recovered["state"], "COMPLETED")
                    self.assertEqual(handler_calls, [False, True])
                    self.assertEqual(provider_attempts, [GOOGLE_SOURCE_ID])
                    recovered_status = facade.status(
                        recovery_job["job_id"], include_records=True,
                    )
                    self.assertEqual(recovered_status["status"], "COMPLETED")
                    self.assertEqual(recovered_status["sources"][0]["records"],
                                     provider_result["records"])

                @asynccontextmanager
                async def runtime_context():
                    async with postgres_live_composition(
                        runtime_scope="LOCAL",
                        user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                        google_settings=GoogleLiveSettings(),
                        credential_provider=_NeverReadCredentials(),
                        postgres_environment=environment,
                        postgres_schema=schema,
                        utcnow=lambda: clock[0],
                    ) as facade:
                        yield facade

                local_settings_environment = {
                    "TREND_SCOUT_ENVIRONMENT": "local",
                    "TREND_SCOUT_RUN_MODE": "live",
                    "TREND_SCOUT_READ_ONLY": "false",
                    "TREND_SCOUT_PUBLIC_FETCH_ENABLED": "false",
                    "TREND_SCOUT_POSTGRES_RUNTIME_ENABLED": "true",
                    "DATABASE_URL": url,
                    "DATABASE_URL_UNPOOLED": url,
                    "WIKIMEDIA_USER_AGENT": "TrendScoutTest/1.0 (https://example.invalid)",
                }
                local_settings = Settings.from_environment(local_settings_environment)
                local_provider_environment = {
                    "SERPAPI_API_KEY": "",
                    "YOUTUBE_API_KEY": "",
                    "GROQ_API_KEY": "",
            "CLOUDFLARE_ACCOUNT_ID": "",
            "CLOUDFLARE_API_TOKEN": "",
                    "TREND_SCOUT_GOOGLE_TRENDS_APPROVED": "false",
                    "TREND_SCOUT_GOOGLE_RSS_APPROVED": "false",
                    "TREND_SCOUT_GOOGLE_SERP_APPROVED": "false",
                    "TREND_SCOUT_BING_SERP_APPROVED": "false",
                    "TREND_SCOUT_SERPAPI_BING_POLICY_MIGRATION_APPROVED": "false",
                    "TREND_SCOUT_SERPAPI_ACCOUNT_API_APPROVED": "false",
                    "TREND_SCOUT_YOUTUBE_LIVE_APPROVED": "false",
                    "TREND_SCOUT_SCHEDULER_ENABLED": "false",
                    "TREND_SCOUT_POSTGRES_SCHEMA": schema,
                }
                with patch.dict(os.environ, local_provider_environment, clear=False):
                    guarded_app = create_app(
                        settings=local_settings,
                        local_live_opt_in=True,
                        local_live_context_factory=runtime_context,
                        postgres_environment=environment,
                        postgres_schema=schema,
                    )
                    app = guarded_app.app
                    local_store = None
                    with patch(
                        "app.collections.store.CollectionStore.local",
                        side_effect=AssertionError("PostgreSQL runtime must not open SQLite"),
                    ), patch(
                        "app.orchestration.normal_google_live_composition."
                        "LocalSQLiteAtomicStateStore.for_local_live",
                        side_effect=AssertionError("PostgreSQL runtime must not open SQLite"),
                    ):
                        with TestClient(
                            app, base_url="http://127.0.0.1:8000"
                        ) as local_client:
                            self.assertIsInstance(
                                app.state.collection_service.store, PostgresCollectionStore
                            )
                            local_store = app.state.collection_service.store
                            self.assertEqual(
                                app.state.distributed_public_fetch.runtime_persistence_backend,
                                "POSTGRESQL",
                            )
                            self.assertEqual(
                                app.state.distributed_public_fetch.postgres_runtime_scope,
                                "LOCAL",
                            )
                            self.assertIsInstance(
                                app.state.postgres_analysis_storage, PostgresAnalysisStorage
                            )
                            self.assertIsInstance(app.state.scheduler_store, PostgresScheduleStore)
                            self.assertIsInstance(
                                app.state.ai_service.state_store, PostgresAtomicStateStore
                            )
                            local_created = local_client.post(
                                "/api/v1/collections",
                                json={"name": "Created by Local PostgreSQL runtime"},
                                headers={"Origin": "http://127.0.0.1:8000"},
                            )
                            self.assertEqual(local_created.status_code, 201, local_created.text)
                            request = SimpleNamespace(app=app, headers={})
                            self.assertIs(read_storage(request), app.state.postgres_analysis_storage)
                            self.assertIs(_history_storage(request), app.state.postgres_analysis_storage)

                google = GoogleLiveSettings()
                policy = normal_google_live_policy(
                    serpapi_daily_budget=google.serpapi_daily_budget,
                    serpapi_monthly_budget=google.serpapi_monthly_budget,
                    rss_daily_budget=google.rss_daily_budget,
                    rss_monthly_budget=google.rss_monthly_budget,
                    fetch_starts_per_hour=google.fetch_starts_per_hour,
                    bing_enabled=google.paid_bing_approved,
                    bing_daily_budget=google.bing_daily_budget,
                    youtube_enabled=True,
                )
                # Vercel PostgreSQL composition migrates the durable policy to
                # the configured 600-second job lifetime during this test.
                policy = replace(policy, max_job_seconds=600)
                admission = PublicAdmission(
                    PostgresAtomicStateStore(environment, schema=schema),
                    policy,
                    state_key=GOOGLE_STATE_KEY,
                )
                admission._transaction(lambda _state: None)

                vercel_settings = Settings.from_environment({
                    "VERCEL": "1",
                    "TREND_SCOUT_RUN_MODE": "live",
                    "TREND_SCOUT_POSTGRES_RUNTIME_ENABLED": "true",
                    "DATABASE_URL": url,
                    "DATABASE_URL_UNPOOLED": url,
                    "WIKIMEDIA_USER_AGENT": "TrendScoutTest/1.0 (https://example.invalid)",
                })
                with patch.dict(os.environ, {
                    "VERCEL": "1",
                    "SERPAPI_API_KEY": "",
                    "YOUTUBE_API_KEY": "",
                    "GROQ_API_KEY": "",
            "CLOUDFLARE_ACCOUNT_ID": "",
            "CLOUDFLARE_API_TOKEN": "",
                    "TREND_SCOUT_GOOGLE_TRENDS_APPROVED": "false",
                    "TREND_SCOUT_GOOGLE_RSS_APPROVED": "false",
                    "TREND_SCOUT_GOOGLE_SERP_APPROVED": "false",
                    "TREND_SCOUT_BING_SERP_APPROVED": "false",
                    "TREND_SCOUT_SERPAPI_BING_POLICY_MIGRATION_APPROVED": "false",
                    "TREND_SCOUT_SERPAPI_ACCOUNT_API_APPROVED": "false",
                    "TREND_SCOUT_YOUTUBE_LIVE_APPROVED": "false",
                    "TREND_SCOUT_SCHEDULER_ENABLED": "false",
                }, clear=False):
                    vercel_app = create_app(
                        settings=vercel_settings,
                        vercel_postgres_environment=environment,
                        vercel_postgres_schema=schema,
                    )
                    with TestClient(
                        vercel_app, base_url="https://trend-scout-mu.vercel.app"
                    ) as client:
                        response = client.get("/api/v1/collections")
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertEqual(response.headers.get("cache-control"), "no-store")
                        self.assertIn(
                            "Created by Local PostgreSQL runtime",
                            [item["name"] for item in response.json()["items"]],
                        )
                        for path in (
                            "/api/v1/datasets/latest",
                            "/api/v1/datasets/latest/keywords",
                            "/api/v1/runs/history?limit=20",
                            "/api/v1/analytics/overview",
                            "/api/v1/algorithms/results",
                            "/api/v1/dashboard/bootstrap",
                            "/api/v1/scheduler",
                        ):
                            read_response = client.get(path)
                            self.assertEqual(
                                read_response.status_code,
                                200,
                                f"{path}: {read_response.text}",
                            )
                        created = client.post(
                            "/api/v1/collections",
                            json={"name": "Created by Vercel PostgreSQL runtime"},
                            headers={"Origin": "https://trend-scout-mu.vercel.app"},
                        )
                        self.assertEqual(created.status_code, 201, created.text)
                self.assertIn(
                    "Created by Vercel PostgreSQL runtime",
                    [item["name"] for item in local_store.list_collections()],
                )
            finally:
                if created:
                    connection.execute(
                        sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
                    )


if __name__ == "__main__":
    unittest.main()
