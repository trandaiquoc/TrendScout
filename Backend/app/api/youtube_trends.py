"""Operator-guarded manual import and readback for Google Trends YouTube Search."""

import hmac
import json
import re

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response

from app.api.collections import _service
from app.api.fetches import validate_public_request_origin
from app.collections.postgres_store import CollectionWriteError
from app.sources.catalog import YOUTUBE_TRENDS_SOURCE_ID
from app.sources.google_trends.youtube_csv import (
    YoutubeTrendsCsvError,
    persist_explore_csv,
)

router = APIRouter()
_IMPORT_ID = re.compile(r"^[0-9a-f]{32}$")
_MAX_IMPORT_BYTES = 1_000_000


def _operator(request: Request, authorization: str | None) -> None:
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    token = getattr(request.app.state, "operator_token", None)
    if (not token or len(token) < 24 or not authorization
            or not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode())):
        raise HTTPException(401, {"code": "OPERATOR_AUTHENTICATION_REQUIRED"},
                            headers={"WWW-Authenticate": "Bearer"})


def _postgres_service(request: Request):
    service = _service(request)
    if not getattr(service.store, "supports_source_evidence_lineage", False):
        raise HTTPException(503, {"code": "POSTGRESQL_IMPORT_STORAGE_REQUIRED"})
    return service


@router.post("/youtube-trends/imports", status_code=201)
async def import_youtube_trends_csv(
    request: Request,
    response: Response,
    period_start: str = Query(min_length=10, max_length=10),
    period_end: str = Query(min_length=10, max_length=10),
    language_scope: str = Query(
        default="unknown",
        pattern="^(unknown|English requested; provider language unfiltered)$",
    ),
    authorization: str | None = Header(default=None),
):
    _operator(request, authorization)
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > _MAX_IMPORT_BYTES:
                raise HTTPException(413, {"code": "CSV_TOO_LARGE"})
        except ValueError:
            raise HTTPException(400, {"code": "INVALID_CONTENT_LENGTH"}) from None
    if request.headers.get("content-type", "").split(";", 1)[0].strip().casefold() not in {
        "text/csv", "application/octet-stream",
    }:
        raise HTTPException(415, {"code": "CSV_CONTENT_TYPE_REQUIRED"})
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > _MAX_IMPORT_BYTES:
            raise HTTPException(413, {"code": "CSV_TOO_LARGE"})
        chunks.append(chunk)
    content = b"".join(chunks)
    service = _postgres_service(request)
    try:
        receipt = persist_explore_csv(
            service.store,
            content,
            geography="US",
            period_start=period_start,
            period_end=period_end,
            language_scope=language_scope,
        )
    except YoutubeTrendsCsvError as exc:
        raise HTTPException(422, {"code": "INVALID_YOUTUBE_TRENDS_CSV", "detail": str(exc)}) from None
    except CollectionWriteError:
        raise HTTPException(503, {"code": "YOUTUBE_TRENDS_PERSISTENCE_FAILED"}) from None
    if receipt.get("duplicate_import") is True:
        response.status_code = 200
    return receipt


def _read_import(service, import_id: str):
    if not _IMPORT_ID.fullmatch(import_id):
        raise HTTPException(404, {"code": "YOUTUBE_TRENDS_IMPORT_NOT_FOUND"})
    snapshot = service.store.fetch_processing_snapshot(import_id)
    if not snapshot:
        raise HTTPException(404, {"code": "YOUTUBE_TRENDS_IMPORT_NOT_FOUND"})
    source = next((
        item for item in snapshot.get("source_manifest", [])
        if isinstance(item, dict) and item.get("source_id") == YOUTUBE_TRENDS_SOURCE_ID
    ), None)
    if source is None or source.get("delivery_mode") != "OFFICIAL_CSV_IMPORT":
        raise HTTPException(404, {"code": "YOUTUBE_TRENDS_IMPORT_NOT_FOUND"})
    records = service.store.fetch_snapshot_keyword_records(
        import_id, source_id=YOUTUBE_TRENDS_SOURCE_ID,
    )
    queries = []
    for record in records:
        try:
            evidence = json.loads(record.get("evidence") or "{}")
        except (TypeError, ValueError):
            continue
        queries.append({
            "keyword_id": record.get("id"),
            "query": record.get("keyword"),
            "top": evidence.get("top"),
            "rising": evidence.get("rising"),
            "trend_analysis": evidence.get("trend_analysis"),
            "observation_period": evidence.get("observation_period"),
            "geography": evidence.get("geography"),
            "language_scope": evidence.get("language_scope"),
        })
    return {
        "item": {
            "import_id": import_id,
            "status": snapshot.get("status"),
            "data_mode": snapshot.get("data_mode"),
            "delivery_mode": source.get("delivery_mode"),
            "automatic_fetch": False,
            "provider": source.get("display_name"),
            "provider_id": source.get("provider_id"),
            "property": source.get("property"),
            "geography": source.get("geography"),
            "language_scope": source.get("language_scope"),
            "observation_period": source.get("observation_period"),
            "fetched_at": snapshot.get("fetched_at"),
            "csv_sha256": source.get("csv_sha256"),
            "coverage": source.get("coverage"),
            "quality_flags": snapshot.get("quality_flags"),
            "query_count": len(queries),
            "queries": queries,
        }
    }


@router.get("/youtube-trends/imports/latest")
def read_latest_youtube_trends_import(request: Request):
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    service = _postgres_service(request)
    for snapshot in service.store.recent_dataset_snapshots(limit=100):
        manifest = snapshot.get("source_manifest")
        if isinstance(manifest, str):
            try:
                manifest = json.loads(manifest)
            except (TypeError, ValueError):
                continue
        if not isinstance(manifest, list) or not any(
            isinstance(source, dict)
            and source.get("source_id") == YOUTUBE_TRENDS_SOURCE_ID
            and source.get("delivery_mode") == "OFFICIAL_CSV_IMPORT"
            for source in manifest
        ):
            continue
        identifier = snapshot.get("dataset_id")
        if isinstance(identifier, str):
            return _read_import(service, identifier)
    return {"item": None}


@router.get("/youtube-trends/imports/{import_id}")
def read_youtube_trends_import(import_id: str, request: Request):
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    if not _IMPORT_ID.fullmatch(import_id):
        raise HTTPException(404, {"code": "YOUTUBE_TRENDS_IMPORT_NOT_FOUND"})
    service = _postgres_service(request)
    return _read_import(service, import_id)
