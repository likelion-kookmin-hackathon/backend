"""데모 시나리오(SPEC §8) 흐름 테스트. 기준 시각 2026-12-14(월) 18:00, LLM 끔(규칙 기반)."""

import pytest


@pytest.fixture
def setup(client, demo_now):
    client.post("/survey", json={"q1_start": "week_before", "q2_keep_plan": "half",
                                 "q3_revise": "yes", "q4_time": "night", "q5_focus": 60})
    client.post("/fixed-events", json={"title": "알바", "kind": "job", "day_of_week": 3,
                                       "start_time": "18:00", "end_time": "22:00"})
    return client


def create(client, title="운영체제 보고서", category="report", due="2026-12-18T23:59:00+09:00",
           mode=None):
    body = {"title": title, "category": category, "due_at": due}
    if mode:
        body["distribution_mode"] = mode
    r = client.post("/assignments", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_assignment_uses_template_and_perfectionist_revision(setup):
    body = create(setup)
    titles = [t["title"] for t in body["tasks"]]
    assert body["ai_used"] is False
    assert titles[:4] == ["자료조사", "개요 작성", "초안 작성", "수정·퇴고"]
    revision = [t for t in body["tasks"] if t["kind"] == "revision"]
    assert revision and revision[0]["est_minutes"] == 60  # 315분의 20% → 60분
    deps = {t["id"]: t["depends_on"] for t in body["tasks"]}
    assert deps[body["tasks"][0]["id"]] is None
    assert body["assignment"]["effective_mode"] == "time_limit"


def test_past_due_is_rejected(setup):
    r = setup.post("/assignments", json={"title": "x", "category": "etc",
                                         "due_at": "2026-12-01T23:59:00+09:00"})
    assert r.status_code == 422


def test_plan_places_blocks_and_avoids_job(setup):
    create(setup)
    plan = setup.post("/plan").json()
    assert plan["blocks"]
    for b in plan["blocks"]:
        assert b["start_at"] >= "2026-12-14T18:00"
        if b["start_at"].startswith("2026-12-16"):  # 수요일 알바 18~22
            assert b["end_at"] <= "2026-12-16T18:00:00+09:00" or b["start_at"] >= "2026-12-16T22:00:00+09:00"
    assert plan["risks"][0]["level"] in ("safe", "caution")
    assert plan["risks"][0]["reason"]


def test_mode_switch_replans_immediately(setup):
    a = create(setup)
    setup.post("/plan")
    r = setup.patch(f"/assignments/{a['assignment']['id']}", json={"distribution_mode": "midterm"})
    body = r.json()
    assert body["assignment"]["effective_mode"] == "midterm"
    assert body["plan"]["blocks"]
    assert not [t for t in body["tasks"] if t["kind"] == "revision"]  # 수정 전용 시간 제거


def test_slow_starter_gets_first_mission_today(client, demo_now):
    client.post("/survey", json={"q1_start": "same_day", "q2_keep_plan": "rarely",
                                 "q3_revise": "no", "q4_time": "night", "q5_focus": 30})
    body = create(client)
    mission = [t for t in body["tasks"] if t["kind"] == "first_mission"]
    assert mission and mission[0]["est_minutes"] == 15
    plan = client.post("/plan").json()
    first = plan["blocks"][0]
    assert first["task_id"] == mission[0]["id"]
    assert first["start_at"].startswith("2026-12-14")  # 등록 당일


def test_missed_then_recovery_proposal_and_accept(setup):
    create(setup)
    plan = setup.post("/plan").json()
    first = plan["blocks"][0]

    proposal = setup.post(f"/blocks/{first['id']}/missed").json()
    assert proposal["id"]
    assert proposal["changes"]
    assert {r["assignment_id"] for r in proposal["risk_after"]}

    accepted = setup.post("/plan/accept", json={"proposal_id": proposal["id"]}).json()
    assert len(accepted["blocks"]) == len(proposal["blocks"])
    # 같은 제안은 두 번 수락 못 함
    assert setup.post("/plan/accept", json={"proposal_id": proposal["id"]}).status_code == 409


def test_new_fixed_event_returns_proposal(setup):
    create(setup)
    setup.post("/plan")
    r = setup.post("/fixed-events", json={"title": "조모임", "kind": "personal",
                                          "date": "2026-12-15", "start_time": "18:00",
                                          "end_time": "23:00"})
    proposal = r.json()["proposal"]
    assert proposal is not None
    for b in proposal["blocks"]:
        if b["start_at"].startswith("2026-12-15"):
            assert b["end_at"] <= "2026-12-15T18:00:00+09:00" or b["start_at"] >= "2026-12-15T23:00:00+09:00"


def test_overload_turns_danger_and_suggests_emergency(setup):
    a = create(setup, title="자료구조 코딩", category="coding", due="2026-12-15T09:00:00+09:00",
               mode="uniform")
    plan = setup.post("/plan").json()
    risk = next(r for r in plan["risks"] if r["assignment_id"] == a["assignment"]["id"])
    assert risk["level"] == "danger"
    assert risk["unscheduled_minutes"] > 0

    em = setup.post(f"/assignments/{a['assignment']['id']}/emergency").json()
    priorities = {t["priority"] for t in em["tasks"]}
    assert "required" in priorities
    assert em["proposal"]["suggest_emergency"] == []  # 긴급 모드 대상은 다시 제안하지 않음

    setup.post("/plan/accept", json={"proposal_id": em["proposal"]["id"]})
    detail = setup.get(f"/assignments/{a['assignment']['id']}").json()
    assert detail["assignment"]["emergency"] is True
    assert all(t["priority"] for t in detail["tasks"])


def test_done_updates_k_and_completes_task(setup):
    a = create(setup, title="자료구조 코딩", category="coding", mode="uniform")
    plan = setup.post("/plan").json()
    first_task = a["tasks"][0]  # 요구사항 분석 30분
    block = next(b for b in plan["blocks"] if b["task_id"] == first_task["id"])

    r = setup.post(f"/blocks/{block['id']}/done", json={"actual_minutes": 48}).json()
    assert r["task_status"] == "done"
    assert r["k"]["category"] == "coding"
    assert r["k"]["after"] == pytest.approx(0.7 * 1.0 + 0.3 * (48 / 30), abs=1e-3)

    rep = setup.get("/report").json()
    assert rep[0]["category"] == "coding"


def test_partial_done_keeps_task_open(setup):
    a = create(setup, title="자료구조 코딩", category="coding", mode="uniform")
    plan = setup.post("/plan").json()
    impl = next(t for t in a["tasks"] if t["title"] == "구현")  # 180분 → 여러 블록
    block = next(b for b in plan["blocks"] if b["task_id"] == impl["id"])
    r = setup.post(f"/blocks/{block['id']}/done").json()
    assert r["task_status"] == "todo" and r["k"] is None


def test_dashboard(setup):
    create(setup)
    setup.post("/plan")
    d = setup.get("/dashboard").json()
    assert d["now"].startswith("2026-12-14T18:00")
    item = d["assignments"][0]
    assert item["time_left_minutes"] > 0
    assert item["risk"]["level"] in ("safe", "caution", "danger")
    assert d["today_blocks"] and d["week_blocks"]


def test_feedback_adjusts_daily_max(setup):
    a = create(setup)
    r = setup.post("/feedback", json={"assignment_id": a["assignment"]["id"], "feedback": "tight"})
    assert r.json()["daily_max_minutes"] == 210
    assert setup.get("/me").json()["daily_max_minutes"] == 210


def test_parse_rule_fallback(client, demo_now):
    r = client.post("/assignments/parse", json={
        "text": "[운영체제] 3차 보고서 안내\n12/18(금) 23:59까지 LMS 제출\n분량 A4 3장",
    })
    body = r.json()
    assert body["due_at"] == "2026-12-18T23:59:00+09:00"
    assert body["category"] == "report"
    assert body["warnings"]  # 규칙 추출 안내


def test_delete_assignment_cleans_up(setup):
    a = create(setup)
    setup.post("/plan")
    assert setup.delete(f"/assignments/{a['assignment']['id']}").status_code == 204
    assert setup.get("/dashboard").json()["assignments"] == []


def test_broken_plan_is_danger_until_recovered(setup):
    """못 한 작업이 아직 재배치되지 않으면 위험, 복구를 수락하면 여유율대로 돌아온다."""
    a = create(setup, title="자료구조 코딩", category="coding", mode="uniform")
    aid = a["assignment"]["id"]
    plan = setup.post("/plan").json()
    assert next(r for r in plan["risks"] if r["assignment_id"] == aid)["level"] != "danger"

    block = next(b for b in plan["blocks"] if b["assignment_id"] == aid)
    proposal = setup.post(f"/blocks/{block['id']}/missed").json()
    before = next(r for r in proposal["risk_before"] if r["assignment_id"] == aid)
    after = next(r for r in proposal["risk_after"] if r["assignment_id"] == aid)
    assert before["level"] == "danger" and "복구" in before["reason"]
    assert after["level"] != "danger"


def test_perfectionist_plans_with_k(setup):
    """#9 결정: 완벽주의형도 est × k를 배치한다 (리포트 카드의 보정값과 일정이 일치)."""
    from app.db import SessionLocal
    from app.models import DEMO_USER_ID, UserK

    with SessionLocal() as db:
        db.add(UserK(user_id=DEMO_USER_ID, category="report", k=1.6))
        db.commit()

    body = create(setup, due="2026-12-24T23:59:00+09:00")
    assert body["assignment"]["effective_mode"] == "time_limit"
    est = sum(t["est_minutes"] for t in body["tasks"])
    blocks = setup.post("/plan").json()["blocks"]

    planned = {}
    for b in blocks:
        planned.setdefault(b["task_id"], 0)
        planned[b["task_id"]] += (
            int(b["end_at"][11:13]) * 60 + int(b["end_at"][14:16])
            - int(b["start_at"][11:13]) * 60 - int(b["start_at"][14:16])
        )
    for t in body["tasks"]:
        expected = -(-int(t["est_minutes"] * 1.6) // 15) * 15
        assert planned[t["id"]] == expected, t["title"]
    assert sum(planned.values()) > est  # k 없이 est만 배치하면 실패
    report = {r["category"]: r for r in setup.get("/report").json()}
    assert report["report"]["k"] == 1.6


def test_dashboard_urgent_under_24h(setup):
    """마감까지 24시간 미만이면 urgent (기준 시각 12/14 18:00)."""
    create(setup, title="내일 마감", category="etc", due="2026-12-15T17:59:00+09:00")
    create(setup, title="딱 24시간", category="etc", due="2026-12-15T18:00:00+09:00")
    create(setup, title="모레 마감", category="etc", due="2026-12-16T23:59:00+09:00")
    setup.post("/plan")
    urgent = {a["title"]: a["urgent"] for a in setup.get("/dashboard").json()["assignments"]}
    assert urgent == {"내일 마감": True, "딱 24시간": False, "모레 마감": False}


def test_assignment_returns_source_text(client):
    """공지 원문은 과제 상세의 '과제 공지' 칸에 보여 주려고 응답에 함께 준다"""
    notice = "운영체제 과제 제출 안내\n• 제출 기한: 12월 23일(수) 23:59"
    r = client.post("/assignments", json={"title": "운영체제 보고서", "category": "report",
                                          "due_at": "2026-12-23T23:59:00+09:00", "source_text": notice})
    assert r.status_code == 201
    aid = r.json()["assignment"]["id"]
    assert r.json()["assignment"]["source_text"] == notice
    assert client.get(f"/assignments/{aid}").json()["assignment"]["source_text"] == notice
    listed = client.get("/assignments").json()
    items = listed if isinstance(listed, list) else listed.get("assignments", [])
    assert any(a.get("source_text") == notice for a in items)

    # 공지 없이 등록하면 null
    r2 = client.post("/assignments", json={"title": "x", "category": "etc", "due_at": "2026-12-23T23:59:00+09:00"})
    assert r2.json()["assignment"]["source_text"] is None
