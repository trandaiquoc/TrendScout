"""Storage-independent shared admission and pre-attempt quota reservation.

The local Google LIVE Fetch can explicitly use it with SQLite, Firestore, or
PostgreSQL.
Its guarantees depend on a serializable durable store and a trustworthy,
bounded-skew server clock.
"""

import hashlib
import json
import re
import secrets
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from types import MappingProxyType
from typing import Mapping
from zoneinfo import ZoneInfo

from app.ports.atomic_state import AtomicStateStore
from app.sources.catalog import (
    BING_SOURCE_ID,
    GOOGLE_SOURCE_ID,
    LEGACY_GOOGLE_SERP_SOURCE_ID,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_SOURCE_ID,
)

SOURCE_POOLS = {
    WIKIMEDIA_SOURCE_ID: "wikimedia",
    GOOGLE_SOURCE_ID: "google_bigquery",
    BING_SOURCE_ID: "serpapi",
    YOUTUBE_SOURCE_ID: "youtube",
}
_POLICY_SOURCE_POOLS = {**SOURCE_POOLS, LEGACY_GOOGLE_SERP_SOURCE_ID: "serpapi"}
SOURCE_ALLOCATION_POOLS = {
    BING_SOURCE_ID: "serpapi_bing",
}
_POLICY_ALLOCATION_POOLS = {
    **SOURCE_ALLOCATION_POOLS,
    LEGACY_GOOGLE_SERP_SOURCE_ID: "serpapi_google",
}
YOUTUBE_OTHER_POOL = "youtube_other"
YOUTUBE_PROVIDER_TIMEZONE = ZoneInfo("America/Los_Angeles")
_NO_STATE_SNAPSHOT = object()
_KEY = re.compile(r"^[A-Za-z0-9._~-]{16,128}$")
_OWNER = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")
_JOB_ID = re.compile(r"^[a-f0-9]{32}$")
_MAX_TERMINAL_STATUS_RECEIPT_BYTES = 1_000_000
OWNER_FRESH_ACCEPTANCE_MARKER = "D6_FOUR_SOURCE_FRESH_V1"
MANUAL_SOURCE_REFRESH_MARKER = "VERCEL_OPERATOR_AUTHENTICATED_MANUAL_REFRESH_V1"
_CLOCK_REGRESSION_TOLERANCE = timedelta(seconds=5)
_INTERNAL_LEDGER_QUOTA_POOLS = frozenset({"google_rss"})


class AdmissionDenied(Exception):
    def __init__(self, code: str, *, diagnostic: dict | None = None):
        self.code = code
        self.diagnostic = diagnostic
        super().__init__(code)


@dataclass(frozen=True)
class PoolLimit:
    daily_requests: int
    monthly_requests: int
    daily_cost_units: int
    monthly_cost_units: int
    cost_per_attempt: int
    max_inflight: int = 2
    attempt_timeout_seconds: int = 30

    def __post_init__(self):
        values = (self.daily_requests, self.monthly_requests, self.daily_cost_units,
                  self.monthly_cost_units, self.cost_per_attempt, self.max_inflight,
                  self.attempt_timeout_seconds)
        if any(type(v) is not int or not 1 <= v <= 1_000_000 for v in values):
            raise ValueError("pool limits must be bounded positive integers")
        if self.max_inflight > 100 or self.attempt_timeout_seconds > 300:
            raise ValueError("pool concurrency and deadline must be bounded")


@dataclass(frozen=True)
class AdmissionPolicy:
    enabled_sources: frozenset[str]
    pools: Mapping[str, PoolLimit]
    plan_fingerprint: str
    source_allocations: Mapping[str, str] = field(default_factory=dict)
    max_starts_per_window: int = 3
    window_seconds: int = 3600
    cooldown_seconds: int = 60
    lease_seconds: int = 60
    max_attempts: int = 3
    max_job_seconds: int = 300
    receipt_seconds: int = 3600
    max_records: int = 512
    max_status_polls: int = 120
    enabled: bool = False

    def __post_init__(self):
        required_pools = ({_POLICY_SOURCE_POOLS[source] for source in self.enabled_sources
                           if source in _POLICY_SOURCE_POOLS}
                          if isinstance(self.enabled_sources, frozenset) else set())
        allocations = self.source_allocations
        if not isinstance(allocations, Mapping):
            raise ValueError("source quota allocations must be a mapping")
        allocation_pools = set(allocations.values())
        extra_pools = set(self.pools) - required_pools - allocation_pools
        if (type(self.enabled) is not bool or not isinstance(self.enabled_sources, frozenset)
                or not self.enabled_sources
                or not self.enabled_sources <= _POLICY_SOURCE_POOLS.keys()
                or not re.fullmatch(r"[a-f0-9]{64}", self.plan_fingerprint)
                or not required_pools <= set(self.pools)
                or extra_pools and any(
                    owner not in self.enabled_sources and not (
                        pool == "google_rss"
                        and LEGACY_GOOGLE_SERP_SOURCE_ID in self.enabled_sources
                    )
                    for pool, owner in {
                        "google_rss": GOOGLE_SOURCE_ID,
                        YOUTUBE_OTHER_POOL: YOUTUBE_SOURCE_ID,
                    }.items() if pool in extra_pools
                )
                or extra_pools - {"google_rss", YOUTUBE_OTHER_POOL}
                or any(source not in self.enabled_sources
                       or _POLICY_ALLOCATION_POOLS.get(source) != pool
                       or pool not in self.pools or pool == _POLICY_SOURCE_POOLS[source]
                       for source, pool in allocations.items())
                or len(allocation_pools) != len(allocations)
                or any(not isinstance(value, PoolLimit) for value in self.pools.values())):
            raise ValueError("invalid server-controlled admission policy")
        for value, lower, upper in ((self.max_starts_per_window, 1, 1000),
                                    (self.window_seconds, 1, 86400),
                                    (self.cooldown_seconds, 0, 86400),
                                    (self.lease_seconds, 1, 300),
                                    (self.max_attempts, 1, 10),
                                    (self.max_job_seconds, 1, 3600),
                                    (self.receipt_seconds, 1, 86400),
                                    (self.max_records, 1, 1000),
                                    (self.max_status_polls, 1, 1000)):
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError("invalid bounded admission limit")
        if self.receipt_seconds < self.max_job_seconds:
            raise ValueError("receipt retention must cover job lifetime")


def _utc(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone-aware server time required")
    return now.astimezone(timezone.utc)


def _parse(value: str) -> datetime:
    return _utc(datetime.fromisoformat(value))


class PublicAdmission:
    """Atomic coalescing, fencing and conservative shared quota accounting."""

    def __init__(self, store: AtomicStateStore, policy: AdmissionPolicy, *, state_key: str,
                 require_quota_evidence: bool = False,
                 enforce_quota_limits: bool = True):
        if not callable(getattr(store, "transact", None)):
            raise TypeError("atomic state store required")
        if (not isinstance(policy, AdmissionPolicy) or not _OWNER.fullmatch(state_key)
                or type(require_quota_evidence) is not bool
                or type(enforce_quota_limits) is not bool):
            raise ValueError("validated server policy and state key required")
        self.store, self.policy, self.state_key = store, policy, state_key
        self.require_quota_evidence = require_quota_evidence
        self.enforce_quota_limits = enforce_quota_limits
        self._pools = MappingProxyType(dict(policy.pools))
        self.policy_digest = self._policy_digest(policy)

    @staticmethod
    def _policy_digest(policy: AdmissionPolicy) -> str:
        config = asdict(policy)
        config["enabled_sources"] = sorted(policy.enabled_sources)
        config.pop("enabled")
        # Keep the established Google-only digest stable. Empty allocation
        # metadata did not exist in the persisted V1 policy document.
        if not config.get("source_allocations"):
            config.pop("source_allocations", None)
        return hashlib.sha256(json.dumps(
            config, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")).hexdigest()

    def migrate_bounded_quota_policy(self, previous_policy: AdmissionPolicy, *,
                                     authorization_note: str, now: datetime,
                                     allow_fetch_capacity_increase: bool = False,
                                     allow_job_lifetime_increase: bool = False,
                                     allow_source_retirement: bool = False,
                                     allow_google_bulk_budget_increase: bool = False,
                                     allow_historical_pool_retention: bool = False) -> dict:
        """Apply a narrow quota or Fetch-capacity increase without resetting state.

        This owner-invoked migration is deliberately narrow: all workflow,
        timing, concurrency, and non-SerpApi policy fields must stay identical.
        Existing usage, jobs, reservations, and start history are not reset.
        Retired source pools may remain as historical counters in the ledger.
        """
        now = _utc(now)
        if (not isinstance(previous_policy, AdmissionPolicy)
                or not isinstance(authorization_note, str)
                or not 12 <= len(authorization_note) <= 256
                or "\x00" in authorization_note
                or type(allow_fetch_capacity_increase) is not bool
                or type(allow_job_lifetime_increase) is not bool
                or type(allow_source_retirement) is not bool
                or type(allow_google_bulk_budget_increase) is not bool
                or type(allow_historical_pool_retention) is not bool):
            raise ValueError("previous policy and auditable owner authorization are required")
        previous_digest = self._policy_digest(previous_policy)
        previous_base, current_base = asdict(previous_policy), asdict(self.policy)
        previous_base["enabled_sources"] = sorted(previous_policy.enabled_sources)
        current_base["enabled_sources"] = sorted(self.policy.enabled_sources)
        previous_base.pop("enabled")
        current_base.pop("enabled")
        previous_pools, current_pools = previous_base.pop("pools"), current_base.pop("pools")
        previous_fetch_cap = previous_base.pop("max_starts_per_window")
        current_fetch_cap = current_base.pop("max_starts_per_window")
        previous_lifetime = previous_base.pop("max_job_seconds")
        current_lifetime = current_base.pop("max_job_seconds")
        previous_allocations = previous_base.pop("source_allocations", {})
        current_allocations = current_base.pop("source_allocations", {})
        previous_sources = set(previous_base.pop("enabled_sources"))
        current_sources = set(current_base.pop("enabled_sources"))
        added_bing_allocations = (
            not previous_allocations
            and current_allocations == {
                GOOGLE_SOURCE_ID: "serpapi_google", BING_SOURCE_ID: "serpapi_bing",
            }
            and current_sources - previous_sources == {BING_SOURCE_ID}
            and GOOGLE_SOURCE_ID in previous_sources
            and set(current_pools) - set(previous_pools)
            == {"serpapi_google", "serpapi_bing"}
        )
        added_youtube_source = (
            current_sources - previous_sources == {YOUTUBE_SOURCE_ID}
            and GOOGLE_SOURCE_ID in previous_sources
            and WIKIMEDIA_SOURCE_ID in previous_sources
            and previous_allocations == current_allocations
            and set(current_pools) - set(previous_pools)
            == {SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL}
        )
        added_bing_and_youtube = (
            not previous_allocations
            and current_allocations == {
                GOOGLE_SOURCE_ID: "serpapi_google", BING_SOURCE_ID: "serpapi_bing",
            }
            and current_sources - previous_sources == {BING_SOURCE_ID, YOUTUBE_SOURCE_ID}
            and GOOGLE_SOURCE_ID in previous_sources
            and WIKIMEDIA_SOURCE_ID in previous_sources
            and set(current_pools) - set(previous_pools) == {
                "serpapi_google", "serpapi_bing",
                SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL,
            }
        )
        retired_sources = previous_sources - current_sources
        retired_pools = set(previous_pools) - set(current_pools)
        expected_retired_pools = set()
        if BING_SOURCE_ID in retired_sources:
            expected_retired_pools.update({"serpapi_google", "serpapi_bing"})
        if YOUTUBE_SOURCE_ID in retired_sources:
            expected_retired_pools.update({
                SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL,
            })
        retired_allocations = (
            previous_allocations == {
                GOOGLE_SOURCE_ID: "serpapi_google", BING_SOURCE_ID: "serpapi_bing",
            }
            and BING_SOURCE_ID in retired_sources
            and not current_allocations
        ) or previous_allocations == current_allocations == {}
        retired_source_policy = (
            allow_source_retirement
            and bool(retired_sources)
            and retired_sources <= {BING_SOURCE_ID, YOUTUBE_SOURCE_ID}
            and current_sources <= previous_sources
            and retired_pools == expected_retired_pools
            and retired_allocations
            and previous_base == current_base
        )
        increased_fetch_capacity = (
            allow_fetch_capacity_increase
            and type(previous_fetch_cap) is int and type(current_fetch_cap) is int
            and current_fetch_cap > previous_fetch_cap
        )
        increased_job_lifetime = (
            allow_job_lifetime_increase
            and type(previous_lifetime) is int and type(current_lifetime) is int
            and current_lifetime > previous_lifetime
        )
        if (previous_base != current_base
                or previous_fetch_cap != current_fetch_cap and not increased_fetch_capacity
                or previous_lifetime != current_lifetime and not increased_job_lifetime
                or current_sources != previous_sources
                and not (added_bing_allocations or added_youtube_source
                         or added_bing_and_youtube or retired_source_policy)
                or previous_allocations != current_allocations
                and not (added_bing_allocations or added_bing_and_youtube
                         or retired_source_policy)
                or not (set(previous_pools) == set(current_pools)
                        or added_bing_allocations or added_youtube_source
                        or added_bing_and_youtube or retired_source_policy)):
            raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")

        changed_pools = []
        budget_fields = {
            "daily_requests", "monthly_requests", "daily_cost_units", "monthly_cost_units",
        }
        for name, old_values in previous_pools.items():
            if name not in current_pools:
                if not retired_source_policy or name not in expected_retired_pools:
                    raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
                changed_pools.append(f"retired:{name}")
                continue
            new_values = current_pools[name]
            if name != "serpapi" and not (
                    name == "google_bigquery" and allow_google_bulk_budget_increase):
                if old_values != new_values:
                    raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
                continue
            if set(old_values) != set(new_values):
                raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
            for limit_field, old_value in old_values.items():
                new_value = new_values[limit_field]
                if limit_field in budget_fields:
                    if new_value < old_value and not retired_source_policy:
                        raise AdmissionDenied("POLICY_MIGRATION_NOT_MONOTONIC")
                elif new_value != old_value:
                    raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
            if any(old_values[limit_field] != new_values[limit_field]
                   for limit_field in budget_fields):
                changed_pools.append(name)
        if added_bing_allocations or added_bing_and_youtube:
            changed_pools.append("source_allocations")
        if added_youtube_source or added_bing_and_youtube:
            changed_pools.extend(sorted({SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL}))
        if not changed_pools and not increased_fetch_capacity and not increased_job_lifetime:
            raise AdmissionDenied("POLICY_MIGRATION_NO_CHANGE")

        def operation(state):
            if (not state or state.get("schema") != 1
                    or state.get("policy_digest") != previous_digest):
                raise AdmissionDenied("POLICY_MISMATCH")
            if state.get("operational_enabled") is not True:
                raise AdmissionDenied("FEATURE_DISABLED")
            jobs, inflight = state.get("jobs"), state.get("inflight")
            quota = state.get("quota")
            if not isinstance(jobs, dict) or not isinstance(inflight, dict) or not isinstance(quota, dict):
                raise AdmissionDenied("STATE_INVALID")
            for job in jobs.values():
                if (isinstance(job, dict) and job.get("state") in {"QUEUED", "RUNNING"}
                        and _parse(job.get("expires_at", "1970-01-01T00:00:00+00:00")) > now):
                    raise AdmissionDenied("POLICY_MIGRATION_BUSY")
            for slot in inflight.values():
                if (isinstance(slot, dict)
                        and _parse(slot.get("expires_at", "1970-01-01T00:00:00+00:00")) > now):
                    raise AdmissionDenied("POLICY_MIGRATION_BUSY")
            migrated_quota = deepcopy(quota)
            if added_bing_allocations or added_bing_and_youtube:
                # The old policy enabled only Google SerpApi. Preserve its
                # current day/month usage under Google's new allocation while
                # retaining the provider-level shared counters unchanged.
                for window, suffix in (
                    ("day", now.strftime("%Y-%m-%d")),
                    ("month", now.strftime("%Y-%m")),
                ):
                    legacy = migrated_quota.get(
                        f"serpapi:{window}:{suffix}", {"requests": 0, "cost": 0}
                    )
                    if (not isinstance(legacy, dict)
                            or type(legacy.get("requests")) is not int
                            or type(legacy.get("cost")) is not int
                            or legacy["requests"] < 0 or legacy["cost"] < 0):
                        raise AdmissionDenied("STATE_INVALID")
                    limit = self._pools["serpapi_google"]
                    request_limit = limit.daily_requests if window == "day" else limit.monthly_requests
                    cost_limit = limit.daily_cost_units if window == "day" else limit.monthly_cost_units
                    if legacy["requests"] > request_limit or legacy["cost"] > cost_limit:
                        raise AdmissionDenied("POLICY_MIGRATION_QUOTA_INCOMPATIBLE")
                    migrated_quota[f"serpapi_google:{window}:{suffix}"] = dict(legacy)
            for key, usage in migrated_quota.items():
                if not isinstance(key, str) or not isinstance(usage, dict):
                    raise AdmissionDenied("STATE_INVALID")
                parts = key.split(":")
                allowed_pools = set(self._pools)
                historical_pools = {
                    "serpapi", "serpapi_google", "serpapi_bing", "youtube",
                    YOUTUBE_OTHER_POOL,
                }
                if allow_historical_pool_retention:
                    allowed_pools.update(historical_pools)
                if retired_source_policy:
                    allowed_pools.update(expected_retired_pools)
                if (len(parts) != 3 or parts[0] not in allowed_pools
                        or parts[1] not in {"day", "month", "cycle"}):
                    raise AdmissionDenied("STATE_INVALID")
                if parts[1] == "cycle":
                    try:
                        cycle_date = date.fromisoformat(parts[2])
                    except ValueError:
                        raise AdmissionDenied("STATE_INVALID") from None
                    if cycle_date.isoformat() != parts[2]:
                        raise AdmissionDenied("STATE_INVALID")
                elif parts[1] == "month":
                    try:
                        month_date = date.fromisoformat(f"{parts[2]}-01")
                    except ValueError:
                        raise AdmissionDenied("STATE_INVALID") from None
                    if month_date.strftime("%Y-%m") != parts[2]:
                        raise AdmissionDenied("STATE_INVALID")
                requests, cost = usage.get("requests"), usage.get("cost")
                if (type(requests) is not int or type(cost) is not int
                        or requests < 0 or cost < 0):
                    raise AdmissionDenied("STATE_INVALID")
                limit = (self._pools.get(parts[0])
                         or previous_policy.pools.get(parts[0]))
                if limit is None:
                    if allow_historical_pool_retention and parts[0] in historical_pools:
                        continue
                    raise AdmissionDenied("STATE_INVALID")
                request_limit = limit.daily_requests if parts[1] == "day" else limit.monthly_requests
                cost_limit = limit.daily_cost_units if parts[1] == "day" else limit.monthly_cost_units
                period, window = parts[1], parts[2]
                window_is_current = (
                    period == "day" and window == now.date().isoformat()
                    or period == "month" and window == now.strftime("%Y-%m")
                    or period == "cycle" and window >= now.date().isoformat()
                )
                if (window_is_current
                        and (requests > request_limit or cost > cost_limit)):
                    raise AdmissionDenied("POLICY_MIGRATION_QUOTA_INCOMPATIBLE")
            audit = state.get("policy_migration_audit", [])
            if not isinstance(audit, list) or len(audit) >= 32:
                raise AdmissionDenied("POLICY_MIGRATION_AUDIT_UNAVAILABLE")
            record = {
                "schema": 1,
                "at": now.isoformat(),
                "from_policy_digest": previous_digest,
                "to_policy_digest": self.policy_digest,
                "changed_pools": changed_pools,
                "changed_admission_limits": (
                    (["max_starts_per_window"] if increased_fetch_capacity else [])
                    + (["max_job_seconds"] if increased_job_lifetime else [])
                    + (["enabled_sources"]
                       if added_youtube_source or added_bing_and_youtube
                       or retired_source_policy else [])
                ),
                "authorization_note": authorization_note,
                "quota_preserved": True,
                "jobs_preserved": True,
                "reservations_preserved": True,
            }
            audit = [*audit, record]
            state["policy_digest"] = self.policy_digest
            state["quota"] = migrated_quota
            state["policy_migration_audit"] = audit
            return state, record

        return self.store.transact(self.state_key, operation)

    def migrate_legacy_google_bulk_cutover(self, previous_policy: AdmissionPolicy, *,
                                           authorization_note: str,
                                           now: datetime,
                                           allow_fetch_capacity_increase: bool = False) -> dict:
        """Retire the known four-source SERP ledger for the bulk Trends contract.

        Historical SerpApi/Bing/YouTube counters and completed job evidence stay
        in place. BigQuery receives a new UNKNOWN quota baseline; old SERP usage
        is never relabeled as BigQuery usage.
        """
        now = _utc(now)
        if (not isinstance(previous_policy, AdmissionPolicy)
                or not isinstance(authorization_note, str)
                or not 12 <= len(authorization_note) <= 256
                or "\x00" in authorization_note
                or type(allow_fetch_capacity_increase) is not bool):
            raise ValueError("previous policy and auditable owner authorization are required")

        previous_sources = previous_policy.enabled_sources
        retired_sources = previous_sources - {WIKIMEDIA_SOURCE_ID,
                                               LEGACY_GOOGLE_SERP_SOURCE_ID}
        expected_sources = {WIKIMEDIA_SOURCE_ID, LEGACY_GOOGLE_SERP_SOURCE_ID}
        if BING_SOURCE_ID in retired_sources:
            expected_sources.add(BING_SOURCE_ID)
        if YOUTUBE_SOURCE_ID in retired_sources:
            expected_sources.add(YOUTUBE_SOURCE_ID)
        expected_pools = {"wikimedia", "serpapi", "google_rss"}
        expected_allocations = {}
        retired_pools = {"serpapi"}
        if BING_SOURCE_ID in retired_sources:
            expected_pools.update({"serpapi_google", "serpapi_bing"})
            expected_allocations = {
                LEGACY_GOOGLE_SERP_SOURCE_ID: "serpapi_google",
                BING_SOURCE_ID: "serpapi_bing",
            }
            retired_pools.update({"serpapi_google", "serpapi_bing"})
        if YOUTUBE_SOURCE_ID in retired_sources:
            expected_pools.update({"youtube", YOUTUBE_OTHER_POOL})
            retired_pools.update({"youtube", YOUTUBE_OTHER_POOL})
        legacy_predecessor = (
            previous_sources == frozenset(expected_sources)
            and retired_sources <= {BING_SOURCE_ID, YOUTUBE_SOURCE_ID}
            and previous_policy.source_allocations == expected_allocations
            and set(previous_policy.pools) == expected_pools
        )
        if (not legacy_predecessor
                or self.policy.enabled_sources
                != frozenset({WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID})
                or self.policy.source_allocations
                or set(self.policy.pools) != {
                    "wikimedia", "google_bigquery", "google_rss",
                }
                or previous_policy.plan_fingerprint
                != "57f80bbd40ba13bed596f8f7e5fb30787f9cf5ea854cef32d9a4d5cf5713f5ac"
                or self.policy.plan_fingerprint
                == previous_policy.plan_fingerprint):
            raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")

        previous_base, current_base = asdict(previous_policy), asdict(self.policy)
        for base in (previous_base, current_base):
            base["enabled_sources"] = sorted(base["enabled_sources"])
        previous_capacity = previous_base.pop("max_starts_per_window")
        current_capacity = current_base.pop("max_starts_per_window")
        capacity_change_allowed = (
            previous_capacity == current_capacity
            or allow_fetch_capacity_increase
            and type(previous_capacity) is int and type(current_capacity) is int
            and current_capacity > previous_capacity
        )
        if not capacity_change_allowed:
            raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
        for base in (previous_base, current_base):
            for field_name in ("enabled", "enabled_sources", "pools",
                               "source_allocations", "plan_fingerprint"):
                base.pop(field_name, None)
        if previous_base != current_base:
            raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
        for pool_name in ("wikimedia", "google_rss"):
            if previous_policy.pools[pool_name] != self.policy.pools[pool_name]:
                raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")

        previous_digest = self._policy_digest(previous_policy)
        supported_pools = retired_pools | set(self.policy.pools)

        def operation(state):
            if (not state or state.get("schema") != 1
                    or state.get("policy_digest") != previous_digest):
                raise AdmissionDenied("POLICY_MISMATCH")
            if state.get("operational_enabled") is not True:
                raise AdmissionDenied("FEATURE_DISABLED")
            jobs, inflight, quota = (
                state.get("jobs"), state.get("inflight"), state.get("quota")
            )
            if (not isinstance(jobs, dict) or not isinstance(inflight, dict)
                    or not isinstance(quota, dict)):
                raise AdmissionDenied("STATE_INVALID")
            for job in jobs.values():
                if (isinstance(job, dict) and job.get("state") in {"QUEUED", "RUNNING"}
                        and _parse(job.get("expires_at", "1970-01-01T00:00:00+00:00")) > now):
                    raise AdmissionDenied("POLICY_MIGRATION_BUSY")
            for slot in inflight.values():
                if (isinstance(slot, dict)
                        and _parse(slot.get("expires_at", "1970-01-01T00:00:00+00:00")) > now):
                    raise AdmissionDenied("POLICY_MIGRATION_BUSY")

            for key, usage in quota.items():
                if not isinstance(key, str) or not isinstance(usage, dict):
                    raise AdmissionDenied("STATE_INVALID")
                parts = key.split(":")
                if (len(parts) != 3 or parts[0] not in supported_pools
                        or parts[1] not in {"day", "month", "cycle"}):
                    raise AdmissionDenied("STATE_INVALID")
                pool_name, period, window = parts
                if period == "cycle":
                    try:
                        valid_window = date.fromisoformat(window).isoformat() == window
                    except ValueError:
                        valid_window = False
                    if not valid_window or pool_name not in retired_pools:
                        raise AdmissionDenied("STATE_INVALID")
                elif period == "month":
                    try:
                        valid_window = date.fromisoformat(f"{window}-01").strftime("%Y-%m") == window
                    except ValueError:
                        valid_window = False
                    if not valid_window:
                        raise AdmissionDenied("STATE_INVALID")
                else:
                    try:
                        valid_window = date.fromisoformat(window).isoformat() == window
                    except ValueError:
                        valid_window = False
                    if not valid_window:
                        raise AdmissionDenied("STATE_INVALID")
                requests, cost = usage.get("requests"), usage.get("cost")
                if (type(requests) is not int or type(cost) is not int
                        or requests < 0 or cost < 0):
                    raise AdmissionDenied("STATE_INVALID")
                limit = (previous_policy.pools.get(pool_name)
                         or self.policy.pools.get(pool_name))
                if limit is None:
                    raise AdmissionDenied("STATE_INVALID")
                request_limit = (
                    limit.monthly_requests if period in {"month", "cycle"}
                    else limit.daily_requests
                )
                cost_limit = (
                    limit.monthly_cost_units if period in {"month", "cycle"}
                    else limit.daily_cost_units
                )
                window_is_current = (
                    period == "day" and window == now.date().isoformat()
                    or period == "month" and window == now.strftime("%Y-%m")
                    or period == "cycle" and window >= now.date().isoformat()
                )
                if (window_is_current
                        and (requests > request_limit or cost > cost_limit)):
                    raise AdmissionDenied("POLICY_MIGRATION_QUOTA_INCOMPATIBLE")
                if pool_name == "google_bigquery" and (requests or cost):
                    raise AdmissionDenied("POLICY_MIGRATION_QUOTA_INCOMPATIBLE")

            # Older local ledgers predate both optional metadata fields. Their
            # historical counters and jobs remain authoritative; seed only an
            # empty audit/verification structure, then explicitly record the
            # new BigQuery baseline as UNKNOWN below.
            audit = state.get("policy_migration_audit", [])
            verifications = state.get("quota_verification", {})
            if (not isinstance(audit, list) or len(audit) >= 32
                    or not isinstance(verifications, dict)):
                raise AdmissionDenied("POLICY_MIGRATION_AUDIT_UNAVAILABLE")
            if "google_bigquery" in verifications:
                raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
            record = {
                "schema": 1,
                "at": now.isoformat(),
                "from_policy_digest": previous_digest,
                "to_policy_digest": self.policy_digest,
                "migration_kind": "GOOGLE_TRENDS_BULK_SOURCE_CUTOVER_V1",
                "authorization_note": authorization_note,
                "retired_sources": sorted(previous_policy.enabled_sources
                                           - self.policy.enabled_sources),
                "retired_quota_pools": sorted(retired_pools),
                "historical_quota_preserved": True,
                "previous_fetch_capacity": previous_capacity,
                "current_fetch_capacity": current_capacity,
                "fetch_capacity_increased": current_capacity > previous_capacity,
                "jobs_preserved": True,
                "reservations_preserved": True,
                "bigquery_quota_baseline": "UNKNOWN",
            }
            verifications["google_bigquery"] = {
                "daily": {"window": f"google_bigquery:day:{now.date().isoformat()}",
                          "status": "UNKNOWN"},
                "monthly": {"window": f"google_bigquery:month:{now:%Y-%m}",
                            "status": "UNKNOWN"},
            }
            state["policy_digest"] = self.policy_digest
            state["policy_migration_audit"] = [*audit, record]
            state["quota_verification"] = verifications
            return state, record

        return self.store.transact(self.state_key, operation)

    def migrate_unobserved_policy_state(self, *, authorization_note: str,
                                        now: datetime) -> dict:
        """Rebind a blank ledger while retaining UNKNOWN provider quota status.

        This is safe only before any job, reservation, idempotency key, start,
        or quota counter exists and while every recorded quota window remains
        UNKNOWN. It changes the policy digest without treating unknown usage as
        zero or authorizing a paid request.
        """
        now = _utc(now)
        if (not isinstance(authorization_note, str)
                or not 12 <= len(authorization_note) <= 256
                or "\x00" in authorization_note):
            raise ValueError("auditable owner authorization is required")

        def operation(state):
            if not isinstance(state, dict) or state.get("schema") != 1:
                raise AdmissionDenied("STATE_INVALID")
            if state.get("policy_digest") == self.policy_digest:
                return state, {"migrated": False, "reason": "ALREADY_CURRENT"}
            if (state.get("operational_enabled") is not True
                    or any(state.get(name) != empty for name, empty in (
                        ("jobs", {}), ("keys", {}), ("inflight", {}),
                        ("quota", {}), ("starts", []),
                    ))):
                raise AdmissionDenied("POLICY_MIGRATION_UNSAFE")
            verification = state.get("quota_verification")
            if not isinstance(verification, dict):
                raise AdmissionDenied("POLICY_MIGRATION_UNSAFE")
            for pool_state in verification.values():
                if (not isinstance(pool_state, dict)
                        or any(not isinstance(window, dict)
                               or window.get("status") != "UNKNOWN"
                               or window.get("evidence_source") is not None
                               or window.get("verified_at") is not None
                               for window in pool_state.values())):
                    raise AdmissionDenied("POLICY_MIGRATION_UNSAFE")
            audit = state.get("policy_migration_audit", [])
            if not isinstance(audit, list) or len(audit) >= 32:
                raise AdmissionDenied("POLICY_MIGRATION_AUDIT_UNAVAILABLE")
            previous_digest = state.get("policy_digest")
            if not isinstance(previous_digest, str):
                raise AdmissionDenied("STATE_INVALID")
            record = {
                "schema": 1,
                "at": now.isoformat(),
                "from_policy_digest": previous_digest,
                "to_policy_digest": self.policy_digest,
                "authorization_note": authorization_note,
                "quota_counters_preserved": True,
                "unknown_quota_status_preserved": True,
                "jobs_preserved": True,
                "reservations_preserved": True,
            }
            state["policy_digest"] = self.policy_digest
            state["policy_migration_audit"] = [*audit, record]
            return state, {"migrated": True, **record}

        return self.store.transact(self.state_key, operation)

    def migrate_legacy_google_live_policy(self, previous_policy: AdmissionPolicy, *,
                                          authorization_note: str,
                                          now: datetime) -> dict:
        """Upgrade the known pre-Bing Google ledger without discarding usage.

        The migration preserves the legacy Google/RSS counters and only accepts
        destination limits that can contain every recorded counter.
        """
        now = _utc(now)
        if (not isinstance(previous_policy, AdmissionPolicy)
                or not isinstance(authorization_note, str)
                or not 12 <= len(authorization_note) <= 256
                or "\x00" in authorization_note):
            raise ValueError("previous policy and auditable owner authorization are required")

        previous_digest = self._policy_digest(previous_policy)
        previous_base, current_base = asdict(previous_policy), asdict(self.policy)
        previous_base["enabled_sources"] = sorted(previous_policy.enabled_sources)
        current_base["enabled_sources"] = sorted(self.policy.enabled_sources)
        previous_base.pop("enabled")
        current_base.pop("enabled")
        previous_pools = previous_base.pop("pools")
        current_pools = current_base.pop("pools")
        previous_fetch_cap = previous_base.pop("max_starts_per_window")
        current_fetch_cap = current_base.pop("max_starts_per_window")
        previous_allocations = previous_base.pop("source_allocations", {})
        current_allocations = current_base.pop("source_allocations", {})
        previous_sources = set(previous_base.pop("enabled_sources"))
        current_sources = set(current_base.pop("enabled_sources"))

        legacy_sources = {WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID}
        expected_allocations = {}
        added_pools = set(current_pools) - set(previous_pools)
        if (previous_sources != legacy_sources
                or previous_allocations
                or current_sources != legacy_sources
                or current_allocations != expected_allocations
                or set(previous_pools) != {"wikimedia", "serpapi", "google_rss"}
                or added_pools
                or current_fetch_cap < previous_fetch_cap
                or previous_base != current_base):
            raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")

        budget_fields = {
            "daily_requests", "monthly_requests", "daily_cost_units", "monthly_cost_units",
        }
        for name, old_values in previous_pools.items():
            new_values = current_pools[name]
            if set(old_values) != set(new_values):
                raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")
            for field_name, old_value in old_values.items():
                if field_name not in budget_fields and new_values[field_name] != old_value:
                    raise AdmissionDenied("POLICY_MIGRATION_SCOPE_INVALID")

        def operation(state):
            if (not state or state.get("schema") != 1
                    or state.get("policy_digest") != previous_digest):
                raise AdmissionDenied("POLICY_MISMATCH")
            if state.get("operational_enabled") is not True:
                raise AdmissionDenied("FEATURE_DISABLED")
            jobs, inflight, quota = (
                state.get("jobs"), state.get("inflight"), state.get("quota")
            )
            if not isinstance(jobs, dict) or not isinstance(inflight, dict) or not isinstance(quota, dict):
                raise AdmissionDenied("STATE_INVALID")
            for job in jobs.values():
                if (isinstance(job, dict) and job.get("state") in {"QUEUED", "RUNNING"}
                        and _parse(job.get("expires_at", "1970-01-01T00:00:00+00:00")) > now):
                    raise AdmissionDenied("POLICY_MIGRATION_BUSY")
            for slot in inflight.values():
                if (isinstance(slot, dict)
                        and _parse(slot.get("expires_at", "1970-01-01T00:00:00+00:00")) > now):
                    raise AdmissionDenied("POLICY_MIGRATION_BUSY")

            migrated_quota = deepcopy(quota)
            for key, usage in tuple(migrated_quota.items()):
                if not isinstance(key, str) or not isinstance(usage, dict):
                    raise AdmissionDenied("STATE_INVALID")
                parts = key.split(":")
                if (len(parts) != 3 or parts[0] not in self._pools
                        or parts[1] not in {"day", "month", "cycle"}):
                    raise AdmissionDenied("STATE_INVALID")
                if parts[1] == "cycle":
                    try:
                        cycle_date = date.fromisoformat(parts[2])
                    except ValueError:
                        raise AdmissionDenied("STATE_INVALID") from None
                    if cycle_date.isoformat() != parts[2]:
                        raise AdmissionDenied("STATE_INVALID")
                elif parts[1] == "month":
                    try:
                        month_date = date.fromisoformat(f"{parts[2]}-01")
                    except ValueError:
                        raise AdmissionDenied("STATE_INVALID") from None
                    if month_date.strftime("%Y-%m") != parts[2]:
                        raise AdmissionDenied("STATE_INVALID")
                elif parts[1] == "day":
                    try:
                        day = date.fromisoformat(parts[2])
                    except ValueError:
                        raise AdmissionDenied("STATE_INVALID") from None
                    if day.isoformat() != parts[2]:
                        raise AdmissionDenied("STATE_INVALID")
                requests, cost = usage.get("requests"), usage.get("cost")
                if (type(requests) is not int or type(cost) is not int
                        or requests < 0 or cost < 0):
                    raise AdmissionDenied("STATE_INVALID")
                limit = self._pools[parts[0]]
                request_limit = limit.daily_requests if parts[1] == "day" else limit.monthly_requests
                cost_limit = limit.daily_cost_units if parts[1] == "day" else limit.monthly_cost_units
                if requests > request_limit or cost > cost_limit:
                    raise AdmissionDenied("POLICY_MIGRATION_QUOTA_INCOMPATIBLE")


            audit = state.get("policy_migration_audit", [])
            if not isinstance(audit, list) or len(audit) >= 32:
                raise AdmissionDenied("POLICY_MIGRATION_AUDIT_UNAVAILABLE")
            changed_pools = sorted(
                name for name, old_values in previous_pools.items()
                if old_values != asdict(self._pools[name])
            )
            changed_limits = []
            if previous_fetch_cap != current_fetch_cap:
                changed_limits.append("max_starts_per_window")
            if previous_sources != current_sources:
                changed_limits.append("enabled_sources")
            record = {
                "schema": 1,
                "at": now.isoformat(),
                "from_policy_digest": previous_digest,
                "to_policy_digest": self.policy_digest,
                "changed_pools": changed_pools,
                "changed_admission_limits": changed_limits,
                "migration_kind": "LEGACY_GOOGLE_BULK_POLICY_V1",
                "authorization_note": authorization_note,
                "quota_preserved": True,
                "jobs_preserved": True,
                "reservations_preserved": True,
            }
            state["policy_digest"] = self.policy_digest
            state["quota"] = migrated_quota
            state["policy_migration_audit"] = [*audit, record]
            return state, record

        return self.store.transact(self.state_key, operation)

    def _transaction(self, fn):
        def mutate(state):
            if not state:
                state = {"schema": 1, "policy_digest": self.policy_digest,
                         "operational_enabled": self.policy.enabled,
                         "jobs": {}, "keys": {}, "starts": [], "quota": {}, "inflight": {}}
            if state.get("schema") != 1:
                raise AdmissionDenied("STATE_VERSION_UNSUPPORTED")
            if state.get("policy_digest") != self.policy_digest:
                raise AdmissionDenied("POLICY_MISMATCH")
            if not self.policy.enabled or state.get("operational_enabled") is not True:
                raise AdmissionDenied("FEATURE_DISABLED")
            return state, fn(state)
        return self.store.transact(self.state_key, mutate)

    def _quota_window_keys(self, state, pool_name: str, now: datetime):
        day = self._quota_day(pool_name, now).isoformat()
        daily_key = f"{pool_name}:day:{day}"
        uses_provider_cycle = (
            pool_name == "serpapi" or pool_name in self.policy.source_allocations.values()
        ) and (self.require_quota_evidence or bool(self.policy.source_allocations)
               or state.get("serpapi_cycle_ends_at") is not None)
        if uses_provider_cycle:
            cycle_end = state.get("serpapi_cycle_ends_at")
            try:
                cycle_date = date.fromisoformat(cycle_end) if cycle_end else None
            except (TypeError, ValueError):
                cycle_date = None
            if (cycle_date is None or cycle_date.isoformat() != cycle_end
                    or cycle_date < now.date()):
                raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
            monthly_key = f"{pool_name}:cycle:{cycle_end}"
        else:
            monthly_key = f"{pool_name}:month:{now.strftime('%Y-%m')}"
        return daily_key, monthly_key

    @staticmethod
    def _quota_window_start(pool_name: str, period: str, window_key: str):
        """Parse the start of a known daily or calendar-month quota window."""
        if period == "daily":
            prefix = f"{pool_name}:day:"
            if not window_key.startswith(prefix):
                return None
            value = window_key.removeprefix(prefix)
            try:
                day = date.fromisoformat(value)
            except ValueError:
                return None
            if day.isoformat() != value:
                return None
            zone = (YOUTUBE_PROVIDER_TIMEZONE
                    if pool_name in {SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL}
                    else timezone.utc)
            return datetime.combine(day, datetime.min.time(), tzinfo=zone).astimezone(timezone.utc)
        if period == "monthly":
            prefix = f"{pool_name}:month:"
            if not window_key.startswith(prefix):
                return None
            value = window_key.removeprefix(prefix)
            try:
                month = date.fromisoformat(f"{value}-01")
            except ValueError:
                return None
            if month.strftime("%Y-%m") != value:
                return None
            return datetime.combine(month, datetime.min.time(), tzinfo=timezone.utc)
        return None

    def _can_rollover_quota_window(self, state, pool_name: str, period: str,
                                   previous: Mapping, window_key: str,
                                   now: datetime) -> bool:
        """Prove an empty new internal window after the PostgreSQL quota cutover.

        LIVE attempts are fail-closed while their window is UNKNOWN and all
        PostgreSQL attempts reserve the same key transactionally. Therefore a
        window that starts after this ledger became authoritative has exact zero
        application usage until its first reservation. Provider billing cycles
        are excluded: those require provider evidence, not a calendar inference.
        """
        if (period == "monthly"
                and (pool_name == "serpapi"
                     or pool_name in self.policy.source_allocations.values())):
            return False
        started = state.get("quota_management_started_at")
        try:
            started_at = _parse(started)
        except (TypeError, ValueError):
            return False
        window_start = self._quota_window_start(pool_name, period, window_key)
        previous_key = previous.get("window")
        previous_start = (self._quota_window_start(pool_name, period, previous_key)
                          if isinstance(previous_key, str) else None)
        quota = state.get("quota")
        return (
            window_start is not None
            and window_start > started_at
            and window_start <= now
            and previous_start is not None
            and previous_start < window_start
            and isinstance(quota, dict)
            and window_key not in quota
        )

    def serpapi_account_evidence_needed(self, *, now: datetime) -> bool:
        """Whether PostgreSQL still needs a provider Account API observation."""
        snapshot = self.quota_snapshot("serpapi", now=_utc(now))
        return (snapshot["monthly"].get("status") != "VERIFIED"
                or snapshot.get("billing_cycle_status") == "UNKNOWN")

    @staticmethod
    def _quota_window_status(state, pool_name: str, period: str, window_key: str | None):
        if window_key is None:
            return "UNKNOWN"
        verifications = state.get("quota_verification")
        pool_state = verifications.get(pool_name) if isinstance(verifications, dict) else None
        period_state = pool_state.get(period) if isinstance(pool_state, dict) else None
        if not isinstance(period_state, dict) or period_state.get("window") != window_key:
            return "UNKNOWN"
        if period_state.get("status") != "VERIFIED":
            return "UNKNOWN"
        evidence_at, evidence_source = (
            period_state.get("verified_at"), period_state.get("evidence_source")
        )
        try:
            _parse(evidence_at)
        except (TypeError, ValueError):
            raise AdmissionDenied("STATE_INVALID") from None
        if (not isinstance(evidence_source, str)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{1,63}", evidence_source)):
            raise AdmissionDenied("STATE_INVALID")
        quota = state.get("quota")
        if not isinstance(quota, dict) or window_key not in quota:
            return "UNKNOWN"
        usage = quota[window_key]
        if (not isinstance(usage, dict)
                or type(usage.get("requests")) is not int
                or type(usage.get("cost")) is not int
                or usage["requests"] < 0 or usage["cost"] < 0):
            raise AdmissionDenied("STATE_INVALID")
        return "VERIFIED"

    @staticmethod
    def _store_quota_window_evidence(state, pool_name: str, period: str,
                                     window_key: str, requests: int, cost: int,
                                     evidence_source: str, now: datetime) -> None:
        quota = state.get("quota")
        verifications = state.get("quota_verification")
        pool_state = verifications.get(pool_name) if isinstance(verifications, dict) else None
        if not isinstance(quota, dict) or not isinstance(pool_state, dict):
            raise AdmissionDenied("STATE_INVALID")
        current = quota.get(window_key)
        if current is not None and (
                not isinstance(current, dict)
                or type(current.get("requests")) is not int
                or type(current.get("cost")) is not int
                or current["requests"] < 0 or current["cost"] < 0):
            raise AdmissionDenied("STATE_INVALID")
        if (current is not None
                and (requests < current["requests"] or cost < current["cost"])):
            raise AdmissionDenied("QUOTA_EVIDENCE_REGRESSION")
        quota[window_key] = {"requests": requests, "cost": cost}
        pool_state[period] = {
            "window": window_key,
            "status": "VERIFIED",
            "evidence_source": evidence_source,
            "verified_at": now.isoformat(),
        }

    def initialize_operational_state(self, *, now: datetime) -> dict:
        """Create or complete only PostgreSQL admission metadata, fail-closed.

        Missing quota counters stay absent. The verifier records UNKNOWN for
        current windows until an exact ledger or provider observation proves
        their usage; existing jobs, leases, fences, cooldowns and counters are
        retained byte-for-byte at the value level.
        """
        now = _utc(now)

        def initialize(state):
            if not state:
                state = {
                    "schema": 1,
                    "policy_digest": self.policy_digest,
                    "operational_enabled": self.policy.enabled,
                    "jobs": {},
                    "keys": {},
                    "starts": [],
                    "quota": {},
                    "inflight": {},
                    "quota_verification": {},
                    "quota_management_started_at": now.isoformat(),
                }
            elif (state.get("schema") != 1
                  or state.get("policy_digest") != self.policy_digest):
                raise AdmissionDenied("POLICY_MISMATCH")

            for name in ("jobs", "keys", "quota", "inflight"):
                if not isinstance(state.get(name), dict):
                    raise AdmissionDenied("STATE_INVALID")
            if (not isinstance(state.get("starts"), list)
                    or type(state.get("operational_enabled")) is not bool):
                raise AdmissionDenied("STATE_INVALID")
            verifications = state.get("quota_verification")
            if verifications is None:
                verifications = {}
                state["quota_verification"] = verifications
            if not isinstance(verifications, dict):
                raise AdmissionDenied("STATE_INVALID")
            management_started = state.get("quota_management_started_at")
            if management_started is None:
                # Existing DB03 state predates this marker. This first
                # PostgreSQL initialization is the operational cutover point.
                state["quota_management_started_at"] = now.isoformat()
            else:
                try:
                    _parse(management_started)
                except (TypeError, ValueError):
                    raise AdmissionDenied("STATE_INVALID") from None

            for pool_name in self._pools:
                daily_key = f"{pool_name}:day:{self._quota_day(pool_name, now).isoformat()}"
                try:
                    _, monthly_key = self._quota_window_keys(state, pool_name, now)
                except AdmissionDenied as exc:
                    if exc.code != "QUOTA_CYCLE_UNKNOWN":
                        raise
                    monthly_key = None
                pool_state = verifications.setdefault(pool_name, {})
                if not isinstance(pool_state, dict):
                    raise AdmissionDenied("STATE_INVALID")
                for period, key in (("daily", daily_key), ("monthly", monthly_key)):
                    current = pool_state.get(period)
                    if current is None:
                        pool_state[period] = {"window": key, "status": "UNKNOWN"}
                    elif not isinstance(current, dict):
                        raise AdmissionDenied("STATE_INVALID")
                    elif current.get("status") not in {"UNKNOWN", "VERIFIED"}:
                        raise AdmissionDenied("STATE_INVALID")
                    elif current.get("window") != key:
                        if (key is not None
                                and self._can_rollover_quota_window(
                                    state, pool_name, period, current, key, now
                                )):
                            self._store_quota_window_evidence(
                                state, pool_name, period, key, 0, 0,
                                "postgres_period_rollover", now,
                            )
                        else:
                            pool_state[period] = {"window": key, "status": "UNKNOWN"}
                    elif current.get("status") == "VERIFIED":
                        evidence_at = current.get("verified_at")
                        evidence_source = current.get("evidence_source")
                        if (not isinstance(evidence_at, str)
                                or not isinstance(evidence_source, str)
                                or key not in state["quota"]):
                            raise AdmissionDenied("STATE_INVALID")

            if self.require_quota_evidence:
                for pool_name in _INTERNAL_LEDGER_QUOTA_POOLS & self._pools.keys():
                    limit = self._pools[pool_name]
                    pool_state = verifications[pool_name]
                    for period, request_cap, cost_cap in (
                            ("daily", limit.daily_requests, limit.daily_cost_units),
                            ("monthly", limit.monthly_requests, limit.monthly_cost_units)):
                        current = pool_state[period]
                        key = current.get("window")
                        if (current.get("status") == "VERIFIED"
                                or not isinstance(key, str)):
                            continue
                        usage = state["quota"].get(key, {"requests": 0, "cost": 0})
                        if not isinstance(usage, dict):
                            raise AdmissionDenied("QUOTA_EVIDENCE_INVALID")
                        requests, cost = usage.get("requests"), usage.get("cost")
                        if (type(requests) is not int or type(cost) is not int
                                or requests < 0 or cost < 0
                                or requests > request_cap or cost > cost_cap):
                            raise AdmissionDenied("QUOTA_EVIDENCE_INVALID")
                        # This pool counts only TrendScout's durable RSS attempts.
                        # It does not represent a provider-wide quota or billing meter.
                        self._store_quota_window_evidence(
                            state, pool_name, period, key, requests, cost,
                            "trendscout_guarded_ledger_v1", now,
                        )

            # Existing counters without matching verification remain preserved
            # but cannot be used as proof that the ledger is complete.
            return state, state

        return self.store.transact(self.state_key, initialize)

    def record_quota_window_evidence(self, pool_name: str, period: str, *,
                                     requests: int, cost: int, evidence_source: str,
                                     now: datetime) -> None:
        """Persist exact, window-scoped quota evidence without lowering usage."""
        now = _utc(now)
        if (pool_name not in self._pools or period not in {"daily", "monthly"}
                or type(requests) is not int or not 0 <= requests <= 1_000_000
                or type(cost) is not int or not 0 <= cost <= 1_000_000
                or not isinstance(evidence_source, str)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{1,63}", evidence_source)):
            raise AdmissionDenied("QUOTA_EVIDENCE_INVALID")

        def record(state):
            nonlocal now
            now = self._guard_clock(state, now)
            daily_key, monthly_key = self._quota_window_keys(state, pool_name, now)
            key = daily_key if period == "daily" else monthly_key
            self._store_quota_window_evidence(
                state, pool_name, period, key, requests, cost,
                evidence_source, now,
            )

        self._transaction(record)

    def quota_unknown_pools(self, *, source_ids, now: datetime,
                            state_snapshot=_NO_STATE_SNAPSHOT) -> tuple[str, ...]:
        """Return source quota pools lacking exact current-window evidence."""
        now = _utc(now)
        if (not isinstance(source_ids, (tuple, list)) or not source_ids
                or any(source not in self.policy.enabled_sources for source in source_ids)
                or len(source_ids) != len(set(source_ids))):
            raise ValueError("unique enabled sources required")
        def inspect(state):
            if (not state or state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest):
                raise AdmissionDenied("STATE_INVALID")
            return state, self._unknown_quota_pools_for_state(state, source_ids, now)

        if state_snapshot is not _NO_STATE_SNAPSHOT:
            if not isinstance(state_snapshot, dict):
                raise AdmissionDenied("STATE_INVALID")
            return inspect(state_snapshot)[1]
        return self.store.transact(self.state_key, inspect)

    def _unknown_quota_pools_for_state(self, state, source_ids, now):
        required = set()
        for source_id in source_ids:
            required.add(SOURCE_POOLS[source_id])
            allocation = self.policy.source_allocations.get(source_id)
            if allocation:
                required.add(allocation)
            if (source_id == YOUTUBE_SOURCE_ID
                    and YOUTUBE_OTHER_POOL in self._pools):
                # This source composes search.list and videos.list requests;
                # require evidence for both provider quota buckets up front.
                required.add(YOUTUBE_OTHER_POOL)
        unknown = []
        for pool_name in sorted(required):
            try:
                daily_key, monthly_key = self._quota_window_keys(state, pool_name, now)
            except AdmissionDenied as exc:
                if exc.code == "QUOTA_CYCLE_UNKNOWN":
                    unknown.append(pool_name)
                    continue
                raise
            if (self._quota_window_status(state, pool_name, "daily", daily_key)
                    != "VERIFIED"
                    or self._quota_window_status(state, pool_name, "monthly", monthly_key)
                    != "VERIFIED"):
                unknown.append(pool_name)
        return tuple(unknown)

    def _pool_name(self, source_id: str, pool_name: str | None = None) -> str:
        if source_id not in self.policy.enabled_sources:
            raise AdmissionDenied("SOURCE_OR_ATTEMPT_INVALID")
        selected = SOURCE_POOLS[source_id] if pool_name is None else pool_name
        if (selected not in self._pools
                or selected != SOURCE_POOLS[source_id]
                and not (source_id == GOOGLE_SOURCE_ID and selected == "google_rss")
                and not (source_id == YOUTUBE_SOURCE_ID and selected == YOUTUBE_OTHER_POOL)):
            raise AdmissionDenied("SOURCE_POOL_NOT_ENABLED")
        return selected

    def max_attempt_seconds(self, source_id: str, pool_name: str | None = None) -> int:
        return self._pools[self._pool_name(source_id, pool_name)].attempt_timeout_seconds

    def operationally_enabled(self) -> bool:
        """Read the server-owned kill switch for public capability reporting."""
        if not self.policy.enabled:
            return False
        def operation(state):
            if not state:
                return {}, True
            if (state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest):
                return state, False
            return state, state.get("operational_enabled") is True
        return self.store.transact(self.state_key, operation)

    def last_attempt_reserved_at(self, source_id: str) -> str | None:
        """Read the latest durable pre-request reservation time for one source."""
        if source_id not in self.policy.enabled_sources:
            raise ValueError("configured source required")

        def read(state):
            if not state:
                return state, None
            if (state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest):
                raise AdmissionDenied("STATE_INVALID")
            values = state.get("last_attempt_reserved_at", {})
            if not isinstance(values, dict):
                raise AdmissionDenied("STATE_INVALID")
            value = values.get(source_id)
            if value is None:
                return state, None
            if not isinstance(value, str):
                raise AdmissionDenied("STATE_INVALID")
            try:
                parsed = _parse(value)
            except (TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None
            return state, parsed.isoformat()

        return self.store.transact(self.state_key, read)

    def last_provider_request_at(self, source_id: str) -> str | None:
        """Read the latest timestamp at which a guarded request was dispatched."""
        if source_id not in self.policy.enabled_sources:
            raise ValueError("configured source required")

        def read(state):
            if not state:
                return state, None
            if (state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest):
                raise AdmissionDenied("STATE_INVALID")
            values = state.get("last_provider_request_at", {})
            if not isinstance(values, dict):
                raise AdmissionDenied("STATE_INVALID")
            value = values.get(source_id)
            if value is None:
                return state, None
            if not isinstance(value, str):
                raise AdmissionDenied("STATE_INVALID")
            try:
                parsed = _parse(value)
            except (TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None
            return state, parsed.isoformat()

        return self.store.transact(self.state_key, read)

    @staticmethod
    def _serpapi_unattributed_usage(state, cycle_end: str | None) -> dict:
        """Read external provider usage reserved only against the shared pool."""
        zero = {"requests": 0, "cost": 0}
        value = state.get("serpapi_account_usage_unattributed")
        if value is None:
            return zero
        if not isinstance(value, dict):
            raise AdmissionDenied("STATE_INVALID")
        recorded_cycle = value.get("cycle_ends_at")
        requests, cost = value.get("requests"), value.get("cost")
        try:
            parsed_cycle = date.fromisoformat(recorded_cycle)
        except (TypeError, ValueError):
            raise AdmissionDenied("STATE_INVALID") from None
        if (parsed_cycle.isoformat() != recorded_cycle
                or type(requests) is not int or requests < 0
                or type(cost) is not int or cost < 0):
            raise AdmissionDenied("STATE_INVALID")
        if recorded_cycle != cycle_end:
            return zero
        return {"requests": requests, "cost": cost}

    def quota_runtime_snapshot(self, pool_names, *, source_ids=(), now: datetime,
                               state_snapshot=_NO_STATE_SNAPSHOT) -> dict:
        """Read quota usage and provider-attempt times from one durable state snapshot."""
        now = _utc(now)
        if (not isinstance(pool_names, (tuple, list)) or not pool_names
                or any(not isinstance(name, str) or name not in self._pools
                       for name in pool_names)
                or len(pool_names) != len(set(pool_names))):
            raise ValueError("unique configured quota pools required")
        if (not isinstance(source_ids, (tuple, list))
                or any(not isinstance(source_id, str)
                       or source_id not in self.policy.enabled_sources
                       for source_id in source_ids)
                or len(source_ids) != len(set(source_ids))):
            raise ValueError("unique configured sources required")

        def snapshot(state, pool_name):
            limit = self._pools[pool_name]
            day_date = self._quota_day(pool_name, now)
            day, month = day_date.isoformat(), now.strftime("%Y-%m")
            uses_provider_cycle = (
                pool_name == "serpapi"
                or pool_name in self.policy.source_allocations.values()
            ) and (self.require_quota_evidence or bool(self.policy.source_allocations)
                   or state.get("serpapi_cycle_ends_at") is not None)

            def usage(key, status):
                if self.require_quota_evidence and status != "VERIFIED":
                    return None
                quota = state.get("quota", {})
                value = quota.get(key) if self.require_quota_evidence else quota.get(
                    key, {"requests": 0, "cost": 0}
                )
                if (not isinstance(value, dict)
                        or type(value.get("requests")) is not int
                        or type(value.get("cost")) is not int
                        or value["requests"] < 0 or value["cost"] < 0):
                    raise AdmissionDenied("STATE_INVALID")
                return value

            daily_key = f"{pool_name}:day:{day}"
            cycle_end = state.get("serpapi_cycle_ends_at") if uses_provider_cycle else None
            if cycle_end is not None:
                try:
                    parsed_cycle_end = date.fromisoformat(cycle_end)
                except (TypeError, ValueError):
                    raise AdmissionDenied("STATE_INVALID") from None
                if parsed_cycle_end.isoformat() != cycle_end:
                    raise AdmissionDenied("STATE_INVALID")
                if parsed_cycle_end < now.date():
                    cycle_end = None
            monthly_key = (f"{pool_name}:cycle:{cycle_end}" if cycle_end
                           else f"{pool_name}:month:{month}")
            daily_status = self._quota_window_status(
                state, pool_name, "daily", daily_key
            ) if self.require_quota_evidence else "VERIFIED"
            monthly_status = (
                self._quota_window_status(state, pool_name, "monthly", monthly_key)
                if self.require_quota_evidence and not (uses_provider_cycle and not cycle_end)
                else "UNKNOWN" if self.require_quota_evidence else "VERIFIED"
            )
            daily = usage(daily_key, daily_status)
            monthly = usage(monthly_key, monthly_status)
            unattributed = (self._serpapi_unattributed_usage(state, cycle_end)
                            if pool_name == "serpapi" else None)
            monthly_value = {
                "limit": limit.monthly_requests,
                "used": monthly["requests"] if monthly is not None else None,
                "remaining": (max(0, limit.monthly_requests - monthly["requests"])
                              if monthly is not None else None),
                "units_limit": limit.monthly_cost_units,
                "units_reserved": monthly["cost"] if monthly is not None else None,
                "units_remaining": (max(0, limit.monthly_cost_units - monthly["cost"])
                                    if monthly is not None else None),
                "timezone": "UTC",
                "status": monthly_status,
            }
            if pool_name == "serpapi":
                external = unattributed or {"requests": 0, "cost": 0}
                monthly_value["unattributed_external_requests"] = (
                    external["requests"] if monthly is not None else None
                )
                monthly_value["unattributed_external_cost_units"] = (
                    external["cost"] if monthly is not None else None
                )
            if uses_provider_cycle and not cycle_end:
                monthly_value.update(
                    used=None, remaining=None, units_reserved=None,
                    units_remaining=None, status="UNKNOWN",
                )
            value = {
                "daily": {
                    "limit": limit.daily_requests,
                    "used": daily["requests"] if daily is not None else None,
                    "remaining": (max(0, limit.daily_requests - daily["requests"])
                                  if daily is not None else None),
                    "units_limit": limit.daily_cost_units,
                    "units_reserved": daily["cost"] if daily is not None else None,
                    "units_remaining": (max(0, limit.daily_cost_units - daily["cost"])
                                        if daily is not None else None),
                    "status": daily_status,
                    "timezone": (str(YOUTUBE_PROVIDER_TIMEZONE)
                                 if pool_name in {SOURCE_POOLS[YOUTUBE_SOURCE_ID],
                                                  YOUTUBE_OTHER_POOL}
                                 else "UTC"),
                },
                "monthly": monthly_value,
            }
            if pool_name in {SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL}:
                local_day = now.astimezone(YOUTUBE_PROVIDER_TIMEZONE).date()
                next_reset = datetime.combine(
                    local_day + timedelta(days=1), datetime.min.time(),
                    tzinfo=YOUTUBE_PROVIDER_TIMEZONE,
                )
                value["daily"]["reset_at"] = next_reset.astimezone(timezone.utc).isoformat()
                value["daily"]["timezone"] = str(YOUTUBE_PROVIDER_TIMEZONE)
                value["monthly"]["timezone"] = "UTC"
            if uses_provider_cycle:
                value["billing_cycle_ends_at"] = cycle_end
                value["billing_cycle_status"] = "KNOWN" if cycle_end else "UNKNOWN"
            allocated_sources = [
                source for source, allocation_pool in self.policy.source_allocations.items()
                if allocation_pool == pool_name
            ]
            if len(allocated_sources) == 1:
                value["source_id"] = allocated_sources[0]
            if not self.enforce_quota_limits:
                for period in (value["daily"], value["monthly"]):
                    period.update(
                        limit=None, remaining=None, units_limit=None,
                        units_remaining=None, status="USAGE_TRACKED",
                    )
                value["quota_enforcement"] = "PROVIDER_REPORTED"
            return value

        def timestamp(state, field_name, source_id):
            values = state.get(field_name, {})
            if not isinstance(values, dict):
                raise AdmissionDenied("STATE_INVALID")
            value = values.get(source_id)
            if value is None:
                return None
            if not isinstance(value, str):
                raise AdmissionDenied("STATE_INVALID")
            try:
                return _parse(value).isoformat()
            except (TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None

        def read(state):
            if state and (state.get("schema") != 1
                          or state.get("policy_digest") != self.policy_digest
                          or not isinstance(state.get("quota"), dict)):
                raise AdmissionDenied("STATE_INVALID")
            return state, {
                "operational_enabled": (self.policy.enabled if not state else
                                        state.get("operational_enabled") is True),
                "pools": {name: snapshot(state, name) for name in pool_names},
                "last_attempt_reserved_at": {
                    source_id: timestamp(state, "last_attempt_reserved_at", source_id)
                    for source_id in source_ids
                },
                "last_provider_request_at": {
                    source_id: timestamp(state, "last_provider_request_at", source_id)
                    for source_id in source_ids
                },
            }

        if state_snapshot is not _NO_STATE_SNAPSHOT:
            if not isinstance(state_snapshot, dict):
                raise AdmissionDenied("STATE_INVALID")
            return read(state_snapshot)[1]

        read_many = getattr(self.store, "read_many", None)
        if callable(read_many):
            try:
                current = read_many([self.state_key])[self.state_key]
            except Exception:
                # A failed optional batch read keeps the previous durable path.
                return self.store.transact(self.state_key, read)
            return read(current)[1]
        return self.store.transact(self.state_key, read)

    def quota_snapshot(self, pool_name: str, *, now: datetime) -> dict:
        """Return bounded local reservation counts for one configured pool."""
        return self.quota_runtime_snapshot((pool_name,), now=now)["pools"][pool_name]

    def set_serpapi_billing_cycle(self, cycle_ends_at: str, *, now: datetime) -> None:
        """Pin combined Google/Bing reservations to the provider renewal boundary."""
        now = _utc(now)
        if not isinstance(cycle_ends_at, str):
            raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
        try:
            cycle_date = date.fromisoformat(cycle_ends_at)
        except ValueError:
            raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN") from None
        if cycle_date.isoformat() != cycle_ends_at or cycle_date < now.date():
            raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")

        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            if cycle_date < now.date():
                raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
            previous_cycle = state.get("serpapi_cycle_ends_at")
            if previous_cycle == cycle_ends_at:
                return
            quota = state["quota"]
            if not isinstance(quota, dict):
                raise AdmissionDenied("STATE_INVALID")
            if previous_cycle is None:
                # Carry existing counters into the provider cycle, but never
                # synthesize a zero bucket when no legacy counter exists.
                legacy_month = now.strftime("%Y-%m")
                cycle_keys = [f"serpapi:cycle:{cycle_ends_at}"] + [
                    f"{allocation_pool}:cycle:{cycle_ends_at}"
                    for allocation_pool in self.policy.source_allocations.values()
                ]
                if any(key in quota for key in cycle_keys):
                    raise AdmissionDenied("STATE_INVALID")
                legacy_key = f"serpapi:month:{legacy_month}"
                source_usage = quota.get(legacy_key)
                copies = []
                if source_usage is not None:
                    if (not isinstance(source_usage, dict)
                            or type(source_usage.get("requests")) is not int
                            or type(source_usage.get("cost")) is not int
                            or source_usage["requests"] < 0 or source_usage["cost"] < 0):
                        raise AdmissionDenied("STATE_INVALID")
                    copies.append((f"serpapi:cycle:{cycle_ends_at}", source_usage))
                for allocation_pool in self.policy.source_allocations.values():
                    existing = quota.get(f"{allocation_pool}:month:{legacy_month}")
                    if existing is None:
                        continue
                    if (not isinstance(existing, dict)
                            or type(existing.get("requests")) is not int
                            or type(existing.get("cost")) is not int
                            or existing["requests"] < 0 or existing["cost"] < 0):
                        raise AdmissionDenied("STATE_INVALID")
                    copies.append((f"{allocation_pool}:cycle:{cycle_ends_at}", existing))
                if len(quota) + len(copies) > self.policy.max_records:
                    raise AdmissionDenied("QUOTA_LEDGER_CAPACITY")
                for key, usage in copies:
                    quota[key] = dict(usage)
            cycle_pools = {"serpapi", *self.policy.source_allocations.values()}
            verifications = state.get("quota_verification")
            if self.require_quota_evidence and not isinstance(verifications, dict):
                raise AdmissionDenied("STATE_INVALID")
            if isinstance(verifications, dict):
                for pool_name in cycle_pools:
                    pool_state = verifications.get(pool_name)
                    if not isinstance(pool_state, dict):
                        if self.require_quota_evidence:
                            raise AdmissionDenied("STATE_INVALID")
                        continue
                    pool_state["monthly"] = {
                        "window": f"{pool_name}:cycle:{cycle_ends_at}",
                        "status": "UNKNOWN",
                    }
            state["serpapi_cycle_ends_at"] = cycle_ends_at
        self._transaction(op)

    def reconcile_serpapi_account_usage(self, cycle_ends_at: str, monthly_used: int,
                                        *, now: datetime) -> None:
        """Reconcile provider counts without assigning unknown calls to a source.

        Before Bing is first enabled, all provider usage predates the Bing
        allocation and is conservatively assigned to Google. After that
        baseline, later provider usage beyond the local ledger is reserved in
        the shared monthly pool as unattributed external use. It never increases
        either source allocation. Account usage regression remains fail-closed.
        """
        now = _utc(now)
        if (not isinstance(cycle_ends_at, str)
                or type(monthly_used) is not int or not 0 <= monthly_used <= 1_000_000):
            raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_INVALID")
        try:
            cycle_date = date.fromisoformat(cycle_ends_at)
        except ValueError:
            raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN") from None
        if cycle_date.isoformat() != cycle_ends_at or cycle_date < now.date():
            raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
        allocations = self.policy.source_allocations
        if not allocations:
            def reconcile_unallocated(state):
                nonlocal now
                now = self._guard_clock(state, now)
                if state.get("serpapi_cycle_ends_at") != cycle_ends_at:
                    raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
                quota = state.get("quota")
                if not isinstance(quota, dict):
                    raise AdmissionDenied("STATE_INVALID")
                key = f"serpapi:cycle:{cycle_ends_at}"
                current = quota.get(key)
                if current is not None and (
                        not isinstance(current, dict)
                        or type(current.get("requests")) is not int
                        or type(current.get("cost")) is not int
                        or current["requests"] < 0 or current["cost"] < 0):
                    raise AdmissionDenied("STATE_INVALID")
                if current is not None and (
                        monthly_used < current["requests"]
                        or monthly_used < current["cost"]):
                    raise AdmissionDenied("QUOTA_EXTERNAL_USAGE_UNRECONCILED")
                if self.require_quota_evidence:
                    self._store_quota_window_evidence(
                        state, "serpapi", "monthly", key, monthly_used,
                        monthly_used, "serpapi_account_api", now,
                    )
                else:
                    quota[key] = {"requests": monthly_used, "cost": monthly_used}
                state["serpapi_account_usage_baseline_cycle"] = cycle_ends_at
                state["serpapi_account_usage_last_observed"] = monthly_used
                state["serpapi_account_usage_checked_at"] = now.isoformat()

            self._transaction(reconcile_unallocated)
            return

        google_pool = allocations.get(LEGACY_GOOGLE_SERP_SOURCE_ID)
        if (google_pool != "serpapi_google"
                or allocations.get(BING_SOURCE_ID) != "serpapi_bing"
                or set(allocations) != {LEGACY_GOOGLE_SERP_SOURCE_ID, BING_SOURCE_ID}):
            raise AdmissionDenied("QUOTA_SOURCE_ALLOCATION_INVALID")

        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            if cycle_date < now.date():
                raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
            if state.get("serpapi_cycle_ends_at") != cycle_ends_at:
                raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
            if monthly_used > self._pools["serpapi"].monthly_requests:
                raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_EXCEEDS_ALLOCATION")
            quota = state.get("quota")
            if not isinstance(quota, dict):
                raise AdmissionDenied("STATE_INVALID")
            shared_key = f"serpapi:cycle:{cycle_ends_at}"
            shared = quota.get(shared_key, {"requests": 0, "cost": 0})
            google_key = f"{google_pool}:cycle:{cycle_ends_at}"
            google = quota.get(google_key, {"requests": 0, "cost": 0})
            bing_key = f"{allocations[BING_SOURCE_ID]}:cycle:{cycle_ends_at}"
            bing = quota.get(bing_key, {"requests": 0, "cost": 0})
            external = self._serpapi_unattributed_usage(state, cycle_ends_at)
            if any(not isinstance(value, dict)
                   or type(value.get("requests")) is not int
                   or type(value.get("cost")) is not int
                   or value["requests"] < 0 or value["cost"] < 0
                   for value in (shared, google, bing)):
                raise AdmissionDenied("STATE_INVALID")
            if (google["requests"] + bing["requests"] + external["requests"]
                    != shared["requests"]
                    or google["cost"] + bing["cost"] + external["cost"]
                    != shared["cost"]):
                raise AdmissionDenied("QUOTA_ALLOCATION_STATE_MISMATCH")
            if (monthly_used < shared["requests"]
                    or monthly_used < shared["cost"]):
                raise AdmissionDenied("QUOTA_EXTERNAL_USAGE_UNRECONCILED")

            baseline_key = "serpapi_account_usage_baseline_cycle"
            last_used_key = "serpapi_account_usage_last_observed"
            baseline_cycle = state.get(baseline_key)
            last_observed = state.get(last_used_key)
            if baseline_cycle is not None:
                try:
                    parsed_baseline = date.fromisoformat(baseline_cycle)
                except (TypeError, ValueError):
                    raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_STATE_INVALID") from None
                if (parsed_baseline.isoformat() != baseline_cycle
                        or parsed_baseline > cycle_date):
                    raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_STATE_INVALID")
            elif last_observed is not None:
                raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_STATE_INVALID")
            if baseline_cycle != cycle_ends_at:
                delta = max(0, monthly_used - shared["requests"])
                if baseline_cycle is None:
                    if self.require_quota_evidence:
                        # The Account API reports one shared SerpApi account
                        # total; it cannot prove whether Google or Bing made
                        # pre-baseline requests. Reserve the exact difference
                        # against the shared pool and keep source allocations
                        # UNKNOWN instead of assigning it to either source.
                        external = {
                            "requests": external["requests"] + delta,
                            "cost": external["cost"] + delta,
                        }
                    else:
                        # Preserve the legacy local-only migration behavior.
                        limit = self._pools[google_pool]
                        if (google["requests"] + delta > limit.monthly_requests
                                or google["cost"] + delta > limit.monthly_cost_units):
                            raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_EXCEEDS_ALLOCATION")
                        google = dict(google)
                        google["requests"] += delta
                        google["cost"] += delta
                        quota[google_key] = google
                        external = {"requests": 0, "cost": 0}
                else:
                    external = {"requests": delta, "cost": delta}
                limit = self._pools["serpapi"]
                if (monthly_used > limit.monthly_requests
                        or shared["requests"] + delta > limit.monthly_requests
                        or shared["cost"] + delta > limit.monthly_cost_units):
                    raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_EXCEEDS_ALLOCATION")
                shared = dict(shared)
                shared["requests"] += delta
                shared["cost"] += delta
                quota[shared_key] = shared
                state["serpapi_account_usage_unattributed"] = {
                    "cycle_ends_at": cycle_ends_at,
                    "requests": external["requests"],
                    "cost": external["cost"],
                }
                state[baseline_key] = cycle_ends_at
            else:
                if (type(last_observed) is not int or last_observed < 0
                        or monthly_used < last_observed):
                    raise AdmissionDenied("QUOTA_EXTERNAL_USAGE_UNRECONCILED")
                delta = max(0, monthly_used - shared["requests"])
                limit = self._pools["serpapi"]
                if (shared["requests"] + delta > limit.monthly_requests
                        or shared["cost"] + delta > limit.monthly_cost_units):
                    raise AdmissionDenied("QUOTA_ACCOUNT_USAGE_EXCEEDS_ALLOCATION")
                if delta:
                    shared = dict(shared)
                    shared["requests"] += delta
                    shared["cost"] += delta
                    quota[shared_key] = shared
                    external = {
                        "requests": external["requests"] + delta,
                        "cost": external["cost"] + delta,
                    }
                state["serpapi_account_usage_unattributed"] = {
                    "cycle_ends_at": cycle_ends_at,
                    "requests": external["requests"],
                    "cost": external["cost"],
                }

            if self.require_quota_evidence:
                self._store_quota_window_evidence(
                    state, "serpapi", "monthly", shared_key,
                    shared["requests"], shared["cost"],
                    "serpapi_account_api", now,
                )
            state[last_used_key] = monthly_used
            state["serpapi_account_usage_checked_at"] = now.isoformat()

        self._transaction(op)

    def transact_owned(self, job_id: str, owner: str, fence: int, *, now: datetime, operation):
        """Run an internal pure mutation only while the current job lease is held."""
        now = _utc(now)
        if not callable(operation):
            raise ValueError("checkpoint operation required")
        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            return operation(job)
        return self._transaction(op)

    @staticmethod
    def _guard_clock(state, now):
        previous = state.get("last_observed_at")
        if previous is not None:
            previous = _parse(previous)
            if now < previous:
                regression = previous - now
                crossed_quota_day = (
                    now.date() != previous.date()
                    or now.astimezone(YOUTUBE_PROVIDER_TIMEZONE).date()
                    != previous.astimezone(YOUTUBE_PROVIDER_TIMEZONE).date()
                )
                if regression > _CLOCK_REGRESSION_TOLERANCE or crossed_quota_day:
                    raise AdmissionDenied("CLOCK_REGRESSION")
                # Firestore transactions can commit in a different order than
                # their callers captured wall time. Keep mutations monotonic by
                # evaluating bounded same-period skew at the durable high-water.
                now = previous
        state["last_observed_at"] = now.isoformat()
        return now

    @staticmethod
    def _effective_clock(state, now):
        """Read the monotonic high-water without making a read-only write."""
        previous = state.get("last_observed_at")
        return max(now, _parse(previous)) if previous is not None else now

    def _selected_job_sources(self, job):
        metadata = job.get("request_metadata", {})
        if not isinstance(metadata, dict):
            raise AdmissionDenied("JOB_STATE_INVALID")
        try:
            normalized = self._request_metadata(metadata if metadata else None)
        except ValueError:
            raise AdmissionDenied("JOB_STATE_INVALID") from None
        if normalized.get("kind") == "WIKIMEDIA_HISTORY":
            return [WIKIMEDIA_SOURCE_ID]
        return normalized.get("sources", sorted(self.policy.enabled_sources))

    def _completed_job_sources(self, job):
        selected = self._selected_job_sources(job)
        checkpoints = job.get("source_checkpoints", {})
        if not isinstance(checkpoints, dict):
            raise AdmissionDenied("JOB_STATE_INVALID")
        completed = {}
        for source_id in selected:
            entry = checkpoints.get(source_id)
            snapshot = entry.get("snapshot") if isinstance(entry, dict) else None
            result = snapshot.get("result") if isinstance(snapshot, dict) else None
            if (isinstance(snapshot, dict) and snapshot.get("phase") == "COMPLETE"
                    and isinstance(result, dict)):
                completed[source_id] = result
        all_complete = len(completed) == len(selected)
        all_success = all_complete and all(
            value.get("status") == "SUCCESS" for value in completed.values()
        )
        return completed, all_complete, all_success

    def _terminal_state_for_job(self, job, fallback):
        completed, all_complete, all_success = self._completed_job_sources(job)
        if all_complete:
            return "COMPLETED" if all_success else "PARTIAL"
        if completed:
            return "PARTIAL"
        return fallback

    @staticmethod
    def _finish_recovered_job(job, state, now, *, terminal_reason=None):
        job.update(state=state, owner=None, lease_until=None,
                   recovery_available=False, updated_at=now.isoformat(),
                   continuation_available=False, finished_at=now.isoformat())
        if terminal_reason is None:
            job.pop("terminal_reason", None)
        else:
            job["terminal_reason"] = terminal_reason

    def _recover_terminal_job(self, job, fallback, reason, now):
        state = self._terminal_state_for_job(job, fallback)
        _, all_complete, _ = self._completed_job_sources(job)
        self._finish_recovered_job(
            job, state, now, terminal_reason=None if all_complete else reason
        )

    def _repair_job_lifecycle(self, job, now):
        """Make expired durable jobs observable without starting a worker."""
        if job.get("state") not in {"QUEUED", "RUNNING"}:
            return False
        try:
            expires_at = _parse(job["expires_at"])
            attempts = job["attempts"]
            continuation_available = job.get("continuation_available", False)
            if (type(attempts) is not int or attempts < 0
                    or type(continuation_available) is not bool):
                raise ValueError("invalid job attempt count")
        except (KeyError, TypeError, ValueError):
            raise AdmissionDenied("JOB_STATE_INVALID") from None

        if expires_at <= now:
            try:
                self._selected_job_sources(job)
            except AdmissionDenied:
                metadata = job.get("request_metadata", {})
                source_ids = metadata.get("sources") if isinstance(metadata, dict) else None
                retired_sources = {
                    LEGACY_GOOGLE_SERP_SOURCE_ID, BING_SOURCE_ID, YOUTUBE_SOURCE_ID,
                }
                if (isinstance(source_ids, list) and source_ids
                        and set(source_ids) <= retired_sources):
                    self._finish_recovered_job(
                        job, "EXPIRED", now,
                        terminal_reason="SOURCE_RETIRED_BY_BULK_CUTOVER",
                    )
                    return True
                raise
            self._recover_terminal_job(
                job, "EXPIRED", "JOB_DEADLINE_EXPIRED", now
            )
            return True

        if job["state"] == "RUNNING":
            try:
                lease_until = _parse(job["lease_until"])
            except (KeyError, TypeError, ValueError):
                raise AdmissionDenied("JOB_STATE_INVALID") from None
            if lease_until > now:
                return False
            if attempts >= self.policy.max_attempts:
                self._recover_terminal_job(
                    job, "FAILED", "RECOVERY_ATTEMPTS_EXHAUSTED", now
                )
            else:
                job.update(state="QUEUED", owner=None, lease_until=None,
                           available_at=now.isoformat(), recovery_available=True,
                           updated_at=now.isoformat())
            return True

        try:
            available_at = _parse(job["available_at"])
        except (KeyError, TypeError, ValueError):
            raise AdmissionDenied("JOB_STATE_INVALID") from None
        if (available_at <= now and attempts >= self.policy.max_attempts
                and not continuation_available):
            self._recover_terminal_job(
                job, "FAILED", "RECOVERY_ATTEMPTS_EXHAUSTED", now
            )
            return True
        return False

    def _prune_expired_records(self, state, now):
        """Remove expired receipts and payloads without dropping live replay state."""
        jobs, keys = state.get("jobs"), state.get("keys")
        starts, inflight = state.get("starts"), state.get("inflight")
        if (not isinstance(jobs, dict) or not isinstance(keys, dict)
                or not isinstance(starts, list) or not isinstance(inflight, dict)):
            raise AdmissionDenied("STATE_INVALID")
        counts = {"idempotency_receipts": 0, "jobs": 0,
                  "source_checkpoints": 0, "invalid_checkpoints": 0,
                  "starts": 0, "inflight_slots": 0}

        for digest, receipt in list(keys.items()):
            if (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                    or not isinstance(receipt, dict)
                    or not isinstance(receipt.get("job_id"), str)
                    or not _JOB_ID.fullmatch(receipt["job_id"])):
                raise AdmissionDenied("STATE_INVALID")
            try:
                expired = _parse(receipt["expires_at"]) <= now
            except (KeyError, TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None
            if expired:
                del keys[digest]
                counts["idempotency_receipts"] += 1

        for job_id, job in list(jobs.items()):
            if (not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id)
                    or not isinstance(job, dict) or job.get("job_id") != job_id):
                raise AdmissionDenied("STATE_INVALID")
            try:
                job_expiry = _parse(job["expires_at"])
            except (KeyError, TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None
            checkpoints = job.get("source_checkpoints", {})
            if not isinstance(checkpoints, dict):
                raise AdmissionDenied("STATE_INVALID")
            for source_id, checkpoint in list(checkpoints.items()):
                try:
                    if (not isinstance(source_id, str) or not source_id
                            or not isinstance(checkpoint, dict)):
                        raise ValueError("invalid checkpoint metadata")
                    expiry = _parse(checkpoint["retain_until"])
                except (KeyError, TypeError, ValueError):
                    del checkpoints[source_id]
                    counts["invalid_checkpoints"] += 1
                    continue
                if expiry <= now:
                    del checkpoints[source_id]
                    counts["source_checkpoints"] += 1
                elif expiry.isoformat() != checkpoint["retain_until"]:
                    checkpoint["retain_until"] = expiry.isoformat()

            self._repair_job_lifecycle(job, now)

        referenced = {receipt["job_id"] for receipt in keys.values()}
        for job_id, job in list(jobs.items()):
            job_expiry = _parse(job["expires_at"])
            checkpoints = job.get("source_checkpoints", {})
            if job_expiry <= now and job_id not in referenced and not checkpoints:
                del jobs[job_id]
                counts["jobs"] += 1

        start_cutoff = now - timedelta(seconds=self.policy.window_seconds)
        kept_starts = []
        for value in starts:
            try:
                if _parse(value) > start_cutoff:
                    kept_starts.append(value)
                else:
                    counts["starts"] += 1
            except (TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None
        state["starts"] = kept_starts

        for slot_id, slot in list(inflight.items()):
            if not isinstance(slot_id, str) or not isinstance(slot, dict):
                raise AdmissionDenied("STATE_INVALID")
            try:
                expired = _parse(slot["expires_at"]) <= now
            except (KeyError, TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None
            if expired:
                del inflight[slot_id]
                counts["inflight_slots"] += 1
        return counts

    def prune_expired(self, *, now: datetime) -> dict[str, int]:
        """Run bounded cleanup while Fetch is disabled or enabled.

        Source payloads expire independently from idempotency receipts. This is
        an internal maintenance operation and must only be called by a trusted
        server-side runner.
        """
        now = _utc(now)
        empty = {"idempotency_receipts": 0, "jobs": 0,
                 "source_checkpoints": 0, "invalid_checkpoints": 0,
                 "starts": 0, "inflight_slots": 0}

        def operation(state):
            if not state:
                return state, empty
            if (state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest):
                raise AdmissionDenied("POLICY_MISMATCH")
            nonlocal now
            now = self._guard_clock(state, now)
            return state, self._prune_expired_records(state, now)

        return self.store.transact(self.state_key, operation)

    def _request_metadata(self, value):
        if value is None:
            return {}
        if (isinstance(value, dict) and set(value) == {"kind", "history_days"}
                and value.get("kind") == "WIKIMEDIA_HISTORY"
                and type(value.get("history_days")) is int
                and 1 <= value["history_days"] <= 2):
            return {"kind": "WIKIMEDIA_HISTORY", "history_days": value["history_days"]}
        allowed = {"sources", "owner_fresh_acceptance", "manual_source_refresh", "cache_only",
                   "google_provider_scope"}
        if (not isinstance(value, dict)
                or "sources" not in value
                or not set(value) <= allowed
                or not isinstance(value.get("sources"), list)
                or not 1 <= len(value["sources"]) <= len(SOURCE_POOLS)
                or any(not isinstance(source, str) for source in value["sources"])
                or len(value["sources"]) != len(set(value["sources"]))
                or not set(value["sources"]) <= self.policy.enabled_sources):
            raise ValueError("invalid bounded Fetch request metadata")
        metadata = {"sources": sorted(value["sources"])}
        if "google_provider_scope" in value:
            if (value.get("google_provider_scope") != "BIGQUERY_ONLY"
                    or metadata["sources"] != ["google_trends_bulk"]
                    or value.get("cache_only") is True):
                raise ValueError("invalid Google provider scope")
            metadata["google_provider_scope"] = "BIGQUERY_ONLY"
        if "cache_only" in value:
            if type(value["cache_only"]) is not bool:
                raise ValueError("cache-only mode must be boolean")
            if value["cache_only"]:
                if {"owner_fresh_acceptance", "manual_source_refresh"} & set(value):
                    raise ValueError("cache-only Fetch cannot request provider refresh")
                metadata["cache_only"] = True
        if "owner_fresh_acceptance" in value:
            if (value.get("owner_fresh_acceptance") != OWNER_FRESH_ACCEPTANCE_MARKER
                    or set(metadata["sources"]) != set(SOURCE_POOLS)):
                raise ValueError("invalid owner fresh acceptance metadata")
            metadata["owner_fresh_acceptance"] = OWNER_FRESH_ACCEPTANCE_MARKER
        if "manual_source_refresh" in value:
            if value.get("manual_source_refresh") != MANUAL_SOURCE_REFRESH_MARKER:
                raise ValueError("invalid manual source refresh metadata")
            metadata["manual_source_refresh"] = MANUAL_SOURCE_REFRESH_MARKER
        return metadata

    def lookup_idempotency(self, idempotency_key: str, *, now: datetime,
                           request_metadata=None) -> dict | None:
        """Read an existing idempotency receipt without admitting new work."""
        now = _utc(now)
        if not isinstance(idempotency_key, str) or not _KEY.fullmatch(idempotency_key):
            raise ValueError("invalid idempotency key")
        request_metadata = self._request_metadata(request_metadata)
        if not self.policy.enabled:
            raise AdmissionDenied("FEATURE_DISABLED")
        digest = hashlib.sha256(idempotency_key.encode("ascii")).hexdigest()

        def operation(state):
            if not state:
                return state, None
            if state.get("schema") != 1:
                raise AdmissionDenied("STATE_VERSION_UNSUPPORTED")
            if state.get("policy_digest") != self.policy_digest:
                raise AdmissionDenied("POLICY_MISMATCH")
            if state.get("operational_enabled") is not True:
                raise AdmissionDenied("FEATURE_DISABLED")
            jobs, keys = state.get("jobs"), state.get("keys")
            if not isinstance(jobs, dict) or not isinstance(keys, dict):
                raise AdmissionDenied("STATE_INVALID")
            receipt = keys.get(digest)
            if receipt is None:
                return state, None
            if not isinstance(receipt, dict) or not isinstance(receipt.get("expires_at"), str):
                raise AdmissionDenied("STATE_INVALID")
            try:
                if _parse(receipt["expires_at"]) <= now:
                    return state, None
            except (TypeError, ValueError):
                raise AdmissionDenied("STATE_INVALID") from None
            job_id = receipt.get("job_id")
            job = jobs.get(job_id) if isinstance(job_id, str) else None
            if not isinstance(job, dict) or job.get("job_id") != job_id:
                raise AdmissionDenied("STATE_INVALID")
            stored = job.get("request_metadata", {})
            if not isinstance(stored, dict):
                raise AdmissionDenied("STATE_INVALID")
            comparable = {key: value for key, value in stored.items()
                          if key != "owner_fresh_acceptance"}
            if comparable != request_metadata:
                raise AdmissionDenied("IDEMPOTENCY_KEY_CONFLICT")
            return state, {"job_id": job_id, "status": job.get("state", "EXPIRED")}

        return self.store.transact(self.state_key, operation)

    def admit(self, idempotency_key: str, *, now: datetime, request_metadata=None,
              owner_fresh_acceptance_once: bool = False) -> dict:
        now = _utc(now)
        if not isinstance(idempotency_key, str) or not _KEY.fullmatch(idempotency_key):
            raise ValueError("invalid idempotency key")
        if type(owner_fresh_acceptance_once) is not bool:
            raise ValueError("owner fresh acceptance policy must be boolean")
        request_metadata = self._request_metadata(request_metadata)
        if not self.policy.enabled:
            raise AdmissionDenied("FEATURE_DISABLED")
        digest = hashlib.sha256(idempotency_key.encode("ascii")).hexdigest()
        new_id = secrets.token_hex(16)

        def same_request(job):
            stored = job.get("request_metadata", {})
            if not isinstance(stored, dict):
                return False
            return {key: value for key, value in stored.items()
                    if key != "owner_fresh_acceptance"} == request_metadata

        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            jobs, keys = state["jobs"], state["keys"]
            self._prune_expired_records(state, now)
            existing = keys.get(digest)
            if existing:
                job = jobs.get(existing["job_id"], {})
                if not same_request(job):
                    raise AdmissionDenied("IDEMPOTENCY_KEY_CONFLICT")
                return {"job_id": existing["job_id"], "result": "REPLAY",
                        "status": job.get("state", "EXPIRED"),
                        "created_at": job.get("created_at"),
                        "owner_fresh_acceptance": (
                            job.get("request_metadata", {}).get("owner_fresh_acceptance")
                            == OWNER_FRESH_ACCEPTANCE_MARKER
                        )}
            active = next((job for job in jobs.values()
                           if job["state"] in {"QUEUED", "RUNNING"}
                           and _parse(job["expires_at"]) > now
                           and job["plan_fingerprint"] == self.policy.plan_fingerprint
                           and same_request(job)), None)
            if len(keys) >= self.policy.max_records:
                raise AdmissionDenied("RECEIPT_CAPACITY")
            if active:
                job_id = active["job_id"]
                result = "JOINED"
                owner_fresh_acceptance = (
                    active.get("request_metadata", {}).get("owner_fresh_acceptance")
                    == OWNER_FRESH_ACCEPTANCE_MARKER
                )
            else:
                if (self.enforce_quota_limits and self.require_quota_evidence
                        and not request_metadata.get("cache_only")):
                    selected_sources = (
                        [WIKIMEDIA_SOURCE_ID]
                        if request_metadata.get("kind") == "WIKIMEDIA_HISTORY"
                        else request_metadata.get("sources")
                        or sorted(self.policy.enabled_sources)
                    )
                    if self._unknown_quota_pools_for_state(
                            state, selected_sources, now):
                        raise AdmissionDenied("QUOTA_UNKNOWN")
                starts = [value for value in state["starts"]
                          if _parse(value) > now - timedelta(seconds=self.policy.window_seconds)]
                state["starts"] = starts
                if self.enforce_quota_limits and len(starts) >= self.policy.max_starts_per_window:
                    raise AdmissionDenied("RATE_LIMITED")
                if (self.enforce_quota_limits and starts
                        and _parse(starts[-1]) + timedelta(seconds=self.policy.cooldown_seconds) > now):
                    raise AdmissionDenied("COOLDOWN")
                if len(jobs) >= self.policy.max_records:
                    raise AdmissionDenied("JOB_CAPACITY")
                job_id, result = new_id, "CREATED"
                stored_metadata = dict(request_metadata)
                owner_fresh_acceptance = False
                acceptance_sources = set(request_metadata.get("sources", []))
                if owner_fresh_acceptance_once and acceptance_sources == set(SOURCE_POOLS):
                    acceptance_state = state.get("d6_owner_fresh_acceptance")
                    if acceptance_state is None:
                        owner_fresh_acceptance = True
                        stored_metadata["owner_fresh_acceptance"] = OWNER_FRESH_ACCEPTANCE_MARKER
                        state["d6_owner_fresh_acceptance"] = {
                            "schema": 1,
                            "job_id": job_id,
                            "assigned_at": now.isoformat(),
                        }
                    elif (not isinstance(acceptance_state, dict)
                            or acceptance_state.get("schema") != 1
                            or not isinstance(acceptance_state.get("job_id"), str)
                            or not _JOB_ID.fullmatch(acceptance_state["job_id"])
                            or not isinstance(acceptance_state.get("assigned_at"), str)):
                        raise AdmissionDenied("OWNER_ACCEPTANCE_STATE_INVALID")
                jobs[job_id] = {"job_id": job_id, "state": "QUEUED", "owner": None,
                                "fence": 0, "attempts": 0, "lease_until": None,
                                "created_at": now.isoformat(),
                                "available_at": now.isoformat(),
                                "expires_at": (now + timedelta(seconds=self.policy.max_job_seconds)).isoformat(),
                                "plan_fingerprint": self.policy.plan_fingerprint,
                                "request_metadata": stored_metadata, "status_polls": 0,
                                "recovery_available": False, "continuation_available": False,
                                "receipts": {}}
                starts.append(now.isoformat())
            keys[digest] = {"job_id": job_id,
                            "expires_at": (now + timedelta(seconds=self.policy.receipt_seconds)).isoformat()}
            return {"job_id": job_id, "result": result,
                    "status": jobs[job_id]["state"],
                    "created_at": jobs.get(job_id, {}).get("created_at"),
                    "owner_fresh_acceptance": owner_fresh_acceptance}
        return self._transaction(op)

    def read_job(self, job_id: str, *, now: datetime) -> dict | None:
        """Read a job and charge a bounded shared status-poll allowance.

        Reads remain available after the operational kill switch is set so a
        caller can observe already-admitted work. The allowance and clock guard
        remain atomic across all processes sharing the store.
        """
        now = _utc(now)
        if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
            return None

        def operation(state):
            if (not state or state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest):
                raise AdmissionDenied("POLICY_MISMATCH")
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            if not isinstance(job, dict):
                return state, None
            polls = job.get("status_polls", 0)
            if type(polls) is not int or polls < 0:
                raise AdmissionDenied("JOB_STATE_INVALID")
            if polls >= self.policy.max_status_polls:
                raise AdmissionDenied("STATUS_POLL_LIMIT")
            job["status_polls"] = polls + 1
            self._repair_job_lifecycle(job, now)
            return state, deepcopy(job)
        return self.store.transact(self.state_key, operation)

    def read_job_unmetered(self, job_id: str) -> dict | None:
        """Read a compact internal receipt without charging the public poll budget.

        This is reserved for server-side recovery and reuse decisions that only
        inspect durable job metadata. Public status endpoints must continue to
        use ``read_job``.
        """
        if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
            return None

        def operation(state):
            if (not state or state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest):
                raise AdmissionDenied("POLICY_MISMATCH")
            jobs = state.get("jobs")
            if not isinstance(jobs, dict):
                raise AdmissionDenied("STATE_INVALID")
            job = jobs.get(job_id)
            if job is not None and (not isinstance(job, dict)
                                    or job.get("job_id") != job_id):
                raise AdmissionDenied("JOB_STATE_INVALID")
            return state, deepcopy(job) if job is not None else None

        read_many = getattr(self.store, "read_many", None)
        if callable(read_many):
            state = read_many([self.state_key])[self.state_key]
            _updated, job = operation(deepcopy(state))
            return job
        return self.store.transact(self.state_key, operation)

    def store_terminal_status_receipt(self, job_id: str, receipt: dict) -> bool:
        """Persist a bounded public projection so terminal polls need no payload blobs."""
        allowed_fields = {
            "fetch_id", "status", "stage", "request_kind", "selected_sources",
            "data_mode", "sources", "progress", "discovery", "created_at",
            "updated_at", "finished_at", "terminal", "recovery_available",
            "collection_input_unchanged", "dataset_reused", "dataset_id",
        }
        if (not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id)
                or not isinstance(receipt, dict)
                or receipt.get("fetch_id") != job_id
                or receipt.get("terminal") is not True
                or not set(receipt) <= allowed_fields
                or not isinstance(receipt.get("sources"), list)
                or len(receipt["sources"]) > len(SOURCE_POOLS)):
            raise ValueError("bounded terminal status receipt required")
        for source in receipt["sources"]:
            if not isinstance(source, dict):
                raise ValueError("invalid terminal status source receipt")
            if "records" in source and source.get("source_id") != YOUTUBE_SOURCE_ID:
                raise ValueError("terminal status receipt cannot include source record blobs")
            records = source.get("records")
            if records is not None and (
                not isinstance(records, list) or len(records) > 512
                or any(not isinstance(record, dict) for record in records)
            ):
                raise ValueError("invalid terminal status source projection")
        try:
            encoded = json.dumps(receipt, ensure_ascii=False, allow_nan=False,
                                 separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError, UnicodeError, RecursionError):
            raise ValueError("terminal status receipt must be finite UTF-8 JSON") from None
        if len(encoded) > _MAX_TERMINAL_STATUS_RECEIPT_BYTES:
            raise ValueError("terminal status receipt exceeds its storage budget")

        def operation(state):
            job = state.get("jobs", {}).get(job_id)
            if not isinstance(job, dict) or job.get("job_id") != job_id:
                raise AdmissionDenied("JOB_NOT_FOUND")
            if job.get("state") not in {"COMPLETED", "PARTIAL", "FAILED", "EXPIRED", "ABORTED"}:
                raise AdmissionDenied("JOB_NOT_TERMINAL")
            existing = job.get("terminal_status_receipt")
            if existing is not None:
                if (not isinstance(existing, dict)
                        or existing.get("fetch_id") != job_id
                        or existing.get("terminal") is not True):
                    raise AdmissionDenied("JOB_STATE_INVALID")
                return False
            job["terminal_status_receipt"] = deepcopy(receipt)
            return True

        return self._transaction(operation)

    def list_jobs(self, *, limit: int, now: datetime) -> list[dict]:
        """Return a bounded newest-first job snapshot without charging status polls."""
        now = _utc(now)
        if type(limit) is not int or not 1 <= limit <= min(100, self.policy.max_records):
            raise ValueError("bounded job-history limit required")

        def operation(state):
            if not state:
                return state, []
            if (state.get("schema") != 1
                    or state.get("policy_digest") != self.policy_digest
                    or not isinstance(state.get("jobs"), dict)):
                raise AdmissionDenied("STATE_INVALID")
            observed_now = now
            effective_now = self._effective_clock(state, observed_now)
            jobs = []
            lifecycle_changed = False
            for job_id, job in state["jobs"].items():
                if (not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id)
                        or not isinstance(job, dict) or job.get("job_id") != job_id):
                    raise AdmissionDenied("STATE_INVALID")
                lifecycle_changed |= self._repair_job_lifecycle(job, effective_now)
                try:
                    created = _parse(job["created_at"])
                    updated = _parse(job.get("updated_at") or job["created_at"])
                except (KeyError, TypeError, ValueError):
                    raise AdmissionDenied("STATE_INVALID") from None
                jobs.append((updated, created, deepcopy(job)))
            if lifecycle_changed:
                self._guard_clock(state, observed_now)
            jobs.sort(key=lambda item: (item[0], item[1], item[2]["job_id"]), reverse=True)
            return state, [item[2] for item in jobs[:limit]]

        read_many = getattr(self.store, "read_many", None)
        if callable(read_many):
            current = read_many([self.state_key])[self.state_key]
            updated, jobs = operation(deepcopy(current))
            if updated == current:
                return jobs
            # Lifecycle repairs must be repeated against the current state in
            # a transaction; the read-only snapshot may already be stale.
        return self.store.transact(self.state_key, operation)

    def claim(self, job_id: str, owner: str, *, now: datetime) -> dict:
        now = _utc(now)
        if not isinstance(owner, str) or not _OWNER.fullmatch(owner):
            raise ValueError("invalid worker identity")

        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            return self._claim_job(job, owner, now)
        return self._transaction(op)

    def claim_job(self, job_id: str, owner: str, *, now: datetime) -> dict:
        """Claim one named job and persist terminal lifecycle repair atomically."""
        now = _utc(now)
        if not isinstance(owner, str) or not _OWNER.fullmatch(owner):
            raise ValueError("invalid worker identity")

        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            if not job:
                return {"denied": "JOB_EXPIRED"}
            if job.get("state") not in {"QUEUED", "RUNNING"}:
                return {"denied": "JOB_TERMINAL"}
            expires_at = _parse(job["expires_at"])
            if expires_at <= now:
                self._recover_terminal_job(
                    job, "EXPIRED", "JOB_DEADLINE_EXPIRED", now,
                )
                return {"denied": "JOB_EXPIRED"}
            if now < _parse(job["created_at"]):
                return {"denied": "JOB_EXPIRED"}
            if job["state"] == "RUNNING":
                if _parse(job["lease_until"]) > now:
                    raise AdmissionDenied("LEASE_BUSY")
            elif job["state"] == "QUEUED":
                if _parse(job["available_at"]) > now:
                    raise AdmissionDenied("JOB_DEFERRED")
            else:
                return {"denied": "JOB_TERMINAL"}

            attempts = job.get("attempts")
            continuation_available = job.get("continuation_available", False)
            if (type(attempts) is not int or attempts < 0
                    or type(continuation_available) is not bool):
                raise AdmissionDenied("JOB_STATE_INVALID")
            if attempts >= self.policy.max_attempts and not continuation_available:
                self._recover_terminal_job(
                    job, "FAILED", "RECOVERY_ATTEMPTS_EXHAUSTED", now,
                )
                return {"denied": "JOB_TERMINAL"}
            return {"claim": self._claim_job(job, owner, now)}

        result = self._transaction(op)
        if "denied" in result:
            raise AdmissionDenied(result["denied"])
        return result["claim"]

    def _claim_job(self, job, owner, now):
        if not job or _parse(job["expires_at"]) <= now or now < _parse(job["created_at"]):
            raise AdmissionDenied("JOB_EXPIRED")
        if job["state"] == "RUNNING" and _parse(job["lease_until"]) > now:
            raise AdmissionDenied("LEASE_BUSY")
        if job["state"] not in {"QUEUED", "RUNNING"}:
            raise AdmissionDenied("JOB_TERMINAL")
        if job["state"] == "QUEUED" and _parse(job["available_at"]) > now:
            raise AdmissionDenied("JOB_DEFERRED")
        continuation_available = job.get("continuation_available", False)
        if type(continuation_available) is not bool:
            raise AdmissionDenied("JOB_STATE_INVALID")
        if job["attempts"] >= self.policy.max_attempts and not continuation_available:
            raise AdmissionDenied("ATTEMPTS_EXHAUSTED")
        job.update(state="RUNNING", owner=owner, fence=job["fence"] + 1,
                   attempts=job["attempts"] + (0 if continuation_available else 1),
                   lease_until=min(now + timedelta(seconds=self.policy.lease_seconds),
                                   _parse(job["expires_at"])).isoformat(),
                   recovery_available=False, continuation_available=False,
                   updated_at=now.isoformat())
        return {"job_id": job["job_id"], "fence": job["fence"],
                "lease_until": job["lease_until"], "expires_at": job["expires_at"],
                "created_at": job["created_at"],
                "source_checkpoints": deepcopy(job.get("source_checkpoints", {})),
                "request_metadata": deepcopy(job.get("request_metadata", {}))}

    def claim_next(self, owner: str, *, now: datetime) -> dict | None:
        """Claim one due job or reclaim an expired lease, in the same transaction."""
        now = _utc(now)
        if not isinstance(owner, str) or not _OWNER.fullmatch(owner):
            raise ValueError("invalid worker identity")
        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            for job in sorted(state["jobs"].values(), key=lambda x: (x["created_at"], x["job_id"])):
                if job["state"] not in {"QUEUED", "RUNNING"}:
                    continue
                if _parse(job["expires_at"]) <= now:
                    self._recover_terminal_job(
                        job, "EXPIRED", "JOB_DEADLINE_EXPIRED", now
                    )
                    continue
                due = (job["state"] == "QUEUED" and _parse(job["available_at"]) <= now
                       or job["state"] == "RUNNING" and _parse(job["lease_until"]) <= now)
                continuation_available = job.get("continuation_available", False)
                if type(continuation_available) is not bool:
                    raise AdmissionDenied("JOB_STATE_INVALID")
                if (due and job["attempts"] >= self.policy.max_attempts
                        and not continuation_available):
                    self._recover_terminal_job(
                        job, "FAILED", "RECOVERY_ATTEMPTS_EXHAUSTED", now
                    )
                elif due:
                    return self._claim_job(job, owner, now)
            return None
        return self._transaction(op)

    def defer(self, job_id: str, owner: str, fence: int, *, now: datetime,
              not_before: datetime) -> None:
        """Release a lease with a bounded retry time; never truncate Retry-After."""
        now, not_before = _utc(now), _utc(not_before)
        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            if (not job or job["state"] != "RUNNING" or job["owner"] != owner
                    or type(fence) is not int or job["fence"] != fence
                    or _parse(job["lease_until"]) <= now or _parse(job["expires_at"]) <= now):
                raise AdmissionDenied("LEASE_LOST")
            if not now < not_before < _parse(job["expires_at"]):
                raise AdmissionDenied("RETRY_OUTSIDE_DEADLINE")
            job.update(state="QUEUED", owner=None, lease_until=None,
                       available_at=not_before.isoformat(), recovery_available=False,
                       continuation_available=False,
                       updated_at=now.isoformat())
        self._transaction(op)

    def yield_for_continuation(self, job_id: str, owner: str, fence: int, *,
                               now: datetime) -> None:
        """Release a fenced source slice without consuming a retry attempt."""
        now = _utc(now)

        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            job.update(state="QUEUED", owner=None, lease_until=None,
                       available_at=now.isoformat(), recovery_available=True,
                       continuation_available=True, updated_at=now.isoformat())

        self._transaction(op)

    def heartbeat(self, job_id: str, owner: str, fence: int, *, now: datetime) -> str:
        """Extend only the currently fenced lease, never past the job deadline."""
        now = _utc(now)
        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            job["lease_until"] = min(now + timedelta(seconds=self.policy.lease_seconds),
                                     _parse(job["expires_at"])).isoformat()
            job["updated_at"] = now.isoformat()
            return job["lease_until"]
        return self._transaction(op)

    @staticmethod
    def _require_lease(job, owner, fence, now):
        if (not job or job["state"] != "RUNNING" or job["owner"] != owner
                or type(fence) is not int or job["fence"] != fence
                or _parse(job["lease_until"]) <= now or _parse(job["expires_at"]) <= now):
            raise AdmissionDenied("LEASE_LOST")

    def reserve_attempt(self, job_id: str, owner: str, fence: int, *, source_id: str,
                        attempt_id: str, now: datetime, pool_name: str | None = None) -> str:
        """NEW permits exactly one outbound attempt. REPLAY never permits a resend."""
        now = _utc(now)
        if (source_id not in self.policy.enabled_sources or not isinstance(attempt_id, str)
                or not _KEY.fullmatch(attempt_id)):
            raise AdmissionDenied("SOURCE_OR_ATTEMPT_INVALID")
        pool = self._pool_name(source_id, pool_name)
        limit = self._pools[pool]
        allocation_pool = self.policy.source_allocations.get(source_id)
        allocation = self._pools.get(allocation_pool) if allocation_pool else None
        receipt_id = hashlib.sha256(attempt_id.encode("ascii")).hexdigest()

        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            existing = job["receipts"].get(receipt_id)
            if existing:
                if existing["source_id"] != source_id or existing.get("pool") != pool:
                    raise AdmissionDenied("ATTEMPT_ID_CONFLICT")
                return "REPLAY"
            if len(job["receipts"]) >= self.policy.max_records:
                raise AdmissionDenied("ATTEMPT_CAPACITY")
            day_date = self._quota_day(pool, now)
            day, month = day_date.isoformat(), now.strftime("%Y-%m")
            quota = state["quota"]
            if not isinstance(quota, dict):
                raise AdmissionDenied("STATE_INVALID")
            cycle_end = state.get("serpapi_cycle_ends_at")
            if (self.enforce_quota_limits and (self.require_quota_evidence
                    or self.policy.source_allocations) and pool == "serpapi"):
                try:
                    cycle_date = date.fromisoformat(cycle_end) if cycle_end else None
                except (TypeError, ValueError):
                    cycle_date = None
                if (cycle_date is None or cycle_date.isoformat() != cycle_end
                        or cycle_date < now.date()):
                    raise AdmissionDenied("QUOTA_CYCLE_UNKNOWN")
            # Never delete a newer window: workers can straddle a UTC boundary.
            daily_key = f"{pool}:day:{day}"
            monthly_key = (f"{pool}:cycle:{cycle_end}" if pool == "serpapi" and cycle_end
                           else f"{pool}:month:{month}")
            allocation_monthly_key = (f"{allocation_pool}:cycle:{cycle_end}"
                                      if allocation is not None and cycle_end
                                      else f"{allocation_pool}:month:{month}")
            allocation_keys = (() if allocation is None else (
                f"{allocation_pool}:day:{day}", allocation_monthly_key,
            ))
            required_keys = (daily_key, monthly_key, *allocation_keys)
            if self.enforce_quota_limits and self.require_quota_evidence:
                verification_periods = [(pool, "daily", daily_key),
                                        (pool, "monthly", monthly_key)]
                if allocation is not None:
                    verification_periods.extend((
                        (allocation_pool, "daily", allocation_keys[0]),
                        (allocation_pool, "monthly", allocation_keys[1]),
                    ))
                if any(self._quota_window_status(state, pool_name, period, key)
                       != "VERIFIED"
                       for pool_name, period, key in verification_periods):
                    raise AdmissionDenied("QUOTA_UNKNOWN")
            # Once the server clock has advanced, older windows can no longer
            # affect admission; prune
            # only canonical, known-pool keys strictly before the active window.
            # Unknown/future/malformed entries are retained so corrupt state can
            # consume capacity and fail closed rather than being silently erased.
            for key in list(quota):
                parts = key.split(":") if isinstance(key, str) else ()
                if len(parts) != 3 or parts[0] not in self._pools:
                    continue
                quota_pool, window_kind, window_value = parts
                try:
                    if window_kind == "day":
                        parsed = date.fromisoformat(window_value)
                        pool_day = self._quota_day(quota_pool, now).isoformat()
                        if parsed.isoformat() == window_value and window_value < pool_day:
                            del quota[key]
                    elif window_kind == "month":
                        parsed = date.fromisoformat(f"{window_value}-01")
                        is_youtube_history = quota_pool in {
                            SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL,
                        }
                        if (parsed.strftime("%Y-%m") == window_value and window_value < month
                                and not is_youtube_history):
                            del quota[key]
                    elif window_kind == "cycle" and cycle_end:
                        parsed = date.fromisoformat(window_value)
                        if parsed.isoformat() == window_value and window_value < cycle_end:
                            del quota[key]
                except ValueError:
                    continue
            if len(quota) + sum(key not in quota for key in required_keys) > self.policy.max_records:
                raise AdmissionDenied("QUOTA_LEDGER_CAPACITY")
            daily = quota.setdefault(daily_key, {"requests": 0, "cost": 0})
            monthly = quota.setdefault(monthly_key, {"requests": 0, "cost": 0})
            allocation_daily = (quota.setdefault(allocation_keys[0], {"requests": 0, "cost": 0})
                                if allocation is not None else None)
            allocation_monthly = (quota.setdefault(allocation_keys[1], {"requests": 0, "cost": 0})
                                  if allocation is not None else None)
            # The one-time all-source acceptance may overrun daily application
            # caps, but the attempt still increments every ledger bucket and
            # monthly provider/source allocations remain hard limits.
            owner_fresh_acceptance = (
                isinstance(job.get("request_metadata"), dict)
                and job["request_metadata"].get("owner_fresh_acceptance")
                == OWNER_FRESH_ACCEPTANCE_MARKER
            )
            daily_exhausted = (
                daily["requests"] >= limit.daily_requests
                or daily["cost"] + limit.cost_per_attempt > limit.daily_cost_units
            )
            monthly_exhausted = (
                monthly["requests"] >= limit.monthly_requests
                or monthly["cost"] + limit.cost_per_attempt > limit.monthly_cost_units
            )
            if (self.enforce_quota_limits and (
                    monthly_exhausted or (daily_exhausted and not owner_fresh_acceptance))):
                blocked = []
                for period, key, bucket, request_limit, cost_limit in (
                    ("daily", daily_key, daily, limit.daily_requests,
                     limit.daily_cost_units),
                    ("monthly", monthly_key, monthly, limit.monthly_requests,
                     limit.monthly_cost_units),
                ):
                    if period == "daily" and owner_fresh_acceptance:
                        continue
                    request_blocked = bucket["requests"] >= request_limit
                    cost_blocked = bucket["cost"] + limit.cost_per_attempt > cost_limit
                    if request_blocked or cost_blocked:
                        blocked.append({
                            "pool": pool,
                            "period": period,
                            "window": key,
                            "requests_used": bucket["requests"],
                            "requests_limit": request_limit,
                            "cost_used": bucket["cost"],
                            "cost_limit": cost_limit,
                            "attempt_cost": limit.cost_per_attempt,
                            "request_limit_reached": request_blocked,
                            "cost_limit_exceeded": cost_blocked,
                        })
                raise AdmissionDenied(
                    "QUOTA_EXHAUSTED",
                    diagnostic={"source_id": source_id, "blocked_buckets": blocked},
                )
            if allocation is not None and self.enforce_quota_limits:
                allocation_daily_exhausted = (
                    allocation_daily["requests"] >= allocation.daily_requests
                    or allocation_daily["cost"] + allocation.cost_per_attempt
                    > allocation.daily_cost_units
                )
                allocation_monthly_exhausted = (
                    allocation_monthly["requests"] >= allocation.monthly_requests
                    or allocation_monthly["cost"] + allocation.cost_per_attempt
                    > allocation.monthly_cost_units
                )
                if (allocation_monthly_exhausted
                        or (allocation_daily_exhausted and not owner_fresh_acceptance)):
                    raise AdmissionDenied("SOURCE_ALLOCATION_EXHAUSTED")
            inflight = state["inflight"]
            for key in list(inflight):
                if _parse(inflight[key]["expires_at"]) <= now:
                    del inflight[key]
            if sum(entry["pool"] == pool for entry in inflight.values()) >= limit.max_inflight:
                raise AdmissionDenied("PROVIDER_CONCURRENCY_LIMIT")
            if len(inflight) >= self.policy.max_records:
                raise AdmissionDenied("INFLIGHT_CAPACITY")
            for bucket in (daily, monthly):
                bucket["requests"] += 1
                bucket["cost"] += limit.cost_per_attempt
            for bucket in (allocation_daily, allocation_monthly):
                if bucket is not None:
                    bucket["requests"] += 1
                    bucket["cost"] += allocation.cost_per_attempt
            job["receipts"][receipt_id] = {"source_id": source_id, "pool": pool,
                                          "allocation_pool": allocation_pool,
                                          "reserved_at": now.isoformat()}
            last_attempts = state.setdefault("last_attempt_reserved_at", {})
            if not isinstance(last_attempts, dict):
                raise AdmissionDenied("STATE_INVALID")
            last_attempts[source_id] = now.isoformat()
            inflight[f"{job_id}:{receipt_id}"] = {
                "pool": pool, "expires_at": (now + timedelta(
                    seconds=limit.attempt_timeout_seconds)).isoformat()}
            return "NEW"
        return self._transaction(op)

    def settle_attempt(self, job_id: str, owner: str, fence: int, *, attempt_id: str,
                       now: datetime) -> bool:
        """Release a completed attempt's slot; reserved cost is never refunded here."""
        now = _utc(now)
        if not isinstance(attempt_id, str) or not _KEY.fullmatch(attempt_id):
            raise ValueError("invalid attempt identity")
        receipt_id = hashlib.sha256(attempt_id.encode("ascii")).hexdigest()
        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            if receipt_id not in job["receipts"]:
                raise AdmissionDenied("ATTEMPT_NOT_FOUND")
            return state["inflight"].pop(f"{job_id}:{receipt_id}", None) is not None
        return self._transaction(op)

    @staticmethod
    def _quota_day(pool_name: str, now: datetime) -> date:
        if pool_name in {SOURCE_POOLS[YOUTUBE_SOURCE_ID], YOUTUBE_OTHER_POOL}:
            return now.astimezone(YOUTUBE_PROVIDER_TIMEZONE).date()
        return now.date()

    def check_attempt(self, job_id: str, owner: str, fence: int, *, attempt_id: str,
                      source_id: str, now: datetime, pool_name: str | None = None) -> datetime:
        """Recheck the switch, lease and reservation immediately before outbound I/O."""
        now = _utc(now)
        if not isinstance(attempt_id, str) or not _KEY.fullmatch(attempt_id):
            raise ValueError("invalid attempt identity")
        receipt_id = hashlib.sha256(attempt_id.encode("ascii")).hexdigest()
        pool = self._pool_name(source_id, pool_name)
        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            receipt = job["receipts"].get(receipt_id)
            slot = state["inflight"].get(f"{job_id}:{receipt_id}")
            if (not receipt or receipt["source_id"] != source_id
                    or receipt.get("pool") != pool or not slot or slot.get("pool") != pool
                    or _parse(slot["expires_at"]) <= now):
                raise AdmissionDenied("ATTEMPT_NOT_ACTIVE")
            return min(_parse(slot["expires_at"]), _parse(job["lease_until"]),
                       _parse(job["expires_at"]))
        return self._transaction(op)

    def record_provider_request_started(self, job_id: str, owner: str, fence: int, *,
                                        attempt_id: str, source_id: str, now: datetime,
                                        pool_name: str | None = None) -> None:
        """Persist request dispatch time after the reservation and before network I/O."""
        now = _utc(now)
        if not isinstance(attempt_id, str) or not _KEY.fullmatch(attempt_id):
            raise ValueError("invalid attempt identity")
        pool = self._pool_name(source_id, pool_name)
        receipt_id = hashlib.sha256(attempt_id.encode("ascii")).hexdigest()

        def operation(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            receipt = job["receipts"].get(receipt_id)
            slot_key = f"{job_id}:{receipt_id}"
            slot = state["inflight"].get(slot_key)
            if (not receipt or receipt.get("source_id") != source_id
                    or receipt.get("pool") != pool or not slot or slot.get("pool") != pool
                    or _parse(slot["expires_at"]) <= now):
                raise AdmissionDenied("ATTEMPT_NOT_ACTIVE")
            values = state.setdefault("last_provider_request_at", {})
            if not isinstance(values, dict):
                raise AdmissionDenied("STATE_INVALID")
            values[source_id] = now.isoformat()

        self._transaction(operation)

    def finish(self, job_id: str, owner: str, fence: int, *, now: datetime,
               partial: bool = False, require_source_results: bool = False) -> dict:
        now = _utc(now)
        if type(partial) is not bool or type(require_source_results) is not bool:
            raise ValueError("finish flags must be boolean")
        def op(state):
            nonlocal now
            now = self._guard_clock(state, now)
            job = state["jobs"].get(job_id)
            self._require_lease(job, owner, fence, now)
            if require_source_results:
                _, all_complete, _ = self._completed_job_sources(job)
                if not all_complete:
                    raise AdmissionDenied("SOURCE_RESULT_NOT_PERSISTED")
            job.update(state="PARTIAL" if partial else "COMPLETED", owner=None,
                       recovery_available=False,
                       continuation_available=False,
                       lease_until=None, updated_at=now.isoformat(), finished_at=now.isoformat())
            return {"job_id": job["job_id"], "state": job["state"],
                    "created_at": job.get("created_at"),
                    "updated_at": job["updated_at"],
                    "finished_at": job["finished_at"]}
        return self._transaction(op)

    def disable(self) -> None:
        """Persist a fail-closed switch; wiring authorization is a deployment concern."""
        def op(state):
            if not state:
                state = {"schema": 1, "policy_digest": self.policy_digest,
                         "jobs": {}, "keys": {}, "starts": [], "quota": {}, "inflight": {}}
            if state.get("schema") != 1 or state.get("policy_digest") != self.policy_digest:
                raise AdmissionDenied("POLICY_MISMATCH")
            state["operational_enabled"] = False
            return state, None
        self.store.transact(self.state_key, op)
