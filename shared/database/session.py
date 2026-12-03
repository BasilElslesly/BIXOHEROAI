"""Session factory and FastAPI dependency."""

from __future__ import annotations

from collections.abc import Callable, Iterator

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False)


def session_dependency(factory: sessionmaker[Session]) -> Callable[[], Iterator[Session]]:
    """Build a ``get_db`` dependency that always closes its session."""

    def get_db() -> Iterator[Session]:
        db = factory()
        try:
            yield db
        finally:
            db.close()

    return get_db
