"""사용자 설정과 성향 설문 — 기능 ①."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.llm.features import TYPE_KO, type_explanation
from app.schemas import MeOut, MeUpdate, SurveyIn, SurveyOut
from app.models import User
from app.services.profile import MODES, TYPE_TO_MODE, classify

router = APIRouter(tags=["1. 사용자·설문"])

CLEARABLE = {"gender", "school", "major", "grade"}  # null로 지울 수 있는 선택 항목


@router.get("/me", response_model=MeOut, summary="내 설정 조회")
def get_me(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """성향 유형, 선호 시간대, 집중 단위, 하루 최대 작업량, 수면 시간."""
    return user


@router.patch("/me", response_model=MeOut, summary="내 설정 변경")
def update_me(body: MeUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """바꿀 필드만 보낸다. 온보딩의 캐릭터 성별(`gender`)·닉네임(`name`)·학교(`school`)·학과(`major`)·학년(`grade`)·하루 작업 시간(`daily_max_minutes`)도 여기로 저장한다.

    `gender`·`school`·`major`·`grade`는 null(문자열은 빈 문자열도)을 보내면 지워진다.

    일정에 영향을 주는 값을 바꾼 뒤 반영하려면 `POST /plan/propose`(미리보기) 또는 `POST /plan`.
    """
    for k, v in body.model_dump(exclude_unset=True).items():
        if k in ("name", "major", "school") and isinstance(v, str):
            v = v.strip() or None
            if k == "name" and v is None:
                continue  # 닉네임은 비울 수 없다
        if k in CLEARABLE or v is not None:
            setattr(user, k, v)
    db.commit()
    return user


@router.post("/survey", response_model=SurveyOut, summary="온보딩 설문 제출")
def submit_survey(body: SurveyIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """5문항 답으로 성향 유형과 기본 분배 방식을 정한다. 결과 화면에는 `type_label`, `settings.distribution_label`, `explanation`을 쓴다."""
    answers = body.model_dump()
    primary, secondary, _ = classify(answers)
    user.survey_answers = answers
    user.type_primary = primary
    user.type_secondary = secondary
    user.preferred_time = body.q4_time
    user.chunk_minutes = body.q5_focus
    db.commit()

    mode = TYPE_TO_MODE[primary]
    settings = {
        "distribution_mode": mode,
        "distribution_label": MODES[mode]["label"],
        "buffer_minutes": MODES[mode]["buffer_minutes"],
        "chunk_minutes": user.chunk_minutes,
        "preferred_time": user.preferred_time,
    }
    return {
        "type_primary": primary,
        "type_secondary": secondary,
        "type_label": TYPE_KO[primary],
        "settings": settings,
        "explanation": type_explanation(primary, secondary, settings),
    }
