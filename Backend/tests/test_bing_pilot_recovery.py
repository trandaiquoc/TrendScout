import asyncio
import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.jobs.bing_pilot_recovery import (
    OLD_BING_PILOT_JOB_ID,
    BingCheckpointRecovery,
    BingPilotRecovery,
)
from app.jobs.public_admission import AdmissionPolicy, PoolLimit, PublicAdmission
from app.jobs.source_checkpoints import CheckpointGrant, SourceCheckpointJournal
from app.sources.bing_search.verification_plan import build_verification_plan
from app.sources.catalog import BING_SOURCE_ID, GOOGLE_SOURCE_ID
from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore

NOW = datetime(2026, 12, 3, 8, tzinfo=timezone.utc)


class Store:
    def __init__(self, path):
        self.inner = LocalSQLiteAtomicStateStore(path, environment_profile="test")

    def transact(self, key, operation):
        return self.inner.transact(key, operation)


def make_admission(path):
    policy = AdmissionPolicy(
        enabled_sources=frozenset({BING_SOURCE_ID, GOOGLE_SOURCE_ID}),
        pools={"serpapi": PoolLimit(100, 1000, 100, 1000, 1)},
        plan_fingerprint="a" * 64, max_job_seconds=600,
        receipt_seconds=900, enabled=True,
    )
    return PublicAdmission(Store(path), policy, state_key="bing-recovery-test")


class BingPilotRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "state.sqlite")
        self.admission = make_admission(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_run_remaining_enforces_campaign_cap_across_recovery_chain(self):
        child_id, parent_id = "1" * 32, "2" * 32
        child = {
            "state": "QUEUED", "request_metadata": {
                "recovery_of_job_id": parent_id, "recovery_campaign_base_requests": 51,
            },
            "source_checkpoints": {BING_SOURCE_ID: {"revision": 1, "snapshot": {
                "progress": {"bing_receipt": {
                    "provider_request_count": 60, "completed_candidate_ids": ["a"],
                    "candidate_total": 10,
                }},
            }}},
        }
        parent = {
            "job_id": parent_id, "request_metadata": {"sources": [BING_SOURCE_ID]},
            "source_checkpoints": {BING_SOURCE_ID: {"snapshot": {
                "progress": {"bing_receipt": {"provider_request_count": 51}},
            }}},
        }
        def install(state):
            state.update({"jobs": {child_id: child}, "bing_recovery_archives": {
                parent_id: {"job": parent},
            }})
            return state, None
        self.admission.store.transact(self.admission.state_key, install)
        self.admission.read_job_unmetered = lambda identifier: child

        class Worker:
            async def run_once(self, *_args, **_kwargs):
                raise AssertionError("campaign cap must prevent another provider request")

        recovery = BingPilotRecovery.__new__(BingPilotRecovery)
        recovery.admission, recovery.worker, recovery.utcnow = self.admission, Worker(), lambda: NOW
        result = asyncio.run(recovery.run_remaining(
            job_id=child_id, owner="test-owner", max_new_requests=9,
        ))
        self.assertEqual(result["new_request_count"], 0)
        self.assertEqual(result["provider_requests_total"], 60)

    def test_run_remaining_enforces_utc_daily_bing_cap(self):
        child_id, parent_id = "3" * 32, "4" * 32
        child = {
            "state": "QUEUED", "request_metadata": {"recovery_of_job_id": parent_id},
            "source_checkpoints": {BING_SOURCE_ID: {"revision": 1, "snapshot": {
                "progress": {"bing_receipt": {
                    "provider_request_count": 51, "completed_candidate_ids": ["a"],
                    "candidate_total": 10,
                }},
            }}},
        }
        parent = {
            "job_id": parent_id, "request_metadata": {"sources": [BING_SOURCE_ID]},
            "source_checkpoints": {BING_SOURCE_ID: {"snapshot": {
                "progress": {"bing_receipt": {"provider_request_count": 51}},
            }}},
        }
        def install(state):
            state.update({"jobs": {child_id: child}, "bing_recovery_archives": {
                parent_id: {"job": parent},
            }, "quota": {f"serpapi:day:{NOW.date().isoformat()}": {
                "requests": 3, "cost": 3,
            }}})
            return state, None
        self.admission.store.transact(self.admission.state_key, install)
        self.admission.read_job_unmetered = lambda identifier: child

        class Worker:
            async def run_once(self, *_args, **_kwargs):
                raise AssertionError("daily cap must prevent another provider request")

        recovery = BingPilotRecovery.__new__(BingPilotRecovery)
        recovery.admission, recovery.worker, recovery.utcnow = self.admission, Worker(), lambda: NOW
        result = asyncio.run(recovery.run_remaining(
            job_id=child_id, owner="test-owner", max_new_requests=9,
        ))
        self.assertEqual(result["new_request_count"], 0)
        self.assertEqual(result["provider_requests_total"], 51)

    def test_archive_precedes_prune_and_preserves_expired_checkpoint(self):
        old_id = "a" * 32
        checkpoint_snapshot = {
            "schema": 1, "source_id": BING_SOURCE_ID, "data_mode": "LIVE",
            "plan_fingerprint": "a" * 64, "phase": "RUNNING",
            "progress": {"bing_receipt": {"candidate_record_ids": ["b" * 64]}},
        }
        checkpoint_digest = hashlib.sha256(json.dumps(
            checkpoint_snapshot, sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        created = self.admission.admit(
            "expired-bing-parent-idempotency", now=NOW - timedelta(hours=1),
            request_metadata={"sources": [BING_SOURCE_ID, GOOGLE_SOURCE_ID]},
        )
        old_id = created["job_id"]

        def expire(state):
            job = state["jobs"][old_id]
            job["expires_at"] = (NOW - timedelta(minutes=1)).isoformat()
            job["source_checkpoints"] = {BING_SOURCE_ID: {
                "policy_version": "TEST", "data_mode": "LIVE", "revision": 13,
                "created_at": (NOW - timedelta(hours=1)).isoformat(),
                "retain_until": (NOW - timedelta(minutes=1)).isoformat(),
                "digest": checkpoint_digest, "snapshot_storage": "INLINE",
                "snapshot": checkpoint_snapshot, "snapshot_ref": None,
            }}
            return state, None

        self.admission.store.transact(self.admission.state_key, expire)
        archived = self.admission.archive_job_for_bing_recovery(old_id, now=NOW)
        self.admission.admit(
            "trigger-prune-admission-0001", now=NOW,
            request_metadata={"sources": [GOOGLE_SOURCE_ID]},
        )
        current = self.admission.store.transact(
            self.admission.state_key, lambda state: (state, state),
        )
        self.assertNotIn(old_id, current["jobs"])
        self.assertEqual(current["bing_recovery_archives"][old_id], archived)
        self.assertEqual(archived["job"]["source_checkpoints"][BING_SOURCE_ID]["revision"], 13)
        self.assertEqual(archived["job"]["source_checkpoints"][BING_SOURCE_ID]["digest"],
                         checkpoint_digest)

    def test_unclaimed_recovery_checkpoint_is_revision_one_and_idempotent(self):
        parent_id = "c" * 32
        manifest_digest = "d" * 64
        accepted = self.admission.admit(
            "bing-recovery-child-idempotency", now=NOW,
            request_metadata={
                "sources": [BING_SOURCE_ID],
                "manual_source_refresh": "VERCEL_OPERATOR_AUTHENTICATED_MANUAL_REFRESH_V1",
                "recovery_of_job_id": parent_id,
                "candidate_manifest_digest": manifest_digest,
            },
        )
        snapshot = {
            "schema": 1, "source_id": BING_SOURCE_ID, "data_mode": "LIVE",
            "plan_fingerprint": "a" * 64, "phase": "RUNNING",
            "progress": {"bing_receipt": {
                "candidate_record_ids": ["e" * 64],
                "candidate_manifest_digest": manifest_digest,
                "completed_candidate_ids": [], "records": [],
                "candidate_total": 1, "provider_request_count": 0,
            }},
        }
        grant = CheckpointGrant(
            BING_SOURCE_ID, "LIVE", "TEST", NOW + timedelta(minutes=10),
            600, allowed=True,
        )
        journal = SourceCheckpointJournal(self.admission)
        revision = journal.seed_unclaimed_recovery(
            accepted["job_id"], source_id=BING_SOURCE_ID, grant=grant, now=NOW,
            snapshot=snapshot, recovery_of_job_id=parent_id,
            manifest_digest=manifest_digest,
        )
        self.assertEqual(revision, 1)
        self.assertEqual(journal.seed_unclaimed_recovery(
            accepted["job_id"], source_id=BING_SOURCE_ID, grant=grant, now=NOW,
            snapshot=snapshot, recovery_of_job_id=parent_id,
            manifest_digest=manifest_digest,
        ), 1)
        state = self.admission.store.transact(
            self.admission.state_key, lambda value: (value, value),
        )
        checkpoint = state["jobs"][accepted["job_id"]]["source_checkpoints"][BING_SOURCE_ID]
        self.assertEqual(checkpoint["revision"], 1)
        self.assertEqual(checkpoint["snapshot"], snapshot)
        self.assertEqual(checkpoint["retain_until"], grant.expires_at.isoformat())

    def test_unclaimed_recovery_checkpoint_externalizes_large_receipt_records(self):
        parent_id = "f" * 32
        manifest_digest = "a" * 64
        accepted = self.admission.admit(
            "bing-recovery-large-checkpoint-idempotency", now=NOW,
            request_metadata={
                "sources": [BING_SOURCE_ID],
                "manual_source_refresh": "VERCEL_OPERATOR_AUTHENTICATED_MANUAL_REFRESH_V1",
                "recovery_of_job_id": parent_id,
                "candidate_manifest_digest": manifest_digest,
            },
        )
        records = [{"result": "x" * 160_000}]

        class SnapshotBlobs:
            stored = None

            def put(self, payload, *, now, retain_until):
                self.stored = deepcopy(payload)
                raw = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                                 separators=(",", ":")).encode("utf-8")
                return {"digest": hashlib.sha256(raw).hexdigest(),
                        "raw_bytes": len(raw), "item_count": len(payload)}

            def get(self, _reference, *, now):
                return deepcopy(self.stored)

        blobs = SnapshotBlobs()
        journal = SourceCheckpointJournal(self.admission, snapshot_blobs=blobs)
        snapshot = {
            "schema": 1, "source_id": BING_SOURCE_ID, "data_mode": "LIVE",
            "plan_fingerprint": self.admission.policy.plan_fingerprint,
            "phase": "RUNNING",
            "progress": {"bing_receipt": {"records": records}},
        }
        grant = CheckpointGrant(
            BING_SOURCE_ID, "LIVE", "TEST", NOW + timedelta(minutes=10),
            600, allowed=True,
        )

        self.assertEqual(journal.seed_unclaimed_recovery(
            accepted["job_id"], source_id=BING_SOURCE_ID, grant=grant, now=NOW,
            snapshot=snapshot, recovery_of_job_id=parent_id,
            manifest_digest=manifest_digest,
        ), 1)
        state = self.admission.store.transact(
            self.admission.state_key, lambda value: (value, value),
        )
        checkpoint = state["jobs"][accepted["job_id"]]["source_checkpoints"][BING_SOURCE_ID]
        self.assertEqual(checkpoint["snapshot_storage"], "EXTERNAL_RECORDS")
        self.assertEqual(checkpoint["snapshot"]["progress"]["bing_receipt"]["records"], [])
        self.assertEqual(journal._resolve_snapshot(
            checkpoint, source_id=BING_SOURCE_ID, data_mode="LIVE", now=NOW,
        ), snapshot)

    def test_checkpoint_recovery_archives_multisource_revision_and_skips_unknown_attempt(self):
        now = NOW
        rows = tuple({
            "record_id": f"{index:064x}",
            "canonical_keyword": f"recovery candidate {index}",
            "source_id": GOOGLE_SOURCE_ID,
            "data_mode": "LIVE",
            "project": "google_trends:test",
            "observed_at": (now - timedelta(hours=1)).isoformat(),
            "fetched_at": (now - timedelta(minutes=30)).isoformat(),
            "evidence": {"trend_clusters": [{"active": True, "categories": []}]},
        } for index in range(1, 3))
        plan = build_verification_plan(
            rows, policy_fingerprint=self.admission.policy.plan_fingerprint,
            started_at=now, recently_verified=frozenset(),
        )
        current_candidate_ids = [item.record_id for item in plan.candidates]
        candidate_ids = list(reversed(current_candidate_ids))
        completed = candidate_ids[:1]
        verified_record = {
            "candidate_keyword_id": completed[0],
            "bing_verification": {"status": "VERIFIED", "rejected_result_count": 0,
                                  "results": [{"canonical_url": "https://example.com/item"}]},
        }
        snapshot = {
            "schema": 1, "source_id": BING_SOURCE_ID, "data_mode": "LIVE",
            "plan_fingerprint": self.admission.policy.plan_fingerprint,
            "phase": "RUNNING",
            "progress": {"bing_receipt": {
                "candidate_record_ids": candidate_ids,
                "completed_candidate_ids": completed,
                "unknown_outcome_candidate_ids": candidate_ids[1:],
                "records": [verified_record], "candidate_total": len(candidate_ids),
                "provider_request_count": 1,
            }},
        }
        snapshot_digest = hashlib.sha256(json.dumps(
            snapshot, sort_keys=True, ensure_ascii=False, allow_nan=False,
            separators=(",", ":"),
        ).encode()).hexdigest()
        parent = self.admission.admit(
            "multisource-bing-parent-idempotency", now=now,
            request_metadata={"sources": [BING_SOURCE_ID, GOOGLE_SOURCE_ID]},
        )
        parent_id = parent["job_id"]

        def install_parent(state):
            job = state["jobs"][parent_id]
            job.update(state="PARTIAL", owner=None, lease_until=None,
                       terminal_reason="JOB_DEADLINE_EXPIRED")
            job["receipts"] = {
                "1" * 64: {"source_id": BING_SOURCE_ID, "reserved_at": NOW.isoformat()},
                "2" * 64: {"source_id": BING_SOURCE_ID, "reserved_at": NOW.isoformat()},
                "3" * 64: {"source_id": GOOGLE_SOURCE_ID, "reserved_at": NOW.isoformat()},
            }
            job["source_checkpoints"] = {BING_SOURCE_ID: {
                "policy_version": "TEST", "data_mode": "LIVE", "revision": 13,
                "created_at": NOW.isoformat(), "retain_until": (NOW + timedelta(hours=1)).isoformat(),
                "digest": snapshot_digest, "snapshot_storage": "INLINE",
                "snapshot": snapshot, "snapshot_ref": None,
            }}
            return state, None

        self.admission.store.transact(self.admission.state_key, install_parent)
        recovery_now = now + timedelta(seconds=61)
        grant = CheckpointGrant(
            BING_SOURCE_ID, "LIVE", "TEST", recovery_now + timedelta(minutes=10), 600,
            allowed=True,
        )
        recovery_clock = [recovery_now]
        recovery_grant = [grant]

        blob_payloads = {}

        class SnapshotBlobs:
            def put(self, records, *, now, retain_until):
                raise AssertionError("test fixture should not externalize seeded snapshots")

            def get(self, reference, *, now):
                return deepcopy(blob_payloads[reference["digest"]])

        class Worker:
            journal = SourceCheckpointJournal(
                self.admission, snapshot_blobs=SnapshotBlobs(),
            )

        recovery = BingCheckpointRecovery(
            admission=self.admission, worker=Worker(),
            candidate_loader=lambda _now: rows,
            resolve_grant=lambda _source, _now: recovery_grant[0],
            utcnow=lambda: recovery_clock[0],
        )
        result = recovery.prepare(parent_id)
        child = self.admission.read_job_unmetered(result["recovery_job_id"])
        child_checkpoint = child["source_checkpoints"][BING_SOURCE_ID]
        recovered = child_checkpoint["snapshot"]["progress"]["bing_receipt"]
        self.assertEqual(result["candidate_total"], 2)
        self.assertEqual(result["completed_before_recovery"], 1)
        self.assertEqual(result["unknown_outcome_count"], 1)
        self.assertEqual(result["pending_before_recovery"], 0)
        self.assertEqual(child_checkpoint["revision"], 1)
        self.assertEqual(recovered["candidate_record_ids"], current_candidate_ids)
        self.assertEqual(recovered["completed_candidate_ids"], completed)
        self.assertEqual(recovered["unknown_outcome_candidate_ids"], candidate_ids[1:])
        self.assertEqual(recovered["provider_request_count"], 2)

        def expire_child(state):
            job = state["jobs"][child["job_id"]]
            job.update(
                state="EXPIRED", owner=None, lease_until=None,
            )
            checkpoint = job["source_checkpoints"][BING_SOURCE_ID]
            external_snapshot = deepcopy(checkpoint["snapshot"])
            path = ("progress", "bing_receipt", "records")
            records = external_snapshot["progress"]["bing_receipt"]["records"]
            external_snapshot["progress"]["bing_receipt"]["records"] = []
            digest = "e" * 64
            blob_payloads[digest] = records
            checkpoint.update(
                snapshot=external_snapshot,
                snapshot_storage="EXTERNAL_RECORDS",
                snapshot_ref={
                    "digest": digest, "raw_bytes": 128, "item_count": len(records),
                    "path": list(path),
                },
            )
            return state, None

        self.admission.store.transact(self.admission.state_key, expire_child)
        recovery_clock[0] = recovery_now + timedelta(minutes=2)
        recovery_grant[0] = CheckpointGrant(
            BING_SOURCE_ID, "LIVE", "TEST", recovery_clock[0] + timedelta(minutes=10),
            600, allowed=True,
        )
        chained = recovery.prepare(child["job_id"])
        chained_child = self.admission.read_job_unmetered(chained["recovery_job_id"])
        chained_receipt = chained_child["source_checkpoints"][BING_SOURCE_ID][
            "snapshot"]["progress"]["bing_receipt"]
        self.assertNotEqual(chained_child["job_id"], child["job_id"])
        self.assertEqual(chained_receipt["completed_candidate_ids"], completed)
        self.assertEqual(chained_receipt["unknown_outcome_candidate_ids"], candidate_ids[1:])
        self.assertEqual(chained_receipt["provider_request_count"], 2)

    def test_checkpoint_recovery_rebuilds_expired_external_receipt_from_retained_evidence(self):
        now = NOW
        verified_at = (now - timedelta(hours=1)).isoformat()
        rows = tuple({
            "record_id": f"{index:064x}",
            "canonical_keyword": f"retained candidate {index}",
            "source_id": GOOGLE_SOURCE_ID,
            "data_mode": "LIVE",
            "project": "google_trends:US:en",
            "observed_at": (now - timedelta(hours=2)).isoformat(),
            "fetched_at": (now - timedelta(hours=2)).isoformat(),
            "evidence": {"trend_clusters": [{"active": True, "categories": []}]},
        } for index in range(1, 3))
        plan = build_verification_plan(
            rows, policy_fingerprint=self.admission.policy.plan_fingerprint,
            started_at=now, recently_verified=frozenset(),
        )
        candidate_ids = [item.record_id for item in plan.candidates]
        completed = [candidate_ids[0]]
        unknown = [candidate_ids[1]]
        completed_row = next(row for row in rows if row["record_id"] == completed[0])
        completed_row["evidence"]["bing_verification"] = {
            "status": "VERIFIED", "fetched_at": verified_at,
            "rejected_result_count": 0, "result_count": 1,
            "provider_result_count": 1, "results": [{"title": "saved result"}],
        }
        snapshot = {
            "schema": 1, "source_id": BING_SOURCE_ID, "data_mode": "LIVE",
            "plan_fingerprint": self.admission.policy.plan_fingerprint,
            "phase": "RUNNING",
            "progress": {"bing_receipt": {
                "candidate_record_ids": candidate_ids,
                "completed_candidate_ids": completed,
                "unknown_outcome_candidate_ids": unknown,
                "records": [], "candidate_total": 2,
                "provider_request_count": 2,
            }},
        }
        accepted = self.admission.admit(
            "expired-external-bing-parent-001", now=now - timedelta(hours=1),
            request_metadata={"sources": [BING_SOURCE_ID, GOOGLE_SOURCE_ID]},
        )
        parent_id = accepted["job_id"]

        def install_external_parent(state):
            job = state["jobs"][parent_id]
            job.update(state="QUEUED", attempts=1, owner=None, lease_until=None,
                       expires_at=(now - timedelta(minutes=1)).isoformat())
            job["source_checkpoints"] = {BING_SOURCE_ID: {
                "policy_version": "TEST", "data_mode": "LIVE", "revision": 4,
                "created_at": (now - timedelta(hours=1)).isoformat(),
                "retain_until": (now - timedelta(minutes=1)).isoformat(),
                "digest": "e" * 64, "snapshot_storage": "EXTERNAL_RECORDS",
                "snapshot": snapshot,
                "snapshot_ref": {
                    "digest": "f" * 64, "raw_bytes": 256,
                    "item_count": 1, "compression": "zlib",
                    "path": ["progress", "bing_receipt", "records"],
                },
            }}
            return state, None

        self.admission.store.transact(self.admission.state_key, install_external_parent)
        grant = CheckpointGrant(
            BING_SOURCE_ID, "LIVE", "TEST", now + timedelta(minutes=10), 600,
            allowed=True,
        )

        class ExpiredSnapshotBlobs:
            def put(self, _records, *, now, retain_until):
                raise AssertionError("prepare must not rewrite source payloads")

            def get(self, _reference, *, now):
                raise ValueError("source payload unavailable, expired or mismatched")

        class Worker:
            journal = SourceCheckpointJournal(
                self.admission, snapshot_blobs=ExpiredSnapshotBlobs(),
            )

            async def run_once(self, *_args, **_kwargs):
                raise AssertionError("prepare must not execute provider work")

        recovery = BingCheckpointRecovery(
            admission=self.admission, worker=Worker(),
            candidate_loader=lambda _now: rows,
            resolve_grant=lambda _source, _now: grant,
            utcnow=lambda: now,
        )
        prepared = recovery.prepare(parent_id)
        child = self.admission.read_job_unmetered(prepared["recovery_job_id"])
        receipt = child["source_checkpoints"][BING_SOURCE_ID]["snapshot"][
            "progress"]["bing_receipt"]
        self.assertEqual(prepared["completed_before_recovery"], 1)
        self.assertEqual(prepared["unknown_outcome_count"], 1)
        self.assertEqual(receipt["completed_candidate_ids"], completed)
        self.assertEqual(receipt["unknown_outcome_candidate_ids"], unknown)
        self.assertEqual(receipt["records"][0]["candidate_keyword_id"], completed[0])
        self.assertEqual(receipt["records"][0]["bing_verification"]["results"],
                         [{"title": "saved result"}])

    def test_prepare_archives_parent_and_seeds_replayable_child(self):
        now = NOW
        rows = tuple({
            "record_id": f"{index:064x}",
            "canonical_keyword": f"recovery candidate {index:04d}",
            "source_id": GOOGLE_SOURCE_ID,
            "data_mode": "LIVE",
            "project": "google_trends:test",
            "observed_at": (now - timedelta(hours=1)).isoformat(),
            "fetched_at": (now - timedelta(minutes=30)).isoformat(),
            "evidence": {"trend_clusters": [{"active": True, "categories": []}]},
        } for index in range(1, 1236))
        plan = build_verification_plan(
            rows, policy_fingerprint=self.admission.policy.plan_fingerprint,
            started_at=now, recently_verified=frozenset(),
        )
        ids = [candidate.record_id for candidate in plan.candidates]
        ids_digest = hashlib.sha256(json.dumps(
            ids, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        ).encode()).hexdigest()
        old_record = {
            "candidate_keyword_id": plan.candidates[0].record_id,
            "bing_verification": {
                "status": "VERIFIED", "rejected_result_count": 0,
                "results": [{} for _ in range(10)],
            },
        }
        old_snapshot = {
            "schema": 1, "source_id": BING_SOURCE_ID, "data_mode": "LIVE",
            "plan_fingerprint": self.admission.policy.plan_fingerprint,
            "phase": "RUNNING",
            "progress": {"bing_receipt": {
                "plan_fingerprint": self.admission.policy.plan_fingerprint,
                "candidate_record_ids": ids, "completed_candidate_ids": [ids[0]],
                "records": [old_record], "candidate_total": 1235,
                "provider_request_count": 1,
            }},
        }
        snapshot_digest = hashlib.sha256(json.dumps(
            old_snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        ).encode()).hexdigest()
        old_job = {
            "job_id": OLD_BING_PILOT_JOB_ID, "state": "QUEUED", "owner": None,
            "fence": 1, "attempts": 1, "lease_until": None,
            "created_at": (now - timedelta(hours=1)).isoformat(),
            "available_at": (now - timedelta(hours=1)).isoformat(),
            "expires_at": (now - timedelta(minutes=1)).isoformat(),
            "plan_fingerprint": self.admission.policy.plan_fingerprint,
            "request_metadata": {"sources": [BING_SOURCE_ID]},
            "status_polls": 0, "recovery_available": False,
            "continuation_available": False, "receipts": {},
            "source_checkpoints": {BING_SOURCE_ID: {
                "policy_version": "TEST", "data_mode": "LIVE", "revision": 1,
                "created_at": (now - timedelta(hours=1)).isoformat(),
                "retain_until": (now - timedelta(minutes=1)).isoformat(),
                "digest": snapshot_digest, "snapshot_storage": "INLINE",
                "snapshot": old_snapshot, "snapshot_ref": None,
            }},
        }

        def install_parent(state):
            state.update({
                "schema": 1,
                "policy_digest": self.admission.policy_digest,
                "operational_enabled": True,
                "jobs": {OLD_BING_PILOT_JOB_ID: old_job},
                "keys": {}, "starts": [], "quota": {}, "inflight": {},
            })
            return state, None

        self.admission.store.transact(self.admission.state_key, install_parent)
        grant = CheckpointGrant(
            BING_SOURCE_ID, "LIVE", "TEST", now + timedelta(minutes=10), 600,
            allowed=True,
        )

        class Worker:
            journal = SourceCheckpointJournal(self.admission)

            async def run_once(self, *_args, **_kwargs):
                raise AssertionError("prepare must not execute provider work")

        recovery = BingPilotRecovery(
            admission=self.admission, worker=Worker(),
            candidate_loader=lambda _now: rows,
            resolve_grant=lambda _source, _now: grant,
            utcnow=lambda: now,
        )
        first = recovery.prepare(expected_candidate_ids_digest=ids_digest)
        second = recovery.prepare(expected_candidate_ids_digest=ids_digest)
        self.assertEqual(first["recovery_job_id"], second["recovery_job_id"])
        self.assertEqual(second["recovery_result"], "REPLAY")
        self.assertTrue(first["old_job_archived"])
        self.assertEqual(first["candidate_total"], 1235)
        self.assertEqual(first["completed_before_recovery"], 1)
        self.assertEqual(first["pending_before_recovery"], 1234)
        child = self.admission.read_job_unmetered(first["recovery_job_id"])
        checkpoint = child["source_checkpoints"][BING_SOURCE_ID]
        receipt = checkpoint["snapshot"]["progress"]["bing_receipt"]
        self.assertEqual(checkpoint["revision"], 1)
        self.assertEqual(receipt["completed_candidate_ids"], [ids[0]])
        self.assertEqual(receipt["provider_request_count"], 1)
        self.assertEqual(child["request_metadata"]["recovery_of_job_id"],
                         OLD_BING_PILOT_JOB_ID)


if __name__ == "__main__":
    unittest.main()
