"""Capability reporting reflects only current bulk sources."""

import json
import sqlite3
import unittest
from types import SimpleNamespace

from app.api.capabilities import _local_live_verification_status, _saved_source_activity
from app.sources.catalog import GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID


class CurrentSourceCapabilityTests(unittest.TestCase):
    def test_successful_local_live_evidence_verifies_current_sources_only(self):
        activity = {"status": "SUCCESS", "data_mode": "LIVE"}
        for source_id in (GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID):
            source = SimpleNamespace(
                source_id=source_id,
                local_live_verification_status="NOT_VERIFIED",
            )
            with self.subTest(source_id=source_id):
                self.assertEqual(
                    _local_live_verification_status(source, activity, True),
                    "LOCAL_LIVE_VERIFIED",
                )

        retired = SimpleNamespace(
            source_id="google_web_serp",
            local_live_verification_status="NOT_VERIFIED",
        )
        self.assertEqual(
            _local_live_verification_status(retired, activity, True), "NOT_VERIFIED",
        )

    def test_saved_activity_ignores_retired_manifests_and_keeps_bulk_metrics(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute(
            "CREATE TABLE dataset_snapshots (status,data_mode,source_manifest,fetched_at,"
            "observation_start,observation_end,created_at)"
        )
        manifests = [
            [{"source_id": "google_web_serp", "status": "SUCCESS", "record_count": 99}],
            [{
                "source_id": GOOGLE_SOURCE_ID, "status": "SUCCESS", "record_count": 25,
                "coverage": {"providers": {
                    "google_bigquery": {
                        "refresh_date": "2026-12-04",
                        "observation_week": "2026-11-29",
                        "query_rows_received": 400,
                        "bytes_processed": 1024,
                        "provider_request_count": 2,
                        "cache_hit": False,
                    },
                    "google_trends_rss": {
                        "status": "SUCCESS", "provider_request_count": 1,
                        "provider_data_at": "2026-12-04T10:00:00Z", "record_count": 5,
                    },
                }},
            }, {
                "source_id": WIKIMEDIA_SOURCE_ID, "status": "PARTIAL", "record_count": 8,
            }],
        ]
        for index, manifest in enumerate(manifests):
            db.execute(
                "INSERT INTO dataset_snapshots VALUES (?,?,?,?,?,?,?)",
                ("COMPLETED", "LIVE", json.dumps(manifest),
                 f"2026-12-04T10:0{index}:00Z", None, None,
                 f"2026-12-04T10:0{index}:00Z"),
            )

        def recent_dataset_snapshots(*, limit):
            return db.execute(
                "SELECT * FROM dataset_snapshots ORDER BY fetched_at DESC LIMIT ?", (limit,)
            ).fetchall()

        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            collection_service=SimpleNamespace(store=SimpleNamespace(
                recent_dataset_snapshots=recent_dataset_snapshots,
            ))
        )))
        activity = _saved_source_activity(request)
        self.assertEqual(set(activity), {GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID})
        self.assertEqual(activity[GOOGLE_SOURCE_ID]["google_coverage"], {
            "contract": "GOOGLE_TRENDS_BULK",
            "refresh_date": "2026-12-04",
            "observation_week": "2026-11-29",
            "query_rows_received": 400,
            "bytes_processed": 1024,
            "provider_request_count": 2,
            "cache_hit": False,
            "rss_status": "SUCCESS",
            "rss_provider_request_count": 1,
            "rss_provider_data_at": "2026-12-04T10:00:00Z",
            "rss_record_count": 5,
        })
        self.assertEqual(activity[WIKIMEDIA_SOURCE_ID]["record_count"], 8)


if __name__ == "__main__":
    unittest.main()
