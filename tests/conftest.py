import os

# app을 import하기 전에 설정해야 엔진이 메모리 DB로 만들어진다
os.environ["DATABASE_URL"] = "sqlite://"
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
