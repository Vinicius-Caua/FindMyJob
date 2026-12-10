"""Phase 1 tests: DB WAL+FTS5, Profile CRUD, PII protection, and local PDF/DOCX CV extraction."""

import io

from docx import Document
from sqlalchemy import text
from weasyprint import HTML

from app.models import Job
from app.services import profile_service


def test_health_and_profile_page(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    prof = client.get("/profile")
    assert prof.status_code == 200
    assert "Meu Perfil" in prof.text


def test_sqlite_wal_and_fts5_triggers(db_session):
    mode = db_session.exec(text("PRAGMA journal_mode;")).scalar()
    assert str(mode).lower() == "wal"

    job = Job(
        source="manual",
        external_id="m1",
        url="https://example.com/vaga/1",
        title="Desenvolvedora Python Júnior",
        company="Empresa Teste",
        description="Vaga para FastAPI, SQLite e Docker.",
        content_hash="abc123",
    )
    db_session.add(job)
    db_session.commit()

    rows = db_session.exec(
        text("SELECT rowid FROM job_fts WHERE job_fts MATCH 'FastAPI';")
    ).all()
    assert len(rows) == 1


def test_profile_update_and_zero_pii_in_compact_profile(client, db_session):
    resp = client.post(
        "/profile",
        data={
            "name": "Maria Carolina Souza",
            "email": "maria.souza@example.com",
            "phone": "(11) 98765-4321",
            "city": "São Paulo",
            "state": "sp",
            "linkedin": "https://linkedin.com/in/mariasouza",
            "github": "https://github.com/mariasouza",
            "portfolio": "https://mariasouza.dev",
            "seniority": "junior",
            "about_me": "Sou Maria Carolina, contato maria.souza@example.com, estudando Python e SQL.",
            "tags_interest": "Python, SQL, FastAPI, python",
            "tags_avoid": "COBOL, PHP",
            "work_modes": ["remoto", "hibrido"],
            "accepted_locations": "Brasil, São Paulo",
            "languages": "Português, Inglês",
            "salary_expectation": "R$ 4.000",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303

    data = profile_service.get_profile_view_data(db_session)
    profile = data["profile"]
    assert profile.state == "SP"
    assert data["tags_interest"] == ["Python", "SQL", "FastAPI"]
    assert data["tags_avoid"] == ["COBOL", "PHP"]

    compact = profile_service.build_compact_profile(profile)
    for pii in [
        "Maria Carolina",
        "maria.souza@example.com",
        "98765-4321",
        "linkedin.com",
        "github.com",
        "mariasouza.dev",
    ]:
        assert pii not in compact

    # Ensure saved tags render inside escaped data-initial without breaking x-data HTML
    page = client.get("/profile")
    assert page.status_code == 200
    assert "data-initial=" in page.text
    assert "&#34;Python&#34;" in page.text
    assert 'tags: ["Python"' not in page.text


def test_cv_upload_pdf_and_docx_local_extraction(client, db_session):
    # 1. Generate valid DOCX in memory
    doc = Document()
    doc.add_heading("Experiência", level=1)
    doc.add_paragraph("Desenvolvimento de APIs em Python com FastAPI e SQLite.")
    docx_buf = io.BytesIO()
    doc.save(docx_buf)

    resp_docx = client.post(
        "/profile/cv/upload",
        files={
            "file": (
                "curriculo.docx",
                docx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert resp_docx.status_code == 200
    assert "FastAPI" in resp_docx.text

    # 2. Generate valid PDF in memory
    pdf_bytes = HTML(
        string="<html><body><h1>RESUMO</h1><p>Transição para tecnologia com Python, Git e Docker.</p></body></html>"
    ).write_pdf()
    resp_pdf = client.post(
        "/profile/cv/upload",
        files={"file": ("curriculo.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp_pdf.status_code == 200
    assert "Python" in resp_pdf.text

    # 3. Edit markdown manually
    resp_md = client.post(
        "/profile/cv/markdown",
        data={"markdown_text": "## Resumo\n- Python, FastAPI e Docker"},
    )
    assert resp_md.status_code == 200
    latest = profile_service.get_profile_view_data(db_session)["cv"]
    assert latest is not None
    assert "FastAPI e Docker" in latest.markdown_text


def test_cv_upload_rejects_invalid_extension(client):
    resp = client.post(
        "/profile/cv/upload",
        files={"file": ("virus.exe", b"nope", "application/octet-stream")},
    )
    assert resp.status_code == 400
    assert "Formato inválido" in resp.text


def test_htmx_cv_upload_preserves_profile_form_and_optional_links(client, db_session):
    # Optional LinkedIn/GitHub (empty or without https://)
    r_prof = client.post(
        "/profile",
        data={
            "name": "João Teste",
            "email": "joao@example.com",
            "linkedin": "",
            "github": "github.com/joaoteste",
            "seniority": "junior",
            "tags_interest": "Python",
        },
        follow_redirects=False,
    )
    assert r_prof.status_code == 303
    p = profile_service.get_profile_view_data(db_session)["profile"]
    assert p.linkedin == ""
    assert p.github == "https://github.com/joaoteste"

    # HTMX CV upload returns ONLY the CV panel (never wiping left-side contact inputs in browser)
    doc = Document()
    doc.add_paragraph("Experiência com Python e SQL.")
    buf = io.BytesIO()
    doc.save(buf)
    resp_htmx = client.post(
        "/profile/cv/upload",
        headers={"HX-Request": "true"},
        files={
            "file": (
                "cv.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert resp_htmx.status_code == 200
    assert 'id="profile-cv-panel"' in resp_htmx.text
    assert 'name="email"' not in resp_htmx.text


def test_tag_suggestions_and_structured_languages_editor(client, db_session):
    parsed = profile_service.parse_languages_list("Português (Nativo), Inglês (Avançado), Espanhol")
    assert parsed == [
        {"language": "Português", "proficiency": "Nativo"},
        {"language": "Inglês", "proficiency": "Avançado"},
        {"language": "Espanhol", "proficiency": "Intermediário"},
    ]

    resp = client.post(
        "/profile",
        data={
            "name": "Marina",
            "languages": "Português (Nativo), Inglês (Intermediário)",
            "tags_interest": "PowerPoint, SQL",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303

    page = client.get("/profile")
    assert page.status_code == 200
    assert "PowerPoint" in page.text
    assert "tag-suggestions-data" in page.text
    assert "languageEditor($el)" in page.text
    assert "Ingl\\u00eas" in page.text or "Inglês" in page.text


