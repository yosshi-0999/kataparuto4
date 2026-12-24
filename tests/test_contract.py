"""仮のデータが、決めた形と計算の決まりに合っているか。画面に仮のデータだけで表示できるか。"""
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import contract
from app.contract import CASES, PAGES, Shape
from app.main import app
from app.preview import FIXTURES, load_fixture

ALL = [(s, c) for s in PAGES for c in CASES]
WITH_DATA = ["normal", "unjudged"]


@pytest.mark.parametrize("screen,case", ALL)
def test_preview_page_renders(screen, case):
    r = TestClient(app).get(f"/admin/preview/{screen}/{case}")
    assert r.status_code == 200
    assert "2026-11-01〜2026-11-30（30日間）" in r.text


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


def test_document_covers_every_field():
    doc = (Path(__file__).parent.parent / "docs" / "data-contract.md").read_text(encoding="utf-8")
    words = set(re.findall(r"[a-z_]+", " ".join(re.findall(r"`([^`]+)`", doc))))
    shapes = [c for c in vars(contract).values() if isinstance(c, type) and issubclass(c, Shape)]
    missing = {f"{c.__name__}.{f}" for c in shapes for f in c.model_fields if f not in words}
    assert not missing


@pytest.mark.parametrize("case", WITH_DATA)
def test_measurement_adds_up(case):
    page = load_fixture("measurement", case)
    assert page.period.days == (page.period.end - page.period.start).days + 1
    assert page.purchase_count == page.ad_purchase_count + page.no_touch_count
    assert sum(u.credited for u in page.units) == page.ad_purchase_count
    assert sum(u.last_click for u in page.units) == page.ad_purchase_count
    assert [u.credited for u in page.units] == sorted((u.credited for u in page.units), reverse=True)
    for u in page.units:
        assert u.credited == u.awareness + u.decisive
        for name in ("awareness", "decisive", "credited", "last_click"):
            assert sum(getattr(a, name) for a in u.ads) == getattr(u, name)
        assert u.cpa == (pytest.approx(u.spend / u.credited) if u.spend else None)
        assert (u.verdict is None) == (u.unjudged_reason is not None)
        pair = (u.last_click_verdict, u.verdict)
        assert u.inversion == {("bad", "good"): "undervalued", ("good", "bad"): "overvalued"}.get(pair)
    judged = [u for u in page.units if u.verdict]
    assert page.average_cpa == pytest.approx(sum(u.spend for u in judged) / sum(u.credited for u in judged))
    keys = {u.unit.key for u in page.units}
    for j in page.journeys:
        times = [t.at for t in j.touches] + [j.purchased_at]
        assert times == sorted(times)
        assert {t.unit_key for t in j.touches} <= keys
        assert all(isinstance(t, datetime) for t in times)


@pytest.mark.parametrize("case", WITH_DATA)
def test_proposal_follows_the_rules(case):
    page = load_fixture("proposal", case)
    units = [u.unit for u in load_fixture("measurement", case).units]
    assert [p.name for p in page.plans] == ["梅", "竹", "松"]
    for p in page.plans:
        assert [r.unit for r in p.rows] == units
        known = [r for r in p.rows if r.before is not None]
        assert sum(r.before for r in known) == sum(r.after for r in known) == page.total_budget
        assert sum(r.diff for r in p.rows if r.diff > 0) == p.moved
        assert p.expected_total == pytest.approx(sum(r.expected_purchases for r in p.rows))
        for r in p.rows:
            assert r.reason
            assert r.action == ("up" if r.diff > 0 else "down" if r.diff < 0 else "keep")
            assert r.unit.status == "ok" or r.diff == 0
        for r in known:
            assert r.after - r.before == r.diff
            assert r.after * 2 >= r.before
        gains = {t.platform: t.after - t.before for t in p.platforms if t.after != t.before}
        if p.transfer:
            assert gains == {p.transfer.from_platform: -p.transfer.amount, p.transfer.to_platform: p.transfer.amount}
        else:
            assert not gains


@pytest.mark.parametrize("case", WITH_DATA)
def test_apply_matches_the_chosen_plan(case):
    page = load_fixture("apply", case)
    plan = next(p for p in load_fixture("proposal", case).plans if p.name == page.plan_name)
    assert [(c.unit, c.before, c.after) for c in page.changes] == [
        (r.unit, r.before, r.after) for r in plan.rows if r.diff
    ]
    assert [u.unit for u in page.unchanged] == [r.unit for r in plan.rows if not r.diff]
    assert page.transfer == plan.transfer
    assert page.total_before == page.total_after


def test_fixtures_cover_the_cases_the_screens_need():
    normal, unjudged = load_fixture("proposal", "normal"), load_fixture("proposal", "unjudged")
    assert {bool(p.transfer) for p in normal.plans} == {True, False}
    assert any(p.capped and p.same_as for p in unjudged.plans)
    assert {u.inversion for u in load_fixture("measurement", "normal").units} >= {"undervalued", "overvalued"}
    reasons = {u.unjudged_reason for u in load_fixture("measurement", "unjudged").units}
    assert reasons >= {"few_purchases", "no_spend", "unit_unknown", "unsupported_platform"}
