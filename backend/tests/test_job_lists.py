"""Job lists are small summaries; the full record comes from GET /jobs/{id}."""
from tests.conftest import make_job, register

HEAVY = {"resume", "job_description", "cover_letter", "resume_suggestions", "interview_prep",
         "applicant_name", "recipient_email"}


def test_list_leaves_out_heavy_fields(client):
    user = register(client)
    job_id = make_job(user.id, resume="R" * 10_000, job_description="D" * 6_000,
                      cover_letter="Dear team", interview_prep="Q1")
    listed = client.get("/api/jobs").json()["jobs"]
    assert [j["id"] for j in listed] == [job_id]
    assert HEAVY.isdisjoint(listed[0])
    assert listed[0]["kanban_stage"] == "discovered"
    assert len(client.get("/api/jobs").content) < 2_000

    full = client.get(f"/api/jobs/{job_id}").json()
    assert full["resume"] == "R" * 10_000
    assert full["cover_letter"] == "Dear team"
    assert full["interview_prep"] == "Q1"


def test_board_can_load_more_than_100_jobs(client):
    user = register(client)
    for i in range(120):
        make_job(user.id, title=f"Job {i}")
    page = client.get("/api/jobs?page_size=500").json()
    assert page["total"] == 120
    assert len(page["jobs"]) == 120
    assert page["page_size"] == 500
    assert client.get("/api/jobs?page_size=100000").json()["page_size"] == 500


def test_stage_change_shows_in_the_full_record(client):
    user = register(client)
    job_id = make_job(user.id)
    assert client.patch(f"/api/jobs/{job_id}/stage", json={"stage": "applied"}).status_code == 200
    assert client.get(f"/api/jobs/{job_id}").json()["kanban_stage"] == "applied"


def test_api_docs_are_off_by_default(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path
    assert client.get("/health").status_code == 200
