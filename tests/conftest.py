import os

# app을 import하기 전에 설정해야 엔진이 메모리 DB로 만들어진다
# TEST_DATABASE_URL을 주면 그 DB(예: 로컬 Postgres)로 같은 테스트를 돌린다
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite://")
os.environ["LLM_MODE"] = "off"  # 테스트는 LLM을 부르지 않는다 (규칙 기반 결과)
os.environ.pop("DEMO_NOW", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.main import app, init_db  # noqa: E402

DEMO_NOW = "2026-12-14T18:00:00"  # 월요일 18:00


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    init_db()
    with TestClient(app) as c:
        yield c


@pytest.fixture
def demo_now(monkeypatch):
    monkeypatch.setenv("DEMO_NOW", DEMO_NOW)
    get_settings.cache_clear()
    yield DEMO_NOW
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def block_real_llm(monkeypatch):
    """어떤 테스트도 실제 Claude API를 부르지 못하게 막는다 (크레딧·CI 보호).

    LLM_MODE를 live로 바꾸는 테스트가 있어도, 클라이언트를 만드는 순간 실패한다.
    """
    def no_network(*args, **kwargs):
        raise AssertionError("테스트에서 실제 LLM API를 호출하면 안 돼요")

    monkeypatch.setattr("app.llm.client._get_client", no_network)
