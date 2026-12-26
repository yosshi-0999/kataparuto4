"""計測から適用の完了まで、画面の中のリンクとボタンだけで進めることを確認する。"""
import html
import re

import pytest
from fastapi.testclient import TestClient

from app import main
from app.connectors import ChangeResult
from app.main import app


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


def test_measurement_to_finish_keeps_lookback(client):
    page = client.get("/admin?lookback=14")
    assert current_step(page) == 1 and "まだ広告のクリックが記録されていません" in page.text

    page = client.post(re.search(r'action="([^"]+)"', next_bar(page)).group(1))
    assert page.url.path == "/admin" and page.url.params["lookback"] == "14"

    page = client.get(re.search(r'href="([^"]+)"', next_bar(page)).group(1))
    assert current_step(page) == 2 and page.url.params["lookback"] == "14"

    bar = next_bar(page)
    assert 'id="choose-plan"' in bar and 'name="lookback" value="14"' in bar
    assert re.findall(r'type="radio" name="plan" value="(.)" form="choose-plan"', page.text) == ["松", "竹", "梅"]

    page = client.get("/admin/apply", params={"plan": "竹", "lookback": 14})
    bar = next_bar(page)
    assert current_step(page) == 3 and 'form="confirm"' in bar
    back = client.get(re.search(r'href="([^"]+)"', bar).group(1))
    assert back.url.params["lookback"] == "14" and re.search(r'value="竹"[^>]* checked', back.text)

    action = html.unescape(re.search(r'id="confirm" method="post" action="([^"]+)"', page.text).group(1))
    page = client.post(action, data=confirm_form(page))
    assert "「竹」の適用が完了しました" in page.text and page.text.count("<small>済み</small>") == 3
    assert "/admin/proposal?lookback=14" in page.text


@pytest.mark.parametrize("path", ["/admin", "/admin/proposal", "/admin/history", "/admin/links"])
def test_every_page_has_steps_and_side_menu(client, path):
    page = client.get(path, params={"lookback": 7}).text
    assert 'class="steps"' in page
    for url in ("/admin/history", "/admin/links", "/admin/reset"):
        assert f'"{url}?lookback=7"' in page


def test_ads_without_spend_ask_for_spend(client):
    client.get("/lp?utm_source=instagram&utm_content=ad_001")
    assert "数えられる購入がまだありません" in client.get("/admin").text
    page = client.get("/admin/proposal")
    assert 'form="budgets"' in next_bar(page) and "まだ提案を出せません" in page.text


@pytest.mark.parametrize("ok_ads, message", [(["ad_001"], "3件のうち1件だけ成功"), ([], "成功していません")])
def test_failed_apply_is_not_shown_as_finished(client, monkeypatch, ok_ads, message):
    class Flaky:
        name, updates_platform = "flaky", True

        def apply(self, key, changes):
            return [ChangeResult(c.ad_id in ok_ads, "") for c in changes]

    client.post("/admin/sample")
    monkeypatch.setattr(main, "get_applier", Flaky)
    page = client.post("/admin/apply", data=confirm_form(client.get("/admin/apply", params={"plan": "松"})))
    assert message in page.text and "完了しました" not in page.text
    assert current_step(page) == 3


def test_errors_lead_back_to_the_right_page(client):
    page = client.get("/admin/apply", params={"plan": "松", "lookback": 14})
    assert page.status_code == 409 and "/admin/proposal?lookback=14" in next_bar(page)

    client.post("/admin/sample")
    done = client.post("/admin/apply", data=confirm_form(client.get("/admin/apply", params={"plan": "梅"})))
    revert = html.unescape(re.search(r'href="(/admin/history/\d+/revert[^"]*)"', done.text).group(1))
    page = client.post(revert, data=confirm_form(client.get(revert)))
    assert "元に戻す操作が完了しました" in page.text and current_step(page) is None
    page = client.get(revert)
    assert page.status_code == 409 and "/admin/history?" in next_bar(page)
