"""Phase 8 tests: the app releases the SQLite engine when it stops."""

from fastapi.testclient import TestClient

from app.db import get_engine
from app.main import create_app


def test_shutdown_disposes_engine(isolated_env, monkeypatch):
    engine = get_engine()
    calls = []
    original = engine.dispose
    monkeypatch.setattr(engine, "dispose", lambda *a, **k: (calls.append(1), original(*a, **k)))
    with TestClient(create_app()):
        assert calls == []
    assert len(calls) >= 1
