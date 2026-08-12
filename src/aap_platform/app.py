from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .adapters import AdapterError
from .api import create_api_router
from .config import Settings
from .forge import ForgeError
from .grants import GrantError
from .model_pool import ModelError
from .orchestrator import WorkflowError
from .plugins import PluginError
from .registry import RegistryError
from .runtime import RuntimeErrorAAP
from .services import build_services


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        )
        path = request.url.path
        if path == "/" or path.startswith("/app/") or path.startswith("/assets/"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                "form-action 'self'; img-src 'self' data:; object-src 'none'",
            )
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response


class MutationGuardMiddleware(BaseHTTPMiddleware):
    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

    def __init__(self, app: Any, token: str) -> None:
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        if request.url.path.startswith("/api/v1/") and request.method not in self.SAFE_METHODS:
            supplied = request.headers.get("x-aap-csrf", "")
            if not hmac.compare_digest(supplied, self.token):
                return JSONResponse({"detail": "missing or invalid AAP mutation token"}, status_code=403)
        return await call_next(request)


class RemoteBearerMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, enabled: bool, token: str | None) -> None:
        super().__init__(app)
        self.enabled = enabled
        self.token = token

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        path = request.url.path
        public_shell = path == "/" or path.startswith("/assets/") or path.startswith("/app/")
        public_card = path.endswith("/.well-known/agent-card.json")
        if self.enabled and not (public_shell or public_card):
            authorization = request.headers.get("authorization", "")
            expected = f"Bearer {self.token}" if self.token else ""
            if not expected or not hmac.compare_digest(authorization, expected):
                return JSONResponse(
                    {"detail": "remote AAP authentication required"}, status_code=401
                )
        return await call_next(request)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = (settings or Settings.from_env()).normalized()
    if settings.allow_remote and not settings.a2a_bearer_token:
        raise RuntimeError(
            "AAP_ALLOW_REMOTE requires AAP_A2A_BEARER_TOKEN. The dashboard and control API must not be exposed anonymously."
        )
    services = build_services(settings)
    services.plugins.scan()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            services.db.close()

    app = FastAPI(
        title="AAP — Agentic Application Platform",
        version=__version__,
        description=(
            "Projects scoped logical agents onto existing applications, exposes them through A2A, "
            "and coordinates them through signed user authority."
        ),
        lifespan=lifespan,
    )
    app.state.services = services
    app.add_middleware(MutationGuardMiddleware, token=settings.csrf_token)
    app.add_middleware(
        RemoteBearerMiddleware,
        enabled=settings.allow_remote,
        token=settings.a2a_bearer_token,
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["*"] if settings.allow_remote else ["127.0.0.1", "localhost", "testserver"],
    )
    # Starlette executes the most recently added middleware outermost, so security
    # headers are applied even to authentication and mutation-guard responses.
    app.add_middleware(SecurityHeadersMiddleware)
    app.include_router(create_api_router(services, app))
    services.a2a.mount_all(app)

    static_dir = Path(__file__).with_name("static")
    app.mount("/assets", StaticFiles(directory=static_dir), name="assets")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/app/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.exception_handler(GrantError)
    async def grant_error(_: Request, exc: GrantError) -> JSONResponse:
        return JSONResponse({"detail": str(exc), "type": "GrantError"}, status_code=403)

    @app.exception_handler(RegistryError)
    @app.exception_handler(AdapterError)
    @app.exception_handler(ForgeError)
    @app.exception_handler(ModelError)
    @app.exception_handler(WorkflowError)
    @app.exception_handler(PluginError)
    @app.exception_handler(RuntimeErrorAAP)
    async def domain_error(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            {"detail": str(exc), "type": exc.__class__.__name__}, status_code=400
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        if request.url.path.startswith("/api/"):
            detail = str(exc) if not settings.allow_remote else "internal AAP error"
            return JSONResponse(
                {"detail": detail, "type": exc.__class__.__name__}, status_code=500
            )
        raise exc

    return app
