"""구글 로그인 (Supabase Auth) — 요청한 사용자 찾기.

프론트가 Supabase로 구글 로그인을 하면 access token(JWT)을 받는다. 그 토큰을
`Authorization: Bearer <token>`으로 보내면 여기서 검증하고 우리 사용자로 바꾼다.

- 토큰 없음: 데모 사용자 (AUTH_REQUIRED=true면 401). 심사·시연은 로그인 없이 그대로 본다
- 토큰 있음: 서명·만료·대상(authenticated)을 검증하고, 처음 보는 계정이면 사용자를 새로 만든다
- 토큰이 잘못됨: 401. 데모 사용자로 조용히 넘기면 프론트의 로그인 버그가 가려진다
- DEMO_ACCOUNT_EMAIL로 로그인: 데모 사용자(시드 데이터)에 연결하고 DEMO_NOW 시각을 쓴다
"""

from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clock import use_demo_clock
from app.config import get_settings
from app.db import get_db
from app.models import DEMO_USER_ID, AuthAccount, User
from app.services.profile import get_user

AUDIENCE = "authenticated"  # Supabase가 로그인한 사용자 토큰에 넣는 aud
ASYMMETRIC = ["ES256", "RS256"]  # JWKS(공개키)로 검증하는 알고리즘

bearer = HTTPBearer(auto_error=False, description="Supabase 로그인 후 받은 access token")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    # 공개키를 받아 두고 재사용한다 (요청마다 Supabase에 묻지 않음)
    return jwt.PyJWKClient(f"{url}/auth/v1/.well-known/jwks.json", cache_keys=True, timeout=5)


def verify_token(token: str) -> dict:
    """Supabase access token을 검증하고 내용(claims)을 돌려준다. 실패하면 HTTPException."""
    s = get_settings()
    url = s.supabase_url.rstrip("/") if s.supabase_url else None
    if not url and not s.supabase_jwt_secret:
        raise HTTPException(503, "서버에 로그인 설정(SUPABASE_URL)이 없어요")

    try:
        alg = jwt.get_unverified_header(token).get("alg")
    except jwt.PyJWTError:
        raise _unauthorized("토큰 형식이 올바르지 않아요")

    # 알고리즘은 토큰 머리글이 아니라 서버 설정으로 정한다 (alg 바꿔치기 공격 방지)
    if alg == "HS256" and s.supabase_jwt_secret:
        key, algorithms = s.supabase_jwt_secret, ["HS256"]
    elif alg in ASYMMETRIC and url:
        try:
            key = _jwks_client(url).get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientConnectionError:
            raise HTTPException(503, "로그인 공개키를 가져오지 못했어요. 잠시 후 다시 시도해 주세요")
        except jwt.PyJWTError:
            raise _unauthorized("토큰 서명 키를 찾을 수 없어요")
        algorithms = ASYMMETRIC
    else:
        raise _unauthorized("지원하지 않는 토큰이에요")

    try:
        return jwt.decode(
            token, key, algorithms=algorithms, audience=AUDIENCE,
            issuer=f"{url}/auth/v1" if url else None,
            options={"require": ["exp", "sub"]},
            leeway=30,  # 서버 간 시계 차이 허용 (초)
        )
    except jwt.ExpiredSignatureError:
        raise _unauthorized("로그인이 만료됐어요. 다시 로그인해 주세요")
    except jwt.PyJWTError:
        raise _unauthorized("토큰을 확인할 수 없어요")


def _display_name(claims: dict) -> str:
    meta = claims.get("user_metadata") or {}
    name = meta.get("full_name") or meta.get("name")
    if not name and claims.get("email"):
        name = claims["email"].split("@")[0]
    return (name or "사용자")[:50]


def _is_demo_account(claims: dict) -> bool:
    wanted = get_settings().demo_account_email
    email = claims.get("email")
    return bool(wanted and email and email.strip().lower() == wanted.strip().lower())


def user_for_claims(db: Session, claims: dict) -> User:
    """토큰의 사용자(sub)에 연결된 우리 사용자. 없으면 만든다 (테스트 계정이면 데모 사용자에 연결)."""
    sub = str(claims["sub"])
    account = db.get(AuthAccount, sub)
    if account is None:
        if _is_demo_account(claims):
            # Supabase에서 테스트 계정을 다시 만들면 sub가 바뀐다. 예전 연결은 지우고 새로 잇는다
            db.execute(delete(AuthAccount).where(AuthAccount.user_id == DEMO_USER_ID))
            user = get_user(db)
        else:
            user = User(name=_display_name(claims))
            db.add(user)
            db.flush()
        db.add(AuthAccount(sub=sub, user_id=user.id, email=claims.get("email")))
        try:
            db.commit()
        except IntegrityError:
            # 첫 로그인 직후 요청 두 개가 동시에 와서 다른 쪽이 먼저 만든 경우
            db.rollback()
            account = db.get(AuthAccount, sub)
            if account is None:
                raise
        else:
            return user
    if account.user_id != DEMO_USER_ID and _is_demo_account(claims):
        # 일반 사용자로 먼저 연결됐다가 나중에 DEMO_ACCOUNT_EMAIL을 이 이메일로 맞춘 경우: 데모 사용자로 다시 잇는다
        db.execute(delete(AuthAccount).where(AuthAccount.user_id == DEMO_USER_ID, AuthAccount.sub != sub))
        account.user_id = DEMO_USER_ID
        db.commit()
    return db.get(User, account.user_id)


def _resolve_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        if get_settings().auth_required:
            raise _unauthorized("로그인이 필요해요")
        return get_user(db)
    return user_for_claims(db, verify_token(creds.credentials))


async def current_user(user: User = Depends(_resolve_user)) -> User:
    """모든 API가 쓰는 '요청한 사용자'. 라우터에서 `user: User = Depends(current_user)`.

    데모 사용자면 토큰이 있어도 DEMO_NOW를 쓰게 한다. async인 이유: 동기 의존성은 복사한
    컨텍스트의 스레드에서 돌아 시계 설정이 엔드포인트에 전달되지 않는다. async 의존성은 요청
    태스크에서 바로 돌고, 그 뒤 엔드포인트는 이 컨텍스트를 복사해 실행된다.
    """
    if user.id == DEMO_USER_ID:
        use_demo_clock()
    return user
