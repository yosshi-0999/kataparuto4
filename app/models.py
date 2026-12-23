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
    """広告ごとの広告費（円）。一度も適用していない広告では、これを「今の予算」とみなす。"""

    source: str = Field(primary_key=True)
    ad_id: str = Field(primary_key=True)
    amount: int


class CurrentBudget(SQLModel, table=True):
    """適用したあとの「今の予算」（円）。計測した期間の広告費とは分けて持つ。"""

    source: str = Field(primary_key=True)
    ad_id: str = Field(primary_key=True)
    amount: int


class ApplyJob(SQLModel, table=True):
    """適用（または元に戻す操作）1回分の記録。"""

    id: Optional[int] = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)  # 二重適用を防ぐキー
    plan_name: str
    operator: str
    connector: str
    created_at: datetime = Field(default_factory=utcnow)
    reverts_id: Optional[int] = None  # 元に戻す操作のとき、対象の適用の番号
    reverted: bool = False


class ApplyItem(SQLModel, table=True):
    """適用1回の中の、広告ごとの変更と結果。"""

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(index=True, foreign_key="applyjob.id")
    source: str
    ad_id: str
    campaign_id: Optional[str] = None
    adset_id: Optional[str] = None
    before: int
    after: int
    status: str
    message: str = ""
