"""松竹梅の提案を試すための見本データ（架空）。訪問者IDと注文IDは必ず sample- で始まる。"""
from datetime import datetime, time, timedelta

from sqlmodel import Session, delete, select

from app.ads import SAMPLE_ADS
from app.models import CurrentBudget, Purchase, Touch, UnitSpend, as_utc
from app.period import JST, DateRange, today_jst

PREFIX = "sample-"

# (接触した広告の順番, 購入の件数)
_JOURNEYS = [
    (["ad_001", "ad_003"], 15),
    (["ad_001", "ad_002", "ad_003"], 5),
    (["ad_001", "ad_002"], 10),
    (["ad_001"], 2),
    (["ad_002"], 5),
    (["ad_003"], 6),
]
# 広告セットごとの広告費
_BUDGETS = {"adset_001": 300_000, "adset_002": 300_000, "adset_003": 400_000}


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

    for _, camp, adset, _, _ in SAMPLE_ADS:
        session.merge(UnitSpend(platform="meta", unit_id=adset, campaign_id=camp, amount=_BUDGETS[adset]))
        session.exec(
            delete(CurrentBudget).where(CurrentBudget.platform == "meta", CurrentBudget.unit_id == adset)
        )
    session.commit()


def count_sample(session: Session, period: DateRange) -> int:
    """期間内の見本の購入数。"""
    dates = session.exec(select(Purchase.purchased_at).where(Purchase.visitor_id.startswith(PREFIX)))
    return sum(period.contains(as_utc(at)) for at in dates)