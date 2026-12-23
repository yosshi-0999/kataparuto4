"""予算の適用先が満たす形。"""
from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class BudgetChange:
    source: str
    ad_id: str
    before: int
    after: int
    campaign_id: Optional[str] = None
    adset_id: Optional[str] = None


@dataclass(frozen=True)
class ChangeResult:
    ok: bool
    message: str = ""


class BudgetApplier(Protocol):
    name: str
    updates_platform: bool  # 媒体の実際の予算まで変えるか

    def apply(self, job_key: str, changes: list[BudgetChange]) -> list[ChangeResult]:
        """変更を反映し、changes と同じ順番・同じ件数の結果を返す。

        job_key は適用1回ごとに一意。外部APIでは、二重に反映しないためのキーに使う。
        """
        ...
