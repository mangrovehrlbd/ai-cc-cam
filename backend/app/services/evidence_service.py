"""Evidence snapshots uploaded by the AI engine.

Only still images (JPEG/PNG) are accepted — no video is stored. Files live under
EVIDENCE_DIR/<camera_id>/<YYYY-MM-DD>/<random>.<ext>, are served only through short-lived
signed links and are deleted by the retention policy.
"""

import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ValidationFailed
from app.repositories.repositories import CameraRepository
from app.services import audit_service
from app.services.context import RequestContext
from app.utils.time import local_today

_SIGNATURES = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png"}


def store_snapshot(db: Session, ctx: RequestContext, camera_id: uuid.UUID, content: bytes) -> str:
    CameraRepository(db).get_or_404(camera_id)
    if not content:
        raise ValidationFailed("Empty file")
    if len(content) > settings.MAX_EVIDENCE_SIZE_BYTES:
        raise ValidationFailed("Evidence image is too large")
    ext = next((e for sig, e in _SIGNATURES.items() if content.startswith(sig)), None)
    if ext is None:
        raise ValidationFailed("Evidence must be a JPEG or PNG image")
    relative = Path(str(camera_id)) / local_today().isoformat() / f"{uuid.uuid4().hex}{ext}"
    target = Path(settings.EVIDENCE_DIR) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    ref = relative.as_posix()
    audit_service.record(db, ctx, "evidence.upload", "camera", camera_id, {"evidence_ref": ref})
    db.commit()
    return ref
