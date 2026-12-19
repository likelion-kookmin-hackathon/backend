from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 로컬 기본은 SQLite. Supabase는 postgresql+psycopg://... 형태로 .env에 넣는다.
    database_url: str = "sqlite:///./dev.db"
    # 데모용 현재 시각 고정. 예: 2026-12-15T21:00:00 (시간대 없으면 Asia/Seoul로 본다)
    demo_now: str | None = None
    # POST /demo/reset 보호용 (선택). 두면 X-Demo-Token 헤더가 같아야 초기화된다
    demo_reset_token: str | None = None
    # Anthropic SDK가 ANTHROPIC_API_KEY 환경변수를 직접 읽는다 (여기선 존재 여부만 참고)
    anthropic_api_key: str | None = None
    llm_model: str = "claude-opus-5-5"
    # live: 캐시에 없으면 API 호출 / cache_only: 캐시만 (데모 네트워크 장애 대비) / off: 항상 규칙 기반
    llm_mode: str = "live"
    llm_cache_dir: str = ".llm_cache"
    llm_timeout_seconds: float = 60.0
    # 쉼표로 구분한 프론트 주소 목록
    cors_origins: str = "http://localhost:3000"
    # 주소가 매번 바뀌는 미리보기 배포용 정규식. 예: https://.*\\.vercel\\.app
    cors_origin_regex: str | None = None
    # 구글 로그인 (Supabase Auth). 예: https://abcd1234.supabase.co
    # 이 주소의 JWKS(공개키)로 프론트가 보낸 access token을 검증한다
    supabase_url: str | None = None
    # 예전 방식(HS256) 프로젝트일 때만: Supabase 대시보드의 Legacy JWT Secret
    supabase_jwt_secret: str | None = None
    # true면 토큰 없는 요청을 401로 막는다. false(기본)면 토큰 없는 요청은 데모 사용자로 본다
    auth_required: bool = False
    # 시연용 테스트 계정 이메일 (선택). 이 이메일로 로그인하면 데모 사용자(정하은)로 연결되고
    # 토큰이 있어도 DEMO_NOW 시각을 쓴다. 시드 데이터와 /demo/reset을 그대로 시연에 쓰기 위함
    demo_account_email: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
