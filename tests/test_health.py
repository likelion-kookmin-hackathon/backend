def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["now"].endswith("+09:00")
