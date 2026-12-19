"""플래닝·복구·대시보드·실행 기록 — 기능 ③④⑤⑦⑨."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import now, to_kst
from app.db import get_db
from app.models import Assignment, PlanProposal, ScheduledBlock, Task
from app.schemas import (
    AcceptIn,
    BlockOut,
    DashboardOut,
    DoneIn,
    DoneOut,
    FeedbackIn,
    FeedbackOut,
    PlanOut,
    ProposalOut,
    ReportItem,
)
from app.services.planning import (
    accept_proposal,
    block_out,
    build_context,
    current_result,
    make_proposal,
    risks,
    run_and_save,
)
from app.services.profile import get_user, resolve_mode
from app.services.tracking import apply_feedback, complete_block, report

router = APIRouter(tags=["플래닝·실행"])


@router.post("/plan", response_model=PlanOut)
def replan(db: Session = Depends(get_db)):
    """현재 시각 이후 전체 일정을 다시 짜서 바로 저장 (과제 등록 직후 등)."""
    return run_and_save(db, get_user(db), now())


@router.post("/plan/propose", response_model=ProposalOut)
def propose(db: Session = Depends(get_db)):
    """저장하지 않고 다시 짠 계획을 제안으로만 돌려준다 (설정 변경 후 미리보기 등)."""
    return make_proposal(db, get_user(db), now(), meta={"trigger": "manual"})


def _pending(db: Session, proposal_id: int) -> PlanProposal:
    p = db.get(PlanProposal, proposal_id)
    if p is None or p.user_id != get_user(db).id:
        raise HTTPException(404, "복구 제안을 찾을 수 없어요")
    if p.status != "pending":
        raise HTTPException(409, "이미 처리됐거나 더 새로운 제안으로 바뀐 제안이에요")
    return p


@router.post("/plan/accept", response_model=PlanOut)
def accept(body: AcceptIn, db: Session = Depends(get_db)):
    return accept_proposal(db, get_user(db), now(), _pending(db, body.proposal_id))


@router.post("/plan/discard", status_code=204)
def discard(body: AcceptIn, db: Session = Depends(get_db)):
    _pending(db, body.proposal_id).status = "discarded"
    db.commit()


def _blocks_between(db: Session, start: datetime, end: datetime) -> list[dict]:
    user = get_user(db)
    rows = db.execute(
        select(ScheduledBlock, Task, Assignment)
        .join(Task, ScheduledBlock.task_id == Task.id)
        .join(Assignment, Task.assignment_id == Assignment.id)
        .where(Assignment.user_id == user.id, ScheduledBlock.start_at < end,
               ScheduledBlock.end_at > start)
        .order_by(ScheduledBlock.start_at)
    ).all()
    return [block_out({t.id: t}, {a.id: a}, t.id, b.start_at, b.end_at, b.status, b.id)
            for b, t, a in rows]


@router.get("/blocks", response_model=list[BlockOut])
def list_blocks(start: datetime = Query(..., description="ISO 8601"),
                end: datetime = Query(..., description="ISO 8601"),
                db: Session = Depends(get_db)):
    """캘린더 범위 조회. 완료·못 함·예정 블록을 모두 준다."""
    return _blocks_between(db, to_kst(start), to_kst(end))


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: Session = Depends(get_db)):
    user = get_user(db)
    current = now()
    ctx = build_context(db, user, current)
    risk_by_id = {r["assignment_id"]: r for r in risks(db, ctx, current_result(db, ctx))}

    items = []
    for a in sorted(ctx.assignments.values(), key=lambda a: a.due_at):
        tasks = [t for t in ctx.tasks.values() if t.assignment_id == a.id and t.status != "skipped"]
        total = sum(t.est_minutes for t in tasks) or 1
        done = sum(t.est_minutes for t in tasks if t.status == "done")
        items.append({
            "id": a.id, "title": a.title, "category": a.category, "due_at": a.due_at,
            "time_left_minutes": int((a.due_at - current).total_seconds() // 60),
            "effective_mode": resolve_mode(a.distribution_mode, user),
            "emergency": a.emergency,
            "progress": round(done / total, 2),
            "risk": risk_by_id.get(a.id),
        })

    day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = day_start - timedelta(days=day_start.weekday())  # 월요일
    return {
        "now": current,
        "assignments": items,
        "today_blocks": _blocks_between(db, day_start, day_start + timedelta(days=1)),
        "week_blocks": _blocks_between(db, week_start, week_start + timedelta(days=7)),
    }


def _get_block(db: Session, block_id: int) -> ScheduledBlock:
    b = db.get(ScheduledBlock, block_id)
    if b is None:
        raise HTTPException(404, "블록을 찾을 수 없어요")
    t = db.get(Task, b.task_id)
    a = db.get(Assignment, t.assignment_id)
    if a.user_id != get_user(db).id:
        raise HTTPException(404, "블록을 찾을 수 없어요")
    return b


def _one_block(db: Session, b: ScheduledBlock) -> dict:
    t = db.get(Task, b.task_id)
    a = db.get(Assignment, t.assignment_id)
    return block_out({t.id: t}, {a.id: a}, t.id, b.start_at, b.end_at, b.status, b.id)


@router.post("/blocks/{block_id}/done", response_model=DoneOut)
def block_done(block_id: int, body: DoneIn | None = None, db: Session = Depends(get_db)):
    b = _get_block(db, block_id)
    if b.status == "done":
        raise HTTPException(409, "이미 완료한 블록이에요")
    body = body or DoneIn()
    result = complete_block(db, get_user(db), b, body.actual_minutes, body.task_completed)
    return {"block": _one_block(db, b), **result}


@router.post("/blocks/{block_id}/missed", response_model=ProposalOut)
def block_missed(block_id: int, db: Session = Depends(get_db)):
    """"못 했어요" → 블록을 missed로 바꾸고 복구 계획 제안을 돌려준다."""
    b = _get_block(db, block_id)
    if b.status == "done":
        raise HTTPException(409, "이미 완료한 블록이에요")
    b.status = "missed"
    db.commit()
    return make_proposal(db, get_user(db), now(), meta={"trigger": "missed", "block_id": b.id})


@router.post("/feedback", response_model=FeedbackOut)
def feedback(body: FeedbackIn, db: Session = Depends(get_db)):
    user = get_user(db)
    a = db.get(Assignment, body.assignment_id)
    if a is None or a.user_id != user.id:
        raise HTTPException(404, "과제를 찾을 수 없어요")
    return apply_feedback(db, user, a, body.feedback)


@router.get("/report", response_model=list[ReportItem])
def report_card(db: Session = Depends(get_db)):
    """리포트 카드: 과제 유형별 보정 계수 k와 한 줄 설명."""
    return report(db, get_user(db))
