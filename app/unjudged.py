"""「判定不可」のときに出す文（何が足りないかと、どうすれば直るか）。

計測、提案、適用の確認で同じ文を出すため、文はここだけに書く。
"""

from datetime import date


def _days(periods: list[tuple[date, date]]) -> str:
    """足りない日を「11/3、11/10〜11/11」の形にする。4か所目からは日数だけにする。"""
    md = lambda d: f"{d.month}/{d.day}"  # noqa: E731
    shown = [md(s) if s == e else f"{md(s)}〜{md(e)}" for s, e in periods[:3]]
    rest = sum((e - s).days + 1 for s, e in periods[3:])
    return "、".join(shown) + (f"、ほか{rest}日" if rest else "")


def explain(
    reason: str, platform: str, name: str | None, credited: float, missing: list[tuple[date, date]]
) -> tuple[str, str]:
    """(何が足りないか, どうすれば直るか) を返す。missing は広告費の記録がない期間（開始日, 終了日）。"""
    if reason == "unsupported_platform":
        return f"対象外：{name}の予算は、このアプリでは変えられません", "GoogleとMetaの広告だけが対象です。"
    if reason == "unit_unknown":
        level, ids = (
            ("キャンペーン", "キャンペーンID") if platform == "google" else ("広告セット", "キャンペーンIDと広告セットID")
        )
        return (
            f"判定不可：どの{level}の広告か分かりません",
            f"広告のURLに、{ids}を付けてください。付けたあとのクリックから反映されます。",
        )
    if reason == "no_spend":
        return (
            "判定不可：この期間の広告費がありません",
            "広告費をCSVで取り込んでください。広告を出していなければ、このままで大丈夫です。",
        )
    if reason == "missing_spend":
        total = sum((e - s).days + 1 for s, e in missing)
        return (
            f"判定不可：広告費が{total}日分足りません（{_days(missing)}）",
            "足りない日の広告費をCSVで取り込んでください。広告を出していない日は0円と書いてください。",
        )
    if reason == "few_purchases":
        return (
            f"判定不可：購入がまだ{credited:g}件です（3件から判定できます）",
            "購入が増えるのを待つか、期間を長くしてください。",
        )
    raise ValueError(f"知らない理由: {reason}")
