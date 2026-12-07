"""Adzuna client: one API call per query, cached, with correct remote handling."""
import pytest

from services import adzuna_scraper as az


def _api_payload(n=50):
    return {"results": [
        {
            "title": f"Job {i}",
            "company": {"display_name": "Acme"},
            "location": {"display_name": "Remote"},
            "redirect_url": f"https://www.adzuna.com/details/{i}",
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
    """Fake Adzuna API. Returns a dict for inspecting calls."""
    state = {"api_calls": 0}

    def fake_get(url, params=None, timeout=None):
        state["api_calls"] += 1
        state["params"] = params
        return _FakeResponse(_api_payload())

    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    monkeypatch.setattr(az.httpx, "get", fake_get)
    monkeypatch.setattr(az, "_cache", {})
    monkeypatch.setattr(az, "_daily", {})
    return state


def test_returns_requested_number_from_one_cached_batch(adzuna):
    first = az.scrape_adzuna("python", results_wanted=10)
    second = az.scrape_adzuna("python", results_wanted=5)
    assert len(first) == 10 and len(second) == 5
    assert adzuna["api_calls"] == 1
    assert first[0]["url"] == "https://www.adzuna.com/details/0"
    assert first[0]["platform"] == "job board"


def test_no_extra_requests_per_job(adzuna, monkeypatch):
    # Links used to be followed one HEAD request at a time, which made
    # searches time out. Only the single API call may hit the network.
    def boom(*a, **k):
        raise AssertionError("unexpected HTTP request")
    monkeypatch.setattr(az.httpx, "head", boom)
    monkeypatch.setattr(az.httpx, "Client", boom)
    assert len(az.scrape_adzuna("python", results_wanted=10)) == 10


def test_remote_searches_do_not_send_where_remote(adzuna):
    # Live API: where=remote returns 0 results; what_or=remote returns remote jobs.
    az.scrape_adzuna("python", location="Remote", results_wanted=1)
    assert "where" not in adzuna["params"]
    assert adzuna["params"]["what_or"] == "remote"


def test_city_searches_send_where(adzuna):
    az.scrape_adzuna("python", location="Toronto", results_wanted=1)
    assert adzuna["params"]["where"] == "Toronto"
    assert "what_or" not in adzuna["params"]
