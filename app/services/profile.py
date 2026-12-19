"""사용자 설정, 성향 유형 분류 (SPEC ① · §7.3), 분배 방식 설정값."""

from sqlalchemy.orm import Session

from app.models import DEMO_USER_ID, User, UserK
from app.scheduler.types import UserPrefs

TYPES = ("perfectionist", "planner", "deadline_driven", "slow_starter")  # §7.3 규칙 순서

TYPE_TO_MODE = {
    "planner": "uniform",
    "deadline_driven": "midterm",
    "perfectionist": "time_limit",
    "slow_starter": "small_first",
}

# 분배 방식 → 버퍼(분) · 모양 (§7.3)
MODES = {
    "uniform": {"buffer_minutes": 24 * 60, "label": "균등 분배"},
    "midterm": {"buffer_minutes": 12 * 60, "label": "중간 마감 + 후반 집중"},
    "time_limit": {"buffer_minutes": 24 * 60, "label": "제한 시간 + 수정 전용 시간"},
    "small_first": {"buffer_minutes": 36 * 60, "label": "작은 첫 미션"},
}
DEFAULT_MODE = "uniform"


def get_user(db: Session) -> User:
    user = db.get(User, DEMO_USER_ID)
    if user is None:
        user = User(id=DEMO_USER_ID)
        db.add(user)
        db.commit()
    return user


def prefs_of(user: User) -> UserPrefs:
    return UserPrefs(
        preferred_time=user.preferred_time,
        chunk_minutes=user.chunk_minutes,
        daily_max_minutes=user.daily_max_minutes,
        sleep_start=user.sleep_start,
        sleep_end=user.sleep_end,
    )


def resolve_mode(distribution_mode: str | None, user: User) -> str:
    if distribution_mode in MODES:
        return distribution_mode
    return TYPE_TO_MODE.get(user.type_primary or "", DEFAULT_MODE)


def get_k(db: Session, user_id: int, category: str) -> float:
    row = db.get(UserK, (user_id, category))
    return row.k if row else 1.0


def classify(answers: dict) -> tuple[str, str | None, dict[str, int]]:
    """§7.3 초기 유형 분류. 주 유형은 규칙 1~4 순서, 보조 유형은 점수 2등 (동점이면 규칙 순서)."""
    q1, q2, q3 = answers["q1_start"], answers["q2_keep_plan"], answers["q3_revise"]
    early = q1 in ("immediately", "week_before")
    late = q1 in ("day_before", "same_day")

    scores = {
        "perfectionist": (2 if q3 == "yes" else 1 if q3 == "sometimes" else 0),
        "planner": int(early) + int(q2 == "mostly"),
        "deadline_driven": int(late) + int(q2 in ("mostly", "half")),
        "slow_starter": int(q2 == "rarely") + int(q1 == "same_day"),
    }

    if q3 == "yes":
        primary = "perfectionist"
    elif early and q2 == "mostly":
        primary = "planner"
    elif late and q2 in ("mostly", "half"):
        primary = "deadline_driven"
    else:
        primary = "slow_starter"

    others = [t for t in TYPES if t != primary and scores[t] > 0]
    secondary = max(others, key=lambda t: (scores[t], -TYPES.index(t))) if others else None
    return primary, secondary, scores
