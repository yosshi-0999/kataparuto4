from datetime import datetime, timedelta, timezone

from app.attribution import PurchaseEvent, TouchPoint, attribute, build_journeys, credit

T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


def tp(minutes: int, ad: str, source: str = "instagram") -> TouchPoint:
    return TouchPoint(at=T0 + timedelta(minutes=minutes), source=source, ad_id=ad)


def test_first_and_last_get_half_each_and_middle_gets_zero():
    c = credit([tp(0, "A"), tp(10, "B"), tp(20, "C")])
    assert c == {("instagram", "A"): (0.5, 0.0), ("instagram", "C"): (0.0, 0.5)}


def test_single_touch_gets_one():
    assert credit([tp(0, "A")]) == {("instagram", "A"): (0.5, 0.5)}


def test_all_same_ad_gets_one():
    assert credit([tp(0, "A"), tp(5, "A"), tp(9, "A")]) == {("instagram", "A"): (0.5, 0.5)}


def test_first_equals_last_with_middle():
    assert credit([tp(0, "A"), tp(5, "B"), tp(9, "A")]) == {("instagram", "A"): (0.5, 0.5)}


def test_input_order_does_not_matter():
    assert credit([tp(20, "C"), tp(0, "A")]) == credit([tp(0, "A"), tp(20, "C")])


def test_same_time_is_sorted_by_source_then_ad_id():
    c = credit([tp(0, "B"), tp(0, "A")])
    assert c[("instagram", "A")] == (0.5, 0.0)
    assert c[("instagram", "B")] == (0.0, 0.5)


def test_lookback_and_previous_purchase_cutoff():
    touches = {
        "v1": [tp(-60 * 24 * 40, "OLD"), tp(0, "A"), tp(10, "B"), tp(30, "C")],
    }
    purchases = [
        PurchaseEvent("p1", "v1", T0 + timedelta(minutes=20)),
        PurchaseEvent("p2", "v1", T0 + timedelta(minutes=40)),
    ]
    journeys = {j.purchase.purchase_id: j for j in build_journeys(touches, purchases, lookback_days=30)}
    # 40日前の接触はルックバック外。p2はp1より後の接触だけ
    assert [t.ad_id for t in journeys["p1"].touches] == ["A", "B"]
    assert [t.ad_id for t in journeys["p2"].touches] == ["C"]


def test_attribute_totals_and_last_click_comparison():
    touches = {
        "v1": [tp(0, "AWARE"), tp(10, "CLOSE")],
        "v2": [tp(0, "AWARE"), tp(10, "CLOSE")],
        "v3": [tp(0, "CLOSE")],
    }
    purchases = [PurchaseEvent(f"p{i}", f"v{i}", T0 + timedelta(hours=1)) for i in (1, 2, 3)]
    purchases.append(PurchaseEvent("p4", "v4", T0 + timedelta(hours=1)))  # 広告経由でない
    results, no_touch = attribute(build_journeys(touches, purchases))
    by_ad = {r.ad_id: r for r in results}
    assert no_touch == 1
    assert by_ad["AWARE"].total == 1.0 and by_ad["AWARE"].last_click == 0
    assert by_ad["CLOSE"].total == 2.0 and by_ad["CLOSE"].last_click == 3
    assert sum(r.total for r in results) == 3.0
