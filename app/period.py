"""集計する期間。DBや画面に依存しない。

日付は日本時間で、開始日と終了日の両方を含む。
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
DEFAULT_PERIOD_DAYS = 30


class PeriodError(Exception):
    """期間の指定が正しくない理由を、利用者に見せる文で持つ。"""


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def contains(self, at: datetime) -> bool:
        """at（タイムゾーン付きの日時）が、日本時間で期間内の日かどうか。"""
        return self.start <= at.astimezone(JST).date() <= self.end


def today_jst() -> date:
    return datetime.now(JST).date()


def _parse_day(label: str, text: str) -> date:
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise PeriodError(f"{label}「{text}」が正しい日付ではありません（例：2026-11-01）") from None


def parse_period(start: str, end: str, today: date) -> DateRange:
    """URLの start と end から期間を作る。どちらも空なら、昨日までの30日間にする。"""
    start, end = start.strip(), end.strip()
    if not start and not end:
        yesterday = today - timedelta(days=1)
        return DateRange(yesterday - timedelta(days=DEFAULT_PERIOD_DAYS - 1), yesterday)
    if not start or not end:
        raise PeriodError("開始日と終了日の両方を指定してください。")

    period = DateRange(_parse_day("開始日", start), _parse_day("終了日", end))
    if period.start > period.end:
        raise PeriodError("開始日が終了日より後になっています。")
    return period