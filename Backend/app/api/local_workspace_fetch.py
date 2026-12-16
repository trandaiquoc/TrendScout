"""Local-only job endpoints for the browser-owned file workspace."""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from datetime import datetime, timezone
from ipaddress import ip_address

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.fetches import validate_public_request_origin
from app.sources.catalog import GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID

router = APIRouter()
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._~-]{16,128}$")
_logger = logging.getLogger(__name__)


class LocalWorkspaceFetchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(min_length=16, max_length=128)
    provider_scope: str | None = Field(default=None, pattern="^BIGQUERY_ONLY$")


def _local_request(request: Request) -> bool:
    settings = request.app.state.settings
    if settings.environment_profile != "local" or settings.run_mode != "live":
        return False
    try:
        return ip_address(request.client.host).is_loopback
    except (AttributeError, ValueError):
        return False


def _distributed(request: Request):
    if not _local_request(request):
        raise HTTPException(404, {"code": "LOCAL_WORKSPACE_FETCH_ONLY"})
    validate_public_request_origin(request, request.app.state.settings.environment_profile)
    distributed = getattr(request.app.state, "distributed_public_fetch", None)
    if (distributed is None
            or getattr(distributed, "normal_google_live", False) is not True
            or getattr(distributed, "data_mode", None) != "LIVE"):
        raise HTTPException(409, {"code": "LOCAL_FETCH_UNAVAILABLE"})
    expected_sources = {GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID}
    policy = getattr(getattr(distributed, "admission", None), "policy", None)
    if (not policy or policy.enabled_sources != frozenset(expected_sources)
            or not getattr(policy, "enabled", False)):
        raise HTTPException(409, {"code": "LOCAL_FETCH_POLICY_UNAVAILABLE"})
    return distributed


@router.get("/local-workspace/capabilities")
def local_workspace_capabilities(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    distributed = getattr(request.app.state, "distributed_public_fetch", None)
    available = (
        _local_request(request)
        and getattr(distributed, "normal_google_live", False) is True
        and getattr(distributed, "data_mode", None) == "LIVE"
    )
    return {
        "storage": "LOCAL_BACKEND_FILESYSTEM",
        "database_dependency": "NONE",
        "fetch": {
            "available": available,
            "data_mode": "LIVE" if available else None,
            "source_ids": sorted(
                distributed.admission.policy.enabled_sources
            ) if available else [],
        },
    }


def _track_task(request: Request, task: asyncio.Task):
    tasks = getattr(request.app.state, "workspace_fetch_tasks", None)
    if tasks is None:
        tasks = set()
        request.app.state.workspace_fetch_tasks = tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)


def _ensure_worker(request: Request, distributed, status: dict):
    fetch_id = status.get("fetch_id")
    if (not isinstance(fetch_id, str) or status.get("status") != "QUEUED"
            or status.get("terminal") is True):
        return
    retry_at = status.get("retry_at")
    if isinstance(retry_at, str):
        try:
            if datetime.fromisoformat(retry_at) > datetime.now(timezone.utc):
                return
        except (TypeError, ValueError):
            return
    tasks = getattr(request.app.state, "workspace_fetch_tasks", set())
    if any(not task.done() and getattr(task, "fetch_id", None) == fetch_id for task in tasks):
        return
    task = asyncio.create_task(_run_local_fetch(
        distributed, fetch_id, f"local-workspace-{secrets.token_hex(12)}",
    ))
    task.fetch_id = fetch_id
    _track_task(request, task)


async def _run_local_fetch(distributed, fetch_id, owner):
    try:
        await distributed.run_slice(
            owner, fetch_id, max_sources=2,
        )
    except Exception as exc:
        # Job state and source-level failure details are persisted by the
        # worker. The browser reads that authoritative status on its next poll.
        _logger.warning("Local workspace Fetch worker stopped (%s)", type(exc).__name__)


@router.post("/local-workspace/fetches")
async def submit_local_workspace_fetch(
    payload: LocalWorkspaceFetchRequest, request: Request, response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    if not _IDEMPOTENCY_KEY.fullmatch(payload.idempotency_key):
        raise HTTPException(422, {"code": "INVALID_IDEMPOTENCY_KEY"})
    distributed = _distributed(request)
    sources = ([GOOGLE_SOURCE_ID] if payload.provider_scope == "BIGQUERY_ONLY"
               else sorted(distributed.admission.policy.enabled_sources))
    if not set(sources) <= distributed.admission.policy.enabled_sources:
        raise HTTPException(409, {"code": "LOCAL_FETCH_POLICY_UNAVAILABLE"})
    try:
        accepted = await asyncio.to_thread(
            distributed.submit, payload.idempotency_key, source_ids=sources,
            google_provider_scope=payload.provider_scope,
        )
    except Exception as exc:
        code = getattr(exc, "code", None)
        if code:
            raise HTTPException(409, {"code": str(code)}) from None
        raise HTTPException(503, {"code": "LOCAL_FETCH_ADMISSION_UNAVAILABLE"}) from None
    fetch_id = accepted.get("job_id")
    status = accepted.get("status")
    if (not isinstance(fetch_id, str) or status not in {
            "QUEUED", "RUNNING", "COMPLETED", "PARTIAL", "FAILED",
    }):
        raise HTTPException(503, {"code": "LOCAL_FETCH_ACCEPTANCE_INVALID"})
    if status in {"QUEUED", "RUNNING"}:
        _ensure_worker(request, distributed, {"fetch_id": fetch_id, "status": status})
    response.status_code = 202
    return {
        "fetch_id": fetch_id,
        "status": status,
        "data_mode": "LIVE",
        "sources": sources,
        "provider_scope": payload.provider_scope,
        "status_url": f"/api/v1/local-workspace/fetches/{fetch_id}",
        "idempotent_replay": accepted.get("result") == "REPLAY",
    }


@router.get("/local-workspace/fetches/{fetch_id}")
async def get_local_workspace_fetch(fetch_id: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not re.fullmatch(r"[a-f0-9]{32}", fetch_id):
        raise HTTPException(404, {"code": "FETCH_NOT_FOUND"})
    distributed = _distributed(request)
    try:
        result = await asyncio.to_thread(
            distributed.status, fetch_id, include_records=True, include_discovery=False,
        )
    except Exception:
        raise HTTPException(503, {"code": "LOCAL_FETCH_STATUS_UNAVAILABLE"}) from None
    if not isinstance(result, dict):
        raise HTTPException(404, {"code": "FETCH_NOT_FOUND"})
    _ensure_worker(request, distributed, result)
    response.headers["Cache-Control"] = "no-store"
    return result
