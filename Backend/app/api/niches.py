"""User-authored product niche workspaces linked to retained market evidence."""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.fetches import validate_public_request_origin

router = APIRouter()


class NicheInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1200)
    consumer_segment: str = Field(default="", max_length=500)
    keyword_ids: list[str] = Field(default_factory=list, max_length=64)
    collection_ids: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("keyword_ids", "collection_ids")
    @classmethod
    def unique_ids(cls, values):
        if values is None:
            return None
        if any(not value.strip() or len(value) > 64 for value in values):
            raise ValueError("linked IDs must be non-empty and at most 64 characters")
        return list(dict.fromkeys(values))


class NichePatch(NicheInput):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1200)
    consumer_segment: str | None = Field(default=None, max_length=500)
    keyword_ids: list[str] | None = Field(default=None, max_length=64)
    collection_ids: list[str] | None = Field(default=None, max_length=30)


def _service(request):
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    service = (getattr(request.state, "collection_service", None)
               or getattr(request.app.state, "collection_service", None))
    if service is None:
        raise HTTPException(503, {"code": "NICHES_UNAVAILABLE"})
    return service


def _validate_links(service, changes):
    store = service.store
    for identifier in changes.get("keyword_ids", []):
        if store.collection_keyword_record(identifier) is None:
            raise HTTPException(422, {"code": "NICHE_KEYWORD_NOT_FOUND", "id": identifier})
    for identifier in changes.get("collection_ids", []):
        if not store.collection_exists(identifier):
            raise HTTPException(422, {"code": "NICHE_COLLECTION_NOT_FOUND", "id": identifier})


def _unique_name(store, name, *, omit=None):
    normalized = name.casefold()
    if any(item["id"] != omit and item["name"].casefold() == normalized
           for item in store.list_product_niches()):
        raise HTTPException(409, {"code": "NICHE_NAME_EXISTS"})


def _trim(changes):
    for key in ("name", "description", "consumer_segment"):
        if key in changes and changes[key] is not None:
            changes[key] = changes[key].strip()
    if "name" in changes and not changes["name"]:
        raise HTTPException(422, {"code": "NICHE_NAME_REQUIRED"})
    return changes


@router.get("/niches")
def list_niches(request: Request):
    return {"items": _service(request).store.list_product_niches()}


@router.post("/niches", status_code=201)
def create_niche(value: NicheInput, request: Request):
    service = _service(request)
    changes = _trim(value.model_dump())
    _validate_links(service, changes)
    _unique_name(service.store, changes["name"])
    now = datetime.now(timezone.utc).isoformat()
    record = {"id": str(uuid.uuid4()), **changes, "created_at": now, "updated_at": now}
    return service.store.create_product_niche(record)


@router.patch("/niches/{niche_id}")
def update_niche(niche_id: str, value: NichePatch, request: Request):
    service = _service(request)
    current = service.store.get_product_niche(niche_id)
    if current is None:
        raise HTTPException(404, {"code": "NICHE_NOT_FOUND"})
    changes = _trim({key: item for key, item in value.model_dump(exclude_unset=True).items()
                     if item is not None})
    if not changes:
        raise HTTPException(422, {"code": "EMPTY_UPDATE"})
    _validate_links(service, changes)
    if "name" in changes:
        _unique_name(service.store, changes["name"], omit=niche_id)
    updated = service.store.update_product_niche(
        niche_id, changes, datetime.now(timezone.utc).isoformat(),
    )
    if updated is None:
        raise HTTPException(404, {"code": "NICHE_NOT_FOUND"})
    return updated


@router.delete("/niches/{niche_id}")
def delete_niche(niche_id: str, request: Request):
    if not _service(request).store.delete_product_niche(niche_id):
        raise HTTPException(404, {"code": "NICHE_NOT_FOUND"})
    return {"deleted": True}
