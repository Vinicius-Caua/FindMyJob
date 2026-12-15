"""Phase 8 tests: Workable and Recruitee public APIs."""

import json
from datetime import datetime
from pathlib import Path

import httpx

from app.config import ATS_NAMES
from app.scrapers import get_board_source_classes, get_registered_sources
from app.scrapers.base import normalize_raw_job
from app.scrapers.recruitee import RecruiteeSource
from app.scrapers.workable import WorkableSource

FIX = Path(__file__).parent / "fixtures"


def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_workable_parse():
    jobs, total = WorkableSource().parse_board("acme", _load("workable_account.json"))
    assert total == 3
    assert [j.external_id for j in jobs] == ["acme:AB12", "acme:CD34"]
    br = normalize_raw_job(jobs[0])
    assert br.region == "brasil" and br.company == "Empresa Exemplo"
    assert jobs[1].work_mode == "remoto"
    assert jobs[0].published_at == datetime(2026, 12, 10)


def test_recruitee_parse():
    jobs, total = RecruiteeSource().parse_board("acme", _load("recruitee_offers.json"))
    assert total == 3
    assert [j.external_id for j in jobs] == ["acme:101", "acme:102"]
    assert jobs[0].region == "brasil" and jobs[0].work_mode == "hibrido"
    assert jobs[1].work_mode == "remoto"
    assert "Excel" in jobs[0].description
    assert jobs[0].published_at == datetime(2026, 12, 10, 13, 24, 56)


def test_fetch_urls():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if "workable" in request.url.host:
            return httpx.Response(200, json=_load("workable_account.json"))
        return httpx.Response(200, json=_load("recruitee_offers.json"))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    WorkableSource(boards=["acme"]).fetch([], client=client)
    RecruiteeSource(boards=["acme"]).fetch([], client=client)
    assert seen == [
        "https://apply.workable.com/api/v1/widget/accounts/acme?details=true",
        "https://acme.recruitee.com/api/offers/",
    ]


def test_registry():
    assert set(get_board_source_classes()) == set(ATS_NAMES)
    names = {s.name for s in get_registered_sources()}
    assert {"workable", "recruitee"} <= names
