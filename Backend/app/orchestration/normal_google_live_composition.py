"""Google/Wikimedia LIVE composition for legacy SQLite, Vercel, or local files."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.discovery.contracts import ProcessingGrant
from app.google_live_settings import GoogleLiveSettings
from app.jobs.distributed_worker import DistributedFetchWorker
from app.jobs.public_admission import (
    AdmissionDenied,
    PublicAdmission,
)
from app.jobs.shared_cache import CacheGrant, CacheScope, SharedCache
from app.jobs.source_checkpoints import CheckpointGrant
from app.normal_wikimedia_live_policy import (
    GOOGLE_POLICY_VERSION,
    GOOGLE_STATE_KEY,
    legacy_google_serp_policy,
    normal_google_live_policy,
)
from app.orchestration.distributed_public_fetch import DistributedPublicFetch
from app.sources.catalog import (
    GOOGLE_SOURCE_ID,
    LEGACY_GOOGLE_SERP_SOURCE_ID,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
)
from app.sources.gateway_contracts import SourceApproval
from app.sources.google_trends.bigquery import (
    BigQueryError,
    BigQueryPublicTrendsAdapter,
)
from app.sources.google_trends.bulk_handler import GoogleTrendsBulkHandler
from app.sources.google_trends.rss_gateway import GoogleTrendsRSSGateway
from app.sources.query_plan import DEFAULT_QUERY_PLAN
from app.sources.refresh_eligibility import (
    GOOGLE_REFRESH_STATE_KEY,
    MIN_SOURCE_SPACING,
    SCHEDULE_SLOTS,
    SCHEDULE_TIMEZONE,
    SLOT_GRACE,
    schedule_metadata_for_sources,
)
from app.sources.wikimedia.live_gateway import WikimediaTopPageGateway
from app.sources.youtube.retention import (
    purge_expired_youtube_cache,
    purge_expired_youtube_checkpoints,
)
from app.storage.local_file_security import secure_private_directory
from app.workers.d5_source_handlers import D5SourceHandlers
from app.workers.guarded_attempt import GuardedAttemptRunner

_MAX_CACHE_RETENTION_SECONDS = 7 * 24 * 60 * 60


def _matches_postgres_previous_policy(store, candidate, policy_digest):
    """Match only constructible predecessors for the active owner authorization."""
    return PublicAdmission(
        store, candidate, state_key=GOOGLE_STATE_KEY,
        require_quota_evidence=True,
    ).policy_digest == policy_digest


class _GoogleRuntimeApproval:
    """Short-lived source approval for local LIVE or pinned Vercel Shared LIVE."""
    def __init__(self, source_id, *, enabled, clock, scope="LOCAL_NORMAL_GOOGLE",
                 local_controls_verified=True):
        self.source_id, self.enabled, self.clock = source_id, enabled, clock
        self.scope = scope
        self.local_controls_verified = local_controls_verified
        self._current = None

    def current(self, source_id):
        if source_id != self.source_id or self.enabled is not True:
            return None
        now = self.clock()
        if self._current is not None and self._current.expires_at > now:
            return self._current
        self._current = SourceApproval(
            source_id=source_id,
            plan_fingerprint=DEFAULT_QUERY_PLAN.fingerprint,
            expires_at=now + timedelta(minutes=5),
            policy_version=GOOGLE_POLICY_VERSION,
            approval_id=f"{GOOGLE_POLICY_VERSION}:{source_id}",
            source_enabled=True,
            global_enabled=True,
            usage_approved=True,
            retention_approved=True,
            quota_approved=True,
            cost_approved=True,
            security_approved=True,
            egress_controls_verified=True,
            telemetry_controls_verified=True,
            scope=self.scope,
            local_controls_verified=self.local_controls_verified,
        )
        return self._current


# Keep the local-only name available to existing tests and callers; local
# approval defaults are unchanged, while Vercel explicitly supplies its scope.
_GoogleLocalApproval = _GoogleRuntimeApproval


def _should_run_startup_retention_cleanup(
    *, preserve_expired_data: bool, uses_firestore: bool,
    capability_metadata_request: bool,
) -> bool:
    """Keep maintenance out of capability reads so they remain read-only and bounded."""
    return not preserve_expired_data and not uses_firestore and not capability_metadata_request


def _prepare_postgres_runtime(environment, schema, *, capability_metadata_request):
    """Validate runtime state without writing source metadata for a capability GET."""
    from app.storage.postgres_runtime import (
        initialize_postgres_runtime_defaults,
        verify_postgres_runtime,
    )

    if capability_metadata_request:
        verify_postgres_runtime(environment, schema=schema)
    else:
        initialize_postgres_runtime_defaults(environment, schema=schema)


@asynccontextmanager
async def normal_google_live_composition(*, user_agent,
                                         utcnow=lambda: datetime.now(timezone.utc),
                                         state_directory=None,
                                         file_state_directory=None,
                                         google_settings: GoogleLiveSettings | None = None,
                                         credential_provider=None,
                                         collection_store=None,
                                         force_refresh_trends: bool = False,
                                         allow_initial_google_acceptance: bool = False,
                                         preserve_expired_data: bool = False,
                                         shared_firestore_client=None,
                                         vercel_shared_live: bool = False,
                                         capability_metadata_request: bool = False,
                                         vercel_postgres_runtime: bool = False,
                                         postgres_environment=None,
                                         postgres_schema="trendscout"):
    """Compose the local or explicitly injected Vercel worker without startup fetches."""
    config = google_settings or GoogleLiveSettings.from_environment()
    vercel_environment = os.environ.get("VERCEL")
    if (not isinstance(config, GoogleLiveSettings)
            or not isinstance(user_agent, str) or not user_agent.strip()
            or not callable(utcnow) or type(force_refresh_trends) is not bool
            or type(allow_initial_google_acceptance) is not bool
            or type(preserve_expired_data) is not bool
            or type(vercel_shared_live) is not bool
            or type(vercel_postgres_runtime) is not bool
            or type(capability_metadata_request) is not bool
            or (capability_metadata_request
                and not (vercel_shared_live or vercel_postgres_runtime
                         or postgres_environment is not None and not vercel_environment))
            or (postgres_environment is not None and not isinstance(postgres_environment, dict))
            or (file_state_directory is not None
                and (not isinstance(file_state_directory, (str, os.PathLike))
                     or state_directory is not None or shared_firestore_client is not None
                     or postgres_environment is not None or vercel_shared_live
                     or vercel_postgres_runtime or vercel_environment is not None))
            or not isinstance(postgres_schema, str)):
        raise ValueError("explicit Google LIVE runtime and valid configuration required")
    uses_postgres = postgres_environment is not None
    if uses_postgres and shared_firestore_client is not None:
        raise ValueError("PostgreSQL state cannot be combined with the Firestore runtime")
    if vercel_postgres_runtime and (
        not uses_postgres or shared_firestore_client is not None
        or vercel_environment != "1"
    ):
        raise ValueError("Vercel PostgreSQL LIVE requires its explicit PostgreSQL runtime")
    if ((vercel_environment is not None and
         (vercel_environment != "1" or not (vercel_shared_live or vercel_postgres_runtime)))
            or (vercel_shared_live and
                (vercel_environment != "1"
                 or shared_firestore_client is None and not vercel_postgres_runtime
                 ))):
        raise ValueError("Vercel Shared LIVE requires its request-scoped Firestore runtime")
    if credential_provider is None:
        from app.local_credentials import LocalCredentialProvider
        credential_provider = LocalCredentialProvider()
    if collection_store is None and uses_postgres:
        from app.collections.postgres_store import PostgresCollectionStore
        collection_store = PostgresCollectionStore(
            postgres_environment, schema=postgres_schema, data_mode_scope="LIVE"
        )
    elif collection_store is None and not vercel_shared_live and file_state_directory is None:
        from app.collections.store import CollectionStore
        collection_store = CollectionStore.local()

    uses_firestore = shared_firestore_client is not None
    uses_file_state = file_state_directory is not None
    retention_store = None
    if uses_firestore:
        from app.orchestration.firestore_shared_live_composition import _client_project_id
        from app.storage.firestore_atomic_state import FirestoreAtomicStateStore
        from app.storage.firestore_snapshot_blobs import (
            _WARM_COLLECTION_SNAPSHOT_READ_CACHE,
            FirestoreSnapshotBlobs,
        )

        _client_project_id(shared_firestore_client)
        store = FirestoreAtomicStateStore(shared_firestore_client)
        snapshot_blobs = FirestoreSnapshotBlobs(
            shared_firestore_client,
            read_cache=_WARM_COLLECTION_SNAPSHOT_READ_CACHE,
        )
    elif uses_postgres:
        from app.storage.postgres_atomic_state import PostgresAtomicStateStore
        from app.storage.postgres_payloads import PostgresSourcePayloads
        from app.storage.postgres_retention import PostgresRetentionStore

        _prepare_postgres_runtime(
            postgres_environment, postgres_schema,
            capability_metadata_request=capability_metadata_request,
        )
        store = PostgresAtomicStateStore(postgres_environment, schema=postgres_schema)
        store.vercel_runtime_enabled = vercel_postgres_runtime
        snapshot_blobs = PostgresSourcePayloads(
            postgres_environment, schema=postgres_schema,
            preserve_expired=preserve_expired_data,
        )
        retention_store = PostgresRetentionStore(
            postgres_environment, schema=postgres_schema,
            preserve_expired=preserve_expired_data,
        )
    else:
        if uses_file_state:
            from app.storage.file_atomic_state import FileAtomicStateStore
            from app.storage.file_snapshot_blobs import FileSnapshotBlobs

            store = FileAtomicStateStore.for_local_live(file_state_directory)
            snapshot_blobs = FileSnapshotBlobs(
                store, preserve_expired=preserve_expired_data,
            )
        else:
            from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore
            from app.storage.local_sqlite_snapshot_blobs import LocalSQLiteSnapshotBlobs

            directory = Path(state_directory) if state_directory is not None else (
                Path.home() / ".local" / "state" / "trendscout" / GOOGLE_STATE_KEY
            )
            secure_private_directory(directory)
            store = LocalSQLiteAtomicStateStore.for_local_live(directory / "state.sqlite")
            snapshot_blobs = LocalSQLiteSnapshotBlobs(
                store, preserve_expired=preserve_expired_data
            )
        if not preserve_expired_data:
            snapshot_blobs.purge_expired(now=utcnow())
    policy = normal_google_live_policy(fetch_starts_per_hour=config.fetch_starts_per_hour)
    if uses_postgres:
        # Four bounded source slices may need several continuations on Vercel.
        # Keep the local policy/digest stable while giving deployed jobs room.
        policy = replace(policy, max_job_seconds=600)
    admission = PublicAdmission(
        store, policy, state_key=GOOGLE_STATE_KEY,
        require_quota_evidence=uses_postgres,
        enforce_quota_limits=(vercel_shared_live or vercel_postgres_runtime),
    )
    capability_state_snapshot = None
    if uses_postgres:
        # Fetch requests initialize the admission shape. Capability GETs only
        # read the same durable state and still fail closed on invalid ledgers.
        if capability_metadata_request:
            schedule_keys = (GOOGLE_REFRESH_STATE_KEY,)
            capability_state_snapshot = store.read_many(
                [GOOGLE_STATE_KEY, *schedule_keys]
            )
            existing_state = capability_state_snapshot[GOOGLE_STATE_KEY]
        else:
            try:
                admission.initialize_operational_state(now=utcnow())
            except AdmissionDenied:
                # Malformed or mismatched operational state remains unchanged and
                # will be reported by the fail-closed readiness check below.
                pass
            existing_state = store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
    elif uses_firestore:
        existing_state = (
            {} if capability_metadata_request
            or vercel_shared_live
            else store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
        )
    else:
        existing_state = store.transact(GOOGLE_STATE_KEY, lambda state: (state, state))

    def rebind_unobserved_state():
        try:
            result = admission.migrate_unobserved_policy_state(
                authorization_note="GOAL_AUTHORIZED_UNKNOWN_QUOTA_REBIND_V1",
                now=utcnow(),
            )
        except AdmissionDenied:
            return False
        if result.get("migrated") is not True:
            return False
        admission.initialize_operational_state(now=utcnow())
        return True

    if (uses_postgres and existing_state
            and existing_state.get("policy_digest") != admission.policy_digest):
        # Reconcile only known predecessor policies, preserving quota and job state.
        previous_candidates = [
            replace(normal_google_live_policy(
                bigquery_daily_fetches=2,
                bigquery_monthly_fetches=60,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
            ), max_job_seconds=600),
            replace(legacy_google_serp_policy(
                serpapi_daily_budget=config.serpapi_daily_budget,
                serpapi_monthly_budget=config.serpapi_monthly_budget,
                rss_daily_budget=config.rss_daily_budget,
                rss_monthly_budget=config.rss_monthly_budget,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
                bing_enabled=True,
                bing_daily_budget=config.bing_daily_budget,
                youtube_enabled=True,
            ), max_job_seconds=600),
            legacy_google_serp_policy(
                serpapi_daily_budget=config.serpapi_daily_budget,
                serpapi_monthly_budget=config.serpapi_monthly_budget,
                rss_daily_budget=config.rss_daily_budget,
                rss_monthly_budget=config.rss_monthly_budget,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
                bing_enabled=True,
                bing_daily_budget=config.bing_daily_budget,
                youtube_enabled=False,
            ),
            legacy_google_serp_policy(
                serpapi_daily_budget=config.serpapi_daily_budget,
                serpapi_monthly_budget=config.serpapi_monthly_budget,
                rss_daily_budget=config.rss_daily_budget,
                rss_monthly_budget=config.rss_monthly_budget,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
                bing_enabled=True,
                bing_daily_budget=config.bing_daily_budget,
                youtube_enabled=True,
            ),
            legacy_google_serp_policy(
                serpapi_daily_budget=config.serpapi_daily_budget,
                serpapi_monthly_budget=config.serpapi_monthly_budget,
                rss_daily_budget=config.rss_daily_budget,
                rss_monthly_budget=config.rss_monthly_budget,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
                bing_enabled=False,
                bing_daily_budget=config.bing_daily_budget,
                youtube_enabled=True,
            ),
            legacy_google_serp_policy(
                serpapi_daily_budget=config.serpapi_daily_budget,
                serpapi_monthly_budget=config.serpapi_monthly_budget,
                rss_daily_budget=config.rss_daily_budget,
                rss_monthly_budget=config.rss_monthly_budget,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
                bing_enabled=False,
                bing_daily_budget=config.bing_daily_budget,
                youtube_enabled=False,
            ),
        ]
        previous_lifetime_policy = next((candidate for candidate in previous_candidates
            if _matches_postgres_previous_policy(
                store, candidate, existing_state.get("policy_digest"),
            )), None)
        legacy_policy = legacy_google_serp_policy(
            serpapi_daily_budget=10, serpapi_monthly_budget=10,
            rss_daily_budget=1, rss_monthly_budget=1,
            fetch_starts_per_hour=2, bing_enabled=False,
            bing_daily_budget=config.bing_daily_budget, youtube_enabled=False,
        )
        legacy_digest = PublicAdmission(
            store, legacy_policy, state_key=GOOGLE_STATE_KEY,
            require_quota_evidence=True,
        ).policy_digest

        if previous_lifetime_policy is not None:
            try:
                if LEGACY_GOOGLE_SERP_SOURCE_ID in previous_lifetime_policy.enabled_sources:
                    admission.migrate_legacy_google_bulk_cutover(
                        previous_lifetime_policy,
                        authorization_note="GOAL_AUTHORIZED_GOOGLE_BULK_CUTOVER_V1",
                        now=utcnow(),
                    )
                    admission.initialize_operational_state(now=utcnow())
                    # These exact windows account only for TrendScout's guarded
                    # BigQuery attempts; project-wide billing remains external.
                    admission.record_quota_window_evidence(
                        "google_bigquery", "daily", requests=0, cost=0,
                        evidence_source="trendscout_guarded_ledger_v1", now=utcnow(),
                    )
                    migration_time = utcnow()
                    old_quota = existing_state.get("quota", {})
                    for period, window in (
                        ("daily", migration_time.date().isoformat()),
                        ("monthly", migration_time.strftime("%Y-%m")),
                    ):
                        key = (f"wikimedia:day:{window}" if period == "daily"
                               else f"wikimedia:month:{window}")
                        usage = old_quota.get(key, {"requests": 0, "cost": 0})
                        admission.record_quota_window_evidence(
                            "wikimedia", period,
                            requests=usage.get("requests"), cost=usage.get("cost"),
                            evidence_source="trendscout_guarded_ledger_v1",
                            now=migration_time,
                        )
                    admission.record_quota_window_evidence(
                        "google_bigquery", "monthly", requests=0, cost=0,
                        evidence_source="trendscout_guarded_ledger_v1", now=utcnow(),
                    )
                else:
                    admission.migrate_bounded_quota_policy(
                        previous_lifetime_policy,
                        authorization_note="GOAL_AUTHORIZED_POSTGRES_SOURCE_AND_JOB_MIGRATION_V1",
                        now=utcnow(), allow_job_lifetime_increase=True,
                        allow_google_bulk_budget_increase=(
                            "google_bigquery" in previous_lifetime_policy.pools
                            and previous_lifetime_policy.pools["google_bigquery"]
                            != admission.policy.pools.get("google_bigquery")
                        ),
                        allow_historical_pool_retention=(
                            "google_bigquery" in previous_lifetime_policy.pools
                            and previous_lifetime_policy.pools["google_bigquery"]
                            != admission.policy.pools.get("google_bigquery")
                        ),
                        allow_source_retirement=bool(
                            previous_lifetime_policy.enabled_sources
                            - admission.policy.enabled_sources
                        ),
                    )
            except AdmissionDenied as error:
                if error.code != "POLICY_MIGRATION_BUSY":
                    raise
            else:
                existing_state = store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
        elif existing_state.get("policy_digest") == legacy_digest:
            baseline_policy = replace(policy, max_job_seconds=300)
            baseline_admission = PublicAdmission(
                store, baseline_policy, state_key=GOOGLE_STATE_KEY,
                require_quota_evidence=True,
            )
            try:
                baseline_admission.migrate_legacy_google_live_policy(
                    legacy_policy,
                    authorization_note="GOAL_AUTHORIZED_LEGACY_POSTGRES_POLICY_V1",
                    now=utcnow(),
                )
                admission.migrate_bounded_quota_policy(
                    baseline_policy,
                    authorization_note="GOAL_AUTHORIZED_POSTGRES_JOB_LIFETIME_V1",
                    now=utcnow(), allow_job_lifetime_increase=True,
                )
            except AdmissionDenied as error:
                if error.code != "POLICY_MIGRATION_BUSY":
                    raise
            else:
                existing_state = store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
    from app.storage.postgres_runtime import postgres_live_state_block_reason

    postgres_live_block_reason = (
        postgres_live_state_block_reason(
            existing_state, policy_digest=admission.policy_digest,
            required_quota_pools=tuple(policy.pools),
        ) if uses_postgres else None
    )
    # First launch has no quota state to migrate; any populated ledger must
    # still match one of the explicit migration paths below.
    if (uses_firestore and existing_state
            and existing_state.get("policy_digest") != admission.policy_digest
            and not vercel_shared_live):
        raise ValueError(
            "Firestore shared LIVE quota policy differs from stored state; "
            "refusing an implicit shared-state migration"
        )
    if (not uses_firestore and not uses_postgres and existing_state
            and existing_state.get("policy_digest") != admission.policy_digest):
        def make_policy(*, bing_enabled, youtube_enabled, fetch_starts_per_hour=None):
            return legacy_google_serp_policy(
                    serpapi_daily_budget=config.serpapi_daily_budget,
                    serpapi_monthly_budget=config.serpapi_monthly_budget,
                    rss_daily_budget=config.rss_daily_budget,
                    rss_monthly_budget=config.rss_monthly_budget,
                    fetch_starts_per_hour=(config.fetch_starts_per_hour
                                           if fetch_starts_per_hour is None
                                           else fetch_starts_per_hour),
                    bing_enabled=bing_enabled,
                    bing_daily_budget=config.bing_daily_budget,
                    youtube_enabled=youtube_enabled,
            )

        def migration_target(previous_policy, next_policy, note, *, allow_capacity=False):
            if (PublicAdmission._policy_digest(previous_policy)
                    == PublicAdmission._policy_digest(next_policy)):
                return {"migrated": False, "reason": "ALREADY_CURRENT"}
            PublicAdmission(store, next_policy, state_key=GOOGLE_STATE_KEY).migrate_bounded_quota_policy(
                previous_policy,
                authorization_note=note,
                now=utcnow(),
                allow_fetch_capacity_increase=allow_capacity,
                allow_source_retirement=bool(
                    previous_policy.enabled_sources - next_policy.enabled_sources
                ),
            )

        legacy_google_policy = legacy_google_serp_policy(
            serpapi_daily_budget=10,
            serpapi_monthly_budget=10,
            rss_daily_budget=1,
            rss_monthly_budget=1,
            fetch_starts_per_hour=2,
            bing_enabled=False,
            youtube_enabled=False,
        )
        legacy_google_digest = PublicAdmission(
            store, legacy_google_policy, state_key=GOOGLE_STATE_KEY
        ).policy_digest
        if existing_state.get("policy_digest") == legacy_google_digest:
            admission.migrate_legacy_google_live_policy(
                legacy_google_policy,
                authorization_note="OWNER_AUTHORIZED_D6_YOUTUBE_WINDOWS_ACCEPTANCE",
                now=utcnow(),
            )
        else:
            previous_without_youtube = make_policy(
                bing_enabled=True, youtube_enabled=False
            )
            previous_candidates = [
                previous_without_youtube,
                make_policy(bing_enabled=False, youtube_enabled=True),
                make_policy(bing_enabled=True, youtube_enabled=True),
                make_policy(bing_enabled=False, youtube_enabled=False),
                make_policy(
                    bing_enabled=False, youtube_enabled=False, fetch_starts_per_hour=1
                ),
            ]
            previous_policy = next((candidate for candidate in previous_candidates
                if PublicAdmission._policy_digest(candidate)
                == existing_state.get("policy_digest")), None)
            if previous_policy is not None:
                if LEGACY_GOOGLE_SERP_SOURCE_ID in previous_policy.enabled_sources:
                    admission.migrate_legacy_google_bulk_cutover(
                        previous_policy,
                        authorization_note="GOAL_AUTHORIZED_GOOGLE_BULK_CUTOVER_V1",
                        now=utcnow(),
                    )
                    admission.initialize_operational_state(now=utcnow())
                else:
                    migration_target(
                        previous_policy, policy,
                        "GOAL_AUTHORIZED_SOURCE_POLICY_CLEANUP_V1",
                        allow_capacity=(
                            previous_policy.max_starts_per_window
                            < policy.max_starts_per_window
                        ),
                    )
            else:
                if not rebind_unobserved_state():
                    raise ValueError("stored Google LIVE policy does not match a supported local migration")
                existing_state = store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
    runner = GuardedAttemptRunner(admission, clock=utcnow)
    cache = SharedCache(
        store,
        payload_blobs=snapshot_blobs if uses_firestore or uses_postgres or uses_file_state else None,
        max_inline_bytes=500_000 if uses_firestore or uses_postgres or uses_file_state else None,
        monotonic_read_clock=vercel_shared_live or uses_postgres,
    )
    youtube_cache_scope = CacheScope(
        source_id=YOUTUBE_SOURCE_ID,
        provider_id="youtube_data_api_v3",
        query=DEFAULT_QUERY_PLAN.fingerprint,
        plan_fingerprint=DEFAULT_QUERY_PLAN.fingerprint,
        market=DEFAULT_QUERY_PLAN.market,
        language=DEFAULT_QUERY_PLAN.language,
        window=DEFAULT_QUERY_PLAN.time_filter_rule,
        parser_version="source-v1",
        policy_version=GOOGLE_POLICY_VERSION,
    )
    def youtube_cache_grant_at(now):
        return CacheGrant(
            YOUTUBE_SOURCE_ID, GOOGLE_POLICY_VERSION,
            now + timedelta(seconds=_MAX_CACHE_RETENTION_SECONDS),
            max_fresh_seconds=8 * 60 * 60,
            max_stale_seconds=_MAX_CACHE_RETENTION_SECONDS,
            max_retention_seconds=_MAX_CACHE_RETENTION_SECONDS,
            allowed=True,
        )

    def cleanup_runtime_data():
        now = utcnow()
        cache_deleted = purge_expired_youtube_cache(
            cache, youtube_cache_scope, youtube_cache_grant_at(now), now=now
        )
        if uses_firestore or uses_file_state:
            return {
                "cache_entries": int(cache_deleted),
                "expired_blobs": int(snapshot_blobs.purge_expired(now=now)),
            }
        checkpoint_counts = purge_expired_youtube_checkpoints(
            store, snapshot_blobs, now=now, state_key=GOOGLE_STATE_KEY,
            purge_payloads=not uses_postgres,
        )
        if uses_postgres:
            retention_runs = []
            for _ in range(32):
                retention_summary = retention_store.sweep(now=now)
                retention_runs.append(retention_summary)
                if not retention_summary.get("has_more"):
                    break
            retention_summary = dict(retention_runs[-1])
            retention_summary["batch_count"] = len(retention_runs)
            retention_summary["source_evidence_deleted_count"] = sum(
                item.get("source_evidence_deleted_count", 0) for item in retention_runs
            )
            retention_summary["payload_deleted_count"] = sum(
                item.get("payload_deleted_count", 0) for item in retention_runs
            )
            retention_summary["payload_candidate_count"] = sum(
                item.get("payload_candidate_count", 0) for item in retention_runs
            )
            aggregated_counts = {}
            for item in retention_runs:
                for key, value in item.get("dependent_cleanup_counts", {}).items():
                    aggregated_counts[key] = aggregated_counts.get(key, 0) + value
            retention_summary["dependent_cleanup_counts"] = aggregated_counts
            return {
                "cache_entries": int(cache_deleted),
                "expired_blobs": int(retention_summary["payload_deleted_count"]),
                "retention": retention_summary,
                **checkpoint_counts,
            }
        return {"cache_entries": int(cache_deleted), **checkpoint_counts}

    if _should_run_startup_retention_cleanup(
        preserve_expired_data=preserve_expired_data,
        uses_firestore=uses_firestore,
        capability_metadata_request=capability_metadata_request,
    ):
        cleanup_runtime_data()
    resources = []
    try:
        from app.orchestration.normal_wikimedia_live_composition import _PersistentOneSecondPacer

        pace_request = _PersistentOneSecondPacer(store, clock=utcnow)

        def runtime_approval(source_id):
            return _GoogleRuntimeApproval(
                source_id, enabled=True, clock=utcnow,
                scope=("VERCEL_SHARED_LIVE" if vercel_shared_live
                       else "LOCAL_NORMAL_GOOGLE"),
                local_controls_verified=not vercel_shared_live,
            )

        wiki_approval = runtime_approval(WIKIMEDIA_SOURCE_ID)
        wiki = await WikimediaTopPageGateway.controlled_network(
            wiki_approval, runner, user_agent=user_agent, clock=utcnow,
            before_request=pace_request,
            on_rate_limited=pace_request.defer,
        )
        resources.append(wiki)

        def resolve_cache_grant(source_id, now):
            if source_id not in {WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID}:
                return None
            # Freshness and refresh eligibility are separate dimensions. The
            # paid-source slots are enforced by their handlers; do not stretch
            # cache freshness to match the eight-hour refresh spacing.
            return CacheGrant(
                source_id, GOOGLE_POLICY_VERSION,
                now + timedelta(seconds=_MAX_CACHE_RETENTION_SECONDS),
                max_fresh_seconds=(24 * 60 * 60 if source_id == WIKIMEDIA_SOURCE_ID
                                   else 60 * 60),
                max_stale_seconds=_MAX_CACHE_RETENTION_SECONDS,
                max_retention_seconds=_MAX_CACHE_RETENTION_SECONDS,
                allowed=True,
            )

        def resolve_checkpoint(source_id, now):
            if source_id not in {WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID}:
                return None
            return CheckpointGrant(
                source_id, "LIVE", GOOGLE_POLICY_VERSION,
                now + timedelta(seconds=policy.receipt_seconds), policy.receipt_seconds, True,
            )

        def resolve_processing(now):
            processed_sources = policy.enabled_sources
            return tuple(ProcessingGrant(
                source_id, True, False, now + timedelta(minutes=15), GOOGLE_POLICY_VERSION
            ) for source_id in sorted(processed_sources))

        bigquery_adapter = None
        bigquery_error = "BIGQUERY_CREDENTIALS_MISSING"
        try:
            bigquery_environment = {
                name: credential_provider.resolve(name) or ""
                for name in (
                    "GOOGLE_BIGQUERY_PROJECT_ID",
                    "GOOGLE_BIGQUERY_CREDENTIALS_BASE64",
                )
            }
        except Exception:
            bigquery_environment = {}
            bigquery_error = "BIGQUERY_CREDENTIAL_CONFIG_INVALID"
        has_bigquery_credentials = all(
            isinstance(bigquery_environment.get(name), str)
            and bigquery_environment[name].strip()
            for name in (
                "GOOGLE_BIGQUERY_PROJECT_ID",
                "GOOGLE_BIGQUERY_CREDENTIALS_BASE64",
            )
        )
        if has_bigquery_credentials:
            try:
                bigquery_adapter = BigQueryPublicTrendsAdapter.from_environment(
                    bigquery_environment
                )
            except BigQueryError as error:
                bigquery_error = str(error)
            except Exception:
                bigquery_error = "BIGQUERY_CONFIGURATION_INVALID"

        rss_gateway = None
        if not capability_metadata_request:
            rss_gateway = await GoogleTrendsRSSGateway.controlled_network(
                runtime_approval(GOOGLE_SOURCE_ID),
                runner, clock=utcnow,
            )
            resources.append(rss_gateway)
        if bigquery_adapter is None:
            class _UnavailableBigQueryAdapter:
                def __init__(self, error_code):
                    self.error_code = error_code

                def fetch(self):
                    raise BigQueryError(self.error_code)

            bigquery_adapter = _UnavailableBigQueryAdapter(bigquery_error)
        google_handler = GoogleTrendsBulkHandler(
            bigquery_adapter=bigquery_adapter,
            rss_gateway=rss_gateway,
            runner=runner,
            cache=cache,
            resolve_cache_grant=resolve_cache_grant,
            policy_fingerprint=policy.plan_fingerprint,
            utcnow=utcnow,
        )
        source_handlers = D5SourceHandlers(
            wikimedia=wiki,
            google_trends_handler=google_handler,
            plan=DEFAULT_QUERY_PLAN,
            observation_date=lambda: (
                utcnow().astimezone(timezone.utc) - timedelta(days=2)
            ).date(),
            shared_cache=cache,
            resolve_cache_grant=resolve_cache_grant,
            max_wikimedia_date_attempts=3,
            include_wikimedia_transport_metrics=True,
            unavailable_mode="LIVE",
            utcnow=utcnow,
        )
        handlers = source_handlers.build()
        cache_only_handlers = source_handlers.build_cache_only()
        worker = DistributedFetchWorker(
            admission,
            handlers={source: handlers[source] for source in policy.enabled_sources},
            cache_only_handlers={source: cache_only_handlers[source]
                                 for source in policy.enabled_sources},
            resolve_grant=resolve_checkpoint,
            utcnow=utcnow,
            snapshot_blobs=snapshot_blobs,
            source_order=tuple(source for source in (
                GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID,
            ) if source in policy.enabled_sources),
        )
        facade = DistributedPublicFetch(
            admission, worker, resolve_grant=resolve_checkpoint,
            utcnow=utcnow,
            normal_google_live=not uses_firestore,
            firestore_shared_live=uses_firestore,
            resolve_processing_grants=resolve_processing,
            # Shared LIVE guards pace at the actual Wikimedia request boundary.
            # Preflighting every idempotent Fetch would read the pacing ledger
            # even when every source is served from cache.
            provider_retry_after_seconds=(
                None if vercel_shared_live else pace_request.retry_after_seconds
            ),
            owner_fresh_acceptance_once=(
                uses_firestore and vercel_shared_live
                and os.environ.get("VERCEL_ENV") == "production"
            ),
            vercel_postgres_live=vercel_postgres_runtime,
        )
        facade.postgres_live_state_ready = (
            not uses_postgres or postgres_live_block_reason is None
        )
        facade.postgres_live_state_block_reason = postgres_live_block_reason
        # Expose the same business store that the source worker and cache use.
        # Runtime assembly must not independently choose SQLite for Collections
        # when this composition is backed by PostgreSQL.
        facade.collection_store = collection_store
        facade.resolve_source_checkpoint_grant = resolve_checkpoint
        if uses_postgres:
            facade.postgres_environment = dict(postgres_environment)
            facade.postgres_schema = postgres_schema
        if uses_firestore:
            facade.normal_google_live_sources = frozenset(policy.enabled_sources)
        facade.entity_lookup_before_request = pace_request.wait_sync
        # The terminal replay endpoint may read a retained source cache when a
        # short-lived worker checkpoint has expired. This path is read-only with
        # respect to providers and never reserves quota or consumes acceptance.
        facade.read_cached_source_result = source_handlers.read_cached_source_result
        facade.google_capabilities = {
            "trends_discovery": (
                "LIVE_BULK_CONFIGURED" if has_bigquery_credentials
                else "NOT_CONFIGURED"
            ),
            "rss_discovery": (
                "CONFIGURED" if capability_metadata_request else
                "LIVE_CONFIGURED" if rss_gateway else "NOT_CONFIGURED"
            ),
            "local_only": not (vercel_shared_live or vercel_postgres_runtime),
            "live_verified": False,
            "operational_state_status": (
                "VERIFIED" if facade.postgres_live_state_ready else "UNVERIFIED"
            ),
            "live_fetch_block_reason": postgres_live_block_reason,
        }

        def refresh_schedule_metadata(state_snapshot=None):
            sources = {}
            schedules = []
            for source_id, state_key, initial_allowed in (
                (GOOGLE_SOURCE_ID, GOOGLE_REFRESH_STATE_KEY,
                 allow_initial_google_acceptance),
            ):
                if not (vercel_shared_live or vercel_postgres_runtime):
                    sources[source_id] = {
                        "status": "USER_TRIGGERED_ONLY",
                        "schedule_enforced": False,
                        "user_triggered_only": True,
                    }
                    continue
                schedules.append((
                    source_id,
                    state_key,
                    f"{source_id.upper()}_SCHEDULE_STATE_INVALID",
                    initial_allowed,
                ))
            sources.update(schedule_metadata_for_sources(
                store, schedules, utcnow(), state_snapshot=state_snapshot,
            ))
            metadata = {
                "timezone": str(SCHEDULE_TIMEZONE),
                "slots": [slot.strftime("%H:%M") for slot in SCHEDULE_SLOTS],
                "slot_grace_minutes": int(SLOT_GRACE.total_seconds() // 60),
                "minimum_spacing_hours": int(MIN_SOURCE_SPACING.total_seconds() // 3600),
                "max_attempts_per_day": len(SCHEDULE_SLOTS),
                "user_triggered_only": True,
                "sources": sources,
            }
            if not (vercel_shared_live or vercel_postgres_runtime):
                return {"user_triggered_only": True, "sources": sources}
            return metadata

        facade.refresh_schedule_metadata = refresh_schedule_metadata

        def capability_runtime_metadata(state_snapshot=None):
            """Read Fetch readiness without collecting obsolete quota detail."""
            if uses_postgres and postgres_live_block_reason is not None:
                return {
                    "admission_status": "UNAVAILABLE",
                    "operational_enabled": False,
                    "readiness_reason": postgres_live_block_reason,
                }
            try:
                has_saved_state = (
                    isinstance(state_snapshot, dict) and GOOGLE_STATE_KEY in state_snapshot
                )
                saved_state = state_snapshot.get(GOOGLE_STATE_KEY) if has_saved_state else None
                if has_saved_state:
                    if (not isinstance(saved_state, dict)
                            or saved_state.get("schema") != 1
                            or saved_state.get("policy_digest") != admission.policy_digest):
                        raise AdmissionDenied("STATE_INVALID")
                    operational_enabled = saved_state.get("operational_enabled") is True
                else:
                    operational_enabled = admission.operationally_enabled()
                unknown_quota_pools = (
                    admission.quota_unknown_pools(
                        source_ids=tuple(sorted(policy.enabled_sources)),
                        now=utcnow(),
                        **({"state_snapshot": saved_state}
                           if has_saved_state else {}),
                    ) if uses_postgres else ()
                )
                return {
                    "admission_status": "AVAILABLE",
                    "operational_enabled": operational_enabled,
                    "quota_unknown_pools": list(unknown_quota_pools),
                }
            except Exception:
                return {"admission_status": "UNAVAILABLE", "operational_enabled": False}

        facade.capability_runtime_metadata = capability_runtime_metadata
        read_many = getattr(store, "read_many", None)
        if callable(read_many):
            def capability_metadata_snapshot():
                schedules = (GOOGLE_REFRESH_STATE_KEY,)
                keys = (GOOGLE_STATE_KEY, *schedules)
                # PostgreSQL capability reads capture their snapshot before the
                # composition is built. Firestore reads do not; fetch all four
                # documents together here instead of falling back to separate
                # quota and schedule reads.
                state_snapshot = (
                    capability_state_snapshot
                    if capability_metadata_request
                    and capability_state_snapshot is not None
                    else read_many(list(keys))
                )
                if (not isinstance(state_snapshot, dict)
                        or set(state_snapshot) != set(keys)):
                    raise ValueError("capability state batch is incomplete")
                runtime = capability_runtime_metadata(state_snapshot)
                try:
                    schedule_states = {key: state_snapshot[key] for key in schedules}
                    schedule = refresh_schedule_metadata(schedule_states)
                except BaseException as error:
                    schedule = error
                return runtime, schedule

            facade.capability_metadata_snapshot = capability_metadata_snapshot
        facade.local_retention_cleanup = (
            None if preserve_expired_data or uses_firestore else cleanup_runtime_data
        )
        yield facade
    finally:
        for resource in reversed(resources):
            try:
                await resource.aclose()
            except Exception:
                pass
