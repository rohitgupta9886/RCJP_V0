from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import BASE_DIR, get_settings
from app.core.database import Base, SessionLocal, engine
import app.models  # noqa: F401
from app.core.templates import get_current_user_optional, render_template
from app.routers import (
    accounts,
    admin_portal,
    advocacy,
    ai,
    ai_web,
    api,
    education,
    forum,
    grievances,
    public,
    transparency,
)
from app.services.seed import seed_initial_data


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.APP_NAME} ({settings.APP_TAGLINE})",
        description="UPPSC Merit Migration & Reservation Transparency Platform",
        version="1.0.0",
        docs_url="/api/docs" if not settings.is_production else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts_list)

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "script-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    static_dir = BASE_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(public.router)
    app.include_router(education.router)
    app.include_router(transparency.router)
    app.include_router(advocacy.router)
    app.include_router(grievances.router)
    app.include_router(accounts.router)
    app.include_router(forum.router)
    app.include_router(admin_portal.router)
    app.include_router(api.router)
    app.include_router(ai.router)
    app.include_router(ai_web.router)

    @app.exception_handler(404)
    async def not_found_handler(request: Request, _exc):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Resource not found."}, status_code=404)
        db = SessionLocal()
        try:
            user = get_current_user_optional(request, db)
        finally:
            db.close()
        return render_template(request, "public/error.html", {"code": 404, "message": "Page not found."}, status_code=404, user=user)

    return app


app = create_app()
