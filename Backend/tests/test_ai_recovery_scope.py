"""Status-filtered, fail-closed scope controls for AI recovery batches."""

import csv
import hashlib
import json
import unittest
from pathlib import Path

from app.ai.recovery_scope import (
    RECOVERY_MANIFEST_VERSION,
    RecoveryScopeError,
    build_recovery_manifest,
    invoke_recovery_batches,
)

ROOT = Path(__file__).resolve().parents[2]


def _runtime_rows(keyword_ids):
    return {
        keyword_id: {
            "eligible": True,
            "decision": "UNCLASSIFIED",
            "classification_status": "UNKNOWN",
            "user_assigned": False,
            "user_pinned": False,
        }
        for keyword_id in keyword_ids
    }


class RecoveryScopeTests(unittest.TestCase):
    def test_status_filter_replaces_positional_slicing(self):
        rows = [
            {"keyword_id": "candidate-a", "saved_ai_outcome": "NEW_COLLECTION_CANDIDATE_NOT_ASSIGNED"},
            {"keyword_id": "excluded-a", "saved_ai_outcome": "EXCLUDED"},
            {"keyword_id": "unknown-a", "saved_ai_outcome": "UNCLASSIFIED"},
            {"keyword_id": "candidate-b", "saved_ai_outcome": "NEW_COLLECTION_CANDIDATE_NOT_ASSIGNED"},
            {"keyword_id": "excluded-b", "saved_ai_outcome": "EXCLUDED"},
        ]

        manifest = build_recovery_manifest(rows)

        self.assertEqual(
            [row["keyword_id"] for row in manifest["eligible_records"]],
            ["candidate-a", "candidate-b", "unknown-a"],
        )
        positional_ids = [row["keyword_id"] for row in rows[:3]]
        self.assertIn("excluded-a", positional_ids)
        self.assertNotEqual(set(positional_ids),
                            {row["keyword_id"] for row in manifest["eligible_records"]})
        self.assertEqual(manifest["excluded_ids"], ["excluded-a", "excluded-b"])
        self.assertNotIn("excluded-a", [row["keyword_id"] for row in manifest["eligible_records"]])

    def test_committed_manifest_matches_status_filtered_610_row_source(self):
        reports = ROOT / "Documents" / "Reports"
        source_path = reports / "TRENDSCOUT_AI_QUALITY_FOLLOWUP_610.csv"
        detail_path = reports / "TRENDSCOUT_AI_QUALITY_RECOVERY_610.csv"
        manifest_path = reports / "TRENDSCOUT_AI_RECOVERY_ELIGIBLE_MANIFEST_535.json"
        with source_path.open(encoding="utf-8-sig", newline="") as stream:
            source_rows = list(csv.DictReader(stream))
        with detail_path.open(encoding="utf-8-sig", newline="") as stream:
            detailed_rows = list(csv.DictReader(stream))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(manifest["manifest_version"], RECOVERY_MANIFEST_VERSION)
        self.assertEqual(manifest["source_sha256"], hashlib.sha256(source_path.read_bytes()).hexdigest())
        self.assertEqual(build_recovery_manifest(source_rows)["eligible_records"],
                         manifest["eligible_records"])
        self.assertEqual(build_recovery_manifest(source_rows)["excluded_ids"],
                         manifest["excluded_ids"])
        self.assertEqual(
            {row["keyword_id"]: row["saved_ai_outcome"] for row in source_rows},
            {row["keyword_id"]: row["saved_ai_outcome"] for row in detailed_rows},
        )
        self.assertEqual((manifest["source_row_count"], manifest["eligible_count"],
                          manifest["excluded_count"]), (610, 535, 75))

    def test_deduplicates_before_splitting_batches(self):
        source = [
            {"keyword_id": letter, "saved_ai_outcome": "UNCLASSIFIED"}
            for letter in ("a", "b", "c", "d")
        ]
        manifest = build_recovery_manifest(source)
        calls = []

        plan, _ = invoke_recovery_batches(
            ["a", "b", "a", "c", "d", "b"],
            manifest=manifest,
            runtime_records=_runtime_rows(("a", "b", "c", "d")),
            batch_size=2,
            invoke_batch=lambda batch: calls.append(batch),
        )

        self.assertEqual(plan.duplicate_request_count, 2)
        self.assertEqual(plan.batches, (("a", "b"), ("c", "d")))
        self.assertEqual(calls, [("a", "b"), ("c", "d")])
        self.assertEqual(len({keyword_id for batch in calls for keyword_id in batch}), 4)

    def test_excluded_id_rejected_before_any_provider_batch(self):
        manifest = build_recovery_manifest([
            {"keyword_id": "allowed", "saved_ai_outcome": "UNCLASSIFIED"},
            {"keyword_id": "excluded", "saved_ai_outcome": "EXCLUDED"},
        ])
        calls = []

        with self.assertRaisesRegex(RecoveryScopeError, "RECOVERY_EXCLUDED_ID"):
            invoke_recovery_batches(
                ["allowed", "excluded"],
                manifest=manifest,
                runtime_records=_runtime_rows(("allowed",)),
                invoke_batch=lambda batch: calls.append(batch),
            )

        self.assertEqual(calls, [])

    def test_runtime_status_is_validated_for_entire_scope_before_provider(self):
        manifest = build_recovery_manifest([
            {"keyword_id": "allowed-a", "saved_ai_outcome": "UNCLASSIFIED"},
            {"keyword_id": "allowed-b", "saved_ai_outcome": "UNCLASSIFIED"},
        ])
        runtime = _runtime_rows(("allowed-a", "allowed-b"))
        runtime["allowed-b"]["decision"] = "EXCLUDED"
        calls = []

        with self.assertRaisesRegex(RecoveryScopeError, "RECOVERY_RUNTIME_STATUS_REJECTED"):
            invoke_recovery_batches(
                ["allowed-a", "allowed-b"],
                manifest=manifest,
                runtime_records=runtime,
                batch_size=1,
                invoke_batch=lambda batch: calls.append(batch),
            )

        self.assertEqual(calls, [])

    def test_unmanifested_id_rejected_before_provider_batch(self):
        manifest = build_recovery_manifest([
            {"keyword_id": "allowed", "saved_ai_outcome": "UNCLASSIFIED"},
        ])
        calls = []

        with self.assertRaisesRegex(RecoveryScopeError, "RECOVERY_ID_NOT_IN_MANIFEST"):
            invoke_recovery_batches(
                ["allowed", "outside-manifest"],
                manifest=manifest,
                runtime_records=_runtime_rows(("allowed", "outside-manifest")),
                invoke_batch=lambda batch: calls.append(batch),
            )

        self.assertEqual(calls, [])

    def test_conflicting_duplicate_source_status_rejected(self):
        with self.assertRaisesRegex(RecoveryScopeError, "RECOVERY_STATUS_CONFLICT"):
            build_recovery_manifest([
                {"keyword_id": "same-id", "saved_ai_outcome": "UNCLASSIFIED"},
                {"keyword_id": "same-id", "saved_ai_outcome": "EXCLUDED"},
            ])


if __name__ == "__main__":
    unittest.main()
