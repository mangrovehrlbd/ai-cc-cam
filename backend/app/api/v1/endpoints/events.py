"""Detection events: browse, review, secure evidence access, correction history."""

import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse

from app.api.deps import DbSession, Pagination, base_context, require
from app.core.config import settings
from app.core.exceptions import AuthenticationError, NotFoundError
from app.core.permissions import Perm
from app.core.security import TokenError, create_token, decode_token
from app.models.enums import EventType, ReviewStatus
from app.repositories.base import paginate
from app.repositories.repositories import EventRepository
from app.schemas.common import Page
from app.schemas.event import CorrectionRecordOut, DetectionEventOut, EventReviewRequest, EvidenceLink
from app.services import audit_service, event_service
from app.services.context import RequestContext

router = APIRouter(tags=["Detection Events"])

EvRead = Annotated[RequestContext, Depends(require(Perm.EVENTS_READ))]


@router.get("/events", response_model=Page[DetectionEventOut], summary="Search detection events")
def list_events(
    db: DbSession, _: EvRead, pg: Pagination,
    event_type: Annotated[list[EventType] | None, Query()] = None,
    camera_id: uuid.UUID | None = None,
    employee_id: uuid.UUID | None = None,
    zone_id: uuid.UUID | None = None,
    review_status: ReviewStatus | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    min_confidence: Annotated[float | None, Query(ge=0, le=1)] = None,
    tracking_id: str | None = None,
):
    stmt = EventRepository(db).filter(
        event_types=event_type, camera_id=camera_id, employee_id=employee_id, zone_id=zone_id,
        review_status=review_status, start=start, end=end, min_confidence=min_confidence,
        tracking_id=tracking_id,
    )
    items, total, pages = paginate(db, stmt, pg)
    return Page(items=[DetectionEventOut.from_model(e) for e in items], total=total, page=pg.page,
                page_size=pg.page_size, pages=pages)


@router.get("/events/review-queue", response_model=Page[DetectionEventOut],
            summary="Uncertain detections awaiting human review")
def review_queue(db: DbSession, _: Annotated[RequestContext, Depends(require(Perm.EVENTS_REVIEW))],
                 pg: Pagination, camera_id: uuid.UUID | None = None):
    stmt = EventRepository(db).filter(review_status=ReviewStatus.PENDING_REVIEW, camera_id=camera_id)
    items, total, pages = paginate(db, stmt, pg)
    return Page(items=[DetectionEventOut.from_model(e) for e in items], total=total, page=pg.page,
                page_size=pg.page_size, pages=pages)


@router.get("/events/{event_id}", response_model=DetectionEventOut, summary="Get detection event")
def get_event(event_id: uuid.UUID, db: DbSession, _: EvRead):
    return DetectionEventOut.from_model(EventRepository(db).get_or_404(event_id))


@router.post("/events/{event_id}/review", response_model=DetectionEventOut,
             summary="Verify (assign identity) or reject a detection")
def review_event(event_id: uuid.UUID, body: EventReviewRequest, db: DbSession,
                 ctx: Annotated[RequestContext, Depends(require(Perm.EVENTS_REVIEW))]):
    """The original AI fields stay immutable; the decision is stored in the correction history and
    movement sessions for affected employees are re-derived."""
    return DetectionEventOut.from_model(event_service.review_event(db, ctx, event_id, body))


@router.get("/events/{event_id}/corrections", response_model=list[CorrectionRecordOut],
            summary="Review / correction history of an event")
def event_corrections(event_id: uuid.UUID, db: DbSession, _: EvRead):
    EventRepository(db).get_or_404(event_id)
    return event_service.corrections_for(db, "detection_event", event_id)


@router.post("/events/{event_id}/evidence-link", response_model=EvidenceLink,
             summary="Issue a short-lived link to the event's evidence")
def evidence_link(event_id: uuid.UUID, request: Request, db: DbSession,
                  ctx: Annotated[RequestContext, Depends(require(Perm.EVIDENCE_READ))]):
    event = EventRepository(db).get_or_404(event_id)
    if not event.evidence_ref:
        raise NotFoundError("This event has no evidence")
    token, _, expires_at = create_token(
        str(event.id), "evidence", timedelta(seconds=settings.EVIDENCE_LINK_EXPIRE_SECONDS),
        {"uid": str(ctx.user_id)},
    )
    audit_service.record(db, ctx, "evidence.link_issued", "detection_event", event.id)
    db.commit()
    url = str(request.url_for("get_evidence", token=token))
    return EvidenceLink(url=url, expires_at=expires_at)


@router.get("/evidence/{token}", name="get_evidence", response_class=FileResponse,
            summary="Download evidence using a signed short-lived link")
def get_evidence(token: str, request: Request, db: DbSession):
    try:
        payload = decode_token(token, "evidence")
    except TokenError as exc:
        raise AuthenticationError(str(exc)) from exc
    event = EventRepository(db).get_or_404(uuid.UUID(payload["sub"]))
    if not event.evidence_ref:
        raise NotFoundError("Evidence not found")
    root = Path(settings.EVIDENCE_DIR).resolve()
    path = (root / event.evidence_ref).resolve()
    if root not in path.parents or not path.is_file():
        raise NotFoundError("Evidence file not available")
    ctx = base_context(request)
    audit_service.record(db, ctx, "evidence.download", "detection_event", event.id,
                         {"issued_to": payload.get("uid")})
    db.commit()
    return FileResponse(path, headers={"Cache-Control": "private, no-store"})
