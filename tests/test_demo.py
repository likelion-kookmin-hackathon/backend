"""POST /demo/reset: 데모 데이터 초기화."""

from app.config import get_settings


def test_reset_requires_demo_mode(client):
    r = client.post("/demo/reset")
    assert r.status_code == 403


def test_reset_restores_seed_with_same_ids(client, demo_now):
    first = client.post("/demo/reset")
    assert first.status_code == 200, first.text
    ids = [b["id"] for b in first.json()["blocks"]]
    assert len(ids) == 30

    # 데모 중 데이터를 바꿔도
    client.post(f"/blocks/{ids[0]}/missed")
    client.post("/fixed-events", json={"title": "조모임", "kind": "personal", "date": "2026-12-16",
                                       "start_time": "22:00", "end_time": "23:59"})
    assert len(client.get("/fixed-events").json()) > 0

    # 초기화하면 같은 상태, 같은 블록 번호로 돌아온다
    again = client.post("/demo/reset").json()
    assert [b["id"] for b in again["blocks"]] == ids
    assert [r["level"] for r in again["risks"]] == [r["level"] for r in first.json()["risks"]]
    assert not any(e["title"] == "조모임" for e in client.get("/fixed-events").json())


def test_reset_token(client, demo_now, monkeypatch):
    monkeypatch.setenv("DEMO_RESET_TOKEN", "letmein")
    get_settings.cache_clear()
    assert client.post("/demo/reset").status_code == 403
    assert client.post("/demo/reset", headers={"X-Demo-Token": "wrong"}).status_code == 403
    assert client.post("/demo/reset", headers={"X-Demo-Token": "letmein"}).status_code == 200
