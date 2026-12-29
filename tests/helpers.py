"""テストで広告費を用意するための道具。"""
from datetime import date, datetime, time, timedelta

from app.models import as_utc
from app.period import JST, today_jst
from app.spend_csv import COLUMNS


def purchase_time(day: date) -> datetime:
    """その日の昼（日本時間）。"""
    return as_utc(datetime.combine(day, time(12), tzinfo=JST))


def spend_csv(*rows) -> bytes:
    """rows は (日付, 媒体, キャンペーンID, 広告セットID, 名前, 費用)。"""
    lines = [",".join(COLUMNS)]
    for day, platform, campaign, adset, name, amount in rows:
        names = (name, "") if platform == "google" else ("", name)
        lines.append(f"{day},{platform},{campaign},{names[0]},{adset},{names[1]},{amount}")
    return "\n".join(lines).encode()


def upload(client, data: bytes):
    return client.post("/admin/spend", files={"file": ("spend.csv", data, "text/csv")})


def spend_30_days(client, *units):
    """units は (媒体, キャンペーンID, 広告セットID, 1日の費用)。昨日までの30日間、毎日同じ額を取り込む。"""
    days = [today_jst() - timedelta(days=n) for n in range(1, 31)]
    r = upload(client, spend_csv(*[(d, p, c, a, "", amount) for d in days for p, c, a, amount in units]))
    assert r.status_code == 200