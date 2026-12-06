"""Pure US fixed-income (SIFMA) business-day calendar for computing explicit `--as-of YYYY-MM-DD` partition dates."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from zoneinfo import ZoneInfo

_SATURDAY = 5
_SUNDAY = 6
_MONDAY = 0
_THURSDAY = 3
_JUNE_TEENTH_START = 2022
_APRIL = 4
_FIRST_WEEK_LAST_DAY = 7


def _observed(day: date) -> date:
    if day.weekday() == _SATURDAY:
        return day - timedelta(days=1)
    if day.weekday() == _SUNDAY:
        return day + timedelta(days=1)
    return day


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)  # noqa: PLR2004 -- month 12 is December
    last = next_month - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian algorithm (Meeus/Jones/Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month, day = divmod(h + ell - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _good_friday(year: int) -> date:
    return _easter_sunday(year) - timedelta(days=2)


def _good_friday_is_nfp_day(good_friday: date) -> bool:
    """True when Good Friday is the first Friday of April, the usual BLS Employment Situation (NFP) release day."""
    return good_friday.month == _APRIL and good_friday.day <= _FIRST_WEEK_LAST_DAY


@cache
def us_bond_early_closes(year: int) -> frozenset[date]:
    """Good Friday when SIFMA recommends a 12:00 PM ET early close instead of a full closure.

    SIFMA keeps the bond market open until noon when Good Friday coincides with the BLS Employment Situation release,
    which this calendar takes to be the first Friday of April (2023-04-07, 2026-04-03). Those days are business days.
    SIFMA's other routine early closes (such as the day after Thanksgiving) are not modelled because they do not change
    which date a partition belongs to. If BLS moves a release, correct the calendar with `BusinessCalendar` overrides.
    """
    good_friday = _good_friday(year)
    return frozenset({good_friday}) if _good_friday_is_nfp_day(good_friday) else frozenset()


@cache
def us_bond_holidays(year: int) -> frozenset[date]:
    """US SIFMA full bond-market closures for `year`.

    Good Friday is a full closure unless it is the first Friday of April; see `us_bond_early_closes`.
    """
    days: set[date] = {
        _observed(date(year, 1, 1)),  # New Year's Day
        _nth_weekday(year, 1, _MONDAY, 3),  # MLK Day
        _nth_weekday(year, 2, _MONDAY, 3),  # Presidents' Day
        _last_weekday(year, 5, _MONDAY),  # Memorial Day
        _observed(date(year, 7, 4)),  # Independence Day
        _nth_weekday(year, 9, _MONDAY, 1),  # Labor Day
        _nth_weekday(year, 10, _MONDAY, 2),  # Columbus Day (bond market closed)
        _observed(date(year, 11, 11)),  # Veterans Day (bond market closed)
        _nth_weekday(year, 11, _THURSDAY, 4),  # Thanksgiving Day
        _observed(date(year, 12, 25)),  # Christmas Day
    }
    good_friday = _good_friday(year)
    if not _good_friday_is_nfp_day(good_friday):
        days.add(good_friday)
    if year >= _JUNE_TEENTH_START:
        days.add(_observed(date(year, 6, 19)))  # Juneteenth
    # Next year's New Year's Day falls on Dec 31 of `year` when Jan 1 is a Saturday.
    next_nyd = _observed(date(year + 1, 1, 1))
    if next_nyd.year == year:
        days.add(next_nyd)
    return frozenset(days)


@dataclass(frozen=True)
class BusinessCalendar:
    """US bond-market business-day calendar with optional firm overrides (e.g. ad-hoc closures)."""

    timezone: str = "America/New_York"
    extra_holidays: frozenset[date] = field(default_factory=frozenset)
    excluded_holidays: frozenset[date] = field(default_factory=frozenset)

    def is_business_day(self, day: date) -> bool:
        if day.weekday() >= _SATURDAY:
            return False
        if day in self.extra_holidays:
            return False
        if day in self.excluded_holidays:
            return True
        return day not in us_bond_holidays(day.year)

    def previous_business_day(self, day: date, *, steps: int = 1) -> date:
        if steps < 0:
            msg = "steps must be >= 0"
            raise ValueError(msg)
        current = day
        remaining = steps
        while remaining > 0:
            current -= timedelta(days=1)
            if self.is_business_day(current):
                remaining -= 1
        return current

    def business_date_for(self, instant: datetime, *, offset_days: int = 0) -> date:
        """Convert a timezone-aware `instant` to the business date in `self.timezone`, shifted back by `offset_days`."""
        if instant.tzinfo is None:
            msg = "instant must be timezone-aware"
            raise ValueError(msg)
        local_day = instant.astimezone(ZoneInfo(self.timezone)).date()
        if not self.is_business_day(local_day):
            local_day = self.previous_business_day(local_day, steps=1)
        if offset_days == 0:
            return local_day
        return self.previous_business_day(local_day, steps=offset_days)
