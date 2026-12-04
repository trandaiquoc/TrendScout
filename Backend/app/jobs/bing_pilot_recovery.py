"""Owner-invoked recovery for a retained Bing pilot checkpoint."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from app.jobs.public_admission import MANUAL_SOURCE_REFRESH_MARKER, AdmissionDenied
from app.sources.bing_search.verification_plan import build_verification_plan
from app.sources.catalog import BING_SOURCE_ID, GOOGLE_SOURCE_ID

OLD_BING_PILOT_JOB_ID = "08427545231aae73f06ffeac8acc20bd"
_PERSISTED_BING_EVIDENCE_RETENTION = timedelta(days=7)


def _json_digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False,
                         allow_nan=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _candidate_manifest(plan):
    return [[
        item.record_id, item.keyword, item.identity, item.source_id,
        item.observed_at.isoformat(), item.fetched_at.isoformat(), item.reason,
    ] for item in plan.candidates]


def _validated_old_pilot(archive):
    job = archive.get("job") if isinstance(archive, dict) else None
    if not isinstance(job, dict) or job.get("job_id") != OLD_BING_PILOT_JOB_ID:
        raise AdmissionDenied("RECOVERY_PARENT_UNAVAILABLE")
    if _json_digest(job) != archive.get("archive_digest"):
        raise AdmissionDenied("RECOVERY_ARCHIVE_INVALID")
    metadata = job.get("request_metadata")
    if (not isinstance(metadata, dict) or metadata.get("sources") != [BING_SOURCE_ID]
            or job.get("state") != "QUEUED" or job.get("attempts") != 1
            or job.get("owner") is not None or job.get("lease_until") is not None):
        raise AdmissionDenied("RECOVERY_PARENT_SCOPE_INVALID")
    checkpoints = job.get("source_checkpoints")
    entry = checkpoints.get(BING_SOURCE_ID) if isinstance(checkpoints, dict) else None
    snapshot = entry.get("snapshot") if isinstance(entry, dict) else None
    if (not isinstance(entry, dict) or entry.get("snapshot_storage", "INLINE") != "INLINE"
            or not isinstance(snapshot, dict)):
        raise AdmissionDenied("RECOVERY_CHECKPOINT_UNAVAILABLE")
    if _json_digest(snapshot) != entry.get("digest") or entry.get("revision") != 1:
        raise AdmissionDenied("RECOVERY_CHECKPOINT_INVALID")
    progress = snapshot.get("progress")
    receipt = progress.get("bing_receipt") if isinstance(progress, dict) else None
    if (not isinstance(receipt, dict)
            or receipt.get("provider_request_count") != 1
            or receipt.get("candidate_total") != 1235
            or not isinstance(receipt.get("candidate_record_ids"), list)
            or len(receipt["candidate_record_ids"]) != 1235
            or len(receipt.get("completed_candidate_ids", [])) != 1
            or len(receipt.get("records", [])) != 1):
        raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")
    record = receipt["records"][0]
    verification = record.get("bing_verification") if isinstance(record, dict) else None
    if (not isinstance(verification, dict) or verification.get("status") != "VERIFIED"
            or verification.get("rejected_result_count") != 0
            or not isinstance(verification.get("results"), list)
            or len(verification["results"]) != 10
            or record.get("candidate_keyword_id") != receipt["completed_candidate_ids"][0]
            or receipt["completed_candidate_ids"][0] != receipt["candidate_record_ids"][0]):
        raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")
    return job, entry, snapshot, receipt


def _persisted_verification_records(rows, completed_ids, *, now):
    """Rebuild expired checkpoint records only from matching retained source evidence."""
    by_id = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("record_id"), str):
            continue
        evidence = row.get("evidence")
        if isinstance(evidence, str):
            try:
                evidence = json.loads(evidence)
            except (TypeError, ValueError):
                continue
        if isinstance(evidence, dict):
            by_id[row["record_id"]] = (row, evidence)

    recovered = []
    cutoff = now - _PERSISTED_BING_EVIDENCE_RETENTION
    for candidate_id in completed_ids:
        item = by_id.get(candidate_id)
        if item is None:
            return None
        row, evidence = item
        verification = evidence.get("bing_verification")
        if not isinstance(verification, dict):
            return None
        fetched_at = verification.get("fetched_at")
        try:
            fetched = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError):
            return None
        if (fetched.tzinfo is None or fetched.utcoffset() is None
                or not cutoff <= fetched.astimezone(timezone.utc) <= now
                or verification.get("status") != "VERIFIED"
                or verification.get("rejected_result_count") != 0
                or type(verification.get("result_count")) is not int
                or not 1 <= verification["result_count"] <= 10
                or not isinstance(verification.get("results"), list)
                or len(verification["results"]) != verification["result_count"]
                or type(verification.get("provider_result_count")) is not int
                or verification["provider_result_count"] < verification["result_count"]
                or not isinstance(row.get("canonical_keyword"), str)
                or row.get("source_id") != GOOGLE_SOURCE_ID
                or row.get("data_mode") != "LIVE"):
            return None
        try:
            from app.sources.google_trends.trending_now import normalize_keyword

            _, normalized = normalize_keyword(row["canonical_keyword"])
        except (TypeError, ValueError):
            return None
        recovered.append({
            "record_type": "BING_SAVED_CANDIDATE_VERIFICATION",
            "candidate_keyword_id": candidate_id,
            "candidate_identity": hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
            "candidate_keyword": row["canonical_keyword"],
            "candidate_source_id": row["source_id"],
            "candidate_observed_at": row.get("observed_at"),
            "bing_verification": verification,
        })
    return recovered


class BingPilotRecovery:
    """Archive, re-admit, seed and continue the original ten-candidate pilot."""

    def __init__(self, *, admission, worker, candidate_loader, resolve_grant,
                 utcnow=lambda: datetime.now(timezone.utc)):
        if (not callable(getattr(admission, "archive_job_for_bing_recovery", None))
                or not callable(getattr(admission, "admit", None))
                or not callable(getattr(worker, "run_once", None))
                or not callable(candidate_loader) or not callable(resolve_grant)
                or not callable(utcnow)):
            raise TypeError("durable admission, worker, candidates and checkpoint grant required")
        self.admission = admission
        self.worker = worker
        self.candidate_loader = candidate_loader
        self.resolve_grant = resolve_grant
        self.utcnow = utcnow

    def prepare(self, *, expected_candidate_ids_digest):
        """Persist an immutable archive and idempotent recovery checkpoint."""
        now = self.utcnow().astimezone(timezone.utc)
        archive = self.admission.archive_job_for_bing_recovery(
            OLD_BING_PILOT_JOB_ID, now=now,
        )
        old_job, _old_entry, old_snapshot, old_receipt = _validated_old_pilot(archive)
        loaded = self.candidate_loader(now)
        if not isinstance(loaded, (tuple, list)):
            raise AdmissionDenied("GOOGLE_CANDIDATE_STORE_UNAVAILABLE")
        plan = build_verification_plan(
            tuple(loaded), policy_fingerprint=old_job["plan_fingerprint"],
            started_at=now, recently_verified=frozenset(),
        )
        candidate_ids = [item.record_id for item in plan.candidates]
        ids_digest = _json_digest(candidate_ids)
        if (len(candidate_ids) != 1235
                or candidate_ids != old_receipt["candidate_record_ids"]
                or ids_digest != expected_candidate_ids_digest):
            raise AdmissionDenied("RECOVERY_CANDIDATE_MANIFEST_MISMATCH")
        first_id = old_receipt["completed_candidate_ids"][0]
        if first_id != candidate_ids[0]:
            raise AdmissionDenied("RECOVERY_FIRST_RECEIPT_MISMATCH")
        manifest_digest = _json_digest(_candidate_manifest(plan))
        request_metadata = {
            "sources": [BING_SOURCE_ID],
            "manual_source_refresh": MANUAL_SOURCE_REFRESH_MARKER,
            "recovery_of_job_id": OLD_BING_PILOT_JOB_ID,
            "candidate_manifest_digest": manifest_digest,
        }
        accepted = self.admission.admit(
            "bing-recovery-" + OLD_BING_PILOT_JOB_ID + "-v1",
            now=now, request_metadata=request_metadata,
        )
        child = self.admission.read_job_unmetered(accepted["job_id"])
        if not isinstance(child, dict):
            raise AdmissionDenied("RECOVERY_CHILD_UNAVAILABLE")
        grant = self.resolve_grant(BING_SOURCE_ID, now)
        if grant is None:
            raise AdmissionDenied("CHECKPOINT_POLICY_UNAVAILABLE")
        saved = child.get("source_checkpoints", {}).get(BING_SOURCE_ID)
        if saved is None:
            progress = {
                "bing_receipt": {
                    "plan_fingerprint": self.admission.policy.plan_fingerprint,
                    "candidate_record_ids": candidate_ids,
                    "candidate_manifest_digest": manifest_digest,
                    "completed_candidate_ids": [first_id],
                    "records": old_receipt["records"],
                    "candidate_total": len(candidate_ids),
                    "provider_request_count": old_receipt["provider_request_count"],
                },
            }
            recovery_snapshot = {
                "schema": 1,
                "source_id": BING_SOURCE_ID,
                "data_mode": "LIVE",
                "plan_fingerprint": self.admission.policy.plan_fingerprint,
                "phase": "RUNNING",
                "progress": progress,
            }
            self.worker.journal.seed_unclaimed_recovery(
                child["job_id"], source_id=BING_SOURCE_ID, grant=grant,
                now=now, snapshot=recovery_snapshot,
                recovery_of_job_id=OLD_BING_PILOT_JOB_ID,
                manifest_digest=manifest_digest,
            )
            child = self.admission.read_job_unmetered(accepted["job_id"])
            saved = child.get("source_checkpoints", {}).get(BING_SOURCE_ID)
        if (not isinstance(saved, dict)
                or saved.get("snapshot", {}).get("progress", {})
                .get("bing_receipt", {}).get("candidate_manifest_digest") != manifest_digest):
            raise AdmissionDenied("RECOVERY_CHILD_CHECKPOINT_MISMATCH")
        return {
            "recovery_job_id": accepted["job_id"],
            "recovery_result": accepted["result"],
            "old_job_archived": True,
            "archive_digest": archive["archive_digest"],
            "candidate_total": len(candidate_ids),
            "completed_before_recovery": 1,
            "pending_before_recovery": len(candidate_ids) - 1,
            "candidate_ids_digest": ids_digest,
            "candidate_manifest_digest": manifest_digest,
            "checkpoint_revision": saved.get("revision"),
            "checkpoint_digest": saved.get("digest"),
            "old_snapshot_phase": old_snapshot.get("phase"),
        }

    async def run_remaining(self, *, job_id, owner, max_new_requests=9, on_slice=None):
        """Run bounded Bing-only slices; stop on any non-success or no progress."""
        if (type(max_new_requests) is not int or not 0 <= max_new_requests <= 9
                or on_slice is not None and not callable(on_slice)):
            raise ValueError("Bing pilot request bound must be between zero and nine")
        initial = self.admission.read_job_unmetered(job_id)
        initial_receipt = initial["source_checkpoints"][BING_SOURCE_ID]["snapshot"][
            "progress"]["bing_receipt"]
        campaign_base = self._campaign_base_requests(
            job_id, initial_receipt["provider_request_count"],
        )
        start_completed = len(initial_receipt["completed_candidate_ids"])
        slices = []
        while len(slices) < max_new_requests:
            before = self.admission.read_job_unmetered(job_id)
            if not isinstance(before, dict) or before.get("state") != "QUEUED":
                break
            source_checkpoint = before.get("source_checkpoints", {}).get(BING_SOURCE_ID)
            progress = (source_checkpoint.get("snapshot", {}).get("progress", {})
                        .get("bing_receipt") if isinstance(source_checkpoint, dict) else None)
            if not isinstance(progress, dict):
                break
            if type(progress.get("provider_request_count")) is not int:
                break
            if (progress["provider_request_count"] - campaign_base >= 9
                    or not self._bing_daily_room()):
                break
            available = before.get("available_at")
            if isinstance(available, str) and datetime.fromisoformat(available) > self.utcnow():
                break
            previous_completed = len(progress.get("completed_candidate_ids", []))
            previous_revision = source_checkpoint.get("revision")
            result = await self.worker.run_once(owner, job_id=job_id)
            after = self.admission.read_job_unmetered(job_id)
            after_checkpoint = (after or {}).get("source_checkpoints", {}).get(BING_SOURCE_ID)
            after_progress = (after_checkpoint or {}).get("snapshot", {}).get(
                "progress", {}).get("bing_receipt")
            if not isinstance(after, dict) or not isinstance(after_progress, dict):
                break
            current_completed = len(after_progress.get("completed_candidate_ids", []))
            current_requests = after_progress.get(
                "provider_request_count", initial_receipt["provider_request_count"],
            )
            slice_status = {
                "state": after.get("state"),
                "completed": current_completed,
                "provider_requests": current_requests,
                "checkpoint_revision": after_checkpoint.get("revision"),
                "error": after.get("terminal_reason"),
            }
            slices.append(slice_status)
            if on_slice is not None:
                on_slice(dict(slice_status))
            if current_completed <= previous_completed:
                break
            if after.get("state") != "QUEUED":
                break
            if after_checkpoint.get("revision") == previous_revision:
                break
            if result is None:
                break
        final_job = self.admission.read_job_unmetered(job_id)
        final_cp = (final_job or {}).get("source_checkpoints", {}).get(BING_SOURCE_ID)
        final_progress = (final_cp or {}).get("snapshot", {}).get("progress", {}).get(
            "bing_receipt", {})
        return {
            "job_id": job_id,
            "state": final_job.get("state") if isinstance(final_job, dict) else "MISSING",
            "completed_before": start_completed,
            "completed_after": len(final_progress.get("completed_candidate_ids", [])),
            "candidate_total": final_progress.get("candidate_total"),
            "provider_requests_total": final_progress.get("provider_request_count"),
            "new_request_count": max(0, final_progress.get("provider_request_count", 0)
                                     - initial_receipt["provider_request_count"]),
            "checkpoint_revision": final_cp.get("revision") if isinstance(final_cp, dict) else None,
            "slices": slices,
            "last_error": final_job.get("terminal_reason") if isinstance(final_job, dict) else None,
        }

    def _state_snapshot_unmetered(self):
        return self.admission.store.transact(
            self.admission.state_key, lambda state: (state, deepcopy(state)),
        )

    def _bing_daily_room(self):
        """Fail closed against the configured UTC Bing allocation, even locally."""
        policy = self.admission.policy
        pool_name = policy.source_allocations.get(BING_SOURCE_ID, "serpapi_bing")
        limit = policy.pools.get(pool_name)
        if limit is None:
            return False
        now = self.utcnow().astimezone(timezone.utc)
        day = self.admission._quota_day(pool_name, now).isoformat()
        state = self._state_snapshot_unmetered()
        quota = state.get("quota", {})
        bucket = quota.get(f"{pool_name}:day:{day}", {"requests": 0})
        used = bucket.get("requests") if isinstance(bucket, dict) else None
        return type(used) is int and 0 <= used < min(3, limit.daily_requests)

    def _campaign_base_requests(self, job_id, current_requests):
        """Persist the first observed count so retries and child jobs share one cap."""
        def persist(state):
            jobs = state.get("jobs")
            job = jobs.get(job_id) if isinstance(jobs, dict) else None
            metadata = job.get("request_metadata") if isinstance(job, dict) else None
            if not isinstance(metadata, dict):
                return state, max(0, current_requests - 9)
            base = metadata.get("recovery_campaign_base_requests")
            if type(base) is int and 0 <= base <= current_requests:
                return state, base
            if base is not None:
                return state, max(0, current_requests - 9)
            base = current_requests
            metadata["recovery_campaign_base_requests"] = base
            return state, base

        return self.admission.store.transact(self.admission.state_key, persist)


class BingCheckpointRecovery:
    """Recover verified candidate receipts from a terminal multi-source LIVE job."""

    def __init__(self, *, admission, worker, candidate_loader, resolve_grant,
                 utcnow=lambda: datetime.now(timezone.utc)):
        if (not callable(getattr(admission, "archive_job_for_bing_recovery", None))
                or not callable(getattr(admission, "admit", None))
                or not callable(candidate_loader) or not callable(resolve_grant)
                or not callable(utcnow)
                or not callable(getattr(getattr(worker, "journal", None),
                                        "seed_unclaimed_recovery", None))):
            raise TypeError("durable Bing recovery dependencies required")
        self.admission = admission
        self.worker = worker
        self.candidate_loader = candidate_loader
        self.resolve_grant = resolve_grant
        self.utcnow = utcnow

    def prepare(self, parent_job_id, *, expected_candidate_ids_digest=None):
        """Archive the parent, preserve verified rows, and skip ambiguous attempts."""
        now = self.utcnow().astimezone(timezone.utc)
        archive = self.admission.archive_job_for_bing_recovery(parent_job_id, now=now)
        parent = archive.get("job") if isinstance(archive, dict) else None
        if (not isinstance(parent, dict) or parent.get("job_id") != parent_job_id
                or _json_digest(parent) != archive.get("archive_digest")):
            raise AdmissionDenied("RECOVERY_ARCHIVE_INVALID")
        metadata = parent.get("request_metadata")
        if (not isinstance(metadata, dict)
                or BING_SOURCE_ID not in metadata.get("sources", [])):
            raise AdmissionDenied("RECOVERY_PARENT_SCOPE_INVALID")
        checkpoints = parent.get("source_checkpoints")
        entry = checkpoints.get(BING_SOURCE_ID) if isinstance(checkpoints, dict) else None
        snapshot = entry.get("snapshot") if isinstance(entry, dict) else None
        if not isinstance(entry, dict) or not isinstance(snapshot, dict):
            raise AdmissionDenied("RECOVERY_CHECKPOINT_INVALID")
        storage = entry.get("snapshot_storage", "INLINE")
        if storage == "INLINE":
            if entry.get("snapshot_ref") is not None or _json_digest(snapshot) != entry.get("digest"):
                raise AdmissionDenied("RECOVERY_CHECKPOINT_INVALID")
        elif storage == "EXTERNAL_RECORDS":
            grant = self.resolve_grant(BING_SOURCE_ID, now)
            journal = self.worker.journal
            resolver = getattr(journal, "_resolve_snapshot", None)
            if grant is None or not callable(resolver):
                raise AdmissionDenied("CHECKPOINT_POLICY_UNAVAILABLE")
            try:
                snapshot = resolver(
                    entry, source_id=BING_SOURCE_ID, data_mode="LIVE", now=now,
                )
            except (AdmissionDenied, KeyError, TypeError, ValueError, UnicodeError):
                # Checkpoint blobs have a shorter lifetime than retained Collection
                # evidence. Rebuild only if every completed ID has intact, recent,
                # VERIFIED Bing evidence persisted on its exact Google candidate.
                snapshot = deepcopy(entry.get("snapshot"))
        else:
            raise AdmissionDenied("RECOVERY_CHECKPOINT_INVALID")
        progress = snapshot.get("progress")
        receipt = progress.get("bing_receipt") if isinstance(progress, dict) else None
        if not isinstance(receipt, dict):
            raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")

        candidate_ids = receipt.get("candidate_record_ids")
        completed_ids = receipt.get("completed_candidate_ids")
        records = receipt.get("records")
        candidate_total = receipt.get("candidate_total")
        checkpoint_requests = receipt.get("provider_request_count")
        reservations = parent.get("receipts")
        if (not isinstance(candidate_ids, list) or not candidate_ids
                or len(candidate_ids) != len(set(candidate_ids))
                or any(not isinstance(value, str) or not value for value in candidate_ids)
                or type(candidate_total) is not int or candidate_total != len(candidate_ids)
                or not isinstance(completed_ids, list)
                or len(completed_ids) != len(set(completed_ids))
                or not set(completed_ids) <= set(candidate_ids)
                or not isinstance(records, list)
                or len(records) != len(completed_ids) and not (
                    storage == "EXTERNAL_RECORDS" and not records
                    and isinstance(entry.get("snapshot_ref"), dict)
                    and entry["snapshot_ref"].get("item_count") == len(completed_ids)
                )
                or type(checkpoint_requests) is not int
                or checkpoint_requests < len(completed_ids)
                or checkpoint_requests > candidate_total
                or not isinstance(reservations, dict)):
            raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")
        loaded = self.candidate_loader(now)
        if not isinstance(loaded, (tuple, list)):
            raise AdmissionDenied("GOOGLE_CANDIDATE_STORE_UNAVAILABLE")
        if (storage == "EXTERNAL_RECORDS" and not records
                and isinstance(entry.get("snapshot_ref"), dict)
                and entry["snapshot_ref"].get("item_count") == len(completed_ids)):
            records = _persisted_verification_records(loaded, completed_ids, now=now)
            if records is None:
                raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")
        record_ids = []
        for record in records:
            verification = record.get("bing_verification") if isinstance(record, dict) else None
            identifier = record.get("candidate_keyword_id") if isinstance(record, dict) else None
            if (not isinstance(verification, dict) or verification.get("status") != "VERIFIED"
                    or verification.get("rejected_result_count") != 0
                    or identifier not in completed_ids):
                raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")
            record_ids.append(identifier)
        if len(record_ids) != len(set(record_ids)) or set(record_ids) != set(completed_ids):
            raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")

        reservation_count = sum(
            1 for item in reservations.values()
            if isinstance(item, dict) and item.get("source_id") == BING_SOURCE_ID
        )
        if reservation_count > candidate_total:
            raise AdmissionDenied("RECOVERY_RESERVATIONS_INVALID")
        request_count = max(reservation_count, checkpoint_requests)
        recorded_unknown_ids = receipt.get("unknown_outcome_candidate_ids")
        if "unknown_outcome_candidate_ids" in receipt:
            if not isinstance(recorded_unknown_ids, list):
                raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")
            unknown_ids = recorded_unknown_ids
        else:
            remaining = [identifier for identifier in candidate_ids
                         if identifier not in set(completed_ids)]
            unknown_ids = remaining[:request_count - len(completed_ids)]
        if (len(unknown_ids) != len(set(unknown_ids))
                or any(not isinstance(value, str) for value in unknown_ids)
                or not set(unknown_ids) <= set(candidate_ids)
                or set(unknown_ids) & set(completed_ids)
                or request_count != len(completed_ids) + len(unknown_ids)):
            raise AdmissionDenied("RECOVERY_RECEIPT_INVALID")

        plan = build_verification_plan(
            tuple(loaded), policy_fingerprint=parent.get("plan_fingerprint"),
            started_at=now, recently_verified=frozenset(),
        )
        current_candidate_ids = [item.record_id for item in plan.candidates]
        if (len(current_candidate_ids) != len(candidate_ids)
                or set(current_candidate_ids) != set(candidate_ids)):
            raise AdmissionDenied("RECOVERY_CANDIDATE_MANIFEST_MISMATCH")
        candidate_ids_digest = _json_digest(candidate_ids)
        if (expected_candidate_ids_digest is not None
                and expected_candidate_ids_digest != candidate_ids_digest):
            raise AdmissionDenied("RECOVERY_CANDIDATE_MANIFEST_MISMATCH")
        manifest_digest = _json_digest(_candidate_manifest(plan))
        campaign_base = metadata.get("recovery_campaign_base_requests", checkpoint_requests)
        if type(campaign_base) is not int or not 0 <= campaign_base <= request_count:
            raise AdmissionDenied("RECOVERY_CAMPAIGN_BUDGET_INVALID")
        request_metadata = {
            "sources": [BING_SOURCE_ID],
            "manual_source_refresh": MANUAL_SOURCE_REFRESH_MARKER,
            "recovery_of_job_id": parent_job_id,
            "candidate_manifest_digest": manifest_digest,
            "recovery_campaign_base_requests": campaign_base,
        }
        accepted = self.admission.admit(
            "bing-checkpoint-recovery-" + parent_job_id + "-v1",
            now=now, request_metadata=request_metadata,
        )
        child = self.admission.read_job_unmetered(accepted["job_id"])
        if not isinstance(child, dict):
            raise AdmissionDenied("RECOVERY_CHILD_UNAVAILABLE")
        grant = self.resolve_grant(BING_SOURCE_ID, now)
        if grant is None:
            raise AdmissionDenied("CHECKPOINT_POLICY_UNAVAILABLE")
        saved = child.get("source_checkpoints", {}).get(BING_SOURCE_ID)
        if saved is None:
            recovery_snapshot = {
                "schema": 1,
                "source_id": BING_SOURCE_ID,
                "data_mode": "LIVE",
                "plan_fingerprint": self.admission.policy.plan_fingerprint,
                "phase": "RUNNING",
                "progress": {"bing_receipt": {
                    "plan_fingerprint": self.admission.policy.plan_fingerprint,
                    # The handler rebuilds the current plan in deterministic rank
                    # order. Keep that order in the child checkpoint while all
                    # receipt outcomes remain keyed by candidate ID.
                    "candidate_record_ids": current_candidate_ids,
                    "candidate_manifest_digest": manifest_digest,
                    "completed_candidate_ids": completed_ids,
                    "unknown_outcome_candidate_ids": unknown_ids,
                    "records": records,
                    "candidate_total": candidate_total,
                    "provider_request_count": request_count,
                }},
            }
            self.worker.journal.seed_unclaimed_recovery(
                child["job_id"], source_id=BING_SOURCE_ID, grant=grant,
                now=now, snapshot=recovery_snapshot,
                recovery_of_job_id=parent_job_id, manifest_digest=manifest_digest,
            )
            child = self.admission.read_job_unmetered(child["job_id"])
            saved = child.get("source_checkpoints", {}).get(BING_SOURCE_ID)
        saved_receipt = (saved.get("snapshot", {}).get("progress", {}).get("bing_receipt")
                         if isinstance(saved, dict) else None)
        if (not isinstance(saved_receipt, dict)
                or saved_receipt.get("candidate_manifest_digest") != manifest_digest
                or saved_receipt.get("completed_candidate_ids") != completed_ids
                or saved_receipt.get("unknown_outcome_candidate_ids") != unknown_ids):
            raise AdmissionDenied("RECOVERY_CHILD_CHECKPOINT_MISMATCH")
        return {
            "recovery_job_id": child["job_id"],
            "recovery_result": accepted["result"],
            "parent_archived": True,
            "archive_digest": archive["archive_digest"],
            "candidate_total": candidate_total,
            "completed_before_recovery": len(completed_ids),
            "unknown_outcome_count": len(unknown_ids),
            "pending_before_recovery": candidate_total - len(completed_ids) - len(unknown_ids),
            "candidate_ids_digest": candidate_ids_digest,
            "candidate_manifest_digest": manifest_digest,
            "checkpoint_revision": saved.get("revision"),
        }
