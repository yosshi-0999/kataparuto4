"""判定の逆転と、増やす・削る・動かさない理由を確かめる。"""
import html
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import engine
from app.main import app
from app.models import Purchase, Touch
from app.period import DateRange, today_jst
from app.preview import load_fixture
from app.proposal import UnitInput, propose
from app.units import make_unit
from helpers import purchase_time, spend_30_days

VERDICTS = {"増やす": "good", "削る": "bad", "変えない": "average", "判定不可": None, None: None}


def unit(name, spend, purchases, last_click, awareness=0.0):
    return UnitInput(make_unit("meta", name), spend, purchases, last_click, awareness=awareness)


def inversions(*units):
    return {j.item.unit.unit_id: j.inversion for j in propose(list(units)).judgements}


def reasons(*units):
    return [{r.item.unit.unit_id: r.reason for r in p.rows} for p in propose(list(units)).plans]


@pytest.mark.parametrize("case", ["normal", "unjudged", "not_comparable", "empty"])
def test_same_result_as_the_agreed_data(case):
    """チームで決めた仮のデータと、判定、逆転、理由の文、配分がすべて一致する。"""
    measured, proposed = load_fixture("measurement", case), load_fixture("proposal", case)
    budgets = {r.unit.key: r.before for r in proposed.plans[0].rows} if proposed.plans else {}
    result = propose([
        UnitInput(
            u.unit, u.spend, u.credited, u.last_click, budgets.get(u.unit.key), measured.period.days,
            tuple(DateRange(p.start, p.end) for p in u.missing_spend_periods), u.awareness,
        )
        for u in measured.units
    ])
    assert result.average_cpa == pytest.approx(measured.average_cpa)
    assert result.average_last_click_cpa == pytest.approx(measured.average_last_click_cpa)
    for j, u in zip(result.judgements, measured.units, strict=True):
        assert (VERDICTS[j.verdict], VERDICTS[j.last_click_verdict]) == (u.verdict, u.last_click_verdict)
        assert (j.inversion, j.unjudged_reason) == (u.inversion, u.unjudged_reason)
        assert (j.unjudged_title, j.unjudged_help) == (u.unjudged_title, u.unjudged_help)
        assert (j.cpa, j.last_click_cpa) == (pytest.approx(u.cpa), pytest.approx(u.last_click_cpa))
    for plan, expected in zip(result.plans, proposed.plans, strict=True):
        assert [(r.new_budget, r.reason) for r in plan.rows] == [(r.after, r.reason) for r in expected.rows]


def test_inversion_both_ways():
    assert inversions(unit("認知", 100, 15, 2), unit("決め手", 100, 5, 18)) == {
        "認知": "undervalued", "決め手": "overvalued",
    }


def test_zero_last_click_is_undervalued_only_when_good():
    a, b, c = propose([unit("A", 100, 10, 0), unit("B", 100, 4, 0), unit("C", 100, 6, 20)]).judgements
    assert (a.last_click_cpa, a.last_click_verdict, a.inversion) == (None, None, "undervalued")
    assert (b.last_click_cpa, b.inversion) == (None, None)
    assert c.inversion == "overvalued"
    assert propose([unit("A", 100, 10, 0)]).average_last_click_cpa is None  # 全部が0件でも止まらない


def test_no_mark_when_same_or_unjudged():
    assert inversions(unit("A", 100, 15, 15), unit("B", 100, 5, 5), unit("FEW", 100, 2, 0)) == dict.fromkeys(
        ["A", "B", "FEW"]
    )


def test_reason_for_each_move():
    _, _, matsu = reasons(unit("A", 300_000, 17, 2, 15), unit("B", 300_000, 10, 15), unit("C", 400_000, 16, 26))
    assert matsu["A"].endswith("増やします。認知で15件貢献しています。最後の広告だけで数えると2件に見えます。")
    assert matsu["B"].endswith("削ります。下限の50%まで削っています。")
    assert matsu["C"].endswith("削ります。")


def test_reason_when_average_or_too_small_to_move():
    ume, *_ = reasons(unit("A", 100, 20, 1), unit("B", 100, 5, 1), unit("SAME", 80, 10, 1))
    assert ume["SAME"] == "評価CPAは8円で、平均の8円と同じため、動かしません。"
    ume, *_ = reasons(unit("A", 4, 20, 1), unit("B", 4, 5, 1))  # 4円の20%は1円に満たない
    assert all("動かせる額が1円に満たないため" in r for r in ume.values())


def test_pages_show_marks_and_reasons():
    with TestClient(app) as client:
        client.post("/admin/reset")
        client.post("/admin/sample")
        page = client.get("/admin").text
        assert page.count("最後だけだと悪く見えるが、実際は良い") == 1
        assert page.count("最後だけだと良く見えるが、実際は悪い") == 2
        reason = "認知で16件貢献しています。最後の広告だけで数えると2件に見えます。"
        assert reason in client.get("/admin/proposal").text
        assert reason in client.get("/admin/apply", params={"plan": "松"}).text
        client.post("/admin/reset")


def test_unjudged_text_is_the_same_on_three_pages():
    day = today_jst() - timedelta(days=1)
    with TestClient(app) as client:
        client.post("/admin/reset")
        client.post("/admin/sample")
        with Session(engine) as s:
            for adset in ("few", "nospend"):  # nospend は広告費がなく、今の予算も分からない
                at = purchase_time(day)
                s.add(Touch(visitor_id=adset, source="instagram", ad_id="x", adset_id=adset,
                            campaign_id="c", landed_at=at - timedelta(hours=1)))
                s.add(Purchase(order_id=adset, visitor_id=adset, purchased_at=at))
            s.commit()
        spend_30_days(client, ("meta", "c", "few", 100))
        for path in ("/admin", "/admin/proposal", "/admin/apply?plan=松"):
            text = html.unescape(client.get(path).text)
            for part in (
                "判定不可：購入がまだ1件です（3件から判定できます）", "購入が増えるのを待つか、期間を長くしてください。",
                "判定不可：この期間の広告費がありません", "広告費をCSVで取り込んでください。",
            ):
                assert part in text, (path, part)
        client.post("/admin/reset")