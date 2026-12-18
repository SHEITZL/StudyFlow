from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app import models  # noqa: F401  (registriert alle Tabellen)
from app.api import assay_set_changes, delivery_import, feedback, masterdata, open_assignments, orders, result_import, stock as stock_api, studies, templates, users
from app.config import Settings, get_settings
from app.db import make_engine, make_session_factory
from app.migrate import upgrade
from app.models.user import Role, User, normalize_username


def ensure_initial_admins(session_factory, names: list[str]) -> None:
    with session_factory() as db:
        for name in names:
            username = normalize_username(name)
            if not db.scalar(select(User).where(User.username == username)):
                db.add(User(username=username, role=Role.ADMIN.value, created_by="system"))
        db.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    if settings.auth_mode == "prod" and not settings.auth_shared_secret:
        raise RuntimeError("AUTH_SHARED_SECRET ist im Produktivmodus erforderlich")

    engine = make_engine(settings.resolved_database_url)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        upgrade(settings.resolved_database_url)
        ensure_initial_admins(session_factory, settings.initial_admin_list)
        yield
        engine.dispose()

    app = FastAPI(title="StudyFlow", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory

    app.include_router(users.router)
    app.include_router(masterdata.router)
    app.include_router(assay_set_changes.router)
    app.include_router(assay_set_changes.study_router)
    app.include_router(templates.router)
    app.include_router(studies.router)
    app.include_router(orders.router)
    app.include_router(stock_api.deliveries)
    app.include_router(stock_api.stock_router)
    app.include_router(delivery_import.router)
    app.include_router(result_import.router)
    app.include_router(open_assignments.router)
    app.include_router(feedback.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    _mount_frontend(app, settings.frontend_dist)
    return app


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if not index.is_file():
        return
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)
