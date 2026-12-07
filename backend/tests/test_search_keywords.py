"""Searches need keywords or a saved target job title; resume text is never used as the query."""
import asyncio

import pytest

from database import SessionLocal
from models import User
from routers import search as search_router
from services import pipeline_service
from tests.conftest import register


@pytest.fixture
def captured(monkeypatch):
    """Capture the params of searches the endpoint starts, without scraping."""
    calls = []

    async def fake_run_search(user_id, params):
        calls.append(params)

    monkeypatch.setattr(search_router, "run_search", fake_run_search)
    return calls


def _searches_used(user_id):
    db = SessionLocal()
    try:
        return db.query(User).filter(User.id == user_id).one().daily_searches_used or 0
    finally:
        db.close()


def test_search_without_keywords_or_title_is_refused_and_not_charged(client, captured):
    user = register(client)
    r = client.post("/api/search", json={"keywords": "   "})
    assert r.status_code == 400
    assert "target job title" in r.json()["detail"]
    assert captured == []
    assert _searches_used(user.id) == 0


def test_search_without_keywords_uses_the_saved_title(client, captured):
    register(client)
    assert client.patch("/api/user/profile", json={"target_title": "  Data Engineer "}).status_code == 200
    r = client.post("/api/search", json={"keywords": ""})
    assert r.status_code == 200, r.text
    assert captured[0].keywords == "Data Engineer"
    assert "Data Engineer" in r.json()["message"]


def test_keywords_win_over_the_saved_title(client, captured):
    register(client)
    client.patch("/api/user/profile", json={"target_title": "Data Engineer"})
    client.post("/api/search", json={"keywords": "rust developer"})
    assert captured[0].keywords == "rust developer"


def test_target_title_is_saved_returned_and_cleared(client):
    register(client)
    client.patch("/api/user/profile", json={"target_title": "Product Manager"})
    assert client.get("/api/auth/me").json()["target_title"] == "Product Manager"
    assert client.get("/api/user/me").json()["target_title"] == "Product Manager"
    client.patch("/api/user/profile", json={"target_title": ""})
    assert client.get("/api/auth/me").json()["target_title"] is None
    assert client.patch("/api/user/profile", json={"target_title": "x" * 101}).status_code == 422


def test_schedule_needs_keywords_or_title_to_be_enabled(client):
    register(client)
    body = {"keywords": "", "run_time": "09:00", "enabled": True}
    r = client.put("/api/schedule", json=body)
    assert r.status_code == 400
    assert "target job title" in r.json()["detail"]

    assert client.put("/api/schedule", json={**body, "enabled": False}).status_code == 200
    client.patch("/api/user/profile", json={"target_title": "Data Engineer"})
    assert client.put("/api/schedule", json=body).status_code == 200


def test_pipeline_never_searches_on_resume_text(client, monkeypatch):
    user = register(client)
    db = SessionLocal()
    db.query(User).filter(User.id == user.id).one().resume_text = "Jane Doe jane@example.com 555-0100"
    db.commit()
    db.close()

    scraped = []
    monkeypatch.setattr(pipeline_service, "scrape_jobs", lambda **kw: scraped.append(kw) or [])
    params = pipeline_service.SearchParams(keywords="", location="Remote", platforms=["adzuna"],
                                           results_per_site=5, hours_old=72, country="usa", notify=False)
    asyncio.run(pipeline_service.run_search(user.id, params))
    assert scraped == []

    activity = client.get("/api/activity").json()
    assert any("target job title" in a["message"] for a in activity)


def test_scheduled_run_without_keywords_or_title_is_skipped(client, monkeypatch):
    # A schedule saved before keywords were required.
    from models import UserSchedule
    from services import scheduler

    user = register(client)
    db = SessionLocal()
    db.add(UserSchedule(user_id=user.id, keywords="", enabled=True, run_time="09:00"))
    db.commit()
    db.close()

    runs = []

    async def fake_run_search(user_id, params):
        runs.append(params)

    monkeypatch.setattr(pipeline_service, "run_search", fake_run_search)
    scheduler._run_user_search(user.id)
    assert runs == []

    client.patch("/api/user/profile", json={"target_title": "Data Engineer"})
    scheduler._run_user_search(user.id)
    assert [p.keywords for p in runs] == ["Data Engineer"]
