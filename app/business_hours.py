"""Business-hour arithmetic for NexiaFlow's recovery SLAs (pure; no I/O, no dependencies).

Definition (fixed, as approved):
    * Timezone: IST, a fixed UTC+05:30 offset (India observes no daylight saving time).
    * Working days: Monday–Friday.
    * Working hours: 09:00–18:00 IST (9 working hours per day).
    * Indian public holidays are NOT excluded — the application stores no holiday calendar.

Timestamps must be timezone-aware. A naive datetime is rejected rather than silently assumed
to be in some timezone.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")
WORKDAY_START = time(9, 0)
WORKDAY_END = time(18, 0)
HOURS_PER_WORKDAY = 9
DISCLOSURE = ("Business hours are calculated Monday–Friday, 09:00–18:00 IST. "
              "Indian public holidays are not excluded.")


def is_aware(moment: datetime) -> bool:
    """True if `moment` carries a usable UTC offset."""
    return moment.tzinfo is not None and moment.tzinfo.utcoffset(moment) is not None


def parse_timestamp(value: object) -> datetime | None:
    """Parse a stored ISO-8601 timestamp into an aware datetime.

    Returns None for missing, unparseable or timezone-naive values — the caller must treat
    that as "time unknown"; no timezone is ever guessed.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return moment if is_aware(moment) else None


def _working_window(day: date) -> tuple[datetime, datetime] | None:
    if day.weekday() >= 5:  # Saturday, Sunday
        return None
    return (datetime.combine(day, WORKDAY_START, IST), datetime.combine(day, WORKDAY_END, IST))


def business_hours_between(start: datetime, end: datetime) -> float:
    """Working hours (Mon–Fri, 09:00–18:00 IST) that overlap the interval [start, end).

    Returns 0.0 when `end` is at or before `start`.

    Raises:
        TypeError: If either argument is not a datetime.
        ValueError: If either datetime is timezone-naive.
    """
    for name, moment in (("start", start), ("end", end)):
        if not isinstance(moment, datetime):
            raise TypeError(f"{name} must be a datetime, got {type(moment).__name__}")
        if not is_aware(moment):
            raise ValueError(f"{name} must be timezone-aware; naive datetimes are not guessed")
    start_ist, end_ist = start.astimezone(IST), end.astimezone(IST)
    if end_ist <= start_ist:
        return 0.0
    seconds = 0.0
    day = start_ist.date()
    while day <= end_ist.date():
        window = _working_window(day)
        if window:
            overlap_start = max(start_ist, window[0])
            overlap_end = min(end_ist, window[1])
            if overlap_end > overlap_start:
                seconds += (overlap_end - overlap_start).total_seconds()
        day += timedelta(days=1)
    return seconds / 3600.0
