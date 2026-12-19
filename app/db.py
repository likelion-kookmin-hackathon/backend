from datetime import datetime, timezone

from sqlalchemy import DateTime, create_engine, inspect, text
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


def create_tables(bind) -> None:
    """테이블을 만들고, Postgres(Supabase)면 모든 테이블에 RLS를 켠다.

    Supabase는 public 스키마의 테이블을 공개 Data API(REST)로 노출한다. RLS가 꺼져 있으면
    공개 키(anon/publishable)만으로 누구나 우리 서버를 거치지 않고 읽고 쓸 수 있다.
    RLS를 켜고 정책을 만들지 않으면 anon은 아무것도 못 한다. 서버가 쓰는 postgres 계정은
    BYPASSRLS 권한이 있어 영향이 없다. 데모 초기화가 테이블을 다시 만들므로 만들 때마다 켠다.
    """
    Base.metadata.create_all(bind)
    add_missing_columns(bind)
    if bind.dialect.name == "postgresql":
        with bind.begin() as conn:
            for table in Base.metadata.sorted_tables:
                conn.execute(text(f'ALTER TABLE "{table.name}" ENABLE ROW LEVEL SECURITY'))


def add_missing_columns(bind) -> None:
    """이미 있는 테이블에 모델에서 새로 생긴 nullable 컬럼을 추가한다 (해커톤용 최소 마이그레이션).

    create_all은 없는 테이블만 만들고 기존 테이블은 바꾸지 않는다. 배포 DB에 손으로 ALTER하지
    않도록, 값이 없어도 되는(nullable) 컬럼만 자동으로 붙인다. 그 밖의 변경은 직접 처리한다.
    """
    insp = inspect(bind)
    existing_tables = set(insp.get_table_names())
    with bind.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have or not col.nullable or col.primary_key:
                    continue
                ddl = col.type.compile(dialect=bind.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))


def sync_id_sequences(bind) -> None:
    """Postgres에서 id 자동 증가 시퀀스를 현재 최댓값 다음으로 맞춘다.

    데모 사용자는 id=1로 직접 넣는데, 직접 넣은 id는 시퀀스를 올리지 않는다. 그대로 두면
    로그인한 첫 사용자를 만들 때 시퀀스가 1을 내줘서 기본 키가 부딪힌다.
    """
    if bind.dialect.name != "postgresql":
        return
    with bind.begin() as conn:
        for table in Base.metadata.sorted_tables:
            pk = list(table.primary_key.columns)
            if len(pk) != 1 or pk[0].name != "id" or not pk[0].autoincrement:
                continue
            conn.execute(text(
                f"SELECT setval(pg_get_serial_sequence('\"{table.name}\"', 'id'), "
                f'COALESCE(MAX(id), 0) + 1, false) FROM "{table.name}"'
            ))


def normalize_url(url: str) -> str:
    """Supabase·Render가 주는 postgres(ql):// 주소를 우리가 설치한 psycopg 3 드라이버로 바꾼다.

    드라이버를 적지 않으면 SQLAlchemy는 설치되지 않은 psycopg2를 찾다가 실패한다.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str):
    url = normalize_url(url)
    if url in ("sqlite://", "sqlite:///:memory:"):
        # 테스트용 메모리 DB: 연결 하나를 공유해야 테이블이 사라지지 않는다
        return create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    else:
        # Supabase 풀러(특히 Transaction 모드 6543)는 prepared statement를 지원하지 않는다.
        # psycopg 3는 같은 쿼리를 5번 넘게 실행하면 자동으로 prepare하므로 꺼 둔다
        connect_args = {"prepare_threshold": None}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
