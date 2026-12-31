"""松竹梅の予算配分の提案。DBや画面に依存しない純粋な関数。予算の単位（units.py）ごとに計算する。

ルール
- 評価CPA = 広告費 ÷ 配った購入数（認知＋決め手）
- 平均CPAより良い単位を、梅＋20%・竹＋50%・松＋100% 増やす
- 広告費の記録が1日でも欠けた単位は「判定不可」とし、予算を動かさない
- 「最後の広告だけ」で数えたCPAでも同じように判定し、2つの判定が逆になる単位に目印を付ける
- 予算は1日あたりの円。広告費と購入数は期間の合計
- 増やす分は、平均より悪い単位から、評価CPAが悪い順に削る。各単位は今の予算の50%を下限にする
- 削れる額が足りないときは、増加率を下げる。総予算は変えない

仮のルール（メンターに確認するまで）
- 配った購入数が3件未満の単位は「判定不可」とし、予算を動かさない
- 平均CPAは、判定できた単位だけで計算する（予算を動かせる単位どうしを比べるため）
- 一度も適用していない単位の「今の予算」は、「広告費 ÷ 記録がある日数」とみなす（1円未満は切り捨て）
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.contract import Unit
from app.period import DateRange
from app.reasons import plan_reason
from app.unjudged import explain

PLAN_RATES = [("梅", 20), ("竹", 50), ("松", 100)]  # 控えめな順。単位は%
FLOOR_PERCENT = 50
MIN_PURCHASES = 3

UP, DOWN, KEEP, UNKNOWN = "増やす", "削る", "変えない", "判定不可"


@dataclass(frozen=True)
class UnitInput:
    unit: Unit
    spend: Optional[int]  # 計測した期間の広告費の合計（円）。1日も記録がなければ None
    purchases: float  # 配った購入数
    last_click: int = 0
    applied_budget: Optional[int] = None  # 適用済みなら、その予算（1日あたりの円）
    days: int = 1  # 期間の日数
    missing: tuple[DateRange, ...] = ()  # 広告費の記録がない日
    awareness: float = 0.0  # 配った購入数のうち、認知の分

    @property
    def daily_spend(self) -> Optional[int]:
        """記録がある日の、1日あたりの広告費。"""
        return None if self.spend is None else self.spend // (self.days - sum(m.days for m in self.missing))

    @property
    def budget(self) -> Optional[int]:
        """今の予算（1日あたり）。"""
        return self.daily_spend if self.applied_budget is None else self.applied_budget


@dataclass(frozen=True)
class Judgement:
    item: UnitInput
    verdict: str
    last_click_verdict: Optional[str] = None  # 最後だけのCPAでの判定。判定不可か、最後だけだと0件なら None
    unjudged_reason: Optional[str] = None  # 判定不可の理由（unjudged.py のコード）

    @property
    def _unjudged(self) -> tuple[Optional[str], Optional[str]]:
        if self.unjudged_reason is None:
            return None, None
        unit = self.item.unit
        missing = [(m.start, m.end) for m in self.item.missing]
        return explain(self.unjudged_reason, unit.platform, unit.name, self.item.purchases, missing)

    @property
    def unjudged_title(self) -> Optional[str]:
        """何が足りないか。"""
        return self._unjudged[0]

    @property
    def unjudged_help(self) -> Optional[str]:
        """どうすれば直るか。"""
        return self._unjudged[1]

    @property
    def inversion(self) -> Optional[str]:
        """2つの判定が逆か。undervalued は最後だけだと悪く見えるが実際は良い、overvalued はその反対。"""
        if self.verdict == UP and (not self.item.last_click or self.last_click_verdict == DOWN):
            return "undervalued"
        if self.verdict == DOWN and self.last_click_verdict == UP:
            return "overvalued"
        return None

    @property
    def _usable(self) -> bool:
        """広告費が、欠けずにそろっているか。"""
        return bool(self.item.spend) and not self.item.missing

    @property
    def cpa(self) -> Optional[float]:
        return self.item.spend / self.item.purchases if self._usable and self.item.purchases else None

    @property
    def last_click_cpa(self) -> Optional[float]:
        return self.item.spend / self.item.last_click if self._usable and self.item.last_click else None


@dataclass(frozen=True)
class PlanRow:
    item: UnitInput
    verdict: str
    new_budget: Optional[int]  # 今の予算が分からなければ None
    current: float  # 今の予算での購入数
    expected: float  # 見込みの購入数（推定）
    reason: str  # 増やす、削る、動かさない理由

    @property
    def diff(self) -> int:
        return 0 if self.new_budget is None else self.new_budget - self.item.budget


@dataclass(frozen=True)
class Plan:
    name: str
    target_percent: int
    actual_percent: float
    capped: bool  # 削れる額が足りず、増加率を下げた
    moved: int
    rows: list[PlanRow]
    same_as: Optional[str] = None  # 配分が同じになった、より控えめなプラン

    @property
    def expected_total(self) -> float:
        return sum(r.expected for r in self.rows)


@dataclass(frozen=True)
class Proposal:
    judgements: list[Judgement]
    average_cpa: Optional[float]
    plans: list[Plan]  # 控えめな順。提案できないときは空
    average_last_click_cpa: Optional[float] = None

    @property
    def total_budget(self) -> int:
        return sum(j.item.budget or 0 for j in self.judgements)

    @property
    def current_purchases(self) -> float:
        return sum(r.current for r in self.plans[0].rows) if self.plans else 0.0

    @property
    def already_applied(self) -> bool:
        return any(j.item.applied_budget not in (None, j.item.daily_spend) for j in self.judgements)


def _unjudged_reason(a: UnitInput) -> Optional[str]:
    """判定できない理由。2つ以上当てはまるときは、上のものを使う。判定できるなら None。"""
    if a.unit.status != "ok":
        return a.unit.status
    if not a.spend or not a.budget:
        return "no_spend"
    if a.missing:
        return "missing_spend"
    if a.purchases < MIN_PURCHASES:
        return "few_purchases"
    return None


def _average(items: list[UnitInput], purchases: float) -> Optional[float]:
    return sum(a.spend for a in items) / purchases if purchases else None


def _compare(cpa: float, average: float) -> str:
    return UP if cpa < average else DOWN if cpa > average else KEEP


def judge(items: list[UnitInput]) -> tuple[list[Judgement], Optional[float], Optional[float]]:
    """単位ごとの判定と、評価CPAの平均、最後だけで数えたCPAの平均を返す。平均は、判定できた単位だけで計算する。"""
    reasons = [_unjudged_reason(a) for a in items]
    valid = [a for a, reason in zip(items, reasons) if reason is None]
    average = _average(valid, sum(a.purchases for a in valid))
    last_average = _average(valid, sum(a.last_click for a in valid))

    result = []
    for a, reason in zip(items, reasons):
        if reason:
            result.append(Judgement(a, UNKNOWN, unjudged_reason=reason))
            continue
        last = _compare(a.spend / a.last_click, last_average) if a.last_click else None
        result.append(Judgement(a, _compare(a.spend / a.purchases, average), last))
    return result, average, last_average


def _split(total: int, weights: list[int]) -> list[int]:
    """total円を重みに比例して分ける。端数は余りの大きい順に1円ずつ配り、合計を必ず合わせる。"""
    base = sum(weights)
    shares = [total * w // base for w in weights]
    order = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % base), i))
    for i in order[: total - sum(shares)]:
        shares[i] += 1
    return shares


def _make_plan(name: str, percent: int, judgements: list[Judgement], average: float) -> Plan:
    ups = [j for j in judgements if j.verdict == UP]
    downs = sorted(
        (j for j in judgements if j.verdict == DOWN), key=lambda j: (-j.cpa, j.item.unit.key)
    )
    up_budget = sum(j.item.budget for j in ups)
    wanted = up_budget * percent // 100
    cuttable = [j.item.budget * (100 - FLOOR_PERCENT) // 100 for j in downs]
    moved = min(wanted, sum(cuttable))

    limits = {j.item.unit.key: limit for j, limit in zip(downs, cuttable)}
    change: dict[str, int] = {}
    left = moved
    for j, limit in zip(downs, cuttable):
        cut = min(left, limit)
        change[j.item.unit.key] = -cut
        left -= cut
    for j, add in zip(ups, _split(moved, [j.item.budget for j in ups])):
        change[j.item.unit.key] = add

    rows = []
    for j in judgements:
        a, diff = j.item, change.get(j.item.unit.key, 0)
        new = None if a.budget is None else a.budget + diff
        # 判定不可の単位は予算を変えないので、件数も計測したまま
        known = j.verdict != UNKNOWN
        current = a.budget * a.days / j.cpa if known else a.purchases
        expected = new * a.days / j.cpa if known else a.purchases
        if known:
            limit = limits.get(a.unit.key)  # 削る単位で、削れる額の上限
            movable = moved > 0 and (diff != 0 if limit is None else limit > 0)
            reason = plan_reason(j.cpa, average, diff, a.awareness, a.last_click, diff == -(limit or 0), movable)
        else:
            reason = f"{j.unjudged_title}。{j.unjudged_help}"
        rows.append(PlanRow(a, j.verdict, new, current, expected, reason))
    return Plan(name, percent, moved / up_budget * 100, moved < wanted, moved, rows)


def propose(items: list[UnitInput]) -> Proposal:
    judgements, average, last_average = judge(items)
    verdicts = {j.verdict for j in judgements}
    plans: list[Plan] = []
    if UP in verdicts and DOWN in verdicts:
        for name, percent in PLAN_RATES:
            plan = _make_plan(name, percent, judgements, average)
            same = next((p.name for p in plans if p.rows == plan.rows), None)
            plans.append(
                Plan(plan.name, plan.target_percent, plan.actual_percent, plan.capped, plan.moved, plan.rows, same)
            )
    return Proposal(judgements, average, plans, last_average)
