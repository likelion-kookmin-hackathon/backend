"""LLM 기능 5가지. 각 기능은 LLM이 안 되면 규칙 기반 결과를 돌려준다 (데모가 멈추지 않게).

SPEC 설계 원칙: LLM은 이해와 설명만, 계산과 배치는 코드가 한다.
"""

import json
import re
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from app.clock import KST, to_kst
from app.llm.client import call_structured, mask_pii

Category = Literal["report", "coding", "presentation", "exam", "etc"]
CATEGORY_KO = {"report": "보고서", "coding": "코딩", "presentation": "발표", "exam": "시험 준비",
               "etc": "기타"}


def fmt_minutes(m: int) -> str:
    h, mm = divmod(max(0, int(m)), 60)
    if h and mm:
        return f"{h}시간 {mm}분"
    return f"{h}시간" if h else f"{mm}분"


_BIG_MINUTES = re.compile(r"(?<!\d)(?<!시간)(?<!시간 )(\d{2,})\s*분")


def humanize_minutes(text: str) -> str:
    """문장에 남은 60분 이상의 "N분"을 "N시간 M분"으로 바꾼다 (LLM 출력 안전장치).

    "1시간 30분"의 "30분"처럼 이미 시간 뒤에 붙은 분은 건드리지 않는다.
    """
    def repl(m: re.Match) -> str:
        n = int(m.group(1))
        return fmt_minutes(n) if n >= 60 else m.group(0)
    return _BIG_MINUTES.sub(repl, text)


# ---------------------------------------------------------------- ⑧ 공지 추출

class NoticeOut(BaseModel):
    title: str
    category: Category
    due_at: str | None
    description: str
    warnings: list[str]


NOTICE_SYSTEM = """너는 대학 과제 공지에서 과제 정보를 뽑는 도우미다.
붙여넣은 공지 원문에서 다음을 추출한다.
- title: 과제명. 과목명이 보이면 "과목명 + 과제 종류" 형태로 짧게 (예: "운영체제 보고서")
- category: report(보고서·레포트·에세이) / coding(프로그래밍·구현) / presentation(발표·PPT) / exam(시험·퀴즈 준비) / etc
- due_at: 제출 마감 일시. ISO 8601, 한국 시간 +09:00 (예: 2026-12-26T23:59:00+09:00)
  - 연도가 없거나 "다음 주 금요일"처럼 상대적이면 '기준일'로 계산한다
  - 시각이 없으면 23:59로 둔다. "자정까지"는 그 날짜의 23:59로 본다
  - 마감이 여러 개면(초안·최종) 최종 제출 마감을 쓰고 warnings에 나머지를 적는다
  - 마감을 찾을 수 없으면 null로 두고 warnings에 이유를 적는다. 절대 지어내지 않는다
- description: 분량, 형식, 제출 방법, 평가 기준 같은 요구사항을 300자 이내로 요약
- warnings: 해석이 애매했던 부분을 사용자에게 확인시키는 짧은 한국어 문장 목록 (없으면 빈 목록)
공지에 없는 내용은 추측하지 않는다."""


def _guess_category(text: str) -> str:
    rules = [
        ("presentation", r"발표|PPT|ppt|프레젠테이션"),
        ("coding", r"코딩|구현|프로그래밍|코드|github|깃허브|\.py|\.java|\.c\b"),
        ("exam", r"시험|퀴즈|중간고사|기말고사"),
        ("report", r"보고서|레포트|리포트|에세이|감상문|소논문"),
    ]
    for cat, pat in rules:
        if re.search(pat, text):
            return cat
    return "etc"


_DATE = re.compile(
    r"(?:(\d{4})[./-])?(\d{1,2})\s*(?:[./-]|월)\s*(\d{1,2})\s*일?"
    r"(?:\s*\([^)]*\))?"
    r"(?:\s*(오전|오후)?\s*(\d{1,2})\s*(?::\s*(\d{2})|시(?:\s*(\d{1,2})\s*분)?))?"
    r"(\s*자정)?"
)


def _rule_due(text: str, ref: date) -> datetime | None:
    found = []
    for m in _DATE.finditer(text):
        year, mon, day, ampm, hour, minute, minute2, midnight = m.groups()
        try:
            y = int(year) if year else ref.year
            d = date(y, int(mon), int(day))
        except ValueError:
            continue
        if not year and d < ref - timedelta(days=1):
            d = date(y + 1, d.month, d.day)
        h, mi = 23, 59
        if hour and not midnight:
            h = int(hour) % 24
            mi = int(minute or minute2 or 0)
            if ampm == "오후" and h < 12:
                h += 12
        found.append(datetime(d.year, d.month, d.day, h, mi, tzinfo=KST))
    return max(found) if found else None


def parse_notice(text: str, posted_at: date | None, now: datetime) -> dict:
    ref = posted_at or now.date()
    masked = mask_pii(text)
    user = (
        f"현재 시각: {now.isoformat()}\n"
        f"공지 게시일: {posted_at.isoformat() if posted_at else '알 수 없음 (본문에 있으면 그것, 없으면 현재 날짜를 기준일로)'}\n"
        f"\n<공지>\n{masked}\n</공지>"
    )
    out = call_structured("notice", NOTICE_SYSTEM, user, NoticeOut, effort="low")

    if out is None:
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "새 과제")
        due = _rule_due(text, ref)
        warnings = ["AI 없이 규칙으로 추출했어요. 과제명과 마감일을 꼭 확인해 주세요"]
        if due is None:
            warnings.append("마감일을 찾지 못했어요. 직접 입력해 주세요")
        return {
            "title": first[:100],
            "category": _guess_category(text),
            "due_at": due,
            "description": text.strip()[:300],
            "warnings": warnings,
        }

    warnings = list(out.warnings)
    due = None
    if out.due_at:
        try:
            due = to_kst(datetime.fromisoformat(out.due_at))
        except ValueError:
            warnings.append("마감일 형식을 해석하지 못했어요. 직접 입력해 주세요")
    if due is not None and due < now:
        warnings.append("마감일이 이미 지났어요. 날짜를 확인해 주세요")
    return {
        "title": out.title.strip()[:100] or "새 과제",
        "category": out.category,
        "due_at": due,
        "description": out.description.strip(),
        "warnings": warnings,
    }


# ---------------------------------------------------------------- ② 과제 세분화

class DecomposedTask(BaseModel):
    title: str
    est_minutes: int
    order_index: int
    depends_on_index: int | None
    required: bool


class DecomposeOut(BaseModel):
    tasks: list[DecomposedTask]


DECOMPOSE_SYSTEM = """너는 대학생 과제를 실행 가능한 하위 작업으로 나누는 도우미다.
규칙
- 하위 작업 3~8개. 각 작업은 한 번 앉아서 끝낼 수 있는 구체적인 행동으로 쓴다 (예: "참고문헌 5개 찾아 요약")
- est_minutes는 15의 배수. 대학생이 실제로 걸리는 시간을 현실적으로 추정한다
- order_index는 1부터 순서대로
- depends_on_index: 앞 작업이 끝나야 시작할 수 있으면 그 작업의 order_index, 아니면 null
- required: 빠지면 제출 자체가 안 되는 작업이면 true, 품질을 높이는 선택 작업이면 false
- 남은 기간에 비해 지나치게 큰 계획을 세우지 않는다"""

TEMPLATES: dict[str, list[tuple[str, int]]] = {
    "report": [("자료조사", 90), ("개요 작성", 45), ("초안 작성", 120), ("수정·퇴고", 60)],
    "coding": [("요구사항 분석", 30), ("설계", 45), ("구현", 180), ("테스트·디버깅", 90),
               ("제출물 정리", 30)],
    "presentation": [("자료조사", 60), ("스토리라인 구성", 45), ("슬라이드 제작", 120),
                     ("발표 연습", 60)],
    "exam": [("시험 범위 정리", 30), ("개념 복습", 180), ("문제 풀이", 120), ("오답 정리", 60)],
    "etc": [("자료 확인", 30), ("작업", 120), ("검토", 45)],
}


def _round15(m: int) -> int:
    return max(15, int(round(m / 15)) * 15)


def _template_tasks(category: str) -> list[dict]:
    rows = TEMPLATES.get(category, TEMPLATES["etc"])
    return [
        {"title": t, "est_minutes": m, "order_index": i + 1,
         "depends_on_index": i if i else None, "required": True}
        for i, (t, m) in enumerate(rows)
    ]


def normalize_tasks(tasks: list[DecomposedTask]) -> list[dict] | None:
    """LLM 결과 정리: 순서 재번호, 15분 단위, 3~8개, 잘못된 의존 제거. 쓸 수 없으면 None."""
    if len(tasks) < 3:
        return None
    tasks = sorted(tasks, key=lambda t: t.order_index)[:8]
    old_to_new = {t.order_index: i + 1 for i, t in enumerate(tasks)}
    out = []
    for i, t in enumerate(tasks):
        dep = old_to_new.get(t.depends_on_index) if t.depends_on_index is not None else None
        if dep is not None and dep >= i + 1:
            dep = None
        out.append({
            "title": t.title.strip()[:100],
            "est_minutes": min(_round15(t.est_minutes), 600),
            "order_index": i + 1,
            "depends_on_index": dep,
            "required": t.required,
        })
    return out


def decompose(title: str, category: str, description: str | None, due_at: datetime,
              now: datetime) -> tuple[list[dict], bool]:
    """(작업 목록, AI 사용 여부)."""
    user = json.dumps({
        "과제명": title,
        "유형": CATEGORY_KO.get(category, category),
        "설명": mask_pii(description or ""),
        "마감": due_at.isoformat(),
        "현재": now.isoformat(),
        "남은 일수": round((due_at - now).total_seconds() / 86400, 1),
    }, ensure_ascii=False)
    out = call_structured("decompose", DECOMPOSE_SYSTEM, user, DecomposeOut, effort="medium")
    if out is not None:
        tasks = normalize_tasks(out.tasks)
        if tasks:
            return tasks, True
    return _template_tasks(category), False


# ---------------------------------------------------------------- ⑥ 긴급 모드

class EmergencyTask(BaseModel):
    order_index: int
    priority: Literal["required", "reducible", "optional"]
    reduced_minutes: int


class EmergencyOut(BaseModel):
    tasks: list[EmergencyTask]


EMERGENCY_SYSTEM = """너는 마감이 임박한 대학생이 '최소한 제출은 하도록' 돕는 도우미다.
각 하위 작업을 분류한다.
- required: 빠지면 제출이 불가능한 작업
- reducible: 범위를 줄여서라도 해야 하는 작업. reduced_minutes에 줄인 버전의 예상 시간(15의 배수)
- optional: 생략해도 제출은 되는 작업
목표는 완벽한 결과가 아니라 제출이다. 가능한 시간 안에 들어오도록 과감하게 줄인다.
required와 optional의 reduced_minutes는 원래 시간을 그대로 쓴다."""


def classify_emergency(title: str, tasks: list[dict], available_minutes: int) -> dict[int, dict]:
    """task id → {"priority", "reduced_minutes"}. tasks: [{"id","title","est_minutes","order_index","required","kind"}]"""
    by_order = {t["order_index"]: t for t in tasks}
    user = json.dumps({
        "과제명": title,
        "마감 전 쓸 수 있는 시간(분)": available_minutes,
        "작업": [{"order_index": t["order_index"], "title": t["title"],
                 "est_minutes": t["est_minutes"], "required": t["required"]} for t in tasks],
    }, ensure_ascii=False)
    out = call_structured("emergency", EMERGENCY_SYSTEM, user, EmergencyOut, effort="medium")

    result: dict[int, dict] = {}
    if out is not None:
        for e in out.tasks:
            t = by_order.get(e.order_index)
            if t is None:
                continue
            reduced = t["est_minutes"]
            if e.priority == "reducible":
                reduced = min(_round15(e.reduced_minutes), t["est_minutes"])
            result[t["id"]] = {"priority": e.priority, "reduced_minutes": reduced}
        if len(result) == len(tasks):
            return result

    # 규칙 기반: 선택 작업·수정 시간·첫 미션은 생략, 마지막 작업은 필수, 나머지는 60%로 축소
    last_order = max(t["order_index"] for t in tasks)
    for t in tasks:
        if not t["required"] or t.get("kind") in ("revision", "first_mission"):
            result[t["id"]] = {"priority": "optional", "reduced_minutes": t["est_minutes"]}
        elif t["order_index"] == last_order:
            result[t["id"]] = {"priority": "required", "reduced_minutes": t["est_minutes"]}
        else:
            result[t["id"]] = {"priority": "reducible",
                               "reduced_minutes": _round15(t["est_minutes"] * 0.6)}
    return result


# ---------------------------------------------------------------- ④ 위험 이유 문장

class SentenceOut(BaseModel):
    sentence: str


RISK_SYSTEM = """너는 과제 마감 위험도를 대학생에게 한 문장으로 설명한다.
- 주어진 숫자와 일정만 근거로 쓴다. 없는 사실을 지어내지 않는다
- 60자 이내, 존댓말(~해요), 원인과 부족한 시간을 구체적으로 (예: "수요일 알바 때문에 초안 시간이 3시간 부족해요")
- 위험도가 safe면 안심시키는 문장, caution이면 주의, danger면 무엇이 부족한지
- 시간은 주어진 "N시간 M분" 표기를 그대로 쓴다. "630분"처럼 분 숫자로 바꾸지 않는다
- 남는 시간이 0분이면 "0분"이라고 쓰지 말고 "남는 시간이 없어"처럼 쓴다
- danger이고 '다시 배치할 시간 있음'이 true면, 시간이 모자란 게 아니라 못 한 작업이 아직 다시 배치되지 않은 상태다. 복구 계획 확인을 권한다"""


def template_reason(level: str, needed: int, assigned: int, spare: int, unscheduled: int) -> str:
    if level == "danger":
        if unscheduled > 0 and spare >= unscheduled:
            return f"아직 다시 배치하지 못한 작업이 {fmt_minutes(unscheduled)} 있어요. 복구 계획을 확인해 주세요"
        if unscheduled > 0:
            return f"마감 전까지 작업 시간이 {fmt_minutes(unscheduled - spare)} 부족해요"
        if assigned + spare <= 0:
            return f"마감 전에 작업할 시간이 없어요. 남은 작업은 {fmt_minutes(needed)}이에요"
        return f"남은 작업 {fmt_minutes(needed)}에 비해 쓸 수 있는 시간이 {fmt_minutes(assigned + spare)}뿐이에요"
    if level == "caution":
        if spare <= 0:
            return "계획대로는 끝나지만 남는 시간이 없어서, 한 번만 밀려도 마감이 위험해요"
        if spare < 60:
            return f"남는 시간이 {fmt_minutes(spare)}밖에 없어서, 한 번 밀리면 마감이 빠듯해져요"
        return f"남는 시간이 {fmt_minutes(spare)} 있지만, 두세 번 밀리면 마감이 위험해질 수 있어요"
    if needed == 0:
        return "남은 작업이 없어요"
    return f"마감 전 여유 시간이 {fmt_minutes(spare)} 있어요"


def risk_reason(title: str, risk: dict, busy_events: list[str], missed_count: int,
                use_llm: bool) -> str:
    base = template_reason(risk["level"], risk["needed_minutes"], risk["assigned_minutes"],
                           risk["spare_minutes"], risk["unscheduled_minutes"])
    if not use_llm:
        return base
    # 분 숫자를 넘기면 모델이 "630분"처럼 그대로 옮겨 쓴다. 읽기 쉬운 표기로 넘기고,
    # 숫자 비교가 필요한 판단(다시 배치할 시간이 있는지)은 서버가 계산해서 넘긴다
    user = json.dumps({
        "과제": title,
        "위험도": risk["level"],
        "여유율": risk["ratio"],
        "남은 작업 시간": fmt_minutes(risk["needed_minutes"]),
        "배정된 시간": fmt_minutes(risk["assigned_minutes"]),
        "남는 빈 시간": fmt_minutes(risk["spare_minutes"]),
        "배정 못 한 시간": fmt_minutes(risk["unscheduled_minutes"]),
        "다시 배치할 시간 있음": risk["unscheduled_minutes"] > 0
                              and risk["spare_minutes"] >= risk["unscheduled_minutes"],
        "마감 전 고정 일정": busy_events[:10],
        "못 한 작업 수": missed_count,
    }, ensure_ascii=False)
    out = call_structured("risk_reason", RISK_SYSTEM, user, SentenceOut, effort="low")
    return humanize_minutes(out.sentence.strip())[:80] if out else base


# ---------------------------------------------------------------- ① 유형 결과 설명

TYPE_KO = {"planner": "계획 실천형", "deadline_driven": "마감 몰입형",
           "perfectionist": "완벽주의형", "slow_starter": "시작 지연형"}

TYPE_TEMPLATES = {
    "planner": "꾸준히 실천하는 편이라 마감까지 매일 비슷한 양으로 나눠 배치했어요.",
    "deadline_driven": "마감이 가까울 때 집중하는 편이라 중간 마감을 두고 후반에 집중 시간을 몰아 뒀어요. 위험해지지 않는 선까지만 미뤘어요.",
    "perfectionist": "끝까지 다듬는 편이라 단계별 제한 시간을 두고, 수정 전용 시간을 따로 확보했어요.",
    "slow_starter": "시작이 가장 어려운 편이라 첫 작업을 15분짜리 작은 미션으로 쪼개 오늘 바로 배치했어요.",
}

TYPE_SYSTEM = """너는 대학생에게 작업 성향 분석 결과와 그에 맞춰 일정을 어떻게 짰는지 설명한다.
두 문장 이내, 존댓말(~해요). 주어진 유형과 설정값만 근거로 쓴다."""


def type_explanation(primary: str, secondary: str | None, settings: dict) -> str:
    base = TYPE_TEMPLATES.get(primary, "")
    user = json.dumps({"주 유형": TYPE_KO.get(primary), "보조 유형": TYPE_KO.get(secondary),
                       "기본 분배 방식": TYPE_TEMPLATES.get(primary), "설정값": settings},
                      ensure_ascii=False)
    out = call_structured("type_explanation", TYPE_SYSTEM, user, SentenceOut, effort="low")
    return out.sentence.strip() if out else base
