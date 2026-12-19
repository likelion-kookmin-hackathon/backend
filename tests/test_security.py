"""보안 설정 회귀 테스트."""

import pytest
from sqlalchemy import text

from app.db import Base, engine


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Postgres(Supabase)에서만 해당")
def test_rls_enabled_on_all_tables(client, demo_now):
    """모든 테이블에 RLS가 켜져 있어야 한다. 데모 초기화로 테이블을 다시 만든 뒤에도."""
    def rls():
        with engine.connect() as c:
            rows = c.execute(text(
                "select relname, relrowsecurity from pg_class c join pg_namespace n "
                "on n.oid = c.relnamespace where n.nspname = 'public' and c.relkind = 'r'"
            )).all()
        return {name: on for name, on in rows}

    expected = {t.name for t in Base.metadata.sorted_tables}
    assert {n for n, on in rls().items() if on} >= expected
    assert client.post("/demo/reset").status_code == 200
    assert {n for n, on in rls().items() if on} >= expected
