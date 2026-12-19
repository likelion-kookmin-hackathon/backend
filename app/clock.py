"""현재 시각은 반드시 여기서만 얻는다.

DEMO_NOW가 있으면 **데모 사용자(토큰 없는 요청)** 의 시각은 그 값으로 고정된다.
로그인한 사용자의 요청은 실제 시각을 쓴다 (실제 과제로 테스트할 수 있게). 요청마다
어느 시계를 쓸지는 `RealClockMiddleware`가 정하고, 시연용 테스트 계정(데모 사용자에 연결)은
`current_user`가 `use_demo_clock()`으로 다시 DEMO_NOW로 돌린다.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import get_settings

KST = ZoneInfo("Asia/Seoul")

# 이 요청이 실제 시각을 쓰는지. 기본값 False = DEMO_NOW를 따른다 (시드·스크립트·토큰 없는 요청)
_real_clock: ContextVar[bool] = ContextVar("real_clock", default=False)


def to_kst(dt: datetime) -> datetime:
    """시간대 없는 값은 한국 시간으로 보고, 있는 값은 한국 시간으로 바꾼다."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def now() -> datetime:
    demo = get_settings().demo_now
    if demo and not _real_clock.get():
        return to_kst(datetime.fromisoformat(demo))
    return datetime.now(KST)


def use_demo_clock() -> None:
    """이 요청의 나머지는 DEMO_NOW를 쓴다 (테스트 계정으로 로그인한 데모 사용자).

    미들웨어의 `real_clock`이 요청이 끝날 때 원래 값으로 되돌리므로 다른 요청에 새지 않는다.
    """
    _real_clock.set(False)


@contextmanager
def real_clock(enabled: bool = True):
    """이 블록 안에서는 DEMO_NOW를 무시하고 실제 시각을 쓴다."""
    token = _real_clock.set(enabled)
    try:
        yield
    finally:
        _real_clock.reset(token)


class RealClockMiddleware:
    """Bearer 토큰이 있는 요청(로그인 사용자)은 실제 시각, 없는 요청(데모 사용자)은 DEMO_NOW.

    의존성(Depends)에서 정하지 않는 이유: FastAPI는 동기 의존성과 동기 엔드포인트를 각각
    다른 스레드에서 컨텍스트를 복사해 실행하므로, 의존성에서 바꾼 값이 엔드포인트에 전달되지 않는다.
    ASGI 미들웨어에서 정하면 그 아래 모든 실행에 복사된다. 토큰이 잘못됐으면 어차피 401이다.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        has_token = any(
            k == b"authorization" and v[:7].lower() == b"bearer "
            for k, v in scope.get("headers", [])
        )
        with real_clock(has_token):
            await self.app(scope, receive, send)


def sunday_based_dow(dt) -> int:
    """0=일 … 6=토 (FullCalendar daysOfWeek 규칙). Python weekday()는 0=월이다."""
    return (dt.weekday() + 1) % 7
