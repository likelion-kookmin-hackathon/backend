"""시간표(고정 일정) CRUD — SPEC ⑩."""

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import now, sunday_based_dow
from app.auth import current_user
from app.db import get_db
from app.models import Assignment, FixedEvent, User
from app.schemas import FixedEventCreate, FixedEventMutation, FixedEventOut, FixedEventUpdate
from app.services.planning import make_proposal

router = APIRouter(prefix="/fixed-events", tags=["2. 시간표"])

DOW_KO = "일월화수목금토"


def _dow(ev) -> int:
    return ev.day_of_week if ev.date is None else sunday_based_dow(ev.date)


def _same_day(a, b) -> bool:
    """매주 반복끼리는 요일, 하루짜리가 끼면 그 날짜의 요일·날짜로 비교."""
    if a.date is not None and b.date is not None:
        return a.date == b.date
    return _dow(a) == _dow(b)


def overlap_warnings(db: Session, ev: FixedEvent) -> list[str]:
    """겹치는 일정은 막지 않고 경고만 한다 (에타처럼)."""
    others = db.scalars(
        select(FixedEvent).where(FixedEvent.user_id == ev.user_id, FixedEvent.id != ev.id)
    )
    out = []
    for o in others:
        if _same_day(ev, o) and o.start_time < ev.end_time and ev.start_time < o.end_time:
            when = o.date.isoformat() if o.date else f"매주 {DOW_KO[o.day_of_week]}"
            out.append(
                f"'{o.title}'({when} {o.start_time:%H:%M}~{o.end_time:%H:%M})과 시간이 겹쳐요"
            )
    return out


def _proposal(db: Session, user: User, ev: FixedEvent) -> dict | None:
    """진행 중인 과제가 있으면 바뀐 시간표로 복구 계획을 제안한다 (⑤ 트리거: 새 고정 일정)."""
    current = now()
    active = db.scalar(select(Assignment.id).where(
        Assignment.user_id == user.id, Assignment.status == "active",
        Assignment.due_at > current).limit(1))
    if active is None:
        return None
    return make_proposal(db, user, current,
                         meta={"trigger": "fixed_event", "fixed_event_id": ev.id})


def _get_or_404(db: Session, user: User, event_id: int) -> FixedEvent:
    ev = db.get(FixedEvent, event_id)
    if ev is None or ev.user_id != user.id:
        raise HTTPException(404, "고정 일정을 찾을 수 없어요")
    return ev


@router.get("", response_model=list[FixedEventOut], summary="시간표 목록")
def list_events(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """FullCalendar 변환: 매주 반복은 `{daysOfWeek: [day_of_week], startTime, endTime}`, 하루짜리는 `{start: date+'T'+start_time, end: date+'T'+end_time}`."""
    return db.scalars(
        select(FixedEvent)
        .where(FixedEvent.user_id == user.id)
        .order_by(FixedEvent.date.is_not(None), FixedEvent.day_of_week, FixedEvent.date,
                  FixedEvent.start_time)
    ).all()


@router.post("", response_model=FixedEventMutation, status_code=201, summary="시간표 일정 추가")
def create_event(body: FixedEventCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """`day_of_week`(매주 반복)와 `date`(하루만) 중 하나는 필수. 자정을 넘는 일정은 지원하지 않는다.

    - 겹쳐도 저장되고 `warnings`로 알려 준다 (토스트)
    - 진행 중인 과제가 있으면 바뀐 시간표 기준 **복구 제안**이 `proposal`에 온다 → 비교 화면 → `POST /plan/accept`
    """
    ev = FixedEvent(user_id=user.id, **body.model_dump())
    db.add(ev)
    db.commit()
    return FixedEventMutation(event=ev, warnings=overlap_warnings(db, ev),
                              proposal=_proposal(db, user, ev))


@router.patch("/{event_id}", response_model=FixedEventMutation, summary="시간표 일정 수정")
def update_event(event_id: int, body: FixedEventUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """바꿀 필드만 보낸다. `{"day_of_week": 4}`만 보내면 하루짜리가 매주 반복으로 바뀐다. 응답 형식은 추가와 같다."""
    ev = _get_or_404(db, user, event_id)
    merged = FixedEventOut.model_validate(ev).model_dump(exclude={"id"})
    changes = body.model_dump(exclude_unset=True)
    # day_of_week만 보내면 하루짜리 일정이 매주 반복으로 바뀐다 (date 자동으로 비움)
    if changes.get("day_of_week") is not None and "date" not in changes:
        changes["date"] = None
    merged.update(changes)
    try:
        checked = FixedEventCreate(**merged)
    except ValidationError as e:
        raise RequestValidationError(e.errors(include_url=False))
    for k, v in checked.model_dump().items():
        setattr(ev, k, v)
    db.commit()
    return FixedEventMutation(event=ev, warnings=overlap_warnings(db, ev),
                              proposal=_proposal(db, user, ev))


@router.delete("/{event_id}", status_code=204, summary="시간표 일정 삭제")
def delete_event(event_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """204, 본문 없음."""
    db.delete(_get_or_404(db, user, event_id))
    db.commit()
    return Response(status_code=204)
