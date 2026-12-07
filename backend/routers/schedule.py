"""
Schedule router: GET/PUT/DELETE /api/schedule
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional
from sqlalchemy.orm import Session

from database import get_db
from models import User, UserSchedule
from routers.search import clean_platforms
from services.auth_service import get_current_user
from services.pipeline_service import search_query
from services.scheduler import upsert_schedule, remove_schedule

router = APIRouter(prefix="/schedule", tags=["Schedule"])


class ScheduleRequest(BaseModel):
    keywords: str = Field("", max_length=200)
    location: str = Field("Remote", max_length=100)
    platforms: List[str] = ["linkedin", "adzuna"]
    results_per_site: int = Field(10, ge=1, le=50)
    hours_old: int = Field(72, ge=1, le=720)
    auto_pipeline: bool = True
    country_indeed: str = Field("usa", max_length=40)
    # HH:MM, 24-hour, UTC. Validated strictly: an unparsable value used to be
    # saved and then crash application startup when schedules were loaded.
    run_time: str = Field("09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    enabled: bool = True

    @field_validator("platforms")
    @classmethod
    def check_platforms(cls, v: List[str]) -> List[str]:
        return clean_platforms(v)


class ScheduleResponse(BaseModel):
    enabled: bool
    keywords: str
    location: str
    platforms: List[str]
    results_per_site: int
    hours_old: int
    auto_pipeline: bool
    country_indeed: str
    run_time: str
    last_run: Optional[str]


@router.get("", response_model=Optional[ScheduleResponse])
def get_schedule(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.query(UserSchedule).filter(UserSchedule.user_id == current_user.id).first()
    if not s:
        return None
    return _to_response(s)


@router.put("", response_model=ScheduleResponse)
def set_schedule(
    payload: ScheduleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.enabled and not current_user.is_verified:
        raise HTTPException(
            status_code=403,
            detail="Please verify your email address before enabling scheduled searches.",
        )
    if payload.enabled and not search_query(payload.keywords, current_user.target_title):
        raise HTTPException(
            status_code=400,
            detail="Add keywords, or save a target job title in your profile, before turning on scheduled searches.",
        )

    s = db.query(UserSchedule).filter(UserSchedule.user_id == current_user.id).first()
    if not s:
        s = UserSchedule(user_id=current_user.id)
        db.add(s)

    s.keywords         = payload.keywords
    s.location         = payload.location
    s.platforms        = payload.platforms
    s.results_per_site = payload.results_per_site
    s.hours_old        = payload.hours_old
    s.auto_pipeline    = payload.auto_pipeline
    s.country_indeed   = payload.country_indeed
    s.run_time         = payload.run_time
    s.enabled          = payload.enabled
    db.commit()
    db.refresh(s)

    upsert_schedule(current_user.id, s.run_time, s.enabled)
    return _to_response(s)


@router.delete("")
def delete_schedule(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.query(UserSchedule).filter(UserSchedule.user_id == current_user.id).first()
    if s:
        db.delete(s)
        db.commit()
    remove_schedule(current_user.id)
    return {"deleted": True}


def _to_response(s: UserSchedule) -> ScheduleResponse:
    return ScheduleResponse(
        enabled=s.enabled, keywords=s.keywords, location=s.location,
        platforms=s.platforms or [], results_per_site=s.results_per_site,
        hours_old=s.hours_old, auto_pipeline=s.auto_pipeline,
        country_indeed=s.country_indeed or "usa",
        run_time=s.run_time, last_run=s.last_run,
    )
