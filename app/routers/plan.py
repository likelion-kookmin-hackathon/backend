"""플래닝·복구·대시보드·실행 기록 — 기능 ③④⑤⑦⑨."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import now, to_kst
from app.auth import current_user
from app.db import get_db
from app.models import Assignment, PlanProposal, ScheduledBlock, Task, User
from app.schemas import (
    AcceptIn,
    BlockOut,
    BriefingOut,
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
from app.services.home import UNCHECKED_LOOKBACK, briefing, today_summary, unchecked_blocks, week_start_of, week_summary
from app.services.profile import resolve_mode
from app.services.tracking import apply_feedback, complete_block, report

router = APIRouter()

URGENT_MINUTES = 24 * 60  # 마감까지 이보다 적게 남으면 urgent (프론트 빨간색 표시)


@router.post("/plan", response_model=PlanOut, summary="전체 재계획 후 저장", tags=["4. 플래닝·대시보드"])
def replan(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """현재 시각 이후 일정을 다시 짜서 바로 저장한다. 과제 등록 직후에 부른다."""
    return run_and_save(db, user, now())


@router.post("/plan/propose", response_model=ProposalOut, summary="재계획 미리보기 (저장 안 함)", tags=["4. 플래닝·대시보드"])
def propose(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """설정 변경 뒤 "이렇게 바뀌어요"를 보여 줄 때. 응답은 복구 제안과 같은 형식이고, 확정은 `POST /plan/accept`."""
    return make_proposal(db, user, now(), meta={"trigger": "manual"})


def _pending(db: Session, user: User, proposal_id: int) -> PlanProposal:
    p = db.get(PlanProposal, proposal_id)
    if p is None or p.user_id != user.id:
        raise HTTPException(404, "복구 제안을 찾을 수 없어요")
    if p.status != "pending":
        raise HTTPException(409, "이미 처리됐거나 더 새로운 제안으로 바뀐 제안이에요")
    return p


@router.post("/plan/accept", response_model=PlanOut, summary="제안 수락", tags=["4. 플래닝·대시보드"])
def accept(body: AcceptIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """복구·긴급 모드·미리보기 제안을 확정하고 저장된 계획을 돌려준다. 새 제안이 생겨 무효가 된 제안이면 **409** → `POST /plan/propose`로 최신 제안을 다시 받는다."""
    return accept_proposal(db, user, now(), _pending(db, user, body.proposal_id))


@router.post("/plan/discard", status_code=204, summary="제안 취소", tags=["4. 플래닝·대시보드"])
def discard(body: AcceptIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """204, 본문 없음."""
    _pending(db, user, body.proposal_id).status = "discarded"
    db.commit()


def _blocks_between(db: Session, user: User, start: datetime, end: datetime) -> list[dict]:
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


@router.get("/blocks", response_model=list[BlockOut], summary="캘린더 블록 (기간)", tags=["4. 플래닝·대시보드"])
def list_blocks(start: datetime = Query(..., description="시작 (ISO 8601, 시간대 포함)",
                                       examples=["2026-12-14T00:00:00+09:00"]),
                end: datetime = Query(..., description="끝 (ISO 8601, 시간대 포함)",
                                     examples=["2026-12-21T00:00:00+09:00"]),
                db: Session = Depends(get_db), user: User = Depends(current_user)):
    """예정·완료·못 함 블록 전부. `start`, `end`는 시간대 포함 ISO 8601이고 **`encodeURIComponent`로 감싸서** 보낸다 (`+` → 공백 문제)."""
    return _blocks_between(db, user, to_kst(start), to_kst(end))


def _home(db: Session, user: User) -> dict:
    """대시보드와 브리핑이 같이 쓰는 계산. 위험도(이유 문장 포함)는 한 번만 계산한다."""
    current = now()
    ctx = build_context(db, user, current)
    risk_list = risks(db, ctx, current_result(db, ctx))
    day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    today_blocks = _blocks_between(db, user, day_start, day_start + timedelta(days=1))
    today = today_summary(today_blocks, current)
    unchecked = unchecked_blocks(_blocks_between(db, user, current - UNCHECKED_LOOKBACK, current), current)
    return {"current": current, "ctx": ctx, "risks": risk_list, "day_start": day_start,
            "today_blocks": today_blocks, "today": today, "unchecked": unchecked,
            "briefing": briefing(risk_list, ctx.assignments, unchecked, today)}


@router.get("/dashboard", response_model=DashboardOut, summary="대시보드 (홈)", tags=["4. 플래닝·대시보드"])
def dashboard(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """홈 화면 데이터 한 번에: 서버 기준 `now`, 과제별 남은 시간·진행률·위험도(`risk.level`, `risk.reason`), 오늘·이번 주 블록.

    - `today`: 오늘 진행률(`progress`, 0~1), 지금 하는 작업 `current_block`, 다음 작업 `next_block` ("이어하기" 카드)
    - `week`: 이번 주(월~일) 마감 과제 개수(전체·완료·예정), 이번 주·지난주 집중 시간(분)과 증감률 `focus_change`(0.12 = +12%, 지난주 기록이 없으면 null)
    - `unchecked_blocks`: 시간이 지났는데 완료도 못 했어요도 누르지 않은 작업 (최근 7일). "놓친 과제 확인" 말풍선
    - `briefing`: AI 일정 브리핑 카드 (`GET /briefing`과 같은 값)

    `urgent: true`는 마감까지 24시간 미만인 과제 → 빨간색으로 표시한다. 위험도와는 별개 (시간이 충분해도 마감이 내일이면 urgent).

    위험도: `safe` 여유율 1.3 이상 · `caution` 1.0~1.3 · `danger` 1.0 미만 또는 배치 못 한 작업 있음.
    """
    h = _home(db, user)
    current, ctx = h["current"], h["ctx"]
    risk_by_id = {r["assignment_id"]: r for r in h["risks"]}

    items = []
    for a in sorted(ctx.assignments.values(), key=lambda a: a.due_at):
        tasks = [t for t in ctx.tasks.values() if t.assignment_id == a.id and t.status != "skipped"]
        total = sum(t.est_minutes for t in tasks) or 1
        done = sum(t.est_minutes for t in tasks if t.status == "done")
        left = int((a.due_at - current).total_seconds() // 60)
        items.append({
            "id": a.id, "title": a.title, "category": a.category, "due_at": a.due_at,
            "time_left_minutes": left,
            "urgent": left < URGENT_MINUTES,
            "effective_mode": resolve_mode(a.distribution_mode, user),
            "emergency": a.emergency,
            "progress": round(done / total, 2),
            "risk": risk_by_id.get(a.id),
        })

    week_start = week_start_of(current)
    return {
        "now": current,
        "assignments": items,
        "today_blocks": h["today_blocks"],
        "week_blocks": _blocks_between(db, user, week_start, week_start + timedelta(days=7)),
        "today": h["today"],
        "week": week_summary(db, user, current),
        "unchecked_blocks": h["unchecked"],
        "briefing": h["briefing"],
    }


@router.get("/briefing", response_model=BriefingOut, summary="AI 일정 브리핑", tags=["4. 플래닝·대시보드"])
def get_briefing(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """캘린더 위 브리핑 카드 한 장. 읽기만 하고 아무것도 바꾸지 않는다.

    우선순위: 확인 안 한 작업 → 시간이 모자란 과제(`danger`) → 빠듯한 과제(`caution`) → 문제 없음(`safe`). 지나간 작업은 완료 표시가 없으면 안 한 것으로 계산돼 위험해지므로, 다시 짜기 전에 먼저 묻는다.

    `action`별 버튼:
    - `replan`: [일정 다시 짜기] → `POST /plan/propose` → 비교 화면 → `POST /plan/accept`. [괜찮아요]는 카드만 닫는다
    - `check_blocks`: `block_id` 작업에 [완료] `POST /blocks/{id}/done` / [못 했어요] `POST /blocks/{id}/missed`
    - `null`: 버튼 없음
    """
    return _home(db, user)["briefing"]


def _get_block(db: Session, user: User, block_id: int) -> ScheduledBlock:
    b = db.get(ScheduledBlock, block_id)
    if b is None:
        raise HTTPException(404, "블록을 찾을 수 없어요")
    t = db.get(Task, b.task_id)
    a = db.get(Assignment, t.assignment_id)
    if a.user_id != user.id:
        raise HTTPException(404, "블록을 찾을 수 없어요")
    return b


def _one_block(db: Session, b: ScheduledBlock) -> dict:
    t = db.get(Task, b.task_id)
    a = db.get(Assignment, t.assignment_id)
    return block_out({t.id: t}, {a.id: a}, t.id, b.start_at, b.end_at, b.status, b.id)


@router.post("/blocks/{block_id}/done", response_model=DoneOut, summary="블록 완료", tags=["5. 실행·피드백"])
def block_done(block_id: int, body: DoneIn | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """본문은 선택. `actual_minutes`를 안 보내면 블록 길이로 기록, `task_completed`를 안 보내면 배치 분량을 채웠을 때 자동 완료.

    작업이 끝나면 보정 계수 `k`가 갱신되고, 모든 작업이 끝나면 `assignment_status: "done"` → 피드백 화면.
    """
    b = _get_block(db, user, block_id)
    if b.status == "done":
        raise HTTPException(409, "이미 완료한 블록이에요")
    body = body or DoneIn()
    result = complete_block(db, user, b, body.actual_minutes, body.task_completed)
    return {"block": _one_block(db, b), **result}


@router.post("/blocks/{block_id}/missed", response_model=ProposalOut, summary="못 했어요 → 복구 제안", tags=["5. 실행·피드백"])
def block_missed(block_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """블록을 `missed`로 바꾸고 **복구 계획 제안**을 돌려준다 (시연 5단계).

    비교 화면: `changes`(작업별 전→후 시간), `risk_before` → `risk_after`. 수락 `POST /plan/accept`, 취소 `POST /plan/discard`.
    """
    b = _get_block(db, user, block_id)
    if b.status == "done":
        raise HTTPException(409, "이미 완료한 블록이에요")
    b.status = "missed"
    db.commit()
    return make_proposal(db, user, now(), meta={"trigger": "missed", "block_id": b.id})


@router.post("/feedback", response_model=FeedbackOut, summary="완료 후 피드백", tags=["5. 실행·피드백"])
def feedback(body: FeedbackIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """`tight` 빡빡했어요 · `ok` 적당했어요 · `loose` 여유로웠어요. 하루 최대 작업량이 조정된다."""
    a = db.get(Assignment, body.assignment_id)
    if a is None or a.user_id != user.id:
        raise HTTPException(404, "과제를 찾을 수 없어요")
    return apply_feedback(db, user, a, body.feedback)


@router.get("/report", response_model=list[ReportItem], summary="리포트 카드", tags=["5. 실행·피드백"])
def report_card(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """과제 유형별 보정 계수 `k`와 한 줄 설명 (예: "코딩 과제는 예상보다 1.6배 걸려요")."""
    return report(db, user)
