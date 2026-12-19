"""Engine entry point: `python -m app.main` (runs the pipelines and the local control API)."""

import ipaddress
import logging
from contextlib import asynccontextmanager

import uvicorn

from app.api.control import create_control_app
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.pipeline.manager import EngineManager

logger = logging.getLogger("app.main")


def build_app(manager: EngineManager | None = None):
    settings = get_settings()
    manager = manager or EngineManager(settings)

    @asynccontextmanager
    async def lifespan(_app):
        manager.start()
        try:
            yield
        finally:
            manager.stop()

    return create_control_app(manager, settings.CONTROL_API_KEY, lifespan=lifespan)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    try:
        loopback = ipaddress.ip_address(settings.CONTROL_HOST).is_loopback
    except ValueError:
        loopback = settings.CONTROL_HOST == "localhost"
    if not loopback:
        logger.warning("Control API bound to %s - make sure it is firewalled and CONTROL_API_KEY is strong",
                       settings.CONTROL_HOST)
    if not settings.CONTROL_API_KEY:
        logger.warning("CONTROL_API_KEY is empty: control endpoints are disabled (only /health works)")
    uvicorn.run(build_app(), host=settings.CONTROL_HOST, port=settings.CONTROL_PORT, log_level="warning")


if __name__ == "__main__":
    main()
