"""Phase 8 tests: the Fontes screen."""

from typing import List, Optional

import httpx
import pytest
from sqlmodel import Session

from app.daos import company_board_dao, job_dao
from app.db import get_engine
from app.models import Job
from app.scrapers import get_registered_sources
from app.scrapers.base import JobSource, RawJob
from app.services import scraper_service


class _Fake(JobSource):
    name = "github"
    label = "GitHub"

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        return [
            RawJob(source="github", external_id=f"r#{i}", url=f"https://x.test/{i}", title=f"Dev {i}", company="E", description="x")
            for i in range(3)
        ]


@pytest.fixture()
def fake_registry(monkeypatch):
    monkeypatch.setattr(scraper_service, "get_enabled_sources", lambda names=None: [_Fake()])


def test_page_lists_sources_and_boards(client):
    resp = client.get("/sources")
    assert resp.status_code == 200
    assert "Fontes" in resp.text and 'href="/sources"' in resp.text
    for src in get_registered_sources():
        assert src.label in resp.text
    assert "btgpactual" in resp.text
    assert "pode levar ~1 min" in resp.text


def test_test_button_runs_one_source(client, fake_registry):
    resp = client.post("/sources/github/test")
    assert resp.status_code == 200
    assert ">3<" in resp.text.replace(" ", "")
    with Session(get_engine()) as s:
        assert scraper_service.describe_last_collection(s) == "Nenhuma coleta ainda"


def test_test_button_while_collection_runs(client, fake_registry):
    scraper_service._collection_lock.acquire()
    try:
        resp = client.post("/sources/github/test")
    finally:
        scraper_service._collection_lock.release()
    assert resp.status_code == 200
    assert "Coleta em andamento, tente depois" in resp.text


def test_unknown_source_404(client):
    assert client.post("/sources/nope/test").status_code == 404


def test_toggle_and_delete(client):
    with Session(get_engine()) as s:
        default = company_board_dao.list_boards(s, "greenhouse")[0]
        user = company_board_dao.add_board(s, "lever", "acme")
        default_id, user_id = default.id, user.id
    resp = client.post(f"/sources/boards/{default_id}/toggle")
    assert resp.status_code == 200 and "Ligar" in resp.text
    with Session(get_engine()) as s:
        assert company_board_dao.get_board(s, default_id).enabled is False
    resp = client.post(f"/sources/boards/{default_id}/delete")
    assert resp.status_code == 400 and "Empresas padrão só podem ser desligadas" in resp.text
    resp = client.post(f"/sources/boards/{user_id}/delete")
    assert resp.status_code == 200
    with Session(get_engine()) as s:
        assert company_board_dao.get_board(s, user_id) is None


def test_count_open_by_source(db_session):
    db_session.add_all([
        Job(source="gupy", external_id="1", url="https://x/1", title="a", company="e", content_hash="1"),
        Job(source="gupy", external_id="2", url="https://x/2", title="b", company="e", content_hash="2", status="provavelmente_encerrada"),
    ])
    db_session.commit()
    assert job_dao.count_open_by_source(db_session) == {"gupy": 1}
