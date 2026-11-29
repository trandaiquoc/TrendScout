"""Persisted owner-authored watch items with source-backed change snapshots."""

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.collections import _mutating, _service

router = APIRouter()
WatchType = Literal["KEYWORD", "COLLECTION", "NICHE", "PRODUCT_OPPORTUNITY"]


class WatchlistInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: WatchType
    entity_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=180)


def _decoded(value):
    if isinstance(value, dict):
        return value
    try:
        result = json.loads(value) if isinstance(value, str) else {}
    except (TypeError, json.JSONDecodeError):
        return {}
    return result if isinstance(result, dict) else {}


def _keyword_snapshot_from_row(row):
    evidence = _decoded(row["evidence"])
    entries = evidence.get("evidence") if isinstance(evidence.get("evidence"), list) else []
    metric = next((entry for entry in entries if isinstance(entry, dict)
                   and (entry.get("views_ceil") is not None or entry.get("approximate_views") is not None)), evidence)
    return {
        "label": row["keyword"], "source": row["source"], "observed_at": row["observed_at"],
        "data_mode": row["data_mode"], "metric": metric.get("views_ceil", metric.get("approximate_views")),
        "provider_rank": metric.get("provider_rank"),
    }


def _keyword_snapshot(store, identifier):
    row = store.collection_keyword_record(identifier)
    return _keyword_snapshot_from_row(row) if row is not None else None


def _collection_snapshot(store, identifier):
    item = next((entry for entry in store.list_collections() if entry.get("id") == identifier), None)
    if not item or item.get("status") != "ACTIVE":
        return None
    return {"label": item["name"], "updated_at": item.get("updated_at"),
            "keyword_count": item.get("direct_membership_count", item.get("membership_count"))}


def _product_snapshot(ai_service, identifier):
    if ai_service is None:
        return None
    page = ai_service.list_product_ideas(idea_id=identifier, limit=1, offset=0)
    item = page.get("items", [None])[0] if page.get("items") else None
    if not item:
        return None
    display = item.get("display") if isinstance(item.get("display"), dict) else {}
    return {"label": display.get("product_name") or item.get("recommendation", {}).get("product_name", ""),
            "updated_at": item.get("updated_at"), "status": item.get("status"),
            "evidence_status": item.get("evidence_status")}


def _batch_current_snapshots(entries, service, ai_service):
    keywords = service.store.keyword_records_by_ids(
        item["entity_id"] for item in entries if item["entity_type"] == "KEYWORD"
    )
    keyword_snapshots = {row["id"]: _keyword_snapshot_from_row(row) for row in keywords}
    collections = service.store.list_collections()
    collection_snapshots = {
        item["id"]: {"label": item["name"], "updated_at": item.get("updated_at"),
                      "keyword_count": item.get("direct_membership_count", item.get("membership_count"))}
        for item in collections if item.get("status") == "ACTIVE"
    }
    product_page = (ai_service.list_product_ideas(limit=500, offset=0)
                    if ai_service is not None and any(
                        item["entity_type"] == "PRODUCT_OPPORTUNITY" for item in entries
                    ) else {"items": []})
    product_snapshots = {}
    for item in product_page.get("items", []):
        display = item.get("display") if isinstance(item.get("display"), dict) else {}
        product_snapshots[item["id"]] = {
            "label": display.get("product_name") or item.get("recommendation", {}).get("product_name", ""),
            "updated_at": item.get("updated_at"), "status": item.get("status"),
            "evidence_status": item.get("evidence_status"),
        }
    snapshots = {}
    for item in entries:
        entity_type, identifier = item["entity_type"], item["entity_id"]
        snapshots[item["id"]] = (
            keyword_snapshots.get(identifier) if entity_type == "KEYWORD" else
            collection_snapshots.get(identifier) if entity_type == "COLLECTION" else
            product_snapshots.get(identifier) if entity_type == "PRODUCT_OPPORTUNITY" else None
        )
    return snapshots


def _current_snapshot(entry, service, ai_service):
    entity_type, identifier = entry["entity_type"], entry["entity_id"]
    if entity_type == "KEYWORD":
        return _keyword_snapshot(service.store, identifier)
    if entity_type == "COLLECTION":
        return _collection_snapshot(service.store, identifier)
    if entity_type == "PRODUCT_OPPORTUNITY":
        return _product_snapshot(ai_service, identifier)
    return None


def _view(entry, current):
    baseline = _decoded(entry.get("baseline"))
    if current is None:
        state = "UNAVAILABLE"
    elif current == baseline:
        state = "UNCHANGED"
    else:
        state = "CHANGED"
    return {**entry, "baseline": baseline, "current": current, "change_state": state}


@router.get("/watchlist")
def list_watchlist(
    request: Request,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100000),
):
    service = _service(request)
    page = service.store.list_watchlist(limit=limit, offset=offset)
    ai_service = getattr(request.app.state, "ai_service", None)
    current = _batch_current_snapshots(page["items"], service, ai_service)
    return {**page, "items": [_view(item, current.get(item["id"])) for item in page["items"]]}


@router.post("/watchlist", status_code=201)
def follow(value: WatchlistInput, request: Request):
    _mutating(request)
    service = _service(request)
    identifier = value.entity_id.strip()
    label = value.label.strip()
    if not identifier or not label:
        raise HTTPException(422, {"code": "WATCHLIST_FIELDS_REQUIRED"})
    ai_service = getattr(request.app.state, "ai_service", None)
    if value.entity_type == "KEYWORD":
        snapshot = _keyword_snapshot(service.store, identifier)
    elif value.entity_type == "COLLECTION":
        snapshot = _collection_snapshot(service.store, identifier)
    elif value.entity_type == "PRODUCT_OPPORTUNITY":
        if not re.fullmatch(r"[a-f0-9]{32}", identifier):
            snapshot = None
        else:
            snapshot = _product_snapshot(ai_service, identifier)
    else:
        snapshot = None
    if value.entity_type != "NICHE" and snapshot is None:
        raise HTTPException(422, {"code": "WATCHLIST_ENTITY_NOT_FOUND"})
    if value.entity_type == "NICHE":
        identifier = " ".join(identifier.casefold().split())
        label = label[:180]
        snapshot = {"label": label, "observed_at": None, "observation_status": "NOT_AVAILABLE"}
    elif snapshot.get("label"):
        label = snapshot["label"]
    record = {
        "id": uuid.uuid4().hex, "entity_type": value.entity_type, "entity_id": identifier,
        "label": label, "baseline": snapshot or {}, "created_at": datetime.now(timezone.utc).isoformat(),
    }
    item = service.store.add_watchlist(record)
    return _view(item, _current_snapshot(item, service, ai_service))


@router.delete("/watchlist/{entry_id}", status_code=204)
def unfollow(entry_id: str, request: Request):
    _mutating(request)
    if not re.fullmatch(r"[a-f0-9]{32}", entry_id):
        raise HTTPException(404, {"code": "WATCHLIST_ENTRY_NOT_FOUND"})
    if not _service(request).store.remove_watchlist(entry_id):
        raise HTTPException(404, {"code": "WATCHLIST_ENTRY_NOT_FOUND"})
