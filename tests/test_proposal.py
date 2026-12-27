import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.proposal import DOWN, UNKNOWN, UP, UnitInput, propose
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
        assert "NONE" not in budgets(plan)


def test_units_that_cannot_be_changed_are_not_moved():
    unknown, other = unit_for("google", None, None), unit_for("tiktok", "c", "s")
    p = propose([ad("A", 100_000, 20), ad("B", 100_000, 5), UnitInput(unknown, 90_000, 9), UnitInput(other, 90_000, 9)])
    assert [(j.verdict, j.reason) for j in p.judgements[2:]] == [(UNKNOWN, "単位が不明"), (UNKNOWN, "対象外の媒体")]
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
        for text in ("松：", "竹：", "梅：", "600,000円", "49.0 件（推定）"):
            assert text in page

        client.post("/admin/reset")
        assert "まだ接触の記録がありません" in client.get("/admin/proposal").text


def test_budget_form_saves_clears_and_rejects_bad_values():
    with TestClient(app) as client:
        client.post("/admin/reset")
        client.get("/lp?utm_source=instagram&utm_term=s1&utm_content=ad_001")
        client.get("/lp?utm_source=instagram&utm_content=ad_002")
        form = {"unit": "meta:adset:s1"}
        client.post("/admin/budgets", data={**form, "amount": "12345"})
        assert 'value="12345"' in client.get("/admin/proposal").text
        assert client.post("/admin/budgets", data={**form, "amount": "-1"}).status_code == 400
        assert client.post("/admin/budgets", data={**form, "amount": "abc"}).status_code == 400
        for key in ("meta:unknown", "meta:adset:nothing"):  # 予算を変えられない単位と、記録がない単位
            assert client.post("/admin/budgets", data={"unit": key, "amount": "1"}).status_code == 400
        client.post("/admin/budgets", data={**form, "amount": ""})
        assert "広告費が未入力" in client.get("/admin/proposal").text
