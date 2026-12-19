def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["now"].endswith("+09:00")


def test_normalize_postgres_url():
    from app.db import normalize_url

    assert normalize_url("postgresql://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_url("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_url("sqlite:///./dev.db") == "sqlite:///./dev.db"
