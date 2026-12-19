"""SQLAlchemy engine and short-lived session helpers for PostgreSQL."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base shared by all GhostShip ORM models."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def create_database_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=20,
        max_overflow=30,
        future=True,
    )


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_database_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _session_factory


def reset_database_connections_for_tests(database_url: str) -> None:
    """Rebind global engine/session factory (used by integration test fixtures)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = create_database_engine(database_url)
    _session_factory = sessionmaker(
        bind=_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_db_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding one short-lived DB session per request."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database_readiness(session: Session) -> bool:
    result = session.execute(text("SELECT 1")).scalar_one_or_none()
    return result == 1

