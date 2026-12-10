"""Phase 5 tests: Application workflow, status timeline, Kanban/Table views, and >15d stale highlight."""

from datetime import timedelta

from app.daos import application_dao, job_dao, llm_dao
from app.models import CVVersion, utc_now
from app.scrapers.base import RawJob, normalize_raw_job
from app.services import application_service


def test_application_lifecycle_timeline_and_stale_detection(client, db_session):
    job, _ = job_dao.upsert_job(
        db_session,
        normalize_raw_job(
            RawJob(
                source="gupy",
                external_id="app1",
                url="https://example.com/vaga/app1",
                title="Dev Python Júnior",
                company="Empresa Alpha",
                description="Python e SQL.",
            )
        ),
    )
    cv_ver = llm_dao.save_cv_version(
        db_session,
        CVVersion(
            job_id=job.id,
            cv_base_hash="cvh1",
            analysis_hash="anh1",
            markdown_text="# Candidata\nPython",
        ),
    )

    # 1. Save for later
    resp_save = client.post(
        f"/applications/job/{job.id}",
        data={"status": "salva", "note": "Interessante"},
        follow_redirects=False,
    )
    assert resp_save.status_code == 303

    # 2. Confirm sent with tailored CV version
    resp_apply = client.post(
        f"/applications/job/{job.id}",
        data={
            "status": "enviada",
            "cv_version_id": str(cv_ver.id),
            "note": "Enviada via portal",
        },
        follow_redirects=False,
    )
    assert resp_apply.status_code == 303

    app = application_dao.get_application_by_job_id(db_session, job.id)
    assert app is not None
    assert app.status == "enviada"
    assert app.cv_version_id == cv_ver.id
    assert app.applied_at is not None
    assert application_service.is_application_stale(app) is False

    # Simulate > 15 days without status change
    app.status_changed_at = utc_now() - timedelta(days=16)
    application_dao.save_application(db_session, app)
    assert application_service.is_application_stale(app) is True

    # Kanban & Table pages highlight stale application
    kanban_resp = client.get("/applications?view=kanban&stale_only=1")
    assert kanban_resp.status_code == 200
    assert "Sem resposta há 16 dias" in kanban_resp.text

    table_resp = client.get("/applications?view=table")
    assert table_resp.status_code == 200
    assert "Empresa Alpha" in table_resp.text

    # 3. Transition to entrevista and teste_tecnico via HTTP
    r_ent = client.post(
        f"/applications/{app.id}/status",
        data={"status": "entrevista", "event_note": "RH agendou conversa", "view": "kanban"},
        follow_redirects=False,
    )
    assert r_ent.status_code == 303
    r_tst = client.post(
        f"/applications/{app.id}/status",
        data={"status": "teste_tecnico", "event_note": "Desafio FastAPI", "view": "table"},
        follow_redirects=False,
    )
    assert r_tst.status_code == 303
    r_not = client.post(
        f"/applications/{app.id}/notes",
        data={"notes": "Preparar perguntas de arquitetura", "next_action_date": "2026-12-20", "view": "table"},
        follow_redirects=False,
    )
    assert r_not.status_code == 303

    db_session.expire_all()
    refreshed = application_dao.get_application_by_id(db_session, app.id)
    assert refreshed is not None
    assert refreshed.status == "teste_tecnico"
    assert refreshed.next_action_date == "2026-12-20"
    assert "arquitetura" in refreshed.notes
    # No longer stale once status moved from 'enviada'
    assert application_service.is_application_stale(refreshed) is False

    events = application_dao.list_events(db_session, app.id)
    assert [e.new_status for e in events] == ["salva", "enviada", "entrevista", "teste_tecnico"]
    assert events[2].previous_status == "enviada"
    assert events[3].note == "Desafio FastAPI"
