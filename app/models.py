"""SPEC §7.1 데이터 모델."""

from datetime import date as date_type, datetime, time

from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Integer, String, Text, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.clock import now
from app.db import Base, KSTDateTime

DEMO_USER_ID = 1


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), default="사용자")
    major: Mapped[str | None] = mapped_column(String(50))  # 전공 (선택)
    gender: Mapped[str | None] = mapped_column(String(10))  # 캐릭터 성별 female/male (선택)
    school: Mapped[str | None] = mapped_column(String(50))  # 학교 (선택)
    grade: Mapped[int | None] = mapped_column(Integer)  # 학년 (선택)
    type_primary: Mapped[str | None] = mapped_column(String(20))
    type_secondary: Mapped[str | None] = mapped_column(String(20))
    preferred_time: Mapped[str] = mapped_column(String(10), default="night")
    chunk_minutes: Mapped[int] = mapped_column(Integer, default=60)
    survey_answers: Mapped[dict | None] = mapped_column(JSON)
    sleep_start: Mapped[time] = mapped_column(Time, default=time(1, 0))
    sleep_end: Mapped[time] = mapped_column(Time, default=time(8, 0))
    daily_max_minutes: Mapped[int] = mapped_column(Integer, default=240)


class AuthAccount(Base):
    """로그인 계정(Supabase Auth 사용자) → 우리 사용자 연결. 처음 로그인할 때 만든다."""

    __tablename__ = "auth_accounts"

    sub: Mapped[str] = mapped_column(String(64), primary_key=True)  # Supabase 사용자 UUID
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    email: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(KSTDateTime, default=now)


class FixedEvent(Base):
    __tablename__ = "fixed_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(50))
    kind: Mapped[str] = mapped_column(String(10))  # class/job/personal/etc
    day_of_week: Mapped[int | None] = mapped_column(Integer)  # 0=일 … 6=토
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    date: Mapped[date_type | None] = mapped_column(Date)  # 있으면 그날 한 번만


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(20))  # report/coding/presentation/exam/etc
    description: Mapped[str | None] = mapped_column(Text)
    source_text: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(KSTDateTime)
    distribution_mode: Mapped[str | None] = mapped_column(String(20))  # None이면 사용자 유형 따름
    status: Mapped[str] = mapped_column(String(10), default="active")
    emergency: Mapped[bool] = mapped_column(Boolean, default=False)  # 긴급 모드 적용 여부
    feedback: Mapped[str | None] = mapped_column(String(10))  # 완료 후 피드백 tight/ok/loose
    created_at: Mapped[datetime] = mapped_column(KSTDateTime, default=now)


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"), index=True)
    title: Mapped[str] = mapped_column(String(100))
    est_minutes: Mapped[int] = mapped_column(Integer)
    order_index: Mapped[int] = mapped_column(Integer)
    depends_on: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    required: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(10), default="todo")  # todo/done/skipped
    # normal / revision(완벽주의형 수정 전용 시간) / first_mission(시작 지연형 첫 미션)
    kind: Mapped[str] = mapped_column(String(15), default="normal")
    # 긴급 모드(§7.2)
    priority: Mapped[str | None] = mapped_column(String(10))  # required/reducible/optional
    reduced_minutes: Mapped[int | None] = mapped_column(Integer)


class ScheduledBlock(Base):
    __tablename__ = "scheduled_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    start_at: Mapped[datetime] = mapped_column(KSTDateTime)
    end_at: Mapped[datetime] = mapped_column(KSTDateTime)
    status: Mapped[str] = mapped_column(String(10), default="planned")  # planned/done/missed


class WorkLog(Base):
    __tablename__ = "work_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    actual_minutes: Mapped[int] = mapped_column(Integer)
    feedback: Mapped[str | None] = mapped_column(String(10))  # tight/ok/loose
    created_at: Mapped[datetime] = mapped_column(KSTDateTime, default=now)


class UserK(Base):
    __tablename__ = "user_k"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    category: Mapped[str] = mapped_column(String(20), primary_key=True)
    k: Mapped[float] = mapped_column(Float, default=1.0)


class PlanProposal(Base):
    __tablename__ = "plan_proposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    blocks_json: Mapped[list] = mapped_column(JSON)
    risk_before: Mapped[dict | None] = mapped_column(JSON)
    risk_after: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending/accepted/discarded
    meta: Mapped[dict | None] = mapped_column(JSON)  # 예: {"emergency_assignment_id": 3}
    created_at: Mapped[datetime] = mapped_column(KSTDateTime, default=now)
