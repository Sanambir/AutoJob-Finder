"""
POST /api/search: validate, charge the search quota, then scrape and score in
the background. Matches are emailed to the account owner as one digest.
"""
import datetime
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from config import DEFAULT_LOCATION, DEFAULT_RESULTS_EACH
from database import get_db
from models import User
from services.auth_service import get_verified_user
from services.job_scraper import SUPPORTED_PLATFORMS
from services.pipeline_service import SearchParams, run_search

router = APIRouter()


def clean_platforms(value: List[str]) -> List[str]:
    """Keep supported platforms only (deduplicated, order preserved)."""
    out: List[str] = []
    for p in value or []:
        p = str(p).lower().strip()
        if p in SUPPORTED_PLATFORMS and p not in out:
            out.append(p)
    if not out:
        raise ValueError(f"Choose at least one of: {', '.join(sorted(SUPPORTED_PLATFORMS))}")
    return out


class SearchRequest(BaseModel):
    # Extra fields the old frontend still sends (recipient_email, applicant_name,
    # resume) are ignored: email always goes to the account owner and the resume
    # always comes from the database.
    keywords: str = Field("", max_length=200)
    location: str = Field(DEFAULT_LOCATION, max_length=100)
    country_indeed: str = Field("usa", max_length=40)
    platforms: List[str] = ["linkedin", "adzuna"]
    results_per_site: int = Field(DEFAULT_RESULTS_EACH, ge=1, le=50)
    hours_old: int = Field(72, ge=1, le=720)
    auto_pipeline: bool = True   # email matches when scoring finishes

    @field_validator("platforms")
    @classmethod
    def check_platforms(cls, v: List[str]) -> List[str]:
        return clean_platforms(v)


class SearchResponse(BaseModel):
    total_found: int
    above_threshold: int
    jobs: List[dict]
    message: str


SEARCH_LIMITS = {"free": 3, "premium": 10}


def _charge_search_quota(user: User, db: Session) -> None:
    """24-hour rolling window per user. Admins are exempt."""
    if user.is_admin:
        return
    now   = datetime.datetime.utcnow()
    tier  = user.tier or "free"
    limit = SEARCH_LIMITS.get(tier, 3)

    window_start = None
    if user.last_search_date:
        try:
            window_start = datetime.datetime.fromisoformat(user.last_search_date)
        except ValueError:
            window_start = datetime.datetime.fromisoformat(user.last_search_date + "T00:00:00")

    if window_start is None or (now - window_start).total_seconds() >= 86400:
        user.daily_searches_used = 0
        user.last_search_date = now.isoformat()

    if (user.daily_searches_used or 0) >= limit:
        raise HTTPException(
            status_code=429,
            detail=f"Search limit reached ({limit} searches per 24 hours on {tier} plan). Upgrade to Premium for more searches.",
        )
    user.daily_searches_used = (user.daily_searches_used or 0) + 1
    db.commit()


@router.post("/search", response_model=SearchResponse)
async def search_jobs(
    request: SearchRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
):
    if not request.keywords.strip() and not current_user.resume_text:
        raise HTTPException(status_code=400, detail="Provide keywords or upload a resume first")

    _charge_search_quota(current_user, db)

    params = SearchParams(
        keywords=request.keywords.strip(),
        location=request.location.strip() or DEFAULT_LOCATION,
        platforms=request.platforms,
        results_per_site=request.results_per_site,
        hours_old=request.hours_old,
        country=request.country_indeed,
        notify=request.auto_pipeline,
    )
    background_tasks.add_task(run_search, current_user.id, params)

    what = request.keywords.strip() or "jobs matching your resume"
    return SearchResponse(
        total_found=0, above_threshold=0, jobs=[],
        message=(
            f"Searching {', '.join(params.platforms)} for '{what}' in '{params.location}'. "
            "Jobs will appear in the feed as they are scored."
        ),
    )
