"""Dashboard aggregation endpoints and the live WebSocket feed."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import DbSession, permissions_for, require
from app.core.exceptions import AppError
from app.core.permissions import Perm
from app.database.session import SessionLocal
from app.schemas.camera import CameraOut
from app.schemas.event import DetectionEventOut
from app.services import auth_service, dashboard_service
from app.services.context import RequestContext
from app.services.realtime import manager

router = APIRouter(tags=["Dashboard"])

DashRead = Annotated[RequestContext, Depends(require(Perm.DASHBOARD_READ))]


@router.get("/dashboard/summary", summary="Aggregated live metrics (all counts database-driven)")
def summary(db: DbSession, _: DashRead):
    return dashboard_service.summary(db)


@router.get("/dashboard/recent-events", response_model=list[DetectionEventOut], summary="Recent events")
def recent_events(db: DbSession, _: DashRead, limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return [DetectionEventOut.from_model(e) for e in dashboard_service.recent_events(db, limit)]


@router.get("/dashboard/cameras", response_model=list[CameraOut], summary="Camera connection status")
def cameras(db: DbSession, _: DashRead):
    return [CameraOut.from_model(c) for c in dashboard_service.camera_status(db)]


def _authenticate_ws(token: str) -> bool:
    db = SessionLocal()
    try:
        user, _ = auth_service.active_user_from_access_token(db, token)
        return Perm.DASHBOARD_READ.value in permissions_for(user)
    except AppError:
        return False
    finally:
        db.close()


@router.websocket("/ws/dashboard")
async def dashboard_ws(websocket: WebSocket):
    """Live updates. Authenticate by sending `{"token": "<access token>"}` as the first message
    (preferred: keeps tokens out of URLs/logs) or with `?token=` on the URL.

    Message format: `{"type": "...", "timestamp": "...", "data": {...}}` with types
    detection_event.created, detection_event.reviewed, alert.created, alert.updated,
    camera.status, presence.changed, movement_session.updated, submission.updated.
    """
    token = websocket.query_params.get("token")
    await websocket.accept()
    if not token:
        try:
            first = await asyncio.wait_for(websocket.receive_json(), timeout=10)
            token = first.get("token") if isinstance(first, dict) else None
        except Exception:
            token = None
    if not token or not await run_in_threadpool(_authenticate_ws, token):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await manager.register_accepted(websocket)
    await websocket.send_json({"type": "connection.ready", "data": {"clients": manager.connection_count}})
    try:
        while True:
            message = await websocket.receive_text()
            if message == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)
