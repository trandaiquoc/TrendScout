"""Combined read for the first dashboard view."""

import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Query, Request

from app.api.analytics import (
    build_local_run_history_projection,
    dashboard_analytics_projection,
    refresh_analytics_projection_ages,
)
from app.api.analytics import (
    overview as analytics_overview,
)
from app.api.collections import collection_workbench_for_service
from app.api.datasets import (
    latest_dashboard_keywords,
    latest_dataset,
    latest_keywords_for_service,
)
from app.api.fetches import validate_public_request_origin
from app.api.research import research_bootstrap_for_service

router = APIRouter()
_LATEST_SUMMARY_NOT_PROVIDED = object()
_DASHBOARD_KEYWORD_FIELDS = frozenset({
    "id", "keyword", "source", "project", "observed_at", "data_mode", "eligible",
})
_DASHBOARD_NEW_KEYWORD_FIELDS = frozenset({"id", "keyword", "source", "first_saved_at"})
_DASHBOARD_METRIC_FIELDS = frozenset({
    "data_source", "views_ceil", "approximate_views", "provider_rank",
    "search_volume_display", "search_volume", "search_volume_semantics",
})
_DASHBOARD_TREND_FIELDS = frozenset({"active", "increase_percentage"})


def _dashboard_evidence_projection(value):
    if not isinstance(value, dict):
        return {}
    projected = {key: value[key] for key in _DASHBOARD_METRIC_FIELDS if key in value}
    clusters = value.get("trend_clusters")
    if isinstance(clusters, list):
        projected["trend_clusters"] = [
            {key: item[key] for key in (_DASHBOARD_METRIC_FIELDS | _DASHBOARD_TREND_FIELDS)
             if key in item and (key != "increase_percentage"
                                 or (type(item[key]) in {int, float}
                                     and abs(item[key]) < float("inf")))}
            for item in clusters[:4] if isinstance(item, dict)
        ]
    evidence = value.get("evidence")
    if isinstance(evidence, list):
        projected["evidence"] = [
            {key: item[key] for key in ({"source_id"} | _DASHBOARD_METRIC_FIELDS)
             if key in item}
            for item in evidence[:8] if isinstance(item, dict)
        ]
    return projected


def dashboard_keyword_projection(payload):
    """Keep only the keyword fields rendered in Dashboard lists and links."""
    if not isinstance(payload, dict):
        return {"items": [], "total": 0, "limit": 0, "offset": 0, "next_offset": None}
    result = {key: value for key, value in payload.items() if key != "items"}
    items = payload.get("items")
    result["items"] = [
        {
            **{key: row[key] for key in _DASHBOARD_KEYWORD_FIELDS if key in row},
            "evidence": _dashboard_evidence_projection(row.get("evidence")),
        }
        for row in items if isinstance(row, dict)
    ] if isinstance(items, list) else []
    return result


def dashboard_new_keyword_projection(payload):
    """Keep the first-saved keyword summary bounded and free of internal fields."""
    if not isinstance(payload, dict):
        return {"items": [], "total": None, "window_days": 7,
                "legacy_rows_excluded": True, "available": False}
    items = payload.get("items")
    return {
        "items": [
            {key: row[key] for key in _DASHBOARD_NEW_KEYWORD_FIELDS if key in row}
            for row in items if isinstance(row, dict)
        ][:20] if isinstance(items, list) else [],
        "total": payload.get("total") if type(payload.get("total")) is int
        and payload.get("total") >= 0 else None,
        "window_days": payload.get("window_days") if type(payload.get("window_days")) is int
        and 1 <= payload.get("window_days") <= 30 else 7,
        "legacy_rows_excluded": True,
        "available": payload.get("available", True) is True,
    }


def dashboard_dataset_projection(analytics):
    """Reuse the persisted snapshot and ledger totals already read for Dashboard."""
    if not isinstance(analytics, dict):
        return None
    snapshot = analytics.get("latest_dataset")
    totals = analytics.get("keyword_totals")
    if not isinstance(snapshot, dict) or not isinstance(totals, dict):
        return None
    result = dict(snapshot)
    manifest = result.get("source_manifest")
    result["sources"] = [
        item["source_id"] for item in manifest
        if isinstance(item, dict) and isinstance(item.get("source_id"), str)
    ] if isinstance(manifest, list) else []
    snapshot_count = result.get("retained_keyword_count")
    ledger_count = totals.get("unique")
    if type(snapshot_count) is not int or type(ledger_count) is not int:
        return None
    result["snapshot_retained_keyword_count"] = snapshot_count
    result["retained_keyword_count"] = ledger_count
    result["ledger_coverage_status"] = (
        "MIXED_OR_UNKNOWN" if snapshot_count < ledger_count else "SNAPSHOT_ONLY"
    )
    if result["ledger_coverage_status"] == "MIXED_OR_UNKNOWN":
        result["quality_flags"] = sorted(set(result.get("quality_flags") or [])
                                          | {"PRIOR_LEDGER_COVERAGE_UNKNOWN"})
    result["coverage_status"] = "PARTIAL" if result.get("status") == "PARTIAL" else "RECORDED"
    result["restoration_status"] = "CACHED"
    timestamp = result.get("created_at") or result.get("fetched_at")
    try:
        observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("timezone missing")
    except (AttributeError, TypeError, ValueError):
        result["age_seconds"] = None
    else:
        result["age_seconds"] = max(
            0, int((datetime.now(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds())
        )
    return result


def build_default_dashboard_bootstrap(
    service, *, available_sources, latest_summary=_LATEST_SUMMARY_NOT_PROVIDED,
):
    """Build the exact default dashboard response from one restored store."""
    from app.api.algorithms import algorithm_results_for_service

    if service is None:
        raise ValueError("dashboard read model requires a collection service")
    latest = (service.store.latest_dataset()
              if latest_summary is _LATEST_SUMMARY_NOT_PROVIDED else latest_summary)
    request = SimpleNamespace(
        state=SimpleNamespace(
            collection_service=service,
            latest_dataset_summary_available=True,
            latest_dataset_summary=latest,
        ),
        app=SimpleNamespace(state=SimpleNamespace(
            collection_service=service,
            public_fetch_enabled=True,
            public_fetch_source_ids=tuple(sorted(available_sources)),
            settings=SimpleNamespace(environment_profile="vercel"),
        )),
    )
    keyword_page = latest_keywords_for_service(
        service, limit=100, offset=0, include_algorithm_results=False,
    )
    dashboard_keywords = {
        **keyword_page,
        "items": keyword_page.get("items", [])[:20],
        "limit": 20,
        "offset": 0,
        "next_offset": 20 if keyword_page.get("total", 0) > 20 else None,
    }
    collection_keyword_page = {
        **keyword_page,
        "items": keyword_page.get("items", [])[:25],
        "limit": 25,
        "offset": 0,
        "next_offset": 25 if keyword_page.get("total", 0) > 25 else None,
    }
    new_keyword_reader = getattr(service.store, "dashboard_new_keywords", None)
    new_keywords = new_keyword_reader(window_days=7, limit=5) if callable(new_keyword_reader) else None
    return {
        "item": latest_dataset(request).get("item"),
        "analytics": analytics_overview(request),
        "keywords": dashboard_keywords,
        "new_keywords": dashboard_new_keyword_projection(new_keywords),
        "collections": collection_workbench_for_service(
            service, keyword_page=collection_keyword_page,
        ),
        "algorithm_results": algorithm_results_for_service(service, limit=100),
        "run_history": build_local_run_history_projection(service, limit=20),
        "research": research_bootstrap_for_service(
            service, keyword_page=keyword_page,
        ),
    }


def _refresh_projection_ages(payload):
    # The cached read model also carries full Collections, Algorithm and
    # Research projections. The Dashboard returns only these four keys, so
    # copying unrelated nested rows here adds latency without protecting data
    # that this projection never mutates.
    value = {
        key: payload[key]
        for key in ("item", "analytics", "keywords", "new_keywords")
        if isinstance(payload, dict) and key in payload
    }
    now = datetime.now(timezone.utc)
    item = value.get("item")
    if isinstance(item, dict):
        item = dict(item)
        value["item"] = item
        timestamp = item.get("created_at") or item.get("fetched_at")
        try:
            observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if observed.tzinfo is None or observed.utcoffset() is None:
                raise ValueError("timezone missing")
        except (AttributeError, TypeError, ValueError):
            item["age_seconds"] = None
        else:
            item["age_seconds"] = max(
                0, int((now - observed.astimezone(timezone.utc)).total_seconds())
            )
    if isinstance(value.get("analytics"), dict):
        value["analytics"] = refresh_analytics_projection_ages(value["analytics"])
    return value


@router.get("/dashboard/bootstrap")
async def dashboard_bootstrap(
    request: Request,
    q: str = Query(default="", max_length=100),
    state: str = Query(
        default="all",
        pattern="^(all|unassigned|ai|manual|mixed|needs_review|excluded|non_topic)$",
    ),
    classification: Literal["all", "CLASSIFIED", "AMBIGUOUS", "UNKNOWN", "INELIGIBLE"] = "all",
    evidence: Literal["all", "metric", "algorithm", "missing"] = "all",
    topic_category_id: str = Query(default="", max_length=100),
    collection_ids: list[str] = Query(default=[]),
    source: str = Query(default="", max_length=100),
    sort: str = Query(default="recent", pattern="^(recent|keyword|views|rank)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    include_algorithm_results: bool = False,
):
    """Read initial dashboard data from one restored SQLite snapshot."""
    is_default = (
        q == "" and state == "all" and classification == "all" and evidence == "all"
        and not topic_category_id and not collection_ids and source == "" and sort == "recent"
        and date_from is None and date_to is None and limit == 20 and offset == 0
        and include_algorithm_results is False
    )
    if (is_default and getattr(request.state, "dashboard_bootstrap_available", False)
            and isinstance(getattr(request.state, "dashboard_bootstrap", None), dict)):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        projection = _refresh_projection_ages(request.state.dashboard_bootstrap)
        result = {key: projection[key] for key in ("item", "analytics", "keywords")}
        result["analytics"] = dashboard_analytics_projection(result["analytics"])
        result["keywords"] = dashboard_keyword_projection(result["keywords"])
        result["new_keywords"] = dashboard_new_keyword_projection(projection.get("new_keywords"))
        return result

    request_state = getattr(request, "state", None)
    app_state = getattr(getattr(request, "app", None), "state", None)
    service = (getattr(request_state, "collection_service", None)
               or getattr(app_state, "collection_service", None))
    postgres_dashboard = callable(
        getattr(getattr(service, "store", None), "search_dashboard_keywords", None)
    )
    dashboard_unfiltered = (
        q == "" and state == "all" and classification == "all" and evidence == "all"
        and not topic_category_id and not collection_ids and source == ""
        and date_from is None and date_to is None
    )
    new_keyword_reader = getattr(getattr(service, "store", None), "dashboard_new_keywords", None)
    new_keywords_read = (
        asyncio.to_thread(new_keyword_reader, window_days=7, limit=5)
        if callable(new_keyword_reader) else asyncio.sleep(0, result=None)
    )
    dataset, analytics, keywords, new_keywords = await asyncio.gather(
        (asyncio.sleep(0, result=None) if postgres_dashboard
         else asyncio.to_thread(latest_dataset, request)),
        asyncio.to_thread(analytics_overview, request, summary_only=True),
        asyncio.to_thread(
            latest_dashboard_keywords,
            request,
            q=q,
            state=state,
            classification=classification,
            evidence=evidence,
            topic_category_id=topic_category_id,
            collection_ids=collection_ids,
            source=source,
            sort=sort,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
            include_algorithm_results=include_algorithm_results,
            dashboard_unfiltered=dashboard_unfiltered,
        ),
        new_keywords_read,
    )
    if postgres_dashboard:
        if dashboard_unfiltered:
            total = analytics.get("keyword_totals", {}).get("unique")
            if type(total) is int and isinstance(keywords, dict):
                keywords["total"] = total
                keywords["next_offset"] = (
                    offset + limit if offset + limit < total else None
                )
        item = dashboard_dataset_projection(analytics)
        if item is None and (analytics.get("keyword_totals", {}).get("unique", 0) or 0):
            dataset = await asyncio.to_thread(latest_dataset, request)
            item = dataset.get("item")
    else:
        item = dataset.get("item")
    return {
        "item": item,
        "analytics": analytics,
        "keywords": dashboard_keyword_projection(keywords),
        "new_keywords": dashboard_new_keyword_projection(new_keywords),
    }
