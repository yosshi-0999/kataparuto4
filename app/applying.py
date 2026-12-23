"""選んだ配分の適用、履歴、元に戻す処理。

- 適用の前に必ず確認画面を通す。確認した内容と、適用する時点の内容が違えば適用しない
- 適用は1回ごとに ApplyJob、広告ごとに ApplyItem として残す
- 成功した広告だけ「今の予算」を更新する。一部が失敗しても、ほかの広告の結果は残る
- 元に戻せるのは、まだ戻していない適用のうち最も新しいもの。古いものは新しい順に戻す
"""
import hashlib
import json
import logging
from typing import Optional

from sqlmodel import Session, select

from app.connectors import BudgetApplier, BudgetChange, ChangeResult
from app.models import ApplyItem, ApplyJob, CurrentBudget, Touch
from app.proposal import Plan

MAX_OPERATOR_LEN = 50
WAITING, DONE, FAILED = "待ち", "成功", "失敗"

log = logging.getLogger(__name__)


class ApplyError(Exception):
    """適用できない理由を、利用者に見せる文で持つ。"""


def current_budgets(session: Session) -> dict[tuple[str, str], int]:
    return {(b.source, b.ad_id): b.amount for b in session.exec(select(CurrentBudget))}


def plan_changes(session: Session, plan: Plan) -> list[BudgetChange]:
    changes = []
    for r in plan.rows:
        if r.diff == 0:
            continue
        # 予算を変える単位（キャンペーン・広告セット）を探せるよう、最後の接触のIDを添える
        t = session.exec(
            select(Touch)
            .where(Touch.source == r.ad.source, Touch.ad_id == r.ad.ad_id)
            .order_by(Touch.landed_at.desc())
        ).first()
        changes.append(
            BudgetChange(
                r.ad.source, r.ad.ad_id, r.ad.budget, r.new_budget,
                t.campaign_id if t else None, t.adset_id if t else None,
            )
        )
    return changes


def digest(changes: list[BudgetChange]) -> str:
    """確認画面で見た内容と同じかを確かめるための値。"""
    rows = sorted([c.source, c.ad_id, c.before, c.after] for c in changes)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def items_of(session: Session, job: ApplyJob) -> list[ApplyItem]:
    return list(session.exec(select(ApplyItem).where(ApplyItem.job_id == job.id).order_by(ApplyItem.id)))


def revertable_job(session: Session) -> Optional[ApplyJob]:
    jobs = session.exec(
        select(ApplyJob)
        .where(ApplyJob.reverts_id == None, ApplyJob.reverted == False)  # noqa: E711,E712
        .order_by(ApplyJob.id.desc())
    )
    return next((j for j in jobs if any(i.status == DONE for i in items_of(session, j))), None)


def revert_changes(session: Session, job: ApplyJob) -> list[BudgetChange]:
    latest = revertable_job(session)
    if latest is None or latest.id != job.id:
        raise ApplyError("元に戻せるのは、まだ戻していない適用のうち最も新しいものだけです。")
    now = current_budgets(session)
    changes = []
    for i in items_of(session, job):
        if i.status != DONE:
            continue
        amount = now.get((i.source, i.ad_id))
        if amount == i.before:
            continue  # 前回の「元に戻す」が一部だけ成功していた場合
        if amount != i.after:
            raise ApplyError(f"{i.ad_id} の予算が適用後に変わっているため、元に戻せません。")
        changes.append(BudgetChange(i.source, i.ad_id, i.after, i.before, i.campaign_id, i.adset_id))
    if not changes:
        raise ApplyError("元に戻す変更がありません。")
    return changes


def run_job(
    session: Session,
    applier: BudgetApplier,
    key: str,
    operator: str,
    plan_name: str,
    changes: list[BudgetChange],
    confirmed_digest: str,
    reverts: Optional[ApplyJob] = None,
) -> ApplyJob:
    operator = operator.strip()
    if not operator or len(operator) > MAX_OPERATOR_LEN:
        raise ApplyError(f"適用する人の名前を{MAX_OPERATOR_LEN}文字以内で入力してください。")
    if not changes:
        raise ApplyError("変更する予算がありません。")
    if digest(changes) != confirmed_digest:
        raise ApplyError("確認画面を開いたあとに計測結果か予算が変わりました。もう一度、内容を確認してください。")

    job = ApplyJob(
        key=key, plan_name=plan_name, operator=operator, connector=applier.name,
        reverts_id=reverts.id if reverts else None,
    )
    session.add(job)
    session.flush()
    items = [
        ApplyItem(
            job_id=job.id, source=c.source, ad_id=c.ad_id, campaign_id=c.campaign_id, adset_id=c.adset_id,
            before=c.before, after=c.after, status=WAITING,
        )
        for c in changes
    ]
    session.add_all(items)
    session.commit()  # 外部に送る前に記録を残す。途中で落ちても「待ち」として履歴に残る

    try:
        results = applier.apply(key, changes)
        if len(results) != len(changes):
            raise RuntimeError("適用先が返した結果の件数が違います")
    except Exception:
        log.exception("予算の適用に失敗しました (job=%s)", job.id)
        results = [ChangeResult(ok=False, message="適用先でエラーが起きました。実際の予算を確認してください。")] * len(changes)

    for item, c, r in zip(items, changes, results):
        item.status = DONE if r.ok else FAILED
        item.message = r.message
        session.add(item)
        if r.ok:
            session.merge(CurrentBudget(source=c.source, ad_id=c.ad_id, amount=c.after))
    if reverts and all(r.ok for r in results):
        reverts.reverted = True
        session.add(reverts)
    session.commit()
    session.refresh(job)
    return job
