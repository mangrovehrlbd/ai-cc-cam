"""Periodic, clock-driven checks and data retention.

Run by the background loop in `main.py` (every MONITOR_INTERVAL_SECONDS) and
available on demand via the admin API.
"""

import logging
import os
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    Alert,
    AuditLog,
    DetectionEvent,
    Employee,
    EmployeeMovementSubmission,
    MovementSession,
    Zone,
)
from app.models.enums import (
    AlertSeverity,
    AlertStatus,
    AlertType,
    EmployeeStatus,
    PresenceStatus,
    SessionStatus,
    SessionType,
    SubmissionMatchStatus,
    ZoneType,
)
from app.services import alert_service, auth_service, camera_service, submission_service
from app.services import settings_service as settings_svc
from app.services.settings_service import Thresholds
from app.utils.time import day_bounds, local_today, utcnow

logger = logging.getLogger(__name__)


def check_prolonged_outside(db: Session, th: Thresholds) -> int:
    now = utcnow()
    today_start, _ = day_bounds(local_today())
    cutoff = now - timedelta(minutes=th.prolonged_outside_minutes)
    sessions = db.scalars(
        select(MovementSession).where(
            MovementSession.session_type == SessionType.OUTSIDE,
            MovementSession.status == SessionStatus.OPEN,
            MovementSession.started_at >= today_start,  # end-of-day departures are not "prolonged"
            MovementSession.started_at <= cutoff,
        )
    ).unique()
    created = 0
    for s in sessions:
        # A submission that still covers this absence explains it.
        explained = db.scalar(
            select(EmployeeMovementSubmission.id).where(
                EmployeeMovementSubmission.matched_session_id == s.id,
                EmployeeMovementSubmission.match_status == SubmissionMatchStatus.OUT_AS_PLANNED,
            )
        )
        if explained:
            continue
        minutes = int((now - s.started_at).total_seconds() // 60)
        if alert_service.raise_alert(
            db,
            alert_type=AlertType.PROLONGED_OUTSIDE,
            severity=AlertSeverity.MEDIUM,
            title="Prolonged outside duration indicator",
            message=f"Outside for {minutes} minutes (threshold {th.prolonged_outside_minutes}) "
                    "without a matching movement submission. Requires review.",
            employee_id=s.employee_id,
            movement_session_id=s.id,
            dedupe_key=f"PROLONGED_OUTSIDE:{s.start_event_id or s.id}",
            details={"outside_minutes": minutes, "since": s.started_at.isoformat()},
        ):
            created += 1
    return created


def check_zone_dwell(db: Session, th: Thresholds) -> int:
    now = utcnow()
    created = 0
    rows = db.execute(
        select(MovementSession, Zone)
        .join(Zone, Zone.id == MovementSession.zone_id)
        .where(
            MovementSession.session_type == SessionType.ZONE,
            MovementSession.status == SessionStatus.OPEN,
            MovementSession.started_at.is_not(None),
            (Zone.zone_type == ZoneType.BREAK_AREA) | (Zone.max_dwell_minutes.is_not(None)),
        )
    ).unique()
    for session, zone in rows:
        limit = zone.max_dwell_minutes or th.break_max_minutes
        minutes = int((now - session.started_at).total_seconds() // 60)
        if minutes < limit:
            continue
        is_break = zone.zone_type == ZoneType.BREAK_AREA
        if alert_service.raise_alert(
            db,
            alert_type=AlertType.POSSIBLE_LATE_BREAK_RETURN if is_break else AlertType.UNEXPECTED_MOVEMENT,
            severity=AlertSeverity.LOW,
            title=(f"Possible late break return ({zone.name})" if is_break
                   else f"Extended time in '{zone.name}'"),
            message=f"Detected in '{zone.name}' for {minutes} minutes (limit {limit}). Requires review.",
            employee_id=session.employee_id,
            zone_id=zone.id,
            movement_session_id=session.id,
            dedupe_key=f"ZONE_DWELL:{session.start_event_id or session.id}",
            details={"minutes": minutes, "limit_minutes": limit},
        ):
            created += 1
    return created


def check_designated_zone_absence(db: Session, th: Thresholds) -> int:
    now = utcnow()
    today = local_today()
    today_start, _ = day_bounds(today)
    threshold = timedelta(minutes=th.designated_zone_absence_minutes)
    created = 0
    employees = db.scalars(
        select(Employee).where(
            Employee.status == EmployeeStatus.ACTIVE,
            Employee.designated_zone_id.is_not(None),
            Employee.presence_status == PresenceStatus.INSIDE,
            Employee.presence_updated_at >= today_start,
        )
    ).unique()
    for emp in employees:
        if emp.current_zone_id == emp.designated_zone_id:
            continue
        last_in_zone = db.scalar(
            select(func.max(MovementSession.ended_at)).where(
                MovementSession.employee_id == emp.id,
                MovementSession.zone_id == emp.designated_zone_id,
                MovementSession.ended_at >= today_start,
                MovementSession.status != SessionStatus.VOID,
            )
        )
        since = max(m for m in (last_in_zone, emp.presence_updated_at) if m is not None)
        if now - since < threshold:
            continue
        minutes = int((now - since).total_seconds() // 60)
        if alert_service.raise_alert(
            db,
            alert_type=AlertType.PROLONGED_ZONE_ABSENCE,
            severity=AlertSeverity.LOW,
            title="Prolonged absence from designated zone",
            message=f"Not detected in the designated zone for {minutes} minutes while inside the "
                    "premises. Camera coverage gaps may cause this indicator. Requires review.",
            employee_id=emp.id,
            zone_id=emp.designated_zone_id,
            dedupe_key=f"ZONE_ABSENCE:{emp.id}:{today.isoformat()}:{int(since.timestamp())}",
            details={"minutes": minutes, "since": since.isoformat()},
        ):
            created += 1
    return created


def run_checks(db: Session) -> dict[str, int]:
    th = settings_svc.load(db)
    result = {
        "cameras_marked_offline": len(camera_service.check_stale_heartbeats(db, th.camera_offline_after_seconds)),
        "prolonged_outside_alerts": check_prolonged_outside(db, th),
        "zone_dwell_alerts": check_zone_dwell(db, th),
        "designated_zone_absence_alerts": check_designated_zone_absence(db, th),
    }
    db.commit()
    result["submissions_refreshed"] = submission_service.refresh_open(db, th)
    return result


# ---------------------------------------------------------------- retention


def purge_expired_data(db: Session) -> dict[str, int]:
    th = settings_svc.load(db)
    now = utcnow()
    counts: dict[str, int] = {}

    counts["detection_events"] = db.execute(
        delete(DetectionEvent).where(
            DetectionEvent.occurred_at < now - timedelta(days=th.retention_detection_events_days)
        )
    ).rowcount or 0
    counts["audit_logs"] = db.execute(
        delete(AuditLog).where(AuditLog.created_at < now - timedelta(days=th.retention_audit_logs_days))
    ).rowcount or 0
    counts["alerts"] = db.execute(
        delete(Alert).where(
            Alert.status.in_([AlertStatus.RESOLVED, AlertStatus.DISMISSED]),
            Alert.triggered_at < now - timedelta(days=th.retention_resolved_alerts_days),
        )
    ).rowcount or 0
    db.commit()
    counts["revoked_tokens"] = auth_service.purge_expired_revocations(db)

    evidence_cutoff = time.time() - th.retention_evidence_days * 86400
    removed = 0
    evidence_root = Path(settings.EVIDENCE_DIR)
    if evidence_root.is_dir():
        for root, _, files in os.walk(evidence_root):
            for name in files:
                path = Path(root) / name
                try:
                    if path.stat().st_mtime < evidence_cutoff:
                        path.unlink()
                        removed += 1
                except OSError:
                    logger.warning("Could not remove evidence file %s", path.name)
    counts["evidence_files"] = removed
    logger.info("Retention purge: %s", counts)
    return counts
