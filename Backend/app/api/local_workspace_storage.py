"""Local-only filesystem bridge for the existing browser workspace contract.

The browser supplies relative workspace paths only. The configured root is kept
in the user's private application data and every operation is resolved beneath
the repository data directory and that configured root.
"""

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


@router.get("/local-workspace/storage/config")
def get_workspace_config(request: Request):
    _guard(request)
    root = _configured_root()
    return {"path": str(root), "status": "CONNECTED" if (root / "workspace.json").is_file() else "NOT_INITIALIZED"}


@router.put("/local-workspace/storage/config")
async def save_workspace_config(request: Request):
    _guard(request)
    body = await request.json()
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
    _guard(request)
    directory = _resolve(path)
    if not directory.is_dir():
        raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
    try:
        items = [{"name": item.name, "kind": "directory" if item.is_dir() else "file"}
                 for item in directory.iterdir()
                 if not item.is_symlink() and (item.is_dir() or item.is_file())]
    except OSError:
        raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
    return {"entries": items}


@router.get("/local-workspace/storage/file")
def read_workspace_file(request: Request, path: str):
    _guard(request)
    file = _resolve(path)
    if not file.is_file():
        raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
    try:
        content = file.read_bytes()
    except OSError:
        raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
    if len(content) > _MAX_FILE_BYTES:
        raise HTTPException(413, {"code": "WORKSPACE_FILE_TOO_LARGE"})
    return Response(content, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.post("/local-workspace/storage/records")
async def read_workspace_records(request: Request):
    """Read a bounded batch of record files under the active workspace root."""
    _guard(request)
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, {"code": "WORKSPACE_BATCH_INVALID"}) from None
    paths = payload.get("paths") if isinstance(payload, dict) else None
    if (not isinstance(paths, list) or not 1 <= len(paths) <= 5000
            or any(not isinstance(path, str) for path in paths)
            or len(set(paths)) != len(paths)):
        raise HTTPException(422, {"code": "WORKSPACE_BATCH_INVALID"})
    result = {}
    total = 0
    configured_root = _configured_root()
    for relative in paths:
        parts = _relative_parts(relative)
        if (len(parts) != 4 or parts[0] != "records"
                or not _SEGMENT.fullmatch(parts[1])
                or not _DATE_PARTITION.fullmatch(parts[2])
                or not _RECORD_FILE.fullmatch(parts[3])):
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_PATH_INVALID"})
        file = _resolve(relative, configured_root=configured_root)
        if not file.is_file():
            raise HTTPException(404, {"code": "WORKSPACE_ENTRY_NOT_FOUND"})
        try:
            content = file.read_bytes()
        except OSError:
            raise HTTPException(503, {"code": "WORKSPACE_READ_FAILED"}) from None
        total += len(content)
        if len(content) > _MAX_FILE_BYTES or total > _MAX_FILE_BYTES:
            raise HTTPException(413, {"code": "WORKSPACE_BATCH_TOO_LARGE"})
        try:
            result[relative] = content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(422, {"code": "WORKSPACE_RECORD_ENCODING_INVALID"}) from None
    return {"records": result}


@router.put("/local-workspace/storage/file")
async def write_workspace_file(request: Request, path: str):
    _guard(request)
    if not _relative_parts(path):
        raise HTTPException(422, {"code": "WORKSPACE_PATH_INVALID"})
    file = _resolve(path, allow_missing=True)
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > _MAX_FILE_BYTES:
            raise HTTPException(413, {"code": "WORKSPACE_FILE_TOO_LARGE"})
        chunks.append(chunk)
    body = b"".join(chunks)
    file.parent.mkdir(parents=True, exist_ok=True)
    _resolve("/".join(_relative_parts(path)[:-1]))
    temporary = file.with_name(f".{file.name}.{secrets.token_hex(8)}.tmp")
    try:
        temporary.write_bytes(body)
        # Resolve again immediately before replacement to catch replaced parents.
        if _resolve(path, allow_missing=True) != file:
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
    _guard(request)
    directory = _resolve(path, allow_missing=True)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if _resolve(path) != directory or not directory.is_dir():
            raise ValueError
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(403, {"code": "WORKSPACE_PATH_OUTSIDE_CONFIGURED_ROOT"}) from None
    return JSONResponse({"created": True})
