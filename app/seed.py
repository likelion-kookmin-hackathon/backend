"""데모 시드 데이터 (SPEC §8): 페르소나 정하은의 한 주.

    uv run python -m app.seed            # DB를 비우고 다시 채운다
    DEMO_NOW=2026-12-14T18:00:00 으로 서버를 띄우면 시나리오와 시각이 맞는다

- 완벽주의형 · 밤 작업, 수·목 저녁 알바
- 과제 3개 (교양 레포트, 전공 코딩, 팀 발표). LLM 없이 미리 정한 작업 목록을 쓴다
- 지난 2~3주 가상 작업 기록 → 코딩 k≈1.6, 보고서 k≈1.2 (리포트 카드용)
"""

import sys
from datetime import date, datetime, time, timedelta

from app.clock import KST, now
from sqlalchemy import delete, select

from app.db import Base, SessionLocal, create_tables, engine, sync_id_sequences
from app.models import (
    DEMO_USER_ID,
    Assignment,
    AuthAccount,
    FixedEvent,
    PlanProposal,
    ScheduledBlock,
    Task,
    User,
    UserK,
    WorkLog,
)
from app.services.planning import plan_view, run_and_save
from app.services.shapes import sync_shape_tasks

PLAN_HEAD_START = timedelta(minutes=90)  # 리셋 계획을 데모 시각보다 이만큼 앞에서 짠다

SURVEY = {"q1_start": "week_before", "q2_keep_plan": "half", "q3_revise": "yes",
          "q4_time": "night", "q5_focus": 60}

TIMETABLE = [  # (제목, 종류, 요일 0=일, 시작, 끝)
    ("운영체제", "class", 1, "10:30", "12:00"),
    ("운영체제", "class", 3, "10:30", "12:00"),
    ("자료구조", "class", 2, "13:00", "14:30"),
    ("자료구조", "class", 4, "13:00", "14:30"),
    ("현대사회와 윤리", "class", 2, "15:00", "16:30"),
    ("데이터베이스", "class", 5, "09:00", "12:00"),
    ("카페 알바", "job", 3, "18:00", "22:00"),
    ("카페 알바", "job", 4, "18:00", "22:00"),
]

ASSIGNMENTS = [
    {
        "title": "현대사회와 윤리 레포트", "category": "report", "due_days": 5, "due_time": "23:59",
        "description": "AI 윤리 사례 하나를 골라 A4 3장 분량으로 분석. LMS 제출.",
        "tasks": [("사례 자료조사", 90), ("개요 작성", 45), ("초안 작성", 120), ("퇴고", 45)],
    },
    {
        "title": "자료구조 코딩 과제", "category": "coding", "due_days": 3, "due_time": "23:59",
        "description": "이진 탐색 트리 구현 + 테스트 코드. GitHub 링크 제출.",
        "tasks": [("요구사항 분석", 30), ("BST 삽입·삭제 구현", 120), ("순회·탐색 구현", 60),
                  ("테스트·디버깅", 60), ("README 정리·제출", 30)],
    },
    {
        "title": "데이터베이스 팀 발표", "category": "presentation", "due_days": 7, "due_time": "09:00",
        "description": "정규화 사례 발표 10분. 내가 맡은 부분: 3NF 예시와 슬라이드 4장.",
        "tasks": [("맡은 파트 자료조사", 60), ("슬라이드 4장 제작", 90), ("발표 연습", 45)],
    },
]

HISTORY = [  # (유형, 예상, 실제) 지난 작업 기록
    ("coding", 60, 100), ("coding", 90, 150), ("coding", 45, 70), ("coding", 120, 190),
    ("report", 60, 70), ("report", 90, 110), ("report", 45, 55),
    ("presentation", 60, 60), ("presentation", 45, 50),
]


def _t(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def seed(db) -> None:
    current = now()
    db.add(User(id=DEMO_USER_ID, name="정하은", gender="female", major="컴퓨터공학과", grade=3,
                type_primary="perfectionist",
                type_secondary="deadline_driven", preferred_time="night", chunk_minutes=60,
                survey_answers=SURVEY, daily_max_minutes=240))
    db.flush()
    for title, kind, dow, s, e in TIMETABLE:
        db.add(FixedEvent(user_id=DEMO_USER_ID, title=title, kind=kind, day_of_week=dow,
                          start_time=_t(s), end_time=_t(e)))

    # 지난 기록: 끝난 과거 과제 하나에 작업·블록·로그를 붙인다
    past = Assignment(user_id=DEMO_USER_ID, title="지난 과제 기록", category="etc",
                      due_at=current - timedelta(days=7), status="done",
                      created_at=current - timedelta(days=21))
    db.add(past)
    db.flush()
    k: dict[str, float] = {}
    for i, (cat, est, actual) in enumerate(HISTORY):
        t = Task(assignment_id=past.id, title=f"{cat} 작업 {i + 1}", est_minutes=est,
                 order_index=i + 1, status="done")
        db.add(t)
        db.flush()
        start = current - timedelta(days=20 - i * 2, hours=3)
        db.add(ScheduledBlock(task_id=t.id, start_at=start, end_at=start + timedelta(minutes=est),
                              status="done"))
        db.add(WorkLog(task_id=t.id, actual_minutes=actual, created_at=start))
        k[cat] = 0.7 * k.get(cat, 1.0) + 0.3 * (actual / est)
    # 시드 기록이 적어 EMA만으로는 1.6까지 안 올라가므로, 데모용으로 최종값을 고정한다
    k.update({"coding": 1.6, "report": 1.2})
    for cat, value in k.items():
        db.add(UserK(user_id=DEMO_USER_ID, category=cat, k=round(value, 2)))

    base_day = current.date()
    for spec in ASSIGNMENTS:
        due_date: date = base_day + timedelta(days=spec["due_days"])
        a = Assignment(user_id=DEMO_USER_ID, title=spec["title"], category=spec["category"],
                       description=spec["description"],
                       due_at=datetime.combine(due_date, _t(spec["due_time"]), KST),
                       created_at=current)
        db.add(a)
        db.flush()
        prev = None
        for i, (title, est) in enumerate(spec["tasks"]):
            t = Task(assignment_id=a.id, title=title, est_minutes=est, order_index=i + 1,
                     depends_on=prev.id if prev else None)
            db.add(t)
            db.flush()
            prev = t
        sync_shape_tasks(db, a, "time_limit")
    db.commit()


def clear_user(db, user_id: int) -> None:
    """한 사용자의 데이터만 지운다 (사용자 행 포함). 자식 테이블부터 지운다."""
    assignment_ids = select(Assignment.id).where(Assignment.user_id == user_id)
    task_ids = select(Task.id).where(Task.assignment_id.in_(assignment_ids))
    db.execute(delete(PlanProposal).where(PlanProposal.user_id == user_id))
    db.execute(delete(WorkLog).where(WorkLog.task_id.in_(task_ids)))
    db.execute(delete(ScheduledBlock).where(ScheduledBlock.task_id.in_(task_ids)))
    db.execute(delete(Task).where(Task.assignment_id.in_(assignment_ids)))
    db.execute(delete(Assignment).where(Assignment.user_id == user_id))
    db.execute(delete(FixedEvent).where(FixedEvent.user_id == user_id))
    db.execute(delete(UserK).where(UserK.user_id == user_id))
    db.execute(delete(AuthAccount).where(AuthAccount.user_id == user_id))
    db.execute(delete(User).where(User.id == user_id))
    db.commit()


def reset_demo() -> dict:
    """데모 사용자를 시드 상태로 되돌리고 계획까지 저장한다 (CLI·POST /demo/reset 공용).

    - 로그인한 사용자가 없으면 테이블을 통째로 다시 만든다. id가 1부터 다시 시작해 블록 번호가 매번 같다
    - 로그인한 사용자가 있으면 그 데이터는 두고 데모 사용자 데이터만 지운다. 이때 블록 번호는 이어진다
    호출하는 쪽은 DB 세션을 열어 둔 채로 부르면 안 된다 (Postgres는 열린 트랜잭션이 있으면 DROP이 기다린다).
    """
    create_tables(engine)
    with SessionLocal() as db:
        has_logins = db.scalar(select(AuthAccount.sub).limit(1)) is not None
    if has_logins:
        with SessionLocal() as db:
            clear_user(db, DEMO_USER_ID)
    else:
        Base.metadata.drop_all(engine)
        create_tables(engine)
    with SessionLocal() as db:
        seed(db)
        sync_id_sequences(engine)
        user = db.get(User, DEMO_USER_ID)
        # 데모 시각보다 조금 앞에서 계획을 짠다. 그 사이에 끝난 블록이 '체크 안 한 작업'으로 남아
        # 시연에서 [못 했어요] → 복구 제안을 실제로 시간이 지난 상황으로 보여 줄 수 있다
        current = now()
        run_and_save(db, user, current - PLAN_HEAD_START)
        return plan_view(db, user, current)


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if engine.dialect.name != "sqlite" and "--yes" not in argv:
        # 배포 DB(Supabase 등)를 실수로 초기화하지 않도록 명시적으로 확인받는다
        raise SystemExit(
            f"{engine.dialect.name} DB의 모든 데이터를 지우고 데모 데이터로 다시 채웁니다.\n"
            "계속하려면 --yes 를 붙여 다시 실행하세요: uv run python -m app.seed --yes"
        )
    result = reset_demo()
    print(f"시드 완료: 기준 시각 {now():%Y-%m-%d %H:%M}, 블록 {len(result['blocks'])}개")
    for r in result["risks"]:
        print(f"  과제 {r['assignment_id']}: {r['level']} (여유율 {r['ratio']}) {r['reason']}")


if __name__ == "__main__":
    main()
