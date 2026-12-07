"""Cover letters, suggestions and interview prep must see the whole resume."""
import asyncio
from types import SimpleNamespace

import pytest

from services import tailor_service

# A realistic resume: contact block first, work history well past 3,000 chars.
RESUME = (
    "Jane Doe | jane@example.com | 555-0100\n"
    + "Summary: experienced engineer. " * 120
    + "\nWORK HISTORY: Led payments platform at Acme (2019-2024)."
)


@pytest.fixture
def prompts(monkeypatch):
    sent = []

    async def fake_call(fn, *, model, contents, config):
        sent.append(contents)
        return SimpleNamespace(text="generated")

    monkeypatch.setattr(tailor_service, "_client", SimpleNamespace(models=SimpleNamespace(generate_content=None)))
    monkeypatch.setattr(tailor_service, "gemini_call_with_retry", fake_call)
    return sent


def test_resume_is_long_enough_to_catch_truncation():
    assert len(RESUME) > 3_500
    assert RESUME.index("WORK HISTORY") > 3_000


def test_cover_letter_and_suggestions_include_work_history(prompts):
    out = asyncio.run(tailor_service.tailor_documents(
        resume=RESUME, job_description="Payments role", missing_skills=["Go"],
        applicant_name="Jane", job_title="Engineer", company_name="Beta",
    ))
    assert out == {"resume_suggestions": "generated", "cover_letter": "generated"}
    assert len(prompts) == 2
    for prompt in prompts:
        assert "WORK HISTORY: Led payments platform" in prompt
        assert "first 1500 chars" not in prompt


def test_interview_prep_includes_work_history(prompts):
    asyncio.run(tailor_service.generate_interview_prep(
        resume=RESUME, job_description="Payments role", job_title="Engineer", company_name="Beta",
    ))
    assert "WORK HISTORY: Led payments platform" in prompts[0]


def test_long_job_descriptions_are_kept_up_to_the_limit(prompts):
    jd = "x" * 5_000 + " FINAL REQUIREMENT"
    asyncio.run(tailor_service.generate_interview_prep(
        resume=RESUME, job_description=jd, job_title="Engineer", company_name="Beta",
    ))
    assert "FINAL REQUIREMENT" in prompts[0]
