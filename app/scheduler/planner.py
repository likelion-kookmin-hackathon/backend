"""마감일 역산 플래닝 (SPEC §4 ③).

확정된 방식: 마감이 빠른 과제부터(EDF) 현재 시각부터 앞쪽으로,
"마감 − 버퍼" 전까지 선호 시간대에 청크 단위로 채운다.
그래도 남으면 버퍼 구간(마감 전까지)을 쓰고, 그래도 남으면 unscheduled로 돌려준다.

분배 모양 (SPEC §7.3)
- even_spread: 과제별 하루 배정량 상한 = 남은 분량 ÷ 남은 날 수. 안 들어가면 상한을 풀고 다시 채운다
- midpoint_split: 앞 50% 분량은 기간 중간까지, 나머지는 중간 이후부터 채운다. 안 들어가면 중간 제약을 푼다
- 완벽주의형 수정 전용 시간, 시작 지연형 첫 미션은 작업(task) 행으로 만들어 넣는다 (services.shapes)
"""

import math
from collections import defaultdict
from datetime import datetime, timedelta

from app.clock import to_kst
from app.scheduler.availability import SLOT, ceil_to_slot, free_slots
from app.scheduler.types import (
    PREFERRED_WINDOWS,
    SLOT_MINUTES,
    AssignmentSpec,
    Block,
    FixedEventSpec,
    PlanResult,
    TaskSpec,
    UserPrefs,
)


def scaled_minutes(est_minutes: int, k: float) -> int:
    """배치 분량 = est × k, 15분 단위로 올림."""
    raw = est_minutes * k
    return max(SLOT_MINUTES, math.ceil(raw / SLOT_MINUTES - 1e-9) * SLOT_MINUTES)


def in_preferred(slot: datetime, preferred_time: str) -> bool:
    start_h, end_h = PREFERRED_WINDOWS.get(preferred_time, (0, 24))
    return start_h <= slot.hour < end_h


def topo_order(tasks: tuple[TaskSpec, ...]) -> list[TaskSpec]:
    """선행 작업이 먼저 오도록 정렬. 목록에 없는 선행 작업(이미 끝난 작업 등)은 무시한다."""
    ids = {t.id for t in tasks}
    remaining = sorted(tasks, key=lambda t: (t.order_index, t.id))
    placed: set[int] = set()
    out: list[TaskSpec] = []
    while remaining:
        for t in remaining:
            if t.depends_on is None or t.depends_on not in ids or t.depends_on in placed:
                out.append(t)
                placed.add(t.id)
                remaining.remove(t)
                break
        else:  # 순환 의존: order_index 순서로 그냥 넣는다
            out.extend(remaining)
            break
    return out


class _Board:
    """슬롯 점유 상태, 하루 작업량, 과제별 하루 배정량을 들고 다니는 작업판."""

    def __init__(self, slots: list[datetime], prefs: UserPrefs):
        self.free = set(slots)
        self.prefs = prefs
        self.daily_used: dict = defaultdict(int)
        self.assignment_daily: dict = defaultdict(int)  # (assignment_id, date) → 분

    def daily_left(self, slot: datetime) -> int:
        return self.prefs.daily_max_minutes - self.daily_used[slot.date()]

    def take(self, assignment_id: int, start: datetime, n_slots: int) -> None:
        for i in range(n_slots):
            self.free.discard(start + SLOT * i)
        d = start.date()
        self.daily_used[d] += n_slots * SLOT_MINUTES
        self.assignment_daily[(assignment_id, d)] += n_slots * SLOT_MINUTES

    def room(self, assignment_id: int, slot: datetime, per_day_cap: int | None) -> int:
        left = self.daily_left(slot)
        if per_day_cap is not None:
            left = min(left, per_day_cap - self.assignment_daily[(assignment_id, slot.date())])
        return left

    def fill(
        self,
        task: TaskSpec,
        assignment_id: int,
        earliest: datetime,
        deadline: datetime,
        minutes: int,
        per_day_cap: int | None = None,
        own_ends: set[datetime] | None = None,
    ) -> tuple[list[Block], int]:
        """earliest~deadline 사이에 minutes만큼 청크로 배치. (블록들, 남은 분) 반환."""
        blocks: list[Block] = []
        own_ends = own_ends if own_ends is not None else set()
        pref = self.prefs.preferred_time
        while minutes > 0:
            candidates = sorted(
                (
                    s
                    for s in self.free
                    if earliest <= s
                    and s + SLOT <= deadline
                    and s not in own_ends  # 같은 작업 청크 사이에는 최소 15분 쉰다
                    and self.room(assignment_id, s, per_day_cap) >= SLOT_MINUTES
                ),
                key=lambda s: (s.date(), not in_preferred(s, pref), s),
            )
            if not candidates:
                break
            start = candidates[0]
            limit = min(
                self.prefs.chunk_minutes, minutes, self.room(assignment_id, start, per_day_cap)
            )
            n = 1
            while (
                n * SLOT_MINUTES < limit
                and start + SLOT * n in self.free
                and start + SLOT * (n + 1) <= deadline
                and (start + SLOT * n).date() == start.date()
            ):
                n += 1
            self.take(assignment_id, start, n)
            end = start + SLOT * n
            blocks.append(Block(task.id, assignment_id, start, end))
            own_ends.add(end)
            minutes -= n * SLOT_MINUTES
        return blocks, minutes


def _even_cap(a: AssignmentSpec, board: _Board, now: datetime, target: datetime) -> int | None:
    days = {s.date() for s in board.free if now <= s < target}
    if not days:
        return None
    total = sum(t.minutes for t in a.tasks)
    per_day = math.ceil(total / len(days) / SLOT_MINUTES) * SLOT_MINUTES
    return max(per_day, SLOT_MINUTES * 2)


def plan(
    now: datetime,
    assignments: list[AssignmentSpec],
    fixed: list[FixedEventSpec],
    prefs: UserPrefs,
) -> PlanResult:
    now = ceil_to_slot(now)
    if not assignments:
        return PlanResult(blocks=[], unscheduled={}, used_buffer=set())

    horizon = max(to_kst(a.due_at) for a in assignments)
    board = _Board(free_slots(now, horizon, fixed, prefs), prefs)

    blocks: list[Block] = []
    unscheduled: dict[int, int] = {}
    used_buffer: set[int] = set()

    for a in sorted(assignments, key=lambda a: (to_kst(a.due_at), a.id)):
        due = to_kst(a.due_at)
        target = max(now, due - timedelta(minutes=a.buffer_minutes))
        cap = _even_cap(a, board, now, target) if a.even_spread else None
        midpoint = now + (target - now) / 2 if a.midpoint_split else None
        total = sum(t.minutes for t in a.tasks)
        cumulative = 0
        task_end: dict[int, datetime] = {}

        for t in topo_order(a.tasks):
            dep_end = now
            if t.depends_on in task_end:
                dep_end = max(dep_end, task_end[t.depends_on])

            # 시도 순서: (earliest, deadline, 하루 상한, 버퍼 사용 여부)
            attempts: list[tuple[datetime, datetime, int | None, bool]] = []
            if midpoint is not None:
                if cumulative < total / 2:  # 앞 50%: 중간까지
                    attempts.append((dep_end, midpoint, None, False))
                else:  # 뒤 50%: 중간 이후 몰아서
                    attempts.append((max(dep_end, midpoint), target, None, False))
            if cap is not None:
                attempts.append((dep_end, target, cap, False))
            attempts.append((dep_end, target, None, False))
            attempts.append((dep_end, due, None, True))

            placed: list[Block] = []
            own_ends: set[datetime] = set()
            left = t.minutes
            for earliest, deadline, day_cap, is_buffer in attempts:
                if left <= 0:
                    break
                more, left = board.fill(t, a.id, earliest, deadline, left, day_cap, own_ends)
                if more and is_buffer:
                    used_buffer.add(a.id)
                placed += more
            if left > 0:
                unscheduled[t.id] = left

            cumulative += t.minutes
            blocks += placed
            task_end[t.id] = max((b.end for b in placed), default=dep_end)

    blocks.sort(key=lambda b: b.start)
    return PlanResult(
        blocks=blocks,
        unscheduled=unscheduled,
        used_buffer=used_buffer,
        free_left=board.free,
        daily_used=dict(board.daily_used),
    )
