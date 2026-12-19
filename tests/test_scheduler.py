"""역산 플래닝·위험도 단위 테스트.

기준 시각: 2026-12-14(월) 18:00 KST. 2026-12-14는 월요일이다.
"""

from datetime import date, datetime, time, timedelta

from app.clock import KST
from app.scheduler.availability import free_slots
from app.scheduler.planner import plan, scaled_minutes, topo_order
from app.scheduler.risk import assess, level_of
from app.scheduler.types import AssignmentSpec, FixedEventSpec, TaskSpec, UserPrefs

MON_18 = datetime(2026, 12, 14, 18, 0, tzinfo=KST)
PREFS = UserPrefs(preferred_time="night", chunk_minutes=60, daily_max_minutes=240)


def at(day: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 12, day, h, m, tzinfo=KST)


def one_task_assignment(minutes: int, due: datetime, buffer: int = 0, aid: int = 1, tid: int = 10):
    return AssignmentSpec(aid, due, buffer, (TaskSpec(tid, minutes, 1),))


# ---------- 가용 시간 ----------

def test_sleep_is_excluded():
    slots = free_slots(at(14, 0), at(15, 0), [], PREFS)  # 월 00:00 ~ 화 00:00
    assert at(14, 0, 45) in slots
    assert at(14, 1) not in slots and at(14, 7, 45) not in slots  # 01~08 수면
    assert at(14, 8) in slots


def test_weekly_event_blocks_every_matching_weekday():
    tue_class = FixedEventSpec(time(10, 0), time(12, 0), day_of_week=2)  # 2=화
    slots = free_slots(at(14, 8), at(23, 0), [tue_class], PREFS)
    for tue in (15, 22):
        assert at(tue, 10) not in slots and at(tue, 11, 45) not in slots
        assert at(tue, 12) in slots
    assert at(14, 10) in slots  # 월요일은 비어 있음


def test_one_off_event_blocks_only_its_date():
    meeting = FixedEventSpec(time(19, 0), time(21, 0), date=date(2026, 12, 16))
    slots = free_slots(at(14, 8), at(24, 0), [meeting], PREFS)
    assert at(16, 19) not in slots
    assert at(23, 19) in slots  # 다음 주 수요일은 영향 없음


def test_start_is_rounded_up_to_slot():
    slots = free_slots(at(14, 18, 7), at(14, 19), [], PREFS)
    assert slots[0] == at(14, 18, 15)


def test_overnight_sleep_window():
    prefs = UserPrefs(sleep_start=time(23, 0), sleep_end=time(7, 0))
    slots = free_slots(at(14, 20), at(15, 9), [], prefs)
    assert at(14, 22, 45) in slots
    assert at(14, 23) not in slots and at(15, 6, 45) not in slots
    assert at(15, 7) in slots


# ---------- 배치 분량 ----------

def test_scaled_minutes_rounds_up_to_15():
    assert scaled_minutes(90, 1.0) == 90
    assert scaled_minutes(60, 1.6) == 105  # 96 → 105
    assert scaled_minutes(10, 1.0) == 15


# ---------- 플래닝 ----------

def test_places_in_preferred_window_first():
    a = one_task_assignment(60, due=at(18, 23, 59))
    r = plan(at(15, 9), [a], [], PREFS)  # 화 09:00, 오전이 비어 있어도
    assert r.blocks[0].start == at(15, 18)  # 그날 밤(18시~)부터


def test_falls_back_to_non_preferred_when_window_full():
    job = FixedEventSpec(time(18, 0), time(23, 59), day_of_week=2)  # 화 저녁 알바
    a = one_task_assignment(60, due=at(15, 23, 59))
    r = plan(at(15, 9), [a], [job], PREFS)
    assert r.blocks[0].start == at(15, 9)
    assert not r.unscheduled


def test_chunks_respect_chunk_size_and_break():
    a = one_task_assignment(120, due=at(18, 23, 59))
    r = plan(MON_18, [a], [], PREFS)
    assert [b.minutes for b in r.blocks] == [60, 60]
    first, second = r.blocks
    assert second.start > first.end  # 같은 작업 청크 사이에 쉼


def test_dependency_order():
    tasks = (TaskSpec(2, 60, 2, depends_on=1), TaskSpec(1, 60, 1))
    a = AssignmentSpec(1, at(18, 23, 59), 0, tasks)
    r = plan(MON_18, [a], [], PREFS)
    end_1 = max(b.end for b in r.blocks if b.task_id == 1)
    start_2 = min(b.start for b in r.blocks if b.task_id == 2)
    assert start_2 >= end_1


def test_topo_order_ignores_missing_dependency():
    # 선행 작업(99)이 이미 끝나서 목록에 없으면 무시
    out = topo_order((TaskSpec(2, 30, 2, depends_on=99), TaskSpec(1, 30, 1)))
    assert [t.id for t in out] == [1, 2]


def test_daily_max_is_respected():
    prefs = UserPrefs(preferred_time="night", chunk_minutes=60, daily_max_minutes=120)
    a = one_task_assignment(240, due=at(20, 23, 59))
    r = plan(at(14, 8), [a], [], prefs)
    per_day: dict = {}
    for b in r.blocks:
        per_day[b.start.date()] = per_day.get(b.start.date(), 0) + b.minutes
    assert max(per_day.values()) <= 120
    assert sum(per_day.values()) == 240


def test_edf_earlier_deadline_goes_first():
    late = one_task_assignment(60, due=at(20, 23, 59), aid=1, tid=10)
    early = one_task_assignment(60, due=at(16, 23, 59), aid=2, tid=20)
    r = plan(MON_18, [late, early], [], PREFS)
    first = r.blocks[0]
    assert first.assignment_id == 2


def test_buffer_is_kept_when_possible():
    a = one_task_assignment(60, due=at(18, 23, 59), buffer=24 * 60)
    r = plan(MON_18, [a], [], PREFS)
    assert all(b.end <= at(17, 23, 59) for b in r.blocks)
    assert not r.used_buffer


def test_uses_buffer_when_needed_then_reports_unscheduled():
    # 월 18:00~ 화 23:59 마감, 하루 최대 240분. 버퍼 24시간이면 목표는 월 23:59
    a = one_task_assignment(300, due=at(15, 23, 59), buffer=24 * 60)
    r = plan(MON_18, [a], [], PREFS)
    assert 1 in r.used_buffer
    placed = sum(b.minutes for b in r.blocks)
    assert placed + r.unscheduled.get(10, 0) == 300
    assert all(b.end <= at(15, 23, 59) for b in r.blocks)


def test_impossible_assignment_reports_unscheduled():
    a = one_task_assignment(600, due=at(14, 22, 0))
    r = plan(MON_18, [a], [], PREFS)
    assert r.unscheduled[10] == 600 - sum(b.minutes for b in r.blocks)
    assert r.unscheduled[10] > 0


def test_no_block_overlaps_fixed_event_or_other_block():
    job = FixedEventSpec(time(18, 0), time(22, 0), day_of_week=3)  # 수 알바
    a1 = AssignmentSpec(1, at(18, 23, 59), 0, (TaskSpec(1, 180, 1), TaskSpec(2, 120, 2, 1)))
    a2 = AssignmentSpec(2, at(17, 23, 59), 0, (TaskSpec(3, 240, 1),))
    r = plan(MON_18, [a1, a2], [job], PREFS)
    blocks = sorted(r.blocks, key=lambda b: b.start)
    for x, y in zip(blocks, blocks[1:]):
        assert x.end <= y.start
    for b in blocks:
        if b.start.date() == date(2026, 12, 16):
            assert b.end <= at(16, 18) or b.start >= at(16, 22)


# ---------- 위험도 ----------

def test_level_thresholds():
    assert level_of(1.3) == "safe"
    assert level_of(1.29) == "caution"
    assert level_of(1.0) == "caution"
    assert level_of(0.99) == "danger"
    assert level_of(None) == "safe"


def test_plenty_of_time_is_safe():
    a = one_task_assignment(60, due=at(20, 23, 59))
    r = plan(MON_18, [a], [], PREFS)
    risk = assess(a, r, MON_18, PREFS)
    assert risk.level == "safe"
    assert risk.assigned_minutes == 60
    assert risk.spare_minutes > 0


def test_unschedulable_is_danger():
    a = one_task_assignment(600, due=at(14, 22, 0))
    r = plan(MON_18, [a], [], PREFS)
    risk = assess(a, r, MON_18, PREFS)
    assert risk.level == "danger"
    assert risk.unscheduled_minutes > 0


def test_competition_lowers_ratio():
    """같은 기간에 과제가 하나 더 생기면 빈 시간을 나눠 써서 여유율이 떨어진다."""
    target = one_task_assignment(240, due=at(16, 23, 59), aid=1, tid=10)
    alone = assess(target, plan(MON_18, [target], [], PREFS), MON_18, PREFS)
    rival = one_task_assignment(360, due=at(15, 23, 59), aid=2, tid=20)
    both = plan(MON_18, [target, rival], [], PREFS)
    shared = assess(target, both, MON_18, PREFS)
    assert shared.ratio < alone.ratio
