"""
app/database/engine.py  — unchanged from original, preserved exactly.
"""

from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class Base(DeclarativeBase):
    pass


def _create_engine():
    engine = create_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle=settings.db_pool_recycle,
        pool_pre_ping=True,
        echo=settings.debug,
    )

    @event.listens_for(engine, "connect")
    def set_charset(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci")
        cursor.close()

    return engine


engine = _create_engine()

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    session: Session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception as exc:
        session.rollback()
        
        # Classification for OperationalError (often schema issues)
        from sqlalchemy.exc import OperationalError
        if isinstance(exc, OperationalError):
            logger.error(f"DATABASE OPERATIONAL ERROR (Check Schema/Permissions): {exc}")
        else:
            logger.error(f"Database session error – rolling back: {exc}")
        raise
    finally:
        session.close()


def get_db() -> Generator[Session, None, None]:
    with get_db_session() as session:
        yield session


def check_db_connection() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.error(f"DB health-check failed: {exc}")
        return False
