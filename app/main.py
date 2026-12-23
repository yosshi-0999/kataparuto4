"""インスタ広告クリック計測デモ。

画面
- /lp        ダミー商品ページ（広告の飛び先）
- /thanks    購入完了ページ
- /me        自分の訪問者IDと接触履歴（デモ中の確認用）
- /admin     広告ごとの認知・決め手の集計と、購入ごとの接触の流れ
- /admin/proposal  松竹梅の予算配分の提案
- /admin/links  テスト用の広告URLを作る
"""
import csv
import io
import os
import secrets
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlmodel import Session, delete, select

from app.ads import AD_LABELS, SAMPLE_ADS, ad_css
from app.attribution import (
    DEFAULT_LOOKBACK_DAYS,
    PurchaseEvent,
    TouchPoint,
    attribute,
    build_journeys,
)
from app.db import get_session, init_db
from app.models import AdBudget, Purchase, Touch, as_utc
from app.proposal import FLOOR_PERCENT, MIN_PURCHASES, AdInput, propose
from app.sample_data import count_sample, load_sample
from app.tracking import MAX_PARAM_LEN, TrackingMiddleware, record_touch

JST = timezone(timedelta(hours=9))
MAX_BUDGET = 1_000_000_000  # 1広告あたりの入力の上限（円）
JOURNEYS_SHOWN = 20  # 計測結果に並べる購入の件数


def to_jst(dt: Optional[datetime]) -> Optional[datetime]:
    return as_utc(dt).astimezone(JST) if dt else None


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="広告クリック計測デモ", lifespan=lifespan)
app.add_middleware(TrackingMiddleware)

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["jst"] = lambda dt: to_jst(dt).strftime("%m/%d %H:%M:%S") if dt else ""
templates.env.filters["ad_css"] = ad_css
templates.env.filters["yen"] = lambda v: "―" if v is None else f"{v:,.0f}円"
templates.env.filters["num"] = lambda v: f"{v:g}"


# ---- 管理画面の簡易パスワード（環境変数 ADMIN_PASSWORD を設定したときだけ有効） ----
_basic = HTTPBasic(auto_error=False)


def require_admin(credentials: Optional[HTTPBasicCredentials] = Depends(_basic)) -> None:
    password = os.getenv("ADMIN_PASSWORD")
    if not password:
        return
    if credentials is None or not secrets.compare_digest(credentials.password, password):
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Basic"})


# ---- 共通の読み込み ----
def _to_point(t: Touch) -> TouchPoint:
    return TouchPoint(
        at=as_utc(t.landed_at), source=t.source, ad_id=t.ad_id, campaign_id=t.campaign_id, adset_id=t.adset_id
    )


def load_journeys(session: Session, lookback_days: int):
    touches_by_visitor: dict[str, list[TouchPoint]] = defaultdict(list)
    for t in session.exec(select(Touch)):
        touches_by_visitor[t.visitor_id].append(_to_point(t))
    purchases = [
        PurchaseEvent(purchase_id=p.order_id, visitor_id=p.visitor_id, at=as_utc(p.purchased_at))
        for p in session.exec(select(Purchase))
    ]
    return build_journeys(touches_by_visitor, purchases, lookback_days)


# ---- 購入者側の画面 ----
@app.get("/")
def root():
    return RedirectResponse("/lp")


@app.get("/lp", response_class=HTMLResponse)
def lp(request: Request, utm_content: str = ""):
    ad_id = utm_content.strip()[:MAX_PARAM_LEN]
    return templates.TemplateResponse(
        request, "lp.html", {"ad_id": ad_id, "ad_label": AD_LABELS.get(ad_id, "")}
    )


@app.post("/buy")
def buy(request: Request, session: Session = Depends(get_session)):
    order_id = uuid.uuid4().hex[:12]
    session.add(Purchase(order_id=order_id, visitor_id=request.state.visitor_id))
    session.commit()
    return RedirectResponse(f"/thanks?order={order_id}", status_code=303)


@app.get("/thanks", response_class=HTMLResponse)
def thanks(request: Request, order: str = ""):
    return templates.TemplateResponse(request, "thanks.html", {"order": order})


@app.get("/me", response_class=HTMLResponse)
def me(request: Request, session: Session = Depends(get_session)):
    vid = request.state.visitor_id
    touches = session.exec(select(Touch).where(Touch.visitor_id == vid).order_by(Touch.landed_at)).all()
    purchases = session.exec(
        select(Purchase).where(Purchase.visitor_id == vid).order_by(Purchase.purchased_at)
    ).all()
    return templates.TemplateResponse(
        request, "me.html", {"vid": vid, "touches": touches, "purchases": purchases}
    )


# ---- 計測API（あとで他社サイトにJavaScriptタグを入れるとき用） ----
class TouchIn(BaseModel):
    source: str
    ad_id: Optional[str] = None
    campaign_id: Optional[str] = None
    adset_id: Optional[str] = None
    landing_path: str = ""


@app.post("/api/touch")
def api_touch(body: TouchIn, request: Request, session: Session = Depends(get_session)):
    touch = record_touch(
        session,
        request.state.visitor_id,
        source=body.source,
        ad_id=body.ad_id,
        campaign_id=body.campaign_id,
        adset_id=body.adset_id,
        landing_path=body.landing_path,
    )
    return {"recorded": touch is not None}


# ---- 管理画面 ----
@app.get("/admin", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin(request: Request, lookback: int = DEFAULT_LOOKBACK_DAYS, session: Session = Depends(get_session)):
    lookback = max(1, min(lookback, 365))
    journeys = load_journeys(session, lookback)
    results, no_touch = attribute(journeys)
    touch_count = len(session.exec(select(Touch.id)).all())
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "journeys": journeys[:JOURNEYS_SHOWN],
            "sample_count": count_sample(session),
            "results": results,
            "no_touch": no_touch,
            "purchase_count": len(journeys),
            "touch_count": touch_count,
            "lookback": lookback,
        },
    )


# ---- 松竹梅の提案 ----
@app.get("/admin/proposal", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_proposal(
    request: Request, lookback: int = DEFAULT_LOOKBACK_DAYS, session: Session = Depends(get_session)
):
    lookback = max(1, min(lookback, 365))
    results, _ = attribute(load_journeys(session, lookback))
    measured = {(r.source, r.ad_id): r for r in results}
    budgets = {(b.source, b.ad_id): b.amount for b in session.exec(select(AdBudget))}
    # 購入につながっていない広告も、広告費を入力できるように並べる
    touched = set(session.exec(select(Touch.source, Touch.ad_id).distinct()).all())
    ads = []
    for key in sorted({tuple(k) for k in touched} | set(budgets)):
        r = measured.get(key)
        ads.append(
            AdInput(key[0], key[1], budgets.get(key), r.total if r else 0.0, r.last_click if r else 0)
        )
    proposal = propose(ads)
    return templates.TemplateResponse(
        request,
        "proposal.html",
        {
            "proposal": proposal,
            "current_rows": [(a.ad_id, a.budget or 0) for a in ads],
            "plan_rows": {p.name: [(r.ad.ad_id, r.new_budget) for r in p.rows] for p in proposal.plans},
            "sample_count": count_sample(session),
            "lookback": lookback,
            "floor": FLOOR_PERCENT,
            "min_purchases": MIN_PURCHASES,
            "max_budget": MAX_BUDGET,
        },
    )


@app.post("/admin/budgets", dependencies=[Depends(require_admin)])
def admin_budgets(
    source: list[str] = Form(),
    ad_id: list[str] = Form(),
    amount: list[str] = Form(),
    lookback: int = DEFAULT_LOOKBACK_DAYS,
    session: Session = Depends(get_session),
):
    """広告費を保存する。空欄にした広告は未入力に戻す。"""
    if not len(source) == len(ad_id) == len(amount):
        raise HTTPException(status_code=400, detail="入力の数が合いません")
    for src, ad, raw in zip(source, ad_id, amount):
        raw = raw.strip()
        if not raw:
            session.exec(delete(AdBudget).where(AdBudget.source == src, AdBudget.ad_id == ad))
            continue
        if not (raw.isascii() and raw.isdigit() and len(raw) <= 10 and int(raw) <= MAX_BUDGET):
            raise HTTPException(status_code=400, detail=f"広告費は0〜{MAX_BUDGET:,}の整数で入力してください")
        session.merge(AdBudget(source=src, ad_id=ad, amount=int(raw)))
    session.commit()
    return RedirectResponse(f"/admin/proposal?lookback={lookback}", status_code=303)


@app.post("/admin/sample", dependencies=[Depends(require_admin)])
def admin_sample(session: Session = Depends(get_session)):
    load_sample(session)
    return RedirectResponse("/admin/proposal", status_code=303)


@app.get("/admin/links", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_links(request: Request):
    base = str(request.base_url).rstrip("/")
    if request.headers.get("x-forwarded-proto") == "https":
        base = base.replace("http://", "https://", 1)
    links = [
        {
            "ad_id": ad,
            "label": label,
            "url": f"{base}/lp?utm_source={src}&utm_campaign={camp}&utm_term={adset}&utm_content={ad}",
        }
        for src, camp, adset, ad, label in SAMPLE_ADS
    ]
    meta_template = (
        "utm_source=instagram&utm_campaign={{campaign.id}}&utm_term={{adset.id}}&utm_content={{ad.id}}"
    )
    return templates.TemplateResponse(
        request, "links.html", {"links": links, "base": base, "meta_template": meta_template}
    )


@app.get("/admin/export.csv", dependencies=[Depends(require_admin)])
def admin_export(lookback: int = DEFAULT_LOOKBACK_DAYS, session: Session = Depends(get_session)):
    """要件の取り込み形式（購入ID、接触日時、媒体、広告ID）で書き出す。"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["購入ID", "接触日時", "媒体", "広告ID", "キャンペーンID", "広告セットID"])
    for j in load_journeys(session, lookback):
        for t in j.touches:
            writer.writerow(
                [j.purchase.purchase_id, to_jst(t.at).isoformat(timespec="seconds"),
                 t.source, t.ad_id, t.campaign_id or "", t.adset_id or ""]
            )
    data = "\ufeff" + buf.getvalue()  # Excelで文字化けしないようBOMを付ける
    return StreamingResponse(
        iter([data]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="touch_history.csv"'},
    )


@app.post("/admin/reset", dependencies=[Depends(require_admin)])
def admin_reset(session: Session = Depends(get_session)):
    session.exec(delete(Touch))
    session.exec(delete(Purchase))
    session.exec(delete(AdBudget))
    session.commit()
    return RedirectResponse("/admin", status_code=303)
