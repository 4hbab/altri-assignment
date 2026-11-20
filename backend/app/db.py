"""Database engine and sessions (SQLAlchemy 2, psycopg 3, synchronous).

Route handlers are plain `def` functions, so FastAPI runs them in its threadpool; each request gets its own
Session from the app's factory and commits explicitly. Broadcasts happen only after that commit.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings

SessionFactory = sessionmaker[Session]


def make_engine(settings: Settings) -> Engine:
    """Lazy: no connection is opened until the first query."""
    return create_engine(
        settings.sqlalchemy_database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        connect_args={"options": "-c timezone=UTC"},
    )


def make_session_factory(engine: Engine) -> SessionFactory:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency: a Session bound to this app's engine, rolled back if the handler did not commit."""
    factory: SessionFactory = request.app.state.session_factory
    with factory() as session:
        yield session
