"""Engine creation and connection checks.

Settings come from the environment. ``DATABASE_URL`` wins when set; otherwise
the URL is built from ``DB_HOST``, ``DB_PORT``, ``DB_USER``, ``DB_PASSWORD``
and ``DB_NAME``. Both styles used by the existing services keep working.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

ENV_URL = "DATABASE_URL"
ENV_PARTS = ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME")


class DatabaseConfigError(RuntimeError):
    """The database settings are missing or invalid. Messages never include values."""


def database_url_from_env(env: Mapping[str, str] | None = None) -> URL:
    values = os.environ if env is None else env

    raw_url = values.get(ENV_URL)
    if raw_url:
        try:
            return make_url(raw_url)
        except ArgumentError as exc:
            raise DatabaseConfigError(f"{ENV_URL} is not a valid database URL") from exc

    missing = [name for name in ENV_PARTS if not values.get(name)]
    if missing:
        raise DatabaseConfigError(
            f"Missing database settings: set {ENV_URL} or " + ", ".join(missing)
        )

    try:
        port = int(values["DB_PORT"])
    except ValueError as exc:
        raise DatabaseConfigError("DB_PORT must be an integer") from exc

    # URL.create escapes special characters in the password (@, :, /, #).
    return URL.create(
        drivername="postgresql",
        username=values["DB_USER"],
        password=values["DB_PASSWORD"],
        host=values["DB_HOST"],
        port=port,
        database=values["DB_NAME"],
    )


def create_db_engine(url: URL | str, **engine_options: Any) -> Engine:
    """Create an engine that checks connections before use (long-lived services)."""
    engine_options.setdefault("pool_pre_ping", True)
    return create_engine(url, **engine_options)


def check_connection(engine: Engine) -> bool:
    """Return True when the database answers ``SELECT 1``."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return False
    return True
