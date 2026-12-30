"""サーバーから画面（計測、提案、適用の確認、適用の履歴）に渡すデータの形。

項目の意味と決まりごとは docs/data-contract.md に書いてある。項目を変えるときは、
このファイル、文書、app/fixtures/ の仮のデータを一緒に直す（項目名や型がずれるとテストが失敗する）。

項目どうしが矛盾するデータ（差の計算が合わないなど）は、作ろうとした時点でエラーになる。
"""
from datetime import date
from math import isclose
from typing import Literal, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from .unjudged import explain

Platform = Literal["google", "meta", "other"]
Verdict = Literal["good", "bad", "average"]


class Shape(BaseModel):
    # 決めていない項目や、型の違う値が紛れ込んだらエラーにする
    model_config = ConfigDict(extra="forbid", strict=True)

    @model_validator(mode="after")
    def _check(self):
        for ok, message in self.rules():
            if not ok:
                raise ValueError(message)
        return self

    def rules(self) -> list[tuple[bool, str]]:
        """項目どうしの決まり。(守れているか, 守れていないときの説明) の一覧。"""
        return []


def _near(a: Optional[float], b: Optional[float]) -> bool:
    return a is b if a is None or b is None else isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)


class Period(Shape):
    start: date
    end: date
    days: int

    def rules(self):
        return [(self.days == (self.end - self.start).days + 1 >= 1, "daysが開始日と終了日に合わない")]


class Unit(Shape):
    """予算を変えられる単位。変えられないものは status で区別する。"""

    key: str
    platform: Platform
    level: Optional[Literal["campaign", "adset"]]
    unit_id: Optional[str]
    name: Optional[str]
    campaign_id: Optional[str]
    status: Literal["ok", "unit_unknown", "unsupported_platform"]

    def rules(self):
        level = {"google": "campaign", "meta": "adset"}.get(self.platform) if self.status == "ok" else None
        return [
            ((self.platform == "other") == (self.status == "unsupported_platform"), "platformとstatusが合わない"),
            (self.level == level, "levelがplatformとstatusに合わない"),
            (bool(self.unit_id) == (self.status == "ok"), "unit_idはstatusがokのときだけ入れる"),
            (bool(self.name) or self.status != "unsupported_platform", "対象外の媒体はnameに媒体名を入れる"),
        ]


# ---- 計測画面 ----
class AdBreakdown(Shape):
    source: str
    ad_id: str
    awareness: float
    decisive: float
    credited: float
    last_click: int

    def rules(self):
        return [(self.credited == self.awareness + self.decisive, "creditedが認知と決め手の合計に合わない")]


class UnitResult(Shape):
    unit: Unit
    awareness: float
    decisive: float
    credited: float
    last_click: int
    spend: Optional[int]
    missing_spend_days: int
    missing_spend_periods: list[Period]
    cpa: Optional[float]
    last_click_cpa: Optional[float]
    verdict: Optional[Verdict]
    last_click_verdict: Optional[Verdict]
    unjudged_reason: Optional[
        Literal["unsupported_platform", "unit_unknown", "no_spend", "missing_spend", "few_purchases"]
    ]
    unjudged_title: Optional[str]
    unjudged_help: Optional[str]
    inversion: Optional[Literal["undervalued", "overvalued"]]
    ads: list[AdBreakdown]

    def rules(self):
        usable = self.spend if self.missing_spend_days == 0 else None  # 記録が欠けた広告費では計算しない
        inversion = None
        if self.verdict == "good" and (self.last_click == 0 or self.last_click_verdict == "bad"):
            inversion = "undervalued"
        elif self.verdict == "bad" and self.last_click_verdict == "good":
            inversion = "overvalued"
        missing = [(p.start, p.end) for p in self.missing_spend_periods]
        text = (None, None)
        if self.unjudged_reason:
            text = explain(self.unjudged_reason, self.unit.platform, self.unit.name, self.credited, missing)
        return [
            (
                sum(p.days for p in self.missing_spend_periods) == self.missing_spend_days,
                "missing_spend_periodsの日数がmissing_spend_daysに合わない",
            ),
            (
                all((b[0] - a[1]).days > 1 for a, b in zip(missing, missing[1:])),
                "missing_spend_periodsは古い順に、続いた日を1つにまとめて入れる",
            ),
            ((self.unjudged_title, self.unjudged_help) == text, "判定できない理由の文が、理由に合わない"),
            (self.credited == self.awareness + self.decisive, "creditedが認知と決め手の合計に合わない"),
            *(
                (sum(getattr(a, f) for a in self.ads) == getattr(self, f), f"{f}が広告の内訳の合計に合わない")
                for f in ("awareness", "decisive", "credited", "last_click")
            ),
            (_near(self.cpa, usable / self.credited if usable and self.credited else None), "cpaが計算と合わない"),
            (
                _near(self.last_click_cpa, usable / self.last_click if usable and self.last_click else None),
                "last_click_cpaが計算と合わない",
            ),
            ((self.verdict is None) == (self.unjudged_reason is not None), "判定か、判定できない理由の片方だけを入れる"),
            (self.verdict is None or (self.cpa is not None and self.unit.status == "ok"), "判定できない単位に判定がある"),
            (
                (self.last_click_verdict is None) == (self.verdict is None or self.last_click_cpa is None),
                "last_click_verdictの有無が決まりに合わない",
            ),
            (self.inversion == inversion, "inversionが2つの判定に合わない"),
        ]


class JourneyTouch(Shape):
    at: AwareDatetime
    source: str
    ad_id: str
    unit_key: str
    role: Literal["awareness", "decisive", "both", "middle"]


class JourneyView(Shape):
    order_id: str
    purchased_at: AwareDatetime
    touches: list[JourneyTouch]


class MeasurementPage(Shape):
    period: Period
    lookback_days: int
    has_sample: bool
    purchase_count: int
    ad_purchase_count: int
    no_touch_count: int
    touch_count: int
    average_cpa: Optional[float]
    average_last_click_cpa: Optional[float]
    units: list[UnitResult]
    journeys: list[JourneyView]

    def rules(self):
        return [
            (self.purchase_count == self.ad_purchase_count + self.no_touch_count, "購入数の内訳が合わない"),
            (sum(u.credited for u in self.units) == self.ad_purchase_count, "creditedの合計が広告経由の購入数に合わない"),
            (sum(u.last_click for u in self.units) == self.ad_purchase_count, "last_clickの合計が広告経由の購入数に合わない"),
            (
                all(
                    self.period.start <= p.start and p.end <= self.period.end
                    for u in self.units
                    for p in u.missing_spend_periods
                ),
                "広告費の記録がない日が、集計した期間の外にある",
            ),
            (
                all((u.spend is None) == (u.missing_spend_days == self.period.days) for u in self.units),
                "spendは、期間の全部の日に記録がないときだけnullにする",
            ),
        ]


# ---- 提案画面 ----
class PlatformTotal(Shape):
    platform: Platform
    before: int
    after: int


class Transfer(Shape):
    from_platform: Platform
    to_platform: Platform
    amount: int

    def rules(self):
        return [(self.amount > 0 and self.from_platform != self.to_platform, "媒体の間の移動になっていない")]


class PlanRowView(Shape):
    unit: Unit
    action: Literal["up", "down", "keep"]
    before: Optional[int]
    after: Optional[int]
    diff: int
    at_floor: bool
    current_purchases: float
    expected_purchases: float
    reason: str

    def rules(self):
        known = self.before is not None and self.after is not None
        return [
            (known or (self.before is None and self.after is None and self.diff == 0), "予算が分からない単位は動かせない"),
            (not known or self.diff == self.after - self.before, "diffが変更前と変更後の差に合わない"),
            (not known or self.after * 2 >= self.before, "下限の50%を下回っている"),
            (self.action == ("up" if self.diff > 0 else "down" if self.diff < 0 else "keep"), "actionがdiffに合わない"),
            (self.unit.status == "ok" or self.diff == 0, "予算を変えられない単位が動いている"),
            (bool(self.reason), "reasonが空"),
        ]


class PlanView(Shape):
    name: Literal["梅", "竹", "松"]
    target_percent: int
    actual_percent: float
    capped: bool
    same_as: Optional[Literal["梅", "竹"]]
    moved: int
    expected_total: float
    platforms: list[PlatformTotal]
    transfer: Optional[Transfer]
    rows: list[PlanRowView]

    def rules(self):
        totals: dict[str, list[int]] = {}
        for row in self.rows:
            if row.before is not None:
                t = totals.setdefault(row.unit.platform, [0, 0])
                t[0] += row.before
                t[1] += row.after
        gains = {k: after - before for k, (before, after) in totals.items() if after != before}
        t = self.transfer
        return [
            (sum(r.diff for r in self.rows) == 0, "総予算が変わっている"),
            (sum(r.diff for r in self.rows if r.diff > 0) == self.moved, "movedが増やす額の合計に合わない"),
            (_near(sum(r.expected_purchases for r in self.rows), self.expected_total), "expected_totalが合計に合わない"),
            ({p.platform: [p.before, p.after] for p in self.platforms} == totals, "platformsが単位の合計に合わない"),
            (gains == ({t.from_platform: -t.amount, t.to_platform: t.amount} if t else {}), "transferが媒体の増減に合わない"),
        ]


class ProposalPage(Shape):
    period: Period
    lookback_days: int
    has_sample: bool
    already_applied: bool
    total_budget: int
    current_total: float
    plans: list[PlanView]
    no_plan_reason: Optional[Literal["no_data", "not_comparable"]]

    def rules(self):
        return [
            (bool(self.plans) == (self.no_plan_reason is None), "配分案か、提案できない理由の片方だけを入れる"),
            (not self.plans or [p.name for p in self.plans] == ["梅", "竹", "松"], "plansは梅、竹、松の順に入れる"),
            (all(sum(r.before or 0 for r in p.rows) == self.total_budget for p in self.plans), "total_budgetが合計に合わない"),
        ]


# ---- 適用の確認画面 ----
class ChangeView(Shape):
    unit: Unit
    before: int
    after: int
    diff: int
    reason: str

    def rules(self):
        return [
            (self.diff == self.after - self.before != 0, "diffが変更前と変更後の差に合わない"),
            (self.unit.status == "ok", "予算を変えられない単位が動いている"),
        ]


class UnchangedView(Shape):
    unit: Unit
    budget: Optional[int]
    reason: str


class ApplyPage(Shape):
    mode: Literal["apply", "revert"]
    revert_job_id: Optional[int]
    plan_name: Literal["梅", "竹", "松"]
    period: Optional[Period]
    lookback_days: Optional[int]
    has_sample: bool
    already_applied: bool
    updates_platform: bool
    total_before: int
    total_after: int
    transfer: Optional[Transfer]
    changes: list[ChangeView]
    unchanged: list[UnchangedView]
    key: str
    confirmed: str

    def rules(self):
        revert = self.mode == "revert"
        fixed = sum(u.budget or 0 for u in self.unchanged)
        return [
            (revert == (self.revert_job_id is not None), "revert_job_idは元に戻すときだけ入れる"),
            (revert == (self.period is None) == (self.lookback_days is None), "期間とルックバックは適用のときだけ入れる"),
            (self.total_before == sum(c.before for c in self.changes) + fixed, "total_beforeが合計に合わない"),
            (self.total_after == sum(c.after for c in self.changes) + fixed, "total_afterが合計に合わない"),
            (self.total_before == self.total_after, "総予算が変わっている"),
        ]


# ---- 適用の履歴 ----
class HistoryItem(Shape):
    unit: Unit
    before: int
    after: int
    diff: int
    status: Literal["done", "failed", "waiting"]
    message: str

    def rules(self):
        return [
            (self.diff == self.after - self.before != 0, "diffが変更前と変更後の差に合わない"),
            (self.unit.status == "ok", "予算を変えられない単位が動いている"),
        ]


class HistoryJob(Shape):
    id: int
    created_at: AwareDatetime
    operator: str
    plan_name: Literal["梅", "竹", "松"]
    connector: str
    reverts_id: Optional[int]
    reverted: bool
    revertable: bool
    items: list[HistoryItem]

    def rules(self):
        return [(not self.revertable or (self.reverts_id is None and not self.reverted), "元に戻せない適用に印がある")]


class HistoryPage(Shape):
    jobs: list[HistoryJob]

    def rules(self):
        return [(sum(j.revertable for j in self.jobs) <= 1, "元に戻せる適用は1つだけ")]

# ---- 広告費CSVの取り込み結果 ----
class SpendImportError(Shape):
    line: Optional[int]
    message: str


class SpendImportPage(Shape):
    saved_rows: int
    unit_count: int
    period: Optional[Period]
    error_count: int
    errors: list[SpendImportError]

    def rules(self):
        saved = self.saved_rows > 0
        return [
            (saved == (self.error_count == 0), "保存した件数と間違いの件数が合わない"),
            (saved == (self.unit_count > 0) == (self.period is not None), "単位の数と期間は、保存したときだけ入れる"),
            (len(self.errors) <= self.error_count and bool(self.errors) != saved, "errorsが間違いの件数に合わない"),
        ]

# ---- エラー ----
class ErrorPage(Shape):
    code: Literal["invalid_period", "plan_changed", "invalid_operator", "not_revertable"]
    message: str
    back: Literal["measurement", "proposal", "history"]


PAGES: dict[str, type[Shape]] = {
    "measurement": MeasurementPage,
    "proposal": ProposalPage,
    "apply": ApplyPage,
    "error": ErrorPage,
}
# 画面ごとに用意してある仮のデータ
CASES: dict[str, tuple[str, ...]] = {
    "measurement": ("normal", "empty", "unjudged", "not_comparable"),
    "proposal": ("normal", "empty", "unjudged", "not_comparable", "already_applied"),
    "apply": ("normal", "empty", "unjudged", "revert"),
    "error": ("invalid_period", "plan_changed"),
}
