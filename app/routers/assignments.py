"""과제·작업 — 기능 ② ⑥ ⑧."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import now, to_kst
from app.auth import current_user
from app.db import get_db
from app.llm.features import classify_emergency, decompose, parse_notice
from app.models import Assignment, Task, User
from app.schemas import (
    AssignmentCreate,
    AssignmentDetail,
    AssignmentOut,
    AssignmentUpdate,
    EmergencyOut,
    ParseIn,
    ParseOut,
    TaskOut,
    TaskUpdate,
)
from app.services.planning import build_context, current_result, make_proposal, risks, run_and_save
from app.services.profile import resolve_mode
from app.services.shapes import delete_task, sync_shape_tasks

router = APIRouter(tags=["3. 과제·작업"])

MAX_DUE_DAYS = 365  # 계획 계산이 마감까지의 기간에 비례해 길어지므로 1년으로 제한한다


def _check_due(due: datetime, current: datetime) -> None:
    if due <= current:
        raise HTTPException(422, "마감일이 이미 지났어요")
    if due > current + timedelta(days=MAX_DUE_DAYS):
        raise HTTPException(422, "마감일은 1년 이내로 입력해 주세요")


def _get_assignment(db: Session, user: User, assignment_id: int) -> Assignment:
    a = db.get(Assignment, assignment_id)
    if a is None or a.user_id != user.id:
        raise HTTPException(404, "과제를 찾을 수 없어요")
    return a


def _tasks(db: Session, a: Assignment) -> list[Task]:
    return list(db.scalars(select(Task).where(Task.assignment_id == a.id).order_by(Task.order_index)))


def _out(a: Assignment, user: User) -> AssignmentOut:
    out = AssignmentOut.model_validate(a)
    out.effective_mode = resolve_mode(a.distribution_mode, user)
    return out


@router.post("/assignments/parse", response_model=ParseOut, summary="공지 줄글 → 확인 폼 초안",
             dependencies=[Depends(current_user)])
def parse_assignment(body: ParseIn):
    """붙여넣은 공지에서 제목·유형·마감·요약을 뽑는다. **저장하지 않는다.**

    - `due_at: null`이면 마감을 못 찾은 것 → 입력칸 강조
    - `warnings`는 확인 폼 상단에 표시
    - `posted_at`(선택)은 "다음 주 금요일" 같은 상대 날짜의 기준일
    - 처음 호출은 2~10초 걸린다
    """
    result = parse_notice(body.text, body.posted_at, now())
    return {**result, "source_text": body.text}


@router.post("/assignments", response_model=AssignmentDetail, status_code=201, summary="과제 등록 + 하위 작업 자동 세분화")
def create_assignment(body: AssignmentCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """확인 폼 값으로 저장하고 하위 작업을 만든다. 분배 방식에 따라 수정 전용 시간·첫 미션 작업이 자동으로 붙는다.

    - **등록 뒤 `POST /plan`을 불러야 캘린더에 배치된다**
    - 마감이 지났거나 1년보다 뒤면 422
    - `ai_used: false`면 템플릿으로 세분화한 것
    """
    current = now()
    due = to_kst(body.due_at)
    _check_due(due, current)

    a = Assignment(user_id=user.id, title=body.title, category=body.category, due_at=due,
                   description=body.description, source_text=body.source_text,
                   distribution_mode=body.distribution_mode)
    db.add(a)
    db.flush()

    desc = body.description or body.source_text
    rows, ai_used = decompose(body.title, body.category, desc, due, current)
    by_index: dict[int, Task] = {}
    for r in rows:
        t = Task(assignment_id=a.id, title=r["title"], est_minutes=r["est_minutes"],
                 order_index=r["order_index"], required=r["required"])
        db.add(t)
        db.flush()
        by_index[r["order_index"]] = t
    for r in rows:
        if r["depends_on_index"] is not None and r["depends_on_index"] in by_index:
            by_index[r["order_index"]].depends_on = by_index[r["depends_on_index"]].id

    sync_shape_tasks(db, a, resolve_mode(a.distribution_mode, user))
    db.commit()
    return {"assignment": _out(a, user), "tasks": _tasks(db, a), "ai_used": ai_used}


@router.get("/assignments", response_model=list[AssignmentOut], summary="과제 목록")
def list_assignments(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """진행 중 → 완료 순, 마감 순."""
    rows = db.scalars(select(Assignment).where(Assignment.user_id == user.id)
                      .order_by(Assignment.status, Assignment.due_at))
    return [_out(a, user) for a in rows]


@router.get("/assignments/{assignment_id}", response_model=AssignmentDetail, summary="과제 상세 + 하위 작업")
def get_assignment(assignment_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    a = _get_assignment(db, user, assignment_id)
    return {"assignment": _out(a, user), "tasks": _tasks(db, a)}


@router.patch("/assignments/{assignment_id}", response_model=AssignmentDetail, summary="과제 수정 (분배 방식 변경)")
def update_assignment(assignment_id: int, body: AssignmentUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """분배 방식·마감·유형을 바꾸면 **곧바로 다시 계획해서 저장**하고 결과를 `plan`에 담아 준다 → 그대로 캘린더를 다시 그리면 된다 (시연 3단계)."""
    a = _get_assignment(db, user, assignment_id)
    changes = body.model_dump(exclude_unset=True)
    if "due_at" in changes and changes["due_at"] is not None:
        changes["due_at"] = to_kst(changes["due_at"])
        _check_due(changes["due_at"], now())
    for k, v in changes.items():
        if v is not None or k in ("description", "distribution_mode"):
            setattr(a, k, v)
    sync_shape_tasks(db, a, resolve_mode(a.distribution_mode, user))
    db.commit()
    plan = None
    if {"distribution_mode", "due_at", "category"} & changes.keys():
        plan = run_and_save(db, user, now())
    return {"assignment": _out(a, user), "tasks": _tasks(db, a), "plan": plan}


@router.delete("/assignments/{assignment_id}", status_code=204, summary="과제 삭제")
def delete_assignment(assignment_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """204, 본문 없음."""
    a = _get_assignment(db, user, assignment_id)
    for t in _tasks(db, a):
        delete_task(db, t)
    db.flush()
    db.delete(a)
    db.commit()
    return Response(status_code=204)


@router.patch("/tasks/{task_id}", response_model=TaskOut, summary="하위 작업 수정")
def update_task(task_id: int, body: TaskUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """`est_minutes`는 15의 배수(15~600). 바꾼 뒤 `POST /plan` 또는 `POST /plan/propose`."""
    t = db.get(Task, task_id)
    if t is None:
        raise HTTPException(404, "작업을 찾을 수 없어요")
    _get_assignment(db, user, t.assignment_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(t, k, v)
    db.commit()
    return t


@router.delete("/tasks/{task_id}", status_code=204, summary="하위 작업 삭제")
def remove_task(task_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """204, 본문 없음."""
    t = db.get(Task, task_id)
    if t is None:
        raise HTTPException(404, "작업을 찾을 수 없어요")
    _get_assignment(db, user, t.assignment_id)
    delete_task(db, t)
    db.commit()
    return Response(status_code=204)


@router.post("/assignments/{assignment_id}/emergency", response_model=EmergencyOut, summary="긴급 모드 제안")
def emergency(assignment_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """필수 작업만 남긴 최소 제출 계획을 **제안**으로 돌려준다. 작업별 `priority`: `required` 필수 · `reducible` 축소(`reduced_minutes`) · `optional` 생략.

    복구 제안의 `suggest_emergency`에 있는 과제에 버튼을 보여 주고, 수락은 `POST /plan/accept`.
    """
    a = _get_assignment(db, user, assignment_id)
    if a.status != "active":
        raise HTTPException(422, "진행 중인 과제만 긴급 모드를 쓸 수 있어요")
    current = now()
    tasks = [t for t in _tasks(db, a) if t.status == "todo"]
    if not tasks:
        raise HTTPException(422, "남은 작업이 없어요")

    ctx = build_context(db, user, current)
    risk = next((r for r in risks(db, ctx, current_result(db, ctx), with_reason=False)
                 if r["assignment_id"] == a.id), None)
    available = (risk["assigned_minutes"] + risk["spare_minutes"]) if risk else 0

    classified = classify_emergency(a.title, [
        {"id": t.id, "title": t.title, "est_minutes": t.est_minutes,
         "order_index": t.order_index, "required": t.required, "kind": t.kind}
        for t in tasks
    ], available)

    meta = {"trigger": "emergency", "emergency_assignment_id": a.id,
            "overrides": {str(k): v for k, v in classified.items()}}
    proposal = make_proposal(db, user, current, meta=meta, overrides={a.id: classified})
    return {
        "assignment_id": a.id,
        "message": "이것만 해도 제출은 돼요. 필수 작업만 남기고 나머지는 줄이거나 뺐어요.",
        "tasks": [{"task_id": t.id, "title": t.title, "est_minutes": t.est_minutes,
                   **classified[t.id]} for t in tasks],
        "proposal": proposal,
    }
