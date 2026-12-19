"""과제·작업 — 기능 ② ⑥ ⑧."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import now, to_kst
from app.db import get_db
from app.llm.features import classify_emergency, decompose, parse_notice
from app.models import Assignment, Task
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
from app.services.profile import get_user, resolve_mode
from app.services.shapes import delete_task, sync_shape_tasks

router = APIRouter(tags=["과제"])


def _get_assignment(db: Session, assignment_id: int) -> Assignment:
    a = db.get(Assignment, assignment_id)
    if a is None or a.user_id != get_user(db).id:
        raise HTTPException(404, "과제를 찾을 수 없어요")
    return a


def _tasks(db: Session, a: Assignment) -> list[Task]:
    return list(db.scalars(select(Task).where(Task.assignment_id == a.id).order_by(Task.order_index)))


def _out(db: Session, a: Assignment) -> AssignmentOut:
    out = AssignmentOut.model_validate(a)
    out.effective_mode = resolve_mode(a.distribution_mode, get_user(db))
    return out


@router.post("/assignments/parse", response_model=ParseOut)
def parse_assignment(body: ParseIn):
    result = parse_notice(body.text, body.posted_at, now())
    return {**result, "source_text": body.text}


@router.post("/assignments", response_model=AssignmentDetail, status_code=201)
def create_assignment(body: AssignmentCreate, db: Session = Depends(get_db)):
    user = get_user(db)
    current = now()
    due = to_kst(body.due_at)
    if due <= current:
        raise HTTPException(422, "마감일이 이미 지났어요")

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
    return {"assignment": _out(db, a), "tasks": _tasks(db, a), "ai_used": ai_used}


@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(db: Session = Depends(get_db)):
    user = get_user(db)
    rows = db.scalars(select(Assignment).where(Assignment.user_id == user.id)
                      .order_by(Assignment.status, Assignment.due_at))
    return [_out(db, a) for a in rows]


@router.get("/assignments/{assignment_id}", response_model=AssignmentDetail)
def get_assignment(assignment_id: int, db: Session = Depends(get_db)):
    a = _get_assignment(db, assignment_id)
    return {"assignment": _out(db, a), "tasks": _tasks(db, a)}


@router.patch("/assignments/{assignment_id}", response_model=AssignmentDetail)
def update_assignment(assignment_id: int, body: AssignmentUpdate, db: Session = Depends(get_db)):
    """분배 방식·마감을 바꾸면 곧바로 다시 계획해서 저장하고 결과를 돌려준다 (데모 3단계)."""
    a = _get_assignment(db, assignment_id)
    changes = body.model_dump(exclude_unset=True)
    if "due_at" in changes and changes["due_at"] is not None:
        changes["due_at"] = to_kst(changes["due_at"])
    for k, v in changes.items():
        if v is not None or k in ("description", "distribution_mode"):
            setattr(a, k, v)
    sync_shape_tasks(db, a, resolve_mode(a.distribution_mode, get_user(db)))
    db.commit()
    plan = None
    if {"distribution_mode", "due_at", "category"} & changes.keys():
        plan = run_and_save(db, get_user(db), now())
    return {"assignment": _out(db, a), "tasks": _tasks(db, a), "plan": plan}


@router.delete("/assignments/{assignment_id}", status_code=204)
def delete_assignment(assignment_id: int, db: Session = Depends(get_db)):
    a = _get_assignment(db, assignment_id)
    for t in _tasks(db, a):
        delete_task(db, t)
    db.flush()
    db.delete(a)
    db.commit()
    return Response(status_code=204)


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: int, body: TaskUpdate, db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if t is None:
        raise HTTPException(404, "작업을 찾을 수 없어요")
    _get_assignment(db, t.assignment_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(t, k, v)
    db.commit()
    return t


@router.delete("/tasks/{task_id}", status_code=204)
def remove_task(task_id: int, db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if t is None:
        raise HTTPException(404, "작업을 찾을 수 없어요")
    _get_assignment(db, t.assignment_id)
    delete_task(db, t)
    db.commit()
    return Response(status_code=204)


@router.post("/assignments/{assignment_id}/emergency", response_model=EmergencyOut)
def emergency(assignment_id: int, db: Session = Depends(get_db)):
    """⑥ 긴급 마감 모드: 필수 작업만 남긴 최소 제출 계획을 '제안'으로 돌려준다."""
    user = get_user(db)
    a = _get_assignment(db, assignment_id)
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
