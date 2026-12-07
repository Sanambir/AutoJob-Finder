"""
Shared test setup.

Each test session gets a throwaway SQLite file. Gemini, SMTP and the job
boards are never contacted: GOOGLE_API_KEY and SMTP are left unset, and tests
that need AI output patch the call they exercise.

Run from backend/:  python -m pytest
"""
import os
import sys
import tempfile
import uuid

# Must be set before any app module is imported: config.py and database.py read
# these at import time.
_TMP = tempfile.mkdtemp(prefix="wfx-tests-")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-1234567890"
os.environ["COOKIE_SECURE"] = "false"
os.environ["GOOGLE_API_KEY"] = ""
os.environ["SMTP_EMAIL"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["ADMIN_EMAIL"] = ""

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from database import SessionLocal  # noqa: E402
from limiter import limiter  # noqa: E402
from main import app  # noqa: E402
from models import User  # noqa: E402
from services.job_store import create_job_record  # noqa: E402

limiter.enabled = False  # every request comes from the same test client IP


@pytest.fixture(scope="session")
def _app_started():
    with TestClient(app) as c:  # runs startup (DB init, migrations, scheduler)
        yield c


@pytest.fixture
def client(_app_started):
    """A fresh, logged-out client sharing the started app."""
    return TestClient(app)


def register(client: TestClient, *, verified: bool = True, password: str = "correct-horse-1") -> User:
    """Register a new user on `client` (which keeps the session cookie)."""
    email = f"user-{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": password, "name": "Test User"})
    assert r.status_code == 201, r.text
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).one()
        if verified:
            user.is_verified = True
            db.commit()
        db.refresh(user)
        db.expunge(user)
        return user
    finally:
        db.close()


def make_job(user_id: str, **fields) -> str:
    data = {
        "title": "Backend Engineer",
        "company": "Acme",
        "url": "https://example.com/job/1",
        "resume": "Python developer",
        "job_description": "We need Python.",
        "status": "scored",
        "match_score": 85,
        **fields,
    }
    return create_job_record(user_id, data)
