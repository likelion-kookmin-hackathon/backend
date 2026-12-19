"""구글 로그인 (Supabase Auth 토큰) — 사용자별 데이터 분리와 데모 사용자 유지."""

import time
from datetime import timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import auth
from app.clock import now
from app.config import get_settings

SECRET = "test-secret-at-least-32-bytes-long!!"
URL = "https://example-project.supabase.co"

EVENT = {"title": "토익 스터디", "kind": "personal", "day_of_week": 6,
         "start_time": "10:00", "end_time": "12:00"}


def make_token(sub="user-a", *, key=SECRET, alg="HS256", exp_in=3600, aud="authenticated",
               iss=f"{URL}/auth/v1", **extra):
    claims = {"sub": sub, "aud": aud, "iss": iss, "exp": int(time.time()) + exp_in,
              "email": f"{sub}@example.com", **extra}
    return jwt.encode(claims, key, algorithm=alg)


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def auth_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", URL)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_no_token_is_demo_user(client):
    assert client.get("/me").status_code == 200
    assert client.get("/dashboard").status_code == 200


def test_new_user_is_created_with_google_name(client, auth_env):
    token = make_token(user_metadata={"full_name": "김민지"})
    me = client.get("/me", headers=bearer(token))
    assert me.status_code == 200, me.text
    assert me.json()["name"] == "김민지"
    # 같은 토큰으로 다시 와도 같은 사용자
    assert client.get("/me", headers=bearer(token)).json()["id"] == me.json()["id"]
    assert me.json()["id"] != client.get("/me").json()["id"]


def test_users_cannot_see_each_others_data(client, auth_env):
    a, b = bearer(make_token("user-a")), bearer(make_token("user-b"))
    created = client.post("/fixed-events", json=EVENT, headers=a)
    assert created.status_code == 201, created.text
    event_id = created.json()["event"]["id"]

    assert [e["id"] for e in client.get("/fixed-events", headers=a).json()] == [event_id]
    assert client.get("/fixed-events", headers=b).json() == []
    assert client.get("/fixed-events").json() == []  # 데모 사용자도 못 본다
    assert client.delete(f"/fixed-events/{event_id}", headers=b).status_code == 404


def test_new_user_full_flow(client, auth_env):
    """빈 계정으로 시작해도 과제 등록 → 계획 → 대시보드가 동작한다."""
    h = bearer(make_token("fresh"))
    assert client.get("/dashboard", headers=h).json()["assignments"] == []
    r = client.post("/assignments", headers=h, json={
        "title": "운영체제 보고서 초안", "category": "report",
        "due_at": (now() + timedelta(days=5)).isoformat()})
    assert r.status_code == 201, r.text
    assert client.post("/plan", headers=h).status_code == 200
    items = client.get("/dashboard", headers=h).json()["assignments"]
    assert [i["title"] for i in items] == ["운영체제 보고서 초안"]
    assert client.get("/assignments").json() == []  # 데모 사용자 쪽에는 없다


@pytest.mark.parametrize("token, detail", [
    (make_token(exp_in=-120), "만료"),
    (make_token(key="wrong-secret-also-32-bytes-long!!!"), "확인할 수 없어요"),
    (make_token(aud="anon"), "확인할 수 없어요"),
    (make_token(iss="https://other.supabase.co/auth/v1"), "확인할 수 없어요"),
    ("not-a-jwt", "형식"),
])
def test_bad_tokens_are_401(client, auth_env, token, detail):
    r = client.get("/me", headers=bearer(token))
    assert r.status_code == 401
    assert detail in r.json()["detail"]


def test_alg_none_is_rejected(client, auth_env):
    token = jwt.encode({"sub": "x", "aud": "authenticated", "exp": int(time.time()) + 60},
                       None, algorithm="none")
    assert client.get("/me", headers=bearer(token)).status_code == 401


def test_auth_required_blocks_anonymous(client, auth_env, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()
    assert client.get("/me").status_code == 401
    assert client.post("/assignments/parse", json={"text": "과제 공지"}).status_code == 401
    assert client.get("/me", headers=bearer(make_token())).status_code == 200


def test_token_without_server_config_is_503(client, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    get_settings.cache_clear()
    assert client.get("/me", headers=bearer(make_token())).status_code == 503


def test_es256_token_via_jwks(client, monkeypatch):
    """새 Supabase 프로젝트의 비대칭 키(ES256)를 JWKS 공개키로 검증한다."""
    monkeypatch.setenv("SUPABASE_URL", URL)
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    get_settings.cache_clear()
    private = ec.generate_private_key(ec.SECP256R1())

    class FakeJWKS:
        def get_signing_key_from_jwt(self, token):
            return type("Key", (), {"key": private.public_key()})()

    monkeypatch.setattr(auth, "_jwks_client", lambda url: FakeJWKS())
    token = make_token("es-user", key=private, alg="ES256")
    r = client.get("/me", headers=bearer(token))
    assert r.status_code == 200, r.text
    # 다른 키로 서명한 토큰은 거절
    other = make_token("es-user", key=ec.generate_private_key(ec.SECP256R1()), alg="ES256")
    assert client.get("/me", headers=bearer(other)).status_code == 401
    get_settings.cache_clear()


def test_demo_reset_keeps_logged_in_users(client, auth_env, demo_now):
    h = bearer(make_token("keeper"))
    client.post("/fixed-events", json=EVENT, headers=h)
    assert client.post("/demo/reset").status_code == 200
    assert len(client.get("/fixed-events", headers=h).json()) == 1
    assert client.get("/me").json()["name"] == "정하은"
    # 초기화 뒤에도 새 사용자를 만들 수 있다 (id 시퀀스가 시드의 id=1과 안 부딪힘)
    assert client.get("/me", headers=bearer(make_token("after-reset"))).status_code == 200


def test_due_date_too_far_is_422(client):
    """마감이 너무 멀면 계획 계산이 끝나지 않으므로 1년 이내만 받는다."""
    r = client.post("/assignments", json={"title": "먼 과제", "category": "report",
                                          "due_at": (now() + timedelta(days=400)).isoformat()})
    assert r.status_code == 422
    assert "1년" in r.json()["detail"]
