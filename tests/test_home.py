"""홈 숫자(오늘 진행률·이번 주 요약·미확인 작업), AI 일정 브리핑, 온보딩 프로필 필드."""

from app.config import get_settings
from app.seed import reset_demo
from tests.test_flow import create, setup  # noqa: F401  (픽스처 재사용)


def later(monkeypatch, iso):
    """데모 시계를 앞으로 돌린다 (시간이 흘러 블록이 지나간 상황)."""
    monkeypatch.setenv("DEMO_NOW", iso)
    get_settings.cache_clear()


def test_today_progress_and_current_next_block(client, demo_now):
    reset_demo()
    d = client.get("/dashboard").json()
    today = d["today"]
    assert today["planned_minutes"] == sum(
        (int(b["end_at"][11:13]) * 60 + int(b["end_at"][14:16]))
        - (int(b["start_at"][11:13]) * 60 + int(b["start_at"][14:16])) for b in d["today_blocks"])
    assert today["progress"] == 0.0
    # 18:00 시드 기준: 18:00 블록이 지금 작업, 그다음 블록이 다음 작업
    assert today["current_block"]["start_at"].startswith("2026-12-14T18:00")
    assert today["next_block"]["start_at"] > today["current_block"]["start_at"]

    client.post(f"/blocks/{today['current_block']['id']}/done")
    after = client.get("/dashboard").json()["today"]
    assert after["blocks_done"] == 1
    assert 0 < after["progress"] < 1
    assert after["done_minutes"] == 60


def test_week_summary_counts_assignments_due_this_week(setup):
    create(setup, title="이번 주 과제", due="2026-12-18T23:59:00+09:00")
    create(setup, title="다음 주 과제", due="2026-12-24T23:59:00+09:00")
    setup.post("/plan")
    week = setup.get("/dashboard").json()["week"]
    assert (week["assignments_total"], week["assignments_done"], week["assignments_upcoming"]) == (1, 0, 1)
    assert week["focus_minutes"] == 0
    assert week["focus_change"] is None  # 지난주 기록 없음


def test_focus_minutes_counts_done_work(client, demo_now):
    reset_demo()
    block = client.get("/dashboard").json()["today"]["current_block"]
    client.post(f"/blocks/{block['id']}/done", json={"actual_minutes": 70})
    assert client.get("/dashboard").json()["week"]["focus_minutes"] == 70


def test_briefing_safe_when_nothing_wrong(setup):
    b = setup.get("/briefing").json()
    assert b["level"] == "safe" and b["action"] is None
    assert b == setup.get("/dashboard").json()["briefing"]


def test_briefing_danger_shows_shortage_and_replan(setup):
    a = create(setup, title="자료구조 코딩", category="coding", due="2026-12-15T09:00:00+09:00",
               mode="uniform")
    setup.post("/plan")
    b = setup.get("/briefing").json()
    assert b["level"] == "danger"
    assert b["action"] == "replan"
    assert b["assignment_id"] == a["assignment"]["id"]
    assert b["shortage_minutes"] > 0
    assert "부족해요" in b["headline"] and "자료구조 코딩" in b["headline"]


def test_unchecked_blocks_then_briefing_asks_to_check(setup, monkeypatch):
    create(setup, title="운영체제 보고서", due="2026-12-20T23:59:00+09:00")
    first = setup.post("/plan").json()["blocks"][0]
    # 첫 블록이 끝난 뒤로 시계를 돌린다. 완료도 못 했어요도 누르지 않았다
    later(monkeypatch, first["end_at"][:19])
    d = setup.get("/dashboard").json()
    assert [b["id"] for b in d["unchecked_blocks"]] == [first["id"]]
    b = d["briefing"]
    assert b["action"] == "check_blocks" and b["block_id"] == first["id"]
    assert "확인하지 않은 작업이 1개" in b["headline"]
    # 못 했어요를 누르면 미확인 목록에서 빠진다
    setup.post(f"/blocks/{first['id']}/missed")
    d = setup.get("/dashboard").json()
    assert d["unchecked_blocks"] == []
    # 확인이 끝났으니 이제 밀린 작업을 다시 짜자고 한다
    assert d["briefing"]["action"] == "replan"


def test_profile_fields_save_and_clear(client):
    r = client.patch("/me", json={"gender": "female", "school": " 국민대학교 ", "major": "컴퓨터공학과",
                                  "grade": 3})
    assert r.status_code == 200, r.text
    me = r.json()
    assert (me["gender"], me["school"], me["major"], me["grade"]) == ("female", "국민대학교", "컴퓨터공학과", 3)
    # 다른 필드만 보내면 그대로 남는다
    assert client.patch("/me", json={"name": "민지"}).json()["school"] == "국민대학교"
    # null·빈 문자열로 지운다 ('선택하지 않을래요')
    me = client.patch("/me", json={"gender": None, "school": "", "grade": None}).json()
    assert (me["gender"], me["school"], me["grade"]) == (None, None, None)


def test_profile_validation(client):
    assert client.patch("/me", json={"gender": "other"}).status_code == 422
    assert client.patch("/me", json={"grade": 0}).status_code == 422
    assert client.patch("/me", json={"school": "가" * 51}).status_code == 422


def test_demo_seed_has_profile(client, demo_now):
    reset_demo()
    me = client.get("/me").json()
    assert (me["gender"], me["major"], me["grade"]) == ("female", "컴퓨터공학과", 3)
