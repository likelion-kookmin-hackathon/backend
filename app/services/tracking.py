"""실행 기록: 완료 처리, 보정 계수 k (⑦), 완료 후 피드백, 리포트 카드."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.features import CATEGORY_KO
from app.models import Assignment, ScheduledBlock, Task, User, UserK, WorkLog
from app.services.planning import task_minutes

ALPHA = 0.3  # EMA 가중치 (SPEC ⑦ 초기값)
K_MIN, K_MAX = 0.5, 3.0

FEEDBACK_STEP = 30
DAILY_MIN, DAILY_MAX = 60, 480


def update_k(db: Session, user_id: int, category: str, ratio: float) -> tuple[float, float]:
    row = db.get(UserK, (user_id, category))
    if row is None:
        row = UserK(user_id=user_id, category=category, k=1.0)
        db.add(row)
    before = row.k
    row.k = round(min(K_MAX, max(K_MIN, (1 - ALPHA) * before + ALPHA * ratio)), 3)
    return before, row.k


def _block_minutes(b: ScheduledBlock) -> int:
    return int((b.end_at - b.start_at).total_seconds() // 60)


def complete_block(db: Session, user: User, block: ScheduledBlock, actual_minutes: int | None,
                   task_completed: bool | None) -> dict:
    task = db.get(Task, block.task_id)
    a = db.get(Assignment, task.assignment_id)
    block.status = "done"
    db.add(WorkLog(task_id=task.id, actual_minutes=actual_minutes or _block_minutes(block)))
    db.flush()

    if task_completed is None:
        needed = task_minutes(db, user, a, task) or task.est_minutes
        done = sum(_block_minutes(b) for b in db.scalars(
            select(ScheduledBlock).where(ScheduledBlock.task_id == task.id,
                                         ScheduledBlock.status == "done")))
        task_completed = done >= needed

    k_info = None
    if task_completed and task.status == "todo":
        task.status = "done"
        for b in db.scalars(select(ScheduledBlock).where(
            ScheduledBlock.task_id == task.id, ScheduledBlock.status == "planned"
        )):
            db.delete(b)
        actual = db.scalar(select(func.sum(WorkLog.actual_minutes)).where(
            WorkLog.task_id == task.id)) or 0
        base = task.reduced_minutes if a.emergency and task.priority == "reducible" else task.est_minutes
        if base and task.kind == "normal":
            before, after = update_k(db, user.id, a.category, actual / base)
            k_info = {"category": a.category, "before": before, "after": after}

    remaining = db.scalar(select(func.count(Task.id)).where(
        Task.assignment_id == a.id, Task.status == "todo"))
    if remaining == 0:
        a.status = "done"
    db.commit()
    return {"task_status": task.status, "assignment_status": a.status, "k": k_info}


def apply_feedback(db: Session, user: User, a: Assignment, feedback: str) -> dict:
    a.feedback = feedback
    before = user.daily_max_minutes
    if feedback == "tight":
        user.daily_max_minutes = max(DAILY_MIN, before - FEEDBACK_STEP)
        message = "빡빡했군요. 다음 계획부터 하루 작업량을 줄일게요"
    elif feedback == "loose":
        user.daily_max_minutes = min(DAILY_MAX, before + FEEDBACK_STEP)
        message = "여유로웠군요. 다음 계획에는 하루 작업량을 조금 늘릴게요"
    else:
        message = "좋아요. 지금 작업량을 그대로 유지할게요"
    db.commit()
    return {"message": message, "daily_max_minutes_before": before,
            "daily_max_minutes": user.daily_max_minutes}


def report(db: Session, user: User) -> list[dict]:
    out = []
    for row in db.scalars(select(UserK).where(UserK.user_id == user.id).order_by(UserK.category)):
        name = CATEGORY_KO.get(row.category, row.category)
        if row.k >= 1.15:
            sentence = f"{name} 과제는 예상보다 {row.k:.1f}배 걸려요"
        elif row.k <= 0.85:
            sentence = f"{name} 과제는 예상보다 빨리 끝내요 ({row.k:.1f}배)"
        else:
            sentence = f"{name} 과제는 예상과 비슷하게 걸려요"
        out.append({"category": row.category, "k": row.k, "sentence": sentence})
    return out
