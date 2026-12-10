"""SQLAlchemy engine and transactional session helpers for MySQL 8."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def create_mysql_engine(
    settings: Settings | None = None,
    *,
    use_migrator: bool = False,
    database_name: str | None = None,
) -> Engine:
    """Create a SQLAlchemy engine targeting MySQL 8 via PyMySQL."""
    cfg = settings or get_settings()
    url = cfg.build_mysql_url(use_migrator=use_migrator, database_name=database_name)
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_recycle=1800,
        echo=False,
        future=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Build a session factory with explicit commit control."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a database session and close it cleanly."""
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
