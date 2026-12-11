"""Database engine, SQLAlchemy base and request-scoped sessions for ИШЕНИМ."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import settings


def _build_engine(database_url: str) -> Engine:
    """Create a production-safe engine with SQLite-friendly test support."""
    url = make_url(database_url)
    connect_args: dict[str, object] = {}
    engine_options: dict[str, object] = {"pool_pre_ping": True}

    if url.get_backend_name() == "sqlite":
        connect_args["check_same_thread"] = False
        # Keep an in-memory SQLite database alive across sessions/connections.
        if url.database in (None, "", ":memory:"):
            engine_options["poolclass"] = StaticPool
        else:
            engine_options["pool_timeout"] = 30

    elif url.get_backend_name() == "postgresql":
        # Keep stale cloud connections from lingering in a long-running service.
        engine_options.update(
            pool_size=5,
            max_overflow=10,
            pool_timeout=30,
            pool_recycle=1800,
        )
        connect_args["connect_timeout"] = 10
        connect_args["options"] = "-c timezone=UTC"

    engine = create_engine(
        url,
        connect_args=connect_args,
        **engine_options,
    )

    if url.get_backend_name() == "sqlite":
        @event.listens_for(engine, "connect")
        def _configure_sqlite(dbapi_connection, _connection_record) -> None:
            """Enable relational constraints and reasonable lock waiting."""
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
            finally:
                cursor.close()

    return engine


# Public names retained because main.py and other modules import these symbols.
engine: Engine = _build_engine(settings.database_url)


class Base(DeclarativeBase):
    """Declarative base shared by all SQLAlchemy models."""


SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Yield one database session per API request and always close it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transaction scope for scripts and background tasks.

    Commits when the block succeeds and rolls back automatically on error.
    The session is always closed before returning.
    """
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    """Create missing tables for the models currently registered in Base.

    create_all is intentionally non-destructive: it does not drop existing
    tables or rewrite their columns. Use an explicit migration for schema
    changes in a database that already contains production records.
    """
    # Import models here so every model is registered before create_all runs.
    from . import models as _models  # noqa: F401

    Base.metadata.create_all(bind=engine)


def check_db_connection() -> bool:
    """Return True when the configured database accepts a simple query."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def dispose_engine() -> None:
    """Close pooled connections (useful for controlled shutdown/tests)."""
    engine.dispose()
