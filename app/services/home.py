"""홈 화면 숫자와 AI 일정 브리핑.

홈: 오늘 진행률, 지금·다음 작업, 이번 주 과제 개수와 집중 시간, 확인하지 않은 작업.
브리핑: 캘린더 위 카드 한 장. "무엇이 문제인지 + 무엇을 하면 되는지"를 한 번에 보여 준다.
브리핑은 읽기만 한다 (제안을 만들지 않는다). "일정 다시 짜기"는 프론트가 `POST /plan/propose`.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.features import fmt_minutes
from app.models import Assignment, ScheduledBlock, Task, User, WorkLog

UNCHECKED_LOOKBACK = timedelta(days=7)  # 이보다 오래된 미확인 작업은 다시 묻지 않는다


def _minutes(b: dict) -> int:
    return int((b["end_at"] - b["start_at"]).total_seconds() // 60)


def week_start_of(current: datetime) -> datetime:
    day = current.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday())  # 월요일 0시


def today_summary(today_blocks: list[dict], current: datetime) -> dict:
    """오늘 블록 기준 진행률. 분 단위로 센다 (짧은 블록과 긴 블록의 무게가 다르므로)."""
    planned = sum(_minutes(b) for b in today_blocks)
    done = sum(_minutes(b) for b in today_blocks if b["status"] == "done")
    current_block = next((b for b in today_blocks if b["status"] == "planned"
                          and b["start_at"] <= current < b["end_at"]), None)
    next_block = next((b for b in today_blocks if b["status"] == "planned"
                       and b["start_at"] > current), None)
    return {
        "planned_minutes": planned,
        "done_minutes": done,
        "progress": round(done / planned, 2) if planned else 0.0,
        "blocks_total": len(today_blocks),
        "blocks_done": sum(b["status"] == "done" for b in today_blocks),
        "current_block": current_block,
        "next_block": next_block,
    }


def _focus_minutes(db: Session, user: User, start: datetime, end: datetime) -> int:
    """실제로 작업한 시간 (완료 기록의 actual_minutes 합)."""
    return int(db.scalar(
        select(func.coalesce(func.sum(WorkLog.actual_minutes), 0))
        .join(Task, WorkLog.task_id == Task.id)
        .join(Assignment, Task.assignment_id == Assignment.id)
        .where(Assignment.user_id == user.id, WorkLog.created_at >= start, WorkLog.created_at < end)
    ))


def week_summary(db: Session, user: User, current: datetime) -> dict:
    """이번 주(월~일)에 마감인 과제 개수와 이번 주·지난주 집중 시간.

    지난주는 "지난주 같은 시각까지"만 센다. 월요일 저녁에 지난주 전체와 비교하면 늘 -100%가 된다.
    """
    start = week_start_of(current)
    end = start + timedelta(days=7)
    due_this_week = list(db.scalars(select(Assignment).where(
        Assignment.user_id == user.id, Assignment.due_at >= start, Assignment.due_at < end)))
    done = sum(a.status == "done" for a in due_this_week)
    focus = _focus_minutes(db, user, start, end)
    last = _focus_minutes(db, user, start - timedelta(days=7), current - timedelta(days=7))
    return {
        "assignments_total": len(due_this_week),
        "assignments_done": done,
        "assignments_upcoming": len(due_this_week) - done,
        "focus_minutes": focus,
        "last_week_focus_minutes": last,
        "focus_change": round((focus - last) / last, 2) if last else None,
    }


def unchecked_blocks(blocks_since: list[dict], current: datetime) -> list[dict]:
    """시간이 지났는데 완료도 '못 했어요'도 누르지 않은 블록 (오래된 순)."""
    return [b for b in blocks_since if b["status"] == "planned" and b["end_at"] <= current]


def _shortage(r: dict) -> int:
    """마감 전까지 모자란 분. 배치 못 한 분량과, 여유 시간을 다 써도 모자란 분량 중 큰 값."""
    return max(r["unscheduled_minutes"], r["needed_minutes"] - r["assigned_minutes"] - r["spare_minutes"], 0)


def briefing(risks: list[dict], assignments: dict[int, Assignment], unchecked: list[dict],
             today: dict) -> dict:
    """우선순위: 확인 안 한 작업 → 시간이 모자란 과제 → 빠듯한 과제 → 문제 없음.

    확인 안 한 작업이 먼저인 이유: 지나간 작업은 완료 표시가 없으면 '안 한 작업'으로 계산돼
    바로 위험(danger)이 된다. 실제로는 했을 수도 있으니, 다시 짜자고 하기 전에 먼저 묻는다.
    """
    active = [r for r in risks if r["assignment_id"] in assignments]
    if unchecked:
        b = unchecked[0]
        n = len(unchecked)
        when = f"{b['start_at']:%m/%d %H:%M}"
        return {"level": "caution", "headline": f"확인하지 않은 작업이 {n}개 있어요",
                "message": f"'{b['task_title']}'({when}) 끝냈나요? 완료했는지 알려 주시면 남은 일정을 다시 맞춰 드려요",
                "action": "check_blocks", "assignment_id": b["assignment_id"],
                "shortage_minutes": 0, "block_id": b["id"]}

    danger = sorted((r for r in active if r["level"] == "danger"), key=_shortage, reverse=True)
    if danger:
        r = danger[0]
        title = assignments[r["assignment_id"]].title
        short = _shortage(r)
        headline = (f"'{title}' 마감까지 작업 시간이 {fmt_minutes(short)} 부족해요" if short
                    else f"'{title}' 마감이 위험해요")
        return {"level": "danger", "headline": headline,
                "message": r["reason"] or "일정을 다시 짜면 옮길 수 있는 시간과 줄일 작업을 찾아 드려요",
                "action": "replan", "assignment_id": r["assignment_id"],
                "shortage_minutes": short, "block_id": None}

    caution = sorted((r for r in active if r["level"] == "caution"),
                     key=lambda r: r["ratio"] if r["ratio"] is not None else 99)
    if caution:
        r = caution[0]
        title = assignments[r["assignment_id"]].title
        return {"level": "caution", "headline": f"'{title}' 일정이 빠듯해요",
                "message": r["reason"] or "하루라도 밀리면 마감이 위험해져요. 미리 일정을 다시 짜 둘까요?",
                "action": "replan", "assignment_id": r["assignment_id"],
                "shortage_minutes": 0, "block_id": None}

    left = today["planned_minutes"] - today["done_minutes"]
    if today["blocks_total"] == 0:
        headline = "오늘은 예정된 작업이 없어요"
    elif left <= 0:
        headline = "오늘 계획을 모두 끝냈어요"
    else:
        headline = f"오늘 남은 작업은 {fmt_minutes(left)}이에요"
    return {"level": "safe", "headline": headline,
            "message": "지금 속도면 모든 마감을 지킬 수 있어요" if active else "과제를 추가하면 AI가 일정을 짜 드려요",
            "action": None, "assignment_id": None, "shortage_minutes": 0, "block_id": None}
