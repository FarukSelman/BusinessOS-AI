"""
Shared PostgreSQL fixtures for integration tests.

The database is taken from TEST_DATABASE_URL, or defaults to
"<POSTGRES_DB>_test" on the server configured in .env. When no database is
reachable, tests using these fixtures are skipped, so the mocked unit test
suite keeps working without Docker.
"""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.shared.security.jwt import create_access_token

API = "/api/v1"


def test_database_url() -> str:
    if os.getenv("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    return (
        f"postgresql+psycopg2://{settings.POSTGRES_USER}:{settings.POSTGRES_PASSWORD}"
        f"@{settings.POSTGRES_SERVER}:{settings.POSTGRES_PORT}/{settings.POSTGRES_DB}_test"
    )


test_database_url.__test__ = False  # not a test function


TEST_DB_BUSY = "Başka bir test koşusu aynı test veritabanını kullanıyor"


def advisory_lock_key(database: str) -> int:
    """A stable signed 64-bit key for pg_try_advisory_lock, derived from the test database name."""
    import hashlib

    return int.from_bytes(hashlib.sha256(f"businessos-tests:{database}".encode()).digest()[:8], "big", signed=True)


def acquire_test_db_lock(url: str | None = None):
    """
    Takes the session-level advisory lock that guards the shared test database.

    Every test module drops and recreates all tables, so two pytest runs on the
    same database break each other ("relation ... does not exist"). Returns
    ("locked", connection) - keep the connection open for the whole run -,
    ("busy", None) when another run holds the lock, or ("unreachable", None)
    when there is no PostgreSQL (the database tests then skip themselves).
    Never waits.
    """
    from sqlalchemy.pool import NullPool

    url = make_url(url or test_database_url())
    try:
        eng = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT",
                            connect_args={"connect_timeout": 3}, poolclass=NullPool)
        conn = eng.connect()
    except Exception:
        return "unreachable", None
    got = conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": advisory_lock_key(url.database)})
    if not got:
        conn.close()
        eng.dispose()
        return "busy", None
    return "locked", conn


def release_test_db_lock(conn) -> None:
    if conn is None:
        return
    try:
        conn.close()  # a session-level advisory lock ends with its connection
    finally:
        conn.engine.dispose()


def make_engine():
    """Creates (if needed) and resets the test database. Skips the module when unreachable."""
    url = make_url(test_database_url())
    try:
        admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 3})
        with admin.connect() as conn:
            exists = conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database})
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{url.database}"'))
        admin.dispose()
        eng = create_engine(url, connect_args={"connect_timeout": 3})
        with eng.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    except Exception as exc:  # no PostgreSQL available
        pytest.skip(f"PostgreSQL test database not reachable: {exc.__class__.__name__}")
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    return eng


def make_client(engine):
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def release_client():
    app.dependency_overrides.pop(get_db, None)


def auth(user) -> dict:
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
