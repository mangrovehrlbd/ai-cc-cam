"""WebSocket connection manager for live dashboard updates.

Services run in worker threads (sync SQLAlchemy), so `publish()` is thread-safe and
schedules the broadcast on the application's event loop.
"""

import asyncio
import json
import logging
import threading
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket
from fastapi.encoders import jsonable_encoder
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.utils.time import utcnow

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def register_accepted(self, websocket: WebSocket) -> None:
        """Register an already-accepted, authenticated WebSocket."""
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        with self._lock:
            self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        with self._lock:
            self._connections.discard(websocket)

    async def _broadcast(self, text: str) -> None:
        with self._lock:
            targets = list(self._connections)
        for ws in targets:
            try:
                await ws.send_text(text)
            except Exception:  # client went away
                self.disconnect(ws)

    def publish(self, message_type: str, data: Any) -> None:
        """Broadcast a message to all connected dashboard clients (fire and forget)."""
        if not self._connections or self._loop is None or self._loop.is_closed():
            return
        text = json.dumps(
            {"type": message_type, "timestamp": utcnow().isoformat(), "data": jsonable_encoder(data)}
        )
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        try:
            if running is self._loop:
                self._loop.create_task(self._broadcast(text))
            else:
                asyncio.run_coroutine_threadsafe(self._broadcast(text), self._loop)
        except RuntimeError:  # loop shutting down
            logger.debug("Dropped realtime message %s: loop unavailable", message_type)


manager = ConnectionManager()


# ---------------------------------------------------------------------------
# Transactional publishing: messages queued on a DB session are broadcast only
# after that session commits successfully (and dropped on rollback).
# ---------------------------------------------------------------------------

_QUEUE_KEY = "realtime_messages"


def queue(db: Session, message_type: str, payload: Callable[[], Any] | Any) -> None:
    """Queue a message; `payload` may be a callable evaluated after commit."""
    db.info.setdefault(_QUEUE_KEY, []).append((message_type, payload))


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    messages = session.info.pop(_QUEUE_KEY, [])
    for message_type, payload in messages:
        try:
            data = payload() if callable(payload) else payload
            manager.publish(message_type, data)
        except Exception:  # never let notification failures break a request
            logger.exception("Failed to publish realtime message %s", message_type)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_QUEUE_KEY, None)


# Message type constants
EVENT_CREATED = "detection_event.created"
EVENT_REVIEWED = "detection_event.reviewed"
ALERT_CREATED = "alert.created"
ALERT_UPDATED = "alert.updated"
CAMERA_STATUS = "camera.status"
PRESENCE_CHANGED = "presence.changed"
SESSION_UPDATED = "movement_session.updated"
SUBMISSION_UPDATED = "submission.updated"
