"""사용자별 시계(데모 사용자는 DEMO_NOW, 로그인 사용자는 실제 시각)와 닉네임·전공 저장."""

from datetime import datetime, timedelta

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from app.clock import KST, now, real_clock
from app.db import create_tables
from tests.test_auth import auth_env, bearer, make_token  # noqa: F401  (픽스처 재사용)


def test_demo_user_keeps_fixed_clock_logged_in_user_gets_real_time(client, auth_env, demo_now):
    demo = client.get("/dashboard").json()["now"]
    assert demo.startswith("2026-12-14T18:00")

    real = datetime.fromisoformat(client.get("/dashboard", headers=bearer(make_token())).json()["now"])
    assert abs(real - datetime.now(KST)) < timedelta(minutes=1)


def test_logged_in_user_plans_on_real_time(client, auth_env, demo_now):
    """로그인 사용자의 과제·블록은 실제 시각 이후에 배치된다."""
    h = bearer(make_token("real-time"))
    r = client.post("/assignments", headers=h, json={
        "title": "실제 과제", "category": "report",
        "due_at": (datetime.now(KST) + timedelta(days=4)).isoformat()})
    assert r.status_code == 201, r.text
    blocks = client.post("/plan", headers=h).json()["blocks"]
    assert blocks
    assert min(datetime.fromisoformat(b["start_at"]) for b in blocks) >= datetime.now(KST) - timedelta(minutes=1)


def test_real_clock_context(demo_now):
    assert now().isoformat().startswith("2026-12-14T18:00")
    with real_clock():
        assert abs(now() - datetime.now(KST)) < timedelta(minutes=1)
    assert now().isoformat().startswith("2026-12-14T18:00")


def test_save_nickname_and_major(client, auth_env):
    h = bearer(make_token("profile", user_metadata={"full_name": "구글 이름"}))
    r = client.patch("/me", headers=h, json={"name": " 민지 ", "major": "컴퓨터공학과",
                                             "daily_max_minutes": 180})
    assert r.status_code == 200, r.text
    me = client.get("/me", headers=h).json()
    assert (me["name"], me["major"], me["daily_max_minutes"]) == ("민지", "컴퓨터공학과", 180)

    # 전공은 빈 문자열로 지우고, 닉네임은 공백만 보내면 그대로 둔다
    me = client.patch("/me", headers=h, json={"name": "   ", "major": ""}).json()
    assert (me["name"], me["major"]) == ("민지", None)
    assert client.patch("/me", headers=h, json={"name": ""}).status_code == 422
    assert client.get("/me").json()["name"] != "민지"  # 데모 사용자는 그대로


def test_new_nullable_column_is_added_to_existing_table():
    """예전 스키마(major 없음)의 users 테이블에 서버 시작 시 컬럼이 자동으로 붙는다."""
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(50))"))
        conn.execute(text("INSERT INTO users (id, name) VALUES (1, '정하은')"))
    create_tables(eng)
    assert "major" in {c["name"] for c in inspect(eng).get_columns("users")}
    with eng.connect() as conn:
        assert conn.execute(text("SELECT name, major FROM users")).one() == ("정하은", None)
