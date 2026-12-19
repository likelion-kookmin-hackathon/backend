from datetime import datetime, timezone

from sqlalchemy import DateTime, create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from app.clock import KST
from app.config import get_settings


class KSTDateTime(TypeDecorator):
    """UTC로 저장하고 꺼낼 때 Asia/Seoul 시각으로 돌려준다.

    SQLite는 시간대를 저장하지 못하므로 DB별 차이를 여기서 없앤다.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=KST)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc).astimezone(KST)


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    if url in ("sqlite://", "sqlite:///:memory:"):
        # 테스트용 메모리 DB: 연결 하나를 공유해야 테이블이 사라지지 않는다
        return create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
