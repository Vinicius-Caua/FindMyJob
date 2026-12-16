"""Phase 8 tests: probing a company name on the five recruiting systems."""

import httpx
import pytest
from sqlmodel import Session, select

from app.daos import company_board_dao
from app.db import get_engine
from app.models import CompanyBoard, Job
from app.scrapers.robots import RobotsGuard, set_robots_guard
from app.services.company_probe_service import probe_company, slug_candidates


@pytest.mark.parametrize(
    "name,expected",
    [
        ("BTG Pactual", ["btgpactual", "btg-pactual"]),
        ("Nubank", ["nubank"]),
        ("  Itaú Unibanco ", ["itauunibanco", "itau-unibanco"]),
        ("C&A Modas", ["camodas", "c-a-modas"]),
        ("   ", []),
        ("!!!", []),
    ],
)
def test_slug_candidates(name, expected):
    assert slug_candidates(name) == expected


GH = {"jobs": [
    {"id": 1, "title": "Dev Python", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1", "location": {"name": "São Paulo"}},
    {"id": 2, "title": "Dev Go", "absolute_url": "https://boards.greenhouse.io/acme/jobs/2", "location": {"name": "Berlin"}},
]}


def _client():
    def handler(request):
        host = request.url.host
        if "greenhouse" in host:
            return httpx.Response(200, json=GH)
        if "lever" in host:
            return httpx.Response(404, json={})
        if "ashby" in host:
            return httpx.Response(429, json={})
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handler))


def _guard():
    def fetch(client, url):
        if "recruitee" in url:
            return 200, "User-agent: *\nDisallow: /"
        return 404, ""
    set_robots_guard(RobotsGuard(fetch=fetch))


def test_probe_statuses_and_pacing(db_session):
    _guard()
    sleeps = []
    results = probe_company(db_session, "Acme", client=_client(), sleep=sleeps.append)
    by_ats = {r.ats: r for r in results}
    assert [r.status for r in results] == ["encontrada", "nao_encontrada", "limitado", "nao_encontrada", "robots"]
    gh = by_ats["greenhouse"]
    assert (gh.total, gh.kept, gh.sample_titles, gh.already_registered) == (2, 1, ["Dev Python"], False)
    assert sleeps == [1.0, 1.0, 1.0, 1.0]
    assert db_session.exec(select(Job)).all() == []


def test_probe_marks_registered(db_session):
    _guard()
    company_board_dao.add_board(db_session, "greenhouse", "acme")
    results = probe_company(db_session, "Acme", client=_client(), sleep=lambda s: None)
    assert results[0].already_registered is True


def test_add_board_route(client):
    assert client.post("/sources/boards", data={"ats": "greenhouse", "slug": "acme"}).status_code == 200
    resp = client.post("/sources/boards", data={"ats": "greenhouse", "slug": "acme"})
    assert "Adicionada: greenhouse/acme" in resp.text
    with Session(get_engine()) as s:
        rows = s.exec(select(CompanyBoard).where(CompanyBoard.slug == "acme")).all()
        assert len(rows) == 1 and rows[0].origin == "usuario"
    assert client.post("/sources/boards", data={"ats": "foo", "slug": "acme"}).status_code == 400
    assert client.post("/sources/boards", data={"ats": "lever", "slug": "../x"}).status_code == 400


def test_company_test_route_empty_name(client):
    resp = client.post("/sources/company-test", data={"company": ""})
    assert resp.status_code == 200 and "Digite o nome de uma empresa" in resp.text


def test_company_test_route_marks_empty_board(client, monkeypatch):
    from app.services import company_probe_service as cps

    def fake_probe(session, name, client=None, sleep=None):
        return [cps.ProbeResult(ats="greenhouse", slug="acme", status="encontrada", total=0, kept=0)]

    monkeypatch.setattr(cps, "probe_company", fake_probe)
    resp = client.post("/sources/company-test", data={"company": "Acme"})
    assert "0 de 0 vagas" in resp.text and "sem vagas abertas agora" in resp.text
