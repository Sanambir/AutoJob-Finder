"""
APScheduler-based daily auto-search scheduler.
Each user can have one enabled schedule that runs at a configured HH:MM time (UTC).
"""
import logging
import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)
scheduler = BackgroundScheduler(timezone="UTC")


def _run_user_search(user_id: str):
    """Execute the search pipeline for a scheduled user (runs in a scheduler thread)."""
    import asyncio
    from database import SessionLocal
    from models import UserSchedule, User
    from routers.activity import log_activity
    from services.pipeline_service import NO_QUERY_MESSAGE, SearchParams, run_search, search_query

    db = SessionLocal()
    try:
        sched = db.query(UserSchedule).filter(UserSchedule.user_id == user_id, UserSchedule.enabled == True).first()
        if not sched:
            return
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            return
        if not user.is_verified:
            logger.info("Skipping scheduled search for unverified user %s", user_id)
            return

        # Resolved at run time, so a target title saved after the schedule is used.
        query = search_query(sched.keywords, user.target_title)
        if not query:
            logger.info("Skipping scheduled search for user %s: no keywords or target title", user_id)
            log_activity(user_id, "error", f"Scheduled search skipped: {NO_QUERY_MESSAGE}")
            return

        params = SearchParams(
            keywords=query,
            location=sched.location or "Remote",
            platforms=sched.platforms or ["linkedin", "adzuna"],
            results_per_site=sched.results_per_site or 10,
            hours_old=sched.hours_old or 72,
            country=sched.country_indeed or "usa",
            notify=bool(sched.auto_pipeline),
        )

        sched.last_run = datetime.datetime.utcnow().isoformat()
        db.commit()
    except Exception as e:
        logger.error("Could not prepare scheduled search for user %s: %s", user_id, e)
        return
    finally:
        db.close()

    logger.info("Running scheduled search for user %s", user_id)
    try:
        # A fresh event loop for this thread. pipeline_service keeps one Gemini
        # semaphore per loop, so this does not clash with uvicorn's loop.
        asyncio.run(run_search(user_id, params))
    except Exception as e:
        logger.error("Scheduled search failed for user %s: %s", user_id, e)


def _job_id(user_id: str) -> str:
    return f"search_{user_id}"


def _parse_run_time(run_time: str) -> tuple[int, int]:
    hour_s, minute_s = run_time.split(":")
    hour, minute = int(hour_s), int(minute_s)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"run_time out of range: {run_time!r}")
    return hour, minute


def upsert_schedule(user_id: str, run_time: str, enabled: bool):
    """Add or update a cron job for this user. run_time is 'HH:MM' UTC.

    Raises ValueError for an unparsable run_time.
    """
    job_id = _job_id(user_id)
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    if enabled:
        hour, minute = _parse_run_time(run_time)
        scheduler.add_job(
            _run_user_search,
            CronTrigger(hour=hour, minute=minute),
            id=job_id,
            args=[user_id],
            replace_existing=True,
            misfire_grace_time=300,
        )
        logger.info("Scheduled daily search for user %s at %s UTC", user_id, run_time)


def remove_schedule(user_id: str):
    job_id = _job_id(user_id)
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)


def load_all_schedules():
    """Load all enabled schedules from DB on startup.

    A bad row is logged and skipped. It must never stop the app from starting.
    """
    from database import SessionLocal
    from models import UserSchedule
    db = SessionLocal()
    loaded = 0
    try:
        schedules = db.query(UserSchedule).filter(UserSchedule.enabled == True).all()
        for s in schedules:
            try:
                upsert_schedule(s.user_id, s.run_time, True)
                loaded += 1
            except Exception as e:
                logger.error(
                    "Skipping invalid schedule for user %s (run_time=%r): %s", s.user_id, s.run_time, e
                )
        logger.info("Loaded %d of %d user schedule(s) from DB", loaded, len(schedules))
    finally:
        db.close()

    # Always schedule the daily expiry check and deadline reminders
    _schedule_system_jobs()


def _schedule_system_jobs():
    """Register system-level scheduled jobs (expiry check, deadline reminders)."""
    if not scheduler.get_job("expiry_check"):
        scheduler.add_job(
            _check_job_expiry,
            CronTrigger(hour=3, minute=0),   # 03:00 UTC daily
            id="expiry_check",
            replace_existing=True,
            misfire_grace_time=600,
        )
        logger.info("Scheduled daily job expiry check at 03:00 UTC")

    if not scheduler.get_job("deadline_reminders"):
        scheduler.add_job(
            _send_deadline_reminders,
            CronTrigger(hour=8, minute=0),   # 08:00 UTC daily
            id="deadline_reminders",
            replace_existing=True,
            misfire_grace_time=600,
        )
        logger.info("Scheduled daily deadline reminders at 08:00 UTC")


def _check_job_expiry():
    """Check job URLs and mark expired ones. Runs daily at 03:00 UTC."""
    import time
    import urllib.request
    from database import SessionLocal
    from models import Job as JobModel

    db = SessionLocal()
    try:
        # Only check non-expired jobs with a URL, created in the last 60 days
        cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=60)).isoformat()
        jobs = (
            db.query(JobModel)
            .filter(
                JobModel.url != "",
                JobModel.url.isnot(None),
                JobModel.is_expired == False,
                JobModel.created_at >= cutoff,
            )
            .limit(200)   # cap per run to avoid overloading
            .all()
        )
        expired_count = 0
        for job in jobs:
            try:
                req = urllib.request.Request(
                    job.url,
                    headers={"User-Agent": "Mozilla/5.0"},
                    method="HEAD",
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    if resp.status == 404:
                        job.is_expired = True
                        expired_count += 1
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    job.is_expired = True
                    expired_count += 1
            except Exception:
                pass   # network errors → skip, try again tomorrow
            time.sleep(0.5)   # be polite to external servers

        if expired_count:
            db.commit()
        logger.info("Expiry check: marked %d/%d jobs as expired", expired_count, len(jobs))
    except Exception as e:
        logger.error("Expiry check failed: %s", e)
    finally:
        db.close()


def _send_deadline_reminders():
    """Email users about jobs whose deadline is tomorrow. Runs daily at 08:00 UTC."""
    from database import SessionLocal
    from models import Job as JobModel, User as UserModel
    from services.email_service import send_deadline_reminder

    tomorrow = (datetime.datetime.utcnow() + datetime.timedelta(days=1)).strftime("%Y-%m-%d")

    db = SessionLocal()
    try:
        jobs = db.query(JobModel).filter(JobModel.deadline == tomorrow).all()
        user_jobs: dict = {}
        for job in jobs:
            user_jobs.setdefault(job.user_id, []).append(job)

        for user_id, user_job_list in user_jobs.items():
            user = db.query(UserModel).filter(UserModel.id == user_id).first()
            if not user or not user.is_verified:
                continue
            send_deadline_reminder(
                user.email, user.name, [(j.title, j.company) for j in user_job_list]
            )
    except Exception as e:
        logger.error("Deadline reminders failed: %s", e)
    finally:
        db.close()
