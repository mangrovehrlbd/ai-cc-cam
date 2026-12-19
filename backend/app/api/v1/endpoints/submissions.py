"""Employee outside-movement submissions."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import DbSession, Pagination, require, require_any
from app.core.permissions import Perm
from app.models.enums import SubmissionCategory, SubmissionMatchStatus, SubmissionStatus
from app.repositories.base import paginate
from app.schemas.common import Page
from app.schemas.submission import SubmissionCreate, SubmissionOut, SubmissionReview, SubmissionUpdate
from app.services import submission_service
from app.services.context import RequestContext

router = APIRouter(prefix="/submissions", tags=["Movement Submissions"])

CanSubmit = Annotated[RequestContext, Depends(require_any(Perm.SUBMISSIONS_CREATE_OWN,
                                                         Perm.SUBMISSIONS_CREATE_ANY))]
CanRead = Annotated[RequestContext, Depends(require_any(Perm.SUBMISSIONS_READ_OWN, Perm.SUBMISSIONS_READ))]


@router.get("/categories", response_model=list[str], summary="Submission categories")
def categories(_: CanRead):
    return [c.value for c in SubmissionCategory]


@router.post("", response_model=SubmissionOut, status_code=status.HTTP_201_CREATED,
             summary="Submit an outside movement (own, or on behalf with permission)")
def create(body: SubmissionCreate, db: DbSession, ctx: CanSubmit):
    return submission_service.create(db, ctx, body)


@router.get("", response_model=Page[SubmissionOut],
            summary="List submissions (employees see only their own)")
def list_submissions(
    db: DbSession, ctx: CanRead, pg: Pagination,
    employee_id: uuid.UUID | None = None,
    status_: Annotated[SubmissionStatus | None, Query(alias="status")] = None,
    match_status: SubmissionMatchStatus | None = None,
    category: SubmissionCategory | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
):
    stmt = submission_service.query(ctx, employee_id=employee_id, status=status_, match_status=match_status,
                                    category=category, start=start, end=end)
    items, total, pages = paginate(db, stmt, pg)
    return Page(items=items, total=total, page=pg.page, page_size=pg.page_size, pages=pages)


@router.get("/{submission_id}", response_model=SubmissionOut, summary="Get submission")
def get(submission_id: uuid.UUID, db: DbSession, ctx: CanRead):
    return submission_service.get(db, ctx, submission_id)


@router.patch("/{submission_id}", response_model=SubmissionOut, summary="Edit a pending submission")
def update(submission_id: uuid.UUID, body: SubmissionUpdate, db: DbSession, ctx: CanSubmit):
    return submission_service.update(db, ctx, submission_id, body)


@router.post("/{submission_id}/cancel", response_model=SubmissionOut, summary="Cancel a submission")
def cancel(submission_id: uuid.UUID, db: DbSession, ctx: CanSubmit):
    return submission_service.cancel(db, ctx, submission_id)


@router.post("/{submission_id}/review", response_model=SubmissionOut, summary="Approve or reject")
def review(submission_id: uuid.UUID, body: SubmissionReview, db: DbSession,
           ctx: Annotated[RequestContext, Depends(require(Perm.SUBMISSIONS_REVIEW))]):
    return submission_service.review(db, ctx, submission_id, body)


@router.post("/{submission_id}/compare", response_model=SubmissionOut,
             summary="Re-compare the submission with detected CCTV entry/exit events")
def compare(submission_id: uuid.UUID, db: DbSession, ctx: CanRead):
    return submission_service.recompare(db, ctx, submission_id)
