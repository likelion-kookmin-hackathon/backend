"""데모 운영용 API. 리허설마다 데이터를 처음 상태로 되돌린다."""

import secrets

from fastapi import APIRouter, Header, HTTPException

from app.config import get_settings
from app.schemas import PlanOut
from app.seed import reset_demo

router = APIRouter(prefix="/demo", tags=["기타"])


@router.post("/reset", response_model=PlanOut, summary="데모 데이터 초기화")
def reset(x_demo_token: str | None = Header(default=None, description="DEMO_RESET_TOKEN을 설정한 경우에만 필요")):
    """**데모 사용자의 데이터를 지우고** 데모 시드(페르소나 정하은, 과제 3개)로 다시 채운 뒤 계획까지 만든다.

    로그인한 사용자의 데이터는 지우지 않는다.

    - 데모 모드(`DEMO_NOW` 설정)에서만 동작한다. 아니면 403
    - 로그인한 사용자가 없으면 id가 1부터 다시 시작해 블록 번호가 매번 같다
    - 응답은 `POST /plan`과 같은 형식 (블록·위험도)
    """
    s = get_settings()
    if not s.demo_now:
        raise HTTPException(403, "데모 모드(DEMO_NOW 설정)에서만 초기화할 수 있어요")
    if s.demo_reset_token and not secrets.compare_digest(x_demo_token or "", s.demo_reset_token):
        raise HTTPException(403, "데모 초기화 토큰이 맞지 않아요")
    # DB 세션을 열지 않고 부른다: 열린 트랜잭션이 있으면 Postgres의 DROP TABLE이 기다린다
    return reset_demo()
