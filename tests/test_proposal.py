from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.period import DateRange
from app.proposal import DOWN, UNKNOWN, UP, UnitInput, judge, propose
from app.units import make_unit, unit_for


def ad(unit_id, budget, purchases):
    return UnitInput(make_unit("meta", unit_id), budget, purchases)


def budgets(plan):
    return {r.item.unit.unit_id: r.new_budget for r in plan.rows}


def test_three_plans_cut_worst_first_and_keep_total():
    p = propose([ad("A", 300_000, 17), ad("B", 300_000, 10), ad("C", 400_000, 16)])
    ume, take, matsu = p.plans
    assert budgets(ume) == {"A": 360_000, "B": 240_000, "C": 400_000}
    assert budgets(take) == {"A": 450_000, "B": 150_000, "C": 400_000}
    # Bが下限50%に達したので、残りはCから削る
    assert budgets(matsu) == {"A": 600_000, "B": 150_000, "C": 250_000}
    assert matsu.expected_total == pytest.approx(34 + 5 + 10)
    assert not matsu.capped


def test_rate_is_lowered_when_floor_is_reached():
    # 要件整理で使った例：削れるのは25万円までなので、松は竹と同じ配分になる
    p = propose([ad("A", 300_000, 30), ad("B", 200_000, 20), ad("C", 300_000, 10), ad("D", 200_000, 10)])
    _, take, matsu = p.plans
    assert budgets(take) == {"A": 450_000, "B": 300_000, "C": 150_000, "D": 100_000}
    assert not take.capped
    assert matsu.capped and matsu.actual_percent == pytest.approx(50)
    assert matsu.same_as == "竹"


def test_few_purchases_or_missing_budget_is_not_moved():
    p = propose([ad("A", 100_000, 20), ad("B", 100_000, 5), ad("FEW", 50_000, 2.5), ad("NONE", None, 9)])
    assert [j.verdict for j in p.judgements] == [UP, DOWN, UNKNOWN, UNKNOWN]
    for plan in p.plans:
        assert budgets(plan)["FEW"] == 50_000
        assert budgets(plan)["NONE"] is None  # 予算は分からないが、理由は出す


def test_units_that_cannot_be_changed_are_not_moved():
    unknown, other = unit_for("google", None, None), unit_for("tiktok", "c", "s")
    p = propose([ad("A", 100_000, 20), ad("B", 100_000, 5), UnitInput(unknown, 90_000, 9), UnitInput(other, 90_000, 9)])
    assert [(j.verdict, j.unjudged_reason) for j in p.judgements[2:]] == [
        (UNKNOWN, "unit_unknown"),
        (UNKNOWN, "unsupported_platform"),
    ]
    assert p.average_cpa == 200_000 / 25  # 平均にも入れない
    for plan in p.plans:
        assert all(r.diff == 0 for r in plan.rows if r.item.unit.status != "ok")


def test_no_plan_without_difference_or_data():
    assert propose([]).plans == []
    assert propose([ad("A", 100, 10)]).plans == []
    assert propose([ad("A", 100, 10), ad("B", 100, 10)]).plans == []
    assert propose([ad("A", 0, 10), ad("B", 100, 0)]).plans == []


def test_odd_amounts_keep_total_and_floor():
    ads = [ad("A", 100_001, 50), ad("B", 33_333, 17), ad("C", 77_777, 5), ad("D", 55_555, 4)]
    for plan in propose(ads).plans:
        assert sum(budgets(plan).values()) == sum(a.budget for a in ads)
        assert all(r.new_budget * 2 >= r.item.budget for r in plan.rows)


def test_sample_to_proposal_page():
    with TestClient(app) as client:
        client.post("/admin/reset")
        assert "まだ提案を出せません" in client.get("/admin/proposal").text

        client.post("/admin/sample")
        client.post("/admin/sample")  # 2回押しても増えない
        page = client.get("/admin/proposal").text
        assert "見本データ（架空）の購入 43 件" in page
        for text in ("松：", "竹：", "梅：", "20,000円", "48.8 件（推定）"):
            assert text in page

        client.post("/admin/reset")
        assert "まだ接触の記録がありません" in client.get("/admin/proposal").text


def test_days_and_applied_budget():
    """広告費と購入数は期間の合計、予算は1日あたり。"""
    a = UnitInput(make_unit("meta", "A"), 300_005, 20, days=30)
    b = UnitInput(make_unit("meta", "B"), 300_000, 5, applied_budget=8_000, days=30)
    assert (a.budget, b.budget) == (10_000, 8_000)  # 1円未満は切り捨て
    p = propose([a, b])
    assert p.total_budget == 18_000 and p.already_applied
    row_b = p.plans[0].rows[1]
    assert (row_b.new_budget, row_b.current, row_b.expected) == (6_000, 4, 3)  # 1件6万円


def test_missing_days_are_not_judged():
    gap = (DateRange(date(2026, 11, 3), date(2026, 11, 3)),)
    lack = UnitInput(make_unit("meta", "LACK"), 290, 10, days=30, missing=gap)
    (judged,), average, _ = judge([lack])
    assert (judged.verdict, judged.cpa, average, lack.budget) == (UNKNOWN, None, None, 10)
    assert "広告費が1日分足りません（11/3）" in judged.unjudged_title