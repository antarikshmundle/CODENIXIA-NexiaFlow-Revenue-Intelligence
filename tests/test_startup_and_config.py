"""P1-A: cheap seed check, once-per-file database initialisation, and .env precedence."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import config
from app import database as db
from app.config import Config
from tests.conftest import MAIN_SCRIPT


def _counts() -> list[int]:
    with sqlite3.connect(Config.DB_PATH) as conn:
        return [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("leads", "activity_logs", "handoff_requests")]


@pytest.fixture
def traced_sql(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every SQL statement executed through sqlite3.connect from now on."""
    statements: list[str] = []
    real_connect = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)
    return statements


# --------------------------------------------------------------------------------------------
# seed_demo_data_if_empty
# --------------------------------------------------------------------------------------------

def test_empty_database_is_seeded_exactly_once(isolated_db: Path) -> None:
    assert db.seed_demo_data_if_empty() is True
    assert db.seed_demo_data_if_empty() is False
    assert _counts() == [3, 5, 1]


def test_seeded_database_takes_no_write_lock(isolated_db: Path, traced_sql: list[str]) -> None:
    db.seed_demo_data_if_empty()
    traced_sql.clear()
    assert db.seed_demo_data_if_empty() is False
    assert not any(s.upper().startswith("BEGIN") for s in traced_sql)


def test_seed_check_is_not_blocked_by_another_writer(isolated_db: Path) -> None:
    db.seed_demo_data_if_empty()
    holder = sqlite3.connect(isolated_db, timeout=10)
    holder.isolation_level = None
    holder.execute("BEGIN IMMEDIATE")          # another session is writing
    try:
        started = time.perf_counter()
        assert db.seed_demo_data_if_empty() is False
        assert time.perf_counter() - started < 1.0
    finally:
        holder.execute("ROLLBACK")
        holder.close()


def test_concurrent_first_start_seeds_only_once(isolated_db: Path) -> None:
    results: list[bool] = []
    barrier = threading.Barrier(8)

    def start() -> None:
        barrier.wait()
        results.append(db.seed_demo_data_if_empty())

    threads = [threading.Thread(target=start) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1 and _counts() == [3, 5, 1]


def test_database_that_becomes_empty_is_seeded_again(isolated_db: Path) -> None:
    db.seed_demo_data_if_empty()
    with sqlite3.connect(isolated_db) as conn:
        for table in ("activity_logs", "handoff_requests", "leads"):
            conn.execute(f"DELETE FROM {table}")
    assert db.seed_demo_data_if_empty() is True      # the seed check itself is never cached
    assert _counts() == [3, 5, 1]


def test_existing_real_data_is_never_seeded_over(isolated_db: Path) -> None:
    db.insert_lead("Real", "real@x.example.com", "", "", "Workflow & CRM Automation", "", "",
                   "Real requirement text.", "Warm", "reason")
    assert db.seed_demo_data_if_empty() is False and _counts()[0] == 1


# --------------------------------------------------------------------------------------------
# ensure_db_initialized
# --------------------------------------------------------------------------------------------

@pytest.fixture
def init_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Count real init_db() runs, per database path."""
    calls: list[str] = []
    real_init = db.init_db

    def counting_init() -> None:
        calls.append(str(Path(Config.DB_PATH).resolve()))
        real_init()

    monkeypatch.setattr(db, "init_db", counting_init)
    return calls


def test_initialised_once_per_database_file(tmp_path: Path, monkeypatch, init_calls) -> None:
    monkeypatch.setattr(Config, "DB_PATH", tmp_path / "a.db")
    assert db.ensure_db_initialized() is True
    assert db.ensure_db_initialized() is False
    assert db.ensure_db_initialized() is False
    assert len(init_calls) == 1


def test_different_paths_are_initialised_independently(tmp_path: Path, monkeypatch, init_calls) -> None:
    for name in ("a.db", "b.db", "a.db", "b.db"):
        monkeypatch.setattr(Config, "DB_PATH", tmp_path / name)
        db.ensure_db_initialized()
        with sqlite3.connect(Config.DB_PATH) as conn:     # schema really exists in each file
            assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 0
    assert sorted(Path(p).name for p in init_calls) == ["a.db", "b.db"]


def test_deleted_database_is_reinitialised(tmp_path: Path, monkeypatch, init_calls) -> None:
    monkeypatch.setattr(Config, "DB_PATH", tmp_path / "gone.db")
    db.ensure_db_initialized()
    Path(Config.DB_PATH).unlink()
    assert db.ensure_db_initialized() is True and len(init_calls) == 2
    assert db.seed_demo_data_if_empty() is True                # usable again


def test_recreated_empty_file_is_reinitialised(tmp_path: Path, monkeypatch, init_calls) -> None:
    path = tmp_path / "recreated.db"
    monkeypatch.setattr(Config, "DB_PATH", path)
    db.ensure_db_initialized()
    path.unlink()
    sqlite3.connect(path).close()                              # recreated as a 0-byte file
    assert db.ensure_db_initialized() is True and len(init_calls) == 2


def test_concurrent_initialisation_runs_once(tmp_path: Path, monkeypatch, init_calls) -> None:
    monkeypatch.setattr(Config, "DB_PATH", tmp_path / "busy.db")
    barrier = threading.Barrier(8)

    def start() -> None:
        barrier.wait()
        db.ensure_db_initialized()

    threads = [threading.Thread(target=start) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(init_calls) == 1


def test_app_reruns_do_not_reinitialise(isolated_db: Path, init_calls) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    for _ in range(3):
        at.button(key="btn_clear_chat").click().run()
    other_visitor = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    assert len(init_calls) == 1 and not at.exception and not other_visitor.exception
    assert _counts() == [3, 5, 1]


# --------------------------------------------------------------------------------------------
# .env precedence
# --------------------------------------------------------------------------------------------

KEY = "NXF_TEST_PRECEDENCE_SETTING"


@pytest.fixture
def env_file(tmp_path: Path):
    """Write a temporary .env; afterwards remove any test keys it put in os.environ."""
    path = tmp_path / ".env"

    def write(**values: str) -> Path:
        path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
        return path

    yield write
    for name in (KEY, "DOTENV_OVERRIDE"):
        os.environ.pop(name, None)


def test_dotenv_value_is_used_when_not_in_environment(env_file) -> None:
    os.environ.pop(KEY, None)
    assert config.load_local_env(env_file(**{KEY: "from-file"})) == []
    assert config._get_setting(KEY) == "from-file"


def test_explicit_environment_value_wins_by_default_and_is_reported(env_file, caplog) -> None:
    os.environ[KEY] = "from-shell-secret-value"
    with caplog.at_level(logging.WARNING, logger="app.config"):
        shadowed = config.load_local_env(env_file(**{KEY: "from-file-secret-value"}))
    assert shadowed == [KEY] and os.environ[KEY] == "from-shell-secret-value"
    assert KEY in caplog.text
    assert "secret-value" not in caplog.text                   # names only, never values


def test_dotenv_override_opt_in_makes_the_file_authoritative(env_file, caplog) -> None:
    os.environ[KEY] = "stale-injected-value"
    with caplog.at_level(logging.WARNING, logger="app.config"):
        shadowed = config.load_local_env(env_file(**{KEY: "fresh", "DOTENV_OVERRIDE": "true"}))
    assert shadowed == [] and os.environ[KEY] == "fresh" and not caplog.text


def test_identical_values_do_not_warn(env_file, caplog) -> None:
    os.environ[KEY] = "same"
    with caplog.at_level(logging.WARNING, logger="app.config"):
        assert config.load_local_env(env_file(**{KEY: "same"})) == []
    assert not caplog.text


def test_missing_dotenv_file_changes_nothing(tmp_path: Path) -> None:
    before = dict(os.environ)
    assert config.load_local_env(tmp_path / "no.env") == []
    assert dict(os.environ) == before


def test_production_secrets_used_when_no_environment_value(monkeypatch) -> None:
    import streamlit
    monkeypatch.setattr(streamlit, "secrets", {KEY: "from-secrets"})
    monkeypatch.delenv(KEY, raising=False)
    assert config._get_setting(KEY, "default") == "from-secrets"
    monkeypatch.setenv(KEY, "from-env")
    assert config._get_setting(KEY, "default") == "from-env"     # env beats secrets
