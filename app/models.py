"""テーブル定義。日時はすべてタイムゾーン付きのUTCで保存し、表示時に日本時間へ変換する。"""
from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime) -> datetime:
    """DBによってはタイムゾーン情報が落ちて返るので、UTCとして付け直す。"""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class Touch(SQLModel, table=True):
    """広告クリックでサイトに来た記録（＝接触）。"""

    id: Optional[int] = Field(default=None, primary_key=True)
    visitor_id: str = Field(index=True)
    source: str = Field(index=True)  # 媒体 (utm_source) 例: instagram
    campaign_id: Optional[str] = None  # utm_campaign
    adset_id: Optional[str] = None  # utm_term（Metaの広告セットID）
    ad_id: str = Field(index=True)  # utm_content（広告ID）
    landing_path: str = ""
    landed_at: datetime = Field(default_factory=utcnow, index=True)


class Purchase(SQLModel, table=True):
    """購入の記録。"""

    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: str = Field(index=True, unique=True)
    visitor_id: str = Field(index=True)
    purchased_at: datetime = Field(default_factory=utcnow, index=True)


class AdBudget(SQLModel, table=True):
    """広告ごとの広告費（円）。デモでは、これを「今の予算」として扱う。"""

    source: str = Field(primary_key=True)
    ad_id: str = Field(primary_key=True)
    amount: int
