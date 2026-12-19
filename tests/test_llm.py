"""LLM 계층: 실제 API는 부르지 않고, 결과 정리·캐시·대체 동작을 검사한다."""

from datetime import date, datetime

import pytest

from app.clock import KST
from app.config import get_settings
from app.llm import client as llm_client
from app.llm import features
from app.llm.features import DecomposedTask, NoticeOut, normalize_tasks

NOW = datetime(2026, 12, 14, 18, 0, tzinfo=KST)


def test_mask_pii():
    text = "문의: 010-1234-5678, prof@univ.ac.kr, 학번 20231234"
    masked = llm_client.mask_pii(text)
    assert "010" not in masked and "@" not in masked and "20231234" not in masked


def test_normalize_tasks_rounds_and_fixes_dependencies():
    raw = [
        DecomposedTask(title="b", est_minutes=50, order_index=5, depends_on_index=2, required=True),
        DecomposedTask(title="a", est_minutes=7, order_index=2, depends_on_index=None, required=True),
        DecomposedTask(title="c", est_minutes=95, order_index=9, depends_on_index=9, required=False),
    ]
    out = normalize_tasks(raw)
    assert [t["title"] for t in out] == ["a", "b", "c"]
    assert [t["est_minutes"] for t in out] == [15, 45, 90]
    assert out[1]["depends_on_index"] == 1  # 옛 번호 2 → 새 번호 1
    assert out[2]["depends_on_index"] is None  # 자기 자신 의존 제거


def test_normalize_rejects_too_few():
    raw = [DecomposedTask(title="a", est_minutes=30, order_index=1, depends_on_index=None,
                          required=True)]
    assert normalize_tasks(raw) is None


def test_parse_notice_uses_llm_result(monkeypatch):
    fake = NoticeOut(title="운영체제 보고서", category="report",
                     due_at="2026-12-26T23:59:00+09:00", description="A4 3장",
                     warnings=["'자정'을 23:59로 해석했어요"])
    monkeypatch.setattr(features, "call_structured", lambda *a, **k: fake)
    out = features.parse_notice("공지", date(2026, 12, 15), NOW)
    assert out["due_at"] == datetime(2026, 12, 26, 23, 59, tzinfo=KST)
    assert out["warnings"] == ["'자정'을 23:59로 해석했어요"]


def test_parse_notice_flags_past_due(monkeypatch):
    fake = NoticeOut(title="x", category="etc", due_at="2026-12-01T23:59:00+09:00",
                     description="", warnings=[])
    monkeypatch.setattr(features, "call_structured", lambda *a, **k: fake)
    out = features.parse_notice("공지", None, NOW)
    assert any("지났" in w for w in out["warnings"])


@pytest.mark.parametrize("text, expected", [
    ("12월 18일 오후 6시까지", datetime(2026, 12, 18, 18, 0, tzinfo=KST)),
    ("마감: 12/20 자정", datetime(2026, 12, 20, 23, 59, tzinfo=KST)),
    ("1/5(월) 09:00", datetime(2027, 1, 5, 9, 0, tzinfo=KST)),  # 연도 넘김
])
def test_rule_due(text, expected):
    assert features._rule_due(text, date(2026, 12, 14)) == expected


def test_cache_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "cache_only")
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        # 캐시에 없으면 cache_only 모드는 호출하지 않고 None
        assert llm_client.call_structured("t", "sys", "user", NoticeOut) is None
        path = llm_client._cache_path("t", {"model": get_settings().llm_model,
                                            "system": "sys", "user": "user"})
        path.parent.mkdir(parents=True)
        path.write_text(NoticeOut(title="캐시", category="etc", due_at=None, description="",
                                  warnings=[]).model_dump_json())
        assert llm_client.call_structured("t", "sys", "user", NoticeOut).title == "캐시"
    finally:
        get_settings.cache_clear()
