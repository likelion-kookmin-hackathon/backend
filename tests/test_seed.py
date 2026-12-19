from app.clock import now
from app.db import Base, SessionLocal, engine
from app.models import DEMO_USER_ID, User
from app.seed import seed
from app.services.planning import run_and_save


def test_seed_builds_demo_week(demo_now):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
        result = run_and_save(db, db.get(User, DEMO_USER_ID), now())
    assert len(result["risks"]) == 3
    assert result["blocks"]
    assert all(r["level"] in ("safe", "caution") for r in result["risks"])
