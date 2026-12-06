from datetime import UTC, date, datetime

import pytest

from fi_job_contract import BusinessCalendar, us_bond_early_closes, us_bond_holidays


def test_us_bond_holidays_include_good_friday_columbus_and_veterans() -> None:
    holidays_2026 = us_bond_holidays(2026)
    assert date(2026, 1, 1) in holidays_2026  # New Year's Day
    assert date(2026, 4, 3) not in holidays_2026  # Good Friday 2026 is NFP day: 12:00 PM early close, not a closure
    assert date(2026, 7, 3) in holidays_2026  # July 4 2026 (Sat) observed Friday July 3
    assert date(2026, 10, 12) in holidays_2026  # Columbus Day
    assert date(2026, 11, 11) in holidays_2026  # Veterans Day
    assert date(2026, 12, 25) in holidays_2026  # Christmas


def test_business_date_avoids_utc_drift_and_skips_holidays() -> None:
    cal = BusinessCalendar(timezone="America/New_York")
    # 19:30 ET on Dec 4, 2026 (Friday) is 00:30 UTC on Dec 5 (Saturday).
    instant = datetime(2026, 12, 5, 0, 30, tzinfo=UTC)
    assert cal.business_date_for(instant) == date(2026, 12, 4)
    assert cal.business_date_for(instant, offset_days=1) == date(2026, 12, 3)

    # Sunday morning maps back to Friday.
    sunday = datetime(2026, 12, 6, 11, 0, tzinfo=UTC)
    assert cal.business_date_for(sunday) == date(2026, 12, 4)

    # Monday after July 3 observed holiday -> previous business day is Thursday July 2.
    assert cal.previous_business_day(date(2026, 7, 6)) == date(2026, 7, 2)


def test_business_date_rejects_naive_datetime() -> None:
    cal = BusinessCalendar()
    with pytest.raises(ValueError, match="timezone-aware"):
        cal.business_date_for(datetime(2026, 12, 4, 12, 0))  # noqa: DTZ001 -- testing naive rejection


@pytest.mark.parametrize(
    ("good_friday", "is_business_day", "is_early_close"),
    [
        (date(2023, 4, 7), True, True),  # first Friday of April: NFP release, 12:00 PM ET early close
        (date(2024, 3, 29), False, False),
        (date(2025, 4, 18), False, False),
        (date(2026, 4, 3), True, True),  # first Friday of April: NFP release, 12:00 PM ET early close
    ],
)
def test_good_friday_follows_sifma_nfp_rule(good_friday: date, *, is_business_day: bool, is_early_close: bool) -> None:
    cal = BusinessCalendar()
    assert cal.is_business_day(good_friday) is is_business_day
    assert (good_friday in us_bond_holidays(good_friday.year)) is not is_business_day
    assert (good_friday in us_bond_early_closes(good_friday.year)) is is_early_close


def test_calendar_overrides_apply_to_good_friday() -> None:
    closed_2026 = BusinessCalendar(extra_holidays=frozenset({date(2026, 4, 3)}))
    assert closed_2026.is_business_day(date(2026, 4, 3)) is False
    assert closed_2026.previous_business_day(date(2026, 4, 6)) == date(2026, 4, 2)

    open_2025 = BusinessCalendar(excluded_holidays=frozenset({date(2025, 4, 18)}))
    assert open_2025.is_business_day(date(2025, 4, 18)) is True
    assert BusinessCalendar().previous_business_day(date(2025, 4, 21)) == date(2025, 4, 17)
