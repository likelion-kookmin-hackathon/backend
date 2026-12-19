"""위험 이유 문장 동시 생성: 실제 API 대신 느린 가짜 함수로 시간과 호출 수를 잰다."""

import threading
import time

import pytest

from app.config import get_settings
from app.llm import features
from app.services import planning

DELAY = 0.3


@pytest.fixture
def slow_llm(monkeypatch, tmp_path):
    """LLM_MODE=live로 두고, risk_reason을 DELAY초 걸리는 가짜로 바꾼다.

    다른 LLM 기능(과제 세분화 등)은 규칙 기반으로 돌게 한다. 실제 API 차단은 conftest가 맡는다.
    """
    monkeypatch.setenv("LLM_MODE", "live")
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    get_settings.cache_clear()
    monkeypatch.setattr(features, "call_structured", lambda *a, **k: None)
    calls: list[str] = []
    lock = threading.Lock()

    def fake(title, risk, busy, missed, use_llm):
        time.sleep(DELAY)
        with lock:
            calls.append(title)
        return f"{title}: {risk['level']}"

    monkeypatch.setattr(planning, "risk_reason", fake)
    yield calls
    get_settings.cache_clear()


def _setup(client, n: int):
    for i in range(n):
        client.post("/assignments", json={"title": f"과제{i}", "category": "etc",
                                          "due_at": f"2026-12-{18 + i}T23:59:00+09:00"})
    client.post("/plan")


def test_dashboard_reasons_run_concurrently(client, demo_now, slow_llm):
    _setup(client, 3)
    slow_llm.clear()
    start = time.perf_counter()
    d = client.get("/dashboard").json()
    elapsed = time.perf_counter() - start

    assert len(slow_llm) == 3
    assert all(a["risk"]["reason"].startswith(a["title"]) for a in d["assignments"])
    assert elapsed < DELAY * 2  # 하나씩이면 0.9초 이상


def test_proposal_dedupes_unchanged_reasons(client, demo_now, slow_llm):
    _setup(client, 3)
    slow_llm.clear()
    start = time.perf_counter()
    p = client.post("/plan/propose").json()
    elapsed = time.perf_counter() - start

    # 저장된 계획을 그대로 다시 짜면 전후 숫자가 같다 → 6개가 아니라 3개만 요청
    assert len(slow_llm) == 3
    assert [r["reason"] for r in p["risk_before"]] == [r["reason"] for r in p["risk_after"]]
    assert elapsed < DELAY * 2


def test_llm_off_runs_without_threads(client, demo_now, monkeypatch):
    """LLM을 끈 상태에서는 템플릿 문장만 쓰므로 스레드를 만들지 않는다."""
    _setup(client, 2)
    created = []
    monkeypatch.setattr(planning, "ThreadPoolExecutor",
                        lambda *a, **k: created.append(1) or pytest.fail("스레드 사용"))
    d = client.get("/dashboard").json()
    assert all(a["risk"]["reason"] for a in d["assignments"])
    assert not created


def test_template_reason_never_says_zero_minutes():
    from app.llm.features import template_reason
    # 주의: 남는 시간 0 / 1시간 미만 / 그 이상
    zero = template_reason("caution", 120, 120, 0, 0)
    assert "0분" not in zero and "남는 시간이 없어서" in zero
    assert "30분밖에" in template_reason("caution", 120, 120, 30, 0)
    assert "1시간 30분 있지만" in template_reason("caution", 300, 300, 90, 0)
    # 위험: 쓸 수 있는 시간이 아예 없음
    none = template_reason("danger", 120, 0, 0, 0)
    assert "0분" not in none and "작업할 시간이 없어요" in none
