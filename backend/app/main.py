"""FastAPI application entry point."""

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database.session import SessionLocal
from app.middleware.request_context import RequestContextMiddleware, SecurityHeadersMiddleware
from app.services import monitoring_service
from app.services.realtime import manager
from app.utils.time import utcnow

configure_logging()
logger = logging.getLogger("app")


def _run_monitor_cycle(state: dict) -> None:
    db = SessionLocal()
    try:
        result = monitoring_service.run_checks(db)
        if any(result.values()):
            logger.info("Monitor cycle: %s", result)
        now = utcnow()
        if state.get("last_purge") is None or now - state["last_purge"] > timedelta(hours=24):
            monitoring_service.purge_expired_data(db)
            state["last_purge"] = now
    finally:
        db.close()


async def _monitor_loop() -> None:
    """Clock-driven checks run in a worker thread; video processing never runs here."""
    state: dict = {}
    while True:
        try:
            await asyncio.to_thread(_run_monitor_cycle, state)
        except Exception:
            logger.exception("Monitor cycle failed")
        await asyncio.sleep(settings.MONITOR_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    manager.bind_loop(asyncio.get_running_loop())
    settings.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    settings.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    task = None
    if settings.ENABLE_BACKGROUND_JOBS:
        task = asyncio.create_task(_monitor_loop())
    logger.info("%s v%s started (%s)", settings.APP_NAME, settings.APP_VERSION, settings.ENVIRONMENT)
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Backend for AI-powered CCTV workforce monitoring: employees, cameras, zones, AI detection "
            "events, entry/exit & indoor movement, outside-movement submissions, alerts, reports and "
            "live dashboard updates.\n\n"
            "**Authentication:** `POST /api/v1/auth/login` → use `Authorization: Bearer <access_token>`. "
            "The AI engine uses `X-API-Key` on `/api/v1/internal/*`.\n\n"
            "**Errors:** `{\"error\": {\"code\", \"message\", \"details\", \"request_id\"}}`.\n\n"
            "AI detections are indicators for human review; they are not proof of attendance or of "
            "policy violations. This system is independent of the fingerprint attendance system."
        ),
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        openapi_url="/openapi.json" if not settings.is_production else f"{settings.API_V1_PREFIX}/openapi.json",
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-API-Key"],
        expose_headers=["X-Request-ID", "Content-Disposition"],
    )
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    @app.get("/health", tags=["Health"], summary="Liveness probe")
    def health():
        return {"status": "ok", "version": settings.APP_VERSION}

    @app.get("/health/ready", tags=["Health"], summary="Readiness probe (database connectivity)")
    def ready():
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
            return {"status": "ready", "database": "ok", "websocket_clients": manager.connection_count}
        finally:
            db.close()

    return app


app = create_app()
