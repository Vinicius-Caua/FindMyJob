"""DAO for company boards (company_board) read by the ATS sources."""

from datetime import datetime
from typing import TYPE_CHECKING, Dict, List, Optional

from sqlmodel import Session, select

from app.models import CompanyBoard

if TYPE_CHECKING:
    from app.scrapers.base import BoardResult


def seed_defaults(session: Session, defaults: Dict[str, List[str]]) -> int:
    """Insert default boards that do not exist yet; never touch existing rows."""
    existing = {(b.ats, b.slug) for b in session.exec(select(CompanyBoard)).all()}
    added = 0
    for ats, slugs in defaults.items():
        for slug in slugs:
            if (ats, slug) not in existing:
                session.add(CompanyBoard(ats=ats, slug=slug, origin="padrao"))
                existing.add((ats, slug))
                added += 1
    if added:
        session.commit()
    return added


def list_boards(session: Session, ats: Optional[str] = None) -> List[CompanyBoard]:
    stmt = select(CompanyBoard)
    if ats:
        stmt = stmt.where(CompanyBoard.ats == ats)
    return list(session.exec(stmt.order_by(CompanyBoard.ats, CompanyBoard.slug)).all())


def list_enabled_slugs(session: Session, ats: str) -> List[str]:
    return [b.slug for b in list_boards(session, ats) if b.enabled]


def get_board(session: Session, board_id: int) -> Optional[CompanyBoard]:
    return session.get(CompanyBoard, board_id)


def add_board(session: Session, ats: str, slug: str, origin: str = "usuario") -> CompanyBoard:
    found = session.exec(select(CompanyBoard).where(CompanyBoard.ats == ats, CompanyBoard.slug == slug)).first()
    if found:
        return found
    board = CompanyBoard(ats=ats, slug=slug, origin=origin)
    session.add(board)
    session.commit()
    session.refresh(board)
    return board


def set_enabled(session: Session, board_id: int, enabled: bool) -> Optional[CompanyBoard]:
    board = session.get(CompanyBoard, board_id)
    if board is None:
        return None
    board.enabled = enabled
    session.add(board)
    session.commit()
    session.refresh(board)
    return board


def delete_board(session: Session, board_id: int) -> bool:
    """Delete a user-added board; default boards can only be disabled."""
    board = session.get(CompanyBoard, board_id)
    if board is None or board.origin != "usuario":
        return False
    session.delete(board)
    session.commit()
    return True


def record_results(session: Session, ats: str, results: Dict[str, "BoardResult"], now: datetime) -> None:
    rows = {b.slug: b for b in list_boards(session, ats)}
    for slug, res in results.items():
        board = rows.get(slug)
        if board is None:
            continue
        board.last_status = res.status
        board.last_error = res.error
        board.last_total = res.total
        board.last_kept = res.kept
        board.last_checked_at = now
        session.add(board)
    session.commit()
