"""The shared test database is guarded by an advisory lock: a second run stops at once."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from tests.pg_support import (
    TEST_DB_BUSY,
    acquire_test_db_lock,
    advisory_lock_key,
    release_test_db_lock,
    test_database_url,
)

BACKEND = Path(__file__).resolve().parents[1]


def _other_db_url(name: str) -> str:
    return make_url(test_database_url()).set(database=name).render_as_string(hide_password=False)


@pytest.fixture
def session_lock(request):
    conn = getattr(request.config, "_test_db_lock", None)
    if conn is None:
        pytest.skip("PostgreSQL not reachable: this run holds no test database lock")
    return conn


def test_key_is_stable_and_per_database():
    assert advisory_lock_key("x_test") == advisory_lock_key("x_test")
    assert advisory_lock_key("x_test") != advisory_lock_key("y_test")
    assert -2**63 <= advisory_lock_key("x_test") < 2**63


def test_unreachable_server_is_reported_not_raised():
    state, conn = acquire_test_db_lock("postgresql+psycopg2://u:p@127.0.0.1:1/none_test")
    assert (state, conn) == ("unreachable", None)


def test_second_acquire_is_busy_while_this_run_holds_the_lock(session_lock):
    assert acquire_test_db_lock() == ("busy", None)


def test_lock_is_free_again_after_release(session_lock):
    url = _other_db_url("lock_probe_test")
    state, conn = acquire_test_db_lock(url)
    assert state == "locked"
    assert acquire_test_db_lock(url) == ("busy", None)
    release_test_db_lock(conn)
    state, again = acquire_test_db_lock(url)
    assert state == "locked"
    release_test_db_lock(again)


def test_a_concurrent_pytest_run_stops_immediately_with_the_message(session_lock):
    started = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_assistant_model_config.py"],
        cwd=BACKEND, capture_output=True, timeout=120,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
    assert proc.returncode == 3, out
    assert TEST_DB_BUSY in out
    assert time.monotonic() - started < 60  # it does not wait for the lock
