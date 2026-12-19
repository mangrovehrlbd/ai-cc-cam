"""Internal API for the separate AI processing engine (authenticated with X-API-Key).

The AI engine performs all video processing out-of-process (webcam or RTSP) and only
exchanges small JSON messages with this backend.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.deps import DbSession, ServiceContext
from app.core.security import decrypt_value
from app.core.config import settings
from app.core.exceptions import ValidationFailed
from app.models import Employee, EmployeeFaceProfile, Zone
from app.models.enums import EmployeeStatus, FaceProfileStatus
from app.schemas.camera import CameraHealthUpdate, CameraInternalConfig, InternalZone
from app.schemas.common import Message
from app.schemas.event import DetectionEventBatchIn, DetectionEventIn, IngestItemResult, IngestResult
from app.schemas.service import EnrollmentReference, EnrollmentResult, ProcessingStatusReport
from app.services import (
    audit_service,
    camera_service,
    employee_service,
    event_service,
    evidence_service,
    service_client_service,
)

router = APIRouter(prefix="/internal", tags=["AI Engine (internal)"])


@router.post("/events", response_model=IngestItemResult, summary="Ingest one detection event")
def ingest_event(body: DetectionEventIn, db: DbSession, ctx: ServiceContext):
    """Idempotent on `event_id`. Uncertain identities are stored as PENDING_REVIEW without an employee."""
    return event_service.ingest_batch(db, ctx, [body])[0]


@router.post("/events/batch", response_model=IngestResult, summary="Ingest up to 500 events")
def ingest_batch(body: DetectionEventBatchIn, db: DbSession, ctx: ServiceContext):
    results = event_service.ingest_batch(db, ctx, body.events)
    return IngestResult(
        created=sum(r.status == "created" for r in results),
        duplicates=sum(r.status == "duplicate" for r in results),
        rejected=sum(r.status == "rejected" for r in results),
        results=results,
    )


@router.post("/cameras/{camera_id}/health", response_model=Message, summary="Camera heartbeat / health")
def camera_health(camera_id: uuid.UUID, body: CameraHealthUpdate, db: DbSession, ctx: ServiceContext):
    camera_service.record_health(db, ctx, camera_id, body)
    return Message(message="ok")


@router.get("/cameras/config", response_model=list[CameraInternalConfig],
            summary="Camera configuration for the AI engine (includes stream credentials)")
def camera_config(db: DbSession, ctx: ServiceContext, include_disabled: bool = False):
    """Only available to authenticated service clients. Responses must not be logged by the engine."""
    configs = camera_service.internal_configs(db, only_enabled=not include_disabled)
    audit_service.record(db, ctx, "ai.camera_config_fetch", details={"count": len(configs)})
    db.commit()
    return configs


@router.get("/enrollments", response_model=list[EnrollmentReference],
            summary="Authorized face-enrolment references (consented profiles only)")
def enrollments(
    db: DbSession, ctx: ServiceContext,
    status: Annotated[list[FaceProfileStatus] | None, Query()] = None,
):
    """Returns PENDING (to enrol) and ENROLLED (to load) profiles of ACTIVE employees with recorded
    consent. Revoked profiles are never returned, so the engine must drop templates not listed."""
    statuses = status or [FaceProfileStatus.PENDING, FaceProfileStatus.ENROLLED]
    statuses = [s for s in statuses if s in (FaceProfileStatus.PENDING, FaceProfileStatus.ENROLLED)]
    rows = db.execute(
        select(EmployeeFaceProfile, Employee)
        .join(Employee, Employee.id == EmployeeFaceProfile.employee_id)
        .where(
            EmployeeFaceProfile.status.in_(statuses),
            EmployeeFaceProfile.consent_obtained.is_(True),
            Employee.status == EmployeeStatus.ACTIVE,
        )
    ).all()
    audit_service.record(db, ctx, "ai.enrollment_fetch", details={"count": len(rows)})
    db.commit()
    return [
        EnrollmentReference(
            profile_id=p.id, employee_id=e.id, employee_code=e.employee_code, status=p.status,
            reference=decrypt_value(p.reference_encrypted), model_name=p.model_name,
            model_version=p.model_version,
        )
        for p, e in rows
    ]


@router.post("/enrollments/{profile_id}/result", response_model=Message,
             summary="Report the outcome of a face enrolment")
def enrollment_result(profile_id: uuid.UUID, body: EnrollmentResult, db: DbSession, ctx: ServiceContext):
    employee_service.complete_enrollment(db, ctx, profile_id, body)
    return Message(message="recorded")


@router.post("/status", response_model=Message, summary="Report AI engine processing status")
def report_status(body: ProcessingStatusReport, db: DbSession, ctx: ServiceContext):
    service_client_service.report_status(db, ctx.service_client, body)
    return Message(message="ok")


@router.get("/zones", response_model=list[InternalZone], summary="Active zones (for zone-aware processing)")
def zones(db: DbSession, ctx: ServiceContext):
    return list(db.scalars(select(Zone).where(Zone.is_active.is_(True)).order_by(Zone.name)))


@router.post("/evidence", response_model=dict, summary="Upload an evidence snapshot (JPEG/PNG)")
async def upload_evidence(
    db: DbSession,
    ctx: ServiceContext,
    camera_id: Annotated[uuid.UUID, Form()],
    file: Annotated[UploadFile, File(description="Still image; no video")],
):
    """Returns `{"evidence_ref": "..."}` to put in the event's `evidence_ref` field."""
    content = await file.read(settings.MAX_EVIDENCE_SIZE_BYTES + 1)
    if len(content) > settings.MAX_EVIDENCE_SIZE_BYTES:
        raise ValidationFailed("Evidence image is too large")
    ref = await run_in_threadpool(evidence_service.store_snapshot, db, ctx, camera_id, content)
    return {"evidence_ref": ref}
