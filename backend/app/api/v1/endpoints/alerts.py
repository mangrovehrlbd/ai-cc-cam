"""Alerts (indicators for human review)."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import DbSession, Pagination, require
from app.core.permissions import Perm
from app.models.enums import AlertSeverity, AlertStatus, AlertType
from app.repositories.base import paginate
from app.repositories.repositories import AlertRepository
from app.schemas.alert import AlertOut, AlertReview
from app.schemas.common import Page
from app.services import alert_service
from app.services.context import RequestContext

router = APIRouter(prefix="/alerts", tags=["Alerts"])

AlRead = Annotated[RequestContext, Depends(require(Perm.ALERTS_READ))]


@router.get("", response_model=Page[AlertOut], summary="List alerts")
def list_alerts(
    db: DbSession, _: AlRead, pg: Pagination,
    status_: Annotated[list[AlertStatus] | None, Query(alias="status")] = None,
    alert_type: AlertType | None = None,
    severity: AlertSeverity | None = None,
    employee_id: uuid.UUID | None = None,
    camera_id: uuid.UUID | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    active_only: bool = False,
):
    statuses = [AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED] if active_only else status_
    stmt = alert_service.query(status=statuses, alert_type=alert_type, severity=severity,
                               employee_id=employee_id, camera_id=camera_id, start=start, end=end)
    items, total, pages = paginate(db, stmt, pg)
    return Page(items=items, total=total, page=pg.page, page_size=pg.page_size, pages=pages)


@router.get("/types", response_model=list[str], summary="Alert types")
def alert_types(_: AlRead):
    return [t.value for t in AlertType]


@router.get("/{alert_id}", response_model=AlertOut, summary="Get alert")
def get_alert(alert_id: uuid.UUID, db: DbSession, _: AlRead):
    return AlertRepository(db).get_or_404(alert_id)


@router.post("/{alert_id}/review", response_model=AlertOut,
             summary="Acknowledge, resolve or dismiss an alert")
def review_alert(alert_id: uuid.UUID, body: AlertReview, db: DbSession,
                 ctx: Annotated[RequestContext, Depends(require(Perm.ALERTS_REVIEW))]):
    return alert_service.review_alert(db, ctx, alert_id, body)
