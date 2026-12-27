"""案Aの計測ロジック（認知と決め手）。

DBや画面に依存しない純粋な関数にしてあるので、そのままテストでき、
チームでの本開発や松竹梅の提案ロジックからも再利用できる。

ルール（確定分）
- 購入ごとに接触を日時順に並べ、最初の広告を「認知」、最後の広告を「決め手」とする
- 1件の購入を、認知に0.5件、決め手に0.5件として配る
  - 接触が1回だけ / 全接触が同じ広告 / 最初と最後が同じ広告 → その広告に計1件
  - 中間の接触は0件
- 同じ時刻の接触は、媒体→広告IDの順で並べる

仮のルール（メンターに確認するまで）
- ルックバック期間: 購入前30日まで
- 同じ人が2回以上購入した場合、前回の購入より後の接触だけを今回の購入に使う
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterable, Optional

DEFAULT_LOOKBACK_DAYS = 30
AWARENESS_SHARE = 0.5
DECISIVE_SHARE = 0.5

AdKey = tuple[str, str]  # (媒体, 広告ID)


@dataclass(frozen=True)
class TouchPoint:
    at: datetime
    source: str
    ad_id: str
    campaign_id: Optional[str] = None
    adset_id: Optional[str] = None

    @property
    def key(self) -> AdKey:
        return (self.source, self.ad_id)


@dataclass(frozen=True)
class PurchaseEvent:
    purchase_id: str
    visitor_id: str
    at: datetime


@dataclass
class Journey:
    """1件の購入と、それまでの接触の流れ。"""

    purchase: PurchaseEvent
    touches: list[TouchPoint] = field(default_factory=list)

    @property
    def first(self) -> Optional[TouchPoint]:
        return self.touches[0] if self.touches else None

    @property
    def last(self) -> Optional[TouchPoint]:
        return self.touches[-1] if self.touches else None


@dataclass
class AdResult:
    source: str
    ad_id: str
    awareness: float = 0.0  # 認知として配った件数
    decisive: float = 0.0  # 決め手として配った件数
    last_click: int = 0  # 「最後の広告だけ」で数えた購入数（比較用）

    @property
    def total(self) -> float:
        return self.awareness + self.decisive


def sort_touches(touches: Iterable[TouchPoint]) -> list[TouchPoint]:
    return sorted(touches, key=lambda t: (t.at, t.source, t.ad_id))


def credited_touches(touches: Iterable[TouchPoint]) -> list[tuple[TouchPoint, float, float, int]]:
    """1件の購入で件数が付く接触を、(接触, 認知, 決め手, 最後だけで数えた件数) で返す。中間の接触は含まない。"""
    ordered = sort_touches(touches)
    if not ordered:
        return []
    return [(ordered[0], AWARENESS_SHARE, 0.0, 0), (ordered[-1], 0.0, DECISIVE_SHARE, 1)]


def credit(touches: Iterable[TouchPoint]) -> dict[AdKey, tuple[float, float]]:
    """1件の購入の接触から、広告ごとの (認知, 決め手) の件数を返す。"""
    result: dict[AdKey, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for t, awareness, decisive, _ in credited_touches(touches):
        result[t.key][0] += awareness
        result[t.key][1] += decisive
    return {k: (v[0], v[1]) for k, v in result.items()}


def build_journeys(
    touches_by_visitor: dict[str, list[TouchPoint]],
    purchases: Iterable[PurchaseEvent],
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
) -> list[Journey]:
    """購入ごとに、対象になる接触を集める。"""
    lookback = timedelta(days=lookback_days)
    by_visitor: dict[str, list[PurchaseEvent]] = defaultdict(list)
    for p in purchases:
        by_visitor[p.visitor_id].append(p)

    journeys: list[Journey] = []
    for visitor_id, visitor_purchases in by_visitor.items():
        visitor_purchases.sort(key=lambda p: p.at)
        touches = sort_touches(touches_by_visitor.get(visitor_id, []))
        prev_at: Optional[datetime] = None
        for p in visitor_purchases:
            start = p.at - lookback
            if prev_at is not None and prev_at > start:
                start = prev_at
            window = [
                t for t in touches if start <= t.at <= p.at and (prev_at is None or t.at > prev_at)
            ]
            journeys.append(Journey(purchase=p, touches=window))
            prev_at = p.at

    journeys.sort(key=lambda j: j.purchase.at, reverse=True)
    return journeys


def attribute(journeys: Iterable[Journey]) -> tuple[list[AdResult], int]:
    """広告ごとの集計と、接触がない（広告経由でない）購入の件数を返す。"""
    results: dict[AdKey, AdResult] = {}
    no_touch = 0
    for j in journeys:
        if not j.touches:
            no_touch += 1
            continue
        for key, (aw, dec) in credit(j.touches).items():
            r = results.setdefault(key, AdResult(source=key[0], ad_id=key[1]))
            r.awareness += aw
            r.decisive += dec
        last_key = sort_touches(j.touches)[-1].key
        results.setdefault(last_key, AdResult(source=last_key[0], ad_id=last_key[1])).last_click += 1

    ordered = sorted(results.values(), key=lambda r: (-r.total, r.source, r.ad_id))
    return ordered, no_touch
