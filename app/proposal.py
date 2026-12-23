"""松竹梅の予算配分の提案。DBや画面に依存しない純粋な関数。

ルール
- 評価CPA = 広告費 ÷ 配った購入数（認知＋決め手）
- 平均CPAより良い広告を、梅＋20%・竹＋50%・松＋100% 増やす
- 増やす分は、平均より悪い広告から、評価CPAが悪い順に削る。各広告は今の予算の50%を下限にする
- 削れる額が足りないときは、増加率を下げる。総予算は変えない

仮のルール（メンターに確認するまで）
- 配った購入数が3件未満の広告は「判定不可」とし、予算を動かさない
- 平均CPAは、判定できた広告だけで計算する（予算を動かせる広告どうしを比べるため）
- 一度も適用していない広告の「今の予算」は、入力した広告費と同じ額とみなす
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

PLAN_RATES = [("梅", 20), ("竹", 50), ("松", 100)]  # 控えめな順。単位は%
FLOOR_PERCENT = 50
MIN_PURCHASES = 3

UP, DOWN, KEEP, UNKNOWN = "増やす", "削る", "変えない", "判定不可"


@dataclass(frozen=True)
class AdInput:
    source: str
    ad_id: str
    spend: Optional[int]  # 計測した期間の広告費（円）。未入力は None
    purchases: float  # 配った購入数
    last_click: int = 0
    applied_budget: Optional[int] = None  # 適用済みなら、その予算（円）

    @property
    def budget(self) -> Optional[int]:
        """今の予算。"""
        return self.spend if self.applied_budget is None else self.applied_budget


@dataclass(frozen=True)
class AdJudgement:
    ad: AdInput
    verdict: str
    reason: str = ""

    @property
    def cpa(self) -> Optional[float]:
        return self.ad.spend / self.ad.purchases if self.ad.spend and self.ad.purchases else None

    @property
    def last_click_cpa(self) -> Optional[float]:
        return self.ad.spend / self.ad.last_click if self.ad.spend and self.ad.last_click else None


@dataclass(frozen=True)
class PlanRow:
    ad: AdInput
    verdict: str
    new_budget: int
    current: float  # 今の予算での購入数
    expected: float  # 見込みの購入数（推定）

    @property
    def diff(self) -> int:
        return self.new_budget - (self.ad.budget or 0)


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
    judgements: list[AdJudgement]
    average_cpa: Optional[float]
    plans: list[Plan]  # 控えめな順。提案できないときは空

    @property
    def total_budget(self) -> int:
        return sum(j.ad.budget or 0 for j in self.judgements)

    @property
    def current_purchases(self) -> float:
        return sum(r.current for r in self.plans[0].rows) if self.plans else 0.0

    @property
    def already_applied(self) -> bool:
        return any(j.ad.applied_budget not in (None, j.ad.spend) for j in self.judgements)


def judge(ads: list[AdInput]) -> tuple[list[AdJudgement], Optional[float]]:
    valid = [a for a in ads if a.spend and a.budget and a.purchases >= MIN_PURCHASES]
    average = sum(a.spend for a in valid) / sum(a.purchases for a in valid) if valid else None

    result = []
    for a in ads:
        if not a.spend or not a.budget:
            result.append(AdJudgement(a, UNKNOWN, "広告費が未入力"))
        elif a.purchases < MIN_PURCHASES:
            result.append(AdJudgement(a, UNKNOWN, f"購入数が{MIN_PURCHASES}件未満"))
        else:
            cpa = a.spend / a.purchases
            result.append(AdJudgement(a, UP if cpa < average else DOWN if cpa > average else KEEP))
    return result, average


def _split(total: int, weights: list[int]) -> list[int]:
    """total円を重みに比例して分ける。端数は余りの大きい順に1円ずつ配り、合計を必ず合わせる。"""
    base = sum(weights)
    shares = [total * w // base for w in weights]
    order = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % base), i))
    for i in order[: total - sum(shares)]:
        shares[i] += 1
    return shares


def _make_plan(name: str, percent: int, judgements: list[AdJudgement]) -> Plan:
    ups = [j for j in judgements if j.verdict == UP]
    downs = sorted(
        (j for j in judgements if j.verdict == DOWN), key=lambda j: (-j.cpa, j.ad.source, j.ad.ad_id)
    )
    up_budget = sum(j.ad.budget for j in ups)
    wanted = up_budget * percent // 100
    cuttable = [j.ad.budget * (100 - FLOOR_PERCENT) // 100 for j in downs]
    moved = min(wanted, sum(cuttable))

    change: dict[tuple[str, str], int] = {}
    left = moved
    for j, limit in zip(downs, cuttable):
        cut = min(left, limit)
        change[(j.ad.source, j.ad.ad_id)] = -cut
        left -= cut
    for j, add in zip(ups, _split(moved, [j.ad.budget for j in ups])):
        change[(j.ad.source, j.ad.ad_id)] = add

    rows = []
    for j in judgements:
        if not j.ad.budget:
            continue
        new = j.ad.budget + change.get((j.ad.source, j.ad.ad_id), 0)
        # 判定不可の広告は予算を変えないので、件数も計測したまま
        known = j.verdict != UNKNOWN
        current = j.ad.budget / j.cpa if known else j.ad.purchases
        expected = new / j.cpa if known else j.ad.purchases
        rows.append(PlanRow(j.ad, j.verdict, new, current, expected))
    return Plan(name, percent, moved / up_budget * 100, moved < wanted, moved, rows)


def propose(ads: list[AdInput]) -> Proposal:
    judgements, average = judge(ads)
    verdicts = {j.verdict for j in judgements}
    plans: list[Plan] = []
    if UP in verdicts and DOWN in verdicts:
        for name, percent in PLAN_RATES:
            plan = _make_plan(name, percent, judgements)
            same = next((p.name for p in plans if p.rows == plan.rows), None)
            plans.append(
                Plan(plan.name, plan.target_percent, plan.actual_percent, plan.capped, plan.moved, plan.rows, same)
            )
    return Proposal(judgements, average, plans)
