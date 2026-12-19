"""Runtime-configurable thresholds stored in `system_settings`.

Every key has a default, a type and bounds, so administrators can tune alert rules
and retention without code changes and without being able to store invalid values.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ValidationFailed
from app.models import SystemSetting
from app.services import audit_service
from app.services.context import RequestContext
from app.utils.time import utcnow


@dataclass(frozen=True)
class SettingSpec:
    default: Any
    type: type
    description: str
    min: float | None = None
    max: float | None = None


SETTING_SPECS: dict[str, SettingSpec] = {
    # --- Identity / event processing ---
    "face_match_min_confidence": SettingSpec(
        0.80, float, "Minimum identity confidence to auto-attribute a detection to an employee. "
        "Below this the event stays PENDING_REVIEW and no employee is assigned.", 0.5, 1.0),
    "event_dedupe_seconds": SettingSpec(
        30, int, "Repeated entry/exit events for the same employee within this window are ignored "
        "for movement processing.", 0, 3600),
    # --- Alerts ---
    "prolonged_outside_minutes": SettingSpec(
        60, int, "Raise an indicator when an employee has been outside longer than this.", 1, 24 * 60),
    "frequent_exit_count": SettingSpec(
        5, int, "Raise an indicator when an employee exits this many times in one day.", 2, 100),
    "break_max_minutes": SettingSpec(
        30, int, "Default maximum break-area dwell time before a possible late return indicator.", 1, 24 * 60),
    "designated_zone_absence_minutes": SettingSpec(
        90, int, "Raise an indicator when an employee inside the premises has not been seen in their "
        "designated zone for this long.", 5, 24 * 60),
    "camera_offline_after_seconds": SettingSpec(
        180, int, "Mark a camera OFFLINE when no heartbeat has been received for this long.", 30, 86400),
    "unknown_person_min_confidence": SettingSpec(
        0.6, float, "Minimum detection confidence for an unknown-person alert.", 0.0, 1.0),
    "phone_activity_alerts_enabled": SettingSpec(
        False, bool, "Create low-severity review indicators for possible phone activity."),
    "phone_activity_min_confidence": SettingSpec(
        0.85, float, "Minimum confidence for possible phone-activity indicators.", 0.0, 1.0),
    "submission_match_tolerance_minutes": SettingSpec(
        15, int, "Tolerance used when comparing submitted departure/return times to CCTV events.", 0, 240),
    # --- Data retention ---
    "retention_detection_events_days": SettingSpec(
        180, int, "Delete detection events (and evidence references) older than this.", 7, 3650),
    "retention_evidence_days": SettingSpec(
        30, int, "Delete evidence files older than this.", 1, 3650),
    "retention_audit_logs_days": SettingSpec(
        730, int, "Delete audit logs older than this.", 30, 3650),
    "retention_resolved_alerts_days": SettingSpec(
        365, int, "Delete resolved/dismissed alerts older than this.", 7, 3650),
}


def _coerce(key: str, value: Any) -> Any:
    spec = SETTING_SPECS.get(key)
    if spec is None:
        raise ValidationFailed(f"Unknown setting '{key}'")
    try:
        if spec.type is bool:
            if not isinstance(value, bool):
                raise TypeError
            coerced: Any = value
        elif spec.type is int:
            if isinstance(value, bool) or not float(value).is_integer():
                raise TypeError
            coerced = int(value)
        else:
            if isinstance(value, bool):
                raise TypeError
            coerced = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationFailed(f"Setting '{key}' must be of type {spec.type.__name__}") from exc
    if spec.min is not None and coerced < spec.min:
        raise ValidationFailed(f"Setting '{key}' must be >= {spec.min}")
    if spec.max is not None and coerced > spec.max:
        raise ValidationFailed(f"Setting '{key}' must be <= {spec.max}")
    return coerced


class Thresholds:
    """Resolved settings snapshot (DB overrides over defaults)."""

    def __init__(self, values: dict[str, Any]):
        self._values = values

    def __getattr__(self, item: str) -> Any:
        try:
            return self._values[item]
        except KeyError as exc:
            raise AttributeError(item) from exc

    def as_dict(self) -> dict[str, Any]:
        return dict(self._values)


def load(db: Session) -> Thresholds:
    values = {k: s.default for k, s in SETTING_SPECS.items()}
    for row in db.scalars(select(SystemSetting)):
        if row.key in SETTING_SPECS:
            try:
                values[row.key] = _coerce(row.key, row.value)
            except ValidationFailed:
                pass  # ignore corrupt values, keep default
    return Thresholds(values)


def list_settings(db: Session) -> list[dict[str, Any]]:
    rows = {r.key: r for r in db.scalars(select(SystemSetting))}
    current = load(db).as_dict()
    return [
        {
            "key": key,
            "value": current[key],
            "description": spec.description,
            "updated_at": rows[key].updated_at if key in rows else None,
        }
        for key, spec in SETTING_SPECS.items()
    ]


def update_settings(db: Session, ctx: RequestContext, values: dict[str, Any]) -> list[dict[str, Any]]:
    coerced = {k: _coerce(k, v) for k, v in values.items()}
    before = load(db).as_dict()
    for key, value in coerced.items():
        row = db.get(SystemSetting, key)
        if row is None:
            db.add(SystemSetting(key=key, value=value, description=SETTING_SPECS[key].description,
                                 updated_by_id=ctx.user_id))
        else:
            row.value = value
            row.updated_by_id = ctx.user_id
            row.updated_at = utcnow()
    audit_service.record(
        db, ctx, "settings.update", "system_settings", None,
        {"changes": {k: {"from": before.get(k), "to": v} for k, v in coerced.items()}},
    )
    db.commit()
    return list_settings(db)
