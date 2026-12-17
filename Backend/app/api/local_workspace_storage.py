"""Local-only filesystem bridge for the existing browser workspace contract.

The browser supplies relative workspace paths only. The configured root is kept
in the user's private application data and every operation is resolved beneath
the repository data directory and that configured root.
"""

import asyncio
import hashlib
import json
import os
import re
import secrets
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app.api.fetches import validate_public_request_origin

router = APIRouter()
_SEGMENT = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")
_MAX_FILE_BYTES = 8 * 1024 * 1024
_MAX_INDEX_FILE_BYTES = 32 * 1024 * 1024
_MAX_RECORD_FILE_BYTES = 1024 * 1024
_MAX_RECORD_BATCH_BYTES = 8 * 1024 * 1024
_MAX_RECORD_LOOKUP_ITEMS = 1000
_MAX_SOURCE_SUMMARY_ITEMS = 5000
_MAX_RECORD_BATCH_REQUEST_BYTES = 2 * 1024 * 1024
_MAX_CONFIG_REQUEST_BYTES = 8 * 1024
_MAX_DIRECTORY_ENTRIES = 20_000
_RECORD_FILE = re.compile(r"^[A-Za-z0-9._~-]{1,128}\.[a-f0-9]{32}\.json$")
_DATE_PARTITION = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|undated)$")


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _data_root() -> Path:
    root = (_repository_root() / "data").resolve(strict=True)
    if not root.is_dir():
        raise ValueError("data directory unavailable")
    return root


def _config_file() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            raise ValueError("local application data directory unavailable")
        directory = Path(base) / "TrendScout" / "Workspace"
    else:
        base = os.environ.get("XDG_CONFIG_HOME")
        directory = (Path(base) if base else Path.home() / ".config") / "trendscout"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "workspace.json"


def _contained(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _configured_root(*, create_default: bool = True) -> Path:
    data = _data_root()
    config_file = _config_file()
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        config = {"path": str(data / "Workspace")}
        temporary = config_file.with_name(f".{config_file.name}.{secrets.token_hex(8)}.tmp")
        temporary.write_text(json.dumps(config), encoding="utf-8")
        os.replace(temporary, config_file)
    except (OSError, json.JSONDecodeError):
        raise HTTPException(503, {"code": "WORKSPACE_CONFIG_INVALID"}) from None
    raw = config.get("path") if isinstance(config, dict) else None
    if not isinstance(raw, str) or not raw:
        raise HTTPException(503, {"code": "WORKSPACE_CONFIG_INVALID"})
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise HTTPException(422, {"code": "WORKSPACE_PATH_MUST_BE_ABSOLUTE"})
    if create_default and not candidate.exists() and candidate == data / "Workspace":
        candidate.mkdir(parents=True, exist_ok=True)
    try:
        resolved = candidate.resolve(strict=True)
        if not resolved.is_dir() or resolved == data or not _contained(resolved, data):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(422, {"code": "WORKSPACE_PATH_OUTSIDE_DATA_OR_INVALID"}) from None
    return resolved


def validate_configured_workspace_on_startup() -> None:
    """Load machine-local configuration and reject a bad workspace identity early."""
    if os.environ.get("VERCEL"):
        return
    root = _configured_root()
    manifest_path = root / "workspace.json"
    if not manifest_path.exists():
        if any(root.iterdir()):
            raise ValueError("configured workspace folder is non-empty and has no manifest")
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("configured workspace manifest is invalid") from exc
    if (not isinstance(manifest, dict) or manifest.get("schema") != "trendscout.workspace.v1"
            or not isinstance(manifest.get("workspace_id"), str)
            or not re.fullmatch(r"[a-f0-9]{32}", manifest["workspace_id"])):
        raise ValueError("configured workspace identity is invalid")


def _relative_parts(value: str | None) -> tuple[str, ...]:
    if value in {None, ""}:
        return ()
    if not isinstance(value, str):
        raise HTTPException(422, {"code": "WORKSPACE_PATH_INVALID"})
    parts = tuple(value.split("/"))
    if any(part in {".", ".."} or not _SEGMENT.fullmatch(part) for part in parts):
        raise HTTPException(422, {"code": "WORKSPACE_PATH_INVALID"})
    return parts


async def _read_limited_json(request: Request, limit: int):
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > limit:
                raise HTTPException(413, {"code": "WORKSPACE_REQUEST_TOO_LARGE"})
        except ValueError:
            raise HTTPException(400, {"code": "WORKSPACE_REQUEST_INVALID"}) from None
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, {"code": "WORKSPACE_REQUEST_TOO_LARGE"})
        body.extend(chunk)
    try:
        return json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(400, {"code": "WORKSPACE_REQUEST_INVALID"}) from None


def _resolve(relative: str | None, *, allow_missing: bool = False,
             configured_root: Path | None = None) -> Path:
    root = configured_root if configured_root is not None else _configured_root()
    parts = _relative_parts(relative)
    candidate = root.joinpath(*parts)
    try:
        resolved = candidate.resolve(strict=not allow_missing)
        if not _contained(resolved, root):
            raise ValueError
        # Resolve each existing component to reject symlink and junction escapes.
        cursor = root
        for part in parts:
            cursor = cursor / part
            if cursor.exists() or cursor.is_symlink():
                real = cursor.resolve(strict=True)
                if not _contained(real, root):
                    raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(403, {"code": "WORKSPACE_PATH_OUTSIDE_CONFIGURED_ROOT"}) from None
    return resolved


def _guard(request: Request) -> None:
    if os.environ.get("VERCEL"):
        raise HTTPException(404, {"code": "LOCAL_FILESYSTEM_UNAVAILABLE"})
    validate_public_request_origin(request, request.app.state.settings.environment_profile)


def _workspace_root_for_request(request: Request) -> Path:
    """Bind every filesystem handle to the configured path it was opened for."""
    _guard(request)
    supplied = request.headers.getlist("x-trendscout-workspace-path")
    if len(supplied) != 1 or not supplied[0]:
        raise HTTPException(409, {"code": "WORKSPACE_CONFIG_CHANGED"})
    root = _configured_root()
    try:
        expected = Path(supplied[0]).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(409, {"code": "WORKSPACE_CONFIG_CHANGED"}) from None
    if expected != root:
        raise HTTPException(409, {"code": "WORKSPACE_CONFIG_CHANGED"})
    return root


@router.get("/local-workspace/storage/config")
def get_workspace_config(request: Request):
    _guard(request)
    root = _configured_root()
    return {"path": str(root), "status": "CONNECTED" if (root / "workspace.json").is_file() else "NOT_INITIALIZED"}


@router.put("/local-workspace/storage/config")
async def save_workspace_config(request: Request):
    _guard(request)
    body = await _read_limited_json(request, _MAX_CONFIG_REQUEST_BYTES)
    raw = body.get("path") if isinstance(body, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        raise HTTPException(422, {"code": "WORKSPACE_PATH_REQUIRED"})
    data = _data_root()
    candidate = Path(raw.strip())
    if not candidate.is_absolute():
        raise HTTPException(422, {"code": "WORKSPACE_PATH_MUST_BE_ABSOLUTE"})
    try:
        lexical = candidate.resolve(strict=False)
        if lexical == data or not _contained(lexical, data):
            raise ValueError
        for parent in [candidate, *candidate.parents]:
            if parent == data.parent:
                break
            if parent.exists() or parent.is_symlink():
                resolved_parent = parent.resolve(strict=True)
                if resolved_parent != data and not _contained(resolved_parent, data):
                    raise ValueError
        candidate.mkdir(parents=True, exist_ok=True)
        resolved = candidate.resolve(strict=True)
        if not resolved.is_dir() or resolved == data or not _contained(resolved, data):
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(422, {"code": "WORKSPACE_PATH_OUTSIDE_DATA_OR_INVALID"}) from None
    config_file = _config_file()
    temporary = config_file.with_name(f".{config_file.name}.{secrets.token_hex(8)}.tmp")
    temporary.write_text(json.dumps({"path": str(resolved)}, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, config_file)
    return {"path": str(resolved), "status": "CONNECTED" if (resolved / "workspace.json").is_file() else "NOT_INITIALIZED"}


@router.get("/local-workspace/storage/entries")
def list_workspace_entries(request: Request, path: str = ""):
    root = _workspace_root_for_request(request)
    directory = _resolve(path, configured_root=root)
    if not directory.is_dir():
        raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
    try:
        items = []
        visited = 0
        with os.scandir(directory) as entries:
            for item in entries:
                visited += 1
                if visited > _MAX_DIRECTORY_ENTRIES:
                    raise HTTPException(413, {"code": "WORKSPACE_DIRECTORY_TOO_LARGE"})
                if item.is_symlink():
                    continue
                if item.is_dir(follow_symlinks=False):
                    items.append({"name": item.name, "kind": "directory"})
                elif item.is_file(follow_symlinks=False):
                    items.append({"name": item.name, "kind": "file"})
    except HTTPException:
        raise
    except OSError:
        raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
    return {"entries": items}


@router.get("/local-workspace/storage/file")
def read_workspace_file(request: Request, path: str):
    root = _workspace_root_for_request(request)
    file = _resolve(path, configured_root=root)
    if not file.is_file():
        raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
    try:
        content = file.read_bytes()
    except OSError:
        raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
    max_bytes = (_MAX_INDEX_FILE_BYTES if path == "indexes/current.json"
                 else _MAX_FILE_BYTES)
    if len(content) > max_bytes:
        raise HTTPException(413, {"code": "WORKSPACE_FILE_TOO_LARGE"})
    return Response(content, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.post("/local-workspace/storage/records")
async def read_workspace_records(request: Request):
    """Read a bounded batch of record files under the active workspace root."""
    root = _workspace_root_for_request(request)
    try:
        payload = await _read_limited_json(request, _MAX_RECORD_BATCH_REQUEST_BYTES)
    except HTTPException:
        raise
    paths = payload.get("paths") if isinstance(payload, dict) else None
    if (not isinstance(paths, list) or not 1 <= len(paths) <= 5000
            or any(not isinstance(path, str) for path in paths)
            or len(set(paths)) != len(paths)):
        raise HTTPException(422, {"code": "WORKSPACE_BATCH_INVALID"})
    def read_one(relative: str) -> bytes:
        parts = _relative_parts(relative)
        if (len(parts) != 4 or parts[0] != "records"
                or not _SEGMENT.fullmatch(parts[1])
                or not _DATE_PARTITION.fullmatch(parts[2])
                or not _RECORD_FILE.fullmatch(parts[3])):
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_PATH_INVALID"})
        file = _resolve(relative, configured_root=root)
        if not file.is_file():
            raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
        try:
            if file.stat().st_size > _MAX_RECORD_FILE_BYTES:
                raise HTTPException(413, {"code": "WORKSPACE_RECORD_TOO_LARGE"})
            content = file.read_bytes()
        except HTTPException:
            raise
        except OSError:
            raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
        if len(content) > _MAX_RECORD_FILE_BYTES:
            raise HTTPException(413, {"code": "WORKSPACE_RECORD_TOO_LARGE"})
        return content

    result = {}
    total = 0
    for offset in range(0, len(paths), 32):
        batch = paths[offset:offset + 32]
        contents = await asyncio.gather(*(asyncio.to_thread(read_one, relative) for relative in batch))
        batch_total = sum(map(len, contents))
        if total + batch_total > _MAX_RECORD_BATCH_BYTES:
            raise HTTPException(413, {"code": "WORKSPACE_BATCH_TOO_LARGE"})
        for relative, content in zip(batch, contents, strict=True):
            try:
                result[relative] = content.decode("utf-8")
            except UnicodeDecodeError:
                raise HTTPException(422, {"code": "WORKSPACE_RECORD_ENCODING_INVALID"}) from None
        total += batch_total
    return {"records": result}


@router.post("/local-workspace/storage/records/by-fetch-id")
async def find_workspace_records_by_fetch_id(request: Request):
    """Validate a bounded record batch and return only source observations for one fetch."""
    root = _workspace_root_for_request(request)
    try:
        payload = await _read_limited_json(request, _MAX_RECORD_BATCH_REQUEST_BYTES)
    except HTTPException:
        raise
    fetch_id = payload.get("fetch_id") if isinstance(payload, dict) else None
    records = payload.get("records") if isinstance(payload, dict) else None
    if (not isinstance(fetch_id, str) or not _SEGMENT.fullmatch(fetch_id)
            or not isinstance(records, list) or not 1 <= len(records) <= _MAX_RECORD_LOOKUP_ITEMS):
        raise HTTPException(422, {"code": "WORKSPACE_LOOKUP_INVALID"})
    paths = []
    declared_bytes = 0
    for item in records:
        if (not isinstance(item, dict) or set(item) != {"path", "id", "sha256", "byte_length"}
                or not isinstance(item["path"], str) or not isinstance(item["id"], str)
                or not _SEGMENT.fullmatch(item["id"])
                or not isinstance(item["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
                or not isinstance(item["byte_length"], int) or isinstance(item["byte_length"], bool)
                or not 0 <= item["byte_length"] <= _MAX_RECORD_FILE_BYTES):
            raise HTTPException(422, {"code": "WORKSPACE_LOOKUP_INVALID"})
        parts = _relative_parts(item["path"])
        if (len(parts) != 4 or parts[0] != "records" or parts[1] != "source_observation"
                or not _DATE_PARTITION.fullmatch(parts[2])
                or not _RECORD_FILE.fullmatch(parts[3])
                or not parts[3].startswith(f"{item['id']}.")
                or len(parts[3]) != len(item["id"]) + 38):
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_PATH_INVALID"})
        paths.append(item["path"])
        declared_bytes += item["byte_length"]
    if len(set(paths)) != len(paths):
        raise HTTPException(422, {"code": "WORKSPACE_LOOKUP_INVALID"})
    if declared_bytes > _MAX_RECORD_BATCH_BYTES:
        raise HTTPException(413, {"code": "WORKSPACE_BATCH_TOO_LARGE"})

    def read_verified(item: dict) -> tuple[str, str | None, str | None]:
        file = _resolve(item["path"], configured_root=root)
        if not file.is_file():
            raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
        try:
            if file.stat().st_size != item["byte_length"]:
                raise HTTPException(409, {"code": "WORKSPACE_RECORD_CHECKSUM_MISMATCH"})
            content = file.read_bytes()
        except HTTPException:
            raise
        except OSError:
            raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
        if len(content) != item["byte_length"] or hashlib.sha256(content).hexdigest() != item["sha256"]:
            raise HTTPException(409, {"code": "WORKSPACE_RECORD_CHECKSUM_MISMATCH"})
        try:
            record = json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_JSON_INVALID"}) from None
        if (not isinstance(record, dict) or record.get("type") != "source_observation"
                or record.get("id") != item["id"]):
            raise HTTPException(409, {"code": "WORKSPACE_RECORD_IDENTITY_MISMATCH"})
        observed_fetch_id = record.get("fetch_id")
        if not isinstance(observed_fetch_id, str):
            return item["path"], None, None
        if observed_fetch_id != fetch_id:
            return item["path"], observed_fetch_id, None
        try:
            return item["path"], observed_fetch_id, content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_ENCODING_INVALID"}) from None

    result = {}
    fetch_index = []
    records_by_path = {item["path"]: item for item in records}
    for offset in range(0, len(records), 32):
        batch = records[offset:offset + 32]
        matches = await asyncio.gather(*(asyncio.to_thread(read_verified, item) for item in batch))
        for path, observed_fetch_id, content in matches:
            if observed_fetch_id is not None:
                item = records_by_path[path]
                fetch_index.append({"fetch_id": observed_fetch_id, "path": path, "id": item["id"],
                                   "sha256": item["sha256"], "byte_length": item["byte_length"]})
            if content is not None:
                result[path] = content
    return {"records": result, "fetch_index": fetch_index}


@router.post("/local-workspace/storage/records/source-summary")
async def read_workspace_source_observation_summaries(request: Request):
    """Verify source-observation files but return only fields consumed by dashboard summaries."""
    root = _workspace_root_for_request(request)
    try:
        payload = await _read_limited_json(request, _MAX_RECORD_BATCH_REQUEST_BYTES)
    except HTTPException:
        raise
    records = payload.get("records") if isinstance(payload, dict) else None
    if not isinstance(records, list) or not 1 <= len(records) <= _MAX_SOURCE_SUMMARY_ITEMS:
        raise HTTPException(422, {"code": "WORKSPACE_LOOKUP_INVALID"})
    paths = []
    declared_bytes = 0
    for item in records:
        if (not isinstance(item, dict) or set(item) != {"path", "id", "sha256", "byte_length"}
                or not isinstance(item["path"], str) or not isinstance(item["id"], str)
                or not _SEGMENT.fullmatch(item["id"])
                or not isinstance(item["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
                or not isinstance(item["byte_length"], int) or isinstance(item["byte_length"], bool)
                or not 0 <= item["byte_length"] <= _MAX_RECORD_FILE_BYTES):
            raise HTTPException(422, {"code": "WORKSPACE_LOOKUP_INVALID"})
        parts = _relative_parts(item["path"])
        if (len(parts) != 4 or parts[0] != "records" or parts[1] != "source_observation"
                or not _DATE_PARTITION.fullmatch(parts[2])
                or not _RECORD_FILE.fullmatch(parts[3]) or not parts[3].startswith(f"{item['id']}.")
                or len(parts[3]) != len(item["id"]) + 38):
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_PATH_INVALID"})
        paths.append(item["path"])
        declared_bytes += item["byte_length"]
    if len(set(paths)) != len(paths):
        raise HTTPException(422, {"code": "WORKSPACE_LOOKUP_INVALID"})
    if declared_bytes > _MAX_RECORD_BATCH_BYTES:
        raise HTTPException(413, {"code": "WORKSPACE_BATCH_TOO_LARGE"})

    def read_summary(item: dict) -> dict:
        file = _resolve(item["path"], configured_root=root)
        if not file.is_file():
            raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
        try:
            if file.stat().st_size != item["byte_length"]:
                raise HTTPException(409, {"code": "WORKSPACE_RECORD_CHECKSUM_MISMATCH"})
            content = file.read_bytes()
        except HTTPException:
            raise
        except OSError:
            raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
        if len(content) != item["byte_length"] or hashlib.sha256(content).hexdigest() != item["sha256"]:
            raise HTTPException(409, {"code": "WORKSPACE_RECORD_CHECKSUM_MISMATCH"})
        try:
            record = json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_JSON_INVALID"}) from None
        if (not isinstance(record, dict) or record.get("type") != "source_observation"
                or record.get("id") != item["id"]):
            raise HTTPException(409, {"code": "WORKSPACE_RECORD_IDENTITY_MISMATCH"})
        summary = {"id": item["id"], **{key: record.get(key) for key in (
            "source_id", "observation_date", "collected_at", "data_mode", "metric", "unit",
            "value", "keyword_id", "geography")}}
        if isinstance(record.get("provider_metric_source"), str):
            summary["provider_metric_source"] = record["provider_metric_source"]
        return summary

    summaries = []
    for offset in range(0, len(records), 32):
        batch = records[offset:offset + 32]
        summaries.extend(await asyncio.gather(*(asyncio.to_thread(read_summary, item) for item in batch)))
    return {"records": summaries}


@router.put("/local-workspace/storage/file")
async def write_workspace_file(request: Request, path: str):
    root = _workspace_root_for_request(request)
    if not _relative_parts(path):
        raise HTTPException(422, {"code": "WORKSPACE_PATH_INVALID"})
    file = _resolve(path, allow_missing=True, configured_root=root)
    max_bytes = (_MAX_INDEX_FILE_BYTES if path == "indexes/current.json"
                 else _MAX_FILE_BYTES)
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(413, {"code": "WORKSPACE_FILE_TOO_LARGE"})
        chunks.append(chunk)
    body = b"".join(chunks)
    file.parent.mkdir(parents=True, exist_ok=True)
    _resolve("/".join(_relative_parts(path)[:-1]), configured_root=root)
    temporary = file.with_name(f".{file.name}.{secrets.token_hex(8)}.tmp")
    try:
        temporary.write_bytes(body)
        # Resolve again immediately before replacement to catch replaced parents.
        if _resolve(path, allow_missing=True, configured_root=root) != file:
            raise HTTPException(403, {"code": "WORKSPACE_PATH_CHANGED"})
        os.replace(temporary, file)
    except HTTPException:
        temporary.unlink(missing_ok=True)
        raise
    except OSError:
        temporary.unlink(missing_ok=True)
        raise HTTPException(503, {"code": "WORKSPACE_WRITE_FAILED"}) from None
    return JSONResponse({"written": True})


@router.post("/local-workspace/storage/directory")
async def create_workspace_directory(request: Request, path: str):
    root = _workspace_root_for_request(request)
    if request.headers.get("content-length", "0") != "0":
        raise HTTPException(413, {"code": "WORKSPACE_REQUEST_BODY_NOT_ALLOWED"})
    directory = _resolve(path, allow_missing=True, configured_root=root)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if _resolve(path, configured_root=root) != directory or not directory.is_dir():
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(403, {"code": "WORKSPACE_PATH_OUTSIDE_CONFIGURED_ROOT"}) from None
    return JSONResponse({"created": True})
