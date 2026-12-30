import html
import re

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import main
from app.applying import current_budgets
from app.connectors import ChangeResult, get_applier
from app.db import engine
from app.main import app
from helpers import spend_30_days

START = {"adset_001": 10_000, "adset_002": 10_000, "adset_003": 13_000, "camp_101": 8_000, "camp_102": 9_000}  # 1日あたり
MATSU = {"camp_101": 15_111, "adset_001": 18_889, "adset_003": 6_500, "camp_102": 4_500, "adset_002": 5_000}  # 松を適用したあと


@pytest.fixture
def client():
    with TestClient(app) as c:
        c.post("/admin/reset")
        c.post("/admin/sample")
        yield c
        c.post("/admin/reset")


def now():
    with Session(engine) as s:
        return {key.split(":")[-1]: amount for key, amount in current_budgets(s).items()}


def form_of(page, operator="テスト"):
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page.text))
    return {**{k: html.unescape(v) for k, v in fields.items()}, "operator": operator}


def apply(client, plan, **kw):
    page = client.get("/admin/apply", params={"plan": plan})
    assert page.status_code == 200
    return client.post("/admin/apply", data=form_of(page, **kw))


def test_apply_records_history_and_csv(client):
    assert client.get("/admin/apply", params={"plan": "松"}).status_code == 200
    assert now() == {}  # 確認画面だけでは変わらない

    page = apply(client, "松", operator="<b>花子</b>")
    assert "松を適用" in page.text and "&lt;b&gt;花子" in page.text and "<b>花子" not in page.text
    assert now() == MATSU

    job_id = re.search(r"/admin/history/(\d+)\.csv", page.text).group(1)
    rows = client.get(f"/admin/history/{job_id}.csv").content.decode("utf-8-sig").splitlines()
    assert rows[1] == "Google,キャンペーン,camp_101,,8000,15111,7111,成功,媒体には未反映"
    assert rows[2] == "Meta,広告セット,camp_001,adset_001,10000,18889,8889,成功,媒体には未反映"


def test_evaluated_cpa_does_not_change_by_applying(client):
    apply(client, "松")
    page = client.get("/admin/proposal").text
    assert "17,143円" in page  # 指名検索の広告費24万円 ÷ 14件のまま
    assert "前に適用した配分" in page


def test_same_confirmation_is_applied_only_once(client):
    form = form_of(client.get("/admin/apply", params={"plan": "竹"}))
    client.post("/admin/apply", data=form)
    page = client.post("/admin/apply", data=form)
    assert page.status_code == 200 and page.text.count("竹を適用") == 1
    assert now()["adset_001"] == 15_000


def test_stale_confirmation_and_missing_name_are_refused(client):
    form = form_of(client.get("/admin/apply", params={"plan": "梅"}))
    assert client.post("/admin/apply", data={**form, "operator": "  "}).status_code == 409
    spend_30_days(client, ("meta", "camp_001", "adset_001", 9_000))
    r = client.post("/admin/apply", data=form)
    assert r.status_code == 409 and "もう一度" in r.text
    assert now() == {}


def test_revert_newest_first(client):
    apply(client, "梅")
    page = apply(client, "梅")
    ids = re.findall(r"/admin/history/(\d+)\.csv", page.text)
    assert client.get(f"/admin/history/{ids[1]}/revert").status_code == 409  # 古いほうは先に戻せない

    for job_id in ids:
        confirm = client.get(f"/admin/history/{job_id}/revert")
        assert client.post(f"/admin/history/{job_id}/revert", data=form_of(confirm)).status_code == 200
    assert {**START, **now()} == START
    assert client.get(f"/admin/history/{ids[0]}/revert").status_code == 409  # 二重には戻せない


def test_partial_failure_updates_only_successful_units_and_can_be_reverted(client, monkeypatch):
    class Flaky:
        name, updates_platform = "flaky", True

        def apply(self, key, changes):
            return [ChangeResult(c.unit.unit_id != "adset_003", "") for c in changes]

    with monkeypatch.context() as m:
        m.setattr(main, "get_applier", Flaky)
        page = apply(client, "松")
    assert "失敗" in page.text
    succeeded = [k for k in MATSU if k != "adset_003"]
    assert now() == {k: MATSU[k] for k in succeeded}

    job_id = re.search(r"/admin/history/(\d+)/revert", page.text).group(1)
    confirm = client.get(f"/admin/history/{job_id}/revert")
    client.post(f"/admin/history/{job_id}/revert", data=form_of(confirm))
    assert now() == {k: START[k] for k in succeeded}


def test_connector_error_changes_nothing(client, monkeypatch):
    class Broken:
        name, updates_platform = "broken", True

        def apply(self, key, changes):
            raise ConnectionError("down")

    monkeypatch.setattr(main, "get_applier", Broken)
    page = apply(client, "竹")
    assert "適用先でエラー" in page.text and now() == {}


def test_unknown_plan_connector_and_csv_formula(client, monkeypatch):
    assert client.get("/admin/apply", params={"plan": "特上"}).status_code == 409
    assert main.csv_safe("=1+1") == "'=1+1" and main.csv_safe(-150000) == -150000
    monkeypatch.setenv("BUDGET_APPLIER", "adasi")
    with pytest.raises(RuntimeError):
        get_applier()