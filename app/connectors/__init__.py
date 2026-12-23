"""予算の適用先。環境変数 BUDGET_APPLIER で切り替える（未設定なら csv）。

Adasi.aiにつなぐときは、base.py の BudgetApplier と同じ形のクラスを adasi.py に作り、
下の _APPLIERS に登録する。画面、履歴、元に戻す処理は変えなくてよい。
"""
import os

from app.connectors.base import BudgetApplier, BudgetChange, ChangeResult
from app.connectors.csv_export import CsvExportApplier

_APPLIERS = {"csv": CsvExportApplier}


def get_applier() -> BudgetApplier:
    name = os.getenv("BUDGET_APPLIER", "csv")
    if name not in _APPLIERS:
        raise RuntimeError(f"BUDGET_APPLIER={name} は未対応です。使える値: {', '.join(_APPLIERS)}")
    return _APPLIERS[name]()


__all__ = ["BudgetApplier", "BudgetChange", "ChangeResult", "get_applier"]
