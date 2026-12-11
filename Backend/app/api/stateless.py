"""Bounded compute APIs that accept all user data with each request."""

from datetime import date
from hashlib import sha256
from math import isfinite
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.algorithms.trend_state import classify_trend, classify_youtube_search_import
from app.api.fetches import validate_public_request_origin
from app.sources.google_trends.youtube_csv import (
    YoutubeTrendsCsvError,
    parse_explore_csv,
)

router = APIRouter()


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
    observations: list[ObservationInput] = Field(max_length=2048)
    cohort_observations: list[CohortObservationInput] = Field(default_factory=list, max_length=2048)
    top_list_censored: StrictBool = False
    geography_population_size: int | None = Field(default=None, ge=1, le=100_000_000)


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
