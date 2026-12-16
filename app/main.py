"""FastAPI application entrypoint."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.controllers import profile_controller
from app.db import get_engine, init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
    scheduler = None
    if not settings.testing:
        try:
            from app.services import scheduler_service
            scheduler = scheduler_service.start_scheduler()
        except ImportError:
            scheduler = None
    yield
    if scheduler is not None:
        try:
            scheduler.shutdown(wait=False)
        except Exception:
            pass
    try:
        # Close pooled SQLite connections so the WAL is checkpointed and released on stop.
        get_engine().dispose()
    except Exception:
        pass


def create_app() -> FastAPI:
    """Build and configure FastAPI application."""
    app = FastAPI(title="FindMyJob", version="0.1.0", lifespan=lifespan)

    static_dir = Path(__file__).resolve().parent / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(profile_controller.router)

    # Register additional phase controllers when implemented
    for mod_name in [
        "job_controller",
        "cv_controller",
        "application_controller",
        "usage_controller",
        "sources_controller",
    ]:
        try:
            mod = __import__(f"app.controllers.{mod_name}", fromlist=["router"])
            app.include_router(mod.router)
        except ImportError:
            pass

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/")
    def root():
        return RedirectResponse(url="/profile", status_code=302)

    return app


app = create_app()
