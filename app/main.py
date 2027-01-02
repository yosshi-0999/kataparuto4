"""インスタ広告クリック計測デモ。

画面
- /lp        ダミー商品ページ（広告の飛び先）
- /thanks    購入完了ページ
- /me        自分の訪問者IDと接触履歴（デモ中の確認用）
- /admin     広告ごとの認知・決め手の集計と、購入ごとの接触の流れ
- /admin/proposal  松竹梅の予算配分の提案
- /admin/spend     広告費CSVの取り込みと、見本のCSV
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
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlmodel import Session, delete, func, select

from app.ads import AD_LABELS, SAMPLE_ADS, ad_css
from app.applying import (
    DONE,
    FAILED,
    MAX_OPERATOR_LEN,
    WAITING,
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
from app.contract import HistoryItem, HistoryJob, HistoryPage, Period, SpendImportError, SpendImportPage, Unit
from app.db import get_session, init_db
from app.models import ApplyItem, ApplyJob, CurrentBudget, DailySpend, Purchase, Touch, as_utc
from app.period import JST, DateRange, PeriodError, parse_period, today_jst
from app.preview import build_router
from app.proposal import FLOOR_PERCENT, MIN_PURCHASES, Proposal, UnitInput, propose
from app.sample_data import count_sample, load_sample, sample_spend
from app.spend import summarize
from app.spend_csv import COLUMNS, MAX_BYTES, SpendRow, parse_spend_csv
from app.tracking import MAX_PARAM_LEN, TrackingMiddleware, record_touch
from app.units import UnitCount, collect_units, count_by_unit, make_unit, unit_for, with_name

ERRORS_SHOWN = 100  # CSVの間違いを画面に渡す件数の上限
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


app.include_router(build_router(templates), dependencies=[Depends(require_admin)])


# ---- 共通の読み込み ----
def _to_point(t: Touch) -> TouchPoint:
    return TouchPoint(
        at=as_utc(t.landed_at), source=t.source, ad_id=t.ad_id, campaign_id=t.campaign_id, adset_id=t.adset_id
    )


@dataclass(frozen=True)
class View:
    """画面で選んだ集計の条件。どの画面にも同じURLの指定で渡す。"""

    period: DateRange
    lookback: int

    @property
    def query(self) -> str:
        return f"start={self.period.start}&end={self.period.end}&lookback={self.lookback}"


def get_view(start: str = "", end: str = "", lookback: int = DEFAULT_LOOKBACK_DAYS) -> View:
    return View(parse_period(start, end, today_jst()), max(1, min(lookback, 365)))


def view_or_default(request: Request) -> View:
    """エラーの画面で使う集計の条件。URLの指定が正しくない項目は、初めの値に戻す。"""
    params = request.query_params
    try:
        lookback = int(params.get("lookback", DEFAULT_LOOKBACK_DAYS))
    except ValueError:
        lookback = DEFAULT_LOOKBACK_DAYS
    try:
        return get_view(params.get("start", ""), params.get("end", ""), lookback)
    except PeriodError:
        return get_view(lookback=lookback)


def load_journeys(session: Session, view: View):
    touches_by_visitor: dict[str, list[TouchPoint]] = defaultdict(list)
    for t in session.exec(select(Touch)):
        touches_by_visitor[t.visitor_id].append(_to_point(t))
    purchases = [
        PurchaseEvent(purchase_id=p.order_id, visitor_id=p.visitor_id, at=as_utc(p.purchased_at))
        for p in session.exec(select(Purchase))
    ]
    # 先に期間で絞ると「前回の購入」が分からなくなるので、全部の購入で流れを作ってから絞る
    journeys = build_journeys(touches_by_visitor, purchases, view.lookback)
    return [j for j in journeys if view.period.contains(j.purchase.at)]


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
def admin(request: Request, view: View = Depends(get_view), session: Session = Depends(get_session)):
    journeys = load_journeys(session, view)
    results, no_touch = attribute(journeys)
    known = known_units(session)
    touch_count = sum(view.period.contains(as_utc(at)) for at in session.exec(select(Touch.landed_at)))
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "journeys": journeys[:JOURNEYS_SHOWN],
            "sample_count": count_sample(session, view.period),
            "results": results,
            "proposal": load_proposal(session, view, journeys)[0],
            "units": [replace(c, unit=with_name(c.unit, known)) for c in count_by_unit(journeys)],
            "no_touch": no_touch,
            "purchase_count": len(journeys),
            "touch_count": touch_count,
            "view": view,
        },
    )


# ---- 松竹梅の提案 ----
def known_units(session: Session) -> dict[str, Unit]:
    """クリック、広告費、今の予算のどれかに記録がある単位。購入につながっていない単位も含む。"""
    columns = (DailySpend.platform, DailySpend.unit_id, DailySpend.campaign_id, DailySpend.name)
    spent = session.exec(select(*columns).group_by(*columns).order_by(func.max(DailySpend.day)))
    saved = [make_unit(*row) for row in spent] + [b.unit for b in session.exec(select(CurrentBudget))]
    clicked = session.exec(
        select(Touch.source, Touch.campaign_id, Touch.adset_id)
        .group_by(Touch.source, Touch.campaign_id, Touch.adset_id)
        .order_by(func.max(Touch.landed_at))
    )
    return collect_units(saved + [unit_for(*row) for row in clicked])


def load_proposal(session: Session, view: View, journeys=None) -> tuple[Proposal, dict[str, UnitCount]]:
    """松竹梅の提案と、単位ごとの件数（中の広告の内訳を含む）を返す。journeys は、読み込み済みなら渡す。"""
    counts = {c.unit.key: c for c in count_by_unit(load_journeys(session, view) if journeys is None else journeys)}
    period = view.period
    rows = session.exec(select(DailySpend).where(DailySpend.day >= period.start, DailySpend.day <= period.end))
    spends = summarize(((r.unit.key, r.day, r.amount) for r in rows), period)
    applied = current_budgets(session)
    items = []
    for key, unit in known_units(session).items():
        c, spend = counts.get(key), spends.get(key)
        items.append(
            UnitInput(
                unit, spend.total if spend else None, c.credited if c else 0.0, c.last_click if c else 0,
                applied.get(key), period.days, spend.missing if spend else (),
                c.awareness if c else 0.0,
            )
        )
    return propose(sorted(items, key=lambda i: (-i.purchases, i.unit.key))), counts


@app.get("/admin/proposal", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_proposal(
    request: Request, plan: str = "", view: View = Depends(get_view), session: Session = Depends(get_session)
):
    proposal, counts = load_proposal(session, view)

    def label(unit: Unit) -> tuple[str, str]:
        """帯グラフの (色を決めるID, 表示する名前)。"""
        return unit.unit_id, unit.name or unit.unit_id

    return templates.TemplateResponse(
        request,
        "proposal.html",
        {
            "proposal": proposal,
            "chosen": plan,  # 確認画面から戻ったときに、選んでいた案
            "counts": counts,
            "current_rows": [(*label(j.item.unit), j.item.budget or 0) for j in proposal.judgements],
            "plan_rows": {p.name: [(*label(r.item.unit), r.new_budget) for r in p.rows] for p in proposal.plans},
            "sample_count": count_sample(session, view.period),
            "view": view,
            "floor": FLOOR_PERCENT,
            "min_purchases": MIN_PURCHASES,
        },
    )


# ---- 広告費CSVの取り込み ----
def save_spend(session: Session, rows: list[SpendRow]) -> None:
    """日ごとの広告費を保存する。同じ日と単位の記録があれば上書きする。"""
    days = [r.day for r in rows]
    saved = session.exec(select(DailySpend).where(DailySpend.day >= min(days), DailySpend.day <= max(days)))
    found = {(s.day, s.platform, s.unit_id): s for s in saved}
    for r in rows:
        spend = found.get((r.day, r.platform, r.unit_id)) or DailySpend(day=r.day, platform=r.platform, unit_id=r.unit_id)
        spend.campaign_id, spend.name, spend.amount = r.campaign_id, r.name, r.amount
        session.add(spend)
    session.commit()


@app.post("/admin/spend", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_spend(
    request: Request, file: UploadFile = File(), view: View = Depends(get_view), session: Session = Depends(get_session)
):
    """広告費CSVを取り込む。1つでも間違いがあれば、1行も保存しない。"""
    result = parse_spend_csv(file.file.read(MAX_BYTES + 1))  # 大きすぎるファイルは、上限を超えた分まで読まない
    period = None
    if result.rows:
        save_spend(session, result.rows)
        days = DateRange(min(r.day for r in result.rows), max(r.day for r in result.rows))
        period = Period(start=days.start, end=days.end, days=days.days)
        view = replace(view, period=days)  # 続きの画面は、取り込んだ期間で開く
    page = SpendImportPage(
        saved_rows=len(result.rows),
        unit_count=len({(r.platform, r.unit_id) for r in result.rows}),
        period=period,
        error_count=len(result.errors),
        errors=[SpendImportError(line=e.line, message=e.message) for e in result.errors[:ERRORS_SHOWN]],
    )
    return templates.TemplateResponse(
        request, "spend_result.html", {"page": page, "view": view}, status_code=400 if result.errors else 200
    )


@app.get("/admin/spend/sample.csv", dependencies=[Depends(require_admin)])
def admin_spend_sample():
    """見本の広告費CSV。金額は「見本データを入れる」と同じ。"""
    return csv_response(
        "spend_sample.csv",
        COLUMNS,
        [[s.day.isoformat(), s.platform, s.campaign_id, "", s.unit_id, s.name, s.amount] for s in sample_spend()],
    )


@app.post("/admin/sample", dependencies=[Depends(require_admin)])
def admin_sample(back: str = "", view: View = Depends(view_or_default), session: Session = Depends(get_session)):
    """見本データを入れて、押した画面（計測か提案）に戻る。期間は、見本の日付が入る初めの30日間に戻す。"""
    load_sample(session)
    path = "/admin" if back == "measurement" else "/admin/proposal"
    return RedirectResponse(f"{path}?lookback={view.lookback}", status_code=303)


# ---- 適用と履歴 ----
@app.exception_handler(PeriodError)
def period_error(request: Request, exc: PeriodError):
    return templates.TemplateResponse(
        request,
        "message.html",
        {"kind": "period", "message": str(exc), "view": view_or_default(request)},
        status_code=400,
    )


@app.exception_handler(ApplyError)
def apply_error(request: Request, exc: ApplyError):
    kind = "revert" if request.url.path.startswith("/admin/history") else "apply"
    return templates.TemplateResponse(
        request,
        "message.html",
        {"kind": kind, "message": str(exc), "view": view_or_default(request)},
        status_code=409,
    )


def find_plan(session: Session, plan_name: str, view: View):
    proposal, _ = load_proposal(session, view)
    plan = next((p for p in proposal.plans if p.name == plan_name), None)
    if plan is None:
        raise ApplyError("選んだ配分案が見つかりません。計測結果が変わった可能性があります。")
    return proposal, plan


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


def result_page(job: ApplyJob, view: View) -> RedirectResponse:
    return RedirectResponse(f"/admin/history?done={job.id}&{view.query}", status_code=303)


@app.get("/admin/apply", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_apply_confirm(
    request: Request, plan: str, view: View = Depends(get_view), session: Session = Depends(get_session)
):
    proposal, chosen = find_plan(session, plan, view)
    return confirm_page(
        request,
        plan_changes(chosen),
        reasons={r.item.unit.key: r.reason for r in chosen.rows},
        unchanged=[r for r in chosen.rows if not r.diff],
        heading=f"「{plan}」を適用しますか",
        action=f"/admin/apply?{view.query}",
        back=f"/admin/proposal?{view.query}&{urlencode({'plan': plan})}",
        submit_label="適用",
        view=view,
        plan_name=plan,
        already_applied=proposal.already_applied,
    )


@app.post("/admin/apply", dependencies=[Depends(require_admin)])
def admin_apply(
    plan: str = Form(),
    key: str = Form(max_length=64),
    confirmed: str = Form(),
    operator: str = Form(""),
    view: View = Depends(get_view),
    session: Session = Depends(get_session),
):
    job = already_run(session, key)
    if job is None:
        _, chosen = find_plan(session, plan, view)
        job = run_job(session, get_applier(), key, operator, plan, plan_changes(chosen), confirmed)
    return result_page(job, view)


@app.get("/admin/history", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_history(
    request: Request,
    done: Optional[int] = None,
    view: View = Depends(get_view),
    session: Session = Depends(get_session),
):
    """適用の履歴。done は今終わった適用の番号で、付いていれば結果を上に表示する。"""
    jobs = session.exec(select(ApplyJob).order_by(ApplyJob.id.desc())).all()
    latest = revertable_job(session)
    known = known_units(session)
    codes = {DONE: "done", FAILED: "failed", WAITING: "waiting"}
    page = HistoryPage(
        jobs=[
            HistoryJob(
                id=j.id, created_at=to_jst(j.created_at), operator=j.operator, plan_name=j.plan_name,
                connector=j.connector, reverts_id=j.reverts_id, reverted=j.reverted,
                revertable=latest is not None and j.id == latest.id,
                items=[
                    HistoryItem(
                        unit=with_name(i.unit, known), before=i.before, after=i.after, diff=i.after - i.before,
                        status=codes[i.status], message=i.message,
                    )
                    for i in items_of(session, j)
                ],
            )
            for j in jobs
        ]
    )
    done_job = next((j for j in page.jobs if j.id == done), None)
    return templates.TemplateResponse(request, "history.html", {"page": page, "done": done_job, "view": view})


@app.get("/admin/history/{job_id}.csv", dependencies=[Depends(require_admin)])
def admin_history_csv(job_id: int, session: Session = Depends(get_session)):
    job = find_job(session, job_id)
    return csv_response(
        f"budget_changes_{job.id}.csv",
        ["媒体", "予算の単位", "キャンペーンID", "広告セットID",
         "変更前の予算（1日）", "変更後の予算（1日）", "差", "結果", "補足"],
        [
            [
                *(("Google", "キャンペーン", i.unit_id, "") if i.platform == "google"
                  else ("Meta", "広告セット", i.campaign_id or "", i.unit_id)),
                i.before, i.after, i.after - i.before, i.status, i.message,
            ]
            for i in items_of(session, job)
        ],
    )


@app.get("/admin/history/{job_id}/revert", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_revert_confirm(
    request: Request, job_id: int, view: View = Depends(get_view), session: Session = Depends(get_session)
):
    job = find_job(session, job_id)
    known = known_units(session)
    return confirm_page(
        request,
        [replace(c, unit=with_name(c.unit, known)) for c in revert_changes(session, job)],
        heading=f"「{job.plan_name}」を適用する前の予算に戻しますか",
        action=f"/admin/history/{job.id}/revert?{view.query}",
        back=f"/admin/history?{view.query}",
        submit_label="元に戻す",
        view=view,
    )


@app.post("/admin/history/{job_id}/revert", dependencies=[Depends(require_admin)])
def admin_revert(
    job_id: int,
    key: str = Form(max_length=64),
    confirmed: str = Form(),
    operator: str = Form(""),
    view: View = Depends(get_view),
    session: Session = Depends(get_session),
):
    job = already_run(session, key)
    if job is None:
        target = find_job(session, job_id)
        changes = revert_changes(session, target)
        job = run_job(
            session, get_applier(), key, operator, target.plan_name, changes, confirmed, reverts=target
        )
    return result_page(job, view)


@app.get("/admin/links", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def admin_links(request: Request, view: View = Depends(get_view)):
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
    today = today_jst()  # 期間は、指定しないと昨日までになる。今試した分が見えるよう、今日までに延ばす
    with_today = replace(view, period=DateRange(min(view.period.start, today), today))
    return templates.TemplateResponse(
        request,
        "links.html",
        {"links": links, "base": base, "meta_template": meta_template, "view": view, "with_today": with_today},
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
def admin_export(view: View = Depends(get_view), session: Session = Depends(get_session)):
    """要件の取り込み形式（購入ID、接触日時、媒体、広告ID）で書き出す。"""
    return csv_response(
        "touch_history.csv",
        ["購入ID", "接触日時", "媒体", "広告ID", "キャンペーンID", "広告セットID"],
        [
            [j.purchase.purchase_id, to_jst(t.at).isoformat(timespec="seconds"),
             t.source, t.ad_id, t.campaign_id or "", t.adset_id or ""]
            for j in load_journeys(session, view)
            for t in j.touches
        ],
    )


@app.post("/admin/reset", dependencies=[Depends(require_admin)])
def admin_reset(view: View = Depends(get_view), session: Session = Depends(get_session)):
    for table in (Touch, Purchase, DailySpend, CurrentBudget, ApplyItem, ApplyJob):
        session.exec(delete(table))
    session.commit()
    return RedirectResponse(f"/admin?{view.query}", status_code=303)