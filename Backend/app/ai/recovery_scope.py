"""Fail-closed scope helpers for bounded AI recovery runs."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

ELIGIBLE_RECOVERY_STATUSES = frozenset({
    "NEW_COLLECTION_CANDIDATE_NOT_ASSIGNED",
    "UNCLASSIFIED",
})
EXCLUDED_RECOVERY_STATUS = "EXCLUDED"
RECOVERY_MANIFEST_VERSION = "trendscout-ai-recovery-eligible-v1"


class RecoveryScopeError(ValueError):
    """Raised when a requested recovery scope is missing or unsafe."""


@dataclass(frozen=True)
class RecoveryBatchPlan:
    keyword_ids: tuple[str, ...]
    batches: tuple[tuple[str, ...], ...]
    duplicate_request_count: int


def build_recovery_manifest(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Select the explicit recovery manifest by saved status, never row position."""
    if not isinstance(rows, (list, tuple)):
        raise RecoveryScopeError("RECOVERY_STATUS_ROWS_INVALID")

    status_by_id: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            raise RecoveryScopeError("RECOVERY_STATUS_ROW_INVALID")
        keyword_id = row.get("keyword_id")
        status = row.get("saved_ai_outcome")
        if (not isinstance(keyword_id, str) or not keyword_id.strip() or len(keyword_id) > 64
                or not isinstance(status, str)):
            raise RecoveryScopeError("RECOVERY_STATUS_ROW_INVALID")
        if status not in {*ELIGIBLE_RECOVERY_STATUSES, EXCLUDED_RECOVERY_STATUS}:
            raise RecoveryScopeError("RECOVERY_STATUS_UNKNOWN")
        prior = status_by_id.get(keyword_id)
        if prior is not None and prior != status:
            raise RecoveryScopeError("RECOVERY_STATUS_CONFLICT")
        status_by_id[keyword_id] = status

    eligible_records = [
        {"keyword_id": keyword_id, "baseline_status": status}
        for keyword_id, status in sorted(status_by_id.items())
        if status in ELIGIBLE_RECOVERY_STATUSES
    ]
    excluded_ids = sorted(
        keyword_id for keyword_id, status in status_by_id.items()
        if status == EXCLUDED_RECOVERY_STATUS
    )
    return {
        "manifest_version": RECOVERY_MANIFEST_VERSION,
        "eligible_statuses": sorted(ELIGIBLE_RECOVERY_STATUSES),
        "source_row_count": len(rows),
        "unique_source_id_count": len(status_by_id),
        "eligible_count": len(eligible_records),
        "excluded_count": len(excluded_ids),
        "eligible_records": eligible_records,
        "excluded_ids": excluded_ids,
    }


def validate_recovery_scope(
    requested_ids: Sequence[str],
    *,
    manifest: Mapping[str, object],
    runtime_records: Mapping[str, Mapping[str, object]],
    batch_size: int = 200,
) -> RecoveryBatchPlan:
    """Validate the complete scope, deduplicate, then form provider batches."""
    if (not isinstance(requested_ids, (list, tuple)) or not requested_ids
            or type(batch_size) is not int or batch_size < 1):
        raise RecoveryScopeError("RECOVERY_SCOPE_INVALID")
    if not isinstance(manifest, Mapping) or manifest.get("manifest_version") != RECOVERY_MANIFEST_VERSION:
        raise RecoveryScopeError("RECOVERY_MANIFEST_INVALID")
    if (manifest.get("eligible_statuses") != sorted(ELIGIBLE_RECOVERY_STATUSES)
            or type(manifest.get("source_row_count")) is not int
            or type(manifest.get("unique_source_id_count")) is not int
            or type(manifest.get("eligible_count")) is not int
            or type(manifest.get("excluded_count")) is not int):
        raise RecoveryScopeError("RECOVERY_MANIFEST_INVALID")
    records = manifest.get("eligible_records")
    excluded_values = manifest.get("excluded_ids")
    if not isinstance(records, list) or not isinstance(excluded_values, list):
        raise RecoveryScopeError("RECOVERY_MANIFEST_INVALID")

    eligible_status_by_id: dict[str, str] = {}
    for record in records:
        if not isinstance(record, Mapping):
            raise RecoveryScopeError("RECOVERY_MANIFEST_INVALID")
        keyword_id = record.get("keyword_id")
        status = record.get("baseline_status")
        if (not isinstance(keyword_id, str) or not keyword_id.strip() or len(keyword_id) > 64
                or status not in ELIGIBLE_RECOVERY_STATUSES or keyword_id in eligible_status_by_id):
            raise RecoveryScopeError("RECOVERY_MANIFEST_INVALID")
        eligible_status_by_id[keyword_id] = status

    excluded_ids = set()
    for keyword_id in excluded_values:
        if (not isinstance(keyword_id, str) or not keyword_id.strip() or len(keyword_id) > 64
                or keyword_id in excluded_ids or keyword_id in eligible_status_by_id):
            raise RecoveryScopeError("RECOVERY_MANIFEST_INVALID")
        excluded_ids.add(keyword_id)
    unique_count = len(eligible_status_by_id) + len(excluded_ids)
    if (manifest["eligible_count"] != len(eligible_status_by_id)
            or manifest["excluded_count"] != len(excluded_ids)
            or manifest["unique_source_id_count"] != unique_count
            or manifest["source_row_count"] < unique_count):
        raise RecoveryScopeError("RECOVERY_MANIFEST_INVALID")
    if not isinstance(runtime_records, Mapping):
        raise RecoveryScopeError("RECOVERY_RUNTIME_STATUS_INVALID")

    unique_ids: list[str] = []
    seen: set[str] = set()
    for keyword_id in requested_ids:
        if not isinstance(keyword_id, str) or not keyword_id.strip() or len(keyword_id) > 64:
            raise RecoveryScopeError("RECOVERY_SCOPE_INVALID")
        if keyword_id not in seen:
            seen.add(keyword_id)
            unique_ids.append(keyword_id)

    # Validate every requested ID against the immutable manifest and current
    # runtime status before returning any batch to a provider caller.
    for keyword_id in unique_ids:
        if keyword_id in excluded_ids:
            raise RecoveryScopeError("RECOVERY_EXCLUDED_ID")
        if keyword_id not in eligible_status_by_id:
            raise RecoveryScopeError("RECOVERY_ID_NOT_IN_MANIFEST")
        runtime = runtime_records.get(keyword_id)
        if not isinstance(runtime, Mapping):
            raise RecoveryScopeError("RECOVERY_RUNTIME_STATUS_MISSING")
        eligible = runtime.get("eligible")
        is_eligible = eligible is True or type(eligible) is int and eligible == 1
        user_assigned = runtime.get("user_assigned") is True or type(runtime.get("user_assigned")) is int \
            and runtime.get("user_assigned") == 1
        user_pinned = runtime.get("user_pinned") is True or type(runtime.get("user_pinned")) is int \
            and runtime.get("user_pinned") == 1
        if (not is_eligible or runtime.get("decision") == "EXCLUDED"
                or runtime.get("classification_status") == "INELIGIBLE"
                or user_assigned or user_pinned):
            raise RecoveryScopeError("RECOVERY_RUNTIME_STATUS_REJECTED")

    batches = tuple(
        tuple(unique_ids[index:index + batch_size])
        for index in range(0, len(unique_ids), batch_size)
    )
    return RecoveryBatchPlan(
        keyword_ids=tuple(unique_ids),
        batches=batches,
        duplicate_request_count=len(requested_ids) - len(unique_ids),
    )


def invoke_recovery_batches(
    requested_ids: Sequence[str],
    *,
    manifest: Mapping[str, object],
    runtime_records: Mapping[str, Mapping[str, object]],
    invoke_batch: Callable[[tuple[str, ...]], object],
    batch_size: int = 200,
) -> tuple[RecoveryBatchPlan, list[object]]:
    """Invoke a caller only after the whole request has passed scope checks."""
    if not callable(invoke_batch):
        raise RecoveryScopeError("RECOVERY_INVOKER_INVALID")
    plan = validate_recovery_scope(
        requested_ids,
        manifest=manifest,
        runtime_records=runtime_records,
        batch_size=batch_size,
    )
    results = [invoke_batch(batch) for batch in plan.batches]
    return plan, results
