from datetime import date as date_type, datetime, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FixedKind = Literal["class", "job", "personal", "etc"]


def _check_event(start_time: time, end_time: time, day_of_week: int | None, d: date_type | None):
    if end_time <= start_time:
        raise ValueError("end_time은 start_time보다 늦어야 해요")
    if day_of_week is None and d is None:
        raise ValueError("day_of_week(매주 반복) 또는 date(하루만) 중 하나는 있어야 해요")


class FixedEventCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"title": "운영체제", "kind": "class", "day_of_week": 2, "start_time": "10:00", "end_time": "11:30"}]})

    title: str = Field(min_length=1, max_length=50)
    kind: FixedKind
    day_of_week: int | None = Field(default=None, ge=0, le=6, description="0=일 … 6=토")
    date: date_type | None = Field(default=None, description="있으면 그날 한 번만")
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def _validate(self):
        _check_event(self.start_time, self.end_time, self.day_of_week, self.date)
        if self.date is not None:
            self.day_of_week = None  # date가 있으면 day_of_week는 무시
        return self


class FixedEventUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"start_time": "13:00", "end_time": "14:30"}]})

    """보낸 필드만 바뀐다. 합친 결과를 FixedEventCreate 규칙으로 다시 검사한다."""

    title: str | None = Field(default=None, min_length=1, max_length=50)
    kind: FixedKind | None = None
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    date: date_type | None = None
    start_time: time | None = None
    end_time: time | None = None


class FixedEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    kind: str
    day_of_week: int | None
    date: date_type | None
    start_time: time
    end_time: time


class FixedEventMutation(BaseModel):
    event: FixedEventOut
    warnings: list[str] = []
    # 복구 계획 제안(§4 ⑤). 진행 중인 과제가 없으면 null
    proposal: "ProposalOut | None" = None


# ------------------------------------------------------------------ 공통 출력


Category = Literal["report", "coding", "presentation", "exam", "etc"]
Mode = Literal["uniform", "midterm", "time_limit", "small_first"]
TypeCode = Literal["planner", "deadline_driven", "perfectionist", "slow_starter"]


class BlockOut(BaseModel):
    id: int | None
    task_id: int
    assignment_id: int
    task_title: str
    assignment_title: str | None
    task_kind: str
    start_at: datetime
    end_at: datetime
    status: str


class RiskOut(BaseModel):
    assignment_id: int
    level: Literal["safe", "caution", "danger"]
    ratio: float | None
    needed_minutes: int
    assigned_minutes: int
    spare_minutes: int
    unscheduled_minutes: int
    reason: str | None


class PlanOut(BaseModel):
    blocks: list[BlockOut]
    risks: list[RiskOut]


class ChangeOut(BaseModel):
    task_id: int
    task_title: str
    before: list[str]
    after: list[str]


class UnscheduledOut(BaseModel):
    task_id: int
    minutes: int


class ProposalOut(BaseModel):
    id: int
    blocks: list[BlockOut]
    changes: list[ChangeOut]
    risk_before: list[RiskOut]
    risk_after: list[RiskOut]
    suggest_emergency: list[int]
    unscheduled: list[UnscheduledOut]


# ------------------------------------------------------------------ 사용자·설문

class SurveyIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"q1_start": "week_before", "q2_keep_plan": "half", "q3_revise": "yes", "q4_time": "night", "q5_focus": 60}]})

    q1_start: Literal["immediately", "week_before", "day_before", "same_day"]
    q2_keep_plan: Literal["mostly", "half", "rarely"]
    q3_revise: Literal["yes", "sometimes", "no"]
    q4_time: Literal["morning", "afternoon", "night", "dawn"]
    q5_focus: Literal[30, 60, 120]


class SurveySettings(BaseModel):
    distribution_mode: Mode
    distribution_label: str
    buffer_minutes: int
    chunk_minutes: int
    preferred_time: str


class SurveyOut(BaseModel):
    type_primary: TypeCode
    type_secondary: TypeCode | None
    type_label: str
    settings: SurveySettings
    explanation: str


class MeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    major: str | None = None
    gender: str | None = None
    school: str | None = None
    grade: int | None = None
    type_primary: str | None
    type_secondary: str | None
    preferred_time: str
    chunk_minutes: int
    daily_max_minutes: int
    sleep_start: time
    sleep_end: time


class MeUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"name": "민지", "gender": "female", "school": "국민대학교", "major": "컴퓨터공학과", "grade": 3}]})

    name: str | None = Field(default=None, min_length=1, max_length=50, description="닉네임")
    gender: Literal["female", "male"] | None = Field(default=None, description="캐릭터 성별. null이면 '선택하지 않을래요'")
    school: str | None = Field(default=None, max_length=50, description="학교. 빈 문자열이면 지운다")
    major: str | None = Field(default=None, max_length=50, description="전공(학과). 빈 문자열이면 지운다")
    grade: int | None = Field(default=None, ge=1, le=6, description="학년. null이면 지운다")
    preferred_time: Literal["morning", "afternoon", "night", "dawn"] | None = None
    chunk_minutes: Literal[30, 60, 90, 120] | None = None
    daily_max_minutes: int | None = Field(default=None, ge=60, le=600)
    sleep_start: time | None = None
    sleep_end: time | None = None


# ------------------------------------------------------------------ 과제·작업

class ParseIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"text": "[운영체제] 3차 과제 안내\n프로세스 스케줄링 알고리즘(FCFS, SJF, RR)을 비교하는 보고서를 작성하세요.\n- 분량: A4 3~4장, 참고문헌 3개 이상\n- 제출: 다음 주 금요일 자정까지 LMS 업로드", "posted_at": "2026-12-14"}]})

    text: str = Field(min_length=1, max_length=20000)
    posted_at: date_type | None = None


class ParseOut(BaseModel):
    title: str
    category: Category
    due_at: datetime | None
    description: str
    source_text: str
    warnings: list[str]


class AssignmentCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"title": "운영체제 보고서", "category": "report", "due_at": "2026-12-25T23:59:00+09:00", "description": "FCFS·SJF·RR 비교 보고서, A4 3~4장"}]})

    title: str = Field(min_length=1, max_length=100)
    category: Category
    due_at: datetime
    description: str | None = Field(default=None, max_length=5000)
    source_text: str | None = Field(default=None, max_length=20000)
    distribution_mode: Mode | None = None


class AssignmentUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"distribution_mode": "midterm"}]})

    title: str | None = Field(default=None, min_length=1, max_length=100)
    category: Category | None = None
    due_at: datetime | None = None
    description: str | None = Field(default=None, max_length=5000)
    distribution_mode: Mode | None = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    est_minutes: int
    order_index: int
    depends_on: int | None
    required: bool
    status: str
    kind: str
    priority: str | None
    reduced_minutes: int | None


class TaskUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"est_minutes": 90}]})

    title: str | None = Field(default=None, min_length=1, max_length=100)
    est_minutes: int | None = Field(default=None, ge=15, le=600, multiple_of=15)
    required: bool | None = None


class AssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    category: str
    description: str | None
    source_text: str | None = Field(default=None, description="과제 등록 때 붙여 넣은 공지 원문")
    due_at: datetime
    distribution_mode: str | None
    effective_mode: str | None = None
    status: str
    emergency: bool
    created_at: datetime


class AssignmentDetail(BaseModel):
    assignment: AssignmentOut
    tasks: list[TaskOut]
    ai_used: bool | None = None
    plan: PlanOut | None = None


class EmergencyTaskOut(BaseModel):
    task_id: int
    title: str
    est_minutes: int
    priority: Literal["required", "reducible", "optional"]
    reduced_minutes: int


class EmergencyOut(BaseModel):
    assignment_id: int
    message: str
    tasks: list[EmergencyTaskOut]
    proposal: ProposalOut


# ------------------------------------------------------------------ 실행·피드백

class DoneIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"actual_minutes": 70, "task_completed": True}]})

    actual_minutes: int | None = Field(default=None, ge=1, le=1440)
    task_completed: bool | None = None


class KChange(BaseModel):
    category: str
    before: float
    after: float


class DoneOut(BaseModel):
    block: BlockOut
    task_status: str
    assignment_status: str
    k: KChange | None


class AcceptIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"proposal_id": 1}]})

    proposal_id: int


class FeedbackIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"assignment_id": 1, "feedback": "tight"}]})

    assignment_id: int
    feedback: Literal["tight", "ok", "loose"]


class FeedbackOut(BaseModel):
    message: str
    daily_max_minutes_before: int
    daily_max_minutes: int


class ReportItem(BaseModel):
    category: str
    k: float
    sentence: str


class DashboardAssignment(BaseModel):
    id: int
    title: str
    category: str
    due_at: datetime
    time_left_minutes: int
    urgent: bool = Field(description="마감까지 24시간 미만 (빨간색 표시용)")
    effective_mode: str
    emergency: bool
    progress: float
    risk: RiskOut | None


class TodaySummary(BaseModel):
    planned_minutes: int = Field(description="오늘 계획된 작업 시간 (분)")
    done_minutes: int = Field(description="오늘 완료한 작업 시간 (분)")
    progress: float = Field(description="오늘 진행률 0~1 (분 기준). 계획이 없으면 0")
    blocks_total: int
    blocks_done: int
    current_block: BlockOut | None = Field(description="지금 시간에 걸친 예정 작업")
    next_block: BlockOut | None = Field(description="오늘 남은 다음 예정 작업")


class WeekSummary(BaseModel):
    assignments_total: int = Field(description="이번 주(월~일)에 마감인 과제 수")
    assignments_done: int
    assignments_upcoming: int
    focus_minutes: int = Field(description="이번 주 실제 작업 시간 (완료 기록 기준, 분)")
    last_week_focus_minutes: int = Field(description="지난주 같은 요일·시각까지의 작업 시간 (분)")
    focus_change: float | None = Field(description="지난주 대비 증감률. 0.12 = +12%. 지난주 기록이 없으면 null")


class BriefingOut(BaseModel):
    level: Literal["safe", "caution", "danger"]
    headline: str = Field(description="카드 굵은 제목 한 줄")
    message: str = Field(description="카드 설명 한두 문장")
    action: Literal["replan", "check_blocks"] | None = Field(
        description="replan: [일정 다시 짜기]→POST /plan/propose · check_blocks: block_id에 완료/못 했어요 · null: 버튼 없음")
    assignment_id: int | None
    shortage_minutes: int = Field(description="마감 전까지 모자란 시간 (분). danger일 때만 0보다 큼")
    block_id: int | None = Field(description="check_blocks일 때 확인할 블록")


class DashboardOut(BaseModel):
    now: datetime
    assignments: list[DashboardAssignment]
    today_blocks: list[BlockOut]
    week_blocks: list[BlockOut]
    today: TodaySummary
    week: WeekSummary
    unchecked_blocks: list[BlockOut]
    briefing: BriefingOut


FixedEventMutation.model_rebuild()
