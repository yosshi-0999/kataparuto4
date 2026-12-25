"""仮のデータ（app/fixtures/）で画面を表示する。DBや計算の処理は使わない。

画面を作るときの確認用。サーバーの処理とつないだら、templates/preview/ を本番の画面に置き換える。
"""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.contract import CASES, PAGES, Shape

FIXTURES = Path(__file__).parent / "fixtures"
SCREEN_LABELS = {"measurement": "計測", "proposal": "提案", "apply": "適用の確認", "error": "エラー"}
CASE_LABELS = {
    "normal": "通常",
    "empty": "データなし",
    "unjudged": "判定不可あり",
    "not_comparable": "比べられる単位が足りない",
    "already_applied": "前に適用した配分がある",
    "revert": "元に戻す",
    "invalid_period": "期間の指定が正しくない",
    "plan_changed": "確認後に内容が変わった",
}


def load_fixture(screen: str, case: str) -> Shape:
    return PAGES[screen].model_validate_json((FIXTURES / f"{screen}_{case}.json").read_text(encoding="utf-8"))


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/admin/preview")
    labels = {"screens": SCREEN_LABELS, "cases": CASE_LABELS, "available": CASES}

    @router.get("", response_class=HTMLResponse)
    def index(request: Request):
        return templates.TemplateResponse(request, "preview/index.html", labels)

    @router.get("/{screen}/{case}", response_class=HTMLResponse)
    def show(request: Request, screen: str, case: str):
        if case not in CASES.get(screen, ()):
            raise HTTPException(status_code=404, detail="その仮のデータはありません")
        return templates.TemplateResponse(
            request, f"preview/{screen}.html", {**labels, "screen": screen, "case": case, "page": load_fixture(screen, case)}
        )

    return router
