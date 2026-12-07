"""
Small synchronous DB helpers for Job rows, used from background work.

Each call opens its own session unless one is passed in. From async code,
call these through asyncio.to_thread so the event loop is not blocked.
"""
import uuid
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from database import SessionLocal
from models import Job


def now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def update_job(job_id: str, db: Optional[Session] = None, **fields) -> None:
    """Update fields on one job."""
    own_session = db is None
    if own_session:
        db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job:
            for k, v in fields.items():
                setattr(job, k, v)
            job.updated_at = now_iso()
            db.commit()
    finally:
        if own_session:
            db.close()


def update_jobs(job_ids: Iterable[str], **fields) -> None:
    """Set the same fields on several jobs in one statement."""
    ids = list(job_ids)
    if not ids:
        return
    db = SessionLocal()
    try:
        db.query(Job).filter(Job.id.in_(ids)).update(
            {**fields, "updated_at": now_iso()}, synchronize_session=False
        )
        db.commit()
    finally:
        db.close()


def create_job_record(user_id: str, job_data: dict, db: Optional[Session] = None) -> str:
    """Create a job row. Unknown keys in job_data are ignored. Returns the new id."""
    own_session = db is None
    if own_session:
        db = SessionLocal()
    try:
        now = now_iso()
        job = Job(
            id=str(uuid.uuid4()), user_id=user_id,
            created_at=now, updated_at=now,
            **{k: v for k, v in job_data.items() if hasattr(Job, k)},
        )
        db.add(job)
        db.commit()
        return job.id
    finally:
        if own_session:
            db.close()
