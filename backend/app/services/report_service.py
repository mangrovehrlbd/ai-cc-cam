"""Reports and analytics. All figures are computed from the database for the requested period."""

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ValidationFailed
from app.models import (
    Alert,
    Camera,
    DetectionEvent,
    Employee,
    EmployeeMovementSubmission,
    MovementSession,
    Zone,
)
from app.models.enums import (
    AlertType,
    EmployeeStatus,
    EventType,
    ReviewStatus,
    SessionStatus,
    SessionType,
    SubmissionStatus,
    ZoneType,
)
from app.services import settings_service as settings_svc
from app.services.movement_service import RELIABLE
from app.utils.exporters import ReportData
from app.utils.time import local_date_of, local_today, overlap_seconds, range_bounds, utcnow

Period = Literal["daily", "weekly", "monthly", "custom"]

COUNTED = (SessionStatus.OPEN, SessionStatus.CLOSED)
DISCLAIMER = ("Figures are derived from AI camera detections and may be incomplete. They are "
              "indicators for review, not proof of attendance or policy violations.")


def resolve_period(period: Period, day: date | None, start: date | None, end: date | None) -> tuple[date, date]:
    day = day or local_today()
    if period == "daily":
        return day, day
    if period == "weekly":
        monday = day - timedelta(days=day.weekday())
        return monday, monday + timedelta(days=6)
    if period == "monthly":
        first = day.replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        return first, nxt - timedelta(days=1)
    if not start or not end:
        raise ValidationFailed("start_date and end_date are required for custom periods")
    if end < start:
        raise ValidationFailed("end_date must be on or after start_date")
    if (end - start).days > 366:
        raise ValidationFailed("custom periods are limited to 366 days")
    return start, end


def _label(start: date, end: date) -> str:
    return start.isoformat() if start == end else f"{start.isoformat()} to {end.isoformat()}"


def _employees(db: Session, department_id: uuid.UUID | None, employee_id: uuid.UUID | None,
               include_inactive: bool = False) -> list[Employee]:
    stmt = select(Employee).order_by(Employee.employee_code)
    if not include_inactive:
        stmt = stmt.where(Employee.status == EmployeeStatus.ACTIVE)
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if employee_id:
        stmt = stmt.where(Employee.id == employee_id)
    return list(db.scalars(stmt).unique())


def _sessions(db: Session, ws: datetime, we: datetime, session_type: SessionType,
              employee_ids: list[uuid.UUID] | None = None) -> list[MovementSession]:
    stmt = select(MovementSession).where(
        MovementSession.session_type == session_type,
        MovementSession.status != SessionStatus.VOID,
        MovementSession.started_at.is_not(None) | MovementSession.ended_at.is_not(None),
        (MovementSession.started_at.is_(None)) | (MovementSession.started_at < we),
        (MovementSession.ended_at.is_(None)) | (MovementSession.ended_at >= ws),
    )
    if employee_ids is not None:
        stmt = stmt.where(MovementSession.employee_id.in_(employee_ids))
    return list(db.scalars(stmt.order_by(MovementSession.started_at)).unique())


def _is_departure(s: MovementSession) -> bool:
    """End-of-day departure: OVERNIGHT, or an OUTSIDE session still open from a previous day."""
    if s.session_type != SessionType.OUTSIDE:
        return False
    if s.status == SessionStatus.OVERNIGHT:
        return True
    return (s.status == SessionStatus.OPEN and s.started_at is not None
            and local_date_of(s.started_at) < local_today())


def _counted_seconds(s: MovementSession, ws: datetime, we: datetime, now: datetime) -> int:
    if s.status not in COUNTED or s.started_at is None or _is_departure(s):
        return 0
    return overlap_seconds(s.started_at, s.ended_at or now, ws, we)


def _mins(seconds: float) -> float:
    return round(seconds / 60, 1)


def _boundary_events(db: Session, ws: datetime, we: datetime, employee_ids: list[uuid.UUID] | None,
                     include_unverified: bool = False) -> list[DetectionEvent]:
    stmt = select(DetectionEvent).where(
        DetectionEvent.event_type.in_([EventType.ENTRY_DETECTED, EventType.EXIT_DETECTED]),
        DetectionEvent.occurred_at >= ws,
        DetectionEvent.occurred_at < we,
    )
    if include_unverified:
        stmt = stmt.where(DetectionEvent.review_status != ReviewStatus.REJECTED)
    else:
        stmt = stmt.where(DetectionEvent.review_status.in_(RELIABLE))
    if employee_ids is not None:
        stmt = stmt.where(
            DetectionEvent.employee_id.in_(employee_ids) | DetectionEvent.reported_employee_id.in_(employee_ids)
            if include_unverified else DetectionEvent.employee_id.in_(employee_ids)
        )
    return list(db.scalars(stmt.order_by(DetectionEvent.occurred_at)).unique())


# ---------------------------------------------------------------- reports


def movement_report(db: Session, start: date, end: date, period_name: str,
                    department_id=None, employee_id=None) -> ReportData:
    ws, we = range_bounds(start, end)
    now = utcnow()
    employees = _employees(db, department_id, employee_id)
    ids = [e.id for e in employees]
    outside = _sessions(db, ws, we, SessionType.OUTSIDE, ids)
    zones = _sessions(db, ws, we, SessionType.ZONE, ids)
    zone_types = {z.id: z.zone_type for z in db.scalars(select(Zone))}
    events = _boundary_events(db, ws, we, ids)
    subs = db.execute(
        select(EmployeeMovementSubmission.employee_id, func.count())
        .where(EmployeeMovementSubmission.departure_at >= ws, EmployeeMovementSubmission.departure_at < we,
               EmployeeMovementSubmission.status != SubmissionStatus.CANCELLED)
        .group_by(EmployeeMovementSubmission.employee_id)
    ).all()
    alerts = db.execute(
        select(Alert.employee_id, func.count())
        .where(Alert.triggered_at >= ws, Alert.triggered_at < we, Alert.employee_id.is_not(None))
        .group_by(Alert.employee_id)
    ).all()
    sub_count = dict(subs)
    alert_count = dict(alerts)

    agg: dict[uuid.UUID, dict] = defaultdict(lambda: defaultdict(float))
    first_entry: dict[uuid.UUID, datetime] = {}
    last_exit: dict[uuid.UUID, datetime] = {}
    for ev in events:
        a = agg[ev.employee_id]
        if ev.event_type == EventType.ENTRY_DETECTED:
            a["entries"] += 1
            first_entry.setdefault(ev.employee_id, ev.occurred_at)
        else:
            a["exits"] += 1
            last_exit[ev.employee_id] = ev.occurred_at
    for s in outside:
        a = agg[s.employee_id]
        secs = _counted_seconds(s, ws, we, now)
        if s.status in COUNTED and not _is_departure(s) and s.started_at and ws <= s.started_at < we:
            a["outside_sessions"] += 1
        a["outside_seconds"] += secs
        a["longest_outside"] = max(a["longest_outside"], secs)
        if s.status == SessionStatus.INCOMPLETE:
            a["incomplete"] += 1
    for s in zones:
        if zone_types.get(s.zone_id) == ZoneType.BREAK_AREA:
            agg[s.employee_id]["break_seconds"] += _counted_seconds(s, ws, we, now)

    rows = []
    for e in employees:
        a = agg[e.id]
        rows.append({
            "employee_code": e.employee_code,
            "full_name": e.full_name,
            "department": e.department.name if e.department else None,
            "entries": int(a["entries"]),
            "exits": int(a["exits"]),
            "first_entry": first_entry.get(e.id),
            "last_exit": last_exit.get(e.id),
            "outside_sessions": int(a["outside_sessions"]),
            "outside_minutes": _mins(a["outside_seconds"]),
            "longest_outside_minutes": _mins(a["longest_outside"]),
            "break_minutes": _mins(a["break_seconds"]),
            "incomplete_records": int(a["incomplete"]),
            "submissions": int(sub_count.get(e.id, 0)),
            "alerts": int(alert_count.get(e.id, 0)),
        })
    return ReportData(
        key="movement",
        title=f"{period_name.title()} Employee Movement Report",
        period=_label(start, end),
        columns=[("employee_code", "Employee ID"), ("full_name", "Name"), ("department", "Department"),
                 ("entries", "Entries"), ("exits", "Exits"), ("first_entry", "First Entry"),
                 ("last_exit", "Last Exit"), ("outside_sessions", "Outside Sessions"),
                 ("outside_minutes", "Outside (min)"), ("longest_outside_minutes", "Longest Outside (min)"),
                 ("break_minutes", "Break Area (min)"), ("incomplete_records", "Incomplete Records"),
                 ("submissions", "Submissions"), ("alerts", "Alerts")],
        rows=rows,
        summary={
            "employees": len(rows),
            "total_entries": sum(r["entries"] for r in rows),
            "total_exits": sum(r["exits"] for r in rows),
            "total_outside_minutes": round(sum(r["outside_minutes"] for r in rows), 1),
            "total_break_minutes": round(sum(r["break_minutes"] for r in rows), 1),
            "incomplete_records": sum(r["incomplete_records"] for r in rows),
        },
        generated_at=now,
        notes=[DISCLAIMER],
    )


def entry_exit_history(db: Session, start: date, end: date, employee_id=None, department_id=None,
                       include_unverified: bool = False) -> ReportData:
    ws, we = range_bounds(start, end)
    ids = [e.id for e in _employees(db, department_id, employee_id, include_inactive=True)] \
        if (employee_id or department_id) else None
    rows = []
    for ev in _boundary_events(db, ws, we, ids, include_unverified):
        emp = ev.employee or (db.get(Employee, ev.reported_employee_id) if ev.reported_employee_id else None)
        rows.append({
            "occurred_at": ev.occurred_at,
            "event_type": "ENTRY" if ev.event_type == EventType.ENTRY_DETECTED else "EXIT",
            "employee_code": emp.employee_code if emp else None,
            "full_name": emp.full_name if emp else None,
            "camera": ev.camera.name,
            "zone": ev.zone.name if ev.zone else None,
            "confidence": round(ev.identity_confidence or ev.confidence, 3),
            "review_status": str(ev.review_status),
        })
    return ReportData(
        key="entry_exit",
        title="Entry / Exit History",
        period=_label(start, end),
        columns=[("occurred_at", "Time"), ("event_type", "Type"), ("employee_code", "Employee ID"),
                 ("full_name", "Name"), ("camera", "Camera"), ("zone", "Zone"),
                 ("confidence", "Confidence"), ("review_status", "Review Status")],
        rows=rows,
        summary={"entries": sum(r["event_type"] == "ENTRY" for r in rows),
                 "exits": sum(r["event_type"] == "EXIT" for r in rows)},
        generated_at=utcnow(),
        notes=[DISCLAIMER] + (["Includes unverified (pending review) detections."] if include_unverified else []),
    )


def outside_duration_summary(db: Session, start: date, end: date, department_id=None,
                             employee_id=None) -> ReportData:
    ws, we = range_bounds(start, end)
    now = utcnow()
    employees = {e.id: e for e in _employees(db, department_id, employee_id)}
    per: dict[tuple[date, uuid.UUID], dict] = defaultdict(lambda: defaultdict(float))
    for s in _sessions(db, ws, we, SessionType.OUTSIDE, list(employees)):
        anchor = s.started_at or s.ended_at
        key = (local_date_of(anchor), s.employee_id)
        a = per[key]
        if _is_departure(s):
            a["overnight"] += 1
        elif s.status in COUNTED:
            secs = _counted_seconds(s, ws, we, now)
            a["sessions"] += 1
            a["seconds"] += secs
            a["longest"] = max(a["longest"], secs)
            if s.status == SessionStatus.OPEN:
                a["open"] += 1
        elif s.status == SessionStatus.INCOMPLETE:
            a["incomplete"] += 1
    rows = []
    for (day, emp_id), a in sorted(per.items(), key=lambda kv: (kv[0][0], employees[kv[0][1]].employee_code)):
        if not (start <= day <= end):
            continue
        e = employees[emp_id]
        n = int(a["sessions"])
        rows.append({
            "date": day,
            "employee_code": e.employee_code,
            "full_name": e.full_name,
            "sessions": n,
            "total_minutes": _mins(a["seconds"]),
            "average_minutes": _mins(a["seconds"] / n) if n else 0.0,
            "longest_minutes": _mins(a["longest"]),
            "still_outside": int(a["open"]),
            "incomplete_records": int(a["incomplete"]),
            "end_of_day_departures": int(a["overnight"]),
        })
    return ReportData(
        key="outside_duration",
        title="Outside Duration Summary",
        period=_label(start, end),
        columns=[("date", "Date"), ("employee_code", "Employee ID"), ("full_name", "Name"),
                 ("sessions", "Sessions"), ("total_minutes", "Total (min)"),
                 ("average_minutes", "Average (min)"), ("longest_minutes", "Longest (min)"),
                 ("still_outside", "Still Outside"), ("incomplete_records", "Incomplete"),
                 ("end_of_day_departures", "End-of-day Departures")],
        rows=rows,
        summary={"rows": len(rows), "total_outside_minutes": round(sum(r["total_minutes"] for r in rows), 1)},
        generated_at=now,
        notes=[DISCLAIMER, "End-of-day departures (exit and next entry on different days) are excluded "
                           "from totals. Incomplete records lack an entry or exit detection."],
    )


def zone_duration_report(db: Session, start: date, end: date, department_id=None, employee_id=None,
                         zone_id=None) -> ReportData:
    ws, we = range_bounds(start, end)
    now = utcnow()
    employees = {e.id: e for e in _employees(db, department_id, employee_id)}
    zones = {z.id: z for z in db.scalars(select(Zone))}
    per: dict[tuple[uuid.UUID, uuid.UUID], dict] = defaultdict(lambda: defaultdict(float))
    for s in _sessions(db, ws, we, SessionType.ZONE, list(employees)):
        if zone_id and s.zone_id != zone_id:
            continue
        a = per[(s.employee_id, s.zone_id)]
        if s.status in COUNTED:
            a["visits"] += 1
            a["seconds"] += _counted_seconds(s, ws, we, now)
        else:
            a["incomplete"] += 1
    rows = []
    for (emp_id, z_id), a in sorted(per.items(), key=lambda kv: (employees[kv[0][0]].employee_code,
                                                                  zones[kv[0][1]].name if kv[0][1] in zones else "")):
        e, z = employees[emp_id], zones.get(z_id)
        rows.append({
            "employee_code": e.employee_code,
            "full_name": e.full_name,
            "zone": z.name if z else None,
            "zone_type": str(z.zone_type) if z else None,
            "visits": int(a["visits"]),
            "total_minutes": _mins(a["seconds"]),
            "average_minutes": _mins(a["seconds"] / a["visits"]) if a["visits"] else 0.0,
            "incomplete_records": int(a["incomplete"]),
        })
    return ReportData(
        key="zone_duration",
        title="Zone Duration Report",
        period=_label(start, end),
        columns=[("employee_code", "Employee ID"), ("full_name", "Name"), ("zone", "Zone"),
                 ("zone_type", "Zone Type"), ("visits", "Visits"), ("total_minutes", "Total (min)"),
                 ("average_minutes", "Average (min)"), ("incomplete_records", "Incomplete")],
        rows=rows,
        summary={"rows": len(rows), "total_minutes": round(sum(r["total_minutes"] for r in rows), 1)},
        generated_at=now,
        notes=[DISCLAIMER, "Zone time only covers areas with camera coverage."],
    )


def break_movement_report(db: Session, start: date, end: date, department_id=None,
                          employee_id=None) -> ReportData:
    ws, we = range_bounds(start, end)
    now = utcnow()
    th = settings_svc.load(db)
    employees = {e.id: e for e in _employees(db, department_id, employee_id)}
    zones = {z.id: z for z in db.scalars(select(Zone).where(Zone.zone_type == ZoneType.BREAK_AREA))}
    rows = []
    for s in _sessions(db, ws, we, SessionType.ZONE, list(employees)):
        if s.zone_id not in zones:
            continue
        z, e = zones[s.zone_id], employees[s.employee_id]
        limit = z.max_dwell_minutes or th.break_max_minutes
        minutes = _mins(_counted_seconds(s, ws, we, now)) if s.status in COUNTED else None
        rows.append({
            "employee_code": e.employee_code, "full_name": e.full_name, "zone": z.name,
            "started_at": s.started_at, "ended_at": s.ended_at, "minutes": minutes,
            "limit_minutes": limit, "over_limit": bool(minutes is not None and minutes > limit),
            "status": str(s.status), "source": "BREAK_AREA",
        })
    # Personal breaks declared through submissions (outside the premises).
    subs = db.scalars(
        select(EmployeeMovementSubmission).where(
            EmployeeMovementSubmission.category == "PERSONAL_BREAK",
            EmployeeMovementSubmission.departure_at >= ws,
            EmployeeMovementSubmission.departure_at < we,
            EmployeeMovementSubmission.employee_id.in_(list(employees)),
            EmployeeMovementSubmission.status != SubmissionStatus.CANCELLED,
        )
    ).unique()
    for sub in subs:
        e = employees[sub.employee_id]
        planned = _mins((sub.expected_return_at - sub.departure_at).total_seconds())
        actual = None
        if sub.actual_departure_at and sub.actual_return_at:
            actual = _mins((sub.actual_return_at - sub.actual_departure_at).total_seconds())
        rows.append({
            "employee_code": e.employee_code, "full_name": e.full_name, "zone": "Outside (submitted)",
            "started_at": sub.actual_departure_at or sub.departure_at,
            "ended_at": sub.actual_return_at, "minutes": actual, "limit_minutes": planned,
            "over_limit": str(sub.match_status) == "LATE_RETURN",
            "status": str(sub.match_status), "source": "SUBMISSION",
        })
    rows.sort(key=lambda r: (r["started_at"] or ws))
    return ReportData(
        key="break_movement",
        title="Break Movement Report",
        period=_label(start, end),
        columns=[("started_at", "Start"), ("ended_at", "End"), ("employee_code", "Employee ID"),
                 ("full_name", "Name"), ("zone", "Area"), ("minutes", "Duration (min)"),
                 ("limit_minutes", "Limit / Planned (min)"), ("over_limit", "Over Limit"),
                 ("status", "Status"), ("source", "Source")],
        rows=rows,
        summary={"breaks": len(rows), "over_limit": sum(1 for r in rows if r["over_limit"])},
        generated_at=now,
        notes=[DISCLAIMER],
    )


def camera_activity_report(db: Session, start: date, end: date) -> ReportData:
    ws, we = range_bounds(start, end)
    counts = db.execute(
        select(DetectionEvent.camera_id, DetectionEvent.event_type, func.count())
        .where(DetectionEvent.occurred_at >= ws, DetectionEvent.occurred_at < we)
        .group_by(DetectionEvent.camera_id, DetectionEvent.event_type)
    ).all()
    pending = dict(db.execute(
        select(DetectionEvent.camera_id, func.count())
        .where(DetectionEvent.occurred_at >= ws, DetectionEvent.occurred_at < we,
               DetectionEvent.review_status == ReviewStatus.PENDING_REVIEW)
        .group_by(DetectionEvent.camera_id)
    ).all())
    disconnects = dict(db.execute(
        select(Alert.camera_id, func.count())
        .where(Alert.alert_type == AlertType.CAMERA_DISCONNECTED, Alert.triggered_at >= ws,
               Alert.triggered_at < we)
        .group_by(Alert.camera_id)
    ).all())
    per: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for cam_id, etype, n in counts:
        per[cam_id][str(etype)] += n
        per[cam_id]["total"] += n
    rows = []
    for cam in db.scalars(select(Camera).order_by(Camera.name)).unique():
        c = per[cam.id]
        rows.append({
            "camera": cam.name,
            "type": str(cam.camera_type),
            "zone": cam.zone.name if cam.zone else None,
            "enabled": cam.is_enabled,
            "status": str(cam.connection_status),
            "last_heartbeat": cam.last_heartbeat_at,
            "total_events": c["total"],
            "entries": c[EventType.ENTRY_DETECTED.value],
            "exits": c[EventType.EXIT_DETECTED.value],
            "recognitions": c[EventType.FACE_RECOGNIZED.value],
            "unknown_persons": c[EventType.UNKNOWN_PERSON.value],
            "pending_review": int(pending.get(cam.id, 0)),
            "disconnections": int(disconnects.get(cam.id, 0)),
        })
    return ReportData(
        key="camera_activity",
        title="Camera Activity Report",
        period=_label(start, end),
        columns=[("camera", "Camera"), ("type", "Type"), ("zone", "Zone"), ("enabled", "Enabled"),
                 ("status", "Status"), ("last_heartbeat", "Last Heartbeat"), ("total_events", "Events"),
                 ("entries", "Entries"), ("exits", "Exits"), ("recognitions", "Recognitions"),
                 ("unknown_persons", "Unknown"), ("pending_review", "Pending Review"),
                 ("disconnections", "Disconnections")],
        rows=rows,
        summary={"cameras": len(rows), "total_events": sum(r["total_events"] for r in rows),
                 "disconnections": sum(r["disconnections"] for r in rows)},
        generated_at=utcnow(),
    )


def unknown_detection_report(db: Session, start: date, end: date, camera_id=None,
                             include_pending: bool = True) -> ReportData:
    ws, we = range_bounds(start, end)
    cond = DetectionEvent.event_type == EventType.UNKNOWN_PERSON
    if include_pending:
        cond = cond | (DetectionEvent.review_status == ReviewStatus.PENDING_REVIEW)
    stmt = select(DetectionEvent).where(cond, DetectionEvent.occurred_at >= ws, DetectionEvent.occurred_at < we)
    if camera_id:
        stmt = stmt.where(DetectionEvent.camera_id == camera_id)
    rows = [
        {
            "occurred_at": ev.occurred_at,
            "event_type": str(ev.event_type),
            "camera": ev.camera.name,
            "zone": ev.zone.name if ev.zone else None,
            "confidence": round(ev.confidence, 3),
            "tracking_id": ev.tracking_id,
            "review_status": str(ev.review_status),
            "reason": (ev.event_metadata or {}).get("review_reason"),
            "has_evidence": bool(ev.evidence_ref),
        }
        for ev in db.scalars(stmt.order_by(DetectionEvent.occurred_at)).unique()
    ]
    return ReportData(
        key="unknown_detections",
        title="Unknown & Unverified Detection Report",
        period=_label(start, end),
        columns=[("occurred_at", "Time"), ("event_type", "Event"), ("camera", "Camera"), ("zone", "Zone"),
                 ("confidence", "Confidence"), ("tracking_id", "Track (camera-local)"),
                 ("review_status", "Review Status"), ("reason", "Reason"), ("has_evidence", "Evidence")],
        rows=rows,
        summary={"unknown_person_events": sum(r["event_type"] == "UNKNOWN_PERSON" for r in rows),
                 "pending_review": sum(r["review_status"] == "PENDING_REVIEW" for r in rows)},
        generated_at=utcnow(),
    )
