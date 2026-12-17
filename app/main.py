from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import (
    auth,
    connections,
    health,
    jobs_api,
    migration_api,
    orders_api,
    products_api,
    settings_api,
    sync_api,
    webhooks,
)
from app.core.db import SessionLocal, init_db
from app.core.instance_config import ensure_defaults
from app.core.settings import get_settings
from app.web import routes as ops_routes


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    Path(settings.image_root).mkdir(parents=True, exist_ok=True)
    Path("data").mkdir(parents=True, exist_ok=True)
    init_db()
    with SessionLocal() as db:
        ensure_defaults(db)
        db.commit()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Tally–WooCommerce Integration Platform",
        description=(
            f"Isolated deployment for **{settings.business_name}** "
            f"(`{settings.instance_id}`). One process, one database, one Tally company."
        ),
        version=__version__,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    static_dir = Path(__file__).parent / "web" / "static"
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(health.router)
    app.include_router(auth.router, prefix="/api")
    app.include_router(connections.router, prefix="/api")
    app.include_router(settings_api.router, prefix="/api")
    app.include_router(sync_api.router, prefix="/api")
    app.include_router(orders_api.router, prefix="/api")
    app.include_router(migration_api.router, prefix="/api")
    app.include_router(products_api.router, prefix="/api")
    app.include_router(jobs_api.router, prefix="/api")
    app.include_router(webhooks.router, prefix="/api")
    app.include_router(ops_routes.router)

    @app.get("/")
    def root():
        return RedirectResponse(url="/ops/", status_code=302)

    return app


app = create_app()
