def weekly(**kw):
    body = {"title": "운영체제", "kind": "class", "day_of_week": 2,
            "start_time": "10:00", "end_time": "11:30"}
    body.update(kw)
    return body


def test_create_and_list(client):
    r = client.post("/fixed-events", json=weekly())
    assert r.status_code == 201
    body = r.json()
    assert body["event"]["day_of_week"] == 2
    assert body["warnings"] == [] and body["proposal"] is None

    events = client.get("/fixed-events").json()
    assert len(events) == 1 and events[0]["start_time"] == "10:00:00"


def test_one_off_event_ignores_day_of_week(client):
    r = client.post("/fixed-events", json=weekly(
        title="조모임", kind="personal", date="2026-12-16", day_of_week=5,
        start_time="19:00", end_time="21:00"))
    assert r.status_code == 201
    assert r.json()["event"]["day_of_week"] is None
    assert r.json()["event"]["date"] == "2026-12-16"


def test_end_before_start_is_rejected(client):
    r = client.post("/fixed-events", json=weekly(start_time="12:00", end_time="11:00"))
    assert r.status_code == 422


def test_needs_day_or_date(client):
    r = client.post("/fixed-events", json=weekly(day_of_week=None))
    assert r.status_code == 422


def test_overlap_warns_but_saves(client):
    client.post("/fixed-events", json=weekly())
    # 2026-12-15는 화요일 → 매주 화 10:00~11:30 수업과 겹침
    r = client.post("/fixed-events", json=weekly(
        title="병원", kind="personal", date="2026-12-15", start_time="11:00", end_time="12:00"))
    assert r.status_code == 201
    assert "운영체제" in r.json()["warnings"][0]
    assert len(client.get("/fixed-events").json()) == 2


def test_patch_partial_and_validation(client):
    eid = client.post("/fixed-events", json=weekly()).json()["event"]["id"]
    r = client.patch(f"/fixed-events/{eid}", json={"end_time": "12:00"})
    assert r.status_code == 200 and r.json()["event"]["end_time"] == "12:00:00"

    r = client.patch(f"/fixed-events/{eid}", json={"end_time": "09:00"})
    assert r.status_code == 422


def test_patch_one_off_to_weekly(client):
    eid = client.post("/fixed-events", json=weekly(date="2026-12-16")).json()["event"]["id"]
    r = client.patch(f"/fixed-events/{eid}", json={"day_of_week": 4})
    ev = r.json()["event"]
    assert ev["day_of_week"] == 4 and ev["date"] is None


def test_delete(client):
    eid = client.post("/fixed-events", json=weekly()).json()["event"]["id"]
    assert client.delete(f"/fixed-events/{eid}").status_code == 204
    assert client.delete(f"/fixed-events/{eid}").status_code == 404
    assert client.get("/fixed-events").json() == []
