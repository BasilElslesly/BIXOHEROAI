import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from shared.database import (
    DatabaseConfigError,
    check_connection,
    create_db_engine,
    create_session_factory,
    database_url_from_env,
    session_dependency,
)

PASSWORD = "p@ss:w/rd#1"
FULL_ENV = {
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
    "DB_USER": "basil",
    "DB_PASSWORD": PASSWORD,
    "DB_NAME": "basil_ai",
}


def test_url_is_built_from_parts() -> None:
    url = database_url_from_env(FULL_ENV)
    assert url.drivername == "postgresql"
    assert (url.host, url.port, url.username, url.database) == (
        "localhost",
        5432,
        "basil",
        "basil_ai",
    )
    assert url.password == PASSWORD


def test_special_characters_survive_a_round_trip() -> None:
    rendered = database_url_from_env(FULL_ENV).render_as_string(hide_password=False)
    assert make_url(rendered).password == PASSWORD


def test_database_url_takes_precedence() -> None:
    env = {**FULL_ENV, "DATABASE_URL": "postgresql://u:pw@db:5433/other"}
    url = database_url_from_env(env)
    assert (url.host, url.port, url.database) == ("db", 5433, "other")


def test_missing_settings_are_listed_without_leaking_values() -> None:
    with pytest.raises(DatabaseConfigError) as info:
        database_url_from_env({"DB_HOST": "localhost", "DB_PASSWORD": "topsecret"})
    message = str(info.value)
    assert "DB_PORT" in message and "DB_USER" in message and "DB_NAME" in message
    assert "topsecret" not in message


def test_invalid_port_is_rejected() -> None:
    with pytest.raises(DatabaseConfigError, match="DB_PORT"):
        database_url_from_env({**FULL_ENV, "DB_PORT": "abc"})


def test_invalid_database_url_is_rejected() -> None:
    with pytest.raises(DatabaseConfigError, match="DATABASE_URL"):
        database_url_from_env({"DATABASE_URL": "not a url"})


def test_engine_uses_pre_ping_by_default() -> None:
    engine = create_db_engine("sqlite://")
    assert engine.pool._pre_ping is True


def test_check_connection_reports_success_and_failure() -> None:
    assert check_connection(create_db_engine("sqlite://")) is True
    assert check_connection(create_db_engine("sqlite:////nonexistent-dir/x.db")) is False


def test_session_dependency_yields_then_closes() -> None:
    factory = create_session_factory(create_db_engine("sqlite://"))
    get_db = session_dependency(factory)

    generator = get_db()
    session = next(generator)
    assert session.execute(text("SELECT 1")).scalar() == 1
    assert session.in_transaction()

    with pytest.raises(StopIteration):
        next(generator)
    assert not session.in_transaction()
