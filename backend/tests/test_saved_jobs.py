from tests.conftest import make_job, register


def test_saved_list_has_the_same_fields_as_the_job_list(client):
    user = register(client)
    job_id = make_job(
        user.id,
        deadline="2027-01-15",
        interview_prep="Q1: Tell me about yourself",
        is_expired=True,
        resume_id="resume-123",
    )
    assert client.post(f"/api/saved/{job_id}").status_code == 201

    saved = client.get("/api/saved").json()
    assert len(saved) == 1
    job = client.get(f"/api/jobs/{job_id}").json()
    assert saved[0] == job
    assert saved[0]["deadline"] == "2027-01-15"
    assert saved[0]["interview_prep"] == "Q1: Tell me about yourself"
    assert saved[0]["is_expired"] is True
    assert saved[0]["resume_id"] == "resume-123"


def test_cannot_save_someone_elses_job(client):
    owner = register(client)
    job_id = make_job(owner.id)
    from fastapi.testclient import TestClient
    from main import app

    other = TestClient(app)
    register(other)
    assert other.post(f"/api/saved/{job_id}").status_code == 404
    assert other.get("/api/saved").json() == []
