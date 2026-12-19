"""가용 시간 = 전체 − 수면 − 고정 일정 (SPEC §4 ③-1). 15분 슬롯 단위로 계산한다."""

from datetime import date, datetime, timedelta

from app.clock import sunday_based_dow, to_kst
from app.scheduler.types import SLOT_MINUTES, FixedEventSpec, UserPrefs

SLOT = timedelta(minutes=SLOT_MINUTES)


def ceil_to_slot(dt: datetime) -> datetime:
    dt = to_kst(dt).replace(second=0, microsecond=0)
    extra = dt.minute % SLOT_MINUTES
    if extra:
        dt += timedelta(minutes=SLOT_MINUTES - extra)
    return dt


def _dates(start: datetime, end: datetime) -> list[date]:
    d, last = start.date() - timedelta(days=1), end.date()
    out = []
    while d <= last:
        out.append(d)
        d += timedelta(days=1)
    return out


def busy_intervals(
    start: datetime, end: datetime, fixed: list[FixedEventSpec], prefs: UserPrefs
) -> list[tuple[datetime, datetime]]:
    tz = start.tzinfo
    out: list[tuple[datetime, datetime]] = []
    for d in _dates(start, end):
        # 수면: 01:00~08:00처럼 같은 날일 수도, 23:00~07:00처럼 자정을 넘을 수도 있다
        s = datetime.combine(d, prefs.sleep_start, tz)
        e = datetime.combine(d, prefs.sleep_end, tz)
        if e <= s:
            e += timedelta(days=1)
        out.append((s, e))

        dow = sunday_based_dow(d)
        for ev in fixed:
            applies = ev.date == d if ev.date is not None else ev.day_of_week == dow
            if applies:
                out.append(
                    (datetime.combine(d, ev.start_time, tz), datetime.combine(d, ev.end_time, tz))
                )
    return out


def free_slots(
    start: datetime, end: datetime, fixed: list[FixedEventSpec], prefs: UserPrefs
) -> list[datetime]:
    """[start, end) 안에서 비어 있는 15분 슬롯의 시작 시각 목록 (오름차순)."""
    start = ceil_to_slot(start)
    end = to_kst(end)
    busy = busy_intervals(start, end, fixed, prefs)
    slots = []
    s = start
    while s + SLOT <= end:
        if not any(b0 < s + SLOT and s < b1 for b0, b1 in busy):
            slots.append(s)
        s += SLOT
    return slots
