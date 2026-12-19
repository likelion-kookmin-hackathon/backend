"""사용자 설정과 성향 설문 — 기능 ①."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.llm.features import TYPE_KO, type_explanation
from app.schemas import MeOut, MeUpdate, SurveyIn, SurveyOut
from app.services.profile import MODES, TYPE_TO_MODE, classify, get_user

router = APIRouter(tags=["사용자·설문"])


@router.get("/me", response_model=MeOut)
def get_me(db: Session = Depends(get_db)):
    return get_user(db)


@router.patch("/me", response_model=MeOut)
def update_me(body: MeUpdate, db: Session = Depends(get_db)):
    user = get_user(db)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(user, k, v)
    db.commit()
    return user


@router.post("/survey", response_model=SurveyOut)
def submit_survey(body: SurveyIn, db: Session = Depends(get_db)):
    user = get_user(db)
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
