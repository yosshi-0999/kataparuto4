"""予算を変えられる単位（Googleはキャンペーン、Metaは広告セット）への変換と集計。

DBや画面に依存しない純粋な関数。認知と決め手は attribution.py のルールで接触ごとに配り、ここで単位へ合計する。

- 必要なIDがないクリックは「単位が不明」、GoogleでもMetaでもないクリックは「対象外の媒体」とし、予算を動かさない
- 同じ広告IDでも、クリックに付いていた単位のIDが違えば、それぞれの単位に数える
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from app.attribution import Journey, credited_touches
from app.contract import AdBreakdown, Unit

PLATFORMS = {"instagram": "meta", "facebook": "meta", "google": "google", "youtube": "google"}
LEVELS = {"google": "campaign", "meta": "adset"}


def make_unit(
    platform: str, unit_id: str, campaign_id: Optional[str] = None, name: Optional[str] = None
) -> Unit:
    """予算を変えられる単位を作る。"""
    level = LEVELS[platform]
    return Unit(
        key=f"{platform}:{level}:{unit_id}", platform=platform, level=level, unit_id=unit_id, name=name,
        campaign_id=unit_id if level == "campaign" else campaign_id, status="ok",
    )


def unit_for(source: str, campaign_id: Optional[str], adset_id: Optional[str]) -> Unit:
    """クリックに付いていた値から、属する単位を決める。"""
    source = source.lower()
    platform = PLATFORMS.get(source)
    if platform is None:
        return Unit(
            key=f"other:{source}", platform="other", level=None, unit_id=None, name=source,
            campaign_id=None, status="unsupported_platform",
        )
    unit_id = campaign_id if LEVELS[platform] == "campaign" else adset_id
    if not unit_id:
        return Unit(
            key=f"{platform}:unknown", platform=platform, level=None, unit_id=None, name=None,
            campaign_id=None, status="unit_unknown",
        )
    return make_unit(platform, unit_id, campaign_id)


def collect_units(units: Iterable[Unit]) -> dict[str, Unit]:
    """同じ単位を1つにまとめる。キャンペーンIDと名前は、付いているもののうち後ろを優先する。"""
    result: dict[str, Unit] = {}
    for u in units:
        old = result.get(u.key)
        if old:
            u = old.model_copy(update={"campaign_id": u.campaign_id or old.campaign_id, "name": u.name or old.name})
        result[u.key] = u
    return result


def with_name(unit: Unit, known: dict[str, Unit]) -> Unit:
    """分かっている名前を付ける。分からなければ、そのまま返す（画面ではIDが出る）。"""
    found = known.get(unit.key)
    return unit.model_copy(update={"name": found.name}) if found and found.name else unit


@dataclass(frozen=True)
class UnitCount:
    """単位ごとの件数と、中に入っている広告の内訳。"""

    unit: Unit
    ads: list[AdBreakdown]

    @property
    def awareness(self) -> float:
        return sum(a.awareness for a in self.ads)

    @property
    def decisive(self) -> float:
        return sum(a.decisive for a in self.ads)

    @property
    def credited(self) -> float:
        return sum(a.credited for a in self.ads)

    @property
    def last_click(self) -> int:
        return sum(a.last_click for a in self.ads)


def count_by_unit(journeys: Iterable[Journey]) -> list[UnitCount]:
    """購入を広告ごとに数え、単位へまとめる。全単位の合計は、広告経由の購入数と一致する。"""
    found: list[Unit] = []
    counts: dict[str, dict[tuple[str, str], list]] = {}
    for j in journeys:
        for t, awareness, decisive, last_click in credited_touches(j.touches):
            unit = unit_for(t.source, t.campaign_id, t.adset_id)
            found.append(unit)
            c = counts.setdefault(unit.key, {}).setdefault(t.key, [0.0, 0.0, 0])
            c[0] += awareness
            c[1] += decisive
            c[2] += last_click

    result = []
    for key, unit in collect_units(found).items():
        ads = [
            AdBreakdown(source=s, ad_id=a, awareness=aw, decisive=dec, credited=aw + dec, last_click=last)
            for (s, a), (aw, dec, last) in counts[key].items()
        ]
        result.append(UnitCount(unit, sorted(ads, key=lambda a: (-a.credited, a.source, a.ad_id))))
    return sorted(result, key=lambda u: (-u.credited, u.unit.key))