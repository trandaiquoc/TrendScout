"""Local multi-source LIVE composition with SQLite default and Firestore opt-in."""

from __future__ import annotations

import hashlib
import json
import os
import socket
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.discovery.contracts import ProcessingGrant
from app.google_live_settings import GoogleLiveSettings
from app.jobs.distributed_worker import DistributedFetchWorker
from app.jobs.public_admission import (
    MANUAL_SOURCE_REFRESH_MARKER,
    AdmissionDenied,
    PublicAdmission,
)
from app.jobs.shared_cache import CacheGrant, CacheScope, SharedCache
from app.jobs.source_checkpoints import CheckpointGrant
from app.normal_wikimedia_live_policy import (
    GOOGLE_POLICY_VERSION,
    GOOGLE_STATE_KEY,
    normal_google_live_policy,
)
from app.orchestration.distributed_public_fetch import DistributedPublicFetch
from app.sources.bing_search.handler import (
    BING_HTTP_TIMEOUT_SECONDS,
    BingSavedCandidateHandler,
)
from app.sources.catalog import (
    BING_SOURCE_ID,
    GOOGLE_SOURCE_ID,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
)
from app.sources.google_trends.budget import SerpApiAccountBudget
from app.sources.google_trends.handler import (
    GoogleTrendsDiscoveryHandler,
    trending_now_cache_scope,
)
from app.sources.google_trends.rss_gateway import GoogleTrendsRSSGateway
from app.sources.google_trends.rss_handler import GoogleTrendsRSSHandler
from app.sources.google_trends.workflow import GoogleDiscoveryFallbackHandler
from app.sources.guarded_collector import CollectionLimits, GuardedQueryCollector
from app.sources.http_policy import HttpPolicy
from app.sources.live_gateway import LivePageGateway, SourceApproval
from app.sources.query_plan import DEFAULT_QUERY_PLAN
from app.sources.refresh_eligibility import (
    BING_REFRESH_STATE_KEY,
    GOOGLE_REFRESH_STATE_KEY,
    MIN_SOURCE_SPACING,
    OWNER_ACCEPTANCE_SLOT_PREFIX,
    SCHEDULE_SLOTS,
    SCHEDULE_TIMEZONE,
    SLOT_GRACE,
    YOUTUBE_REFRESH_STATE_KEY,
    candidate_slot,
    manual_candidate_slot,
    manual_schedule_metadata,
    reserve_manual_source_slot,
    reserve_owner_acceptance_slot,
    reserve_source_slot,
    schedule_metadata,
    schedule_metadata_for_sources,
)
from app.sources.serpapi.account import SerpApiAccountClient
from app.sources.serpapi.errors import SerpApiError
from app.sources.wikimedia.live_gateway import WikimediaTopPageGateway
from app.sources.youtube.policy import YOUTUBE_POLICY_VERSION
from app.sources.youtube.query_planner import (
    AUTHENTICATED_MANUAL,
    NORMAL_DEMO,
    OWNER_MANUAL_LIVE,
    select_youtube_query_scopes,
)
from app.sources.youtube.retention import (
    purge_expired_youtube_cache,
    purge_expired_youtube_checkpoints,
)
from app.sources.youtube.storage_budget import MAX_YOUTUBE_BATCH_BYTES
from app.storage.local_file_security import secure_private_directory
from app.storage.local_sqlite_atomic_state import LocalSQLiteAtomicStateStore
from app.storage.local_sqlite_snapshot_blobs import LocalSQLiteSnapshotBlobs
from app.workers.d5_source_handlers import D5SourceHandlers
from app.workers.guarded_attempt import GuardedAttemptRunner

WINDOWS2_OWNER_HOST = "DESKTOP-ICECOET"


def owner_manual_runtime_supported(platform_name, host_name):
    """Keep the explicit owner path local to Linux or the designated Windows 2 host."""
    if not isinstance(platform_name, str) or not isinstance(host_name, str):
        return False
    return (platform_name.startswith("linux")
            or (platform_name.startswith("win")
                and host_name.strip().casefold() == WINDOWS2_OWNER_HOST.casefold()))


_MAX_CACHE_RETENTION_SECONDS = 7 * 24 * 60 * 60
_MAX_CANDIDATE_HISTORY = 5_000


def _matches_postgres_previous_policy(store, candidate, policy_digest, *, youtube_manual_live):
    """Match only constructible predecessors for the active owner authorization."""
    if youtube_manual_live and YOUTUBE_SOURCE_ID not in candidate.enabled_sources:
        return False
    return PublicAdmission(
        store, candidate, state_key=GOOGLE_STATE_KEY,
        owner_manual_youtube_live=youtube_manual_live,
        require_quota_evidence=True,
    ).policy_digest == policy_digest


def _shared_google_candidate_rows(cache, resolve_cache_grant, *, now, require_fresh=False):
    """Read Google candidates from the shared source cache for a bounded Bing run."""
    try:
        grant = resolve_cache_grant(GOOGLE_SOURCE_ID, now)
        if not isinstance(grant, CacheGrant):
            return ()
        scope = trending_now_cache_scope(DEFAULT_QUERY_PLAN.fingerprint, grant)
        if scope is None:
            return ()
        cached = cache.get(scope, grant=grant, now=now)
    except Exception:
        return ()
    if (not isinstance(cached, dict) or cached.get("status") not in {"CACHED", "STALE"}
            or require_fresh and cached.get("status") != "CACHED"
            or cached.get("origin") != "LIVE"):
        return ()
    payload = cached.get("payload")
    records = payload.get("records") if isinstance(payload, dict) else None
    if (not isinstance(payload, dict) or payload.get("data_mode") != "LIVE"
            or not isinstance(records, list) or len(records) > _MAX_CANDIDATE_HISTORY):
        return ()
    return _google_candidate_rows(records)


def _persisted_google_candidate_rows(collection_store, *, now, strict=False):
    """Read retained LIVE Google candidates from durable Collections storage."""
    read_rows = getattr(collection_store, "keyword_evidence_rows", None)
    if not callable(read_rows):
        if strict:
            raise RuntimeError("PostgreSQL Google candidate reader is unavailable")
        return ()
    try:
        rows = []
        offset = 0
        while True:
            page = read_rows(
                source_id=GOOGLE_SOURCE_ID, project_prefix="google_trends:",
                data_mode="LIVE", eligible_only=True, limit=_MAX_CANDIDATE_HISTORY,
                offset=offset,
            )
            rows.extend(page)
            if len(page) < _MAX_CANDIDATE_HISTORY:
                break
            offset += len(page)
    except Exception:
        if strict:
            raise
        return ()
    now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(seconds=_MAX_CACHE_RETENTION_SECONDS)
    candidates = {}
    for row in rows:
        if (not isinstance(row, dict) or row.get("data_mode") != "LIVE"
                or not isinstance(row.get("project"), str)
                or not row["project"].startswith("google_trends:")):
            continue
        evidence = row.get("evidence")
        if isinstance(evidence, str):
            try:
                evidence = json.loads(evidence)
            except ValueError:
                continue
        if not isinstance(evidence, dict):
            continue
        fetched_value = evidence.get("fetched_at")
        if not isinstance(fetched_value, str):
            continue
        try:
            fetched_at = datetime.fromisoformat(fetched_value.replace("Z", "+00:00"))
        except ValueError:
            continue
        if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
            continue
        fetched_at = fetched_at.astimezone(timezone.utc)
        if not cutoff <= fetched_at <= now:
            continue
        record = {
            **evidence,
            "canonical_keyword": row.get("keyword"),
            "data_mode": "LIVE",
        }
        loaded = _google_candidate_rows([record])
        row_id = row.get("id")
        if (not loaded or not isinstance(row_id, str) or len(row_id) != 64
                or any(char not in "0123456789abcdef" for char in row_id)):
            continue
        candidate = dict(loaded[0])
        candidate["record_id"] = row_id
        candidate["project"] = row["project"]
        if isinstance(row.get("observed_at"), str):
            candidate["observed_at"] = row["observed_at"]
        candidate["fetched_at"] = fetched_at.isoformat()
        candidate["evidence"] = evidence
        candidates[row_id] = candidate
    return tuple(candidates.values())


def _bing_google_candidate_rows(cache, resolve_cache_grant, collection_store, *, now):
    """Combine durable saved candidates with the shared source cache."""
    candidates = list(_persisted_google_candidate_rows(collection_store, now=now))
    candidates.extend(_shared_google_candidate_rows(
        cache, resolve_cache_grant, now=now,
    ))
    by_id = {}
    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("record_id"), str):
            by_id.setdefault(candidate["record_id"], candidate)
    return tuple(by_id.values())


def _google_candidate_rows(records):
    """Project bounded, normalized LIVE Google records into Bing provenance rows."""
    if not isinstance(records, list) or len(records) > _MAX_CANDIDATE_HISTORY:
        return ()
    from app.collections.store import keyword_identity
    from app.sources.google_trends.trending_now import normalize_keyword

    rows = []
    for record in records:
        if not isinstance(record, dict) or record.get("data_mode") != "LIVE":
            continue
        try:
            keyword, normalized = normalize_keyword(record.get("canonical_keyword"))
        except (TypeError, ValueError):
            continue
        identity = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        if record.get("canonical_keyword_identity") != identity:
            continue
        fetched_at = record.get("fetched_at")
        observed_at = (record.get("provider_data_at")
                       or record.get("provider_created_at") or fetched_at)
        if (not isinstance(fetched_at, str) or not isinstance(observed_at, str)
                or not isinstance(record.get("trend_clusters"), list)):
            continue
        # Cache/checkpoint rows must use the same durable ID and project as the
        # Google keyword row that Collections persists. The normalized-term
        # digest alone is an identity, not the keyword's storage ID.
        project = "google_trends:US:en"
        record_id = keyword_identity(
            {**record, "canonical_keyword": keyword, "project": project}, GOOGLE_SOURCE_ID,
        )
        if not isinstance(record_id, str):
            continue
        rows.append({
            "record_id": record_id,
            "canonical_keyword": keyword,
            "source_id": GOOGLE_SOURCE_ID,
            "project": project,
            "observed_at": observed_at,
            "fetched_at": fetched_at,
            "data_mode": "LIVE",
            "evidence": record,
        })
    return tuple(rows)


def _checkpoint_google_candidates(context, _now):
    """Use only Google checkpoints selected by this Fetch request."""
    request_metadata = getattr(context, "request_metadata", None)
    selected_sources = (request_metadata.get("sources")
                        if isinstance(request_metadata, dict) else None)
    if isinstance(selected_sources, list) and GOOGLE_SOURCE_ID not in selected_sources:
        return ()
    result = getattr(context, "completed_sources", {}).get(GOOGLE_SOURCE_ID)
    if not isinstance(result, dict) or result.get("data_mode") != "LIVE":
        raise AdmissionDenied("GOOGLE_SOURCE_CHECKPOINT_INVALID")
    records = result.get("records")
    if (not isinstance(records, list) or len(records) > _MAX_CANDIDATE_HISTORY
            or type(result.get("record_count")) is not int
            or result["record_count"] != len(records)):
        raise AdmissionDenied("GOOGLE_SOURCE_CHECKPOINT_INVALID")
    if result.get("status") not in {"SUCCESS", "PARTIAL"}:
        return ()
    return _google_candidate_rows(records)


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


class _PinnedSerpApiCredential:
    """Keep all approved SerpApi calls on the account used for budget checks."""

    def __init__(self, value):
        self._value = value

    def resolve(self, reference):
        return self._value if reference == "SERPAPI_API_KEY" else None


def _candidate_history(collection_store, *, now):
    """Read only persisted Google Trends identities and recent SERP evidence."""
    observed, verified, prior_verification = set(), set(), {}
    cutoff = now.astimezone(timezone.utc) - timedelta(days=7)
    rows = collection_store.keyword_evidence_rows(
        source_id=GOOGLE_SOURCE_ID, project_prefix="google_trends:", data_mode="LIVE",
        limit=_MAX_CANDIDATE_HISTORY,
    )
    for row in rows:
        normalized = row["normalized"]
        if not isinstance(normalized, str) or not normalized:
            continue
        identity = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        observed.add(identity)
        try:
            evidence = json.loads(row["evidence"])
            item = evidence.get("serp_verification") if isinstance(evidence, dict) else None
            if not isinstance(item, dict):
                continue
            if item.get("status") in {"VERIFIED", "FAILED"}:
                prior_verification[identity] = item
            if item.get("status") != "VERIFIED":
                continue
            fetched_at = datetime.fromisoformat(item.get("fetched_at", "").replace("Z", "+00:00"))
            if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
                continue
            fetched_at = fetched_at.astimezone(timezone.utc)
            if cutoff <= fetched_at <= now.astimezone(timezone.utc):
                verified.add(identity)
        except (TypeError, ValueError, AttributeError):
            continue
    return frozenset(observed), frozenset(verified), prior_verification


def _is_owner_acceptance_slot(value):
    return (value == "INITIAL_ACCEPTANCE"
            or isinstance(value, str) and value.startswith(OWNER_ACCEPTANCE_SLOT_PREFIX))


def _youtube_scope_anchor(schedule):
    """Use the real attempt time when the owner authorizes initial acceptance."""
    if not isinstance(schedule, dict):
        raise ValueError("YouTube schedule metadata is invalid")
    value = schedule.get("last_slot")
    if _is_owner_acceptance_slot(value):
        value = schedule.get("last_attempt_at")
    if not isinstance(value, str) or not value:
        raise ValueError("YouTube schedule has no reserved slot")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("YouTube schedule slot is invalid") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("YouTube schedule slot must include a timezone")
    return parsed


def _youtube_query_scopes_for_reserved_schedule(schedule, *, plan, max_queries):
    """Use minute rotation for the one-time acceptance outside normal slots."""
    try:
        reserved_slot = _youtube_scope_anchor(schedule)
    except ValueError:
        raise AdmissionDenied("YOUTUBE_SCHEDULE_STATE_INVALID") from None
    mode = (OWNER_MANUAL_LIVE if _is_owner_acceptance_slot(schedule.get("last_slot"))
            else NORMAL_DEMO)
    return select_youtube_query_scopes(
        now=reserved_slot, plan=plan, max_queries=max_queries, mode=mode,
    )


def _should_run_youtube_retention_cleanup(
    *, preserve_expired_data: bool, uses_firestore: bool,
    capability_metadata_request: bool,
) -> bool:
    """Keep maintenance out of capability reads so they remain read-only and bounded."""
    return not preserve_expired_data and not uses_firestore and not capability_metadata_request


def _serpapi_account_evidence_status(admission, *, now, capability_metadata_request):
    """Return whether provider evidence is needed without failing app startup."""
    if capability_metadata_request:
        return False, False
    try:
        return admission.serpapi_account_evidence_needed(now=now), False
    except AdmissionDenied:
        return False, True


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
                                         google_settings: GoogleLiveSettings | None = None,
                                         credential_provider=None,
                                         collection_store=None,
                                         force_refresh_trends: bool = False,
                                         allow_initial_google_acceptance: bool = False,
                                         allow_initial_bing_acceptance: bool = False,
                                         preserve_expired_data: bool = False,
                                         youtube_max_queries: int = 2,
                                         youtube_manual_live: bool = False,
                                         youtube_force_fresh_test_once: bool = False,
                                         shared_firestore_client=None,
                                         vercel_shared_live: bool = False,
                                         capability_metadata_request: bool = False,
                                         youtube_allow_initial_acceptance: bool = False,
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
            or type(allow_initial_bing_acceptance) is not bool
            or type(preserve_expired_data) is not bool
            or type(vercel_shared_live) is not bool
            or type(vercel_postgres_runtime) is not bool
            or type(capability_metadata_request) is not bool
            or (capability_metadata_request
                and not (vercel_shared_live or vercel_postgres_runtime
                         or postgres_environment is not None and not vercel_environment))
            or type(youtube_allow_initial_acceptance) is not bool
            or type(youtube_manual_live) is not bool
            or type(youtube_force_fresh_test_once) is not bool
            or type(youtube_max_queries) is not int
            or not 1 <= youtube_max_queries <= len(DEFAULT_QUERY_PLAN.seeds)
            or (youtube_force_fresh_test_once and not youtube_manual_live)
            or (youtube_manual_live
                and youtube_max_queries != 1)
            or (postgres_environment is not None and not isinstance(postgres_environment, dict))
            or not isinstance(postgres_schema, str)):
        raise ValueError("explicit Google LIVE runtime and valid configuration required")
    uses_postgres = postgres_environment is not None
    if uses_postgres and shared_firestore_client is not None:
        raise ValueError("PostgreSQL state cannot be combined with the Firestore runtime")
    if vercel_postgres_runtime and (
        not uses_postgres or shared_firestore_client is not None
        or vercel_environment != "1" or youtube_manual_live or youtube_force_fresh_test_once
    ):
        raise ValueError("Vercel PostgreSQL LIVE requires its explicit PostgreSQL runtime")
    if ((vercel_environment is not None and
         (vercel_environment != "1" or not (vercel_shared_live or vercel_postgres_runtime)))
            or (vercel_shared_live and
                (vercel_environment != "1"
                 or shared_firestore_client is None and not vercel_postgres_runtime
                 or youtube_manual_live or youtube_force_fresh_test_once))):
        raise ValueError("Vercel Shared LIVE requires its request-scoped Firestore runtime")
    if credential_provider is None:
        from app.local_credentials import LocalCredentialProvider
        credential_provider = LocalCredentialProvider()
    if collection_store is None and uses_postgres:
        from app.collections.postgres_store import PostgresCollectionStore
        collection_store = PostgresCollectionStore(
            postgres_environment, schema=postgres_schema, data_mode_scope="LIVE"
        )
    elif collection_store is None and not vercel_shared_live:
        from app.collections.store import CollectionStore
        collection_store = CollectionStore.local()

    if youtube_manual_live:
        runtime_host = socket.gethostname().strip()
        if (vercel_shared_live or not config.youtube_approval_configured
                or not config.youtube_live_host
                or runtime_host.casefold() != config.youtube_live_host.casefold()):
            raise ValueError("manual YouTube LIVE requires the approved local host")

    uses_firestore = shared_firestore_client is not None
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
    policy = normal_google_live_policy(
        serpapi_daily_budget=config.serpapi_daily_budget,
        serpapi_monthly_budget=config.serpapi_monthly_budget,
        rss_daily_budget=config.rss_daily_budget,
        rss_monthly_budget=config.rss_monthly_budget,
        fetch_starts_per_hour=config.fetch_starts_per_hour,
        bing_enabled=config.paid_bing_approved,
        bing_daily_budget=config.bing_daily_budget,
        youtube_enabled=True,
    )
    if uses_postgres:
        # Four bounded source slices may need several continuations on Vercel.
        # Keep the local policy/digest stable while giving deployed jobs room.
        policy = replace(policy, max_job_seconds=600)
    admission = PublicAdmission(
        store, policy, state_key=GOOGLE_STATE_KEY,
        owner_manual_youtube_live=youtube_manual_live,
        require_quota_evidence=uses_postgres,
        enforce_quota_limits=(vercel_shared_live or vercel_postgres_runtime),
    )
    capability_state_snapshot = None
    if uses_postgres:
        # Fetch requests initialize the admission shape. Capability GETs only
        # read the same durable state and still fail closed on invalid ledgers.
        if capability_metadata_request:
            schedule_keys = (
                (GOOGLE_REFRESH_STATE_KEY, BING_REFRESH_STATE_KEY)
                if youtube_manual_live else
                (GOOGLE_REFRESH_STATE_KEY, BING_REFRESH_STATE_KEY,
                 YOUTUBE_REFRESH_STATE_KEY)
            )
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
    if (uses_postgres and existing_state
            and existing_state.get("policy_digest") != admission.policy_digest):
        # Existing Neon state may come from the approved Google/Wikimedia
        # policy before Bing and YouTube were added. Try only those bounded,
        # source-additive predecessors; never guess at budgets or erase state.
        previous_candidates = [
            replace(policy, max_job_seconds=300),
            normal_google_live_policy(
                serpapi_daily_budget=config.serpapi_daily_budget,
                serpapi_monthly_budget=config.serpapi_monthly_budget,
                rss_daily_budget=config.rss_daily_budget,
                rss_monthly_budget=config.rss_monthly_budget,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
                bing_enabled=config.paid_bing_approved,
                bing_daily_budget=config.bing_daily_budget,
                youtube_enabled=False,
            ),
            normal_google_live_policy(
                serpapi_daily_budget=config.serpapi_daily_budget,
                serpapi_monthly_budget=config.serpapi_monthly_budget,
                rss_daily_budget=config.rss_daily_budget,
                rss_monthly_budget=config.rss_monthly_budget,
                fetch_starts_per_hour=config.fetch_starts_per_hour,
                bing_enabled=False,
                bing_daily_budget=config.bing_daily_budget,
                youtube_enabled=True,
            ),
            normal_google_live_policy(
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
                youtube_manual_live=youtube_manual_live,
            )), None)
        legacy_policy = normal_google_live_policy(
            serpapi_daily_budget=10, serpapi_monthly_budget=10,
            rss_daily_budget=1, rss_monthly_budget=1,
            fetch_starts_per_hour=2, bing_enabled=False,
            bing_daily_budget=config.bing_daily_budget, youtube_enabled=False,
        )
        legacy_digest = PublicAdmission(
            store, legacy_policy, state_key=GOOGLE_STATE_KEY,
            # The owner authorization is runtime-only and excluded from the
            # digest; this legacy predecessor intentionally has no YouTube.
            owner_manual_youtube_live=False,
            require_quota_evidence=True,
        ).policy_digest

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

        if previous_lifetime_policy is not None:
            try:
                admission.migrate_bounded_quota_policy(
                    previous_lifetime_policy,
                    authorization_note="GOAL_AUTHORIZED_POSTGRES_SOURCE_AND_JOB_MIGRATION_V1",
                    now=utcnow(), allow_job_lifetime_increase=True,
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
                owner_manual_youtube_live=youtube_manual_live,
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
            return normal_google_live_policy(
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
            PublicAdmission(store, next_policy, state_key=GOOGLE_STATE_KEY).migrate_bounded_quota_policy(
                previous_policy,
                authorization_note=note,
                now=utcnow(),
                allow_fetch_capacity_increase=allow_capacity,
            )

        legacy_google_policy = normal_google_live_policy(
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
                bing_enabled=config.paid_bing_approved, youtube_enabled=False
            )
            previous_without_youtube_digest = PublicAdmission(
                store, previous_without_youtube, state_key=GOOGLE_STATE_KEY
            ).policy_digest
            if existing_state.get("policy_digest") == previous_without_youtube_digest:
                migration_target(
                    previous_without_youtube, policy,
                    "GOAL_AUTHORIZED_ADDITIVE_YOUTUBE_BUDGET_V1",
                )
            elif config.paid_bing_approved:
                previous_without_bing = make_policy(bing_enabled=False, youtube_enabled=False)
                previous_without_bing_digest = PublicAdmission(
                    store, previous_without_bing, state_key=GOOGLE_STATE_KEY
                ).policy_digest
                if existing_state.get("policy_digest") == previous_without_bing_digest:
                    with_bing = make_policy(bing_enabled=True, youtube_enabled=False)
                    migration_target(
                        previous_without_bing, with_bing,
                        "OWNER_APPROVED_GOOGLE_BING_SHARED_ALLOCATION",
                    )
                    migration_target(
                        with_bing, policy,
                        "GOAL_AUTHORIZED_ADDITIVE_YOUTUBE_BUDGET_V1",
                    )
                else:
                    if not rebind_unobserved_state():
                        raise ValueError("stored Google LIVE policy does not match a supported local migration")
                    existing_state = store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
            elif config.fetch_starts_per_hour > 1:
                old_capacity_policy = make_policy(
                    bing_enabled=False, youtube_enabled=False, fetch_starts_per_hour=1
                )
                old_capacity_digest = PublicAdmission(
                    store, old_capacity_policy, state_key=GOOGLE_STATE_KEY
                ).policy_digest
                if existing_state.get("policy_digest") == old_capacity_digest:
                    current_without_youtube = make_policy(
                        bing_enabled=False, youtube_enabled=False
                    )
                    migration_target(
                        old_capacity_policy, current_without_youtube,
                        "LOCAL_FETCH_CACHE_CAPACITY_POLICY_V1", allow_capacity=True,
                    )
                    migration_target(
                        current_without_youtube, policy,
                        "GOAL_AUTHORIZED_ADDITIVE_YOUTUBE_BUDGET_V1",
                    )
                else:
                    if not rebind_unobserved_state():
                        raise ValueError("stored Google LIVE policy does not match a supported local migration")
                    existing_state = store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
            else:
                if not rebind_unobserved_state():
                    raise ValueError("stored Google LIVE policy does not match a supported local migration")
                existing_state = store.read_many([GOOGLE_STATE_KEY])[GOOGLE_STATE_KEY]
    runner = GuardedAttemptRunner(admission, clock=utcnow)
    cache = SharedCache(
        store,
        payload_blobs=snapshot_blobs if uses_firestore or uses_postgres else None,
        max_inline_bytes=500_000 if uses_firestore or uses_postgres else None,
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

    def cleanup_youtube_data():
        now = utcnow()
        cache_deleted = purge_expired_youtube_cache(
            cache, youtube_cache_scope, youtube_cache_grant_at(now), now=now
        )
        if uses_firestore:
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

    if _should_run_youtube_retention_cleanup(
        preserve_expired_data=preserve_expired_data,
        uses_firestore=uses_firestore,
        capability_metadata_request=capability_metadata_request,
    ):
        cleanup_youtube_data()
    resources = []
    quota_state = {"status": "NOT_CONFIGURED", "snapshot": None}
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
            if source_id not in {WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID,
                                 BING_SOURCE_ID, YOUTUBE_SOURCE_ID}:
                return None
            if source_id == YOUTUBE_SOURCE_ID:
                return youtube_cache_grant_at(now)
            # Freshness and refresh eligibility are separate dimensions. The
            # paid-source slots are enforced by their handlers; do not stretch
            # cache freshness to match the eight-hour refresh spacing.
            return CacheGrant(
                source_id, GOOGLE_POLICY_VERSION,
                now + timedelta(seconds=_MAX_CACHE_RETENTION_SECONDS),
                max_fresh_seconds=(24 * 60 * 60 if source_id == WIKIMEDIA_SOURCE_ID
                                   else 8 * 60 * 60 if source_id == YOUTUBE_SOURCE_ID
                                   else 60 * 60),
                max_stale_seconds=_MAX_CACHE_RETENTION_SECONDS,
                max_retention_seconds=_MAX_CACHE_RETENTION_SECONDS,
                allowed=True,
            )

        def resolve_checkpoint(source_id, now):
            if source_id not in {WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID,
                                 BING_SOURCE_ID, YOUTUBE_SOURCE_ID}:
                return None
            return CheckpointGrant(
                source_id, "LIVE", GOOGLE_POLICY_VERSION,
                now + timedelta(seconds=policy.receipt_seconds), policy.receipt_seconds, True,
            )

        def resolve_processing(now):
            processed_sources = {WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID}
            if BING_SOURCE_ID in policy.enabled_sources:
                processed_sources.add(BING_SOURCE_ID)
            return tuple(ProcessingGrant(
                source_id, True, False, now + timedelta(minutes=15), GOOGLE_POLICY_VERSION
            ) for source_id in sorted(processed_sources))

        credential_status = "NOT_CONFIGURED"
        account_client = None
        budget = None
        serpapi_credentials = credential_provider
        paid_requested = (
            config.paid_discovery_approved or config.paid_serp_approved
            or config.paid_bing_approved
        )
        account_check_requested = (
            paid_requested
            or uses_postgres and config.account_api_approved
        )
        if account_check_requested:
            try:
                key = credential_provider.resolve("SERPAPI_API_KEY")
                if (not isinstance(key, str) or not 8 <= len(key) <= 256
                        or any(ord(char) < 33 or ord(char) > 126 for char in key)):
                    key = None
                    credential_status = "MISSING"
                else:
                    credential_status = "PRESENT"
            except Exception:
                key = None
                credential_status = "INVALID_CONFIG"
            if key and config.account_api_approved:
                try:
                    account_client = await SerpApiAccountClient.controlled_network(
                        key, clock=utcnow
                    )
                    resources.append(account_client)
                    serpapi_credentials = _PinnedSerpApiCredential(key)

                    def on_account_snapshot(snapshot):
                        quota_state.update(
                            status=snapshot.get("budget_status", "AVAILABLE"),
                            snapshot={key: value for key, value in snapshot.items()
                                      if key != "budget_status"},
                        )
                        if ((policy.source_allocations or uses_postgres)
                                and snapshot.get("budget_status") != "UNAVAILABLE"):
                            renewal = snapshot.get("plan_renewal_date")
                            monthly_limit = snapshot.get("monthly_limit")
                            monthly_remaining = snapshot.get("monthly_remaining")
                            if (not renewal or type(monthly_limit) is not int
                                    or monthly_limit < 1
                                    or type(monthly_remaining) is not int
                                    or not 0 <= monthly_remaining <= monthly_limit):
                                raise SerpApiError("QUOTA_ACCOUNT_PLAN_MISMATCH")
                            try:
                                admission.set_serpapi_billing_cycle(renewal, now=utcnow())
                                admission.reconcile_serpapi_account_usage(
                                    renewal, monthly_limit - monthly_remaining, now=utcnow()
                                )
                            except AdmissionDenied as exc:
                                raise SerpApiError(exc.code) from None

                    budget = SerpApiAccountBudget(
                        account_client,
                        cross_machine_reserve=(config.cross_machine_reserve
                                               if (vercel_shared_live or vercel_postgres_runtime)
                                               else 0),
                        on_snapshot=on_account_snapshot,
                    )
                    quota_state["status"] = "NOT_CHECKED"
                except Exception:
                    quota_state["status"] = "UNAVAILABLE"
                    if account_client is not None:
                        await account_client.aclose()
                        resources.remove(account_client)
                        account_client = None
            elif config.account_api_approved:
                quota_state["status"] = "CREDENTIAL_UNAVAILABLE"
            else:
                quota_state["status"] = "ACCOUNT_API_NOT_APPROVED"

        account_evidence_needed = False
        if uses_postgres and config.account_api_approved and budget is not None:
            (account_evidence_needed, account_evidence_invalid) = (
                _serpapi_account_evidence_status(
                    admission, now=utcnow(),
                    capability_metadata_request=capability_metadata_request,
                )
            )
            if account_evidence_invalid:
                # An invalid ledger cannot authorize paid requests, but should
                # not keep unrelated application routes from starting.
                quota_state["status"] = "UNAVAILABLE"

        if account_evidence_needed:
            # A free Account API read can establish the shared provider cycle
            # before LIVE admission. It never calls the SerpApi search endpoint.
            try:
                await budget.ensure_attempt_allowed()
            except SerpApiError as exc:
                if exc.code != "QUOTA_BUDGET_EXHAUSTED":
                    quota_state["status"] = "UNAVAILABLE"
            except AdmissionDenied:
                # Invalid or stale quota evidence must keep paid sources fail-closed,
                # but it must not prevent the application and read APIs from starting.
                quota_state["status"] = "UNAVAILABLE"

        trends_gateway = None
        serp_gateway = None
        if config.trends_approved:
            trends_gateway = await LivePageGateway.controlled_network(
                GOOGLE_SOURCE_ID, serpapi_credentials,
                runtime_approval(GOOGLE_SOURCE_ID),
                runner, clock=utcnow,
            )
            resources.append(trends_gateway)
        if config.serp_approved:
            serp_gateway = await LivePageGateway.controlled_network(
                GOOGLE_SOURCE_ID, serpapi_credentials,
                runtime_approval(GOOGLE_SOURCE_ID),
                runner, clock=utcnow,
            )
            resources.append(serp_gateway)

        bing_gateway = None
        if config.paid_bing_approved:
            # The prior Bing timeout used a 15-second HTTP cap while the
            # 30-second fenced attempt and 75-second source deadline still had
            # room. Reserve 5 seconds for settlement and stay inside Vercel's
            # 120-second function ceiling.
            bing_http_policy = HttpPolicy(
                connect_timeout_seconds=5,
                read_timeout_seconds=BING_HTTP_TIMEOUT_SECONDS - 3,
                total_timeout_seconds=BING_HTTP_TIMEOUT_SECONDS,
                max_retries=0,
            )
            bing_gateway = await LivePageGateway.controlled_network(
                BING_SOURCE_ID, serpapi_credentials,
                runtime_approval(BING_SOURCE_ID),
                runner, clock=utcnow, policy=bing_http_policy,
            )
            resources.append(bing_gateway)

        runtime_host = socket.gethostname().strip()
        youtube_host_status = (
            "VERCEL_SHARED_RUNTIME"
            if vercel_shared_live
            else "DESIGNATED"
            if config.youtube_live_host
            and runtime_host.casefold() == config.youtube_live_host.casefold()
            else "NOT_DESIGNATED"
        )
        youtube_credential_status = "MISSING"
        try:
            youtube_key = credential_provider.resolve("YOUTUBE_API_KEY")
            if (isinstance(youtube_key, str) and 8 <= len(youtube_key) <= 256
                    and all(33 <= ord(char) <= 126 for char in youtube_key)):
                youtube_credential_status = "PRESENT"
            else:
                youtube_key = None
        except Exception:
            youtube_key = None
            youtube_credential_status = "INVALID_CONFIG"
        youtube_gateway = None
        if (config.youtube_approval_configured
                and (youtube_host_status in {"DESIGNATED", "VERCEL_SHARED_RUNTIME"})
                and youtube_key is not None):
            youtube_gateway = await LivePageGateway.controlled_network(
                YOUTUBE_SOURCE_ID, credential_provider,
                runtime_approval(YOUTUBE_SOURCE_ID),
                runner, clock=utcnow,
            )
            resources.append(youtube_gateway)

        rss_gateway = None
        if config.rss_approved:
            rss_gateway = await GoogleTrendsRSSGateway.controlled_network(
                runtime_approval(GOOGLE_SOURCE_ID),
                runner, clock=utcnow,
            )
            resources.append(rss_gateway)

        def previously_observed():
            return (frozenset() if vercel_shared_live
                    else _candidate_history(collection_store, now=utcnow())[0])

        def recently_verified():
            return (frozenset() if vercel_shared_live
                    else _candidate_history(collection_store, now=utcnow())[1])

        def previous_verification():
            return ({} if vercel_shared_live
                    else _candidate_history(collection_store, now=utcnow())[2])

        # The provider decides whether a paid request is currently permitted;
        # local usage ledgers remain observational and never pre-block requests.
        paid_budget_preflight = None

        trends_handler = GoogleTrendsDiscoveryHandler(
            trends_gateway=trends_gateway,
            data_mode="LIVE",
            policy_fingerprint=policy.plan_fingerprint,
            utcnow=utcnow,
            cache=cache,
            resolve_cache_grant=resolve_cache_grant,
            serp_gateway=serp_gateway,
            force_refresh=force_refresh_trends,
            atomic_store=store,
            allow_initial_acceptance=allow_initial_google_acceptance,
            ensure_paid_budget=paid_budget_preflight,
            remaining_paid_attempts=None,
            previously_observed=previously_observed,
            recently_verified=recently_verified,
            previous_verification=previous_verification,
        )
        rss_handler = (GoogleTrendsRSSHandler(
            gateway=rss_gateway,
            policy_fingerprint=policy.plan_fingerprint,
            utcnow=utcnow,
            cache=cache,
            resolve_cache_grant=resolve_cache_grant,
            serp_gateway=serp_gateway,
            ensure_paid_budget=paid_budget_preflight,
            previously_observed=previously_observed,
            recently_verified=recently_verified,
            previous_verification=previous_verification,
        ) if rss_gateway is not None else None)
        google_handler = (GoogleDiscoveryFallbackHandler(
            trending_now=trends_handler, rss=rss_handler,
            cached_fallback=(trends_handler.cached_result_for_fallback
                             if trends_handler is not None else None),
        ) if trends_handler or rss_handler else None)
        if uses_firestore:
            bing_candidate_loader = None
        elif uses_postgres:
            # PostgreSQL is authoritative for standalone Bing refreshes. Cache
            # records can be newer than the persisted Google observation and
            # cannot be attached to that row safely.
            def bing_candidate_loader(now):
                return _persisted_google_candidate_rows(
                    collection_store, now=now, strict=True,
                )
        else:
            def bing_candidate_loader(now):
                return _bing_google_candidate_rows(
                    cache, resolve_cache_grant, collection_store, now=now,
                )
        bing_handler = (BingSavedCandidateHandler(
            gateway=bing_gateway,
            collection_store=collection_store,
            atomic_store=store,
            policy_fingerprint=policy.plan_fingerprint,
            # Account API reads are usage telemetry; provider search determines
            # whether the current account quota permits each request.
            ensure_paid_budget=None,
            utcnow=utcnow,
            allow_initial_acceptance=allow_initial_bing_acceptance,
            allow_local_manual_refresh_without_cooldown=(
                not (vercel_shared_live or vercel_postgres_runtime)
            ),
            shared_cache=cache,
            resolve_cache_grant=resolve_cache_grant,
            # On Shared LIVE, the preceding Google source receipt is the
            # authoritative candidate input. Reading its shared cache again
            # would fetch the same payload twice before Bing can use it.
            candidate_loader=bing_candidate_loader,
            checkpoint_candidate_loader=_checkpoint_google_candidates,
        ) if bing_gateway is not None and budget is not None else None)

        def resolve_youtube_provider_batch(source_id, now, *,
                                           owner_fresh_acceptance=False,
                                           acceptance_job_id=None,
                                           manual_source_refresh=False,
                                           manual_job_id=None):
            if source_id != YOUTUBE_SOURCE_ID:
                return None
            if not config.youtube_approval_configured:
                return {"allowed": False, "error_code": "SOURCE_NOT_APPROVED"}
            if youtube_host_status not in {"DESIGNATED", "VERCEL_SHARED_RUNTIME"}:
                return {"allowed": False, "error_code": "LIVE_HOST_NOT_DESIGNATED"}
            if youtube_credential_status != "PRESENT" or youtube_gateway is None:
                return {"allowed": False, "error_code": "CREDENTIAL_NOT_CONFIGURED"}
            # Provider-reported quota/rate-limit errors are the admission source;
            # this ledger records usage without synthesizing a smaller cap.
            if youtube_manual_live:
                return {"allowed": True, "mode": OWNER_MANUAL_LIVE}
            if owner_fresh_acceptance:
                try:
                    reserved = reserve_owner_acceptance_slot(
                        store, YOUTUBE_REFRESH_STATE_KEY, now,
                        job_id=acceptance_job_id,
                        error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                    )
                except AdmissionDenied as error:
                    return {"allowed": False, "error_code": error.code}
                return {"allowed": True, "slot": reserved}
            if manual_source_refresh:
                try:
                    slot = manual_candidate_slot(
                        store, YOUTUBE_REFRESH_STATE_KEY, now,
                        job_id=manual_job_id,
                        error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                    )
                    if slot is None:
                        schedule = manual_schedule_metadata(
                            store, YOUTUBE_REFRESH_STATE_KEY, now,
                            error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                        )
                        return {
                            "allowed": False,
                            "error_code": "MANUAL_REFRESH_COOLDOWN",
                            "next_eligible_at": schedule.get("next_eligible_at"),
                        }
                    reserved = reserve_manual_source_slot(
                        store, YOUTUBE_REFRESH_STATE_KEY, now,
                        job_id=manual_job_id,
                        error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                    )
                    if reserved is None:
                        schedule = manual_schedule_metadata(
                            store, YOUTUBE_REFRESH_STATE_KEY, now,
                            error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                        )
                        return {
                            "allowed": False,
                            "error_code": "MANUAL_REFRESH_COOLDOWN",
                            "next_eligible_at": schedule.get("next_eligible_at"),
                        }
                except AdmissionDenied as error:
                    return {"allowed": False, "error_code": error.code}
                return {"allowed": True, "slot": reserved}
            try:
                slot = candidate_slot(
                    store, YOUTUBE_REFRESH_STATE_KEY, now,
                    error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                    allow_initial_acceptance=youtube_allow_initial_acceptance,
                )
                if slot is None:
                    schedule = schedule_metadata(
                        store, YOUTUBE_REFRESH_STATE_KEY, now,
                        error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                    )
                    return {"allowed": False, "error_code": "NOT_YET_ELIGIBLE",
                            "next_eligible_at": schedule.get("next_eligible_at")}
                reserved = reserve_source_slot(
                    store, YOUTUBE_REFRESH_STATE_KEY, now,
                    error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                    allow_initial_acceptance=youtube_allow_initial_acceptance,
                )
                if reserved is None:
                    schedule = schedule_metadata(
                        store, YOUTUBE_REFRESH_STATE_KEY, now,
                        error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
                    )
                    return {"allowed": False, "error_code": "NOT_YET_ELIGIBLE",
                            "next_eligible_at": schedule.get("next_eligible_at")}
            except AdmissionDenied as error:
                return {"allowed": False, "error_code": error.code}
            return {"allowed": True, "slot": reserved}

        def resolve_youtube_query_scopes(source_id, now, *, request_metadata=None):
            if source_id != YOUTUBE_SOURCE_ID:
                return None
            if youtube_manual_live:
                return select_youtube_query_scopes(
                    now=now, plan=DEFAULT_QUERY_PLAN,
                    max_queries=youtube_max_queries, mode=OWNER_MANUAL_LIVE,
                )
            if (isinstance(request_metadata, dict)
                    and request_metadata.get("manual_source_refresh")
                    == MANUAL_SOURCE_REFRESH_MARKER):
                return select_youtube_query_scopes(
                    now=now, plan=DEFAULT_QUERY_PLAN,
                    max_queries=youtube_max_queries, mode=AUTHENTICATED_MANUAL,
                )
            schedule = schedule_metadata(
                store, YOUTUBE_REFRESH_STATE_KEY, now,
                error_code="YOUTUBE_SCHEDULE_STATE_INVALID",
            )
            return _youtube_query_scopes_for_reserved_schedule(
                schedule, plan=DEFAULT_QUERY_PLAN, max_queries=youtube_max_queries,
            )

        youtube_collector = (GuardedQueryCollector(youtube_gateway, utcnow=utcnow)
                             if youtube_gateway is not None else None)
        # Google can spend three guarded 15-second attempts (discovery plus two
        # selective SERP checks). A 75-second source deadline leaves room for
        # quota checks and durable checkpoint commits under Vercel's 120-second
        # Function ceiling.
        google_bing_deadline_seconds = 75 if vercel_shared_live else 60
        youtube_deadline_seconds = 45 if vercel_shared_live else 60

        source_handlers = D5SourceHandlers(
            query_collectors={
                "google_web_serp": None,
                "bing_web_serp": None,
                "youtube_video_search": youtube_collector,
            },
            wikimedia=wiki,
            google_trends_handler=google_handler,
            bing_search_handler=bing_handler,
            plan=DEFAULT_QUERY_PLAN,
            limits=CollectionLimits(
                max_queries=1, max_pages_per_query=1, max_requests=3,
                max_retries_per_page=0, deadline_seconds=google_bing_deadline_seconds,
            ),
            observation_date=lambda: (
                utcnow().astimezone(timezone.utc) - timedelta(days=2)
            ).date(),
            shared_cache=cache,
            resolve_cache_grant=resolve_cache_grant,
            source_limits={YOUTUBE_SOURCE_ID: CollectionLimits(
                max_queries=youtube_max_queries,
                max_pages_per_query=1,
                max_requests=youtube_max_queries,
                max_retries_per_page=0,
                deadline_seconds=youtube_deadline_seconds,
                max_results=max(1, 50 // youtube_max_queries),
                result_byte_budget=MAX_YOUTUBE_BATCH_BYTES,
            )},
            resolve_provider_batch=resolve_youtube_provider_batch,
            resolve_query_scopes=resolve_youtube_query_scopes,
            max_wikimedia_date_attempts=3,
            include_wikimedia_transport_metrics=True,
            unavailable_mode="LIVE",
            youtube_query_mode=(OWNER_MANUAL_LIVE if youtube_manual_live else NORMAL_DEMO),
            force_youtube_refresh_once=youtube_force_fresh_test_once,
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
                GOOGLE_SOURCE_ID, BING_SOURCE_ID, WIKIMEDIA_SOURCE_ID, YOUTUBE_SOURCE_ID,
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
        facade.bing_candidate_loader = bing_candidate_loader
        facade.serpapi_account_budget = budget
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
        facade.normal_bing_live = bing_gateway is not None
        facade.normal_youtube_live = youtube_gateway is not None
        facade.google_account_quota_state = quota_state
        facade.google_capabilities = {
            "trends_discovery": "LIVE_CONFIGURED" if trends_gateway else "CACHE_ONLY",
            "rss_discovery": "LIVE_CONFIGURED" if rss_gateway else "NOT_CONFIGURED",
            "serp_verification": "LIVE_CONFIGURED" if serp_gateway else "NOT_CONFIGURED",
            "bing_serp_verification": "LIVE_CONFIGURED" if bing_gateway else "NOT_APPROVED",
            "account_api": quota_state["status"],
            "credential_status": credential_status,
            "local_serpapi_daily_budget": config.serpapi_daily_budget,
            "local_serpapi_monthly_budget": config.serpapi_monthly_budget,
            "cross_machine_reserve": (config.cross_machine_reserve
                                       if (vercel_shared_live or vercel_postgres_runtime) else 0),
            "serp_max_queries_per_batch": 2,
            "serp_pages_per_query": 1,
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
                (BING_SOURCE_ID, BING_REFRESH_STATE_KEY, allow_initial_bing_acceptance),
                (YOUTUBE_SOURCE_ID, YOUTUBE_REFRESH_STATE_KEY,
                 youtube_allow_initial_acceptance),
            ):
                if not (vercel_shared_live or vercel_postgres_runtime):
                    sources[source_id] = {
                        "status": "USER_TRIGGERED_ONLY",
                        "schedule_enforced": False,
                        "user_triggered_only": True,
                    }
                    continue
                if source_id == YOUTUBE_SOURCE_ID and youtube_manual_live:
                    sources[source_id] = {
                        "status": OWNER_MANUAL_LIVE,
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
                "youtube_runtime_mode": (
                    OWNER_MANUAL_LIVE if youtube_manual_live else NORMAL_DEMO
                ),
                "sources": sources,
            }
            if not (vercel_shared_live or vercel_postgres_runtime):
                return {"user_triggered_only": True, "sources": sources}
            return metadata

        facade.refresh_schedule_metadata = refresh_schedule_metadata

        facade.youtube_capabilities = {
            "provider": "YouTube Data API v3",
            "approval_status": ("APPROVED_FOR_LOCAL_RUNTIME"
                                if config.youtube_live_approved
                                else "PENDING_LIVE_APPROVAL"),
            "policy_status": "APPROVED" if config.youtube_policy_approved else "DRAFT",
            "policy_version": YOUTUBE_POLICY_VERSION,
            "policy_agreement_required": True,
            "live_host_status": youtube_host_status,
            "configuration_status": youtube_credential_status,
            "live_status": "LIVE_CONFIGURED" if youtube_gateway else "CACHE_ONLY",
            "data_mode": "LIVE",
            "keyword_extraction": "DISABLED_PENDING_POLICY_APPROVAL",
            "derived_metrics": "DISABLED_PENDING_POLICY_APPROVAL",
            "provider_quota_status": "UNKNOWN",
            "provider_quota_reason": "PROJECT_SPECIFIC_LIMITS_REQUIRE_GOOGLE_CLOUD_CONSOLE_EVIDENCE",
            "runtime_mode": OWNER_MANUAL_LIVE if youtube_manual_live else NORMAL_DEMO,
        }

        def capability_runtime_metadata(state_snapshot=None):
            """Read admission and provider quota data from one durable state snapshot."""
            if uses_postgres and postgres_live_block_reason is not None:
                return {
                    "admission_status": "UNAVAILABLE",
                    "operational_enabled": False,
                    "readiness_reason": postgres_live_block_reason,
                    "google": {"status": "UNAVAILABLE"},
                    "youtube": {"status": "UNAVAILABLE"},
                }
            pool_names = tuple(name for name in (
                "serpapi", "google_rss", "serpapi_google", "serpapi_bing",
                "youtube", "youtube_other",
            ) if name in policy.pools)
            source_ids = ((YOUTUBE_SOURCE_ID,)
                          if YOUTUBE_SOURCE_ID in policy.enabled_sources else ())
            try:
                runtime = admission.quota_runtime_snapshot(
                    pool_names, source_ids=source_ids, now=utcnow(),
                    **({"state_snapshot": state_snapshot[GOOGLE_STATE_KEY]}
                       if isinstance(state_snapshot, dict)
                       and GOOGLE_STATE_KEY in state_snapshot else {}),
                )
                unknown_quota_pools = (
                    admission.quota_unknown_pools(
                        source_ids=tuple(sorted(policy.enabled_sources)),
                        now=utcnow(),
                        **({"state_snapshot": state_snapshot[GOOGLE_STATE_KEY]}
                           if isinstance(state_snapshot, dict)
                           and GOOGLE_STATE_KEY in state_snapshot else {}),
                    ) if uses_postgres else ()
                )
                pools = runtime["pools"]
                google = {
                    "provider_account": quota_state.get("snapshot"),
                    "provider_account_status": quota_state.get("status", "NOT_CONFIGURED"),
                }
                for name in ("serpapi", "google_rss", "serpapi_google", "serpapi_bing"):
                    if name in pools:
                        google[name] = pools[name]
                youtube = {
                    "provider_quota": {
                        "status": "UNKNOWN",
                        "search_calls_per_day": None,
                        "other_method_units_per_day": None,
                        "reason": "PROJECT_SPECIFIC_LIMITS_REQUIRE_GOOGLE_CLOUD_CONSOLE_EVIDENCE",
                    },
                    "provider_timezone": "America/Los_Angeles",
                    "internal_monthly_timezone": "UTC",
                }
                if "youtube" in pools:
                    youtube["search"] = pools["youtube"]
                if "youtube_other" in pools:
                    youtube["other_methods"] = pools["youtube_other"]
                if YOUTUBE_SOURCE_ID in source_ids:
                    youtube["last_attempt_reserved_at"] = runtime[
                        "last_attempt_reserved_at"
                    ][YOUTUBE_SOURCE_ID]
                    youtube["last_provider_request_at"] = runtime[
                        "last_provider_request_at"
                    ][YOUTUBE_SOURCE_ID]
                return {
                    "admission_status": "AVAILABLE",
                    "operational_enabled": runtime["operational_enabled"],
                    "quota_unknown_pools": list(unknown_quota_pools),
                    "google": google,
                    "youtube": youtube,
                }
            except Exception:
                return {
                    "admission_status": "UNAVAILABLE",
                    "operational_enabled": False,
                    "google": {"status": "UNAVAILABLE"},
                    "youtube": {"status": "UNAVAILABLE"},
                }

        facade.capability_runtime_metadata = capability_runtime_metadata
        facade.google_quota_metadata = lambda: capability_runtime_metadata()["google"]
        facade.youtube_quota_metadata = lambda: capability_runtime_metadata()["youtube"]
        read_many = getattr(store, "read_many", None)
        if callable(read_many):
            def capability_metadata_snapshot():
                schedules = (
                    (GOOGLE_REFRESH_STATE_KEY, BING_REFRESH_STATE_KEY)
                    if youtube_manual_live else
                    (GOOGLE_REFRESH_STATE_KEY, BING_REFRESH_STATE_KEY,
                     YOUTUBE_REFRESH_STATE_KEY)
                )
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
        facade.youtube_retention_cleanup = (
            None if preserve_expired_data or uses_firestore else cleanup_youtube_data
        )
        yield facade
    finally:
        for resource in reversed(resources):
            try:
                await resource.aclose()
            except Exception:
                pass
