"""Read-only summaries over persisted local keyword and algorithm evidence."""

import base64
import binascii
import json
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.collections import _service
from app.collections import embeddings
from app.collections.source_digest import PRIVATE_SOURCE_DIGEST_FIELDS
from app.ports.storage import StorageError
from app.taxonomy.classification_policy import VERSION as CLASSIFICATION_POLICY_VERSION
from app.taxonomy.registry import TAXONOMY_VERSION

router = APIRouter()


def dashboard_analytics_projection(payload):
    """Keep only persisted summary fields needed by the default Overview tab."""
    # Only a few top-level fields are replaced. A deep copy here duplicated
    # full history and algorithm arrays before discarding them, even though
    # this read model is a summary-only response.
    value = dict(payload) if isinstance(payload, dict) else {}
    value["view"] = "dashboard"
    value["algorithm_distribution"] = []
    value["source_operations"] = []
    value["observations_over_time"] = []
    value["top_observed"] = []
    value["top_observed_context"] = None
    value["multi_source_coverage"] = {
        **(value.get("multi_source_coverage") or {}),
        "shared_keyword_overlap": None,
    }
    return value


def _source_role_profiles(source_rows=None, verification_rows=None):
    """Describe each provider by its actual role and keep unlike measures separate."""
    ledger_available = source_rows is not None
    counts = {row.get("source"): int(row.get("keywords") or 0)
              for row in (source_rows or ()) if isinstance(row, dict)}
    verification_rows = verification_rows if isinstance(verification_rows, dict) else {}

    def count(name):
        value = verification_rows.get(name)
        return int(value) if isinstance(value, (int, float)) else None

    return [
        {
            "source_id": "wikimedia_pageviews_top_per_country",
            "role": "OBSERVED_ACTIVITY",
            "measurement": "APPROXIMATE_PAGEVIEWS_FOR_LISTED_PAGES",
            "keyword_records": (counts.get("wikimedia_pageviews_top_per_country", 0)
                                if ledger_available else None),
            "verification_candidate_records": None,
            "persisted_algorithm_ids": ["growth-ratio", "median-baseline",
                                        "observed-volume-rank", "observed-percentile-rank"],
            "market_scope": "US country-scoped Wikimedia daily top list",
            "limitations": ["TOP_LIST_CENSORED", "APPROXIMATE_VALUE",
                            "NOT_GENERAL_US_DEMAND"],
        },
        {
            "source_id": "google_web_serp",
            "role": "DISCOVERY_AND_OPTIONAL_VERIFICATION",
            "measurement": "GOOGLE_TRENDS_PROVIDER_REPORTED_BUCKET",
            "keyword_records": count("google_trends_candidates"),
            "verification_candidate_records": count("google_search_candidates"),
            "persisted_algorithm_ids": [],
            "market_scope": "Google Trends US discovery; Google Search is query-scoped verification",
            "limitations": ["PROVIDER_BUCKET_NOT_EXACT_SEARCH_COUNT",
                            "NO_APPLICATION_BASELINE", "SERP_RANK_NOT_SEARCH_VOLUME"],
        },
        {
            "source_id": "bing_web_serp",
            "role": "CANDIDATE_VERIFICATION",
            "measurement": "QUERY_SCOPED_WEB_RESULT_RANK",
            "keyword_records": 0,
            "verification_candidate_records": count("bing_search_candidates"),
            "persisted_algorithm_ids": [],
            "market_scope": "Bing en-US localization filter; attached to Google Trends candidates",
            "limitations": ["NOT_INDEPENDENT_DISCOVERY", "SERP_RANK_NOT_SEARCH_VOLUME"],
        },
        {
            "source_id": "youtube_video_search",
            "role": "VIDEO_EVIDENCE_ONLY",
            "measurement": "QUERY_SCOPED_VIDEO_SEARCH_RESULT",
            "keyword_records": 0,
            "verification_candidate_records": None,
            "persisted_algorithm_ids": [],
            "market_scope": "US regionCode filter does not prove creator or viewer residence",
            "limitations": ["NO_KEYWORD_EXTRACTION", "NO_DERIVED_METRICS",
                            "SEARCH_POSITION_NOT_VIEWS_OR_DEMAND"],
        },
    ]


def _industry_distribution(rows):
    """Name saved taxonomy categories; counts are overlapping classifications, not demand."""
    from app.taxonomy.registry import resolve

    result = []
    for row in rows:
        try:
            category = resolve(str(row.get("category_id") or ""))
        except ValueError:
            continue
        result.append({
            "category_id": category.id,
            "name": category.display_name,
            "parent_id": category.parent_id,
            "keywords": int(row.get("keywords") or 0),
        })
    return result[:12]


def refresh_analytics_projection_ages(payload):
    """Recalculate display age for the timestamped success record in a projection."""
    value = dict(payload) if isinstance(payload, dict) else {}
    item = value.get("last_successful_fetch") if isinstance(value, dict) else None
    if not isinstance(item, dict):
        return value
    item = dict(item)
    value["last_successful_fetch"] = item
    timestamp = item.get("created_at") or item.get("fetched_at")
    try:
        observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("timezone missing")
    except (AttributeError, TypeError, ValueError):
        item["age_seconds"] = None
    else:
        item["age_seconds"] = max(
            0, int((datetime.now(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds())
        )
    return value


@router.get("/runtime")
def runtime_status(request: Request):
    service = _service(request)
    try:
        fastembed_version = version("fastembed")
    except PackageNotFoundError:
        fastembed_version = None
    storage_metrics = service.store.runtime_storage_metrics(embeddings.MODEL_VERSION)
    integrity = storage_metrics["integrity"]
    database_path = getattr(service.store, "path", None)
    database_size_bytes = storage_metrics.get("database_size_bytes")
    if database_size_bytes is None:
        try:
            database_size_bytes = int(database_path.stat().st_size) if database_path else None
        except OSError:
            database_size_bytes = None
    integrity_status = "OK" if integrity == "ok" else "NOT_CHECKED" if integrity is None else "CHECK_REQUIRED"
    ai_service = (getattr(getattr(request, "state", None), "ai_service", None)
                  or getattr(request.app.state, "ai_service", None)
                  or getattr(service, "ai_engine", None))
    ai_config = getattr(ai_service, "config", None)
    if ai_config is None:
        llm = {"status": "NOT_CONFIGURED", "provider": None, "usage_instrumented": False}
    else:
        if not ai_config.enabled:
            llm_status = "DISABLED"
        elif ai_config.config_error or not ai_config.allowed_sources or not ai_config.api_key_present:
            llm_status = "INCOMPLETE"
        else:
            llm_status = "CONFIGURED"
        llm = {
            "status": llm_status,
            "provider": "GroqCloud",
            "fallback_provider": "Cloudflare Workers AI",
            "usage_instrumented": True,
            "classification_model": ai_config.collection_model or None,
            "recommendation_model": ai_config.recommendation_model or None,
        }
    return {
        "embedding": {
            "package": "FastEmbed (legacy optional)",
            "package_version": fastembed_version,
            "model": embeddings.MODEL_NAME,
            "model_version": embeddings.MODEL_VERSION,
            "inference_device": "CPU",
            "adapter_installed": bool(fastembed_version),
            "active_for_classification": False,
            "cache_vectors": storage_metrics["cache_vectors"],
            "cached_dimensions_total": storage_metrics["cached_dimensions_total"],
            "vector_dimensions": storage_metrics["vector_dimensions"],
            "model_load_status": "LEGACY_CACHE_ONLY",
            "classification_policy_version": CLASSIFICATION_POLICY_VERSION,
            "taxonomy_version": TAXONOMY_VERSION,
        },
        "llm": llm,
        "scheduler": _scheduler_status(request),
        "system": {
            "status": "AVAILABLE",
            "environment_profile": request.app.state.settings.environment_profile,
            "run_mode": request.app.state.settings.run_mode,
            "read_only": bool(request.app.state.read_only),
            "configured_sources": len(request.app.state.settings.enabled_source_ids),
        },
        "storage": {
            "status": "CHECK_REQUIRED" if integrity_status == "CHECK_REQUIRED" else "AVAILABLE",
            "engine": storage_metrics["engine"],
            "integrity": integrity_status,
            "keyword_records": storage_metrics["keyword_records"],
            "database_size_bytes": database_size_bytes,
            "read_only": bool(request.app.state.read_only),
        },
    }


def _scheduler_status(request: Request):
    settings = request.app.state.settings
    worker = getattr(request.app.state, "scheduler_worker", None)
    running = bool(worker and worker._task and not worker._task.done())
    enabled = bool(settings.scheduler_enabled)
    return {
        "status": "RUNNING" if running else "DISABLED",
        "implemented": True,
        "enabled": enabled,
        "worker_running": running,
        "execution_policy": "LOCAL_SYNTHETIC_ONLY",
        "reason": None if running else (
            "Worker is not running." if enabled else "Disabled in backend configuration; no scheduled Fetch is started."
        ),
    }


@router.get("/analytics/overview")
def overview(request: Request, *, summary_only=False):
    request_state = getattr(request, "state", None)
    if (getattr(request_state, "analytics_overview_available", False)
            and isinstance(getattr(request_state, "analytics_overview", None), dict)):
        projection = refresh_analytics_projection_ages(request_state.analytics_overview)
        return dashboard_analytics_projection(projection) if summary_only else projection
    service = (getattr(request_state, "collection_service", None)
               or getattr(request.app.state, "collection_service", None))
    if service is None:
        distributed = _request_distributed_fetch(request)
        if distributed is not None and getattr(distributed, "firestore_shared_live", False):
            try:
                operations = distributed.history(limit=30)
            except Exception:
                raise HTTPException(503, {"code": "SHARED_ANALYTICS_UNAVAILABLE"}) from None
            latest = operations[0] if operations else None
            latest_dataset = None
            last_successful = next((item for item in operations
                                    if item.get("status") in {"COMPLETED", "PARTIAL"}), None)
            if latest is not None:
                latest_dataset = {
                    "dataset_id": latest.get("fetch_id"),
                    "status": latest.get("status"),
                    "data_mode": latest.get("data_mode"),
                    "source_manifest": latest.get("source_manifest", []),
                    "provider_record_count": None,
                    "received_record_count": latest.get("received_record_count"),
                    "retained_keyword_count": None,
                    "rejected_record_count": None,
                    "created_at": latest.get("created_at") or latest.get("run_at"),
                    "fetched_at": latest.get("fetched_at") or latest.get("run_at"),
                    "quality_flags": [],
                    "processing_status": "NOT_CONFIGURED",
                }
            return {
                "view": "dashboard" if summary_only else "full",
                "keyword_totals": {
                    "unique": None, "eligible": None, "excluded": None,
                    "classified": None, "ambiguous": None, "unknown": None,
                    "ineligible": None, "unclassified": None,
                },
                "active_sources": [
                    {"source_id": source_id}
                    for source_id in sorted(getattr(distributed, "available_sources", ()))
                ],
                "source_volume": [],
                "industry_distribution": [],
                "algorithm_distribution": [],
                "algorithm_effectiveness": {
                    "status": "NOT_YET_EVALUATED",
                    "reason": "Shared Fetch records have not been processed into keyword analysis.",
                },
                "source_operations": operations,
                "multi_source_coverage": {
                    "status": "INSUFFICIENT_SOURCES", "sources": [],
                    "shared_keyword_overlap": None,
                    "source_roles": _source_role_profiles(),
                    "composition_status": "NOT_COMPUTED_INCOMPATIBLE_METRICS",
                    "composite_score": None,
                },
                "source_roles": _source_role_profiles(),
                "observations_over_time": [],
                "top_observed": [],
                "top_observed_context": None,
                "latest_dataset": latest_dataset,
                "last_successful_fetch": ({
                    "dataset_id": last_successful.get("fetch_id"),
                    "status": last_successful.get("status"),
                    "data_mode": last_successful.get("data_mode"),
                    "source_manifest": last_successful.get("source_manifest", []),
                    "created_at": last_successful.get("created_at") or last_successful.get("run_at"),
                    "fetched_at": last_successful.get("fetched_at")
                        or last_successful.get("run_at"),
                    "age_seconds": None,
                    "quality_flags": [],
                } if last_successful else None),
                "membership_keyword_count": None,
                "shared_fetch_history": {
                    "status": "AVAILABLE",
                    "items": len(operations),
                },
            }
        raise HTTPException(503, {"code": "ANALYTICS_UNAVAILABLE"})
    overview_inputs = service.store.analytics_overview_inputs(
        include_analysis_details=not summary_only,
    )
    totals = overview_inputs["totals"]
    classifications = overview_inputs["classifications"]
    source_rows = overview_inputs["source_rows"]
    industry_rows = overview_inputs.get("industry_distribution") or []
    verification_rows = overview_inputs.get("verification_rows") or {}
    algorithm_rows = overview_inputs["algorithm_rows"]
    observations = overview_inputs["observations"]
    top = overview_inputs["top"]
    latest = overview_inputs["latest"]
    history = overview_inputs["history"]
    successful = overview_inputs["successful"]
    membership_count = overview_inputs["membership_count"]
    source_roles = _source_role_profiles(
        [dict(row) for row in source_rows], dict(verification_rows),
    )
    unassigned_topic_count = overview_inputs["unassigned_topic_count"]
    classified = sum(
        int(row["count"]) for row in classifications if row["classification_status"] == "CLASSIFIED"
    )
    ambiguous = sum(
        int(row["count"]) for row in classifications if row["classification_status"] == "AMBIGUOUS"
    )
    unknown = sum(
        int(row["count"]) for row in classifications if row["classification_status"] == "UNKNOWN"
    )
    ineligible = sum(
        int(row["count"]) for row in classifications if row["classification_status"] == "INELIGIBLE"
    )
    latest_item = dict(latest) if latest else None
    if latest_item:
        for key in ("source_manifest", "quality_flags"):
            try:
                latest_item[key] = json.loads(latest_item[key])
            except (TypeError, ValueError):
                latest_item[key] = []
        latest_item["source_manifest"] = _public_source_manifest(
            latest_item.get("source_manifest")
        )
        latest_item["eligible_keyword_count"] = totals["eligible"] or 0
        latest_item["assigned_keyword_count"] = membership_count
        latest_item["unassigned_keyword_count"] = unassigned_topic_count
    snapshots = []
    for row in history:
        item = dict(row)
        for key in ("source_manifest", "quality_flags"):
            try:
                item[key] = json.loads(item[key])
            except (TypeError, ValueError):
                item[key] = []
        item["source_manifest"] = _public_source_manifest(item.get("source_manifest"))
        snapshots.append(item)
    cohorts = {}
    for row in top:
        item = dict(row)
        try:
            result = json.loads(item.pop("result_json") or "{}")
        except (TypeError, ValueError):
            result = {}
        try:
            evidence = dict(result.get("evidence") or [])
        except (TypeError, ValueError):
            evidence = {}
        scope = evidence.get("scope") or []
        observation_date = (
            evidence.get("observation_date") or str(item.get("observed_at") or "")[:10]
        )
        group_key = (observation_date, tuple(scope))
        item.update(
            rank=item["value"],
            observed_value=result.get("current_value"),
            metric=scope[4] if len(scope) > 4 else None,
            unit=scope[5] if len(scope) > 5 else None,
        )
        cohort = cohorts.setdefault(
            group_key,
            {
                "items": [],
                "context": {
                    "source": item["source"],
                    "project": item["project"],
                    "observation_date": observation_date,
                    "cohort_size": evidence.get("cohort_size"),
                    "scope": scope,
                    "quality_flags": result.get("quality_flags") or [],
                },
            },
        )
        cohort["items"].append(item)
    selected_key = (
        max(
            cohorts,
            key=lambda key: (
                key[0],
                cohorts[key]["context"].get("cohort_size") or len(cohorts[key]["items"]),
                key[1],
            ),
        )
        if cohorts
        else None
    )
    top_items = (
        sorted(
            cohorts[selected_key]["items"],
            key=lambda item: (item["rank"], item["keyword"].casefold()),
        )[:5]
        if selected_key
        else []
    )
    top_context = cohorts[selected_key]["context"] if selected_key else None
    successful_item = dict(successful) if successful else None
    if successful_item:
        for key in ("source_manifest", "quality_flags"):
            try:
                successful_item[key] = json.loads(successful_item[key])
            except (TypeError, ValueError):
                successful_item[key] = []
        successful_item["source_manifest"] = _public_source_manifest(
            successful_item.get("source_manifest")
        )
        try:
            stamp = datetime.fromisoformat(
                (successful_item.get("created_at") or successful_item.get("fetched_at") or "").replace("Z", "+00:00")
            )
            successful_item["age_seconds"] = max(
                0,
                int((datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()),
            )
        except (ValueError, TypeError):
            successful_item["age_seconds"] = None
    return {
        "view": "dashboard" if summary_only else "full",
        "keyword_totals": {
            "unique": totals["keywords"] or 0,
            "eligible": totals["eligible"] or 0,
            "excluded": totals["excluded"] or 0,
            "classified": classified,
            "ambiguous": ambiguous,
            "unknown": unknown,
            "ineligible": ineligible,
            # Ineligible system/non-topic records are excluded from the topic review backlog.
            "unclassified": ambiguous + unknown,
        },
        "active_sources": (
            [
                {"source_id": source_id}
                for source_id in sorted(
                    getattr(request.app.state, "public_fetch_source_ids", set())
                )
            ]
            if getattr(request.app.state, "public_fetch_enabled", False)
            else []
        ),
        "source_volume": [dict(row) for row in source_rows],
        "industry_distribution": _industry_distribution(industry_rows),
        "algorithm_distribution": [dict(row) for row in algorithm_rows],
        "algorithm_effectiveness": {
            "status": "NOT_YET_EVALUATED",
            "reason": "No comparable labeled historical evaluation is stored.",
        },
        "source_operations": snapshots,
        "multi_source_coverage": {
            "status": "INSUFFICIENT_SOURCES" if len(source_rows) < 2 else "SOURCE_LEDGER_ONLY",
            "sources": [dict(row) for row in source_rows],
            "shared_keyword_overlap": None,
            "source_roles": source_roles,
            "composition_status": "NOT_COMPUTED_INCOMPATIBLE_METRICS",
            "composite_score": None,
        },
        "source_roles": source_roles,
        "observations_over_time": [dict(row) for row in observations],
        "top_observed": top_items,
        "top_observed_context": top_context,
        "latest_dataset": latest_item,
        "last_successful_fetch": successful_item,
        "membership_keyword_count": membership_count,
    }


def _history_storage(request):
    postgres_storage = getattr(request.app.state, "postgres_analysis_storage", None)
    if postgres_storage is not None:
        return postgres_storage
    if (getattr(request.app.state, "read_only", False)
            or request.app.state.settings.environment_profile == "vercel"):
        if _request_distributed_fetch(request) is not None:
            return None
        factory = getattr(request.app.state, "read_storage_factory", None)
        if not factory:
            return None
        try:
            return factory(request.headers.get("x-vercel-oidc-token"))
        except (ValueError, OSError):
            return None
    service = getattr(request.app.state, "run_service", None)
    return getattr(service, "storage", None)


def _request_distributed_fetch(request):
    return (getattr(request.state, "distributed_public_fetch", None)
            or getattr(request.app.state, "distributed_public_fetch", None))


def _iso(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def _history_cursor_decode(token, filters):
    if not token:
        return {"local": None, "manual": None, "shared": None}
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        value = json.loads(raw)
    except (ValueError, TypeError, UnicodeError, binascii.Error):
        raise HTTPException(422, {"code": "INVALID_RUN_HISTORY_CURSOR"}) from None
    if (not isinstance(value, dict) or value.get("v") != 1
            or any(value.get(key) != expected for key, expected in filters.items())):
        raise HTTPException(422, {"code": "INVALID_RUN_HISTORY_CURSOR"})
    local = value.get("local")
    manual = value.get("manual")
    shared = value.get("shared")
    if local is not None and (not isinstance(local, list) or len(local) != 2
                              or not all(isinstance(part, str) and part for part in local)):
        raise HTTPException(422, {"code": "INVALID_RUN_HISTORY_CURSOR"})
    if manual is not None and (not isinstance(manual, str) or not manual or len(manual) > 1500):
        raise HTTPException(422, {"code": "INVALID_RUN_HISTORY_CURSOR"})
    if shared is not None and (not isinstance(shared, str) or not shared or len(shared) > 64):
        raise HTTPException(422, {"code": "INVALID_RUN_HISTORY_CURSOR"})
    return {"local": local, "manual": manual, "shared": shared}


def _history_cursor_encode(filters, local, manual, shared=None):
    value = {"v": 1, **filters, "local": local, "manual": manual, "shared": shared}
    raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _history_matches(item, q, status, mode):
    haystack = " ".join(str(item.get(key) or "") for key in (
        "fetch_id", "run_type", "status", "outcome_status", "error_code", "mode", "source_manifest"
    )).casefold()
    actual_status = item.get("outcome_status") or item.get("status")
    return q.casefold() in haystack and (not status or actual_status == status) and (not mode or item.get("mode") == mode)


def _attach_run_outcome(item, manifest):
    """Expose Fetch outcome separately from the job's processing completion."""
    dataset_status = item.get("dataset_status")
    if dataset_status == "SUCCESS":
        item["outcome_status"] = "COMPLETED"
    elif dataset_status in {"COMPLETED", "PARTIAL", "FAILED", "ABORTED"}:
        item["outcome_status"] = dataset_status
    else:
        item["outcome_status"] = item.get("status")
    if not item.get("error_code") and isinstance(manifest, list):
        for source in manifest:
            if not isinstance(source, dict):
                continue
            code = source.get("error_code")
            if (isinstance(code, str) and 1 <= len(code) <= 64
                    and code[0].isupper()
                    and all(character.isupper() or character.isdigit() or character == "_"
                            for character in code)):
                item["error_code"] = code
                break


def _public_source_manifest(manifest):
    if not isinstance(manifest, list):
        return []
    return [
        {key: value for key, value in source.items()
         if key not in PRIVATE_SOURCE_DIGEST_FIELDS}
        if isinstance(source, dict) else source
        for source in manifest
    ]


def _history_item_from_job(row):
    item = dict(row)
    try:
        manifest = json.loads(item.get("source_manifest") or "[]")
        manifest = _public_source_manifest(manifest)
        item["sources"] = [source.get("source_id") for source in manifest if isinstance(source, dict)]
        item["source_manifest"] = json.dumps(
            manifest, ensure_ascii=False, separators=(",", ":")
        )
    except (TypeError, ValueError):
        manifest = []
        item["sources"] = []
    _attach_run_outcome(item, manifest)
    item["run_type"] = "FETCH" if item.get("dataset_id") else (
        "COLLECTION_RECONCILIATION" if item.get("membership_reconciliation_id") else "COLLECTION_PROCESSING"
    )
    item["mode"] = item.pop("data_mode", None)
    # A cached snapshot can retain an older provider fetch time. Run History
    # represents when this Fetch job finished or was last updated instead.
    item["run_at"] = item.get("updated_at") or item.get("created_at") or item.get("fetched_at")
    item["duration_seconds"] = None
    item["_cursor_local"] = [str(item.get("history_sort_at") or item.get("updated_at") or ""), str(item["fetch_id"])]
    return item


def build_local_run_history_projection(service, *, limit=20):
    """Build a bounded first-page projection; filtered and later pages still query SQLite."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("run history projection limit must be between 1 and 20")
    rows = service.store.local_run_history_rows(limit=limit + 1)
    return {
        "items": [_history_item_from_job(row) for row in rows[:limit]],
        "has_more": len(rows) > limit,
        "limit": limit,
    }


def _history_item_from_manual(run):
    run_id = str(run.get("run_id") or "")
    if not run_id:
        return None
    manifest = run.get("source_manifest") or run.get("sources") or []
    if not isinstance(manifest, list):
        manifest = []
    mode_value = run.get("mode") or run.get("data_mode")
    run_at = run.get("finished_at") or run.get("updated_at") or run.get("created_at")
    return {
        "fetch_id": run_id,
        "run_type": "MANUAL_ANALYSIS",
        "status": run.get("status") or "UNKNOWN",
        "mode": mode_value,
        "data_mode": mode_value,
        "sources": [entry.get("source_id") if isinstance(entry, dict) else str(entry) for entry in manifest],
        "source_manifest": json.dumps(manifest),
        "quality_flags": run.get("quality_flags") or [],
        "error_code": run.get("error_code") or run.get("error"),
        "stage": run.get("status"),
        "available": run.get("keyword_count"),
        "processed": run.get("scored_count"),
        "received_record_count": run.get("keyword_count"),
        "retained_keyword_count": run.get("scored_count"),
        "rejected_record_count": None,
        "run_at": _iso(run_at),
        "created_at": _iso(run.get("created_at")),
        "updated_at": _iso(run.get("updated_at") or run.get("finished_at")),
        "fetched_at": _iso(run.get("finished_at")),
        "duration_seconds": None,
    }


def _history_item_from_distributed(run):
    manifest = run.get("source_manifest") or []
    manifest = _public_source_manifest(manifest)
    item = dict(run)
    item["source_manifest"] = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
    item["sources"] = [source["source_id"] for source in manifest
                       if isinstance(source, dict) and isinstance(source.get("source_id"), str)]
    item["stage"] = item.get("status")
    item["created_at"] = _iso(item.get("created_at"))
    item["updated_at"] = _iso(item.get("updated_at"))
    item["run_at"] = _iso(item.get("run_at") or item.get("finished_at") or item.get("updated_at"))
    item["fetched_at"] = _iso(item.get("fetched_at"))
    item["duration_seconds"] = None
    item["_cursor_shared"] = str(item.get("fetch_id") or "")
    _attach_run_outcome(item, manifest)
    return item


def _merge_orphaned_collection_with_shared_fetch(local_item, shared_item):
    """Keep a source Fetch visible when its Collections job failed before a snapshot."""
    if (not isinstance(local_item, dict)
            or local_item.get("run_type") != "COLLECTION_PROCESSING"
            or local_item.get("dataset_id") is not None
            or not isinstance(shared_item, dict)
            or shared_item.get("run_type") != "FETCH"
            or not shared_item.get("source_manifest")):
        return local_item
    collection_processing = {
        key: local_item.get(key)
        for key in ("status", "error_code", "stage", "available", "processed", "skipped")
    }
    merged = {**local_item, **shared_item}
    merged.update({
        "run_type": "FETCH",
        "collection_processing": collection_processing,
        "collection_processing_status": local_item.get("status"),
        "collection_error_code": local_item.get("error_code"),
        # Keep the later local processing timestamp for Run History ordering.
        "updated_at": local_item.get("updated_at") or shared_item.get("updated_at"),
        "run_at": local_item.get("run_at") or shared_item.get("run_at"),
        "dataset_id": None,
        "dataset_status": None,
        "processing_status": local_item.get("stage"),
    })
    return merged


async def _run_history_cursor_page(request, q, status, mode, limit, token):
    filters = {"q": q, "status": status, "mode": mode}
    positions = _history_cursor_decode(token, filters)
    request_state = getattr(request, "state", None)
    projection = getattr(request_state, "run_history_projection", None)
    use_projection = (
        not token and not q and not status and not mode and
        getattr(request_state, "run_history_projection_available", False)
        and isinstance(projection, dict)
        and projection.get("limit") == limit
        and isinstance(projection.get("items"), list)
    )
    service = (getattr(request_state, "collection_service", None)
               or getattr(request.app.state, "collection_service", None))
    if use_projection:
        local_page = [dict(item) for item in projection["items"]]
        local_has_more = projection.get("has_more") is True
    else:
        local_rows = []
        local_has_more = False
        if service:
            local_rows = service.store.local_run_history_rows(
                cursor=positions["local"], status=status or None, mode=mode or None, limit=limit + 1,
            )
            local_has_more = len(local_rows) > limit
            local_rows = local_rows[:limit]
        local_page = [_history_item_from_job(row) for row in local_rows]

    history_status = "AVAILABLE"
    storage = _history_storage(request)
    manual_page = []
    manual_has_more = False
    history_truncated = False
    if storage is not None and hasattr(storage, "list_runs_after"):
        try:
            batch_size = min(limit + 1, 100)
            runs = await storage.list_runs_after(limit=batch_size, after_run_id=positions["manual"])
            manual_has_more = len(runs) > limit
            if limit == 100 and len(runs) == 100:
                tail_id = str(runs[-1].get("run_id") or "")
                if tail_id:
                    manual_has_more = bool(await storage.list_runs_after(limit=1, after_run_id=tail_id))
            manual_page = [item for item in (_history_item_from_manual(run) for run in runs[:limit]) if item]
        except ValueError:
            raise HTTPException(422, {"code": "INVALID_RUN_HISTORY_CURSOR"}) from None
        except StorageError:
            history_status = "PARTIAL"
    elif storage is not None and hasattr(storage, "list_runs"):
        history_status = "CURSOR_UNAVAILABLE"
        try:
            runs = await storage.list_runs(limit=100, offset=0)
            all_manual = [item for item in (_history_item_from_manual(run) for run in runs) if item]
            if positions["manual"]:
                matching_cursor = next((index for index, item in enumerate(all_manual)
                                        if item["fetch_id"] == positions["manual"]), None)
                if matching_cursor is not None:
                    all_manual = all_manual[matching_cursor + 1:]
                else:
                    all_manual = []
            manual_page = all_manual[:limit]
            manual_has_more = len(all_manual) > limit
            history_truncated = len(runs) == 100 and not manual_has_more
        except StorageError:
            history_status = "PARTIAL"
    else:
        history_status = "LOCAL_LEDGER_ONLY"

    distributed = _request_distributed_fetch(request)
    shared_page = []
    shared_has_more = False
    all_shared_items = []
    if distributed is not None and getattr(distributed, "firestore_shared_live", False):
        try:
            shared_runs = distributed.history(limit=100)
        except Exception:
            history_status = "PARTIAL"
            shared_runs = []
        all_shared_items = [_history_item_from_distributed(item) for item in shared_runs]
        shared_start = 0
        if positions["shared"]:
            matching_cursor = next((index for index, item in enumerate(shared_runs)
                                    if item.get("fetch_id") == positions["shared"]), None)
            shared_start = matching_cursor + 1 if matching_cursor is not None else len(shared_runs)
        remaining_shared = shared_runs[shared_start:]
        shared_page = remaining_shared[:limit + 1]
        shared_has_more = len(remaining_shared) > len(shared_page)
        history_truncated = history_truncated or len(shared_runs) == 100
        for item in shared_page:
            item["_cursor_shared"] = item["fetch_id"]

    all_shared_by_id = {item["fetch_id"]: item for item in all_shared_items}
    local_page = [
        _merge_orphaned_collection_with_shared_fetch(
            item, all_shared_by_id.get(item["fetch_id"])
        )
        for item in local_page
    ]
    local_ids = {item["fetch_id"] for item in local_page}
    manual_page = [item for item in manual_page if item["fetch_id"] not in local_ids]
    existing_ids = local_ids | {item["fetch_id"] for item in manual_page}
    shared_by_id = {item["fetch_id"]: item for item in shared_page}
    for item in local_page + manual_page:
        if item["fetch_id"] in shared_by_id:
            item["_cursor_shared"] = item["fetch_id"]
    shared_page = [item for item in shared_page if item["fetch_id"] not in existing_ids]
    for item in manual_page:
        item["_cursor_manual"] = item["fetch_id"]
    candidates = sorted(local_page + manual_page + shared_page,
                        key=lambda item: (str(item.get("created_at") if item["run_type"] == "MANUAL_ANALYSIS"
                                              else item.get("_cursor_local", [item.get("run_at") or ""])[0]
                                              or item.get("run_at") or item.get("updated_at") or ""), item["fetch_id"]),
                        reverse=True)
    matches = [item for item in candidates if _history_matches(item, q, status, mode)]
    selected = matches[:limit]
    if len(matches) >= limit:
        cutoff = candidates.index(selected[-1])
        consumed = candidates[:cutoff + 1]
    else:
        consumed = candidates
    next_local, next_manual = positions["local"], positions["manual"]
    next_shared = positions["shared"]
    for item in consumed:
        if item["run_type"] == "MANUAL_ANALYSIS":
            next_manual = item["_cursor_manual"]
        else:
            if item.get("_cursor_local"):
                next_local = item["_cursor_local"]
        if item.get("_cursor_shared"):
            next_shared = item["_cursor_shared"]
    has_unconsumed = len(consumed) < len(candidates)
    more = has_unconsumed or local_has_more or manual_has_more or shared_has_more
    for item in selected:
        item.pop("_cursor_local", None)
        item.pop("_cursor_manual", None)
        item.pop("_cursor_shared", None)
    next_cursor = _history_cursor_encode(filters, next_local, next_manual, next_shared) if more else None
    return {
        "items": selected,
        "total": None,
        "offset": None,
        "limit": limit,
        "next_offset": None,
        "next_cursor": next_cursor,
        "duration_available": False,
        "history_source": ("local_sqlite_and_shared_firestore" if distributed is not None
                           and getattr(distributed, "firestore_shared_live", False)
                           else "local_sqlite_and_analysis_storage" if storage is not None
                           else "local_sqlite_fetch_jobs"),
        "manual_history_status": history_status,
        "history_truncated": history_truncated,
        "cursor_unavailable": history_status == "CURSOR_UNAVAILABLE",
    }


@router.get("/runs/history")
async def run_history(
    request: Request,
    q: str = Query(default="", max_length=100),
    status: str = Query(default="", max_length=32),
    mode: str = Query(default="", max_length=24),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    cursor: str | None = Query(default=None, max_length=2048),
):
    if cursor is not None:
        if offset:
            raise HTTPException(422, {"code": "CURSOR_AND_OFFSET_CANNOT_BE_COMBINED"})
        return await _run_history_cursor_page(request, q, status, mode, limit, cursor)
    distributed = _request_distributed_fetch(request)
    shared_runs = []
    history_status = "AVAILABLE"
    history_truncated = False
    if distributed is not None and getattr(distributed, "firestore_shared_live", False):
        try:
            shared_runs = distributed.history(limit=100)
        except Exception:
            history_status = "PARTIAL"
        history_truncated = len(shared_runs) == 100
    shared_by_id = {
        item["fetch_id"]: _history_item_from_distributed(item)
        for item in shared_runs
        if isinstance(item, dict) and isinstance(item.get("fetch_id"), str)
    }
    service = (getattr(getattr(request, "state", None), "collection_service", None)
               or getattr(request.app.state, "collection_service", None))
    if service:
        rows = service.store.local_run_history_rows()
    else:
        rows = []
    items = []
    for row in rows:
        item = dict(row)
        if item.get("source_manifest"):
            try:
                manifest = json.loads(item["source_manifest"])
                manifest = _public_source_manifest(manifest)
                item["source_manifest"] = json.dumps(
                    manifest, ensure_ascii=False, separators=(",", ":")
                )
                item["sources"] = [source.get("source_id") for source in manifest
                                   if isinstance(source, dict)]
            except (TypeError, ValueError):
                manifest = []
                item["sources"] = []
        else:
            manifest = []
            item["sources"] = []
        _attach_run_outcome(item, manifest)
        item["run_type"] = (
            "FETCH"
            if item.get("dataset_id")
            else (
                "COLLECTION_RECONCILIATION"
                if item.get("membership_reconciliation_id")
                else "COLLECTION_PROCESSING"
            )
        )
        item["mode"] = item.pop("data_mode", None)
        item["run_at"] = item.get("updated_at") or item.get("created_at") or item.get("fetched_at")
        item["duration_seconds"] = None
        item = _merge_orphaned_collection_with_shared_fetch(
            item, shared_by_id.get(item.get("fetch_id"))
        )
        haystack = " ".join(
            str(item.get(key) or "")
            for key in ("fetch_id", "run_type", "status", "error_code", "mode", "source_manifest")
        ).casefold()
        if (
            q.casefold() not in haystack
            or (status and (item.get("outcome_status") or item.get("status")) != status)
            or (mode and item.get("mode") != mode)
        ):
            continue
        items.append(item)
    storage = _history_storage(request)
    if storage is not None and hasattr(storage, "list_runs"):
        try:
            manual_runs = await storage.list_runs(limit=100, offset=0)
        except StorageError:
            manual_runs = []
            history_status = "PARTIAL"
        history_truncated = history_truncated or len(manual_runs) == 100
        existing = {str(item.get("fetch_id")) for item in items}
        for run in manual_runs:
            run_id = str(run.get("run_id") or "")
            if not run_id or run_id in existing:
                continue
            manifest = run.get("source_manifest") or run.get("sources") or []
            if not isinstance(manifest, list):
                manifest = []
            sources = [entry.get("source_id") if isinstance(entry, dict) else str(entry) for entry in manifest]
            mode_value = run.get("mode") or run.get("data_mode")
            run_at = run.get("finished_at") or run.get("updated_at") or run.get("created_at")
            item = {
                "fetch_id": run_id,
                "run_type": "MANUAL_ANALYSIS",
                "status": run.get("status") or "UNKNOWN",
                "mode": mode_value,
                "data_mode": mode_value,
                "sources": sources,
                "source_manifest": json.dumps(manifest),
                "quality_flags": run.get("quality_flags") or [],
                "error_code": run.get("error_code") or run.get("error"),
                "stage": run.get("status"),
                "available": run.get("keyword_count"),
                "processed": run.get("scored_count"),
                "received_record_count": run.get("keyword_count"),
                "retained_keyword_count": run.get("scored_count"),
                "rejected_record_count": None,
                "run_at": _iso(run_at),
                "created_at": _iso(run.get("created_at")),
                "updated_at": _iso(run.get("updated_at") or run.get("finished_at")),
                "fetched_at": _iso(run.get("finished_at")),
                "duration_seconds": None,
            }
            haystack = " ".join(str(item.get(key) or "") for key in ("fetch_id", "run_type", "status", "error_code", "mode", "source_manifest")).casefold()
            if q.casefold() not in haystack or (status and item["status"] != status) or (mode and item["mode"] != mode):
                continue
            items.append(item)
            existing.add(run_id)
    else:
        history_status = "LOCAL_LEDGER_ONLY"
    if distributed is not None and getattr(distributed, "firestore_shared_live", False):
        existing = {str(item.get("fetch_id")) for item in items}
        for item in shared_by_id.values():
            if item["fetch_id"] in existing:
                continue
            if not _history_matches(item, q, status, mode):
                continue
            items.append(item)
            existing.add(item["fetch_id"])
    items.sort(key=lambda item: str(item.get("run_at") or item.get("updated_at") or ""), reverse=True)
    for item in items:
        item.pop("_cursor_shared", None)
    return {
        "items": items[offset : offset + limit],
        "total": len(items),
        "offset": offset,
        "limit": limit,
        "next_offset": offset + limit if offset + limit < len(items) else None,
        "duration_available": False,
        "history_source": ("local_sqlite_and_shared_firestore" if distributed is not None
                           and getattr(distributed, "firestore_shared_live", False)
                           else "local_sqlite_and_analysis_storage" if history_status == "AVAILABLE"
                           else "local_sqlite_fetch_jobs"),
        "manual_history_status": history_status,
        "history_truncated": history_truncated,
    }


@router.get("/runs/history/{fetch_id}")
async def run_history_detail(fetch_id: str, request: Request):
    if not fetch_id or len(fetch_id) > 64:
        raise HTTPException(404, "Run not found")
    distributed = _request_distributed_fetch(request)
    shared_result = None
    if distributed is not None and getattr(distributed, "firestore_shared_live", False):
        try:
            shared_result = next(
                (item for item in distributed.history(limit=100)
                 if item.get("fetch_id") == fetch_id),
                None,
            )
        except Exception:
            shared_result = None
    service = (getattr(getattr(request, "state", None), "collection_service", None)
               or getattr(request.app.state, "collection_service", None))
    if service:
        rows = service.store.local_run_history_rows(fetch_id=fetch_id, limit=1)
        row = rows[0] if rows else None
    else:
        row = None
    if row is None and shared_result is not None:
        result = shared_result
        manifest = result.get("source_manifest", [])
        received = sum(source.get("record_count", 0) for source in manifest
                       if isinstance(source, dict)
                       and type(source.get("record_count")) is int
                       and source.get("record_count") >= 0)
        return {"item": {
            "fetch_id": fetch_id,
            "run_type": "FETCH",
            "status": result.get("status"),
            "outcome_status": result.get("status"),
            "stage": result.get("status"),
            "data_mode": result.get("data_mode"),
            "mode": result.get("data_mode"),
            "sources": result.get("sources", []),
            "source_manifest": manifest,
            "received_record_count": received,
            "retained_keyword_count": None,
            "rejected_record_count": None,
            "quality_flags": [],
            "error_code": next((source.get("error_code") for source in manifest
                                 if isinstance(source, dict) and source.get("error_code")), None),
            "created_at": result.get("created_at"),
            "updated_at": result.get("updated_at"),
            "fetched_at": result.get("fetched_at"),
            "run_at": result.get("run_at") or result.get("finished_at") or result.get("updated_at") or result.get("created_at"),
            "duration_seconds": None,
        }, "duration_available": False}
    if row is None:
        storage = _history_storage(request)
        if storage is None or len(fetch_id) != 32 or any(character not in "0123456789abcdef" for character in fetch_id):
            raise HTTPException(404, "Run not found")
        try:
            run = await storage.get_run(fetch_id)
        except StorageError:
            raise HTTPException(503, "Run history is temporarily unavailable") from None
        if run is None:
            raise HTTPException(404, "Run not found")
        manifest = run.get("source_manifest") or run.get("sources") or []
        return {
            "item": {
                "fetch_id": fetch_id,
                "status": run.get("status"),
                "data_mode": run.get("mode") or run.get("data_mode"),
                "source_manifest": manifest,
                "quality_flags": run.get("quality_flags") or [],
                "error_code": run.get("error_code") or run.get("error"),
                "available": run.get("keyword_count"),
                "retained_keyword_count": run.get("scored_count"),
                "duration_seconds": None,
                "created_at": _iso(run.get("created_at")),
                "updated_at": _iso(run.get("updated_at") or run.get("finished_at")),
                "fetched_at": _iso(run.get("finished_at")),
                "run_at": _iso(run.get("finished_at") or run.get("updated_at") or run.get("created_at")),
            },
            "duration_available": False,
        }
    item = dict(row)
    for key in ("source_manifest", "quality_flags"):
        try:
            item[key] = json.loads(item[key]) if item.get(key) else []
        except (TypeError, ValueError):
            item[key] = []
    item["source_manifest"] = _public_source_manifest(item.get("source_manifest"))
    item["run_type"] = "FETCH" if item.get("dataset_id") else (
        "COLLECTION_RECONCILIATION" if item.get("membership_reconciliation_id")
        else "COLLECTION_PROCESSING"
    )
    item["mode"] = item.get("data_mode")
    _attach_run_outcome(item, item.get("source_manifest"))
    item = _merge_orphaned_collection_with_shared_fetch(
        item, _history_item_from_distributed(shared_result) if shared_result else None
    )
    if isinstance(item.get("source_manifest"), str):
        try:
            item["source_manifest"] = json.loads(item["source_manifest"])
        except (TypeError, ValueError):
            item["source_manifest"] = []
    item["run_at"] = item.get("updated_at") or item.get("created_at") or item.get("fetched_at")
    item["duration_seconds"] = None
    return {"item": item, "duration_available": False}
