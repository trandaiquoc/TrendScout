"""Database-free local workspace application entrypoint.

The browser owns business records in a selected folder. Local manual Fetch can
use the existing guarded Google Trends/Wikimedia pipeline with operational
admission and checkpoint state held in private JSON files, not a database.
Legacy persistence services are not composed.
"""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.api.local_workspace_fetch import router as local_workspace_fetch_router
from app.api.stateless import router as stateless_router
from app.settings import Settings
from app.sources.catalog import GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID

PUBLIC_DIRECTORY = Path(__file__).resolve().parents[2] / "Frontend" / "public"
INDEX_FILE = PUBLIC_DIRECTORY / "index.html"
_logger = logging.getLogger(__name__)


def _provider_state_directory() -> Path:
    """Return an owner-private operational-state location outside the workspace."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            raise ValueError("local application data directory is unavailable")
        return Path(base) / "TrendScout" / "ProviderState" / "normal-google-live-v1"
    base = os.environ.get("XDG_STATE_HOME")
    if base:
        return Path(base) / "trendscout" / "normal-google-live-v1"
    return Path.home() / ".local" / "state" / "trendscout" / "normal-google-live-v1"


def _legacy_provider_state_database() -> Path:
    """Locate the former local Google operational database for migration gating."""
    return (Path.home() / ".local" / "state" / "trendscout"
            / "normal-google-live-v1" / "state.sqlite")


@asynccontextmanager
async def _local_runtime_lifespan(application: FastAPI):
    settings = application.state.settings
    required_sources = {GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID}
    if (application.state.enable_live_fetch is not True
            or settings.environment_profile != "local" or settings.run_mode != "live"
            or not required_sources <= settings.enabled_source_ids
            or os.environ.get("VERCEL")):
        application.state.distributed_public_fetch = None
        yield
        return

    from app.orchestration.normal_google_live_composition import normal_google_live_composition

    try:
        from app.storage.local_state_migration_guard import legacy_source_is_migrated

        if not legacy_source_is_migrated(
                _legacy_provider_state_database(), _provider_state_directory()):
            application.state.distributed_public_fetch = None
            _logger.warning("Legacy provider state needs offline file migration before Fetch is enabled")
            yield
            return
    except Exception as exc:
        application.state.distributed_public_fetch = None
        _logger.warning("Legacy provider state migration check unavailable (%s)", type(exc).__name__)
        yield
        return

    composition = normal_google_live_composition(
        user_agent=settings.wikimedia_user_agent,
        file_state_directory=_provider_state_directory(),
        preserve_expired_data=False,
    )
    try:
        facade = await composition.__aenter__()
    except Exception as exc:
        application.state.distributed_public_fetch = None
        _logger.warning("Local file-backed Fetch composition unavailable (%s)", type(exc).__name__)
        yield
        return
    application.state.distributed_public_fetch = facade
    try:
        yield
    finally:
        application.state.distributed_public_fetch = None
        await composition.__aexit__(None, None, None)


def create_local_workspace_app(*, settings: Settings | None = None,
                               enable_live_fetch: bool | None = None) -> FastAPI:
    """Build the local workspace app without database clients or stores."""
    if enable_live_fetch is not None and type(enable_live_fetch) is not bool:
        raise ValueError("live Fetch opt-in must be boolean")
    application = FastAPI(
        title="TrendScout Local Workspace", docs_url=None, redoc_url=None,
        lifespan=_local_runtime_lifespan,
    )
    application.state.settings = settings or Settings.from_environment()
    application.state.enable_live_fetch = (
        settings is None if enable_live_fetch is None else enable_live_fetch
    )
    application.include_router(stateless_router, prefix="/api/v1")
    application.include_router(local_workspace_fetch_router, prefix="/api/v1")

    @application.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX_FILE)

    @application.get("/{requested_path:path}", include_in_schema=False)
    def frontend_file(requested_path: str):
        if requested_path.startswith("api/"):
            raise HTTPException(404, {"code": "LOCAL_WORKSPACE_ROUTE_NOT_FOUND"})
        requested_file = (PUBLIC_DIRECTORY / requested_path).resolve()
        try:
            requested_file.relative_to(PUBLIC_DIRECTORY.resolve())
        except ValueError:
            raise HTTPException(404, {"code": "FRONTEND_ASSET_NOT_FOUND"}) from None
        if requested_file.is_file():
            return FileResponse(requested_file)
        return FileResponse(INDEX_FILE)

    return application


app = create_local_workspace_app()
