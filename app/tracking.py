"""Cookieによる訪問者IDの発行と、広告クリック（接触）の記録。

- 訪問者IDはサーバーのレスポンスで HttpOnly Cookie として発行する。
  JavaScriptで付けるCookieより、Safariの制限（約7日で消える）を受けにくい。
- URLに utm_source が付いたGETリクエストを「接触」として保存する。
- 直前の接触と同じ広告から30分以内にもう一度来た場合（再読み込みなど）は、二重に数えない。
  間に別の広告をはさんだ場合（A → B → A）は、2回目のAも記録する。
"""
import os
import re
import uuid
from datetime import timedelta
from typing import Optional

from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.db import engine
from app.models import Touch, as_utc, utcnow

COOKIE_NAME = "vid"
COOKIE_MAX_AGE = 60 * 60 * 24 * 400  # ブラウザが認める上限の約400日
DEDUP_WINDOW = timedelta(minutes=30)
MAX_PARAM_LEN = 200
UNSET_AD_ID = "(未設定)"
# 接触として数えないパス（管理画面やAPI自体へのアクセス）
SKIP_PREFIXES = ("/admin", "/api", "/static", "/me")

_VID_RE = re.compile(r"^[0-9a-f]{32}$")


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()[:MAX_PARAM_LEN]
    return value or None


def _cookie_secure(request: Request) -> bool:
    env = os.getenv("COOKIE_SECURE")
    if env is not None:
        return env == "1"
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return proto == "https"


def record_touch(
    session: Session,
    visitor_id: str,
    source: str,
    ad_id: Optional[str],
    campaign_id: Optional[str] = None,
    adset_id: Optional[str] = None,
    landing_path: str = "",
) -> Optional[Touch]:
    """接触を1件保存する。重複とみなした場合は None を返す。"""
    source = (_clean(source) or "").lower()
    if not source:
        return None
    ad_id = _clean(ad_id) or UNSET_AD_ID

    last = session.exec(
        select(Touch).where(Touch.visitor_id == visitor_id).order_by(Touch.landed_at.desc(), Touch.id.desc())
    ).first()
    if (
        last
        and (last.source, last.ad_id) == (source, ad_id)
        and as_utc(last.landed_at) >= utcnow() - DEDUP_WINDOW
    ):
        return None

    touch = Touch(
        visitor_id=visitor_id,
        source=source,
        ad_id=ad_id,
        campaign_id=_clean(campaign_id),
        adset_id=_clean(adset_id),
        landing_path=landing_path[:MAX_PARAM_LEN],
    )
    session.add(touch)
    session.commit()
    session.refresh(touch)
    return touch


def _record_from_query(visitor_id: str, params: dict, path: str) -> None:
    with Session(engine) as session:
        record_touch(
            session,
            visitor_id,
            source=params.get("utm_source", ""),
            ad_id=params.get("utm_content"),
            campaign_id=params.get("utm_campaign"),
            adset_id=params.get("utm_term"),
            landing_path=path,
        )


class TrackingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        vid = request.cookies.get(COOKIE_NAME, "")
        if not _VID_RE.match(vid):
            vid = uuid.uuid4().hex
        request.state.visitor_id = vid

        params = request.query_params
        if (
            request.method == "GET"
            and params.get("utm_source")
            and not request.url.path.startswith(SKIP_PREFIXES)
        ):
            await run_in_threadpool(_record_from_query, vid, dict(params), request.url.path)

        response = await call_next(request)
        # 来るたびに有効期限を延ばす
        response.set_cookie(
            COOKIE_NAME,
            vid,
            max_age=COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=_cookie_secure(request),
            path="/",
        )
        return response
