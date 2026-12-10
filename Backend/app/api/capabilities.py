"""Public, non-secret view of runtime and source capabilities."""

import asyncio
import json
import os
import sqlite3
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response

from app.collections.postgres_reads import CollectionReadError
from app.ports.storage import StorageError
from app.sources.catalog import (
    GOOGLE_SOURCE_ID,
    MANUAL_IMPORT_SOURCE_CAPABILITIES,
    SOURCE_CAPABILITIES,
    WIKIMEDIA_SOURCE_ID,
    YOUTUBE_TRENDS_SOURCE_ID,
)
from app.sources.query_plan import get_query_plan

router = APIRouter()
_RESEARCH_CATALOG = Path(__file__).resolve().parents[1] / "sources" / "research_catalog.json"


async def _read_capability_metadata(distributed):
    """Read independent durable capability state in parallel without mutation."""
    combined_reader = getattr(distributed, "capability_metadata_snapshot", None)
    if callable(combined_reader):
        try:
            combined = await asyncio.to_thread(combined_reader)
        except Exception:
            combined = None
        if combined is not None:
            if not isinstance(combined, tuple) or len(combined) != 2:
                raise RuntimeError("combined capability metadata is invalid")
            runtime_metadata, refresh_schedule = combined
            if isinstance(runtime_metadata, Exception):
                runtime_metadata = {
                    "admission_status": "UNAVAILABLE",
                    "operational_enabled": False,
                    "google": {"status": "UNAVAILABLE"},
                }
            elif isinstance(runtime_metadata, BaseException):
                raise runtime_metadata
            if isinstance(refresh_schedule, BaseException):
                raise refresh_schedule
            return runtime_metadata, refresh_schedule

    runtime_reader = getattr(distributed, "capability_runtime_metadata", None)
    schedule_reader = getattr(distributed, "refresh_schedule_metadata", None)
    names, readers = [], []
    if callable(runtime_reader):
        names.append("runtime")
        readers.append(runtime_reader)
    if callable(schedule_reader):
        names.append("schedule")
        readers.append(schedule_reader)
    if not readers:
        return None, None

    results = await asyncio.gather(
        *(asyncio.to_thread(reader) for reader in readers),
        return_exceptions=True,
    )
    values = dict(zip(names, results))
    runtime_metadata = values.get("runtime")
    if isinstance(runtime_metadata, Exception):
        runtime_metadata = {
            "admission_status": "UNAVAILABLE",
            "operational_enabled": False,
            "google": {"status": "UNAVAILABLE"},
        }
    elif isinstance(runtime_metadata, BaseException):
        raise runtime_metadata

    refresh_schedule = values.get("schedule")
    if isinstance(refresh_schedule, BaseException):
        raise refresh_schedule
    return runtime_metadata, refresh_schedule


def _source_known_limitations(item, *, vercel_shared_live):
    if vercel_shared_live and item.source_id == GOOGLE_SOURCE_ID:
        return [
            *item.known_limitations,
            "Vercel Shared LIVE applies internal admission; BigQuery bytes and project quota remain provider-specific.",
        ]
    return list(item.known_limitations)


def _cache_only_source_ids(distributed, source_ids):
    worker = getattr(distributed, "worker", None)
    handlers = getattr(worker, "cache_only_handlers", None)
    if not isinstance(handlers, dict):
        return []
    available = set(source_ids or ())
    return sorted(source_id for source_id, handler in handlers.items()
                  if isinstance(source_id, str) and callable(handler)
                  and source_id in available)


def _saved_source_activity(request):
    """Return the latest saved activity for current Google and Wikimedia sources."""
    service = (getattr(getattr(request, "state", None), "collection_service", None)
               or getattr(request.app.state, "collection_service", None))
    if service is None:
        return {}
    try:
        rows = service.store.recent_dataset_snapshots(limit=100)
    except (OSError, sqlite3.Error, CollectionReadError):
        return {}

    latest = {}
    active_ids = {GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID, YOUTUBE_TRENDS_SOURCE_ID}
    for row in rows:
        try:
            manifest = json.loads(row["source_manifest"])
        except (TypeError, ValueError, KeyError):
            continue
        if not isinstance(manifest, list):
            continue
        for source in manifest:
            if not isinstance(source, dict):
                continue
            source_id = source.get("source_id")
            if (not isinstance(source_id, str) or source_id not in active_ids
                    or source_id in latest):
                continue
            coverage = source.get("coverage")
            providers = coverage.get("providers") if isinstance(coverage, dict) else None
            bigquery = providers.get("google_bigquery") if isinstance(providers, dict) else None
            if source_id == GOOGLE_SOURCE_ID and not isinstance(bigquery, dict):
                # Historical Google SERP manifests are not Google Trends activity.
                continue
            status = source.get("status")
            status = status if status in {
                "SUCCESS", "PARTIAL", "FAILED", "UNAVAILABLE",
            } else "UNKNOWN"
            record_count = source.get("record_count")
            activity = {
                "status": status,
                "data_mode": row["data_mode"],
                "record_count": (record_count if type(record_count) is int
                                 and record_count >= 0 else None),
                "fetched_at": row["fetched_at"],
                "observation_start": row["observation_start"],
                "observation_end": row["observation_end"],
            }
            if source_id == YOUTUBE_TRENDS_SOURCE_ID:
                for key in (
                    "delivery_mode", "property", "geography", "language_scope",
                    "observation_period", "csv_sha256", "coverage",
                ):
                    value = source.get(key)
                    if value is not None:
                        activity[key] = value
                activity["automatic_fetch"] = False
                activity["delivery_state"] = "IMPORTED"
            delivery_state = source.get("delivery_state")
            if delivery_state in {"FRESH", "CACHED", "STALE_CACHE", "NOT_ELIGIBLE"}:
                activity["delivery_state"] = delivery_state
            if source_id == GOOGLE_SOURCE_ID:
                rss = providers.get("google_trends_rss") if isinstance(providers, dict) else None
                summary = {"contract": "GOOGLE_TRENDS_BULK"}
                for key in ("refresh_date", "observation_week"):
                    value = bigquery.get(key)
                    if isinstance(value, str) and len(value) <= 64:
                        summary[key] = value
                for key in ("query_rows_received", "bytes_processed",
                            "provider_request_count"):
                    value = bigquery.get(key)
                    if type(value) is int and value >= 0:
                        summary[key] = value
                for key in ("unique_keywords", "current_dma_records", "dma_coverage"):
                    value = bigquery.get(key)
                    if isinstance(value, dict) and all(
                        isinstance(name, str) and type(count) is int and count >= 0
                        for name, count in value.items()
                    ):
                        summary[key] = value
                if type(bigquery.get("cache_hit")) is bool:
                    summary["cache_hit"] = bigquery["cache_hit"]
                if isinstance(rss, dict):
                    for key in ("status", "provider_request_count", "provider_data_at",
                                "record_count"):
                        value = rss.get(key)
                        if ((key == "status" and isinstance(value, str))
                                or (key in {"provider_request_count", "record_count"}
                                    and type(value) is int and value >= 0)
                                or (key == "provider_data_at"
                                    and isinstance(value, str) and len(value) <= 64)):
                            summary[f"rss_{key}"] = value
                if (status in {"SUCCESS", "PARTIAL"}
                        and source.get("delivery_state")
                        in {"FRESH", "CACHED", "STALE_CACHE"}):
                    summary["delivery_state"] = source["delivery_state"]
                activity["google_coverage"] = summary
            latest[source_id] = activity
    return latest


def _local_live_verification_status(source, activity, normal_local_live_runtime):
    if not (normal_local_live_runtime and isinstance(activity, dict)):
        return source.local_live_verification_status
    successful_live_delivery = (
        activity.get("status") in {"SUCCESS", "PARTIAL"}
        and activity.get("data_mode") == "LIVE"
    )
    if (successful_live_delivery
            and source.source_id in {GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID}):
        return "LOCAL_LIVE_VERIFIED"
    return source.local_live_verification_status


@router.get("/sources/library")
def source_library():
    """Return the dated research inventory separately from runtime adapters."""
    try:
        payload = json.loads(_RESEARCH_CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise HTTPException(503, "Source research catalog is unavailable") from None
    return payload


@router.get("/capabilities")
async def capabilities(request: Request, response: Response):
    settings = request.app.state.settings
    enabled = bool(request.app.state.public_fetch_enabled)
    block_reason = request.app.state.public_fetch_block_reason
    shared_policy_reconciliation_required = False
    distributed = (getattr(request.state, "distributed_public_fetch", None)
                   or request.app.state.distributed_public_fetch)
    runtime_metadata, refresh_schedule = await _read_capability_metadata(distributed)
    postgres_block_reason = (
        getattr(distributed, "postgres_live_state_block_reason", None)
        if distributed is not None and getattr(distributed, "postgres_live", False)
        else None
    )
    if enabled and postgres_block_reason:
        enabled = False
        block_reason = postgres_block_reason
    if enabled:
        if distributed is not None:
            try:
                if runtime_metadata is not None:
                    if runtime_metadata.get("admission_status") != "AVAILABLE":
                        raise RuntimeError("admission state is unavailable")
                    enabled = runtime_metadata.get("operational_enabled") is True
                else:
                    enabled = await asyncio.to_thread(
                        distributed.admission.operationally_enabled
                    )
                if not enabled:
                    block_reason = "FEATURE_DISABLED"
                    vercel_live_runtime = bool(
                        getattr(distributed, "vercel_shared_live", False)
                        or getattr(distributed, "vercel_wikimedia_live", False)
                        or getattr(distributed, "vercel_postgres_live", False)
                    )
                    if settings.environment_profile == "vercel" and vercel_live_runtime:
                        sync_status = getattr(
                            distributed, "vercel_shared_live_policy_sync_status",
                            getattr(distributed, "vercel_wikimedia_policy_sync_status", None),
                        )
                        if callable(sync_status):
                            sync_status = await asyncio.to_thread(sync_status)
                        if sync_status == "READY_TO_SYNC":
                            enabled = True
                            block_reason = None
                            shared_policy_reconciliation_required = True
                        elif sync_status == "POLICY_MISMATCH":
                            block_reason = "POLICY_MISMATCH"
                elif (isinstance(runtime_metadata, dict)
                      and runtime_metadata.get("quota_unknown_pools")
                      and not (
                          settings.environment_profile == "local"
                          and distributed is not None
                          and distributed.data_mode == "LIVE"
                          and (getattr(distributed, "normal_google_live", False)
                               or getattr(distributed, "normal_wikimedia_live", False))
                      )):
                    enabled = False
                    block_reason = "QUOTA_UNKNOWN"
            except Exception:
                enabled = False
                block_reason = "ADMISSION_STATE_UNAVAILABLE"
        else:
            run_service = request.app.state.run_service
            if run_service is None:
                enabled = False
                block_reason = "SYNTHETIC_RUNTIME_UNAVAILABLE"
            else:
                try:
                    block_reason = await request.app.state.fetch_registry.admission_reason(
                        storage=run_service.storage,
                        run_lock=run_service.lock,
                    )
                    enabled = block_reason is None
                except (OSError, StorageError):
                    enabled = False
                    block_reason = "ADMISSION_STATE_UNAVAILABLE"
    plan = get_query_plan(settings.query_plan_id, settings.query_plan_version)
    saved_activity = await asyncio.to_thread(_saved_source_activity, request)
    source_ids = getattr(
        request.state, "public_fetch_source_ids", request.app.state.public_fetch_source_ids
    )
    vercel_shared_live = bool(
        settings.environment_profile == "vercel"
        and settings.vercel_postgres_runtime_enabled
        and not request.app.state.read_only
        and distributed is not None
        and (getattr(distributed, "vercel_shared_live", False)
             or getattr(distributed, "vercel_wikimedia_live", False)
             or getattr(distributed, "vercel_postgres_live", False))
        and distributed.data_mode == "LIVE"
        and set(source_ids) == set(getattr(
            distributed, "available_sources", source_ids
        ))
        and bool(source_ids)
    )
    google_workflow = getattr(distributed, "google_capabilities", {})
    normal_local_live_runtime = bool(
        distributed is not None
        and (getattr(distributed, "normal_wikimedia_live", False)
             or getattr(distributed, "normal_google_live", False))
        and distributed.data_mode == "LIVE"
    )
    cache_only_sources = _cache_only_source_ids(distributed, source_ids)
    cache_only_runtime = vercel_shared_live or (
        settings.environment_profile == "local" and normal_local_live_runtime
    )
    cache_only_enabled = bool(
        request.app.state.public_fetch_enabled
        and cache_only_runtime
        and cache_only_sources
        and (enabled or block_reason == "QUOTA_UNKNOWN")
        and not postgres_block_reason
    )
    response.headers["Cache-Control"] = "no-store"
    deployment_environment = None
    if settings.environment_profile == "vercel":
        candidate_environment = os.environ.get("VERCEL_ENV")
        if candidate_environment in {"production", "preview", "development"}:
            deployment_environment = candidate_environment
    active_source_ids = set(source_ids) if enabled else set()
    operational_source_ids = active_source_ids.intersection(
        item.source_id for item in SOURCE_CAPABILITIES
    )

    def operational_readiness_reason(source_id):
        if source_id in operational_source_ids:
            return None
        if not enabled or source_id not in source_ids:
            return block_reason or "SOURCE_NOT_ALLOWED"
        return block_reason or "SOURCE_NOT_ALLOWED"

    return {
        "contract_version": "1.0",
        "environment_mode": settings.environment_profile,
        "deployment_environment": deployment_environment,
        "read_only": request.app.state.read_only,
        "authentication_required": False,
        "public_fetch_supported": True,
        "source_selection_supported": distributed is not None,
        "google_workflow": getattr(distributed, "google_capabilities", {
            "trends_discovery": "NOT_CONFIGURED",
            "rss_discovery": "NOT_CONFIGURED",
            "live_verified": False,
        }),
        "refresh_schedule": refresh_schedule,
        "public_fetch_enabled": enabled,
        "fetch_enabled": enabled,
        "cache_only_enabled": cache_only_enabled,
        "cache_only_source_ids": cache_only_sources if cache_only_enabled else [],
        "fetch_block_reason": block_reason,
        "shared_policy_reconciliation_required": shared_policy_reconciliation_required,
        "data_mode": (distributed.data_mode
                      if request.app.state.public_fetch_enabled
                      and distributed is not None
                      else "SYNTHETIC" if request.app.state.public_fetch_enabled else None),
        "local_live_demo": bool(enabled and settings.environment_profile == "local"
                                and distributed is not None
                                and distributed.data_mode == "LIVE"),
        "vercel_shared_live": vercel_shared_live,
        "allowed_operations": {"fetch": enabled},
        "query_plan": {
            "id": plan.plan_id,
            "version": plan.version,
            "fingerprint": plan.fingerprint,
            "market": plan.market,
            "language": plan.language,
            "request_budget_per_source": 1,
            "max_pages_per_query": 1,
        },
        "admission": {
            "global_fetch_limit": (
                distributed.admission.policy.max_starts_per_window
                if distributed is not None
                else request.app.state.public_fetch_limit
            ),
            "window_seconds": (
                distributed.admission.policy.window_seconds
                if distributed is not None
                else request.app.state.public_fetch_window_seconds
            ),
            "max_concurrent": 1,
            "cooldown_seconds": (
                distributed.admission.policy.cooldown_seconds
                if distributed is not None
                else settings.run_cooldown_seconds
            ),
            "status_poll_limit": (
                distributed.admission.policy.max_status_polls
                if distributed is not None
                else request.app.state.public_fetch_poll_limit
            ),
            "idempotency_ttl_seconds": (
                distributed.admission.policy.receipt_seconds
                if distributed is not None
                else request.app.state.public_fetch_ttl_seconds
            ),
            "guarantee_scope": (
                "injected AtomicStateStore; backing guarantees are environment-specific"
                if distributed is not None
                else "single local process; resets on restart"
            ),
        },
        "sources": [
            {
                "source_id": item.source_id,
                "display_name": item.display_name,
                "icon": item.icon,
                "provider_id": item.provider_id,
                "category": (
                    "relative_search_interest"
                    if item.source_id == GOOGLE_SOURCE_ID else "pageviews"
                ),
                "documentation_url": (
                    "https://doc.wikimedia.org/generated-data-platform/aqs/"
                    if item.source_id == WIKIMEDIA_SOURCE_ID
                    else "https://cloud.google.com/bigquery/public-data"
                    if item.source_id == GOOGLE_SOURCE_ID
                    else None
                ),
                "quota": {"status": "UNKNOWN", "remaining": None, "total": None, "reset_at": None},
                "adapter_status": (
                    "LIVE_CONFIGURED"
                    if item.source_id in source_ids and (
                        vercel_shared_live or normal_local_live_runtime
                    )
                    else "CACHE_ONLY"
                    if item.source_id == GOOGLE_SOURCE_ID
                    and google_workflow.get("trends_discovery") == "CACHE_ONLY"
                    else item.adapter_status
                ),
                "approval_status": (
                    "APPROVED_FOR_VERCEL_SHARED_RUNTIME"
                    if vercel_shared_live and item.source_id in source_ids
                    else "APPROVED_FOR_LOCAL_RUNTIME"
                    if normal_local_live_runtime and item.source_id in source_ids
                    else "CACHE_DELIVERY_ONLY"
                    if item.source_id == GOOGLE_SOURCE_ID
                    and google_workflow.get("trends_discovery") == "CACHE_ONLY"
                    else item.approval_status
                ),
                "configuration_status": (
                    "PRESENT"
                    if item.source_id == GOOGLE_SOURCE_ID
                    and (google_workflow.get("trends_discovery") == "LIVE_CONFIGURED"
                         or google_workflow.get("trends_discovery") == "LIVE_BULK_CONFIGURED"
                         or google_workflow.get("rss_discovery") == "LIVE_CONFIGURED")
                    else item.configuration_status
                ),
                "live_verification_status": item.live_verification_status,
                "local_live_verification_status": _local_live_verification_status(
                    item,
                    saved_activity.get(item.source_id),
                    normal_local_live_runtime,
                ),
                "production_readiness": item.production_readiness,
                "operational_readiness": (
                    "AVAILABLE" if item.source_id in operational_source_ids else "BLOCKED"
                ),
                "operational_readiness_reason": operational_readiness_reason(item.source_id),
                "supported_data_modes": (["LIVE"] if (
                    normal_local_live_runtime and item.source_id in source_ids
                    or (vercel_shared_live and item.source_id in source_ids)
                )
                    else list(item.supported_data_modes)),
                "query_based": item.query_based,
                "metric": {
                    "name": item.metric_name,
                    "unit": item.metric_unit,
                    "meaning": item.metric_description,
                },
                "market_scope": item.market,
                "language_scope": item.language,
                "known_limitations": _source_known_limitations(
                    item, vercel_shared_live=vercel_shared_live
                ),
                "enabled_for_current_operation": (
                    enabled and item.source_id in source_ids
                ),
                "last_saved_fetch": saved_activity.get(item.source_id),
                "disabled_reason": None
                if enabled and item.source_id in source_ids
                else (block_reason or "SOURCE_NOT_ALLOWED"),
            }
            for item in SOURCE_CAPABILITIES
        ],
        "manual_import_sources": [
            {
                "source_id": item.source_id,
                "display_name": item.display_name,
                "icon": item.icon,
                "provider_id": item.provider_id,
                "category": "relative_search_interest",
                "documentation_url": item.endpoint,
                "quota": {"status": "UNKNOWN", "remaining": None, "total": None, "reset_at": None},
                "adapter_status": item.adapter_status,
                "approval_status": item.approval_status,
                "configuration_status": item.configuration_status,
                "live_verification_status": item.live_verification_status,
                "local_live_verification_status": item.local_live_verification_status,
                "production_readiness": item.production_readiness,
                "operational_readiness": "IMPORT_ONLY",
                "operational_readiness_reason": "MANUAL_IMPORT_NOT_FETCHABLE",
                "supported_data_modes": list(item.supported_data_modes),
                "query_based": item.query_based,
                "metric": {
                    "name": item.metric_name,
                    "unit": item.metric_unit,
                    "meaning": item.metric_description,
                },
                "market_scope": item.market,
                "language_scope": item.language,
                "known_limitations": _source_known_limitations(
                    item, vercel_shared_live=vercel_shared_live
                ),
                "enabled_for_current_operation": False,
                "last_saved_fetch": saved_activity.get(item.source_id),
                "disabled_reason": "MANUAL_IMPORT_NOT_FETCHABLE",
            }
            for item in MANUAL_IMPORT_SOURCE_CAPABILITIES
        ],
    }
