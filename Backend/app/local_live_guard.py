"""Loopback-only ASGI guard for a future personal live-demo composition.

This guard alone does not provide quota protection or authorize provider calls.
"""

import ipaddress
import re

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.api.fetches import validate_public_request_origin


class LocalLiveGuard:
    def __init__(self, app):
        self.app = app
        self.body_limiter = CollectionBodySizeLimit(app)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        try:
            peer = scope.get("client")
            if (not peer or not ipaddress.ip_address(peer[0]).is_loopback
                    or scope.get("scheme") != "http"
                    or len(request.headers.getlist("host")) != 1
                    or len(request.headers.getlist("origin")) > 1):
                raise ValueError("not a loopback request")
            validate_public_request_origin(request, "local")
        except (ValueError, HTTPException):
            await JSONResponse({"detail": {"code": "LOCAL_ONLY"}}, status_code=403)(scope, receive, send)
            return
        path = scope.get("path", "")
        method = scope.get("method", "").upper()
        collection_id = r"(?:[0-9a-f-]{36}|topic-[0-9a-f]{32})"
        collection_read = (
            method == "GET" and path in {"/api/v1/collections", "/api/v1/collections/inbox"}
        ) or (method == "GET" and re.fullmatch(
            r"/api/v1/collections/keywords/[a-f0-9]{64}", path
        )) or (method == "GET" and re.fullmatch(
            rf"/api/v1/collections/(?:jobs/[^/]{{1,64}}|{collection_id}/(?:keywords|top-hot)|classifications/[a-f0-9]{{64}})", path
        )) or (method == "GET" and re.fullmatch(
            r"/api/v1/collections/suggestions/(?:[0-9a-f-]{36}|prop_[0-9a-f]{32})", path
        ))
        algorithm_read = method == "GET" and path in {
            "/api/v1/algorithms", "/api/v1/algorithms/results",
        }
        dataset_read = method == "GET" and path in {
            "/api/v1/datasets/latest", "/api/v1/datasets/latest/keywords",
        }
        product_read = method == "GET" and path in {
            "/api/v1/runtime", "/api/v1/analytics/overview", "/api/v1/dashboard/bootstrap",
            "/api/v1/sources/library", "/api/v1/taxonomy/categories",
            "/api/v1/scheduler", "/api/v1/runs/history",
        }
        ai_read = method == "GET" and (
            path in {"/api/v1/ai/capabilities", "/api/v1/ai/product-ideas", "/api/v1/ai/jobs"}
            or re.fullmatch(r"/api/v1/ai/jobs/[A-Za-z0-9_-]{1,80}", path)
        )
        ai_write = (
            method == "POST" and path in {
                "/api/v1/ai/classifications/reclassify", "/api/v1/ai/recommendations",
                "/api/v1/ai/product-ideas",
            }
        ) or (method == "POST" and re.fullmatch(
            r"/api/v1/ai/classifications/previews/[A-Za-z0-9_-]{1,80}/apply", path
        )) or (method == "POST" and re.fullmatch(
            r"/api/v1/ai/jobs/[A-Za-z0-9_-]{1,80}/resume", path
        )) or (method == "POST" and re.fullmatch(
            r"/api/v1/ai/jobs/[A-Za-z0-9_-]{1,80}/apply-preview", path
        )) or (method == "PATCH" and re.fullmatch(
            r"/api/v1/ai/product-ideas/[a-f0-9]{32}", path
        )) or (method == "PATCH" and re.fullmatch(
            r"/api/v1/ai/proposals/[A-Za-z0-9_-]{1,128}", path
        ))
        run_history_detail = method == "GET" and re.fullmatch(
            r"/api/v1/runs/history/[A-Za-z0-9_-]{1,64}", path
        )
        scheduler_write = (
            (method == "POST" and path == "/api/v1/scheduler")
            or (method == "PATCH" and re.fullmatch(r"/api/v1/scheduler/[a-f0-9]{32}", path))
        )
        collection_write = (
            method == "POST" and path in {
                "/api/v1/collections", "/api/v1/collections/organize", "/api/v1/collections/mode",
                "/api/v1/collections/bulk", "/api/v1/collections/reclassify",
                "/api/v1/collections/reclassify-cached",
            }
        ) or (method == "POST" and re.fullmatch(
            rf"/api/v1/collections/(?:jobs/[^/]{{1,64}}/resume|reconciliation/reconcile-[0-9a-f-]{{36}}/rollback|[^/]{{1,64}}/merge|{collection_id}/(?:keywords|top-hot)|suggestions/(?:[0-9a-f-]{{36}}|prop_[0-9a-f]{{32}})/(?:accept|reject))", path
        )) or (method == "PATCH" and re.fullmatch(
            rf"/api/v1/collections/{collection_id}", path
        )) or (method == "DELETE" and re.fullmatch(
            rf"/api/v1/collections/{collection_id}(?:/keywords/[a-f0-9]{{64}})?", path
        ))
        frontend_page = method == "GET" and path.rstrip("/") in {
            "", "/keywords", "/collections", "/products", "/trends", "/sources",
            "/research", "/settings", "/runs", "/algorithms", "/quality",
            "/privacy", "/terms", "/privacy.html", "/terms.html", "/policy.css", "/reports",
        }
        frontend_asset = method == "GET" and (
            path in {"/app.js", "/styles.css", "/phoenix.css", "/favicon.svg"}
            or path.startswith(("/modules/", "/assets/", "/licenses/"))
        )
        fetch_collection_recovery = method == "POST" and re.fullmatch(
            r"/api/v1/fetches/[a-f0-9]{32}/collections", path
        )
        frontend_detail = method == "GET" and re.fullmatch(
            r"/(?:sources|collections|trends)/[^/]{1,128}", path
        )
        allowed = (
            (method == "GET" and path in {
                "/dashboard", "/dashboard/", "/api/v1/capabilities", "/api/health",
                "/api/v1/algorithms", "/api/v1/algorithms/results",
            })
            or (method == "GET" and path.startswith("/dashboard/"))
            or frontend_page or frontend_asset or frontend_detail
            or (method == "POST" and path == "/api/v1/fetches")
            or (method == "POST" and path == "/api/v1/fetches/history")
            or (method == "GET" and path.startswith("/api/v1/fetches/"))
            or fetch_collection_recovery
            or collection_read or collection_write or algorithm_read or dataset_read
            or product_read or run_history_detail or scheduler_write
            or ai_read or ai_write
        )
        if not allowed:
            status = 405 if path in {
                "/", "/dashboard", "/dashboard/", "/keywords", "/collections", "/products",
                "/trends", "/sources", "/settings", "/runs", "/algorithms",
                "/quality", "/privacy", "/terms", "/privacy.html", "/terms.html",
                "/app.js", "/styles.css", "/phoenix.css", "/policy.css", "/api/v1/capabilities",
                "/api/health", "/api/v1/fetches", "/api/v1/fetches/history",
                "/api/v1/algorithms", "/api/v1/algorithms/results",
                "/api/v1/datasets/latest", "/api/v1/datasets/latest/keywords",
            } or path.startswith("/api/v1/fetches/") else 404
            await JSONResponse({"detail": {"code": "LOCAL_ROUTE_NOT_ALLOWED"}},
                               status_code=status)(scope, receive, send)
            return
        await self.body_limiter(scope, receive, send)


class CollectionBodySizeLimit:
    """Bound JSON request bytes before FastAPI parses user-owned Collection inputs."""

    maximum_bytes = 32 * 1024
    workspace_ai_context_bytes = 1_048_576
    workspace_ai_context_routes = {
        "/api/v1/ai/classifications/reclassify",
        "/api/v1/ai/recommendations",
    }

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (scope.get("type") != "http" or scope.get("method", "").upper() not in {"POST", "PATCH"}
                or not (path.startswith("/api/v1/collections") or path.startswith("/api/v1/ai/"))):
            await self.app(scope, receive, send)
            return
        workspace_context_route = path in self.workspace_ai_context_routes or bool(re.fullmatch(
            r"/api/v1/ai/jobs/[A-Za-z0-9_-]{1,80}/(?:resume|apply-preview)", path,
        ))
        maximum_bytes = (self.workspace_ai_context_bytes
                         if workspace_context_route else self.maximum_bytes)
        content_length = None
        for key, value in scope.get("headers", []):
            if key.lower() == b"content-length":
                try:
                    content_length = int(value)
                except ValueError:
                    content_length = maximum_bytes + 1
        if content_length is not None and content_length > maximum_bytes:
            await JSONResponse({"detail": {"code": "REQUEST_TOO_LARGE"}}, status_code=413)(scope, receive, send)
            return
        messages, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            size += len(message.get("body", b""))
            if size > maximum_bytes:
                await JSONResponse({"detail": {"code": "REQUEST_TOO_LARGE"}}, status_code=413)(scope, receive, send)
                return
            messages.append(message)
            if not message.get("more_body", False):
                break
        iterator = iter(messages)

        async def replay():
            try:
                return next(iterator)
            except StopIteration:
                return await receive()

        await self.app(scope, replay, send)
