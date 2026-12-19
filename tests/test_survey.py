import pytest

from app.services.profile import classify


def ans(q1, q2, q3):
    return {"q1_start": q1, "q2_keep_plan": q2, "q3_revise": q3}


@pytest.mark.parametrize("answers, primary", [
    (ans("week_before", "mostly", "yes"), "perfectionist"),  # 규칙 1이 우선
    (ans("immediately", "mostly", "no"), "planner"),
    (ans("day_before", "half", "no"), "deadline_driven"),
    (ans("week_before", "rarely", "no"), "slow_starter"),
    (ans("same_day", "rarely", "sometimes"), "slow_starter"),
])
def test_primary_follows_rule_order(answers, primary):
    assert classify(answers)[0] == primary


def test_secondary_is_second_best_score():
    primary, secondary, scores = classify(ans("week_before", "mostly", "yes"))
    assert primary == "perfectionist"
    assert secondary == "planner" and scores["planner"] == 2


def test_survey_endpoint_saves_settings(client):
    r = client.post("/survey", json={"q1_start": "day_before", "q2_keep_plan": "half",
                                     "q3_revise": "no", "q4_time": "night", "q5_focus": 120})
    body = r.json()
    assert body["type_primary"] == "deadline_driven"
    assert body["settings"]["distribution_mode"] == "midterm"
    assert body["explanation"]
    me = client.get("/me").json()
    assert me["chunk_minutes"] == 120 and me["preferred_time"] == "night"


def test_survey_rejects_invalid_choice(client):
    r = client.post("/survey", json={"q1_start": "never", "q2_keep_plan": "half",
                                     "q3_revise": "no", "q4_time": "night", "q5_focus": 60})
    assert r.status_code == 422
