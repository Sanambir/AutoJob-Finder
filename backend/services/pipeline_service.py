"""
Job pipeline: scrape → score → one digest email.

Cover letters and resume suggestions are NOT generated here. They are created
on demand when the user clicks "Generate Cover Letter" on a job
(POST /api/jobs/{id}/tailor).

Everything that scores jobs goes through score_and_notify(), so searches,
scheduled runs, retries and admin rescoring all behave the same way.
"""
import asyncio
import concurrent.futures
import logging
import weakref
from dataclasses import dataclass, field
from typing import List, Optional

from database import SessionLocal
from models import Job, User
from routers.activity import log_activity
from services.email_service import send_match_digest
from services.job_scraper import scrape_jobs
from services.job_store import create_job_record, update_job, update_jobs
from services.scorer import score_resume

logger = logging.getLogger(__name__)

RESUME_CHARS       = 15000   # resume text sent to the scorer
JD_CHARS           = 8000    # job description text sent to the scorer
GEMINI_CONCURRENCY = 5       # simultaneous Gemini calls per event loop
SCRAPE_TIMEOUT_S   = 120.0   # per platform
DEFAULT_THRESHOLD  = 75


# ── Concurrency guards ────────────────────────────────────────────────────────

# asyncio primitives are bound to one event loop. Web requests run on uvicorn's
# loop and scheduled searches run on their own loop (asyncio.run in a thread),
# so keep one semaphore per loop.
_gemini_sems: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)


def _gemini_sem() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _gemini_sems.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(GEMINI_CONCURRENCY)
        _gemini_sems[loop] = sem
    return sem


# jobspy is memory-hungry and its threads cannot be interrupted after a
# timeout, so scraping uses a small dedicated pool.
_scrape_pool: Optional[concurrent.futures.ThreadPoolExecutor] = None


def _get_scrape_pool() -> concurrent.futures.ThreadPoolExecutor:
    global _scrape_pool
    if _scrape_pool is None:
        _scrape_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="scrape")
    return _scrape_pool


# ── Scoring + notification ────────────────────────────────────────────────────

def _load_context(user_id: str, job_ids: List[str]) -> Optional[dict]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return None
        jobs = db.query(Job).filter(Job.user_id == user_id, Job.id.in_(job_ids)).all()
        return {
            "threshold": user.match_threshold if user.match_threshold is not None else DEFAULT_THRESHOLD,
            "email":     user.email,
            "name":      user.name,
            "verified":  bool(user.is_verified),
            "jobs": [
                {
                    "id":          j.id,
                    "resume":      j.resume or "",
                    "description": j.job_description or "",
                    "title":       j.title or "",
                    "company":     j.company or "",
                    "url":         j.url or "",
                }
                for j in jobs
            ],
        }
    finally:
        db.close()


async def _score_one(job: dict, threshold: int) -> Optional[dict]:
    """Score one job and store the result. Returns the score dict, or None on failure."""
    async with _gemini_sem():
        await asyncio.to_thread(update_job, job["id"], status="scoring", error=None)
        try:
            result = await score_resume(job["resume"][:RESUME_CHARS], job["description"][:JD_CHARS])
        except Exception as e:
            logger.warning("Scoring failed for job %s: %s", job["id"], e)
            await asyncio.to_thread(
                update_job, job["id"], status="error", error=f"Scoring failed: {str(e)[:200]}"
            )
            return None

    score = result["match_score"]
    await asyncio.to_thread(
        update_job, job["id"],
        match_score=score,
        reasoning=result.get("reasoning", ""),
        missing_skills=result.get("missing_skills", []),
        status="scored" if score >= threshold else "below_threshold",
    )
    return result


async def _send_digest(user_id: str, ctx: dict, matches: List[dict], search_label: str) -> bool:
    ids = [m["id"] for m in matches]

    if not ctx["verified"]:
        # Defence in depth: entry points already require verification.
        await asyncio.to_thread(
            update_jobs, ids, error="Match email not sent: verify your email address first."
        )
        return False

    try:
        sent = await asyncio.to_thread(
            send_match_digest, ctx["email"], ctx["name"], search_label,
            sorted(matches, key=lambda m: m["score"], reverse=True),
        )
    except Exception as e:
        logger.warning("Match digest failed for user %s: %s", user_id, e)
        await asyncio.to_thread(update_jobs, ids, error=f"Match email failed: {str(e)[:150]}")
        await asyncio.to_thread(log_activity, user_id, "error", f"Match email failed: {str(e)[:150]}")
        return False

    if not sent:   # SMTP not configured
        return False

    await asyncio.to_thread(update_jobs, ids, status="emailed", error=None)
    await asyncio.to_thread(
        log_activity, user_id, "emailed", f"Match email sent with {len(ids)} job(s)"
    )
    return True


async def score_and_notify(
    user_id: str,
    job_ids: List[str],
    *,
    notify: bool,
    search_label: str = "",
) -> dict:
    """Score the given jobs (owned by user_id) and, if notify is True, email
    the user one digest of every job at or above their threshold.

    The digest always goes to the account's own email address.
    """
    if not job_ids:
        return {"scored": 0, "matched": 0, "emailed": False}

    ctx = await asyncio.to_thread(_load_context, user_id, job_ids)
    if not ctx or not ctx["jobs"]:
        return {"scored": 0, "matched": 0, "emailed": False}

    threshold = ctx["threshold"]
    results = await asyncio.gather(
        *[_score_one(job, threshold) for job in ctx["jobs"]],
        return_exceptions=True,
    )

    matches: List[dict] = []
    scored = 0
    for job, result in zip(ctx["jobs"], results):
        if isinstance(result, BaseException):
            logger.error("Unexpected pipeline error for job %s: %r", job["id"], result)
            await asyncio.to_thread(
                update_job, job["id"], status="error", error=f"Pipeline error: {str(result)[:200]}"
            )
            continue
        if result is None:
            continue
        scored += 1
        if result["match_score"] >= threshold:
            matches.append({
                **job,
                "score":          result["match_score"],
                "reasoning":      result.get("reasoning", ""),
                "missing_skills": result.get("missing_skills", []),
            })

    emailed = False
    if notify and matches:
        emailed = await _send_digest(user_id, ctx, matches, search_label)

    await asyncio.to_thread(
        log_activity, user_id, "pipeline",
        f"Scored {scored} job(s); {len(matches)} at or above {threshold}%"
        + ("; match email sent" if emailed else ""),
    )
    return {"scored": scored, "matched": len(matches), "emailed": emailed}


# ── Search ────────────────────────────────────────────────────────────────────

@dataclass
class SearchParams:
    keywords: str = ""
    location: str = "Remote"
    platforms: List[str] = field(default_factory=lambda: ["linkedin", "adzuna"])
    results_per_site: int = 10
    hours_old: int = 72
    country: str = "usa"
    notify: bool = True   # the "Email summary" switch: email matches when done


NO_QUERY_MESSAGE = "Enter keywords, or save a target job title in your profile."


def search_query(keywords: Optional[str], target_title: Optional[str]) -> str:
    """What to search the job boards for: the keywords, else the saved target
    job title. Returns "" when there is neither.

    Never falls back to resume text: the top of a resume is usually the
    applicant's name and contact details, which would be sent to LinkedIn and
    Adzuna as a search query.
    """
    return (keywords or "").strip() or (target_title or "").strip()


def _load_user_for_search(user_id: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return None
        seen = {
            ((t or "").lower().strip(), (c or "").lower().strip())
            for t, c in db.query(Job.title, Job.company).filter(Job.user_id == user_id).all()
        }
        return {
            "resume": user.resume_text or "", "email": user.email, "name": user.name,
            "target_title": user.target_title, "seen": seen,
        }
    finally:
        db.close()


async def run_search(user_id: str, params: SearchParams) -> None:
    """Scrape the requested platforms, store new jobs, then score and notify."""
    user = await asyncio.to_thread(_load_user_for_search, user_id)
    if not user:
        return

    query = search_query(params.keywords, user["target_title"])
    if not query:
        await asyncio.to_thread(log_activity, user_id, "error", f"Search skipped: {NO_QUERY_MESSAGE}")
        return

    # Scrape one platform at a time to keep peak memory down.
    loop = asyncio.get_running_loop()
    pool = _get_scrape_pool()
    raw_jobs: list = []
    for platform in params.platforms:
        try:
            result = await asyncio.wait_for(
                loop.run_in_executor(
                    pool,
                    lambda p=platform: scrape_jobs(
                        keywords=query,
                        location=params.location,
                        platforms=[p],
                        results_per_site=params.results_per_site,
                        hours_old=params.hours_old,
                        country_indeed=params.country,
                    ),
                ),
                timeout=SCRAPE_TIMEOUT_S,
            )
            raw_jobs.extend(result)
            logger.info("[%s] scraped %d jobs", platform, len(result))
        except asyncio.TimeoutError:
            logger.warning("[%s] scrape timed out after %ss", platform, SCRAPE_TIMEOUT_S)
        except Exception as e:
            logger.warning("[%s] scrape failed: %s", platform, e)

    label = params.keywords or "resume match"
    if not raw_jobs:
        await asyncio.to_thread(log_activity, user_id, "search", f"No jobs found for '{label}'")
        return

    # Skip jobs this user already has (same title + company), including
    # duplicates within this batch.
    seen = user["seen"]
    new_jobs = []
    for j in raw_jobs:
        key = ((j.get("title") or "").lower().strip(), (j.get("company") or "").lower().strip())
        if key in seen:
            continue
        seen.add(key)
        new_jobs.append(j)

    await asyncio.to_thread(
        log_activity, user_id, "search",
        f"Found {len(raw_jobs)} jobs for '{label}' ({len(new_jobs)} new)",
    )
    if not new_jobs:
        return

    job_ids = []
    for job in new_jobs:
        job_id = await asyncio.to_thread(create_job_record, user_id, {
            "title": job.get("title", ""), "company": job.get("company", ""), "url": job.get("url", ""),
            "resume": user["resume"], "job_description": job.get("description", ""),
            "recipient_email": user["email"], "applicant_name": user["name"],
            "status": "queued", "platform": job.get("platform", ""),
            "location": job.get("location", ""), "date_posted": job.get("date_posted", ""),
            "salary_min": job.get("salary_min", ""), "salary_max": job.get("salary_max", ""),
            "job_type": job.get("job_type", ""),
        })
        job_ids.append(job_id)

    await score_and_notify(user_id, job_ids, notify=params.notify, search_label=params.keywords)
