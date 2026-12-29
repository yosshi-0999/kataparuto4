
"""予算配分の提案理由と適用確認画面の表示を確認する。"""

from html import escape

import pytest
from fastapi.testclient import TestClient

from app.contract import CASES
from app.main import app
from app.preview import load_fixture


@pytest.mark.parametrize("case", CASES["proposal"])
def test_proposal_reasons(case):
    """すべての広告単位の提案理由が表示されるか。"""
    page = load_fixture("proposal", case)
    response = TestClient(app).get(
        f"/admin/preview/proposal/{case}"
    )

    assert response.status_code == 200

    for plan in page.plans:
        for row in plan.rows:
            assert escape(row.reason) in response.text
            assert f'proposal-reason {row.action}' in response.text


@pytest.mark.parametrize("case", CASES["proposal"])
def test_proposal_estimates(case):
    """推定購入数と計算の前提が表示されるか。"""
    page = load_fixture("proposal", case)
    response = TestClient(app).get(
        f"/admin/preview/proposal/{case}"
    )

    if page.plans:
        assert "見込み購入数について" in response.text
        assert "評価CPAが変わらないと仮定" in response.text
        assert "実際の購入数を保証するものではありません" in response.text

        for plan in page.plans:
            assert f"{plan.expected_total:.1f}件（推定）" in response.text


def test_capped_proposal():
    """増額率が引き下げられた理由が表示されるか。"""
    response = TestClient(app).get(
        "/admin/preview/proposal/already_applied"
    )

    assert "削れる額が足りないため" in response.text
    assert "54.2%" in response.text


def test_same_allocation():
    """同じ配分になった案について説明が表示されるか。"""
    response = TestClient(app).get(
        "/admin/preview/proposal/unjudged"
    )

    assert "竹と同じ配分です" in response.text


@pytest.mark.parametrize("case", CASES["apply"])
def test_apply_reasons(case):
    """適用確認画面に変更・維持の理由が表示されるか。"""
    page = load_fixture("apply", case)
    response = TestClient(app).get(
        f"/admin/preview/apply/{case}"
    )

    assert response.status_code == 200

    for change in page.changes:
        assert escape(change.reason) in response.text

    for unit in page.unchanged:
        assert escape(unit.reason) in response.text

    if not page.changes:
        assert "変更する予算がありません" in response.text
        assert "<button" not in response.text



def test_all_plans_same_allocation(monkeypatch):
    """松・竹・梅がすべて同じ配分の場合に注意書きを表示する。"""
    page = load_fixture("proposal", "normal")

    # 梅の配分を竹と松にも使用する
    ume = page.plans[0]
    page.plans = [
        ume,
        ume.model_copy(update={"name": "竹", "same_as": "梅"}),
        ume.model_copy(update={"name": "松", "same_as": "竹"}),
    ]

    # テスト中だけ仮データの読み込み結果を変更する
    monkeypatch.setattr(
        "app.preview.load_fixture",
        lambda screen, case: page,
    )

    response = TestClient(app).get(
        "/admin/preview/proposal/normal"
    )

    assert response.status_code == 200
    assert "松・竹・梅の3案はすべて同じ配分です。" in response.text


def test_different_plans_no_notice():
    """配分が異なる場合は3案同一の注意書きを表示しない。"""
    response = TestClient(app).get(
        "/admin/preview/proposal/normal"
    )

    assert response.status_code == 200
    assert "松・竹・梅の3案はすべて同じ配分です。" not in response.text
