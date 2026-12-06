"""Google Trends contracts and local guard behavior, exercised offline only."""

import hashlib
import json
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app.collections.store import CollectionStore, keyword_record, saved_source_record
from app.google_live_settings import GoogleLiveSettings
from app.jobs.public_admission import (
    AdmissionDenied,
    PublicAdmission,
)
from app.normal_wikimedia_live_policy import (
    GOOGLE_STATE_KEY,
    legacy_google_serp_policy,
    normal_google_live_policy,
)
from app.orchestration.normal_google_live_composition import (
    _GoogleLocalApproval,
    normal_google_live_composition,
)
from app.sources.catalog import (
    GOOGLE_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
)
from app.sources.google_trends.errors import GoogleTrendsError
from app.sources.google_trends.rss import parse_google_trends_rss
from app.sources.google_trends.rss_normalization import normalize_rss_candidates
from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore
from app.storage.local_sqlite_snapshot_blobs import LocalSQLiteSnapshotBlobs

NOW = datetime(2026, 11, 15, 12, tzinfo=timezone.utc)
class GoogleTrendsParserTests(unittest.TestCase):
    def test_rss_is_limited_and_retains_approximate_traffic(self):
        xml = b'''<?xml version="1.0" encoding="UTF-8"?>
        <rss xmlns:ht="http://www.google.com/trends/hottrends"><channel>
          <title>Trending</title><link>https://trends.google.com/</link>
          <lastBuildDate>Sun, 15 Nov 2026 11:00:00 GMT</lastBuildDate>
          <item><title>Portable outdoor blanket</title>
            <link>https://trends.google.com/trending?geo=US</link>
            <pubDate>Sun, 15 Nov 2026 10:00:00 GMT</pubDate>
            <ht:approx_traffic>20K+</ht:approx_traffic>
            <description>Provider limited sample</description>
          </item>
          <item><title>Bad link</title><link>https://attacker.invalid/</link></item>
        </channel></rss>'''
        page = parse_google_trends_rss(
            httpx.Response(200, headers={"Content-Type": "application/rss+xml"}, content=xml),
            fetched_at=NOW, data_mode="LIVE",
        )
        self.assertEqual(page.provider_record_count, 2)
        self.assertEqual(page.rejected_record_count, 1)
        self.assertEqual(len(page.records), 1)
        row = page.records[0]
        self.assertEqual(row["discovery_mode"], "RSS_LIMITED_DISCOVERY")
        self.assertEqual(row["source_keyword_raw"], "Portable outdoor blanket")
        self.assertEqual(row["trend_clusters"][0]["source_keyword_raw"],
                         "Portable outdoor blanket")
        self.assertIsNone(row["time_window_hours"])
        self.assertIsNone(row["trend_clusters"][0]["search_volume"])
        self.assertEqual(row["trend_clusters"][0]["search_volume_display"], "20K+")
        self.assertEqual(row["trend_clusters"][0]["search_volume_semantics"],
                         "RSS_APPROX_TRAFFIC_BUCKET")
        normalized = normalize_rss_candidates(page, fetched_at=NOW)
        self.assertEqual(normalized[0]["source_keyword_raw"], "Portable outdoor blanket")
        self.assertEqual(normalized[0]["trend_clusters"][0]["source_keyword_raw"],
                         "Portable outdoor blanket")

    def test_rss_rejects_entity_declarations_and_wrong_root(self):
        for body in (b"<!DOCTYPE rss [<!ENTITY x SYSTEM 'file:///C:/secret'>]><rss/>",
                     b"<html><channel/></html>"):
            with self.subTest(body=body), self.assertRaises(GoogleTrendsError):
                parse_google_trends_rss(
                    httpx.Response(200, headers={"Content-Type": "application/rss+xml"},
                                   content=body),
                    fetched_at=NOW,
                )


class GoogleRuntimeAndStorageTests(unittest.IsolatedAsyncioTestCase):











    def test_google_local_approval_is_stable_during_a_guarded_attempt(self):
        approval = _GoogleLocalApproval(
            GOOGLE_SOURCE_ID, enabled=True, clock=lambda: NOW
        )
        first = approval.current(GOOGLE_SOURCE_ID)
        self.assertIsNotNone(first)
        self.assertIs(approval.current(GOOGLE_SOURCE_ID), first)
        self.assertIsNone(approval.current("bing_web_serp"))




    async def test_local_live_sources_are_user_triggered_without_schedule_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state_dir = root / "google-state"
            state_dir.mkdir(mode=0o700)
            collection_store = CollectionStore(
                root / "collections.sqlite", data_mode_scope="LIVE"
            )

            class NeverReadCredentials:
                def resolve(self, _reference):
                    raise AssertionError("composition must not call providers")

            async with normal_google_live_composition(
                user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                state_directory=state_dir,
                google_settings=GoogleLiveSettings(),
                credential_provider=NeverReadCredentials(),
                collection_store=collection_store,
                utcnow=lambda: NOW,
                preserve_expired_data=True,
            ) as facade:
                refresh = facade.refresh_schedule_metadata()
                self.assertTrue(refresh["user_triggered_only"])
                self.assertNotIn("slots", refresh)
                self.assertEqual(set(refresh["sources"]), {GOOGLE_SOURCE_ID})
                schedule = refresh["sources"][GOOGLE_SOURCE_ID]
                self.assertTrue(schedule["user_triggered_only"])
                self.assertFalse(schedule["schedule_enforced"])

    async def test_local_live_preserves_expired_blobs_without_provider_approval(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state_dir = root / "google-state"
            state_dir.mkdir(mode=0o700)
            atomic = LocalSQLiteAtomicStateStore.for_local_live(state_dir / "state.sqlite")
            blobs = LocalSQLiteSnapshotBlobs(atomic)
            expired = blobs.put(
                [{"retained_fixture": "existing"}],
                now=NOW - timedelta(days=10),
                retain_until=NOW - timedelta(days=9),
            )
            collection_store = CollectionStore(
                root / "collections.sqlite", data_mode_scope="LIVE"
            )

            class NeverReadCredentials:
                def resolve(self, _reference):
                    raise AssertionError("credentials must not be read without LIVE approval")

            async with normal_google_live_composition(
                user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                state_directory=state_dir,
                google_settings=GoogleLiveSettings(),
                credential_provider=NeverReadCredentials(),
                collection_store=collection_store,
                utcnow=lambda: NOW,
                preserve_expired_data=True,
            ) as facade:
                schedule = facade.refresh_schedule_metadata()["sources"]
                self.assertEqual(set(schedule), {GOOGLE_SOURCE_ID})
                self.assertIsNone(facade.local_retention_cleanup)

            with closing(atomic._connect()) as connection:
                retained = connection.execute(
                    "SELECT 1 FROM source_snapshot_blobs WHERE digest=?",
                    (expired["digest"],),
                ).fetchone()
            self.assertIsNotNone(retained)

    async def test_google_runtime_constructs_without_provider_requests_by_default(self):
        directory = tempfile.TemporaryDirectory()
        root = Path(directory.name)
        if hasattr(root, "chmod"):
            try:
                root.chmod(0o700)
            except OSError:
                pass
        store = CollectionStore(root / "collections.sqlite", data_mode_scope="LIVE")

        class NeverReadCredentials:
            def resolve(self, _reference):
                raise AssertionError("credential lookup is forbidden without paid-path approval")

        config = GoogleLiveSettings()
        state_dir = root / "google-state"
        state_dir.mkdir(mode=0o700)
        atomic_state = LocalSQLiteAtomicStateStore.for_local_live(
            state_dir / "state.sqlite"
        )
        old_policy = legacy_google_serp_policy(
            serpapi_daily_budget=config.serpapi_daily_budget,
            serpapi_monthly_budget=config.serpapi_monthly_budget,
            rss_daily_budget=config.rss_daily_budget,
            rss_monthly_budget=config.rss_monthly_budget,
            fetch_starts_per_hour=config.fetch_starts_per_hour,
            bing_enabled=False, youtube_enabled=False,
        )
        old_admission = PublicAdmission(
            atomic_state, old_policy, state_key=GOOGLE_STATE_KEY
        )
        old_admission.initialize_operational_state(now=NOW)
        atomic_state.transact(GOOGLE_STATE_KEY, lambda state: (
            {**state, "starts": [NOW.isoformat()]}, None,
        ))
        try:
            async with normal_google_live_composition(
                user_agent="TrendScoutTest/1.0 (https://example.invalid)",
                state_directory=state_dir,
                google_settings=config,
                credential_provider=NeverReadCredentials(),
                collection_store=store,
                utcnow=lambda: NOW,
            ) as facade:
                self.assertTrue(facade.normal_google_live)
                self.assertEqual(facade.data_mode, "LIVE")
                self.assertEqual(facade.google_capabilities["trends_discovery"],
                                 "NOT_CONFIGURED")
                self.assertEqual(facade.google_capabilities["rss_discovery"],
                                 "LIVE_CONFIGURED")
                self.assertNotIn("serp_verification", facade.google_capabilities)
                self.assertNotIn("bing_serp_verification", facade.google_capabilities)
                self.assertNotIn("local_serpapi_daily_budget", facade.google_capabilities)
                self.assertNotIn("provider_account", facade.capability_runtime_metadata())
                self.assertEqual(facade.admission.policy.pools["google_bigquery"].daily_requests, 10)
                self.assertEqual(facade.admission.policy.pools["google_rss"].daily_requests, 30)
                self.assertEqual(facade.admission.policy.max_starts_per_window, 60)
                self.assertNotIn(YOUTUBE_SOURCE_ID, facade.admission.policy.enabled_sources)
            migrated = atomic_state.transact(GOOGLE_STATE_KEY, lambda value: (value, value))
            self.assertEqual(migrated["starts"], [NOW.isoformat()])
            self.assertEqual(migrated["policy_migration_audit"][0]["migration_kind"],
                             "GOOGLE_TRENDS_BULK_SOURCE_CUTOVER_V1")
        finally:
            directory.cleanup()

    def test_provider_switch_does_not_create_duplicate_keyword_identity(self):
        common = {
            "data_source": "GOOGLE_TRENDS",
            "canonical_keyword": "portable outdoor blanket",
            "canonical_keyword_identity": hashlib.sha256(
                b"portable outdoor blanket"
            ).hexdigest(),
            "region": "US", "language": "en", "time_window_hours": 24,
            "fetched_at": NOW.isoformat(),
            "delivery_state": "FRESH", "data_mode": "LIVE",
            "source_url": "https://trends.google.com/trending?geo=US",
            "quality_flags": [], "trend_clusters": [{"trend_cluster_id": "cluster-1"}],
        }
        trends = keyword_record({
            **common, "provider_id": "google_trends_public_bigquery",
            "transport_id": "bigquery_rest_and_trends_rss",
            "discovery_mode": "GOOGLE_TRENDS_BULK",
            "google_trends_datasets": {"google_trends_top_terms": {}},
        }, GOOGLE_SOURCE_ID, "LIVE")
        rss = keyword_record({
            **common, "provider_id": "google_trends_rss",
            "transport_id": "google_trends_rss", "discovery_mode": "RSS_LIMITED_DISCOVERY",
            "time_window_hours": None,
        }, GOOGLE_SOURCE_ID, "LIVE")
        self.assertIsNotNone(trends)
        self.assertIsNotNone(rss)
        self.assertEqual(trends["id"], rss["id"])
        self.assertEqual(trends["project"], "google_trends:US:en")

    def test_cached_google_reclassification_preserves_source_and_bing_evidence(self):
        common = {
            "data_source": "GOOGLE_TRENDS",
            "canonical_keyword": "portable outdoor blanket",
            "canonical_keyword_identity": hashlib.sha256(
                b"portable outdoor blanket"
            ).hexdigest(),
            "provider_id": "google_trends_public_bigquery",
            "transport_id": "bigquery_rest_and_trends_rss",
            "discovery_mode": "GOOGLE_TRENDS_BULK",
            "google_trends_datasets": {"google_trends_top_terms": {}},
            "region": "US", "language": "en", "time_window_hours": 24,
            "fetched_at": NOW.isoformat(), "delivery_state": "FRESH",
            "source_url": "https://trends.google.com/trending?geo=US",
            "quality_flags": [], "trend_clusters": [{"trend_cluster_id": "cluster-1"}],
            "bing_verification": {"status": "VERIFIED", "query": "portable outdoor blanket"},
            "bing_verification_history": [{"status": "VERIFIED"}],
        }
        initial = keyword_record(common, GOOGLE_SOURCE_ID, "LIVE")
        saved = {
            "source": initial["source"], "keyword": initial["keyword"],
            "project": initial["project"], "observed_at": initial["observed_at"],
            "data_mode": initial["data_mode"], "evidence": initial["evidence"],
        }
        replayed = keyword_record(saved_source_record(saved), GOOGLE_SOURCE_ID, "LIVE")

        self.assertIsNotNone(replayed)
        self.assertEqual(replayed["id"], initial["id"])
        evidence = json.loads(replayed["evidence"])
        self.assertEqual(evidence["bing_verification"], common["bing_verification"])
        self.assertEqual(evidence["bing_verification_history"], common["bing_verification_history"])



    def test_local_cache_capacity_migration_preserves_old_admission_history(self):
        with tempfile.TemporaryDirectory() as directory:
            store = LocalSQLiteAtomicStateStore.for_local_live(
                Path(directory) / "capacity.sqlite"
            )
            previous = normal_google_live_policy(fetch_starts_per_hour=1)
            updated = normal_google_live_policy(fetch_starts_per_hour=60)
            old_admission = PublicAdmission(store, previous, state_key=GOOGLE_STATE_KEY)
            new_admission = PublicAdmission(store, updated, state_key=GOOGLE_STATE_KEY)
            original = {
                "schema": 1, "policy_digest": old_admission.policy_digest,
                "operational_enabled": True, "jobs": {"old": {"state": "FAILED"}},
                "keys": {}, "starts": [NOW.isoformat()], "quota": {}, "inflight": {},
            }
            store.transact(GOOGLE_STATE_KEY, lambda _state: (original, None))

            audit = new_admission.migrate_bounded_quota_policy(
                previous,
                authorization_note="LOCAL_FETCH_CACHE_CAPACITY_POLICY_V1",
                now=NOW,
                allow_fetch_capacity_increase=True,
            )

            state = store.transact(GOOGLE_STATE_KEY, lambda value: (value, value))
            self.assertEqual(new_admission.policy.max_starts_per_window, 60)
            self.assertEqual(state["starts"], original["starts"])
            self.assertEqual(state["jobs"], original["jobs"])
            self.assertEqual(state["quota"], original["quota"])
            self.assertEqual(audit["changed_admission_limits"], ["max_starts_per_window"])

            smaller = PublicAdmission(
                store, normal_google_live_policy(fetch_starts_per_hour=30),
                state_key=GOOGLE_STATE_KEY,
            )
            with self.assertRaises(AdmissionDenied) as error:
                smaller.migrate_bounded_quota_policy(
                    updated,
                    authorization_note="CAPACITY_DECREASE_MUST_FAIL",
                    now=NOW,
                    allow_fetch_capacity_increase=True,
                )
            self.assertEqual(error.exception.code, "POLICY_MIGRATION_SCOPE_INVALID")

    def test_job_lifetime_increase_migration_preserves_quota_and_history(self):
        with tempfile.TemporaryDirectory() as directory:
            store = LocalSQLiteAtomicStateStore.for_local_live(
                Path(directory) / "lifetime.sqlite"
            )
            previous = normal_google_live_policy()
            updated = replace(previous, max_job_seconds=600)
            old = PublicAdmission(store, previous, state_key=GOOGLE_STATE_KEY)
            new = PublicAdmission(store, updated, state_key=GOOGLE_STATE_KEY)
            original = {
                "schema": 1, "policy_digest": old.policy_digest,
                "operational_enabled": True, "jobs": {"old": {"state": "FAILED"}},
                "keys": {}, "starts": [NOW.isoformat()],
                "quota": {"serpapi:day:2026-11-15": {"requests": 2, "cost": 2}},
                "inflight": {},
            }
            store.transact(GOOGLE_STATE_KEY, lambda _state: (original, None))

            with self.assertRaises(AdmissionDenied):
                new.migrate_bounded_quota_policy(
                    previous, authorization_note="JOB_LIFETIME_AUTHORIZED_TEST",
                    now=NOW,
                )
            audit = new.migrate_bounded_quota_policy(
                previous, authorization_note="GOAL_AUTHORIZED_JOB_LIFETIME_TEST",
                now=NOW, allow_job_lifetime_increase=True,
                allow_historical_pool_retention=True,
            )
            state = store.transact(GOOGLE_STATE_KEY, lambda value: (value, value))
            self.assertEqual(state["quota"], original["quota"])
            self.assertEqual(state["jobs"], original["jobs"])
            self.assertEqual(state["starts"], original["starts"])
            self.assertEqual(audit["changed_admission_limits"], ["max_job_seconds"])



if __name__ == "__main__":
    unittest.main()
