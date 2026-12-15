"""Phase 8 tests: company boards in the database with default seed."""

from datetime import datetime

from sqlmodel import select

from app.config import DEFAULT_GITHUB_REPOS
from app.daos import company_board_dao as dao
from app.db import get_engine, init_db
from app.models import CompanyBoard
from app.scrapers.base import BoardResult


def test_seed_has_new_defaults(db_session):
    gh = dao.list_enabled_slugs(db_session, "greenhouse")
    for slug in ("btgpactual", "clara", "jusbrasil", "incognia", "stone"):
        assert slug in gh
    assert "nubank" in dao.list_enabled_slugs(db_session, "ashby")
    lever = dao.list_enabled_slugs(db_session, "lever")
    assert "swile" in lever and "starkbank" in lever
    assert dao.list_enabled_slugs(db_session, "workable") == []
    assert dao.list_enabled_slugs(db_session, "recruitee") == []


def test_seed_never_reenables_or_duplicates(db_session):
    stone = next(b for b in dao.list_boards(db_session, "greenhouse") if b.slug == "stone")
    dao.set_enabled(db_session, stone.id, False)
    total = len(db_session.exec(select(CompanyBoard)).all())
    init_db(get_engine())
    db_session.expire_all()
    assert len(db_session.exec(select(CompanyBoard)).all()) == total
    assert "stone" not in dao.list_enabled_slugs(db_session, "greenhouse")


def test_delete_only_user_boards_and_add_is_idempotent(db_session):
    default = dao.list_boards(db_session, "greenhouse")[0]
    assert dao.delete_board(db_session, default.id) is False
    assert dao.get_board(db_session, default.id) is not None
    first = dao.add_board(db_session, "workable", "acme")
    again = dao.add_board(db_session, "workable", "acme")
    assert first.id == again.id and first.origin == "usuario"
    assert dao.delete_board(db_session, first.id) is True
    assert dao.get_board(db_session, first.id) is None


def test_record_results_updates_rows(db_session):
    now = datetime(2026, 12, 15, 12, 0, 0)
    dao.record_results(
        db_session,
        "greenhouse",
        {
            "stone": BoardResult(slug="stone", status="ok", total=10, kept=4),
            "ghost": BoardResult(slug="ghost", status="erro", error="404"),
        },
        now,
    )
    row = next(b for b in dao.list_boards(db_session, "greenhouse") if b.slug == "stone")
    assert (row.last_status, row.last_total, row.last_kept, row.last_error, row.last_checked_at) == ("ok", 10, 4, "", now)
    assert all(b.slug != "ghost" for b in dao.list_boards(db_session))


def test_cocoaheads_repo_added():
    assert "CocoaHeadsBrasil/vagas" in DEFAULT_GITHUB_REPOS
