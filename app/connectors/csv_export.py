"""CSV版の適用先。変更を確定するだけで、媒体の予算は変えない。CSVは履歴から何度でも書き出せる。"""
from app.connectors.base import BudgetChange, ChangeResult


class CsvExportApplier:
    name = "csv"
    updates_platform = False

    def apply(self, job_key: str, changes: list[BudgetChange]) -> list[ChangeResult]:
        return [ChangeResult(ok=True, message="媒体には未反映") for _ in changes]
