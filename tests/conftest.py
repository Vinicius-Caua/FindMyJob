"""Shared pytest fixtures using isolated temporary SQLite databases."""

import os
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import get_settings
from app.db import create_sqlite_engine, init_db, set_engine


@pytest.fixture(autouse=True)
def _allow_all_robots() -> Generator[None, None, None]:
    """Tests never fetch real robots.txt: default guard allows everything (4xx)."""
    from app.scrapers.robots import RobotsGuard, set_robots_guard

    set_robots_guard(RobotsGuard(fetch=lambda client, url: (404, "")))
    yield
    set_robots_guard(None)


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    """Configure isolated temp data dir and SQLite DB for every test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "30")
    get_settings.cache_clear()

    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    set_engine(engine)
    init_db(engine)
    yield tmp_path
    engine.dispose()
    set_engine(None)  # type: ignore[arg-type]
    get_settings.cache_clear()


@pytest.fixture()
def db_session(isolated_env: Path) -> Generator[Session, None, None]:
    """Provide a clean SQLModel Session connected to the isolated DB."""
    from app.db import get_engine

    with Session(get_engine()) as session:
        yield session


@pytest.fixture()
def client(isolated_env: Path) -> Generator[TestClient, None, None]:
    """Provide FastAPI TestClient wired to isolated DB."""
    from app.main import create_app

    app = create_app()
    with TestClient(app) as tc:
        yield tc
