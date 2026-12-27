"""日ごとの広告費を、期間と予算の単位ごとにまとめる。DBや画面に依存しない純粋な関数。"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable

from app.period import DateRange


@dataclass(frozen=True)
class SpendSummary:
    """1つの単位の、期間内の広告費。"""

    total: int
    missing: tuple[DateRange, ...]  # 記録がない日。続いた日は1つにまとめ、古い順


def missing_ranges(period: DateRange, days: Iterable[date]) -> tuple[DateRange, ...]:
    """期間のうち、days にない日をまとめて返す。"""
    gaps = []
    expected = period.start.toordinal()  # 次に記録があるはずの日
    for day in sorted(d.toordinal() for d in days if period.start <= d <= period.end):
        if day > expected:
            gaps.append((expected, day - 1))
        expected = day + 1
    if expected <= period.end.toordinal():
        gaps.append((expected, period.end.toordinal()))
    return tuple(DateRange(date.fromordinal(a), date.fromordinal(b)) for a, b in gaps)


def summarize(records: Iterable[tuple[str, date, int]], period: DateRange) -> dict[str, SpendSummary]:
    """records は (単位のkey, 日付, 金額)。期間内に1日も記録がない単位は、結果に入れない。"""
    amounts: dict[str, dict[date, int]] = defaultdict(dict)
    for key, day, amount in records:
        if period.start <= day <= period.end:
            amounts[key][day] = amount
    return {key: SpendSummary(sum(a.values()), missing_ranges(period, a)) for key, a in amounts.items()}