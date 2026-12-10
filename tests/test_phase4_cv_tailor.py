"""Phase 4 tests: CV tailoring cache, no raw description / no PII sent, header re-injection, ATS PDF/DOCX."""

import io
from pathlib import Path
from typing import List, Type, TypeVar

from docx import Document
from pydantic import BaseModel

from app.daos import job_dao
from app.llm.client import LLMClient, LLMResult
from app.llm.schemas import JobAnalysisSchema, RequirementMatch, TailoredCVSchema
from app.scrapers.base import RawJob, normalize_raw_job
from app.services import profile_service, tailor_service

T = TypeVar("T", bound=BaseModel)


class _DualFakeLLM(LLMClient):
    def __init__(self):
        self.calls: List[tuple[str, str]] = []

    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        max_output_tokens: int = 1200,
        temperature: float = 0.2,
    ) -> LLMResult:
        self.calls.append((response_schema.__name__, prompt))
        if response_schema is JobAnalysisSchema:
            parsed = JobAnalysisSchema(
                resumo=["Desenvolvimento backend Python"],
                requisitos_obrigatorios=[RequirementMatch(requisito="Python", atende="sim", detalhe="Domina Python")],
                requisitos_desejaveis=[],
                compatibilidade=85,
                chance="alta",
                justificativa="Forte aderência com Python e SQL.",
                lacunas=[],
                dicas=["Destacar APIs FastAPI"],
            )
        else:
            parsed = TailoredCVSchema(
                cv_markdown=(
                    "## Resumo Profissional\n"
                    "Desenvolvedora backend com foco em **Python**, **FastAPI** e **SQL**.\n\n"
                    "## Experiência\n"
                    "- Construção de APIs REST com FastAPI e testes automatizados."
                ),
                mudancas=[
                    "Destacou Python e FastAPI no resumo inicial.",
                    "Reordenou projetos backend para o topo.",
                ],
            )
        return LLMResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model="gemini-3.5-flash-lite",
            input_tokens=200,
            output_tokens=110,
            latency_ms=150,
        )

    def list_models(self) -> List[str]:
        return ["gemini-3.5-flash-lite"]


def test_tailor_cv_cache_zero_pii_and_ats_pdf_docx(client, db_session):
    profile_service.update_profile_from_form(
        db_session,
        {
            "name": "Clara Mendes",
            "email": "clara.mendes@example.com",
            "phone": "(21) 99888-7766",
            "city": "Rio de Janeiro",
            "state": "RJ",
            "linkedin": "https://linkedin.com/in/claramendes",
            "github": "https://github.com/claramendes",
            "seniority": "junior",
            "tags_interest": "Python, FastAPI, SQL",
        },
    )

    doc = Document()
    doc.add_paragraph("Clara Mendes - clara.mendes@example.com - (21) 99888-7766")
    doc.add_heading("Experiência", level=2)
    doc.add_paragraph("Projetos com Python, FastAPI e SQL.")
    buf = io.BytesIO()
    doc.save(buf)
    profile_service.save_uploaded_cv(db_session, "base.docx", buf.getvalue())

    raw_marker = "MARCADOR_DESCRICAO_BRUTA_NAO_ENVIAR_NO_TAILOR"
    job, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(
            RawJob(
                source="programathor",
                external_id="pt-1",
                url="https://programathor.com.br/jobs/1",
                title="Desenvolvedora Python Júnior",
                company="Empresa RJ",
                description=f"Buscamos dev Python e FastAPI. {raw_marker}",
            )
        ),
    )

    fake = _DualFakeLLM()
    outcome1 = tailor_service.tailor_cv_for_job(db_session, job.id, llm_client=fake)
    assert outcome1.version is not None
    assert outcome1.cache_hit is False
    assert len(outcome1.changes) == 2

    # Verify calls: 1 analyze_job + 1 tailor_cv
    assert [c[0] for c in fake.calls] == ["JobAnalysisSchema", "TailoredCVSchema"]
    tailor_prompt = fake.calls[1][1]
    assert raw_marker not in tailor_prompt
    for pii in ["Clara Mendes", "clara.mendes@example.com", "99888-7766", "linkedin.com", "github.com"]:
        assert pii not in tailor_prompt

    # Contact header must be re-inserted locally in the final CV
    assert "# Clara Mendes" in outcome1.version.markdown_text
    assert "clara.mendes@example.com" in outcome1.version.markdown_text

    # Verify ATS PDF & DOCX files
    pdf_path = Path(outcome1.version.pdf_path)
    docx_path = Path(outcome1.version.docx_path)
    assert pdf_path.exists()
    assert pdf_path.read_bytes().startswith(b"%PDF-")

    assert docx_path.exists()
    generated_docx = Document(str(docx_path))
    assert len(generated_docx.tables) == 0
    assert len(generated_docx.inline_shapes) == 0
    full_docx_text = "\n".join(p.text for p in generated_docx.paragraphs)
    assert "Clara Mendes" in full_docx_text
    assert "FastAPI" in full_docx_text

    # Second call hits cache with zero extra LLM calls
    outcome2 = tailor_service.tailor_cv_for_job(db_session, job.id, llm_client=fake)
    assert outcome2.cache_hit is True
    assert len(fake.calls) == 2

    # HTTP routes for preview & download
    v_id = outcome1.version.id
    assert client.get(f"/cv/{v_id}").status_code == 200
    pdf_dl = client.get(f"/cv/{v_id}/download/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF-")
    docx_dl = client.get(f"/cv/{v_id}/download/docx")
    assert docx_dl.status_code == 200


def test_improve_base_cv_from_tags_and_favorites(client, db_session):
    profile_service.update_profile_from_form(
        db_session,
        {
            "name": "Lucas Andrade",
            "email": "lucas@example.com",
            "city": "Curitiba",
            "state": "PR",
            "linkedin": "",
            "github": "",
            "seniority": "junior",
            "tags_interest": "Python, SQL, FastAPI",
        },
    )
    doc = Document()
    doc.add_paragraph("Lucas Andrade - lucas@example.com")
    doc.add_paragraph("Projetos com Python, SQL e automação.")
    buf = io.BytesIO()
    doc.save(buf)
    profile_service.save_uploaded_cv(db_session, "base.docx", buf.getvalue())

    fav, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(
            RawJob(
                source="programathor",
                external_id="fav-cv-1",
                url="https://programathor.com.br/jobs/999",
                title="Dev Python FastAPI Docker",
                company="CuritibaTech",
                description="FastAPI, Docker e PostgreSQL.",
            )
        ),
    )
    job_dao.toggle_favorite(db_session, fav.id)

    fake = _DualFakeLLM()
    out1 = tailor_service.improve_base_cv_for_profile(db_session, llm_client=fake)
    assert out1.version is not None
    assert out1.cache_hit is False
    assert len(fake.calls) == 1

    prompt_sent = fake.calls[0][1]
    assert "Lucas Andrade" not in prompt_sent
    assert "lucas@example.com" not in prompt_sent
    assert "Python, SQL, FastAPI" in prompt_sent
    assert "fastapi" in prompt_sent.lower()
    assert "# Lucas Andrade" in out1.version.markdown_text

    # Cache hit on second call
    out2 = tailor_service.improve_base_cv_for_profile(db_session, llm_client=fake)
    assert out2.cache_hit is True
    assert len(fake.calls) == 1

    # Preview and PDF/DOCX downloads
    pv_id = out1.version.id
    assert client.get(f"/cv/profile/{pv_id}").status_code == 200
    assert client.get(f"/cv/profile/{pv_id}/download/pdf").content.startswith(b"%PDF-")
    assert client.get(f"/cv/profile/{pv_id}/download/docx").status_code == 200
