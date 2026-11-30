"""Read-only Social workspace over retained source evidence."""

from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.api.collections import _service

router = APIRouter()


@router.get("/social/bootstrap")
def social_workspace_bootstrap(
    request: Request,
    response: Response,
    limit: int = Query(default=30, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=1000000),
):
    """Return retained LIVE YouTube metadata and classified topics by source."""
    response.headers["Cache-Control"] = "no-store"
    service = _service(request)
    reader = getattr(service.store, "social_workspace_bootstrap", None)
    if not callable(reader):
        raise HTTPException(503, {"code": "SOCIAL_WORKSPACE_UNAVAILABLE"})
    try:
        return reader(limit=limit, offset=offset)
    except ValueError as error:
        if str(error) == "INVALID_SOCIAL_LIMIT":
            raise HTTPException(422, {"code": "INVALID_SOCIAL_LIMIT"}) from None
        if str(error) == "INVALID_SOCIAL_OFFSET":
            raise HTTPException(422, {"code": "INVALID_SOCIAL_OFFSET"}) from None
        raise
