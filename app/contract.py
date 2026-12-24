"""サーバーから3つの画面（計測、提案、適用の確認）に渡すデータの形。

項目の意味と決まりごとは docs/data-contract.md に書いてある。項目を変えるときは、
このファイル、文書、app/fixtures/ の仮のデータを一緒に直す（ずれるとテストが失敗する）。
"""
from datetime import date
from typing import Literal, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict

Platform = Literal["google", "meta", "other"]
Verdict = Literal["good", "bad", "average"]


class Shape(BaseModel):
    # 決めていない項目や、型の違う値が紛れ込んだらエラーにする
    model_config = ConfigDict(extra="forbid", strict=True)


class Period(Shape):
    start: date
    end: date
    days: int


class Unit(Shape):
    """予算を変えられる単位。変えられないものは status で区別する。"""

    key: str
    platform: Platform
    level: Optional[Literal["campaign", "adset"]]
    unit_id: Optional[str]
    campaign_id: Optional[str]
    status: Literal["ok", "unit_unknown", "unsupported_platform"]


# ---- 計測画面 ----
class AdBreakdown(Shape):
    source: str
    ad_id: str
    awareness: float
    decisive: float
    credited: float
    last_click: int


class UnitResult(Shape):
    unit: Unit
    awareness: float
    decisive: float
    credited: float
    last_click: int
    spend: Optional[int]
    missing_spend_days: int
    cpa: Optional[float]
    last_click_cpa: Optional[float]
    verdict: Optional[Verdict]
    last_click_verdict: Optional[Verdict]
    unjudged_reason: Optional[Literal["few_purchases", "no_spend", "unit_unknown", "unsupported_platform"]]
    inversion: Optional[Literal["undervalued", "overvalued"]]
    ads: list[AdBreakdown]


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


# ---- 提案画面 ----
class PlatformTotal(Shape):
    platform: Platform
    before: int
    after: int


class Transfer(Shape):
    from_platform: Platform
    to_platform: Platform
    amount: int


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


class ProposalPage(Shape):
    period: Period
    lookback_days: int
    has_sample: bool
    already_applied: bool
    total_budget: int
    current_total: float
    plans: list[PlanView]
    no_plan_reason: Optional[Literal["no_data", "not_comparable"]]


# ---- 適用の確認画面 ----
class ChangeView(Shape):
    unit: Unit
    before: int
    after: int
    diff: int
    reason: str


class UnchangedView(Shape):
    unit: Unit
    budget: Optional[int]
    reason: str


class ApplyPage(Shape):
    mode: Literal["apply", "revert"]
    plan_name: Literal["梅", "竹", "松"]
    period: Period
    lookback_days: int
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


PAGES: dict[str, type[Shape]] = {
    "measurement": MeasurementPage,
    "proposal": ProposalPage,
    "apply": ApplyPage,
}
CASES = ("normal", "empty", "unjudged")
