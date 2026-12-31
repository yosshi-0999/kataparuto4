"""予算を増やす、削る、動かさない理由の文。DBや画面に依存しない純粋な関数。

判定不可の理由は unjudged.py で作る。数字は、表と同じ書き方（円は整数、件数は端数があれば小数）にそろえる。
"""


def plan_reason(
    cpa: float, average: float, diff: int, awareness: float, last_click: int, at_floor: bool, movable: bool
) -> str:
    """判定できた単位の理由。movable は、この案でその単位の予算を動かせる余地があるか。"""
    head = f"評価CPAは{cpa:,.0f}円で、平均の{average:,.0f}円"
    if cpa == average:
        return f"{head}と同じため、動かしません。"
    if not movable:
        return f"{head}より{'安い' if cpa < average else '高い'}ですが、動かせる額が1円に満たないため、この案では動かしません。"
    if diff > 0:
        note = f"認知で{awareness:g}件貢献しています。最後の広告だけで数えると{last_click}件に見えます。" if awareness else ""
        return f"{head}より安いため、増やします。{note}"
    if diff < 0:
        return f"{head}より高いため、削ります。{'下限の50%まで削っています。' if at_floor else ''}"
    return f"{head}より高いですが、より評価CPAの高い単位から先に削るため、この案では動かしません。"