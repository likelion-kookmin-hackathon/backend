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


def test_reset_leaves_past_unchecked_block_for_recovery_demo(client, monkeypatch):
    # 데모 시각을 저녁 작업 뒤(20:30)로 두면, 리셋 뒤 19:00 작업이 '체크 안 한 작업'으로 남는다
    monkeypatch.setenv("DEMO_NOW", "2026-12-14T20:30:00")
    get_settings.cache_clear()
    client.post("/demo/reset")
    dash = client.get("/dashboard").json()
    unchecked = dash["unchecked_blocks"]
    assert unchecked and unchecked[0]["end_at"] <= dash["now"]
    # [못 했어요] → 실제로 1시간을 잃어도 다시 짜면 위험에서 벗어난다 (시연 핵심 장면)
    p = client.post(f"/blocks/{unchecked[0]['id']}/missed").json()
    before = {r["assignment_id"]: r["level"] for r in p["risk_before"]}
    after = {r["assignment_id"]: r["level"] for r in p["risk_after"]}
    aid = unchecked[0]["assignment_id"]
    assert before[aid] == "danger" and after[aid] != "danger"
    assert p["unscheduled"] == []
    get_settings.cache_clear()
