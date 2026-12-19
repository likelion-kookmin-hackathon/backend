"""DB ↔ 스케줄러 연결: 입력 만들기, 계획 저장, 현재 위험도, 복구 제안 (SPEC ③④⑤)."""

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import sunday_based_dow
from app.config import get_settings
from app.llm.features import risk_reason
from app.models import Assignment, FixedEvent, PlanProposal, ScheduledBlock, Task, User
from app.scheduler.availability import SLOT, ceil_to_slot, free_slots
from app.scheduler.planner import plan, scaled_minutes
from app.scheduler.risk import assess
from app.scheduler.types import (
    SLOT_MINUTES,
    AssignmentSpec,
    Block,
    FixedEventSpec,
    PlanResult,
    TaskSpec,
)
from app.services.profile import MODES, get_k, prefs_of, resolve_mode

DOW_KO = "일월화수목금토"

# 긴급 모드 덮어쓰기: assignment_id → {task_id: {"priority", "reduced_minutes"}}
Overrides = dict[int, dict[int, dict]]


@dataclass
class Context:
    user: User
    now: datetime
    specs: list[AssignmentSpec]
    assignments: dict[int, Assignment]
    tasks: dict[int, Task]
    fixed: list[FixedEventSpec]
    fixed_rows: list[FixedEvent]


# ------------------------------------------------------------------ 입력 만들기

def _done_minutes(db: Session, task_ids: list[int]) -> dict[int, int]:
    out: dict[int, int] = defaultdict(int)
    if not task_ids:
        return out
    for b in db.scalars(
        select(ScheduledBlock).where(
            ScheduledBlock.task_id.in_(task_ids), ScheduledBlock.status == "done"
        )
    ):
        out[b.task_id] += int((b.end_at - b.start_at).total_seconds() // 60)
    return out


def _round_up15(m: int) -> int:
    return -(-m // SLOT_MINUTES) * SLOT_MINUTES


def task_minutes(db: Session, user: User, a: Assignment, t: Task,
                 override: dict | None = None) -> int | None:
    """작업에 배치할 분량. 긴급 모드에서 생략된 작업이면 None."""
    info = override if override is not None else (
        {"priority": t.priority, "reduced_minutes": t.reduced_minutes} if a.emergency else None
    )
    base = t.est_minutes
    if info is not None:
        if info.get("priority") == "optional":
            return None
        if info.get("priority") == "reducible" and info.get("reduced_minutes"):
            base = info["reduced_minutes"]
    # 완벽주의형의 "작업별 시간 상한 = est × 1.0"(§7.3)은 보정된 예상 시간을 넘겨
    # 더 다듬지 않는다는 뜻으로 보고, 모든 유형에 같은 분량(est × k)을 배치한다
    return scaled_minutes(base, get_k(db, user.id, a.category))


def build_context(db: Session, user: User, now: datetime,
                  overrides: Overrides | None = None) -> Context:
    overrides = overrides or {}
    assignments = list(db.scalars(
        select(Assignment).where(
            Assignment.user_id == user.id,
            Assignment.status == "active",
            Assignment.due_at > now,
        )
    ))
    all_tasks = {t.id: t for t in db.scalars(
        select(Task).where(Task.assignment_id.in_([a.id for a in assignments]))
    )} if assignments else {}
    done = _done_minutes(db, list(all_tasks))

    specs = []
    for a in assignments:
        mode = resolve_mode(a.distribution_mode, user)
        ov = overrides.get(a.id, {})
        task_specs = []
        for t in sorted((t for t in all_tasks.values() if t.assignment_id == a.id),
                        key=lambda t: t.order_index):
            if t.status != "todo":
                continue
            minutes = task_minutes(db, user, a, t, ov.get(t.id) if a.id in overrides else None)
            if minutes is None:
                continue
            remaining = minutes - done[t.id]
            if remaining <= 0:
                continue
            task_specs.append(TaskSpec(t.id, _round_up15(remaining), t.order_index, t.depends_on))
        specs.append(AssignmentSpec(
            id=a.id,
            due_at=a.due_at,
            buffer_minutes=MODES[mode]["buffer_minutes"],
            tasks=tuple(task_specs),
            even_spread=mode == "uniform",
            midpoint_split=mode == "midterm",
        ))

    fixed_rows = list(db.scalars(select(FixedEvent).where(FixedEvent.user_id == user.id)))
    fixed = [FixedEventSpec(f.start_time, f.end_time, f.day_of_week, f.date) for f in fixed_rows]
    # 아직 오지 않은 시간에 "못 했어요"를 누른 블록은 그 시간을 쓸 수 없다는 뜻 → 막는다
    task_ids = _user_task_ids(db, user)
    if task_ids:
        for b in db.scalars(select(ScheduledBlock).where(
            ScheduledBlock.task_id.in_(task_ids), ScheduledBlock.status == "missed",
            ScheduledBlock.end_at > now,
        )):
            fixed.append(FixedEventSpec(b.start_at.time(), b.end_at.time(), date=b.start_at.date()))
    return Context(user, now, specs, {a.id: a for a in assignments}, all_tasks, fixed, fixed_rows)


# ------------------------------------------------------------------ 저장된 계획 읽기

def _user_task_ids(db: Session, user: User) -> list[int]:
    return list(db.scalars(
        select(Task.id).join(Assignment, Task.assignment_id == Assignment.id)
        .where(Assignment.user_id == user.id)
    ))


def saved_future_blocks(db: Session, ctx: Context) -> list[ScheduledBlock]:
    if not ctx.tasks:
        return []
    return list(db.scalars(
        select(ScheduledBlock).where(
            ScheduledBlock.task_id.in_(list(ctx.tasks)),
            ScheduledBlock.status == "planned",
            ScheduledBlock.end_at > ctx.now,
        ).order_by(ScheduledBlock.start_at)
    ))


def current_result(db: Session, ctx: Context) -> PlanResult:
    """지금 저장된 계획을 PlanResult 형태로 (위험도 계산용)."""
    now = ceil_to_slot(ctx.now)
    spec_task_ids = {t.id for s in ctx.specs for t in s.tasks}
    blocks = [
        Block(b.task_id, ctx.tasks[b.task_id].assignment_id, max(b.start_at, now), b.end_at)
        for b in saved_future_blocks(db, ctx) if b.task_id in spec_task_ids
    ]
    blocks = [b for b in blocks if b.end > b.start]
    if not ctx.specs:
        return PlanResult(blocks=blocks, unscheduled={}, used_buffer=set())

    horizon = max(s.due_at for s in ctx.specs)
    free = set(free_slots(now, horizon, ctx.fixed, prefs_of(ctx.user)))
    daily: dict = defaultdict(int)
    assigned: dict[int, int] = defaultdict(int)
    for b in blocks:
        s = b.start
        while s < b.end:
            free.discard(s)
            s += SLOT
        daily[b.start.date()] += b.minutes
        assigned[b.task_id] += b.minutes
    unscheduled = {
        t.id: t.minutes - assigned[t.id]
        for s in ctx.specs for t in s.tasks if t.minutes > assigned[t.id]
    }
    return PlanResult(blocks=blocks, unscheduled=unscheduled, used_buffer=set(),
                      free_left=free, daily_used=dict(daily))


# ------------------------------------------------------------------ 위험도

def _busy_descriptions(ctx: Context, due: datetime) -> list[str]:
    out = []
    for f in ctx.fixed_rows:
        if f.date is not None:
            if ctx.now.date() <= f.date <= due.date():
                out.append(f"{f.date:%m/%d}({DOW_KO[sunday_based_dow(f.date)]}) "
                           f"{f.start_time:%H:%M}~{f.end_time:%H:%M} {f.title}")
        else:
            out.append(f"매주 {DOW_KO[f.day_of_week]} {f.start_time:%H:%M}~{f.end_time:%H:%M} {f.title}")
    return out


def risks(db: Session, ctx: Context, result: PlanResult, with_reason: bool = True,
          use_llm: bool = True) -> list[dict]:
    prefs = prefs_of(ctx.user)
    out = []
    for spec in ctx.specs:
        r = assess(spec, result, ctx.now, prefs)
        out.append({
            "assignment_id": r.assignment_id,
            "level": r.level,
            "ratio": r.ratio,
            "needed_minutes": r.needed_minutes,
            "assigned_minutes": r.assigned_minutes,
            "spare_minutes": r.spare_minutes,
            "unscheduled_minutes": r.unscheduled_minutes,
            "reason": None,
        })
    if with_reason:
        fill_reasons(db, [(ctx, d) for d in out], use_llm)
    return out


REASON_WORKERS = 6  # 동시에 보내는 LLM 요청 수 상한 (API 요청 한도 보호)


def fill_reasons(db: Session, pairs: list[tuple[Context, dict]], use_llm: bool = True) -> None:
    """위험 이유 문장을 채운다. LLM 호출은 동시에 보낸다.

    LLM 호출은 대부분 응답을 기다리는 시간이라, 하나씩 보내면 대기 시간이 쌓이고
    (호출 6개 × 약 3초 = 약 20초) 동시에 보내면 가장 느린 호출 하나만큼만 기다린다.
    - DB 세션은 스레드 간에 나눠 쓰면 안 되므로, DB 조회는 여기서 먼저 끝내고
      스레드에는 문자열·숫자만 넘긴다
    - 입력이 같은 요청(복구 전후로 숫자가 안 바뀐 과제)은 한 번만 보낸다.
      동시에 보내면 둘 다 캐시에 없어 같은 요청이 두 번 나가기 때문이다
    """
    jobs: dict[str, tuple] = {}
    keys: list[str] = []
    for ctx, d in pairs:
        a = ctx.assignments[d["assignment_id"]]
        missed = db.scalar(
            select(ScheduledBlock.id).join(Task, ScheduledBlock.task_id == Task.id)
            .where(Task.assignment_id == a.id, ScheduledBlock.status == "missed")
            .limit(1)
        )
        job = (a.title, {k: v for k, v in d.items() if k != "reason"},
               _busy_descriptions(ctx, a.due_at), 1 if missed else 0)
        key = json.dumps(job, ensure_ascii=False, sort_keys=True, default=str)
        jobs.setdefault(key, job)
        keys.append(key)
    if not jobs:
        return

    def run(job: tuple) -> str:
        title, risk, busy, missed_count = job
        return risk_reason(title, risk, busy, missed_count, use_llm)

    unique = list(jobs)
    if use_llm and get_settings().llm_mode != "off" and len(unique) > 1:
        with ThreadPoolExecutor(max_workers=min(REASON_WORKERS, len(unique))) as pool:
            results = dict(zip(unique, pool.map(run, (jobs[k] for k in unique))))
    else:
        results = {k: run(jobs[k]) for k in unique}
    for (_, d), key in zip(pairs, keys):
        d["reason"] = results[key]


# ------------------------------------------------------------------ 직렬화

def block_out(ctx_tasks: dict[int, Task], assignments: dict[int, Assignment], task_id: int,
              start: datetime, end: datetime, status: str = "planned",
              block_id: int | None = None) -> dict:
    t = ctx_tasks[task_id]
    a = assignments.get(t.assignment_id)
    return {
        "id": block_id,
        "task_id": task_id,
        "assignment_id": t.assignment_id,
        "task_title": t.title,
        "assignment_title": a.title if a else None,
        "task_kind": t.kind,
        "start_at": start,
        "end_at": end,
        "status": status,
    }


def _fmt_range(start: datetime, end: datetime) -> str:
    return f"{start:%m/%d}({DOW_KO[sunday_based_dow(start)]}) {start:%H:%M}~{end:%H:%M}"


# ------------------------------------------------------------------ 계획 저장

def apply_blocks(db: Session, user: User, now: datetime,
                 blocks: list[tuple[int, datetime, datetime]]) -> None:
    """지난 미완료 블록은 missed로, 미래 계획은 새 블록으로 교체."""
    task_ids = _user_task_ids(db, user)
    if task_ids:
        for b in db.scalars(select(ScheduledBlock).where(
            ScheduledBlock.task_id.in_(task_ids), ScheduledBlock.status == "planned"
        )):
            if b.end_at <= now:
                b.status = "missed"
            else:
                db.delete(b)
    existing = set(task_ids)
    for task_id, start, end in blocks:
        if task_id in existing:
            db.add(ScheduledBlock(task_id=task_id, start_at=start, end_at=end, status="planned"))
    db.flush()


def run_and_save(db: Session, user: User, now: datetime) -> dict:
    ctx = build_context(db, user, now)
    result = plan(now, ctx.specs, ctx.fixed, prefs_of(user))
    apply_blocks(db, user, now, [(b.task_id, b.start, b.end) for b in result.blocks])
    db.commit()
    return plan_view(db, user, now)


def plan_view(db: Session, user: User, now: datetime, use_llm: bool = True) -> dict:
    ctx = build_context(db, user, now)
    saved = saved_future_blocks(db, ctx)
    return {
        "blocks": [block_out(ctx.tasks, ctx.assignments, b.task_id, b.start_at, b.end_at,
                             b.status, b.id) for b in saved],
        "risks": risks(db, ctx, current_result(db, ctx), use_llm=use_llm),
    }


# ------------------------------------------------------------------ 복구 제안 (⑤)

def make_proposal(db: Session, user: User, now: datetime, meta: dict | None = None,
                  overrides: Overrides | None = None) -> dict:
    before_ctx = build_context(db, user, now)
    risk_before = risks(db, before_ctx, current_result(db, before_ctx), with_reason=False)

    after_ctx = build_context(db, user, now, overrides)
    result = plan(now, after_ctx.specs, after_ctx.fixed, prefs_of(user))
    risk_after = risks(db, after_ctx, result, with_reason=False)
    # 복구 전후 이유 문장을 한 번에 모아 동시에 만든다
    fill_reasons(db, [(before_ctx, d) for d in risk_before] + [(after_ctx, d) for d in risk_after])

    # 변경점: 작업별로 이전 배치와 새 배치 비교
    old: dict[int, list[str]] = defaultdict(list)
    for b in saved_future_blocks(db, before_ctx):
        old[b.task_id].append(_fmt_range(b.start_at, b.end_at))
    new: dict[int, list[str]] = defaultdict(list)
    for b in result.blocks:
        new[b.task_id].append(_fmt_range(b.start, b.end))
    changes = []
    for tid in sorted(set(old) | set(new), key=lambda i: (after_ctx.tasks[i].assignment_id, i)):
        if old.get(tid) != new.get(tid):
            changes.append({
                "task_id": tid,
                "task_title": after_ctx.tasks[tid].title,
                "before": old.get(tid, []),
                "after": new.get(tid, []),
            })

    emergency_ids = {aid for aid, a in after_ctx.assignments.items() if a.emergency}
    if meta and meta.get("emergency_assignment_id"):
        emergency_ids.add(meta["emergency_assignment_id"])
    suggest = [r["assignment_id"] for r in risk_after
               if r["level"] == "danger" and r["assignment_id"] not in emergency_ids]

    for p in db.scalars(select(PlanProposal).where(
        PlanProposal.user_id == user.id, PlanProposal.status == "pending"
    )):
        p.status = "discarded"  # 새 제안이 나오면 이전 제안은 무효
    proposal = PlanProposal(
        user_id=user.id,
        blocks_json=[{"task_id": b.task_id, "start": b.start.isoformat(),
                      "end": b.end.isoformat()} for b in result.blocks],
        risk_before={"items": risk_before},
        risk_after={"items": risk_after},
        meta=meta or {},
    )
    db.add(proposal)
    db.commit()
    return {
        "id": proposal.id,
        "blocks": [block_out(after_ctx.tasks, after_ctx.assignments, b.task_id, b.start, b.end)
                   for b in result.blocks],
        "changes": changes,
        "risk_before": risk_before,
        "risk_after": risk_after,
        "suggest_emergency": suggest,
        "unscheduled": [{"task_id": k, "minutes": v} for k, v in result.unscheduled.items()],
    }


def accept_proposal(db: Session, user: User, now: datetime, proposal: PlanProposal) -> dict:
    meta = proposal.meta or {}
    eid = meta.get("emergency_assignment_id")
    if eid:
        a = db.get(Assignment, eid)
        if a is not None:
            a.emergency = True
            for tid, info in (meta.get("overrides") or {}).items():
                t = db.get(Task, int(tid))
                if t is None:
                    continue
                t.priority = info["priority"]
                t.reduced_minutes = info["reduced_minutes"]
                if info["priority"] == "optional" and t.status == "todo":
                    t.status = "skipped"
    blocks = [(b["task_id"], datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"]))
              for b in proposal.blocks_json]
    apply_blocks(db, user, now, blocks)
    proposal.status = "accepted"
    db.commit()
    return plan_view(db, user, now)
