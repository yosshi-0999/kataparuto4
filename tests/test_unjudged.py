"""判定不可のときに出す文を確かめる。"""

from datetime import date

import pytest

from app.unjudged import explain


def d(day):
    return date(2026, 11, day)


@pytest.mark.parametrize(
    "args,title,help_part",
    [
        (
            ("missing_spend", "meta", "動画", 5.0, [(d(3), d(3)), (d(10), d(11))]),
            "判定不可：広告費が3日分足りません（11/3、11/10〜11/11）",
            "0円と書いて",
        ),
        (("no_spend", "meta", "動画", 5.0, [(d(1), d(30))]), "判定不可：この期間の広告費がありません", "CSVで取り込んで"),
        (("few_purchases", "meta", "動画", 2.5, []), "判定不可：購入がまだ2.5件です（3件から判定できます）", "期間を長く"),
        (("unit_unknown", "meta", None, 5.0, []), "判定不可：どの広告セットの広告か分かりません", "キャンペーンIDと広告セットID"),
        (("unit_unknown", "google", None, 5.0, []), "判定不可：どのキャンペーンの広告か分かりません", "に、キャンペーンIDを付けて"),
        (
            ("unsupported_platform", "other", "tiktok", 5.0, []),
            "対象外：tiktokの予算は、このアプリでは変えられません",
            "GoogleとMeta",
        ),
    ],
)
def test_text_says_what_is_missing_and_how_to_fix_it(args, title, help_part):
    actual_title, actual_help = explain(*args)
    assert actual_title == title
    assert help_part in actual_help


def test_many_gaps_are_shortened():
    gaps = [(d(1), d(1)), (d(3), d(3)), (d(5), d(5)), (d(7), d(8)), (d(10), d(10))]
    title, _ = explain("missing_spend", "meta", None, 5.0, gaps)
    assert title == "判定不可：広告費が6日分足りません（11/1、11/3、11/5、ほか3日）"
