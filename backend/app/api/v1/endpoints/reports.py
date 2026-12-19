"""Reports & analytics with JSON, Excel (xlsx) and PDF output."""

import re
import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from fastapi.encoders import jsonable_encoder

from app.api.deps import DbSession, require
from app.core.permissions import Perm
from app.services import audit_service, report_service
from app.services.context import RequestContext
from app.utils.exporters import ReportData, to_pdf, to_xlsx

router = APIRouter(prefix="/reports", tags=["Reports"])

RepRead = Annotated[RequestContext, Depends(require(Perm.REPORTS_READ))]
Format = Literal["json", "xlsx", "pdf"]

_MEDIA = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}


def _render(db, ctx: RequestContext, report: ReportData, fmt: Format) -> Response:
    audit_service.record(db, ctx, "report.generate", "report", report.key,
                         {"period": report.period, "format": fmt})
    db.commit()
    if fmt == "json":
        return JSONResponse(jsonable_encoder(report.as_json()))
    content = to_xlsx(report) if fmt == "xlsx" else to_pdf(report)
    safe_period = re.sub(r"[^0-9A-Za-z_-]+", "_", report.period)
    filename = f"{report.key}_{safe_period}.{fmt}"
    return Response(content, media_type=_MEDIA[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


PeriodQ = Annotated[Literal["daily", "weekly", "monthly", "custom"], Query(description="Report period")]
DateQ = Annotated[date | None, Query(description="Anchor date for daily/weekly/monthly (default today)")]


@router.get("/movement", summary="Daily / weekly / monthly employee movement report")
def movement(db: DbSession, ctx: RepRead, period: PeriodQ = "daily", date_: Annotated[date | None, Query(alias="date")] = None,
             start_date: date | None = None, end_date: date | None = None,
             department_id: uuid.UUID | None = None, employee_id: uuid.UUID | None = None,
             format: Format = "json"):
    s, e = report_service.resolve_period(period, date_, start_date, end_date)
    return _render(db, ctx, report_service.movement_report(db, s, e, period, department_id, employee_id), format)


@router.get("/entry-exit", summary="Entry / exit history")
def entry_exit(db: DbSession, ctx: RepRead, period: PeriodQ = "daily",
               date_: Annotated[date | None, Query(alias="date")] = None,
               start_date: date | None = None, end_date: date | None = None,
               employee_id: uuid.UUID | None = None, department_id: uuid.UUID | None = None,
               include_unverified: bool = False, format: Format = "json"):
    s, e = report_service.resolve_period(period, date_, start_date, end_date)
    return _render(db, ctx, report_service.entry_exit_history(db, s, e, employee_id, department_id,
                                                              include_unverified), format)


@router.get("/outside-duration", summary="Outside duration summary (per employee per day)")
def outside_duration(db: DbSession, ctx: RepRead, period: PeriodQ = "weekly",
                     date_: Annotated[date | None, Query(alias="date")] = None,
                     start_date: date | None = None, end_date: date | None = None,
                     department_id: uuid.UUID | None = None, employee_id: uuid.UUID | None = None,
                     format: Format = "json"):
    s, e = report_service.resolve_period(period, date_, start_date, end_date)
    return _render(db, ctx, report_service.outside_duration_summary(db, s, e, department_id, employee_id), format)


@router.get("/zone-duration", summary="Time spent per zone")
def zone_duration(db: DbSession, ctx: RepRead, period: PeriodQ = "daily",
                  date_: Annotated[date | None, Query(alias="date")] = None,
                  start_date: date | None = None, end_date: date | None = None,
                  department_id: uuid.UUID | None = None, employee_id: uuid.UUID | None = None,
                  zone_id: uuid.UUID | None = None, format: Format = "json"):
    s, e = report_service.resolve_period(period, date_, start_date, end_date)
    return _render(db, ctx, report_service.zone_duration_report(db, s, e, department_id, employee_id, zone_id),
                   format)


@router.get("/break-movement", summary="Break-area visits and submitted personal breaks")
def break_movement(db: DbSession, ctx: RepRead, period: PeriodQ = "daily",
                   date_: Annotated[date | None, Query(alias="date")] = None,
                   start_date: date | None = None, end_date: date | None = None,
                   department_id: uuid.UUID | None = None, employee_id: uuid.UUID | None = None,
                   format: Format = "json"):
    s, e = report_service.resolve_period(period, date_, start_date, end_date)
    return _render(db, ctx, report_service.break_movement_report(db, s, e, department_id, employee_id), format)


@router.get("/camera-activity", summary="Camera activity and connectivity")
def camera_activity(db: DbSession, ctx: RepRead, period: PeriodQ = "daily",
                    date_: Annotated[date | None, Query(alias="date")] = None,
                    start_date: date | None = None, end_date: date | None = None,
                    format: Format = "json"):
    s, e = report_service.resolve_period(period, date_, start_date, end_date)
    return _render(db, ctx, report_service.camera_activity_report(db, s, e), format)


@router.get("/unknown-detections", summary="Unknown-person and unverified detections")
def unknown_detections(db: DbSession, ctx: RepRead, period: PeriodQ = "daily",
                       date_: Annotated[date | None, Query(alias="date")] = None,
                       start_date: date | None = None, end_date: date | None = None,
                       camera_id: uuid.UUID | None = None, include_pending: bool = True,
                       format: Format = "json"):
    s, e = report_service.resolve_period(period, date_, start_date, end_date)
    return _render(db, ctx, report_service.unknown_detection_report(db, s, e, camera_id, include_pending), format)
