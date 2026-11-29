"""A rule-based US seasonal planning calendar with user-owned evidence links."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.fetches import validate_public_request_origin
from app.seasonal_calendar import events_for_year

router = APIRouter()


class EventConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    production_lead_days: int = Field(ge=0, le=730)
    shipping_lead_days: int = Field(ge=0, le=730)
    keyword_ids: list[str] = Field(default_factory=list, max_length=20)
    collection_ids: list[str] = Field(default_factory=list, max_length=20)
    product_idea_ids: list[str] = Field(default_factory=list, max_length=20)
    industry_labels: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("keyword_ids", "collection_ids", "product_idea_ids")
    @classmethod
    def unique_ids(cls, values):
        if any(not value.strip() or len(value) > 64 for value in values):
            raise ValueError("linked IDs must be non-empty and at most 64 characters")
        return list(dict.fromkeys(values))

    @field_validator("industry_labels")
    @classmethod
    def clean_industries(cls, values):
        clean = [value.strip() for value in values]
        if any(not value or len(value) > 100 for value in clean):
            raise ValueError("industry labels must be non-empty and at most 100 characters")
        return list(dict.fromkeys(clean))


def _store(request):
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    service = (getattr(request.state, "collection_service", None)
               or getattr(request.app.state, "collection_service", None))
    if service is None:
        raise HTTPException(503, {"code": "SEASONAL_CALENDAR_UNAVAILABLE"})
    return service.store


@router.get("/seasonal-calendar")
def get_calendar(request: Request, year: Annotated[int, Query(ge=2020, le=2100)] | None = None):
    store = _store(request)
    today = datetime.now(timezone.utc).date()
    year = year or today.year
    items = []
    events = events_for_year(year)
    configs = store.get_seasonal_event_configs([event["id"] for event in events])
    for event in events:
        config = configs.get(event["id"]) or {}
        start_date = event.get("date")
        item = {**event, **config}
        item["date"] = start_date.isoformat() if start_date else None
        if event.get("end_date"):
            item["end_date"] = event["end_date"].isoformat()
        item["days_remaining"] = (start_date - today).days if start_date else None
        item["status"] = event.get("status", "RULE_BASED")
        item["production_lead_days"] = config.get("production_lead_days", 0)
        item["shipping_lead_days"] = config.get("shipping_lead_days", 0)
        item["keyword_ids"] = config.get("keyword_ids", [])
        item["collection_ids"] = config.get("collection_ids", [])
        item["product_idea_ids"] = config.get("product_idea_ids", [])
        item["industry_labels"] = config.get("industry_labels", [])
        item["preparation_start"] = ((start_date - timedelta(
            days=item["production_lead_days"] + item["shipping_lead_days"])).isoformat()
            if start_date else None)
        items.append(item)
    return {"year": year, "countdown_basis": "UTC_DATE", "items": items}


@router.patch("/seasonal-calendar/{event_id}")
def update_event_config(event_id: str, value: EventConfigInput, request: Request):
    if event_id not in {item["id"] for year in (2026, 2027, 2028, 2029, 2030)
                         for item in events_for_year(year)}:
        raise HTTPException(404, {"code": "SEASONAL_EVENT_NOT_FOUND"})
    store = _store(request)
    for keyword_id in value.keyword_ids:
        if store.collection_keyword_record(keyword_id) is None:
            raise HTTPException(422, {"code": "SEASONAL_KEYWORD_NOT_FOUND", "id": keyword_id})
    for collection_id in value.collection_ids:
        if not store.collection_exists(collection_id):
            raise HTTPException(422, {"code": "SEASONAL_COLLECTION_NOT_FOUND", "id": collection_id})
    record = {"id": event_id, **value.model_dump(), "updated_at": datetime.now(timezone.utc).isoformat()}
    return store.save_seasonal_event_config(record)
