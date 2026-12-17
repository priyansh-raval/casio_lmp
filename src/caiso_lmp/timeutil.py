"""Time handling. CAISO operating days are Pacific-prevailing-time days; every stored row is keyed on UTC.

CAISO labels hours "hour ending" (OPR_HR) 1..24. On the spring-forward day HE3 does not exist (23 hours);
on the fall-back day the repeated hour is labelled HE25 even though it sits between HE2 and HE3 in time.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
UTC = timezone.utc


def day_bounds_utc(day: date) -> tuple[datetime, datetime]:
    """UTC start (inclusive) and end (exclusive) of a Pacific operating day."""
    start = datetime(day.year, day.month, day.day, tzinfo=PACIFIC).astimezone(UTC)
    nxt = day + timedelta(days=1)
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=PACIFIC).astimezone(UTC)
    return start, end


def hours_in_day(day: date) -> int:
    s, e = day_bounds_utc(day)
    return int((e - s).total_seconds() // 3600)


def hour_starts_utc(day: date) -> list[datetime]:
    s, e = day_bounds_utc(day)
    n = int((e - s).total_seconds() // 3600)
    return [s + timedelta(hours=i) for i in range(n)]


def caiso_hour_label(start_utc: datetime) -> tuple[date, int]:
    """(operating date, OPR_HR as CAISO publishes it) for an hour starting at start_utc."""
    local = start_utc.astimezone(PACIFIC)
    he = local.hour + 1
    if local.fold == 1 and local.hour == 1:  # second 01:00 on the fall-back day
        he = 25
    return local.date(), he


def days_in_range(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def year_days(year: int) -> list[date]:
    return days_in_range(date(year, 1, 1), date(year, 12, 31))


def month_periods(start_year: int, end_year: int) -> list[tuple[date, date]]:
    """(first day, last day) of every calendar month in the year range (each <= 31 days)."""
    out = []
    for y in range(start_year, end_year + 1):
        for m in range(1, 13):
            first = date(y, m, 1)
            last = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
            out.append((first, last))
    return out


def oasis_dt(dt: datetime) -> str:
    """OASIS startdatetime/enddatetime format, always in GMT: YYYYMMDDTHH:MM-0000."""
    return dt.astimezone(UTC).strftime("%Y%m%dT%H:%M-0000")


def utc_hour_id(start_utc: datetime) -> int:
    """Integer row id YYYYMMDDHH of the UTC hour start (unique and sortable)."""
    u = start_utc.astimezone(UTC)
    return u.year * 1_000_000 + u.month * 10_000 + u.day * 100 + u.hour
