"""広告費CSVの取り込み、期間ごとの合計、足りない日の判定を、通しで確かめる。"""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.db import engine
from app.main import app
from app.models import DailySpend, Purchase, Touch
from app.period import DateRange, today_jst
from app.spend import missing_ranges, summarize
from app.spend_csv import MAX_BYTES
from helpers import purchase_time, spend_csv, upload

NOV = {"start": "2026-11-01", "end": "2026-11-05"}


def d(day):
    return date(2026, 11, day)


def test_missing_days_are_joined():
    period = DateRange(d(1), d(10))
    found = missing_ranges(period, [d(2), d(3), d(5), d(9), date(2026, 12, 1)])
    assert [(m.start.day, m.end.day) for m in found] == [(1, 1), (4, 4), (6, 8), (10, 10)]
    assert missing_ranges(period, [d(n) for n in range(1, 11)]) == ()
    last = date.max  # カレンダーの最後の日でも止まらない
    assert missing_ranges(DateRange(last, last), [last]) == ()


def test_only_days_in_the_period_are_added():
    records = [("a", d(1), 100), ("a", d(2), 0), ("a", d(3), 1000), ("b", d(3), 5)]
    result = summarize(records, DateRange(d(1), d(2)))
    assert {k: (s.total, s.missing) for k, s in result.items()} == {"a": (100, ())}


@pytest.fixture
def client():
    with TestClient(app) as c:
        c.post("/admin/reset")
        yield c
        c.post("/admin/reset")


def items(client, **params):
    return {j.item.unit.key: j for j in client.get("/admin/proposal", params=params).context["proposal"].judgements}


def buy(adset, count, day):
    at = purchase_time(day)
    with Session(engine) as s:
        for n in range(count):
            key = f"{adset}-{n}"
            s.add(Touch(visitor_id=key, source="instagram", campaign_id="m1", adset_id=adset, ad_id="a",
                        landed_at=at - timedelta(hours=1)))
            s.add(Purchase(order_id=key, visitor_id=key, purchased_at=at))
        s.commit()


def test_sample_csv_matches_the_total_by_hand(client):
    sample = client.get("/admin/spend/sample.csv").content
    page = upload(client, sample).context["page"]
    assert (page.saved_rows, page.unit_count, page.period.days) == (155, 5, 31)

    found = items(client)
    totals = {key.split(":")[-1]: (j.item.spend, j.item.budget) for key, j in found.items()}
    # Metaは1日1万円、1万円、1万3千円、Googleは8千円、9千円を30日ぶん
    assert totals == {
        "adset_001": (300_000, 10_000), "adset_002": (300_000, 10_000), "adset_003": (390_000, 13_000),
        "camp_101": (240_000, 8_000), "camp_102": (270_000, 9_000),
    }
    assert found["google:campaign:camp_101"].item.unit.name == "【見本】指名検索"

    today = today_jst()
    week = items(client, start=str(today - timedelta(days=7)), end=str(today - timedelta(days=1)))
    assert week["meta:adset:adset_003"].item.spend == 13_000 * 7


def test_importing_again_overwrites(client):
    first = spend_csv(("2026-11-01", "meta", "m1", "s1", "前の名前", 100), ("2026-11-02", "google", "c1", "", "検索", 7))
    upload(client, first)
    upload(client, first)
    assert {k: j.item.spend for k, j in items(client, **NOV).items()} == {"meta:adset:s1": 100, "google:campaign:c1": 7}

    upload(client, spend_csv(("2026-11-01", "meta", "m1", "s1", "新しい名前", 300)))
    judged = items(client, **NOV)["meta:adset:s1"]
    assert (judged.item.spend, judged.item.unit.name) == (300, "新しい名前")
    with Session(engine) as s:
        assert len(s.exec(select(DailySpend)).all()) == 2


def test_wrong_file_saves_nothing(client):
    r = upload(client, spend_csv(("2026-11-01", "meta", "m1", "s1", "", 100), ("2026-11-02", "meta", "m1", "s1", "", -5)))
    assert r.status_code == 400
    assert "3行目：費用「-5」がマイナスです" in r.text and "1行も保存していません" in r.text
    assert upload(client, b"a" * (MAX_BYTES + 1)).context["page"].errors[0].message == "ファイルが5MBを超えています"
    assert items(client, **NOV) == {}


def test_many_errors_are_counted_but_not_all_listed(client):
    page = upload(client, spend_csv(*[("x", "meta", "m1", "s1", "", 1)] * 150)).context["page"]
    assert (page.error_count, len(page.errors), page.saved_rows) == (150, 100, 0)


def test_unit_with_missing_days_is_not_moved(client):
    for adset, count in (("good", 10), ("bad", 4), ("lack", 9)):
        buy(adset, count, d(3))
    rows = [(f"2026-11-0{n}", "meta", "m1", a, "", 1000) for a in ("good", "bad", "lack") for n in range(1, 6)]
    upload(client, spend_csv(*[r for r in rows if r[3] != "lack" or r[0] in ("2026-11-01", "2026-11-03")]))

    page = client.get("/admin/proposal", params=NOV)
    judged = {j.item.unit.unit_id: j for j in page.context["proposal"].judgements}
    lack = judged["lack"]
    assert (lack.verdict, lack.cpa, lack.item.spend, lack.item.budget) == ("判定不可", None, 2000, 1000)
    assert "広告費が3日分足りません（11/2、11/4〜11/5）" in page.text and "0円と書いて" in page.text
    plans = page.context["proposal"].plans
    assert plans and all(r.diff == 0 for p in plans for r in p.rows if r.item.unit.unit_id == "lack")

    # 配信していない日を0円で埋めると、判定できる
    upload(client, spend_csv(*[(f"2026-11-0{n}", "meta", "m1", "lack", "", 0) for n in (2, 4, 5)]))
    assert items(client, **NOV)["meta:adset:lack"].verdict != "判定不可"


def test_names_are_shown_on_every_page_and_ids_without_names(client):
    client.post("/admin/sample")
    assert "ブランド動画" in client.get("/admin/proposal").text
    assert client.get("/admin").context["units"][0].unit.name == "【見本】指名検索"
    assert "ブランド動画" in client.get("/admin/apply", params={"plan": "松"}).text

    upload(client, spend_csv(("2026-11-01", "meta", "m9", "s9", "", 1)))
    assert "s9" in client.get("/admin/proposal").text


def test_applied_budget_is_per_day_in_any_period(client):
    """30日間で適用した予算を7日間で見ても、1日あたりの額と、1件あたりの見込みはそろう。"""
    client.post("/admin/sample")
    page = client.get("/admin/apply", params={"plan": "松"})
    fields = dict(re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', page.text))
    assert client.post("/admin/apply", data={**fields, "operator": "テスト"}).status_code == 200

    today = today_jst()
    week = {"start": str(today - timedelta(days=7)), "end": str(today - timedelta(days=1))}
    expected = {
        "google:campaign:camp_101": 15_111, "meta:adset:adset_001": 18_889, "meta:adset:adset_003": 6_500,
        "google:campaign:camp_102": 4_500, "meta:adset:adset_002": 5_000,
    }
    for params in ({}, week):
        assert {k: j.item.budget for k, j in items(client, **params).items()} == expected
    row = client.get("/admin/proposal", params=week).context["proposal"].plans[0].rows[0]
    assert row.item.unit.unit_id == "camp_101"
    assert row.current == pytest.approx(14 * 15_111 / 8_000)  # 予算を増やした分だけ、見込みも増える