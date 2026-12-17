"""Bounded compute APIs that accept all user data with each request."""

import json
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from ipaddress import ip_address
from math import isfinite
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from app.algorithms.trend_state import classify_trend, classify_youtube_search_import
from app.ai.product_eligibility import ASSESSMENT_VERSION, assess_product_eligibility
from app.api.fetches import validate_public_request_origin
from app.collections.top_hot import build_collection_top_hot
from app.sources.catalog import WIKIMEDIA_SOURCE_ID
from app.sources.google_trends.youtube_csv import (
    YoutubeTrendsCsvError,
    parse_explore_csv,
)
from app.sources.wikimedia.adapter import WikimediaAdapter

router = APIRouter()
MAX_COLLECTION_TOP_HOT_REQUEST_BYTES = 8 * 1024 * 1024
MAX_PRODUCT_ELIGIBILITY_ITEMS = 250


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    geography: str = Field(min_length=1, max_length=128)
    value: float | None
    source_id: str = Field(min_length=1, max_length=100)
    metric: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=100)
    geography_count: int | None = Field(default=None, ge=1, le=100_000)

    @field_validator("value", mode="before")
    @classmethod
    def validate_value(cls, value):
        if value is None:
            return value
        if type(value) not in {int, float} or not isfinite(value):
            raise ValueError("value must be a finite number or null")
        return value

    @field_validator("geography_count", mode="before")
    @classmethod
    def validate_geography_count(cls, value):
        if value is not None and type(value) is not int:
            raise ValueError("geography_count must be an integer")
        return value


class CohortObservationInput(ObservationInput):
    keyword: str = Field(min_length=1, max_length=256)


class SourceTrendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=100)
    keyword: str = Field(min_length=1, max_length=256)
    metric: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=100)
    analysis_date: date
    observations: list[ObservationInput] = Field(max_length=15_000)
    cohort_observations: list[CohortObservationInput] = Field(default_factory=list, max_length=15_000)
    top_list_censored: StrictBool = False
    geography_population_size: int | None = Field(default=None, ge=1, le=100_000_000)


class ProductEligibilityItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=160)
    keyword: str = Field(min_length=1, max_length=256)
    categories: list[str] = Field(default_factory=list, max_length=40)


class ProductEligibilityBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ProductEligibilityItem] = Field(min_length=1, max_length=MAX_PRODUCT_ELIGIBILITY_ITEMS)

    @model_validator(mode="after")
    def validate_unique_ids_and_size(self):
        ids = [item.id for item in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("item IDs must be unique")
        payload = json.dumps(self.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > 512 * 1024:
            raise ValueError("product eligibility batch exceeds 512 KiB")
        return self


class YoutubeTrendsCsvImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    csv_text: str = Field(min_length=1, max_length=1_000_000)
    period_start: str = Field(min_length=10, max_length=10)
    period_end: str = Field(min_length=10, max_length=10)
    language_scope: str = Field(
        default="unknown",
        pattern="^(unknown|English requested; provider language unfiltered)$",
    )

    @field_validator("csv_text")
    @classmethod
    def validate_csv_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 1_000_000:
            raise ValueError("csv_text exceeds 1 MB")
        return value


class WikimediaDailyFetchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_date: date


class CollectionTopHotRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=160)
    keyword: str = Field(min_length=1, max_length=256)
    source: str = Field(min_length=1, max_length=100)
    data_mode: str = Field(pattern="^(LIVE|SYNTHETIC)$")
    eligible: StrictBool = True
    observed_at: str | None = Field(default=None, max_length=40)
    top_hot_evidence_id: str | None = Field(default=None, max_length=200)
    evidence: dict[str, Any] = Field(default_factory=dict)


class CollectionTopHotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collection_id: str = Field(min_length=1, max_length=160)
    collection_name: str = Field(min_length=1, max_length=120)
    records: list[CollectionTopHotRecord] = Field(max_length=1000)

    @model_validator(mode="after")
    def validate_request_size(self):
        payload = json.dumps(self.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > MAX_COLLECTION_TOP_HOT_REQUEST_BYTES:
            raise ValueError("Collection Top Hot request exceeds the 8 MiB limit")
        return self


@router.post("/stateless/algorithms/source-trend-state")
def replay_source_trend_state(payload: SourceTrendRequest, request: Request) -> dict[str, Any]:
    """Run existing algorithm v5 without reading or writing a server-side store."""
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    result = classify_trend(
        source_id=payload.source_id,
        keyword=payload.keyword,
        metric=payload.metric,
        unit=payload.unit,
        analysis_date=payload.analysis_date,
        observations=[item.model_dump() for item in payload.observations],
        cohort_observations=[item.model_dump() for item in payload.cohort_observations],
        top_list_censored=payload.top_list_censored,
        geography_population_size=payload.geography_population_size,
    )
    if result.get("algorithm_version") != "5":
        raise HTTPException(500, {"code": "ALGORITHM_VERSION_MISMATCH"})
    return {
        "status": "COMPLETED",
        "algorithm_id": "source-trend-state",
        "algorithm_version": "5",
        "result": result,
        "storage": "NONE",
    }


@router.post("/stateless/product-eligibility/batch")
def assess_product_eligibility_batch(payload: ProductEligibilityBatchRequest, request: Request) -> dict[str, Any]:
    """Apply the shared generalized product screen to a bounded keyword batch."""
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    return {"status": "COMPLETED", "assessment_version": ASSESSMENT_VERSION,
            "items": [{"id": item.id, **assess_product_eligibility(item.categories, keyword=item.keyword)}
                      for item in payload.items]}


@router.post("/stateless/collections/top-hot")
def calculate_collection_top_hot(payload: CollectionTopHotRequest, request: Request) -> dict[str, Any]:
    """Reuse the existing comparable Collection ranking without server persistence."""
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    result = build_collection_top_hot(
        [record.model_dump() for record in payload.records],
        collection_id=payload.collection_id,
        collection_name=payload.collection_name,
    )
    return {**result, "storage": "NONE"}


@router.post("/stateless/imports/youtube-trends-csv")
def parse_youtube_trends_csv(
    payload: YoutubeTrendsCsvImportRequest, request: Request,
) -> dict[str, Any]:
    """Reuse the official CSV parser and v5 mapping without writing a server store."""
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    try:
        parsed = parse_explore_csv(
            payload.csv_text.encode("utf-8"),
            geography="US",
            period_start=payload.period_start,
            period_end=payload.period_end,
            language_scope=payload.language_scope,
        )
    except YoutubeTrendsCsvError as exc:
        raise HTTPException(422, {"code": "INVALID_YOUTUBE_TRENDS_CSV", "detail": str(exc)}) from None
    items = list(parsed["queries"])
    analyses = classify_youtube_search_import(
        [{
            "source_id": parsed["source_id"],
            "canonical_keyword": item["query"],
            "property": parsed["property"],
            "geography": parsed["geography"],
            "observation_date": parsed["observation_period"]["end"],
            "youtube_search_queries": {"top": item["top"], "rising": item["rising"]},
        } for item in items],
        observation_period_end=parsed["observation_period"]["end"],
    )
    records = []
    for item in items:
        identity = sha256(
            f"{parsed['source_id']}\n{parsed['csv_sha256']}\n{payload.period_start}\n"
            f"{payload.period_end}\n{payload.language_scope}\n{item['query'].casefold()}".encode("utf-8"),
        ).hexdigest()[:32]
        records.append({
            "type": "youtube_query",
            "id": identity,
            "source_id": parsed["source_id"],
            "provider_id": parsed["provider_id"],
            "property": parsed["property"],
            "keyword": item["query"],
            "geography": parsed["geography"],
            "language_scope": parsed["language_scope"],
            "observation_period": parsed["observation_period"],
            "observation_date": parsed["observation_period"]["end"],
            "delivery_state": "IMPORTED",
            "delivery_mode": parsed["delivery_mode"],
            "automatic_fetch": False,
            "csv_sha256": parsed["csv_sha256"],
            "top": item["top"],
            "rising": item["rising"],
            "trend_analysis": analyses.get(item["query"]),
            "metric_definitions": parsed["metric_definitions"],
            "source_url": "https://trends.google.com/trends/explore",
        })
    return {
        "status": "PARSED",
        "source_id": parsed["source_id"],
        "provider_id": parsed["provider_id"],
        "property": parsed["property"],
        "geography": parsed["geography"],
        "language_scope": parsed["language_scope"],
        "observation_period": parsed["observation_period"],
        "data_mode": "LIVE",
        "delivery_mode": "OFFICIAL_CSV_IMPORT",
        "automatic_fetch": False,
        "csv_sha256": parsed["csv_sha256"],
        "query_count": len(records),
        "top_row_count": parsed["top_row_count"],
        "rising_row_count": parsed["rising_row_count"],
        "records": records,
        "storage": "NONE",
    }


@router.post("/stateless/sources/wikimedia/daily")
async def fetch_wikimedia_daily(payload: WikimediaDailyFetchRequest, request: Request) -> dict[str, Any]:
    """Fetch one bounded Wikimedia US top-page snapshot without server persistence."""
    settings = request.app.state.settings
    profile = settings.environment_profile
    if profile == "local":
        try:
            is_loopback = ip_address(request.client.host).is_loopback
        except (AttributeError, ValueError):
            is_loopback = False
        if not is_loopback:
            raise HTTPException(404, {"code": "LOCAL_SOURCE_FETCH_ONLY"})
    elif profile != "test":
        raise HTTPException(404, {"code": "LOCAL_SOURCE_FETCH_ONLY"})
    validate_public_request_origin(request, profile)
    if settings.run_mode != "live":
        raise HTTPException(409, {"code": "LIVE_FETCH_DISABLED_FOR_RUN_MODE"})
    if WIKIMEDIA_SOURCE_ID not in settings.enabled_source_ids:
        raise HTTPException(409, {"code": "SOURCE_DISABLED"})
    today_utc = datetime.now(timezone.utc).date()
    if not today_utc - timedelta(days=7) <= payload.observation_date < today_utc:
        raise HTTPException(422, {"code": "OBSERVATION_DATE_OUT_OF_RANGE"})

    factory = getattr(request.app.state, "wikimedia_adapter_factory", WikimediaAdapter)
    adapter = factory(settings=settings)
    started_at = datetime.now(timezone.utc).isoformat()
    snapshot, observations = await adapter.fetch_day(payload.observation_date)
    data_mode = getattr(adapter, "data_mode", "LIVE")
    if data_mode not in {"LIVE", "SYNTHETIC"}:
        raise HTTPException(502, {"code": "SOURCE_DATA_MODE_INVALID"})
    if len(observations) > 2000:
        raise HTTPException(502, {"code": "SOURCE_RESULT_LIMIT_EXCEEDED"})

    provider_id = settings.provider_ids[WIKIMEDIA_SOURCE_ID]
    fetched_at = snapshot.fetched_at.isoformat()
    keywords = []
    source_observations = []
    for item in observations:
        identity = sha256(
            f"{WIKIMEDIA_SOURCE_ID}\n{payload.observation_date}\n{item.project}\n{item.article_original}".encode("utf-8"),
        ).hexdigest()[:32]
        keyword_id = f"wikimedia-{identity}"
        observation_id = f"wikimedia-observation-{identity}"
        keywords.append({
            "type": "keyword", "id": keyword_id,
            "keyword": item.canonical_keyword or item.article_display,
            "source_id": WIKIMEDIA_SOURCE_ID, "provider_id": provider_id,
            "geography": "US", "observation_date": payload.observation_date.isoformat(),
            "collected_at": fetched_at,
            "evidence": {
                "metric": "views_ceil", "unit": "approx_pageviews_upper_bound",
                "value": item.views_ceil, "provider_rank": item.provider_rank,
                "top_list_censored": True,
            },
            "source_observation_id": observation_id,
            "source_url": item.source_url,
            "quality_flags": list(item.quality_flags),
        })
        source_observations.append({
            "type": "source_observation", "id": observation_id,
            "source_id": WIKIMEDIA_SOURCE_ID, "provider_id": provider_id,
            "keyword_id": keyword_id, "geography": "US",
            "observation_date": payload.observation_date.isoformat(),
            "collected_at": fetched_at, "project": item.project,
            "article": item.article_original, "metric": "views_ceil",
            "unit": "approx_pageviews_upper_bound", "value": item.views_ceil,
            "provider_rank": item.provider_rank, "source_url": item.source_url,
            "quality_flags": list(item.quality_flags),
        })

    fetch_id = sha256(
        f"{WIKIMEDIA_SOURCE_ID}\n{payload.observation_date}\n{fetched_at}".encode("utf-8"),
    ).hexdigest()[:32]
    for record in keywords:
        record["fetch_id"] = fetch_id
    for record in source_observations:
        record["fetch_id"] = fetch_id
    snapshot_id = f"wikimedia-snapshot-{fetch_id}"
    source_snapshot = {
        "type": "source_snapshot", "id": snapshot_id,
        "source_id": WIKIMEDIA_SOURCE_ID, "provider_id": provider_id,
        "data_mode": data_mode,
        "geography": "US", "access": snapshot.access,
        "observation_date": snapshot.observation_date.isoformat(),
        "collected_at": fetched_at, "fetch_status": snapshot.fetch_status.value,
        "http_status": snapshot.http_status, "item_count": snapshot.item_count,
        "rejected_count": snapshot.rejected_count, "request_count": snapshot.request_count,
        "request_url": snapshot.request_url,
        "metric": "views_ceil", "unit": "approx_pageviews_upper_bound",
        "top_list_censored": True,
    }
    fetch_run = {
        "type": "fetch_run", "id": fetch_id,
        "fetch_id": fetch_id, "run_type": "FETCH", "sources": [WIKIMEDIA_SOURCE_ID],
        "source_ids": [WIKIMEDIA_SOURCE_ID], "status": snapshot.fetch_status.value,
        "outcome_status": snapshot.fetch_status.value, "data_mode": data_mode, "mode": data_mode,
        "run_at": fetched_at, "started_at": started_at, "completed_at": fetched_at,
        "observation_date": payload.observation_date.isoformat(),
        "observation_start": payload.observation_date.isoformat(),
        "observation_end": payload.observation_date.isoformat(),
        "available": snapshot.item_count, "processed": len(keywords),
        "received_record_count": snapshot.item_count, "retained_record_count": len(keywords),
        "rejected_record_count": snapshot.rejected_count,
        "record_count": len(keywords), "request_count": snapshot.request_count,
        "source_manifest": [{
            "source_id": WIKIMEDIA_SOURCE_ID, "status": snapshot.fetch_status.value,
            "record_count": len(keywords),
            "coverage": {
                "provider_returned_records": snapshot.item_count,
                "accepted_records": len(keywords) if snapshot.item_count is not None else None,
                "rejected_records": snapshot.rejected_count,
                "provider_request_count": snapshot.request_count, "source_fetched_at": fetched_at,
                "metric": "views_ceil", "unit": "approx_pageviews_upper_bound",
            },
        }],
        "source_snapshot_ids": [snapshot_id],
    }
    return {
        "status": snapshot.fetch_status.value, "data_mode": data_mode, "fetch_run": fetch_run,
        "source_snapshot": source_snapshot, "keywords": keywords,
        "source_observations": source_observations, "storage": "NONE",
    }
