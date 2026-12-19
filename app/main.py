from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  (테이블 등록)
from app.clock import RealClockMiddleware, now
from app.config import get_settings
from app.db import SessionLocal, create_tables, engine, sync_id_sequences
from app.docs import API_DESCRIPTION, OPENAPI_TAGS, SWAGGER_UI_PARAMETERS
from app.models import DEMO_USER_ID, User
from app.routers import assignments, demo, fixed_events, me, plan


def init_db(bind=engine, session_factory=SessionLocal) -> None:
    """해커톤용: 마이그레이션 도구 없이 테이블을 만들고 데모 사용자를 넣는다."""
    create_tables(bind)
    with session_factory() as db:
        if db.get(User, DEMO_USER_ID) is None:
            db.add(User(id=DEMO_USER_ID))
            db.commit()
    sync_id_sequences(bind)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Re:mind API",
    summary="계획이 틀어져도 마감은 지켜주는, 대학생 과제 전용 AI 마감 내비게이션",
    description=API_DESCRIPTION,
    version="0.1.0",
    openapi_tags=OPENAPI_TAGS,
    swagger_ui_parameters=SWAGGER_UI_PARAMETERS,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_origin_regex=get_settings().cors_origin_regex or None,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RealClockMiddleware)  # 요청마다 데모 시계(DEMO_NOW)/실제 시계를 정한다
app.include_router(me.router)
app.include_router(fixed_events.router)
app.include_router(assignments.router)
app.include_router(plan.router)
app.include_router(demo.router)


@app.get("/health", tags=["기타"], summary="서버 상태·현재 시각")
def health():
    return {"service": "Re:mind", "status": "ok", "now": now().isoformat()}
