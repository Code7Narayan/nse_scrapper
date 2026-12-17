"""
run.py — entry point for NSE News Automation v2.
Usage:
    python run.py                  # Full app (API + scheduler + dashboard)
    python run.py --pipeline-only  # One-shot pipeline run (cron mode)
    python run.py --init-db        # Init DB and exit
    python run.py --migrate        # Run upgrade migration SQL
"""

import argparse
import sys
import signal
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

import uvicorn

from app.api import create_app
from app.config import get_settings
from app.database import check_db_connection, init_db
from app.scheduler.task_scheduler import run_pipeline
from app.utils import get_logger

logger = get_logger("run")
settings = get_settings()


def main() -> None:
    parser = argparse.ArgumentParser(description="NSE News Automation v2")
    parser.add_argument("--pipeline-only", action="store_true")
    parser.add_argument("--init-db",       action="store_true")
    parser.add_argument("--migrate",       action="store_true",
                        help="Apply upgrade_migration.sql")
    args = parser.parse_args()

    if args.init_db:
        logger.info("Initialising database tables…")
        if not check_db_connection():
            logger.error("Cannot connect to database")
            sys.exit(1)
        init_db()
        logger.info("Database tables ready")
        sys.exit(0)

    if args.migrate:
        _run_migration()
        sys.exit(0)

    if args.pipeline_only:
        logger.info("Running pipeline in one-shot mode")
        if not check_db_connection():
            logger.error("Cannot connect to database")
            sys.exit(1)
        init_db()
        result = run_pipeline()
        logger.info(f"Pipeline result: {result}")
        sys.exit(0)

    app = create_app()
    logger.info(
        f"Starting NSEFlow v2 on {settings.app_host}:{settings.app_port} "
        f"(env={settings.app_env})"
    )
    
    # UPGRADE: Graceful shutdown handler
    def shutdown_handler(signum, frame):
        logger.info(f"Received signal {signum}, shutting down gracefully...")
        from app.scheduler.task_scheduler import stop_scheduler
        stop_scheduler()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown_handler)
    signal.signal(signal.SIGTERM, shutdown_handler)

    # UPGRADE: Disk usage monitoring
    try:
        total, used, free = shutil.disk_usage("/")
        free_gb = free // (2**30)
        logger.info(f"Disk Space: {free_gb}GB free")
        if free_gb < 2:
            logger.warning("Low disk space! Pipeline may fail during PDF downloads.")
    except Exception: pass

    import os
    app_port = int(os.environ.get("PORT", settings.app_port))
    logger.info(f"Dashboard: http://{settings.app_host}:{app_port}/")
    
    try:
        uvicorn.run(
            app,
            host=settings.app_host,
            port=app_port,
            log_level="debug" if settings.debug else "info",
            access_log=settings.debug,
            workers=1,
        )
    finally:
        from app.scheduler.task_scheduler import stop_scheduler
        stop_scheduler()


def _run_migration() -> None:
    """Apply the upgrade SQL migration."""
    import pymysql
    from app.config import get_settings
    s = get_settings()

    migration_file = Path(__file__).parent.parent / "deployment/scripts/upgrade_migration.sql"
    if not migration_file.exists():
        logger.error(f"Migration file not found: {migration_file}")
        return

    sql = migration_file.read_text()
    try:
        conn = pymysql.connect(
            host=s.db_host, port=s.db_port, user=s.db_user,
            password=s.db_password, database=s.db_name,
        )
        with conn.cursor() as cur:
            for stmt in sql.split(";"):
                stmt = stmt.strip()
                if stmt and not stmt.startswith("--"):
                    try:
                        cur.execute(stmt)
                    except Exception as e:
                        logger.warning(f"Statement warning: {e}")
        conn.commit()
        conn.close()
        logger.info("Migration completed successfully")
    except Exception as exc:
        logger.error(f"Migration failed: {exc}")


if __name__ == "__main__":
    main()
