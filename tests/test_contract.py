"""仮のデータが、決めた形と計算の決まりに合っているか。画面に仮のデータだけで表示できるか。"""
import json
import re
from datetime import date
from pathlib import Path
from typing import Literal, Union, get_args, get_origin

import pytest
from fastapi.testclient import TestClient
from pydantic import AwareDatetime, ValidationError

from app import contract
from app.contract import CASES, Shape
from app.main import app
from app.preview import FIXTURES, load_fixture

ALL = [(s, c) for s, cases in CASES.items() for c in cases]
DOC = Path(__file__).parent.parent / "docs" / "data-contract.md"


@pytest.mark.parametrize("screen,case", ALL)
def test_preview_page_renders(screen, case):
    r = TestClient(app).get(f"/admin/preview/{screen}/{case}")
    assert r.status_code == 200
    assert "仮のデータ" in r.text
    assert "other:tiktok" not in r.text  # 内部の値を画面に出さない
    dated = screen != "error" and case != "revert"
    assert ("2026-11-01〜2026-11-30（30日間）" in r.text) == dated


def test_every_fixture_file_is_listed():
    assert {f.stem for f in FIXTURES.glob("*.json")} == {f"{s}_{c}" for s, c in ALL}


def test_preview_index_and_unknown_name():
    client = TestClient(app)
    index = client.get("/admin/preview").text
    assert all(f'href="/admin/preview/{s}/{c}"' in index for s, c in ALL)
    assert client.get("/admin/preview/proposal/nothing").status_code == 404


def test_preview_needs_admin_password(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-only")
    assert TestClient(app).get("/admin/preview/proposal/normal").status_code == 401


def test_undefined_field_is_rejected():
    raw = (FIXTURES / "proposal_empty.json").read_text(encoding="utf-8")
    with pytest.raises(ValidationError):
        contract.ProposalPage.model_validate_json(raw.replace('"plans"', '"plan_list"'))


def doc_type(t) -> str:
    """型を、文書の「型」の列の書き方にする。"""
    names = {int: "整数", float: "小数", bool: "真偽", str: "文字列", date: "日付", AwareDatetime: "日時"}
    if t in names:
        return names[t]
    if get_origin(t) is Literal:
        return " / ".join(f"`{v}`" for v in get_args(t))
    if get_origin(t) is Union:
        return " / ".join("`null`" if a is type(None) else doc_type(a) for a in get_args(t))
    if get_origin(t) is list:
        return f"`{get_args(t)[0].__name__}` の一覧"
    return f"`{t.__name__}`"


SHAPES = [c for c in vars(contract).values() if isinstance(c, type) and issubclass(c, Shape) and c is not Shape]


@pytest.mark.parametrize("shape", SHAPES, ids=lambda c: c.__name__)
def test_document_matches_the_types(shape):
    section = re.search(rf"^### .*`{shape.__name__}`\n(.*?)(?=^##|\Z)", DOC.read_text(encoding="utf-8"), re.M | re.S)
    table = section.group(1).split("| 項目 | 型 | 意味 |")[1].strip().split("\n\n")[0]
    rows = [[cell.strip() for cell in line.strip("| ").split(" | ")] for line in table.splitlines()[1:]]
    assert [(r[0].strip("`"), " / ".join(r[1:-1])) for r in rows] == [
        (name, doc_type(hint)) for name, hint in shape.__annotations__.items()
    ]


def change(data, path, value):
    *parents, last = path
    for key in parents:
        data = data[key]
    data[last] = value


@pytest.mark.parametrize(
    "screen,case,path,value",
    [
        ("measurement", "normal", ["period", "days"], 7),
        ("measurement", "normal", ["purchase_count"], 1),
        ("measurement", "normal", ["units", 0, "credited"], 1.0),
        ("measurement", "normal", ["units", 0, "cpa"], 1.0),
        ("measurement", "normal", ["units", 0, "missing_spend_days"], 1),
        ("measurement", "unjudged", ["units", 2, "missing_spend_periods"], []),
        ("measurement", "unjudged", ["units", 2, "unjudged_title"], None),
        ("measurement", "unjudged", ["units", 2, "unjudged_help"], "別の文"),
        ("measurement", "unjudged", ["period"], {"start": "2026-11-05", "end": "2026-11-30", "days": 26}),
        ("measurement", "normal", ["units", 0, "inversion"], None),
        ("measurement", "normal", ["units", 0, "unit", "unit_id"], None),
        ("measurement", "normal", ["units", 0, "unit", "level"], "campaign"),
        ("proposal", "normal", ["total_budget"], 1),
        ("proposal", "normal", ["no_plan_reason"], "no_data"),
        ("proposal", "normal", ["plans", 2, "transfer"], None),
        ("proposal", "normal", ["plans", 2, "moved"], 1),
        ("proposal", "normal", ["plans", 2, "rows", 0, "diff"], 1),
        ("proposal", "normal", ["plans", 2, "rows", 0, "action"], "keep"),
        ("apply", "normal", ["changes", 0, "diff"], 1),
        ("apply", "normal", ["total_after"], 1),
        ("apply", "normal", ["revert_job_id"], 7),
        ("apply", "revert", ["revert_job_id"], None),
    ],
)
def test_contradicting_data_is_rejected(screen, case, path, value):
    data = json.loads((FIXTURES / f"{screen}_{case}.json").read_text(encoding="utf-8"))
    change(data, path, value)
    with pytest.raises(ValidationError):
        contract.PAGES[screen].model_validate_json(json.dumps(data))


@pytest.mark.parametrize("case", CASES["measurement"])
def test_measurement_averages_verdicts_and_order(case):
    page = load_fixture("measurement", case)
    assert page.units == sorted(page.units, key=lambda u: (-u.credited, u.unit.key))
    judged = [u for u in page.units if u.verdict]
    if judged:
        spend = sum(u.spend for u in judged)
        assert page.average_cpa == pytest.approx(spend / sum(u.credited for u in judged))
        assert page.average_last_click_cpa == pytest.approx(spend / sum(u.last_click for u in judged))
    for u in judged:
        for cpa, average, verdict in (
            (u.cpa, page.average_cpa, u.verdict),
            (u.last_click_cpa, page.average_last_click_cpa, u.last_click_verdict),
        ):
            if cpa is not None:
                assert verdict == ("good" if cpa < average else "bad" if cpa > average else "average")
    keys = {u.unit.key for u in page.units}
    for j in page.journeys:
        times = [t.at for t in j.touches] + [j.purchased_at]
        assert times == sorted(times)
        assert {t.unit_key for t in j.touches} <= keys


@pytest.mark.parametrize("case", ["normal", "unjudged", "already_applied"])
def test_proposal_lists_the_measured_units(case):
    page = load_fixture("proposal", case)
    measured = load_fixture("measurement", "normal" if case == "already_applied" else case).units
    for p in page.plans:
        assert [r.unit for r in p.rows] == [u.unit for u in measured]
        for u, r in zip(measured, p.rows):
            if u.verdict is None:
                assert r.diff == 0
                assert r.reason == f"{u.unjudged_title}。{u.unjudged_help}"
            else:  # 理由の文の数字が、計測の数字と一致する
                assert f"{u.cpa:,.0f}円" in r.reason
            if r.action == "up":
                assert f"認知で{u.awareness:g}件" in r.reason and f"{u.last_click}件に見えます" in r.reason


@pytest.mark.parametrize("case", ["normal", "unjudged"])
def test_apply_matches_the_chosen_plan(case):
    page = load_fixture("apply", case)
    plan = next(p for p in load_fixture("proposal", case).plans if p.name == page.plan_name)
    assert [(c.unit, c.before, c.after) for c in page.changes] == [
        (r.unit, r.before, r.after) for r in plan.rows if r.diff
    ]
    assert [u.unit for u in page.unchanged] == [r.unit for r in plan.rows if not r.diff]
    assert page.transfer == plan.transfer


def test_revert_goes_back_to_the_budgets_before_applying():
    assert "重ねて変更" not in TestClient(app).get("/admin/preview/apply/revert").text
    applied, back = load_fixture("apply", "normal"), load_fixture("apply", "revert")
    assert [(c.unit, c.after, c.before) for c in back.changes] == [(c.unit, c.before, c.after) for c in applied.changes]


def test_fixtures_cover_the_cases_the_screens_need():
    units = [u for c in CASES["measurement"] for u in load_fixture("measurement", c).units]
    assert {u.inversion for u in units} == {"undervalued", "overvalued", None}
    assert any(u.inversion == "undervalued" and u.last_click == 0 for u in units)
    assert {u.verdict for u in units} == {"good", "bad", "average", None}
    assert {u.unjudged_reason for u in units} == {
        None, "unsupported_platform", "unit_unknown", "no_spend", "missing_spend", "few_purchases"
    }
    assert any(u.unit.status == "ok" and u.unit.name is None for u in units)
    proposals = [load_fixture("proposal", c) for c in CASES["proposal"]]
    assert {p.no_plan_reason for p in proposals} == {None, "no_data", "not_comparable"}
    plans = [plan for p in proposals for plan in p.plans]
    assert {bool(p.transfer) for p in plans} == {True, False}
    assert any(p.capped and p.same_as for p in plans)
