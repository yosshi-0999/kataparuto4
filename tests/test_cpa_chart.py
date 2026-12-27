"""CPA比較グラフの表示と棒の長さを確認する。"""
import re

import pytest
from fastapi.testclient import TestClient

from app.contract import CASES
from app.main import app
from app.preview import load_fixture


@pytest.mark.parametrize("case", CASES["measurement"])
def test_cpa_chart(case):
    page = load_fixture("measurement", case)
    response = TestClient(app).get(
        f"/admin/preview/measurement/{case}"
    )
    assert response.status_code == 200
    html = response.text

    # 広告単位の数とグラフの数が一致するか
    assert html.count('class="cpa-group"') == len(page.units)

    # データがない場合はグラフを表示しない
    if not page.units:
        assert 'class="cpa-chart"' not in html
        return

    # 全広告単位で共通の最大CPAを求める
    values = [
        value
        for unit in page.units
        for value in (unit.last_click_cpa, unit.cpa)
        if value is not None
    ]
    max_cpa = max([1, *values])

    # 棒グラフの長さが正しいか
    widths = re.findall(
        r'class="cpa-bar cpa-(?:last|evaluated)"\s+'
        r'style="width: ([\d.]+)%"',
        html,
    )
    expected = [value / max_cpa * 100 for value in values]

    assert [float(w) for w in widths] == pytest.approx(expected)

    # 計算できないCPAの棒を表示していないか
    assert len(widths) == len(values)

        # 広告単位ごとに表示内容を確認する
    groups = html.split('class="cpa-group"')[1:]

    for unit, group in zip(page.units, groups):
        # CPAの表示金額が元データと一致するか
        labels = re.findall(
            r'class="cpa-bar-label".*?<strong>(.*?)</strong>',
            group,
            re.S,
        )

        expected_labels = [
            "計算できない" if value is None else f"{value:,.0f}円"
            for value in (unit.last_click_cpa, unit.cpa)
        ]

        assert [label.strip() for label in labels] == expected_labels

        # 評価の逆転メッセージが正しいか
        messages = re.findall(
            r'class="cpa-inversion [^"]+">(.*?)</div>',
            group,
            re.S,
        )

        if unit.inversion == "undervalued":
            assert len(messages) == 1

            if unit.last_click == 0:
                assert "最後だけだと0件に見えるが、実際は良い" in messages[0]
            else:
                assert "最後だけだと悪く見えるが、実際は良い" in messages[0]

        elif unit.inversion == "overvalued":
            assert len(messages) == 1
            assert "最後だけだと良く見えるが、実際は悪い" in messages[0]

        else:
            assert not messages