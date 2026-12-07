"""Adzuna: only the returned jobs get their tracking links resolved, in parallel, within a budget."""
import threading
import time

import pytest

from services import adzuna_scraper as az


def _api_payload(n=50):
    return {"results": [
        {
            "title": f"Job {i}",
            "company": {"display_name": "Acme"},
            "location": {"display_name": "Remote"},
            "redirect_url": f"https://www.adzuna.com/land/ad/{i}",
            "description": "desc",
            "created": "2026-12-01T00:00:00Z",
        }
        for i in range(n)
    ]}


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


@pytest.fixture
def adzuna(monkeypatch):
    """Fake Adzuna API + link resolution. Returns a dict to tune behaviour and inspect calls."""
    state = {"api_calls": 0, "resolved": [], "delay": 0.0, "fail": set(), "slow": set()}
    lock = threading.Lock()

    def fake_get(url, params=None, timeout=None):
        state["api_calls"] += 1
        state["params"] = params
        return _FakeResponse(_api_payload())

    def fake_resolve(client, redirect_url):
        with lock:
            state["resolved"].append(redirect_url)
        job_no = redirect_url.rsplit("/", 1)[1]
        time.sleep(5 if job_no in state["slow"] else state["delay"])
        if job_no in state["fail"]:
            return redirect_url, "job board"
        return f"https://www.indeed.com/viewjob?jk={job_no}", "indeed"

    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    monkeypatch.setattr(az.httpx, "get", fake_get)
    monkeypatch.setattr(az, "_resolve_url", fake_resolve)
    monkeypatch.setattr(az, "_cache", {})
    monkeypatch.setattr(az, "_resolved", {})
    monkeypatch.setattr(az, "_daily", {})
    return state


def test_only_returned_jobs_are_resolved(adzuna):
    jobs = az.scrape_adzuna("python", results_wanted=10)
    assert len(jobs) == 10
    assert len(adzuna["resolved"]) == 10
    assert jobs[0]["url"] == "https://www.indeed.com/viewjob?jk=0"
    assert jobs[0]["platform"] == "indeed"


def test_links_resolve_in_parallel(adzuna):
    adzuna["delay"] = 0.5
    start = time.monotonic()
    az.scrape_adzuna("python", results_wanted=10)
    # Ten 0.5s lookups one after another would take 5s.
    assert time.monotonic() - start < 2


def test_slow_links_keep_the_redirect_and_do_not_block(adzuna, monkeypatch):
    monkeypatch.setattr(az, "_RESOLVE_BUDGET", 1)
    adzuna["slow"] = {"3"}
    start = time.monotonic()
    jobs = az.scrape_adzuna("python", results_wanted=5)
    assert time.monotonic() - start < 3
    assert jobs[3]["url"] == "https://www.adzuna.com/land/ad/3"
    assert jobs[2]["url"] == "https://www.indeed.com/viewjob?jk=2"


def test_cache_hits_reuse_resolved_links_and_retry_failures(adzuna):
    adzuna["fail"] = {"1"}
    first = az.scrape_adzuna("python", results_wanted=3)
    assert first[1]["url"] == "https://www.adzuna.com/land/ad/1"
    assert adzuna["api_calls"] == 1

    adzuna["fail"] = set()
    adzuna["resolved"].clear()
    second = az.scrape_adzuna("python", results_wanted=3)
    assert adzuna["api_calls"] == 1                                   # served from cache
    assert adzuna["resolved"] == ["https://www.adzuna.com/land/ad/1"]  # only the failed one retried
    assert second[1]["url"] == "https://www.indeed.com/viewjob?jk=1"


def test_cached_batch_is_not_mutated(adzuna):
    az.scrape_adzuna("python", results_wanted=5)
    (cached, _ts), = az._cache.values()
    assert all(j["url"].startswith("https://www.adzuna.com/") for j in cached)


def test_remote_searches_do_not_send_where_remote(adzuna):
    # Live API: where=remote returns 0 results; what_or=remote returns remote jobs.
    az.scrape_adzuna("python", location="Remote", results_wanted=1)
    assert "where" not in adzuna["params"]
    assert adzuna["params"]["what_or"] == "remote"


def test_city_searches_send_where(adzuna):
    az.scrape_adzuna("python", location="Toronto", results_wanted=1)
    assert adzuna["params"]["where"] == "Toronto"
    assert "what_or" not in adzuna["params"]
