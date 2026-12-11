"""Shared contracts for approved source-specific network gateways."""

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.sources.catalog import (
    BING_SOURCE_ID,
    GOOGLE_SOURCE_ID,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
)
from app.workers.guarded_attempt import GuardedAttemptRunner


class GatewayError(Exception):
    """Stable error code without upstream URL, response body or credential."""

    def __init__(self, code: str, *, diagnostic=None):
        self.code = code
        self.diagnostic = diagnostic
        super().__init__(code)


def _matches_bounded_google_local_policy(
    policy, builder, *, allow_extended_job_lifetime: bool = False,
) -> bool:
    """Accept only the reviewed Google policy shape with bounded quota values."""
    try:
        from dataclasses import replace

        if (GOOGLE_SOURCE_ID in policy.enabled_sources
                and "google_bigquery" in policy.pools):
            expected = builder(
                bigquery_daily_fetches=policy.pools["google_bigquery"].daily_requests,
                bigquery_monthly_fetches=policy.pools["google_bigquery"].monthly_requests,
                rss_daily_requests=policy.pools["google_rss"].daily_requests,
                rss_monthly_requests=policy.pools["google_rss"].monthly_requests,
                fetch_starts_per_hour=policy.max_starts_per_window,
            )
            if ((os.environ.get("VERCEL") == "1" or allow_extended_job_lifetime)
                    and policy.max_job_seconds == 600):
                expected = replace(expected, max_job_seconds=600)
            return policy == expected

        bing_enabled = BING_SOURCE_ID in policy.enabled_sources
        google_allocation = (policy.pools.get("serpapi_google")
                             if bing_enabled else policy.pools["serpapi"])
        bing_allocation = policy.pools.get("serpapi_bing") if bing_enabled else None
        expected = builder(
            serpapi_daily_budget=google_allocation.daily_requests,
            serpapi_monthly_budget=google_allocation.monthly_requests,
            rss_daily_budget=policy.pools["google_rss"].daily_requests,
            rss_monthly_budget=policy.pools["google_rss"].monthly_requests,
            fetch_starts_per_hour=policy.max_starts_per_window,
            bing_enabled=bing_enabled,
            bing_daily_budget=(bing_allocation.daily_requests if bing_allocation else 3),
            youtube_enabled=YOUTUBE_SOURCE_ID in policy.enabled_sources,
        )
        if ((os.environ.get("VERCEL") == "1" or allow_extended_job_lifetime)
                and policy.max_job_seconds == 600):
            expected = replace(expected, max_job_seconds=600)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    return policy == expected


def checked_source_approval(approvals, source_id, plan_fingerprint, clock, *, runner=None):
    """Validate a current server-owned source approval without leaking provider detail."""
    try:
        approval = approvals.current(source_id)
        now = clock()
        valid = (isinstance(approval, SourceApproval) and approval.source_id == source_id
                 and approval.plan_fingerprint == plan_fingerprint
                 and isinstance(now, datetime) and now.tzinfo is not None and now.utcoffset() is not None
                 and isinstance(approval.expires_at, datetime) and approval.expires_at.tzinfo is not None
                 and approval.expires_at.utcoffset() is not None and approval.expires_at > now
                 and isinstance(approval.policy_version, str) and bool(approval.policy_version.strip())
                 and isinstance(approval.approval_id, str) and bool(approval.approval_id.strip())
                 and all(value is True for value in (approval.source_enabled, approval.global_enabled,
                     approval.usage_approved, approval.retention_approved, approval.quota_approved,
                     approval.cost_approved, approval.security_approved,
                     approval.egress_controls_verified, approval.telemetry_controls_verified)))
        if valid and approval.scope == "PRODUCTION":
            valid = approval.distributed_controls_verified is True
        elif valid and approval.scope == "LOCAL_SMOKE":
            from dataclasses import replace

            from app.local_smoke_policy import local_smoke_policy
            from app.storage.local_smoke_store import LocalSmokeStore
            from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore
            from app.storage.local_volatile_checkpoints import LocalVolatileCheckpoints
            local_store = runner.admission.store if isinstance(runner, GuardedAttemptRunner) else None
            backing_store = local_store.store if type(local_store) is LocalSmokeStore else None
            if type(backing_store) is LocalVolatileCheckpoints:
                backing_store = backing_store.store
            valid = (not os.environ.get("VERCEL")
                     and approval.local_controls_verified is True
                     and isinstance(runner, GuardedAttemptRunner)
                     and type(runner.admission.store) is LocalSmokeStore
                     and type(backing_store) is LocalSQLiteAtomicStateStore
                     and backing_store.data_mode == "LIVE"
                     and runner.admission.policy == replace(local_smoke_policy(), enabled=True))
        elif valid and approval.scope == "LOCAL_NORMAL":
            from app.normal_wikimedia_live_policy import (
                POLICY_VERSION,
                normal_wikimedia_live_policy,
            )
            from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore
            store = runner.admission.store if isinstance(runner, GuardedAttemptRunner) else None
            valid = (not os.environ.get("VERCEL")
                     and source_id == WIKIMEDIA_SOURCE_ID
                     and approval.policy_version == POLICY_VERSION
                     and approval.local_controls_verified is True
                     and isinstance(runner, GuardedAttemptRunner)
                     and type(store) is LocalSQLiteAtomicStateStore
                     and store.data_mode == "LIVE"
                     and runner.admission.policy == normal_wikimedia_live_policy())
        elif valid and approval.scope == "LOCAL_NORMAL_GOOGLE":
            from app.normal_wikimedia_live_policy import (
                GOOGLE_POLICY_VERSION,
                normal_google_live_policy,
            )
            store = runner.admission.store if isinstance(runner, GuardedAttemptRunner) else None
            from app.storage.file_atomic_state import FileAtomicStateStore
            if type(store) is FileAtomicStateStore:
                allow_extended_job_lifetime = False
            else:
                from app.storage.postgres_atomic_state import PostgresAtomicStateStore
                allow_extended_job_lifetime = type(store) is PostgresAtomicStateStore
            valid = (not os.environ.get("VERCEL")
                    and source_id in {GOOGLE_SOURCE_ID, BING_SOURCE_ID,
                                      WIKIMEDIA_SOURCE_ID, YOUTUBE_SOURCE_ID}
                     and approval.policy_version == GOOGLE_POLICY_VERSION
                     and approval.local_controls_verified is True
                     and isinstance(runner, GuardedAttemptRunner)
                     and _is_approved_normal_google_state_store(store)
                     and _matches_bounded_google_local_policy(
                         runner.admission.policy, normal_google_live_policy,
                         allow_extended_job_lifetime=allow_extended_job_lifetime,
                     )
                     and source_id in runner.admission.policy.enabled_sources)
        elif valid and approval.scope == "VERCEL_SHARED_LIVE_WIKIMEDIA":
            from app.normal_wikimedia_live_policy import (
                GOOGLE_POLICY_VERSION,
                normal_google_live_policy,
            )
            store = runner.admission.store if isinstance(runner, GuardedAttemptRunner) else None
            valid = (os.environ.get("VERCEL") == "1"
                     and source_id == WIKIMEDIA_SOURCE_ID
                     and approval.policy_version == GOOGLE_POLICY_VERSION
                     and approval.local_controls_verified is False
                     and isinstance(runner, GuardedAttemptRunner)
                     and _is_approved_vercel_shared_state_store(store)
                     and _matches_bounded_google_local_policy(
                         runner.admission.policy, normal_google_live_policy,
                         allow_extended_job_lifetime=True,
                     )
                     and source_id in runner.admission.policy.enabled_sources)
        elif valid and approval.scope == "VERCEL_SHARED_LIVE":
            from app.normal_wikimedia_live_policy import (
                GOOGLE_POLICY_VERSION,
                normal_google_live_policy,
            )
            store = runner.admission.store if isinstance(runner, GuardedAttemptRunner) else None
            valid = (os.environ.get("VERCEL") == "1"
                     and source_id in {GOOGLE_SOURCE_ID, BING_SOURCE_ID,
                                       WIKIMEDIA_SOURCE_ID, YOUTUBE_SOURCE_ID}
                     and approval.policy_version == GOOGLE_POLICY_VERSION
                     and approval.local_controls_verified is False
                     and isinstance(runner, GuardedAttemptRunner)
                     and _is_approved_vercel_shared_state_store(store)
                     and _matches_bounded_google_local_policy(
                         runner.admission.policy, normal_google_live_policy,
                         allow_extended_job_lifetime=True,
                     )
                     and source_id in runner.admission.policy.enabled_sources)
        else:
            valid = False
    except Exception:
        valid = False
    if not valid:
        raise GatewayError("SOURCE_NOT_APPROVED")
    return approval


def _is_approved_normal_google_state_store(store):
    """Allow the local policy on private files, SQLite, PostgreSQL, or pinned Firestore."""
    from app.storage.file_atomic_state import FileAtomicStateStore

    if type(store) is FileAtomicStateStore:
        return store.data_mode == "LIVE"
    from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore

    if type(store) is LocalSQLiteAtomicStateStore:
        return store.data_mode == "LIVE"
    try:
        from app.storage.postgres_atomic_state import PostgresAtomicStateStore

        if type(store) is PostgresAtomicStateStore:
            return isinstance(store._schema, str) and bool(store._schema)
    except Exception:
        return False
    try:
        from app.orchestration.firestore_shared_live_composition import (
            PRODUCTION_FIRESTORE_PROJECT_ID,
            _client_project_id,
        )
        from app.storage.firestore_atomic_state import FirestoreAtomicStateStore

        return (type(store) is FirestoreAtomicStateStore
                and _client_project_id(store._client) == PRODUCTION_FIRESTORE_PROJECT_ID)
    except Exception:
        return False


def _is_approved_vercel_shared_state_store(store):
    """Permit the explicitly selected shared database runtime and legacy emulator."""
    try:
        from app.storage.postgres_atomic_state import PostgresAtomicStateStore

        if type(store) is PostgresAtomicStateStore:
            return (
                os.environ.get("VERCEL") == "1"
                and getattr(store, "vercel_runtime_enabled", False) is True
                and isinstance(store._schema, str)
                and bool(store._schema)
            )
    except Exception:
        return False
    try:
        from app.orchestration.firestore_shared_live_composition import (
            PRODUCTION_FIRESTORE_PROJECT_ID,
            _client_project_id,
        )
        from app.storage.firestore_atomic_state import FirestoreAtomicStateStore
        from app.storage.firestore_emulator import SYNTHETIC_PROJECT_ID

        return (type(store) is FirestoreAtomicStateStore
                and _client_project_id(store._client) in {
                    PRODUCTION_FIRESTORE_PROJECT_ID, SYNTHETIC_PROJECT_ID,
                })
    except Exception:
        return False


@dataclass(frozen=True)
class SourceApproval:
    source_id: str
    plan_fingerprint: str
    expires_at: datetime
    policy_version: str
    approval_id: str = ""
    source_enabled: bool = False
    global_enabled: bool = False
    usage_approved: bool = False
    retention_approved: bool = False
    quota_approved: bool = False
    cost_approved: bool = False
    security_approved: bool = False
    distributed_controls_verified: bool = False
    egress_controls_verified: bool = False
    telemetry_controls_verified: bool = False
    scope: str = "PRODUCTION"
    local_controls_verified: bool = False


class ApprovalProvider(Protocol):
    def current(self, source_id: str) -> SourceApproval | None: ...


@dataclass(frozen=True)
class GatewayPage:
    source_id: str
    data_mode: str
    page: object = field(repr=False)
    request_started_at: datetime | None = None
