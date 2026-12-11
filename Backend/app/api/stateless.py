"""Bounded compute APIs that accept all user data with each request."""

from datetime import date
from math import isfinite
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.algorithms.trend_state import classify_trend
from app.api.fetches import validate_public_request_origin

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
