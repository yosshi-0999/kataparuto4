"""テーブル定義。日時はすべてタイムゾーン付きのUTCで保存し、表示時に日本時間へ変換する。"""
from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel

from app.contract import Unit
from app.units import make_unit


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


class HasUnit:
    """予算の単位の列（platform、unit_id、campaign_id）を持つテーブルに、単位を取り出す方法を足す。"""

    @property
    def unit(self) -> Unit:
        return make_unit(self.platform, self.unit_id, self.campaign_id)


# 予算を広告ごとに持っていたころの表（adbudget など）とは列が違うので、別の名前の表にする
class UnitSpend(HasUnit, SQLModel, table=True):
    """単位ごとの広告費（円）。一度も適用していない単位では、これを「今の予算」とみなす。"""

    __tablename__ = "unit_spend"

    platform: str = Field(primary_key=True)  # google / meta
    unit_id: str = Field(primary_key=True)  # GoogleはキャンペーンID、Metaは広告セットID
    campaign_id: Optional[str] = None
    amount: int

class DailySpend(HasUnit, SQLModel, table=True):
    """1日ごとの広告費（円）。CSVから取り込む。同じ日と単位は1件だけで、取り込み直すと上書きする。"""

    __tablename__ = "daily_spend"

    day: date = Field(primary_key=True)  # 日本時間の日付
    platform: str = Field(primary_key=True)  # google / meta
    unit_id: str = Field(primary_key=True)  # GoogleはキャンペーンID、Metaは広告セットID
    campaign_id: Optional[str] = None
    name: Optional[str] = None  # キャンペーンか広告セットの名前。CSVで空なら None
    amount: int

class CurrentBudget(HasUnit, SQLModel, table=True):
    """適用したあとの「今の予算」（円）。計測した期間の広告費とは分けて持つ。"""

    __tablename__ = "unit_current_budget"

    platform: str = Field(primary_key=True)
    unit_id: str = Field(primary_key=True)
    campaign_id: Optional[str] = None
    amount: int


class ApplyJob(SQLModel, table=True):
    """適用（または元に戻す操作）1回分の記録。"""

    __tablename__ = "unit_apply_job"

    id: Optional[int] = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)  # 二重適用を防ぐキー
    plan_name: str
    operator: str
    connector: str
    created_at: datetime = Field(default_factory=utcnow)
    reverts_id: Optional[int] = None  # 元に戻す操作のとき、対象の適用の番号
    reverted: bool = False


class ApplyItem(HasUnit, SQLModel, table=True):
    """適用1回の中の、単位ごとの変更と結果。"""

    __tablename__ = "unit_apply_item"

    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: int = Field(index=True, foreign_key="unit_apply_job.id")
    platform: str
    unit_id: str
    campaign_id: Optional[str] = None
    before: int
    after: int
    status: str
    message: str = ""
