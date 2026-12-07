"""Model fallback, holds and pacing in services/gemini_client.py."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from services import gemini_client as gc


class APIError(Exception):
    """Stand-in for the SDK's APIError.

    The SDK's constructor differs between versions (production pins 1.2.0,
    which wants an HTTP response object), but every version exposes `.code`
    and formats str() as "<code> <STATUS>. <error body>", which is all
    gemini_client reads.
    """

    def __init__(self, code, body):
        self.code = code
        super().__init__(f"{code} {body['error']['status']}. {body['error']}")


def quota_error(daily: bool, retry_s: int = 23) -> APIError:
    quota = "GenerateRequestsPerDayPerProjectPerModel-FreeTier" if daily else "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
    return APIError(429, {"error": {
        "code": 429, "status": "RESOURCE_EXHAUSTED",
        "message": f"You exceeded your current quota. Please retry in {retry_s}.4s.",
        "details": [
            {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota}]},
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{retry_s}s"},
        ],
    }})


def overloaded() -> APIError:
    return APIError(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "The model is overloaded."}})


class FakeClient:
    """`behaviour[model]` is a list of outcomes consumed per call: an Exception to raise, or text."""

    def __init__(self, behaviour=None):
        self.behaviour = behaviour or {}
        self.calls = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, *, model, contents, config=None):
        self.calls.append(model)
        script = self.behaviour.get(model, [])
        outcome = script.pop(0) if script else f"ok from {model}"
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    gc._reset_for_tests()
    monkeypatch.setattr(gc, "_OVERLOAD_PAUSE", 0)
    yield
    gc._reset_for_tests()


def run(coro):
    return asyncio.run(coro)


def test_uses_first_model_when_available():
    client = FakeClient()
    r = run(gc.generate(client, ["a", "b"], contents="x"))
    assert r.text == "ok from a"
    assert client.calls == ["a"]


def test_daily_quota_falls_back_and_holds_model_until_reset():
    client = FakeClient({"a": [quota_error(daily=True)]})
    r = run(gc.generate(client, ["a", "b"], contents="x"))
    assert r.text == "ok from b"
    held = {s["model"]: s["on_hold_seconds"] for s in gc.status()}
    assert held["a"] > 60          # until midnight Pacific, not a short pause

    # Later calls skip the held model without asking it again.
    client.calls.clear()
    run(gc.generate(client, ["a", "b"], contents="x"))
    assert client.calls == ["b"]


def test_per_minute_limit_holds_for_googles_suggested_delay():
    client = FakeClient({"a": [quota_error(daily=False, retry_s=7)]})
    run(gc.generate(client, ["a", "b"], contents="x"))
    held = {s["model"]: s["on_hold_seconds"] for s in gc.status()}
    assert 5 <= held["a"] <= 7


def test_all_models_out_for_the_day_raises_a_readable_error():
    client = FakeClient({"a": [quota_error(daily=True)], "b": [quota_error(daily=True)]})
    start = time.monotonic()
    with pytest.raises(gc.GeminiQuotaExceeded, match="usage limit"):
        run(gc.generate(client, ["a", "b"], contents="x"))
    assert time.monotonic() - start < 2   # doesn't sit waiting for tomorrow


def test_short_hold_on_every_model_waits_then_succeeds():
    client = FakeClient({"a": [quota_error(daily=False, retry_s=1)]})
    start = time.monotonic()
    r = run(gc.generate(client, ["a"], contents="x"))
    assert r.text == "ok from a"
    assert client.calls == ["a", "a"]
    assert time.monotonic() - start >= 0.9


def test_overloaded_model_is_retried_once_then_skipped():
    client = FakeClient({"a": [overloaded(), overloaded()]})
    r = run(gc.generate(client, ["a", "b"], contents="x"))
    assert r.text == "ok from b"
    assert client.calls == ["a", "a", "b"]


def test_other_errors_are_raised_immediately():
    bad = APIError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "bad prompt"}})
    client = FakeClient({"a": [bad]})
    with pytest.raises(APIError):
        run(gc.generate(client, ["a", "b"], contents="x"))
    assert client.calls == ["a"]


def test_pacing_spreads_a_burst_across_models(monkeypatch):
    monkeypatch.setattr(gc, "GEMINI_RPM", {"a": 2, "b": 2, "*": 2})
    client = FakeClient()

    async def burst():
        return await asyncio.gather(*(gc.generate(client, ["a", "b"], contents="x") for _ in range(4)))

    run(burst())
    assert sorted(client.calls) == ["a", "a", "b", "b"]


def test_pacing_waits_when_every_model_is_at_its_per_minute_budget(monkeypatch):
    monkeypatch.setattr(gc, "GEMINI_RPM", {"a": 2, "*": 2})
    monkeypatch.setattr(gc, "_WINDOW", 1.0)
    client = FakeClient()

    async def burst():
        return await asyncio.gather(*(gc.generate(client, ["a"], contents="x") for _ in range(3)))

    start = time.monotonic()
    run(burst())
    assert client.calls == ["a", "a", "a"]
    assert time.monotonic() - start >= 0.9   # third request waited for the window


def test_rpm_settings_parse_overrides():
    from config import _rpm_table
    table = _rpm_table("gemini-3-flash-preview=1000, *=60, junk, x=notanumber")
    assert table["gemini-3-flash-preview"] == 1000
    assert table["*"] == 60
    assert table["gemini-3.5-flash-lite"] == 15
    assert "x" not in table


def test_scoring_uses_the_scoring_models_and_falls_back(monkeypatch):
    from services import scorer
    from config import SCORING_MODELS
    first, second = SCORING_MODELS[0], SCORING_MODELS[1]
    client = FakeClient({
        first: [quota_error(daily=True)],
        second: ['{"match_score": 81, "reasoning": "Good fit.", "missing_skills": ["Go"]}'],
    })
    monkeypatch.setattr(scorer, "_client", client)
    result = run(scorer.score_resume("resume", "job"))
    assert result == {"match_score": 81, "reasoning": "Good fit.", "missing_skills": ["Go"]}
    assert client.calls == [first, second]
