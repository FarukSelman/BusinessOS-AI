"""
Shared pytest configuration.

API tests run against a real PostgreSQL test database through
tests/pg_support.py (make_engine, make_client, auth) and are skipped when it
is unreachable. There is deliberately no mocked-database client here: the
old MagicMock session let routes run the real services against a fake
database, so tests passed or failed for reasons unrelated to the code.
"""


import pytest


def pytest_sessionstart(session):
    """One test run per test database: take the advisory lock or stop at once (never wait)."""
    from tests.pg_support import TEST_DB_BUSY, acquire_test_db_lock

    state, conn = acquire_test_db_lock()
    if state == "busy":
        pytest.exit(f"{TEST_DB_BUSY}; bu koşu durduruldu. Diğer koşu bitince tekrar deneyin.", returncode=3)
    session.config._test_db_lock = conn


def pytest_sessionfinish(session, exitstatus):
    from tests.pg_support import release_test_db_lock

    release_test_db_lock(getattr(session.config, "_test_db_lock", None))
