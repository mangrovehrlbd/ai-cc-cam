"""Local control / health API of the engine.

Every endpoint except GET /health requires the X-Control-Key header (CONTROL_API_KEY). If no
key is configured the protected endpoints are disabled. The API binds to 127.0.0.1 by default;
do not expose it publicly.
"""

import hmac
import time
import uuid
from typing import Annotated

import cv2
import numpy as np
from fastapi import APIRouter, Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from app.pipeline.manager import EngineManager
from app.schemas.models import EventType

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ENROLL_IMAGES = 20


class TestEventRequest(BaseModel):
    event_type: EventType = EventType.PERSON_DETECTED


def create_control_app(manager: EngineManager, control_key: str, *, lifespan=None) -> FastAPI:
    app = FastAPI(title="CCTV AI Engine - control API", version=manager.s.ENGINE_VERSION, lifespan=lifespan,
                  docs_url="/docs", redoc_url=None)

    def require_key(x_control_key: Annotated[str | None, Header()] = None) -> None:
        if not control_key:
            raise HTTPException(503, "control API disabled: CONTROL_API_KEY is not configured")
        if not x_control_key or not hmac.compare_digest(x_control_key.encode(), control_key.encode()):
            raise HTTPException(401, "invalid or missing X-Control-Key")

    def camera_or_404(camera_id: uuid.UUID) -> uuid.UUID:
        if camera_id not in manager.configs:
            raise HTTPException(404, "camera not configured on this engine")
        return camera_id

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "ok", "engine": manager.s.ENGINE_NAME, "cameras_running": len(manager.processors)}

    r = APIRouter(dependencies=[Depends(require_key)])

    @r.get("/status", tags=["status"])
    def status():
        return manager.status()

    @r.get("/cameras", tags=["cameras"])
    def cameras():
        return manager.cameras()

    @r.post("/cameras/{camera_id}/start", tags=["cameras"])
    def start_camera(camera_id: uuid.UUID):
        camera_or_404(camera_id)
        ok = manager.start_camera(camera_id)
        if not ok:
            raise HTTPException(409, manager.camera_errors.get(camera_id, "camera could not be started"))
        return {"running": True}

    @r.post("/cameras/{camera_id}/stop", tags=["cameras"])
    def stop_camera(camera_id: uuid.UUID):
        camera_or_404(camera_id)
        manager.stop_camera(camera_id)
        return {"running": False}

    @r.get("/cameras/{camera_id}/preview.jpg", tags=["cameras"])
    def preview(camera_id: uuid.UUID):
        camera_or_404(camera_id)
        try:
            jpeg = manager.preview_jpeg(camera_id)
        except KeyError:
            raise HTTPException(409, "camera is not running") from None
        if jpeg is None:
            raise HTTPException(503, "no frame processed yet")
        return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @r.get("/cameras/{camera_id}/stream", tags=["cameras"])
    def stream(camera_id: uuid.UUID, fps: Annotated[float, Query(gt=0, le=15)] = 5):
        """Annotated MJPEG preview (live testing only; nothing is recorded)."""
        camera_or_404(camera_id)
        if camera_id not in manager.processors:
            raise HTTPException(409, "camera is not running")

        def frames():
            while True:
                try:
                    jpeg = manager.preview_jpeg(camera_id)
                except KeyError:  # camera stopped
                    return
                if jpeg:
                    yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                time.sleep(1.0 / fps)

        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")

    @r.post("/cameras/{camera_id}/test-event", tags=["cameras"])
    def test_event(camera_id: uuid.UUID, body: TestEventRequest | None = None):
        camera_or_404(camera_id)
        return manager.send_test_event(camera_id, (body or TestEventRequest()).event_type)

    @r.post("/sync", tags=["sync"])
    def sync():
        return {"config": manager.sync_config(), "enrollments": manager.sync_enrollments()}

    @r.get("/events/recent", tags=["events"])
    def recent_events(limit: Annotated[int, Query(ge=1, le=200)] = 50):
        return manager.recent_events(limit)

    @r.get("/queue", tags=["events"])
    def queue():
        return {"stats": manager.queue.stats(), "dead_letters": manager.queue.dead_letters()}

    @r.get("/enrollments/pending", tags=["enrolment"])
    def pending_enrollments():
        return manager.pending_enrollments()

    @r.post("/enrollments/{profile_id}", tags=["enrolment"])
    async def enroll(profile_id: uuid.UUID, files: Annotated[list[UploadFile], File()]):
        """Enrol a consented PENDING profile from sample images (processed in memory, never stored)."""
        if not files or len(files) > MAX_ENROLL_IMAGES:
            raise HTTPException(422, f"send 1-{MAX_ENROLL_IMAGES} images")
        images = []
        for f in files:
            data = await f.read(MAX_UPLOAD_BYTES + 1)
            if len(data) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "image too large")
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise HTTPException(422, f"{f.filename or 'file'} is not a readable image")
            images.append(img)
        try:
            outcome = manager.enroll(profile_id, images)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from None
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from None
        finally:
            images.clear()
        return {"success": outcome.success, "sample_count": outcome.sample_count,
                "quality_score": outcome.quality_score, "failure_reason": outcome.failure_reason,
                "rejected_samples": outcome.rejected_samples}

    app.include_router(r)
    return app
