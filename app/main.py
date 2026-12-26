"""インスタ広告クリック計測デモ。

画面
- /lp        ダミー商品ページ（広告の飛び先）
- /thanks    購入完了ページ
- /me        自分の訪問者IDと接触履歴（デモ中の確認用）
- /admin     広告ごとの認知・決め手の集計と、購入ごとの接触の流れ
- /admin/proposal  松竹梅の予算配分の提案
- /admin/apply     選んだ配分の確認と適用
- /admin/history   適用の履歴、CSV書き出し、元に戻す
- /admin/links  テスト用の広告URLを作る
- /admin/preview  仮のデータで画面を表示する（開発用）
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
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlmodel import Session, delete, select

from app.ads import AD_LABELS, SAMPLE_ADS, ad_css
from app.applying import (
    DONE,
    MAX_OPERATOR_LEN,
    ApplyError,
    current_budgets,
    digest,
    items_of,
    plan_changes,
    revert_changes,
    revertable_job,
    run_job,
)
from app.attribution import (
    DEFAULT_LOOKBACK_DAYS,
    PurchaseEvent,
    TouchPoint,
    attribute,
    build_journeys,
)
from app.connectors import get_applier
from app.db import get_session, init_db
from app.models import AdBudget, ApplyItem, ApplyJob, CurrentBudget, Purchase, Touch, as_utc
from app.preview import build_router
from app.proposal import FLOOR_PERCENT, MIN_PURCHASES, AdInput, Proposal, propose
from app.sample_data import count_sample, load_sample
from app.tracking import MAX_PARAM_LEN, TrackingMiddleware, record_touch

JST = timezone(timedelta(hours=9))
MAX_BUDGET = 1_000_000_000  # 1広告あたりの入力の上限（円）
JOURNEYS_SHOWN = 20  # 計測結果に並べる購入の件数
MAX_LOOKBACK_DAYS = 365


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


app.include_router(build_router(templates), dependencies=[Depends(require_admin)])


# ---- 共通の読み込み ----
def lookback_days(lookback: int = DEFAULT_LOOKBACK_DAYS) -> int:
    """どの画面でも引き継ぐルックバックの日数。範囲の外なら、近いほうの端にそろえる。"""
    return max(1, min(lookback, MAX_LOOKBACK_DAYS))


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
def admin(request: Request, lookback: int = Depends(lookback_days), session: Session = Depends(get_session)):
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
def load_proposal(session: Session, lookback: int) -> Proposal:
    results, _ = attribute(load_journeys(session, lookback))
    measured = {(r.source, r.ad_id): r for r in results}
    spends = {(b.source, b.ad_id): b.amount for b in session.exec(select(AdBudget))}
    applied = current_budgets(session)
    # 購入につながっていない広告も、広告費を入力できるように並べる
    touched = {tuple(k) for k in session.exec(select(Touch.source, Touch.ad_id).distinct())}
    ads = []
    for key in sorted(touched | set(spends) | set(applied)):
        r = measured.get(key)
        ads.append(
            AdInput(
                key[0], key[1], spends.get(key), r.total if r else 0.0, r.last_click if r else 0, applied.get(key)
            )
        )
    return propose(ads)


@app.get("/admin/proposal", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_proposal(
    request: Request,
    plan: str = "",
    lookback: int = Depends(lookback_days),
    session: Session = Depends(get_session),
):
    proposal = load_proposal(session, lookback)
    return templates.TemplateResponse(
        request,
        "proposal.html",
        {
            "proposal": proposal,
            "chosen": plan,  # 確認画面から戻ったときに、選んでいた案
            "current_rows": [(j.ad.ad_id, j.ad.budget or 0) for j in proposal.judgements],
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
    lookback: int = Depends(lookback_days),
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
def admin_sample(
    back: str = "", lookback: int = Depends(lookback_days), session: Session = Depends(get_session)
):
    """見本データを入れて、押した画面（計測か提案）に戻る。"""
    load_sample(session)
    path = "/admin" if back == "measurement" else "/admin/proposal"
    return RedirectResponse(f"{path}?lookback={lookback}", status_code=303)


# ---- 適用と履歴 ----
@app.exception_handler(ApplyError)
def apply_error(request: Request, exc: ApplyError):
    try:
        lookback = lookback_days(int(request.query_params.get("lookback", DEFAULT_LOOKBACK_DAYS)))
    except ValueError:
        lookback = DEFAULT_LOOKBACK_DAYS
    return templates.TemplateResponse(
        request,
        "message.html",
        {
            "message": str(exc),
            "reverting": request.url.path.startswith("/admin/history"),
            "lookback": lookback,
        },
        status_code=409,
    )


def find_changes(session: Session, plan_name: str, lookback: int):
    proposal = load_proposal(session, lookback)
    plan = next((p for p in proposal.plans if p.name == plan_name), None)
    if plan is None:
        raise ApplyError("選んだ配分案が見つかりません。計測結果が変わった可能性があります。")
    return proposal, plan_changes(session, plan)


def find_job(session: Session, job_id: int) -> ApplyJob:
    job = session.get(ApplyJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="その番号の適用はありません")
    return job


def confirm_page(request: Request, changes, **context):
    return templates.TemplateResponse(
        request,
        "confirm.html",
        {
            "changes": changes,
            "confirmed": digest(changes),
            "key": uuid.uuid4().hex,
            "updates_platform": get_applier().updates_platform,
            "max_operator": MAX_OPERATOR_LEN,
            **context,
        },
    )


def already_run(session: Session, key: str) -> Optional[ApplyJob]:
    """同じ確認画面からの2回目の送信（ボタンの連打や再読み込み）なら、1回目の適用を返す。"""
    return session.exec(select(ApplyJob).where(ApplyJob.key == key)).first()


def result_page(job: ApplyJob, lookback: int) -> RedirectResponse:
    return RedirectResponse(f"/admin/history?done={job.id}&lookback={lookback}", status_code=303)


@app.get("/admin/apply", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_apply_confirm(
    request: Request, plan: str, lookback: int = Depends(lookback_days), session: Session = Depends(get_session)
):
    proposal, changes = find_changes(session, plan, lookback)
    return confirm_page(
        request,
        changes,
        heading=f"「{plan}」を適用しますか",
        action=f"/admin/apply?lookback={lookback}",
        back=f"/admin/proposal?{urlencode({'lookback': lookback, 'plan': plan})}",
        submit_label="適用",
        lookback=lookback,
        plan_name=plan,
        already_applied=proposal.already_applied,
    )


@app.post("/admin/apply", dependencies=[Depends(require_admin)])
def admin_apply(
    plan: str = Form(),
    key: str = Form(max_length=64),
    confirmed: str = Form(),
    operator: str = Form(""),
    lookback: int = Depends(lookback_days),
    session: Session = Depends(get_session),
):
    job = already_run(session, key)
    if job is None:
        _, changes = find_changes(session, plan, lookback)
        job = run_job(session, get_applier(), key, operator, plan, changes, confirmed)
    return result_page(job, lookback)


@app.get("/admin/history", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_history(
    request: Request,
    done: Optional[int] = None,
    lookback: int = Depends(lookback_days),
    session: Session = Depends(get_session),
):
    """適用の履歴。done は今終わった適用の番号で、付いていれば結果を上に表示する。"""
    done_job = session.get(ApplyJob, done) if done is not None else None
    done_items = items_of(session, done_job) if done_job else []
    jobs = session.exec(select(ApplyJob).order_by(ApplyJob.id.desc())).all()
    latest = revertable_job(session)
    return templates.TemplateResponse(
        request,
        "history.html",
        {
            "history": [{"job": j, "changes": items_of(session, j)} for j in jobs],
            "revertable_id": latest.id if latest else None,
            "done": done_job,
            "done_ok": sum(i.status == DONE for i in done_items),
            "done_total": len(done_items),
            "lookback": lookback,
        },
    )


@app.get("/admin/history/{job_id}.csv", dependencies=[Depends(require_admin)])
def admin_history_csv(job_id: int, session: Session = Depends(get_session)):
    job = find_job(session, job_id)
    return csv_response(
        f"budget_changes_{job.id}.csv",
        ["媒体", "キャンペーンID", "広告セットID", "広告ID", "変更前の予算", "変更後の予算", "差", "結果", "補足"],
        [
            [i.source, i.campaign_id or "", i.adset_id or "", i.ad_id, i.before, i.after, i.after - i.before, i.status, i.message]
            for i in items_of(session, job)
        ],
    )


@app.get("/admin/history/{job_id}/revert", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_revert_confirm(
    request: Request, job_id: int, lookback: int = Depends(lookback_days), session: Session = Depends(get_session)
):
    job = find_job(session, job_id)
    return confirm_page(
        request,
        revert_changes(session, job),
        heading=f"「{job.plan_name}」を適用する前の予算に戻しますか",
        action=f"/admin/history/{job.id}/revert?lookback={lookback}",
        back=f"/admin/history?lookback={lookback}",
        submit_label="元に戻す",
        lookback=lookback,
    )


@app.post("/admin/history/{job_id}/revert", dependencies=[Depends(require_admin)])
def admin_revert(
    job_id: int,
    key: str = Form(max_length=64),
    confirmed: str = Form(),
    operator: str = Form(""),
    lookback: int = Depends(lookback_days),
    session: Session = Depends(get_session),
):
    job = already_run(session, key)
    if job is None:
        target = find_job(session, job_id)
        changes = revert_changes(session, target)
        job = run_job(
            session, get_applier(), key, operator, target.plan_name, changes, confirmed, reverts=target
        )
    return result_page(job, lookback)


@app.get("/admin/links", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_links(request: Request, lookback: int = Depends(lookback_days)):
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
        request, "links.html", {"links": links, "base": base, "meta_template": meta_template, "lookback": lookback}
    )


def csv_safe(value):
    """広告IDなどはURLから入る値なので、Excelで数式として動かないようにする。"""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def csv_response(filename: str, header: list[str], rows: list[list]) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows([csv_safe(v) for v in row] for row in rows)
    data = "\ufeff" + buf.getvalue()  # Excelで文字化けしないようBOMを付ける
    return StreamingResponse(
        iter([data]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/admin/export.csv", dependencies=[Depends(require_admin)])
def admin_export(lookback: int = Depends(lookback_days), session: Session = Depends(get_session)):
    """要件の取り込み形式（購入ID、接触日時、媒体、広告ID）で書き出す。"""
    return csv_response(
        "touch_history.csv",
        ["購入ID", "接触日時", "媒体", "広告ID", "キャンペーンID", "広告セットID"],
        [
            [j.purchase.purchase_id, to_jst(t.at).isoformat(timespec="seconds"),
             t.source, t.ad_id, t.campaign_id or "", t.adset_id or ""]
            for j in load_journeys(session, lookback)
            for t in j.touches
        ],
    )


@app.post("/admin/reset", dependencies=[Depends(require_admin)])
def admin_reset(lookback: int = Depends(lookback_days), session: Session = Depends(get_session)):
    for table in (Touch, Purchase, AdBudget, CurrentBudget, ApplyItem, ApplyJob):
        session.exec(delete(table))
    session.commit()
    return RedirectResponse(f"/admin?lookback={lookback}", status_code=303)
