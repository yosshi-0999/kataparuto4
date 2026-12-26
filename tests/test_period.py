"""集計する期間の決まりを確かめる。"""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.period import JST, PeriodError, parse_period

TODAY = date(2026, 12, 1)


def test_default_is_30_days_until_yesterday():
    period = parse_period("", "", TODAY)
    assert (period.start, period.end, period.days) == (date(2026, 11, 1), date(2026, 11, 30), 30)


def test_start_and_end_days_are_included_in_japan_time():
    period = parse_period("2026-11-01", "2026-11-30", TODAY)
    first = datetime(2026, 11, 1, 0, 0, tzinfo=JST)
    last = datetime(2026, 11, 30, 23, 59, 59, tzinfo=JST)
    assert period.contains(first) and period.contains(last)
    assert not period.contains(first - timedelta(seconds=1))
    assert not period.contains(last + timedelta(seconds=1))
    # DBの日時はUTC。UTCの10/31 15:00は、日本時間の11/1 0:00
    assert period.contains(datetime(2026, 10, 31, 15, 0, tzinfo=timezone.utc))


def test_one_day_period():
    assert parse_period("2026-11-01", "2026-11-01", TODAY).days == 1


@pytest.mark.parametrize(
    "start, end, message",
    [
        ("2026-11-02", "2026-11-01", "開始日が終了日より後"),
        ("2026-11-31", "2026-12-01", "開始日「2026-11-31」"),
        ("2026-11-01", "abc", "終了日「abc」"),
        ("2026-11-01", "", "両方を指定"),
        ("", "2026-11-01", "両方を指定"),
    ],
)
def test_wrong_period_tells_the_reason(start, end, message):
    with pytest.raises(PeriodError, match=message):
        parse_period(start, end, TODAY)