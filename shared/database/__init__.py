"""Database helpers shared by BIXOHEROAI services.

Only connection and session helpers live here. Each service owns its models,
``Base`` and schema (ADR-006, ADR-009).
"""

from shared.database.connection import (
    DatabaseConfigError,
    check_connection,
    create_db_engine,
    database_url_from_env,
)
from shared.database.session import create_session_factory, session_dependency

__all__ = [
    "DatabaseConfigError",
    "check_connection",
    "create_db_engine",
    "create_session_factory",
    "database_url_from_env",
    "session_dependency",
]
