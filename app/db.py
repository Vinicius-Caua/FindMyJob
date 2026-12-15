"""SQLite WAL engine, session management, and FTS5 initialization."""

from pathlib import Path
from typing import Generator

from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

_engine: Engine | None = None


def _ensure_sqlite_dir(database_url: str) -> None:
    if database_url.startswith("sqlite:///"):
        raw_path = database_url.replace("sqlite:///", "", 1)
        if raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def create_sqlite_engine(database_url: str | None = None) -> Engine:
    """Create a SQLite engine configured with WAL mode, foreign keys, and busy timeout."""
    settings = get_settings()
    url = database_url or settings.database_url
    _ensure_sqlite_dir(url)
    engine = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.close()

    return engine


def get_engine() -> Engine:
    """Return singleton database engine."""
    global _engine
    if _engine is None:
        _engine = create_sqlite_engine()
    return _engine


def set_engine(engine: Engine) -> None:
    """Override singleton engine (used in tests)."""
    global _engine
    _engine = engine


def init_db(engine: Engine | None = None) -> None:
    """Create tables, FTS5 virtual table, and synchronization triggers."""
    target = engine or get_engine()
    settings = get_settings()
    settings.data_path.mkdir(parents=True, exist_ok=True)
    settings.uploads_path.mkdir(parents=True, exist_ok=True)
    settings.generated_cvs_path.mkdir(parents=True, exist_ok=True)

    # Ensure all models are imported before create_all
    from app import models  # noqa: F401

    SQLModel.metadata.create_all(target)

    reclassify_needed = False
    with target.begin() as conn:
        # Idempotent schema migrations for existing SQLite databases
        job_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(job);")).all()
        }
        if "is_favorite" not in job_cols:
            conn.execute(text("ALTER TABLE job ADD COLUMN is_favorite BOOLEAN NOT NULL DEFAULT 0;"))
        if "seniority_hint" not in job_cols:
            conn.execute(text("ALTER TABLE job ADD COLUMN seniority_hint TEXT NOT NULL DEFAULT '';"))
            reclassify_needed = True
        if "favorited_at" not in job_cols:
            conn.execute(text("ALTER TABLE job ADD COLUMN favorited_at DATETIME;"))

        run_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(scrape_run);")).all()}
        if "source_details_json" not in run_cols:
            conn.execute(text("ALTER TABLE scrape_run ADD COLUMN source_details_json TEXT NOT NULL DEFAULT '{}';"))

        profile_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(profile);")).all()
        }
        for col in ("seniority_min", "seniority_max"):
            if col not in profile_cols:
                conn.execute(text(f"ALTER TABLE profile ADD COLUMN {col} TEXT NOT NULL DEFAULT '';"))
        for col in ("jobs_last_visit_at", "jobs_previous_visit_at"):
            if col not in profile_cols:
                conn.execute(text(f"ALTER TABLE profile ADD COLUMN {col} DATETIME;"))
        for col in ("career_context", "career_brief_json", "career_brief_hash"):
            if col not in profile_cols:
                conn.execute(text(f"ALTER TABLE profile ADD COLUMN {col} TEXT NOT NULL DEFAULT '';"))
        # Backfill da faixa a partir da senioridade legada (mesma regra de get_seniority_range)
        conn.execute(
            text(
                """
                UPDATE profile SET
                    seniority_min = seniority,
                    seniority_max = CASE WHEN seniority = 'transicao_de_carreira'
                                         THEN 'junior' ELSE seniority END
                WHERE seniority_min = '' AND seniority_max = '';
                """
            )
        )

        # Fontes removidas por robots.txt (fase 8): vagas abertas não podem mais ser confirmadas
        conn.execute(
            text(
                """
                UPDATE job SET status = 'provavelmente_encerrada'
                WHERE source IN ('smartrecruiters', 'remotive') AND status = 'aberta'
                  AND is_favorite = 0 AND id NOT IN (SELECT job_id FROM application);
                """
            )
        )

        conn.execute(
            text(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS job_fts USING fts5(
                    title,
                    company,
                    description,
                    content='job',
                    content_rowid='id',
                    tokenize='unicode61 remove_diacritics 2'
                );
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS job_ai AFTER INSERT ON job BEGIN
                    INSERT INTO job_fts(rowid, title, company, description)
                    VALUES (new.id, new.title, new.company, new.description);
                END;
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS job_ad AFTER DELETE ON job BEGIN
                    INSERT INTO job_fts(job_fts, rowid, title, company, description)
                    VALUES ('delete', old.id, old.title, old.company, old.description);
                END;
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS job_au AFTER UPDATE ON job BEGIN
                    INSERT INTO job_fts(job_fts, rowid, title, company, description)
                    VALUES ('delete', old.id, old.title, old.company, old.description);
                    INSERT INTO job_fts(rowid, title, company, description)
                    VALUES (new.id, new.title, new.company, new.description);
                END;
                """
            )
        )

    from app.config import DEFAULT_COMPANY_BOARDS
    from app.daos import company_board_dao

    with Session(target) as session:
        company_board_dao.seed_defaults(session, DEFAULT_COMPANY_BOARDS)

    if reclassify_needed:
        # Imports locais para evitar import circular; roda só quando a coluna acabou de nascer.
        from app.services.scraper_service import reclassify_all_seniority
        from app.services.scoring_service import rescore_all_jobs

        with Session(target) as session:
            reclassify_all_seniority(session)
            rescore_all_jobs(session)


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLModel Session."""
    with Session(get_engine()) as session:
        yield session
