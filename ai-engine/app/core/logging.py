import logging
import re
import sys

from app.core.config import settings

_CREDENTIAL_URL = re.compile(r"(rtsp|rtsps|http|https)://[^/\s:@]+:[^@\s]+@", re.IGNORECASE)


class RedactCredentialsFilter(logging.Filter):
    """Masks user:password in any URL that ends up in a log line."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "@" in msg:
            record.msg = _CREDENTIAL_URL.sub(r"\1://***:***@", msg)
            record.args = ()
        return True


def configure_logging(level: str | None = None) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    handler.addFilter(RedactCredentialsFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(getattr(logging, (level or settings.LOG_LEVEL).upper(), logging.INFO))
    for noisy in ("httpx", "httpcore", "ultralytics", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
