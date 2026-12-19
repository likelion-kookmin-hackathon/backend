"""스케줄러 입력·출력 타입. DB와 무관한 순수 데이터라 테스트하기 쉽다."""

from dataclasses import dataclass, field
from datetime import date as date_type, datetime, time

SLOT_MINUTES = 15

# 선호 시간대 → (시작 시, 끝 시). 끝 24는 자정.
PREFERRED_WINDOWS = {
    "morning": (8, 12),
    "afternoon": (12, 18),
    "night": (18, 24),
    "dawn": (0, 4),
}


@dataclass(frozen=True)
class FixedEventSpec:
    start_time: time
    end_time: time
    day_of_week: int | None = None  # 0=일 … 6=토
    date: date_type | None = None  # 있으면 그날 한 번만


@dataclass(frozen=True)
class UserPrefs:
    preferred_time: str = "night"
    chunk_minutes: int = 60
    daily_max_minutes: int = 240
    sleep_start: time = time(1, 0)
    sleep_end: time = time(8, 0)


@dataclass(frozen=True)
class TaskSpec:
    id: int
    minutes: int  # 이미 k를 곱하고 15분 단위로 올린 값
    order_index: int
    depends_on: int | None = None


@dataclass(frozen=True)
class AssignmentSpec:
    id: int
    due_at: datetime
    buffer_minutes: int
    tasks: tuple[TaskSpec, ...]
    # 분배 모양 (SPEC §7.3)
    even_spread: bool = False  # 균등: 하루 배정량에 상한을 둬서 기간 전체에 퍼뜨림
    midpoint_split: bool = False  # 중간 마감: 앞 50%는 기간 중간까지, 나머지는 중간 이후에 몰아서


@dataclass(frozen=True)
class Block:
    task_id: int
    assignment_id: int
    start: datetime
    end: datetime

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass
class PlanResult:
    blocks: list[Block]
    unscheduled: dict[int, int]  # task_id → 배치하지 못한 분
    used_buffer: set[int]  # 버퍼 구간까지 써야 했던 assignment_id
    free_left: set[datetime] = field(default_factory=set)  # 아무도 안 쓴 빈 슬롯
    daily_used: dict[date_type, int] = field(default_factory=dict)
