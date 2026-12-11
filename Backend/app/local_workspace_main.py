"""Database-free local workspace application entrypoint.

This app serves the browser-owned file workspace and bounded stateless compute
routes only. It intentionally does not compose legacy persistence services.
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.api.stateless import router as stateless_router
from app.settings import Settings

PUBLIC_DIRECTORY = Path(__file__).resolve().parents[2] / "Frontend" / "public"
INDEX_FILE = PUBLIC_DIRECTORY / "index.html"


def create_local_workspace_app(*, settings: Settings | None = None) -> FastAPI:
    """Build the local workspace app without database clients or stores."""
    application = FastAPI(title="TrendScout Local Workspace", docs_url=None, redoc_url=None)
    application.state.settings = settings or Settings.from_environment()
    application.include_router(stateless_router, prefix="/api/v1")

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
