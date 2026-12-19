"""시연용 테스트 계정(DEMO_ACCOUNT_EMAIL) — 데모 사용자에 연결되고 DEMO_NOW를 쓴다."""

from datetime import datetime, timedelta

import pytest

from app.clock import KST
from app.config import get_settings
from app.seed import reset_demo
from tests.test_auth import EVENT, auth_env, bearer, make_token  # noqa: F401  (픽스처 재사용)

DEMO_EMAIL = "demo-tester@example.com"


@pytest.fixture
def demo_account(monkeypatch, auth_env, demo_now):
    monkeypatch.setenv("DEMO_ACCOUNT_EMAIL", DEMO_EMAIL)
    get_settings.cache_clear()
    reset_demo()
    yield
    get_settings.cache_clear()


def demo_login(sub="tester"):
    # 대소문자가 달라도 같은 이메일로 본다
    return bearer(make_token(sub, email="Demo-Tester@Example.com"))


def test_test_account_is_demo_user_on_demo_clock(client, demo_account):
    me = client.get("/me", headers=demo_login()).json()
    assert me["id"] == client.get("/me").json()["id"]
    assert me["name"] == "정하은"
    # 토큰이 있어도 데모 시각, 시드 과제가 그대로 보인다
    dash = client.get("/dashboard", headers=demo_login()).json()
    assert dash["now"].startswith("2026-12-14T18:00")
    assert dash["assignments"] == client.get("/dashboard").json()["assignments"]
    assert dash["assignments"]


def test_other_accounts_still_get_their_own_user_and_real_time(client, demo_account):
    client.get("/me", headers=demo_login())
    other = bearer(make_token("someone"))
    assert client.get("/me", headers=other).json()["name"] != "정하은"
    real = datetime.fromisoformat(client.get("/dashboard", headers=other).json()["now"])
    assert abs(real - datetime.now(KST)) < timedelta(minutes=1)
    # 바로 다음 요청의 데모 계정은 다시 데모 시각 (요청끼리 시계가 새지 않는다)
    assert client.get("/dashboard", headers=demo_login()).json()["now"].startswith("2026-12-14T18:00")


def test_recreated_test_account_relinks(client, demo_account):
    """Supabase에서 테스트 계정을 지우고 다시 만들면 sub가 바뀐다. 새 sub도 데모 사용자에 연결된다."""
    demo_id = client.get("/me").json()["id"]
    assert client.get("/me", headers=demo_login("old-sub")).json()["id"] == demo_id
    assert client.get("/me", headers=demo_login("new-sub")).json()["id"] == demo_id


def test_reset_then_login_again(client, demo_account):
    h = demo_login()
    client.post("/fixed-events", json=EVENT, headers=h)
    assert client.post("/demo/reset").status_code == 200
    # 초기화로 연결이 지워져도 다시 로그인하면 연결되고, 추가했던 일정은 사라져 있다
    titles = [e["title"] for e in client.get("/fixed-events", headers=h).json()]
    assert EVENT["title"] not in titles
    assert client.get("/me", headers=h).json()["name"] == "정하은"


def test_without_setting_email_creates_normal_user(client, auth_env):
    me = client.get("/me", headers=demo_login()).json()
    assert me["id"] != client.get("/me").json()["id"]


def test_account_linked_before_email_set_relinks_to_demo(client, monkeypatch, auth_env, demo_now):
    # DEMO_ACCOUNT_EMAIL이 다른 값일 때 먼저 로그인 → 일반 사용자로 연결
    monkeypatch.setenv("DEMO_ACCOUNT_EMAIL", "other@example.com")
    get_settings.cache_clear()
    reset_demo()
    first = client.get("/me", headers=demo_login("early")).json()
    assert first["name"] != "정하은"
    # 나중에 이메일을 맞추면 같은 계정(sub)도 데모 사용자로 다시 연결된다
    monkeypatch.setenv("DEMO_ACCOUNT_EMAIL", DEMO_EMAIL)
    get_settings.cache_clear()
    me = client.get("/me", headers=demo_login("early")).json()
    assert me["name"] == "정하은"
    assert client.get("/dashboard", headers=demo_login("early")).json()["now"].startswith("2026-12-14T18:00")
    get_settings.cache_clear()
