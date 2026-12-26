"""期間の指定が、計測、提案、適用、CSVのすべてで同じように効くかを確かめる。"""
import html
import re
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import engine
from app.main import app
from app.models import Purchase, Touch, as_utc
from app.period import JST, today_jst

NOV = {"start": "2026-11-01", "end": "2026-11-30"}


def jst(*args):
    return as_utc(datetime(*args, tzinfo=JST))


@pytest.fixture
def client():
    with TestClient(app) as c:
        c.post("/admin/reset")
        yield c
        c.post("/admin/reset")


def add(*rows):
    with Session(engine) as s:
        s.add_all(rows)
        s.commit()


def buy(order, at, visitor=None):
    return Purchase(order_id=order, visitor_id=visitor or order, purchased_at=at)


def orders(client, **params):
    lines = client.get("/admin/export.csv", params=params).content.decode("utf-8-sig").splitlines()[1:]
    return sorted({line.split(",")[0] for line in lines})


def test_boundaries_and_clicks_before_the_period(client):
    times = {
        "before": jst(2026, 10, 31, 23, 59), "first": jst(2026, 11, 1, 0, 0),
        "last": jst(2026, 11, 30, 23, 59), "after": jst(2026, 12, 1, 0, 0),
    }
    for name, at in times.items():
        add(Touch(visitor_id=name, source="meta", ad_id="a", landed_at=at - timedelta(days=5)), buy(name, at))
    assert orders(client, **NOV) == ["first", "last"]  # first のクリックは10月だが数える
    assert "購入 <strong>2</strong> 件" in client.get("/admin", params=NOV).text


def test_previous_purchase_outside_the_period_still_cuts_touches(client):
    add(
        Touch(visitor_id="v", source="meta", ad_id="a", landed_at=jst(2026, 10, 30, 12)),
        buy("old", jst(2026, 10, 31, 12), "v"),
        buy("new", jst(2026, 11, 2, 12), "v"),
    )
    assert orders(client, **NOV) == []
    assert "広告経由でない購入 1 件" in client.get("/admin", params=NOV).text


def test_measurement_and_proposal_have_the_same_total(client):
    client.post("/admin/sample")
    assert "購入 <strong>43</strong> 件" in client.get("/admin").text
    assert "今の予算での購入数は 43 件" in client.get("/admin/proposal").text


@pytest.mark.parametrize("path", ["/admin", "/admin/proposal", "/admin/export.csv", "/admin/apply?plan=松"])
def test_wrong_period_shows_the_reason(client, path):
    sep = "&" if "?" in path else "?"
    r = client.get(f"{path}{sep}start=2026-11-02&end=2026-11-01")
    assert r.status_code == 400 and "開始日が終了日より後" in r.text


def test_changing_the_period_after_confirmation_is_refused(client):
    client.post("/admin/sample")
    page = client.get("/admin/apply", params={"plan": "松"})
    form = {k: html.unescape(v) for k, v in re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', page.text)}
    yesterday = str(today_jst() - timedelta(days=1))
    r = client.post("/admin/apply", params={"start": yesterday, "end": yesterday}, data={**form, "operator": "a"})
    assert r.status_code == 409
