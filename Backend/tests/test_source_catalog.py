"""Source catalog exposes capabilities without inventing future adapters."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import composition
from app.api.capabilities import _saved_source_activity
from app.settings import Settings
from app.sources.catalog import (
    BING_SOURCE_ID,
    GOOGLE_SOURCE_ID,
    SOURCE_CAPABILITIES,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
    source_capability,
)


class SourceCatalogTests(unittest.TestCase):
    def test_capabilities_project_latest_saved_source_fetch_without_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshots.sqlite"
            db = sqlite3.connect(path)
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE dataset_snapshots(
                status TEXT,data_mode TEXT,source_manifest TEXT,fetched_at TEXT,
                observation_start TEXT,observation_end TEXT,created_at TEXT)""")
            db.execute("""INSERT INTO dataset_snapshots VALUES(?,?,?,?,?,?,?)""", (
                "PARTIAL", "SYNTHETIC", json.dumps([{
                    "source_id": WIKIMEDIA_SOURCE_ID, "status": "PARTIAL",
                    "record_count": 7, "error_code": "PRIVATE_PROVIDER_DETAIL",
                }]), "2026-11-14T01:00:00Z", "2026-11-12", "2026-11-13", "2",
            ))
            db.execute("""INSERT INTO dataset_snapshots VALUES(?,?,?,?,?,?,?)""", (
                "COMPLETED", "SYNTHETIC", json.dumps([{
                    "source_id": WIKIMEDIA_SOURCE_ID, "status": "SUCCESS",
                    "record_count": 3,
                }]), "2026-11-13T01:00:00Z", "2026-11-11", "2026-11-11", "1",
            ))
            db.execute("""INSERT INTO dataset_snapshots VALUES(?,?,?,?,?,?,?)""", (
                "COMPLETED", "LIVE", json.dumps([{
                    "source_id": GOOGLE_SOURCE_ID, "status": "SUCCESS",
                    "record_count": 50, "delivery_state": "FRESH",
                    "coverage": {"providers": {
                        "google_bigquery": {
                            "status": "SUCCESS", "refresh_date": "2026-12-04",
                            "observation_week": "2026-11-29", "query_rows_received": 13100,
                            "bytes_processed": 10485760, "provider_request_count": 2,
                            "unique_keywords": {"google_trends_top_terms": 25},
                            "current_dma_records": {"google_trends_top_terms": 5250},
                            "dma_coverage": {"google_trends_top_terms": 210},
                            "cache_hit": True,
                        },
                        "google_trends_rss": {
                            "status": "PARTIAL", "provider_request_count": 1,
                            "provider_data_at": "2026-12-04T10:00:00Z",
                            "record_count": 20,
                        },
                    }},
                }]), None, None, None, "3",
            ))
            db.commit()
            db.close()

            class Store:
                @contextmanager
                def connect(self):
                    db = sqlite3.connect(path)
                    db.row_factory = sqlite3.Row
                    try:
                        yield db
                    finally:
                        db.close()

                def recent_dataset_snapshots(self, *, limit=100):
                    with self.connect() as db:
                        rows = db.execute("""SELECT status,data_mode,source_manifest,fetched_at,
                            observation_start,observation_end FROM dataset_snapshots
                            ORDER BY created_at DESC LIMIT ?""", (limit,)).fetchall()
                    return [dict(row) for row in rows]

            request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
                collection_service=SimpleNamespace(store=Store())
            )))
            activities = _saved_source_activity(request)
            activity = activities[WIKIMEDIA_SOURCE_ID]

        self.assertEqual(activity, {
            "status": "PARTIAL", "data_mode": "SYNTHETIC", "record_count": 7,
            "fetched_at": "2026-11-14T01:00:00Z", "observation_start": "2026-11-12",
            "observation_end": "2026-11-13",
        })
        self.assertNotIn("PRIVATE_PROVIDER_DETAIL", json.dumps(activity))
        google = activities[GOOGLE_SOURCE_ID]
        self.assertEqual(google["status"], "SUCCESS")
        self.assertEqual(google["google_coverage"], {
            "contract": "GOOGLE_TRENDS_BULK",
            "refresh_date": "2026-12-04",
            "observation_week": "2026-11-29",
            "query_rows_received": 13100,
            "bytes_processed": 10485760,
            "provider_request_count": 2,
            "unique_keywords": {"google_trends_top_terms": 25},
            "current_dma_records": {"google_trends_top_terms": 5250},
            "dma_coverage": {"google_trends_top_terms": 210},
            "cache_hit": True,
            "rss_status": "PARTIAL",
            "rss_provider_request_count": 1,
            "rss_provider_data_at": "2026-12-04T10:00:00Z",
            "rss_record_count": 20,
            "delivery_state": "FRESH",
        })

    def test_active_capabilities_are_bulk_google_and_wikimedia(self):
        expected = {
            WIKIMEDIA_SOURCE_ID: ("wikimedia_aqs", "IMPLEMENTED", True),
            GOOGLE_SOURCE_ID: ("google_trends_public_bigquery", "IMPLEMENTED", True),
            "microsoft_advertising_search_network": (
                "microsoft_ads_ad_insight", "BLOCKED_EXTERNAL", False,
            ),
        }

        self.assertEqual({item.source_id for item in SOURCE_CAPABILITIES}, set(expected))
        for source_id, wanted in expected.items():
            with self.subTest(source_id=source_id):
                item = source_capability(source_id)
                self.assertEqual((item.provider_id, item.readiness, item.default_enabled), wanted)
                self.assertEqual(item.capability_version, 2 if source_id == GOOGLE_SOURCE_ID else 1)
                self.assertTrue(item.endpoint.startswith("https://"))
                self.assertTrue(item.metric_name)
                self.assertTrue(item.metric_unit)

        for source_id in (BING_SOURCE_ID, YOUTUBE_SOURCE_ID):
            with self.subTest(retired_source=source_id):
                historical = source_capability(source_id)
                self.assertEqual(historical.readiness, "RETIRED")
                self.assertEqual(historical.adapter_status, "RETIRED")
                self.assertIsNone(historical.credential_reference)
                self.assertFalse(historical.default_enabled)

    def test_focused_official_rechecks_keep_candidates_locked(self):
        path = Path(__file__).resolve().parents[1] / "app" / "sources" / "research_catalog.json"
        catalog = json.loads(path.read_text(encoding="utf-8"))
        source_ids = {item["source_id"] for item in catalog["items"]}
        self.assertNotIn("google_serp", source_ids)
        self.assertNotIn("bing_serp", source_ids)
        reviewed = {item["source_id"]: item for item in catalog["items"]
                    if item.get("revalidated_on") == "2026-11-14"}
        self.assertEqual(set(reviewed), {
            "youtube", "google_trends", "wikimedia_pageviews",
            "facebook", "instagram", "tiktok", "reddit", "pinterest",
            "bluesky", "mastodon", "stack_exchange", "hacker_news", "github",
            "x", "threads", "snapchat", "linkedin", "whatsapp",
            "nextdoor", "truth_social", "bereal", "discord", "telegram",
            "tumblr", "quora", "slack", "lemmy", "discourse",
            "fandom", "twitch", "kick", "rumble", "vimeo",
            "dailymotion", "lemon8", "patreon", "etsy", "poshmark",
            "depop", "whatnot", "mercari", "offerup", "tiktok_shop",
            "facebook_marketplace", "amazon", "walmart", "ebay", "shein",
            "temu", "shop_app", "wayfair", "houzz", "home_depot",
            "lowes", "target", "nordstrom", "google_shopping", "product_hunt",
            "substack", "medium", "google_news", "gdelt", "public_rss",
            "common_crawl", "newsapi", "openalex", "roblox", "steam_community",
            "goodreads", "letterboxd", "soundcloud", "spotify", "apple_podcasts",
            "podcast_index", "yelp", "tripadvisor", "strava", "ravelry", "alltrails",
        })
        locale_root = Path(__file__).resolve().parents[2] / "Frontend" / "public" / "modules" / "i18n"
        catalogs = {locale: (locale_root / f"{locale}.js").read_text(encoding="utf-8")
                    for locale in ("en", "vi")}
        for source_id, item in reviewed.items():
            with self.subTest(source_id=source_id):
                self.assertFalse(item["runtime_adapter"])
                self.assertEqual(item["research_status"], "LOCKED_RESEARCH_CANDIDATE")
                self.assertEqual(item["approval_status"], "NOT_APPROVED")
                self.assertTrue(item["revalidation_note"])
                self.assertIn("sources.review.", item["revalidation_note_key"])
                self.assertTrue(item["revalidation_links"])
                self.assertTrue(all(link["url"].startswith("https://")
                                    for link in item["revalidation_links"]))
                for locale, content in catalogs.items():
                    with self.subTest(source_id=source_id, locale=locale):
                        self.assertIn(f"'{item['revalidation_note_key']}':", content)

    def test_endpoint_and_credential_references_are_not_secrets(self):
        self.assertEqual(
            source_capability(WIKIMEDIA_SOURCE_ID).endpoint,
            "https://wikimedia.org/api/rest_v1/metrics/pageviews/top-per-country/US/all-access",
        )
        self.assertIsNone(source_capability(YOUTUBE_SOURCE_ID).credential_reference)
        self.assertEqual(
            source_capability(GOOGLE_SOURCE_ID).credential_reference,
            "GOOGLE_BIGQUERY_CREDENTIALS_BASE64",
        )
        self.assertNotIn("key=", " ".join(item.endpoint for item in SOURCE_CAPABILITIES))

    def test_public_descriptors_keep_live_approval_separate_from_adapter_status(self):
        wikimedia = source_capability(WIKIMEDIA_SOURCE_ID)
        self.assertEqual(wikimedia.adapter_status, "IMPLEMENTED")
        self.assertEqual(wikimedia.approval_status, "PENDING_LIVE_APPROVAL")
        self.assertEqual(wikimedia.live_verification_status, "LOCAL_LIVE_VERIFIED")
        self.assertEqual(wikimedia.local_live_verification_status, "LOCAL_LIVE_VERIFIED")
        self.assertEqual(wikimedia.production_readiness, "NOT_PRODUCTION_READY")
        youtube = source_capability(YOUTUBE_SOURCE_ID)
        self.assertEqual(youtube.adapter_status, "RETIRED")
        self.assertEqual(youtube.readiness, "RETIRED")
        self.assertEqual(youtube.approval_status, "RETIRED")
        self.assertEqual(youtube.configuration_status, "NOT_SUPPORTED")
        self.assertEqual(youtube.live_verification_status, "NOT_VERIFIED")
        self.assertEqual(youtube.supported_data_modes, ())
        self.assertFalse(youtube.default_enabled)
        google = source_capability(GOOGLE_SOURCE_ID)
        self.assertEqual(google.adapter_status, "IMPLEMENTED")
        self.assertEqual(google.approval_status, "PENDING_LIVE_ACCEPTANCE")
        self.assertEqual(google.configuration_status, "SERVER_SIDE_REQUIRED")
        self.assertEqual(google.metric_name, "relative_search_interest")
        self.assertEqual(google.metric_unit, "index_0_100")
        self.assertFalse(google.query_based)
        self.assertTrue(google.default_enabled)
        self.assertIn("weekly_history", google.capabilities)
        self.assertEqual(google.platform_id, "google_trends")
        for source_id in (BING_SOURCE_ID,):
            capability = source_capability(source_id)
            self.assertEqual(capability.adapter_status, "RETIRED")
            self.assertEqual(capability.approval_status, "RETIRED")
            self.assertEqual(capability.configuration_status, "NOT_SUPPORTED")
            self.assertEqual(capability.live_verification_status, "NOT_VERIFIED")
            self.assertEqual(capability.supported_data_modes, ())
            self.assertFalse(capability.default_enabled)

    def test_default_registry_registers_only_enabled_implemented_sources(self):
        settings = Settings.from_environment({})
        registry = composition.source_registry(settings)

        self.assertEqual(registry.metadata(WIKIMEDIA_SOURCE_ID).source_id, WIKIMEDIA_SOURCE_ID)
        with patch("httpx.AsyncClient", side_effect=AssertionError("network client constructed")):
            for source_id in (YOUTUBE_SOURCE_ID, GOOGLE_SOURCE_ID, BING_SOURCE_ID):
                with self.subTest(source_id=source_id):
                    with self.assertRaisesRegex(ValueError, "Unsupported source"):
                        registry.create(source_id)

    def test_disabled_implemented_source_is_not_registered(self):
        settings = Settings.from_environment({"TREND_SCOUT_SOURCE_WIKIMEDIA_ENABLED": "false"})
        registry = composition.source_registry(settings)

        self.assertNotIn(WIKIMEDIA_SOURCE_ID, settings.enabled_source_ids)
        with self.assertRaisesRegex(ValueError, "Unsupported source"):
            registry.create(WIKIMEDIA_SOURCE_ID)

    def test_microsoft_ads_remains_blocked_until_provider_credentials_are_available(self):
        with self.assertRaisesRegex(ValueError, "not approved and implemented"):
            Settings.from_environment({"TREND_SCOUT_SOURCE_MICROSOFT_ADS_ENABLED": "true"})

    def test_unknown_capability_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported source"):
            source_capability("unknown-source")


if __name__ == "__main__":
    unittest.main()
