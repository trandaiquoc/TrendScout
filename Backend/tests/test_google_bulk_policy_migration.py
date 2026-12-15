"""Focused safety checks for the BigQuery bulk admission cutover."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from app.jobs.public_admission import AdmissionDenied, PublicAdmission
from app.normal_wikimedia_live_policy import (
    GOOGLE_STATE_KEY,
    legacy_google_serp_policy,
    normal_google_live_policy,
)
from app.sources.catalog import BING_SOURCE_ID

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


class _MemoryStore:
    def __init__(self):
        self.state = {}

    def transact(self, _key, operation):
        replacement, result = operation(deepcopy(self.state))
        self.state = deepcopy(replacement)
        return deepcopy(result)


def _policies():
    previous = replace(
        legacy_google_serp_policy(bing_enabled=True, youtube_enabled=True),
        max_job_seconds=600,
    )
    current = replace(normal_google_live_policy(), max_job_seconds=600)
    return previous, current


def test_cutover_preserves_history_and_requires_new_pool_evidence():
    store = _MemoryStore()
    previous, current = _policies()
    old_admission = PublicAdmission(
        store, previous, state_key=GOOGLE_STATE_KEY, require_quota_evidence=True,
    )
    old_admission.initialize_operational_state(now=NOW)
    store.state["quota"]["serpapi:month:2026-12"] = {"requests": 7, "cost": 7}
    store.state["jobs"]["completed-job"] = {
        "state": "COMPLETED", "expires_at": "2026-12-05T00:00:00+00:00",
    }
    old_quota = deepcopy(store.state["quota"])
    new_admission = PublicAdmission(
        store, current, state_key=GOOGLE_STATE_KEY, require_quota_evidence=True,
    )

    audit = new_admission.migrate_legacy_google_bulk_cutover(
        previous, authorization_note="GOAL_AUTHORIZED_GOOGLE_BULK_CUTOVER_V1",
        now=NOW,
    )

    assert audit["historical_quota_preserved"] is True
    assert store.state["quota"] == old_quota
    assert store.state["jobs"]["completed-job"]["state"] == "COMPLETED"
    new_admission.initialize_operational_state(now=NOW)
    assert new_admission.quota_unknown_pools(
        source_ids=[next(source for source in current.enabled_sources
                         if source.startswith("google_"))],
        now=NOW,
    ) == ("google_bigquery",)

    new_admission.record_quota_window_evidence(
        "google_bigquery", "daily", requests=0, cost=0,
        evidence_source="trendscout_guarded_ledger_v1", now=NOW,
    )
    new_admission.record_quota_window_evidence(
        "google_bigquery", "monthly", requests=0, cost=0,
        evidence_source="trendscout_guarded_ledger_v1", now=NOW,
    )
    assert new_admission.quota_unknown_pools(
        source_ids=[next(source for source in current.enabled_sources
                         if source.startswith("google_"))],
        now=NOW,
    ) == ()


def test_cutover_initializes_missing_legacy_audit_metadata_without_losing_state():
    store = _MemoryStore()
    previous, current = _policies()
    old_admission = PublicAdmission(store, previous, state_key=GOOGLE_STATE_KEY)
    old_admission.initialize_operational_state(now=NOW)
    store.state["quota"]["serpapi:month:2026-12"] = {"requests": 7, "cost": 7}
    store.state["jobs"]["completed-job"] = {
        "state": "COMPLETED", "expires_at": "2026-12-05T00:00:00+00:00",
    }
    store.state.pop("policy_migration_audit", None)
    store.state.pop("quota_verification", None)
    old_quota = deepcopy(store.state["quota"])
    new_admission = PublicAdmission(store, current, state_key=GOOGLE_STATE_KEY)

    result = new_admission.migrate_legacy_google_bulk_cutover(
        previous, authorization_note="GOAL_AUTHORIZED_GOOGLE_BULK_CUTOVER_V1",
        now=NOW,
    )

    assert result["historical_quota_preserved"] is True
    assert store.state["quota"] == old_quota
    assert store.state["jobs"]["completed-job"]["state"] == "COMPLETED"
    assert store.state["policy_migration_audit"] == [result]
    assert store.state["quota_verification"]["google_bigquery"] == {
        "daily": {"window": "google_bigquery:day:2026-12-06", "status": "UNKNOWN"},
        "monthly": {"window": "google_bigquery:month:2026-12", "status": "UNKNOWN"},
    }


def test_rss_internal_quota_uses_exact_preserved_ledger_after_cutover():
    store = _MemoryStore()
    previous, current = _policies()
    old_admission = PublicAdmission(
        store, previous, state_key=GOOGLE_STATE_KEY, require_quota_evidence=True,
    )
    old_admission.initialize_operational_state(now=NOW)
    store.state["quota"]["google_rss:day:2026-12-06"] = {
        "requests": 1, "cost": 1,
    }
    store.state["quota"]["google_rss:month:2026-12"] = {
        "requests": 4, "cost": 4,
    }
    new_admission = PublicAdmission(
        store, current, state_key=GOOGLE_STATE_KEY, require_quota_evidence=True,
    )

    new_admission.migrate_legacy_google_bulk_cutover(
        previous, authorization_note="GOAL_AUTHORIZED_GOOGLE_BULK_CUTOVER_V1",
        now=NOW,
    )
    new_admission.initialize_operational_state(now=NOW)
    quota = new_admission.quota_runtime_snapshot(
        ["google_rss"], now=NOW,
    )["pools"]["google_rss"]

    assert quota["daily"]["status"] == "VERIFIED"
    assert quota["daily"]["used"] == 1
    assert quota["monthly"]["status"] == "VERIFIED"
    assert quota["monthly"]["used"] == 4


def test_rss_internal_quota_fresh_ledger_records_exact_zero_usage():
    store = _MemoryStore()
    _previous, current = _policies()
    admission = PublicAdmission(
        store, current, state_key=GOOGLE_STATE_KEY, require_quota_evidence=True,
    )

    admission.initialize_operational_state(now=NOW)
    quota = admission.quota_runtime_snapshot(["google_rss"], now=NOW)["pools"]["google_rss"]

    assert quota["daily"]["status"] == "VERIFIED"
    assert quota["daily"]["used"] == 0
    assert quota["monthly"]["status"] == "VERIFIED"
    assert quota["monthly"]["used"] == 0


def test_cutover_refuses_active_jobs_and_unrecognized_policy():
    store = _MemoryStore()
    previous, current = _policies()
    old_admission = PublicAdmission(store, previous, state_key=GOOGLE_STATE_KEY)
    old_admission.initialize_operational_state(now=NOW)
    store.state["jobs"]["active-job"] = {
        "state": "RUNNING", "expires_at": "2026-12-07T00:00:00+00:00",
    }
    new_admission = PublicAdmission(store, current, state_key=GOOGLE_STATE_KEY)

    with pytest.raises(AdmissionDenied, match="POLICY_MIGRATION_BUSY"):
        new_admission.migrate_legacy_google_bulk_cutover(
            previous, authorization_note="GOAL_AUTHORIZED_GOOGLE_BULK_CUTOVER_V1",
            now=NOW,
        )
    store.state["jobs"]["active-job"]["state"] = "COMPLETED"
    store.state["policy_digest"] = "0" * 64
    with pytest.raises(AdmissionDenied, match="POLICY_MISMATCH"):
        new_admission.migrate_legacy_google_bulk_cutover(
            previous, authorization_note="GOAL_AUTHORIZED_GOOGLE_BULK_CUTOVER_V1",
            now=NOW,
        )


def test_expired_retired_source_job_becomes_terminal_without_replay():
    _previous, current = _policies()
    admission = PublicAdmission(_MemoryStore(), current, state_key=GOOGLE_STATE_KEY)
    job = {
        "state": "QUEUED", "expires_at": "2026-12-04T00:00:00+00:00",
        "attempts": 0, "continuation_available": False,
        "request_metadata": {"sources": [BING_SOURCE_ID]},
    }

    assert admission._repair_job_lifecycle(job, NOW) is True
    assert job["state"] == "EXPIRED"
    assert job["terminal_reason"] == "SOURCE_RETIRED_BY_BULK_CUTOVER"
    assert job["request_metadata"]["sources"] == [BING_SOURCE_ID]


def test_bulk_budget_migration_increases_only_guarded_attempt_ceiling():
    store = _MemoryStore()
    previous = replace(
        normal_google_live_policy(bigquery_daily_fetches=2,
                                  bigquery_monthly_fetches=60),
        max_job_seconds=600,
    )
    current = replace(normal_google_live_policy(), max_job_seconds=600)
    old_admission = PublicAdmission(store, previous, state_key=GOOGLE_STATE_KEY)
    old_admission.initialize_operational_state(now=NOW)
    store.state["quota"]["google_bigquery:day:2026-12-06"] = {
        "requests": 2, "cost": 2,
    }
    new_admission = PublicAdmission(store, current, state_key=GOOGLE_STATE_KEY)

    result = new_admission.migrate_bounded_quota_policy(
        previous,
        authorization_note="GOAL_AUTHORIZED_BULK_ATTEMPT_BUDGET_V1",
        now=NOW,
        allow_google_bulk_budget_increase=True,
    )

    assert result["changed_pools"] == ["google_bigquery"]
    assert store.state["quota"]["google_bigquery:day:2026-12-06"] == {
        "requests": 2, "cost": 2,
    }
