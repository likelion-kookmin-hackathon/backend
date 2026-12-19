from datetime import date as date_type, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FixedKind = Literal["class", "job", "personal", "etc"]


def _check_event(start_time: time, end_time: time, day_of_week: int | None, d: date_type | None):
    if end_time <= start_time:
        raise ValueError("end_time은 start_time보다 늦어야 해요")
    if day_of_week is None and d is None:
        raise ValueError("day_of_week(매주 반복) 또는 date(하루만) 중 하나는 있어야 해요")


class FixedEventCreate(BaseModel):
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
    # 복구 계획 제안(§4 ⑤). 플래닝 API가 붙으면 채운다. 지금은 항상 null
    proposal: dict | None = None
