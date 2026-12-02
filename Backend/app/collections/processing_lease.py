"""Bounded lease rules for resumable Collections processing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

COLLECTION_PROCESSING_LEASE_SECONDS = 150
COLLECTION_ANALYSIS_STAGE = "ANALYZING_SEMANTIC_MEANING"
COLLECTION_ANALYSIS_CONTINUATION_STAGE = "ANALYZING_SEMANTIC_MEANING_CONTINUATION"
COLLECTION_ANALYSIS_BATCH_STAGE = "ANALYZING_SEMANTIC_MEANING_BATCH"
COLLECTION_ANALYSIS_BATCH_CONTINUATION_STAGE = "ANALYZING_SEMANTIC_MEANING_BATCH_CONTINUATION"
COLLECTION_AI_CONTINUATION_STAGE = "CLASSIFYING_AI_CONTINUATION"


def fetch_job_recovery_available(job, *, now=None) -> bool:
    """Return true for a persisted continuation checkpoint or an expired lease."""
    if not isinstance(job, dict):
        return False
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        current = current.replace(tzinfo=timezone.utc)
    if (job.get("status") in {"PROCESSING", "MODEL_UNAVAILABLE"}
            and job.get("stage") in {"CLASSIFYING_AI_WAITING", "MODEL_UNAVAILABLE"}):
        ai_jobs = job.get("ai_jobs")
        if isinstance(ai_jobs, list):
            for item in ai_jobs:
                if not isinstance(item, dict) or item.get("status") not in {
                        "PENDING", "DEFERRED", "MODEL_UNAVAILABLE"}:
                    continue
                retry_at = item.get("retry_at")
                if isinstance(retry_at, str):
                    try:
                        retry_at = datetime.fromisoformat(retry_at.replace("Z", "+00:00"))
                    except ValueError:
                        retry_at = None
                if isinstance(retry_at, datetime):
                    if retry_at.tzinfo is None or retry_at.utcoffset() is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    if retry_at.astimezone(timezone.utc) > current.astimezone(timezone.utc):
                        continue
                return True
        if job.get("stage") in {"CLASSIFYING_AI_WAITING", "MODEL_UNAVAILABLE"}:
            return False
    if job.get("status") != "PROCESSING":
        return False
    if job.get("stage") in {
            COLLECTION_ANALYSIS_CONTINUATION_STAGE,
            COLLECTION_ANALYSIS_BATCH_CONTINUATION_STAGE,
            COLLECTION_AI_CONTINUATION_STAGE}:
        return True
    updated = job.get("updated_at")
    if isinstance(updated, str):
        try:
            updated = datetime.fromisoformat(updated.replace("Z", "+00:00"))
        except ValueError:
            updated = None
    if isinstance(updated, datetime):
        if updated.tzinfo is None or updated.utcoffset() is None:
            updated = updated.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc) - updated.astimezone(timezone.utc) >= timedelta(
            seconds=COLLECTION_PROCESSING_LEASE_SECONDS,
        )
    # Older rows may not have an update timestamp. They cannot hold a live lease.
    return True
