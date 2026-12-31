"""予算単位、広告の内訳、媒体間の予算移動の表示を確認する。"""
import re

import pytest
from fastapi.testclient import TestClient

from app.contract import CASES
from app.main import app
from app.preview import load_fixture


PLATFORMS = {
    "google": "Google",
    "meta": "Meta",
    "other": "その他",
}


# 媒体間の移動方向と金額を確認する
def check_transfer(html, transfer):
    if transfer:
        assert PLATFORMS[transfer.from_platform] in html
        assert PLATFORMS[transfer.to_platform] in html
        assert f"1日 {transfer.amount:,}円" in html
        assert "→" in html

        # 移動元、金額、移動先の順番を確認する
        assert html.index(
            PLATFORMS[transfer.from_platform]
        ) < html.index(
            f"1日 {transfer.amount:,}円"
        ) < html.index(
            PLATFORMS[transfer.to_platform]
        )
    else:
        assert "媒体間の予算移動なし" in html

# 提案画面の媒体別予算カードを確認する
@pytest.mark.parametrize("case", CASES["proposal"])
def test_platform_budget_cards(case):
    page = load_fixture("proposal", case)
    response = TestClient(app).get(
        f"/admin/preview/proposal/{case}"
    )

    assert response.status_code == 200

    cards = re.findall(
        r'<div class="platform-budget-card" data-platform="([^"]+)">'
        r'(.*?)(?=<div class="platform-budget-card"|</section>)',
        response.text,
        re.S,
    )

    platforms = [
        t
        for p in reversed(page.plans)
        for t in p.platforms
    ]

    assert len(cards) == len(platforms)

    for (platform, card), t in zip(cards, platforms):
        assert platform == t.platform
        assert PLATFORMS[t.platform] in card
        assert f"{t.before:,}円" in card
        assert f"{t.after:,}円" in card
# 提案画面の媒体間の移動表示を確認する
@pytest.mark.parametrize("case", CASES["proposal"])
def test_proposal_transfer(case):
    page = load_fixture("proposal", case)
    response = TestClient(app).get(
        f"/admin/preview/proposal/{case}"
    )

    assert response.status_code == 200

    sections = re.findall(
        r'<section class="platform-budget-section">(.*?)</section>',
        response.text,
        re.S,
    )

    assert len(sections) == len(page.plans)

    for section, plan in zip(sections, reversed(page.plans)):
        transfer_html = section.split(
            '<div class="platform-budget-grid">'
        )[0]
        check_transfer(transfer_html, plan.transfer)


# 適用・元に戻す画面の移動表示を確認する
@pytest.mark.parametrize("case", CASES["apply"])
def test_apply_transfer(case):
    page = load_fixture("apply", case)
    response = TestClient(app).get(
        f"/admin/preview/apply/{case}"
    )

    assert response.status_code == 200

    sections = re.findall(
        r'<section class="platform-budget-section">(.*?)</section>',
        response.text,
        re.S,
    )

    if page.changes:
        assert len(sections) == 1
        check_transfer(sections[0], page.transfer)
    else:
        assert not sections


# 広告の内訳と単位全体の合計を確認する
@pytest.mark.parametrize("case", CASES["measurement"])
def test_ad_breakdown(case):
    page = load_fixture("measurement", case)
    response = TestClient(app).get(
        f"/admin/preview/measurement/{case}"
    )

    assert response.status_code == 200

    details = re.findall(
        r'<details class="ad-breakdown">(.*?)</details>',
        response.text,
        re.S,
    )

    assert len(details) == len(page.units)

    for detail, unit in zip(details, page.units):
        assert "<summary>" in detail
        assert "<table>" in detail
        assert "単位全体の合計" in detail
        assert "<tfoot>" in detail

        for ad in unit.ads:
            assert ad.source in detail
            assert ad.ad_id in detail

        assert sum(
            a.awareness for a in unit.ads
        ) == pytest.approx(unit.awareness)

        assert sum(
            a.decisive for a in unit.ads
        ) == pytest.approx(unit.decisive)

        assert sum(
            a.credited for a in unit.ads
        ) == pytest.approx(unit.credited)

        assert sum(
            a.last_click for a in unit.ads
        ) == unit.last_click
