"""현재 시각은 반드시 여기서만 얻는다. DEMO_NOW가 있으면 그 시각으로 고정된다."""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import get_settings

KST = ZoneInfo("Asia/Seoul")


def to_kst(dt: datetime) -> datetime:
    """시간대 없는 값은 한국 시간으로 보고, 있는 값은 한국 시간으로 바꾼다."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def now() -> datetime:
    demo = get_settings().demo_now
    if demo:
        return to_kst(datetime.fromisoformat(demo))
    return datetime.now(KST)


def sunday_based_dow(dt) -> int:
    """0=일 … 6=토 (FullCalendar daysOfWeek 규칙). Python weekday()는 0=월이다."""
    return (dt.weekday() + 1) % 7
