"""
app/api/__init__.py — FastAPI factory with dashboard static serving.
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.config import get_settings
from app.database import check_db_connection, init_db
from app.scheduler.task_scheduler import start_scheduler, stop_scheduler
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()

# Locate frontend directory relative to this file
_HERE = Path(__file__).resolve().parent
_FRONTEND = _HERE.parents[2] / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting NSE Automation API…")
    from app.database import verify_schema
    init_db()
    if verify_schema():
        logger.info("Database schema verification: PASSED")
    else:
        logger.warning("Database schema verification: MISSING TABLES OR COLUMNS")

    if not check_db_connection():
        logger.error("Cannot connect to MySQL – check DB_* env vars")
    else:
        logger.info("Database connection OK")

    start_scheduler()
    yield
    stop_scheduler()
    logger.info("NSE Automation API shutdown complete")


def create_app() -> FastAPI:
    app = FastAPI(
        title="NSE News Automation API",
        description="Real-time NSE PDF scraping and AI news generation engine",
        version="2.0.0",
        docs_url="/api/docs" if settings.debug else None,
        redoc_url="/api/redoc" if settings.debug else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── API routes ──────────────────────────────────────────
    app.include_router(router)

    # ── Serve dashboard static files ────────────────────────
    static_dir = _FRONTEND / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # ── Serve dashboard HTML ─────────────────────────────────
    dashboard_html = _FRONTEND / "templates" / "dashboard.html"

    @app.get("/", include_in_schema=False)
    @app.get("/dashboard", include_in_schema=False)
    async def serve_dashboard():
        if dashboard_html.exists():
            return FileResponse(str(dashboard_html))
        return {"message": "Dashboard not found. Check frontend directory."}

    return app
