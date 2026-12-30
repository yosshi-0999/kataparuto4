"""松竹梅の提案を試すための見本データ（架空）。

- 訪問者IDと注文IDは必ず sample- で始まり、単位の名前には【見本】を付ける
- Googleのキャンペーン2つと、Metaの広告セット3つ。GoogleとMetaをまたいで購入した流れを含む
- 「最後だけ」で数えると悪く見えるが、評価CPAでは良い単位（ブランド動画）と、その反対の単位（期間限定セール）がある
- 松竹梅の3案は配分がすべて違い、どの案でもMetaからGoogleへ予算が動く
"""
from datetime import datetime, time, timedelta

from sqlmodel import Session, delete, select

from app.ads import SAMPLE_ADS
from app.models import CurrentBudget, DailySpend, Purchase, Touch, as_utc
from app.period import DEFAULT_PERIOD_DAYS, JST, DateRange, today_jst
from app.units import PLATFORMS

PREFIX = "sample-"
MARK = "【見本】"

# (接触した広告の順番, 購入の件数)
_JOURNEYS = [
    (["ad_001", "ad_101"], 12),  # Metaの動画で知り、Googleで検索して購入
    (["ad_001", "ad_003"], 8),
    (["ad_102", "ad_003"], 4),  # Googleのディスプレイで知り、Metaのセールで購入
    (["ad_001", "ad_002", "ad_101"], 4),
    (["ad_101"], 6),
    (["ad_002"], 3),
    (["ad_003"], 5),
    (["ad_102"], 2),
    (["ad_001"], 1),
]
SAMPLE_PURCHASES = sum(count for _, count in _JOURNEYS)

# 予算の単位ごとの、名前と1日あたりの広告費。Googleはキャンペーン、Metaは広告セットのID
_SPENDS = {
    "adset_001": ("ブランド動画", 10_000),
    "adset_002": ("商品紹介", 10_000),
    "adset_003": ("期間限定セール", 13_000),
    "camp_101": ("指名検索", 8_000),
    "camp_102": ("ディスプレイ", 9_000),
}


def sample_units() -> list[tuple[str, str, str]]:
    """見本の予算の単位を (媒体, キャンペーンID, 単位のID) で返す。"""
    units = {}
    for source, camp, adset, _, _ in SAMPLE_ADS:
        platform = PLATFORMS[source]
        unit_id = camp if platform == "google" else adset
        units[unit_id] = (platform, camp, unit_id)
    return list(units.values())


def sample_spend() -> list[DailySpend]:
    """見本の広告費。期間を指定しないときの30日間（昨日まで）と、今日の分。"""
    today = today_jst()
    return [
        DailySpend(
            day=today - timedelta(days=ago), platform=platform, unit_id=unit_id, campaign_id=camp,
            name=MARK + _SPENDS[unit_id][0], amount=_SPENDS[unit_id][1],
        )
        for ago in range(DEFAULT_PERIOD_DAYS, -1, -1)
        for platform, camp, unit_id in sample_units()
    ]


def load_sample(session: Session) -> None:
    """見本データを入れる。何度押しても増えないよう、前の見本を消してから入れ直す。"""
    session.exec(delete(Touch).where(Touch.visitor_id.startswith(PREFIX)))
    session.exec(delete(Purchase).where(Purchase.visitor_id.startswith(PREFIX)))

    ads = {ad_id: (source, camp, adset) for source, camp, adset, ad_id, _ in SAMPLE_ADS}
    # 期間を指定しないと昨日までを集計するので、昨日の終わりからさかのぼって購入を並べる
    midnight = as_utc(datetime.combine(today_jst(), time.min, tzinfo=JST))
    paths = [path for path, count in _JOURNEYS for _ in range(count)]
    for n, path in enumerate(paths):
        key = f"{PREFIX}{n:03d}"
        bought_at = midnight - timedelta(hours=3 * n + 1)
        session.add(Purchase(order_id=key, visitor_id=key, purchased_at=bought_at))
        for i, ad_id in enumerate(path):
            source, camp, adset = ads[ad_id]
            session.add(
                Touch(
                    visitor_id=key, source=source, campaign_id=camp, adset_id=adset, ad_id=ad_id,
                    landing_path="/lp", landed_at=bought_at - timedelta(days=len(path) - i),
                )
            )

    for row in sample_spend():
        session.merge(row)
    for platform, _, unit_id in sample_units():
        session.exec(
            delete(CurrentBudget).where(CurrentBudget.platform == platform, CurrentBudget.unit_id == unit_id)
        )
    session.commit()


def count_sample(session: Session, period: DateRange) -> int:
    """期間内の見本の購入数。"""
    dates = session.exec(select(Purchase.purchased_at).where(Purchase.visitor_id.startswith(PREFIX)))
    return sum(period.contains(as_utc(at)) for at in dates)
