"""見本データ（バック-5）が、GoogleとMetaをまたぐ配分を見せられるかを確かめる。"""
from collections import defaultdict

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db import engine
from app.main import app
from app.models import Purchase, Touch
from app.proposal import DOWN, UNKNOWN, UP
from app.sample_data import MARK, PREFIX, SAMPLE_PURCHASES
from app.units import PLATFORMS


@pytest.fixture
def client():
    with TestClient(app) as c:
        c.post("/admin/reset")
        c.post("/admin/sample")
        yield c
        c.post("/admin/reset")


def proposal(client):
    return client.get("/admin/proposal").context["proposal"]


def platform_moves(plan) -> dict[str, int]:
    """媒体ごとの、予算の増減の合計。"""
    moves: dict[str, int] = defaultdict(int)
    for r in plan.rows:
        moves[r.item.unit.platform] += r.diff
    return dict(moves)


def test_has_two_google_campaigns_and_two_meta_adsets(client):
    units = [j.item.unit for j in proposal(client).judgements]
    assert sum(u.platform == "google" and u.level == "campaign" for u in units) >= 2
    assert sum(u.platform == "meta" and u.level == "adset" for u in units) >= 2
    # クリック、購入、日ごとの広告費がそろい、どの単位も判定できる
    assert all(j.verdict != UNKNOWN for j in proposal(client).judgements)


def test_three_plans_are_all_different(client):
    plans = proposal(client).plans
    assert [p.name for p in plans] == ["梅", "竹", "松"]
    assert all(p.same_as is None for p in plans)
    allocations = [tuple(r.new_budget for r in p.rows) for p in plans]
    assert len(set(allocations)) == 3


def test_budget_moves_between_google_and_meta(client):
    moves = [platform_moves(p) for p in proposal(client).plans]
    assert any(m.get("google") and m.get("meta") for m in moves)
    assert all(sum(m.values()) == 0 for m in moves)  # 総予算は変わらない


def test_last_click_and_evaluated_cpa_disagree(client):
    """「最後だけ」のCPAと評価CPAで、平均より良いか悪いかが逆になる単位がある。"""
    judged = [j for j in proposal(client).judgements if j.verdict != UNKNOWN]
    last_average = sum(j.item.spend for j in judged) / sum(j.item.last_click for j in judged)

    def last_verdict(j):
        return UP if j.last_click_cpa < last_average else DOWN

    inverted = {j.item.unit.unit_id: (j.verdict, last_verdict(j)) for j in judged if j.verdict != last_verdict(j)}
    # ブランド動画は最後だけだと悪く見えるが実際は良い、期間限定セールはその反対
    assert inverted == {"adset_001": (UP, DOWN), "adset_003": (DOWN, UP)}


def test_purchases_go_across_google_and_meta(client):
    with Session(engine) as s:
        touches = s.exec(select(Touch).where(Touch.visitor_id.startswith(PREFIX))).all()
    paths = defaultdict(list)
    for t in sorted(touches, key=lambda t: t.landed_at):
        paths[t.visitor_id].append(PLATFORMS[t.source])
    flows = {(p[0], p[-1]) for p in paths.values()}
    assert ("meta", "google") in flows and ("google", "meta") in flows


def test_loading_again_does_not_add_and_keeps_own_clicks(client):
    client.get("/lp?utm_source=instagram&utm_content=ad_001")
    client.post("/buy")

    def counts():
        with Session(engine) as s:
            return len(s.exec(select(Touch)).all()), len(s.exec(select(Purchase)).all())

    before = counts()
    client.post("/admin/sample")
    client.post("/admin/sample")
    assert counts() == before
    with Session(engine) as s:
        own = s.exec(select(Touch).where(~Touch.visitor_id.startswith(PREFIX))).all()
    assert len(own) == 1


def test_sample_is_marked_as_fictional(client):
    with Session(engine) as s:
        purchases = s.exec(select(Purchase)).all()
    assert len(purchases) == SAMPLE_PURCHASES
    assert all(p.order_id.startswith(PREFIX) and p.visitor_id.startswith(PREFIX) for p in purchases)
    assert all(j.item.unit.name.startswith(MARK) for j in proposal(client).judgements)
    page = client.get("/admin/proposal").text
    assert f"見本データ（架空）の購入 {SAMPLE_PURCHASES} 件" in page
