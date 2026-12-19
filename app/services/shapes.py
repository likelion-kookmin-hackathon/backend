"""분배 방식에 따라 붙는 특별 작업 (SPEC §7.3).

- time_limit(완벽주의형): "수정 전용 시간" 작업 = 일반 작업 합계의 20% (최소 30분)
- small_first(시작 지연형): "첫 미션" 15분 작업, 맨 앞에 배치

분배 방식을 바꾸면 해당 작업을 만들거나 지운다. 이미 한 기록(완료 블록)이 있는 작업은 지우지 않는다.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Assignment, ScheduledBlock, Task, WorkLog

REVISION_TITLE = "수정 전용 시간"


def _round15(m: float) -> int:
    return max(15, int(round(m / 15)) * 15)


def delete_task(db: Session, task: Task) -> None:
    for t in db.scalars(select(Task).where(Task.depends_on == task.id)):
        t.depends_on = task.depends_on
    for b in db.scalars(select(ScheduledBlock).where(ScheduledBlock.task_id == task.id)):
        db.delete(b)
    for w in db.scalars(select(WorkLog).where(WorkLog.task_id == task.id)):
        db.delete(w)
    db.delete(task)


def _has_history(db: Session, task: Task) -> bool:
    return db.scalar(
        select(ScheduledBlock.id).where(
            ScheduledBlock.task_id == task.id, ScheduledBlock.status == "done"
        )
    ) is not None


def sync_shape_tasks(db: Session, a: Assignment, mode: str) -> None:
    tasks = list(db.scalars(select(Task).where(Task.assignment_id == a.id)))
    normal = sorted((t for t in tasks if t.kind == "normal"), key=lambda t: t.order_index)

    for kind, wanted in (("revision", mode == "time_limit"), ("first_mission", mode == "small_first")):
        existing = [t for t in tasks if t.kind == kind]
        if not wanted:
            for t in existing:
                if not _has_history(db, t):
                    delete_task(db, t)
            continue
        if existing or not normal:
            continue
        if kind == "revision":
            last = normal[-1]
            db.add(Task(
                assignment_id=a.id, title=REVISION_TITLE,
                est_minutes=max(30, _round15(sum(t.est_minutes for t in normal) * 0.2)),
                order_index=last.order_index + 1, depends_on=last.id,
                required=False, kind="revision",
            ))
        else:
            first = normal[0]
            db.add(Task(
                assignment_id=a.id, title=f"첫 미션: '{first.title}' 15분만 시작하기",
                est_minutes=15, order_index=first.order_index - 1, depends_on=None,
                required=False, kind="first_mission",
            ))
    db.flush()
