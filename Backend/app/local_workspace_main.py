"""Database-free local workspace application entrypoint.

The browser owns business records in a selected folder. Local manual Fetch can
use the existing guarded Google Trends/Wikimedia pipeline with operational
admission and checkpoint state held in private JSON files, not a database.
Legacy persistence services are not composed.
"""

import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse

from app.api.algorithms import router as algorithms_router
from app.api.fetches import validate_public_request_origin
from app.api.local_workspace_fetch import router as local_workspace_fetch_router
from app.api.local_workspace_storage import router as local_workspace_storage_router
from app.api.stateless import router as stateless_router
from app.local_environment import LocalEnvironmentError, load_local_environment
from app.settings import Settings
from app.sources.catalog import (
    GOOGLE_SOURCE_ID,
    MANUAL_IMPORT_SOURCE_CAPABILITIES,
    SOURCE_CAPABILITIES,
    WIKIMEDIA_SOURCE_ID,
)

PUBLIC_DIRECTORY = Path(__file__).resolve().parents[2] / "Frontend" / "public"
INDEX_FILE = PUBLIC_DIRECTORY / "index.html"
_logger = logging.getLogger(__name__)


def _load_local_workspace_environment(*, env_file: Path | None = None,
                                       allow_test_runtime: bool = False) -> tuple[str, ...]:
    """Load the repository-local dotenv before creating the local runtime.

    Existing process variables (including empty ones) retain precedence. Tests
    avoid importing owner credentials into their process; the loader itself is
    covered independently by `test_local_environment.py`.
    """
    is_uvicorn_entrypoint = "app.local_workspace_main:app" in sys.argv
    if os.environ.get("VERCEL") or (
            not allow_test_runtime and (not is_uvicorn_entrypoint or "pytest" in sys.modules
                                        or os.environ.get("TREND_SCOUT_ENVIRONMENT", "").casefold() == "test")):
        return ()
    repository_root = Path(__file__).resolve().parents[2]
    path = env_file or repository_root / ".env"
    try:
        return load_local_environment(path)
    except LocalEnvironmentError:
        raise RuntimeError("Local workspace environment is unavailable or invalid") from None


def _local_workspace_settings() -> Settings:
    """Build settings without inheriting the legacy database runtime switch."""
    environment = os.environ.copy()
    # This entrypoint owns browser-folder records and file-backed AI state. A
    # legacy PostgreSQL opt-in in the shared .env must not select a DB runtime.
    environment["TREND_SCOUT_POSTGRES_RUNTIME_ENABLED"] = "false"
    return Settings.from_environment(environment)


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
    if settings.environment_profile == "local" and not os.environ.get("VERCEL"):
        try:
            from app.api.local_workspace_storage import validate_configured_workspace_on_startup

            validate_configured_workspace_on_startup()
        except Exception as exc:
            _logger.warning("Configured local workspace could not be opened (%s)", type(exc).__name__)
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
                               enable_live_fetch: bool | None = None,
                               ai_state_directory=None, ai_config=None, ai_provider=None) -> FastAPI:
    """Build the local workspace app without database clients or stores."""
    if settings is None:
        _load_local_workspace_environment()
    if enable_live_fetch is not None and type(enable_live_fetch) is not bool:
        raise ValueError("live Fetch opt-in must be boolean")
    application = FastAPI(
        title="TrendScout Local Workspace", docs_url=None, redoc_url=None,
        lifespan=_local_runtime_lifespan,
    )

    @application.middleware("http")
    async def prevent_local_api_caching(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith("/api/v1/"):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response

    application.state.settings = settings or _local_workspace_settings()
    application.state.enable_live_fetch = (
        settings is None if enable_live_fetch is None else enable_live_fetch
    )
    application.state.local_ai_state_directory = ai_state_directory
    application.state.local_ai_config = ai_config
    application.state.local_ai_provider = ai_provider
    application.include_router(stateless_router, prefix="/api/v1")
    application.include_router(algorithms_router, prefix="/api/v1")
    application.include_router(local_workspace_fetch_router, prefix="/api/v1")
    application.include_router(local_workspace_storage_router, prefix="/api/v1")

    @application.get("/api/v1/capabilities")
    def local_source_capabilities(request: Request):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        distributed = getattr(request.app.state, "distributed_public_fetch", None)
        admission = getattr(distributed, "admission", None)
        policy = getattr(admission, "policy", None)
        expected_sources = frozenset({GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID})
        enabled_sources = (
            frozenset(policy.enabled_sources)
            if (getattr(distributed, "normal_google_live", False) is True
                and getattr(distributed, "data_mode", None) == "LIVE"
                and getattr(policy, "enabled", False) is True
                and frozenset(getattr(policy, "enabled_sources", ())) == expected_sources)
            else frozenset()
        )
        fetch_available = bool(enabled_sources)

        def source_descriptor(source):
            enabled = source.source_id in enabled_sources
            category = (
                "relative_search_interest" if source.source_id == GOOGLE_SOURCE_ID
                else "pageviews" if source.source_id == WIKIMEDIA_SOURCE_ID
                else "manual_import"
            )
            return {
                "source_id": source.source_id,
                "display_name": source.display_name,
                "icon": source.icon,
                "provider_id": source.provider_id,
                "category": category,
                "documentation_url": None,
                "quota": {"status": "UNKNOWN", "remaining": None, "total": None, "reset_at": None},
                "adapter_status": source.adapter_status,
                "approval_status": source.approval_status,
                "configuration_status": source.configuration_status,
                "live_verification_status": source.live_verification_status,
                "local_live_verification_status": source.local_live_verification_status,
                "production_readiness": source.production_readiness,
                "operational_readiness": "AVAILABLE" if enabled else "BLOCKED",
                "operational_readiness_reason": None if enabled else "LOCAL_WORKSPACE_FETCH_DISABLED",
                "enabled_for_current_operation": enabled,
                "supported_data_modes": list(source.supported_data_modes),
                "query_based": source.query_based,
                "metric": {
                    "name": source.metric_name,
                    "unit": source.metric_unit,
                    "meaning": source.metric_description,
                },
                "market_scope": source.market,
                "language_scope": source.language,
                "known_limitations": list(source.known_limitations),
                "last_saved_fetch": None,
            }

        return {
            "contract_version": "1.0",
            "environment_mode": request.app.state.settings.environment_profile,
            "read_only": False,
            "authentication_required": False,
            "public_fetch_supported": fetch_available,
            "source_selection_supported": False,
            "google_workflow": {
                "trends_discovery": "AVAILABLE" if GOOGLE_SOURCE_ID in enabled_sources else "NOT_CONFIGURED",
                "rss_discovery": "AVAILABLE" if GOOGLE_SOURCE_ID in enabled_sources else "NOT_CONFIGURED",
                "live_verified": any(
                    source.source_id == GOOGLE_SOURCE_ID
                    and source.local_live_verification_status == "LOCAL_LIVE_VERIFIED"
                    for source in SOURCE_CAPABILITIES
                    if source.source_id in enabled_sources
                ),
            },
            "refresh_schedule": None,
            "public_fetch_enabled": fetch_available,
            "fetch_enabled": fetch_available,
            "cache_only_enabled": False,
            "cache_only_source_ids": [],
            "fetch_block_reason": None if fetch_available else "LOCAL_WORKSPACE_FETCH_DISABLED",
            "allowed_operations": {"fetch": fetch_available},
            "data_mode": "LIVE" if fetch_available else None,
            "local_live_demo": fetch_available,
            "vercel_shared_live": False,
            "sources": [source_descriptor(item) for item in SOURCE_CAPABILITIES],
            "manual_import_sources": [
                source_descriptor(item) for item in MANUAL_IMPORT_SOURCE_CAPABILITIES
            ],
        }

    def ai_service():
        service = getattr(application.state, "local_ai_service", None)
        if service is None:
            from app.ai.local_jobs import create_local_ai_service

            service = create_local_ai_service(
                directory=application.state.local_ai_state_directory,
                config=application.state.local_ai_config,
                provider=application.state.local_ai_provider,
            )
            application.state.local_ai_service = service
        return service

    from app.ai.local_jobs import (
        WorkspaceClassificationInput,
        WorkspaceClassificationStore,
        WorkspaceRecommendationInput,
    )
    from app.ai.runtime import AIExecutionError
    from app.api.ai import ProductIdeaInput

    @application.get("/api/v1/ai/capabilities")
    def local_ai_capabilities(request: Request):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        try:
            return ai_service().capabilities()
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.post("/api/v1/ai/classifications/reclassify")
    def classify_workspace_preview(value: WorkspaceClassificationInput,
                                   request: Request,
                                   idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        if not idempotency_key:
            raise HTTPException(422, {"code": "AI_IDEMPOTENCY_REQUIRED"})
        store = WorkspaceClassificationStore(value)
        try:
            return ai_service().classify_keyword_ids(
                store, value.keyword_ids, idempotency_key=idempotency_key,
                preview=True,
                scope={"keyword_ids": value.keyword_ids, "collection_ids": [],
                       "include_unassigned": False},
            )
        except AIExecutionError as exc:
            status = 503 if exc.status in {"DEFERRED", "MODEL_UNAVAILABLE"} else 422
            raise HTTPException(status, {"code": exc.code, "status": exc.status,
                                         "retry_at": exc.retry_at}) from None
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.post("/api/v1/ai/recommendations")
    def recommend_from_workspace(value: WorkspaceRecommendationInput,
                                 request: Request,
                                 idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        if not idempotency_key:
            raise HTTPException(422, {"code": "AI_IDEMPOTENCY_REQUIRED"})
        try:
            return ai_service().recommend(
                WorkspaceClassificationStore(value), value.keyword_ids,
                research_constraints=value.research_constraints,
                idempotency_key=idempotency_key, regenerate=value.regenerate,
            )
        except AIExecutionError as exc:
            status = 503 if exc.status in {"DEFERRED", "MODEL_UNAVAILABLE"} else 422
            raise HTTPException(status, {"code": exc.code, "status": exc.status,
                                         "retry_at": exc.retry_at}) from None
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.get("/api/v1/ai/product-ideas")
    def list_local_product_ideas(request: Request, q: str = Query(default="", max_length=100),
                                 limit: int = Query(default=50, ge=1, le=100),
                                 offset: int = Query(default=0, ge=0, le=100_000)):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        try:
            return ai_service().list_product_ideas(query=q, limit=limit, offset=offset)
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.post("/api/v1/ai/product-ideas", status_code=201)
    def save_local_product_idea(value: ProductIdeaInput, request: Request):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        try:
            return ai_service().save_product_idea(value.job_id, value.recommendation_index)
        except AIExecutionError as exc:
            status = 409 if exc.code in {"AI_PRODUCT_RESULT_EXPIRED", "AI_JOB_NOT_RESUMABLE"} else 503
            raise HTTPException(status, {"code": exc.code, "status": exc.status}) from None
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.get("/api/v1/ai/jobs")
    def list_local_ai_jobs(request: Request,
                           task: str | None = Query(default=None),
                           limit: int = Query(default=20, ge=1, le=100),
                           offset: int = Query(default=0, ge=0, le=1_000_000)):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        if task not in {None, "classification", "recommendations"}:
            raise HTTPException(422, {"code": "AI_JOB_LIST_INVALID"})
        try:
            return ai_service().list_jobs(task=task, limit=limit, offset=offset)
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.get("/api/v1/ai/jobs/{job_id}")
    def get_local_ai_job(job_id: str, request: Request):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        try:
            result = ai_service().get_job(job_id)
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None
        if result is None:
            raise HTTPException(404, {"code": "AI_JOB_NOT_RESUMABLE"})
        return result

    @application.post("/api/v1/ai/jobs/{job_id}/resume")
    def resume_local_ai_job(job_id: str, value: WorkspaceRecommendationInput, request: Request):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        try:
            return ai_service().resume_job(WorkspaceClassificationStore(value), job_id)
        except AIExecutionError as exc:
            status = 503 if exc.status in {"DEFERRED", "MODEL_UNAVAILABLE"} else 422
            raise HTTPException(status, {"code": exc.code, "status": exc.status,
                                         "retry_at": exc.retry_at}) from None
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.post("/api/v1/ai/jobs/{job_id}/apply-preview")
    def apply_local_ai_preview(job_id: str, value: WorkspaceClassificationInput, request: Request):
        validate_public_request_origin(request, request.app.state.settings.environment_profile)
        try:
            return ai_service().apply_classification_preview(
                WorkspaceClassificationStore(value), job_id,
            )
        except AIExecutionError as exc:
            status = 503 if exc.status in {"DEFERRED", "MODEL_UNAVAILABLE"} else 409
            raise HTTPException(status, {"code": exc.code, "status": exc.status,
                                         "retry_at": exc.retry_at}) from None
        except Exception:
            raise HTTPException(503, {"code": "AI_STORAGE_UNAVAILABLE"}) from None

    @application.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX_FILE)

    @application.get("/robots.txt", include_in_schema=False)
    def robots():
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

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
