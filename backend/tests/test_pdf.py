import io

from pypdf import PdfReader

from services.pdf_service import generate_cover_letter_pdf
from tests.conftest import make_job, register

TRICKY = 'I have <5 years at R&D Labs & "Co" <b>unclosed, and a <link> tag.'


def _pdf_text(data: bytes) -> str:
    return "".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def test_markup_characters_are_rendered_literally():
    pdf = generate_cover_letter_pdf("Jane <Doe> & Co", f"Dear team,\n\n{TRICKY}")
    text = _pdf_text(pdf)
    assert "<5 years at R&D Labs" in text
    assert "<b>unclosed" in text
    assert "Jane <Doe> & Co" in text


def test_cover_letter_download_with_markup(client):
    user = register(client)
    job_id = make_job(user.id, cover_letter=TRICKY, applicant_name="A & B")
    r = client.get(f"/api/jobs/{job_id}/cover-letter.pdf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "<5 years" in _pdf_text(r.content)


def test_cover_letter_download_is_owner_only(client):
    owner = register(client)
    job_id = make_job(owner.id, cover_letter="Hello")
    from fastapi.testclient import TestClient
    from main import app

    other = TestClient(app)
    register(other)
    assert other.get(f"/api/jobs/{job_id}/cover-letter.pdf").status_code == 404
