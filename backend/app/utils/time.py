"""Timezone helpers. All timestamps are stored in UTC; day boundaries use the configured local timezone."""

from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    return datetime.now(UTC)


@lru_cache
def local_tz() -> ZoneInfo:
    from app.core.config import settings

    return ZoneInfo(settings.TIMEZONE)


def ensure_utc(value: datetime) -> datetime:
    """Treat naive datetimes as UTC and convert aware ones to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def local_today() -> date:
    return utcnow().astimezone(local_tz()).date()


def local_date_of(value: datetime) -> date:
    return ensure_utc(value).astimezone(local_tz()).date()


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """UTC [start, end) of a local calendar day."""
    tz = local_tz()
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = start + timedelta(days=1)
    return start.astimezone(UTC), end.astimezone(UTC)


def range_bounds(start_day: date, end_day: date) -> tuple[datetime, datetime]:
    """UTC [start, end) covering local days start_day..end_day inclusive."""
    return day_bounds(start_day)[0], day_bounds(end_day)[1]


def overlap_seconds(
    start: datetime | None, end: datetime | None, window_start: datetime, window_end: datetime
) -> int:
    """Seconds of [start, end) that fall within [window_start, window_end)."""
    if start is None or end is None:
        return 0
    s = max(ensure_utc(start), window_start)
    e = min(ensure_utc(end), window_end)
    return max(0, int((e - s).total_seconds()))
