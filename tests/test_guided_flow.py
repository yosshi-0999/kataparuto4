"""計測から適用の完了まで、画面の中のリンクとボタンだけで進めることを確認する。"""
import html
import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import main
from app.connectors import ChangeResult
from app.main import app
from app.period import today_jst
from helpers import spend_csv, upload

TODAY = today_jst()
# 初めの値（昨日までの30日間、ルックバック30日）とは違う条件。見本データの購入（直近6日）は入る
CHOSEN = {"start": str(TODAY - timedelta(days=10)), "end": str(TODAY - timedelta(days=1)), "lookback": "14"}
QUERY = "&".join(f"{k}={v}" for k, v in CHOSEN.items())


@pytest.fixture
def client():
    with TestClient(app) as c:
        c.post("/admin/reset")
        yield c
        c.post("/admin/reset")


def next_bar(page):
    """画面の下の「次へ」の場所。目立つボタンは1つだけ置く。"""
    bar = page.text.split('<div class="next-bar">')[1]
    assert len(re.findall(r'<button|role="button"', bar)) == 1
    return html.unescape(bar)


def current_step(page):
    found = re.findall(r'aria-current="step">\s*<span class="step-number">(\d)', page.text)
    return int(found[0]) if found else None


def confirm_form(page):
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page.text))
    return {**fields, "operator": "テスト"}


def link(text):
    return re.search(r'href="([^"]+)"', text).group(1)


def test_measurement_to_finish_keeps_period_and_lookback(client):
    page = client.get("/admin", params=CHOSEN)
    assert current_step(page) == 1 and "広告のクリックが記録されていません" in page.text

    # 見本データを入れると、見本の日付が入る初めの期間に戻る。ルックバックは変わらない
    page = client.post(re.search(r'action="([^"]+)"', next_bar(page)).group(1))
    assert page.url.path == "/admin" and dict(page.url.params) == {"lookback": "14"}

    page = client.get(link(next_bar(client.get("/admin", params=CHOSEN))))
    assert current_step(page) == 2 and dict(page.url.params) == CHOSEN

    bar = next_bar(page)
    assert 'id="choose-plan"' in bar
    assert dict(re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', bar)) == CHOSEN
    assert re.findall(r'type="radio" name="plan" value="(.)" form="choose-plan"', page.text) == ["松", "竹", "梅"]

    page = client.get("/admin/apply", params={"plan": "竹", **CHOSEN})
    bar = next_bar(page)
    assert current_step(page) == 3 and 'form="confirm"' in bar
    back = client.get(link(bar))
    assert dict(back.url.params) == {**CHOSEN, "plan": "竹"} and re.search(r'value="竹"[^>]* checked', back.text)

    action = html.unescape(re.search(r'id="confirm" method="post" action="([^"]+)"', page.text).group(1))
    page = client.post(action, data=confirm_form(page))
    assert "「竹」の適用が完了しました" in page.text and page.text.count("<small>済み</small>") == 3
    assert f"/admin/proposal?{QUERY}" in html.unescape(page.text)


@pytest.mark.parametrize("path", ["/admin", "/admin/proposal", "/admin/history", "/admin/links"])
def test_every_page_has_steps_and_side_menu(client, path):
    page = html.unescape(client.get(path, params=CHOSEN).text)
    assert 'class="steps"' in page
    for url in ("/admin/history", "/admin/links", "/admin/export.csv", "/admin/reset"):
        assert f'"{url}?{QUERY}"' in page


def test_clicks_made_today_are_shown_from_the_test_page(client):
    client.get("/lp?utm_source=instagram&utm_campaign=c1&utm_term=s1&utm_content=ad_001")
    client.post("/buy")
    assert "購入 <strong>0</strong> 件" in client.get("/admin").text  # 期間を指定しないと昨日まで
    page = client.get(link(next_bar(client.get("/admin/links"))))
    assert "購入 <strong>1</strong> 件" in page.text


def test_units_without_spend_ask_for_the_csv(client):
    client.get("/lp?utm_source=instagram&utm_campaign=c1&utm_term=s1&utm_content=ad_001")
    today = {"end": str(TODAY), "start": str(TODAY)}
    assert "数えられる購入がまだありません" in client.get("/admin", params=today).text
    page = client.get("/admin/proposal", params=today)
    assert 'form="spend"' in next_bar(page) and "まだ提案を出せません" in page.text


def test_after_importing_the_next_page_uses_the_imported_period(client):
    good = upload(client, spend_csv(("2026-11-01", "meta", "m1", "s1", "", 1), ("2026-11-03", "meta", "m1", "s1", "", 1)))
    assert current_step(good) == 2 and "start=2026-11-01&end=2026-11-03" in next_bar(good)
    bad = client.post("/admin/spend", params=CHOSEN, files={"file": ("a.csv", b"x", "text/csv")})
    assert bad.status_code == 400 and f"/admin/proposal?{QUERY}" in next_bar(bad)


@pytest.mark.parametrize("ok_units, message", [(["adset_001"], "3件のうち1件だけ成功"), ([], "成功していません")])
def test_failed_apply_is_not_shown_as_finished(client, monkeypatch, ok_units, message):
    class Flaky:
        name, updates_platform = "flaky", True

        def apply(self, key, changes):
            return [ChangeResult(c.unit.unit_id in ok_units, "") for c in changes]

    client.post("/admin/sample")
    monkeypatch.setattr(main, "get_applier", Flaky)
    page = client.post("/admin/apply", data=confirm_form(client.get("/admin/apply", params={"plan": "松"})))
    assert message in page.text and "完了しました" not in page.text
    assert current_step(page) == 3


def test_errors_lead_back_to_the_right_page(client):
    page = client.get("/admin/apply", params={"plan": "松", **CHOSEN})
    assert page.status_code == 409 and f"/admin/proposal?{QUERY}" in next_bar(page)

    page = client.get("/admin/proposal", params={**CHOSEN, "end": "2020-01-01"})
    assert page.status_code == 400 and current_step(page) == 1
    back = client.get(link(next_bar(page)))  # 正しい期間に戻り、ルックバックは残る
    assert back.status_code == 200 and back.url.path == "/admin" and back.url.params["lookback"] == "14"

    client.post("/admin/sample")
    done = client.post("/admin/apply", data=confirm_form(client.get("/admin/apply", params={"plan": "梅"})))
    revert = html.unescape(re.search(r'href="(/admin/history/\d+/revert[^"]*)"', done.text).group(1))
    page = client.post(revert, data=confirm_form(client.get(revert)))
    assert "元に戻す操作が完了しました" in page.text and current_step(page) is None
    page = client.get(revert)
    assert page.status_code == 409 and "/admin/history?" in next_bar(page)
