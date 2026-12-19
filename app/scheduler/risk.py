"""마감 위험도 (SPEC §4 ④).

여유율 = (이 과제에 배정된 시간 + 마감 전까지 아무 과제에도 배정되지 않은 빈 시간)
        / (남은 예상 시간 × k)

빈 시간은 하루 최대 작업량을 넘지 않는 만큼만 센다. 쓸 수 없는 시간까지 세면 여유율이 부풀려진다.
분모의 k는 TaskSpec.minutes에 이미 곱해져 있다.

등급: 배치되지 못한 작업이 남아 있으면 여유율과 상관없이 danger.
여유율은 '다시 배치하면 쓸 수 있는 시간'까지 세므로, 계획이 깨진 상태(못 한 작업이
아직 재배치되지 않음)를 드러내려면 이 규칙이 필요하다. 복구 후에는 여유율대로 등급이 나온다.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from app.clock import to_kst
from app.scheduler.types import SLOT_MINUTES, AssignmentSpec, PlanResult, UserPrefs

SAFE_AT = 1.3
CAUTION_AT = 1.0


@dataclass(frozen=True)
class RiskResult:
    assignment_id: int
    ratio: float | None  # 남은 작업이 없으면 None
    level: str  # safe / caution / danger
    assigned_minutes: int
    spare_minutes: int
    needed_minutes: int
    unscheduled_minutes: int


def level_of(ratio: float | None) -> str:
    if ratio is None or ratio >= SAFE_AT:
        return "safe"
    if ratio >= CAUTION_AT:
        return "caution"
    return "danger"


def spare_minutes_before(
    deadline: datetime, now: datetime, result: PlanResult, prefs: UserPrefs
) -> int:
    per_day: dict = defaultdict(int)
    for s in result.free_left:
        if now <= s and s < deadline:
            per_day[s.date()] += SLOT_MINUTES
    total = 0
    for d, free_min in per_day.items():
        cap = max(0, prefs.daily_max_minutes - result.daily_used.get(d, 0))
        total += min(free_min, cap)
    return total


def assess(
    assignment: AssignmentSpec, result: PlanResult, now: datetime, prefs: UserPrefs
) -> RiskResult:
    due = to_kst(assignment.due_at)
    task_ids = {t.id for t in assignment.tasks}
    needed = sum(t.minutes for t in assignment.tasks)
    assigned = sum(
        b.minutes for b in result.blocks if b.task_id in task_ids and b.end <= due
    )
    spare = spare_minutes_before(due, to_kst(now), result, prefs)
    unscheduled = sum(result.unscheduled.get(t, 0) for t in task_ids)

    raw = None if needed == 0 else (assigned + spare) / needed
    level = "danger" if unscheduled > 0 else level_of(raw)
    return RiskResult(
        assignment_id=assignment.id,
        ratio=None if raw is None else round(raw, 2),
        level=level,
        assigned_minutes=assigned,
        spare_minutes=spare,
        needed_minutes=needed,
        unscheduled_minutes=unscheduled,
    )
