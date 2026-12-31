"""予算の単位（Googleはキャンペーン、Metaは広告セット）への変換、集計、適用。"""
import html
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.attribution import Journey, PurchaseEvent, TouchPoint
from app.db import engine
from app.main import app
from app.models import Purchase, Touch
from app.units import collect_units, count_by_unit, unit_for
from helpers import spend_30_days

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def journey(*clicks):
    """clicks は (媒体, キャンペーンID, 広告セットID, 広告ID)。"""
    touches = [TouchPoint(T0 + timedelta(minutes=i), s, ad, c, a) for i, (s, c, a, ad) in enumerate(clicks)]
    return Journey(PurchaseEvent("p", "v", T0 + timedelta(hours=1)), touches)


def credited(journeys):
    return {c.unit.key: c.credited for c in count_by_unit(journeys)}


def test_google_is_grouped_by_campaign_and_meta_by_adset():
    assert credited([
        journey(("google", "c1", "group1", "a1")),
        journey(("youtube", "c1", "group2", "a2")),
        journey(("instagram", "m1", "s1", "a3")),
        journey(("facebook", "m1", "s1", "a3")),
        journey(("instagram", "m1", "s2", "a4")),
    ]) == {"google:campaign:c1": 2, "meta:adset:s1": 2, "meta:adset:s2": 1}


@pytest.mark.parametrize(
    "click,key,status",
    [
        (("google", None, "g1"), "google:unknown", "unit_unknown"),
        (("Instagram", "m1", None), "meta:unknown", "unit_unknown"),
        (("tiktok", "c1", "s1"), "other:tiktok", "unsupported_platform"),
        (("GOOGLE", "c1", None), "google:campaign:c1", "ok"),
        (("facebook", None, "s1"), "meta:adset:s1", "ok"),
    ],
)
def test_clicks_without_a_usable_unit(click, key, status):
    unit = unit_for(*click)
    assert (unit.key, unit.status) == (key, status)


def test_totals_match_the_purchases_and_the_breakdown():
    journeys = [
        journey(("instagram", "m1", "s1", "a1"), ("google", "c1", None, "a2")),
        journey(("instagram", "m1", "s1", "a1"), ("tiktok", None, None, "a9"), ("google", None, None, "a2")),
        journey(("tiktok", None, None, "a9")),
        journey(("instagram", "m1", "s2", "a1")),  # 同じ広告IDでも、広告セットが違えば分ける
        journey(),  # 広告経由でない購入
    ]
    counts = count_by_unit(journeys)
    assert sum(c.credited for c in counts) == sum(c.last_click for c in counts) == 4
    for c in counts:
        assert c.credited == c.awareness + c.decisive == sum(a.credited for a in c.ads)
    assert credited(journeys)["meta:adset:s1"] == credited(journeys)["meta:adset:s2"] == 1


def test_campaign_id_is_kept_even_if_some_clicks_lack_it():
    units = collect_units([unit_for("instagram", "m1", "s1"), unit_for("facebook", None, "s1")])
    assert units["meta:adset:s1"].campaign_id == "m1"


@pytest.fixture
def client():
    with TestClient(app) as c:
        c.post("/admin/reset")
        yield c
        c.post("/admin/reset")


def buy(*groups):
    """groups は (件数, 媒体, キャンペーンID, 広告セットID, 広告ID)。1クリックで購入した記録を入れる。"""
    now = datetime.now(timezone.utc) - timedelta(days=2)  # 期間を指定しないと昨日までを数えるため
    with Session(engine) as s:
        for g, (count, source, campaign, adset, ad) in enumerate(groups):
            for n in range(count):
                key = f"t{g}-{n}"
                s.add(Touch(visitor_id=key, source=source, campaign_id=campaign, adset_id=adset, ad_id=ad,
                            landed_at=now - timedelta(hours=2)))
                s.add(Purchase(order_id=key, visitor_id=key, purchased_at=now - timedelta(hours=1)))
        s.commit()


def budgets(client):
    return {j.item.unit.key: j.item.budget for j in client.get("/admin/proposal").context["proposal"].judgements}


def submit(client, url, **extra):
    page = client.get(url)
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page.text))
    form = {k: html.unescape(v) for k, v in fields.items()}
    r = client.post(url.split("?")[0], data={**form, "operator": "テスト", **extra})
    assert r.status_code == 200
    return r


def test_adset_with_4_and_6_purchases_costs_30000_each(client):
    buy((4, "instagram", "m1", "s1", "a1"), (6, "facebook", "m1", "s1", "a2"))
    spend_30_days(client, ("meta", "m1", "s1", 10_000))
    page = client.get("/admin/proposal")
    (judged,) = page.context["proposal"].judgements
    assert (judged.item.purchases, judged.cpa) == (10, 30_000)
    assert [(a.ad_id, a.credited) for a in page.context["counts"]["meta:adset:s1"].ads] == [("a2", 6), ("a1", 4)]
    assert "facebook / a2：6件" in page.text
    assert [c.unit.key for c in client.get("/admin").context["units"]] == ["meta:adset:s1"]


def test_apply_and_revert_across_platforms(client):
    buy(
        (20, "google", "c1", "g1", "a1"), (5, "instagram", "m1", "s1", "a2"), (6, "facebook", "m1", "s2", "a3"),
        (4, "tiktok", "x", "y", "a4"), (4, "google", None, None, "a5"),
    )
    keys = ["google:campaign:c1", "meta:adset:s1", "meta:adset:s2"]
    spend_30_days(
        client, ("google", "c1", "", 100_001), ("meta", "m1", "s1", 77_777), ("meta", "m1", "s2", 90_001)
    )
    start = budgets(client)
    assert [start[k] for k in keys] == [100_001, 77_777, 90_001]
    assert start["other:tiktok"] is None and start["google:unknown"] is None

    for plan in client.get("/admin/proposal").context["proposal"].plans:
        assert sum(r.new_budget or 0 for r in plan.rows) == sum(b or 0 for b in start.values())
        assert all(r.new_budget * 2 >= r.item.budget for r in plan.rows if r.item.budget)
        assert {r.item.unit.key for r in plan.rows if r.diff} <= set(keys)

    job = submit(client, "/admin/apply?plan=松").context["page"].jobs[0]
    assert {i.unit.key for i in job.items} == set(keys) and job.revertable
    assert budgets(client) != start
    rows = client.get(f"/admin/history/{job.id}.csv").content.decode("utf-8-sig").splitlines()
    assert any(r.startswith("Google,キャンペーン,c1,,100001,") for r in rows)

    back, applied = submit(client, f"/admin/history/{job.id}/revert").context["page"].jobs
    assert back.reverts_id == applied.id and applied.reverted and not applied.revertable
    assert budgets(client) == start