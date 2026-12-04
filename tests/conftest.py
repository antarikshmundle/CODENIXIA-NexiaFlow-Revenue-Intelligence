"""Shared pytest fixtures — every test is offline and deterministic.

* `offline_config` (autouse): production mode, a strong test admin password, NO Gemini key and
  NO SMTP credentials, so a real `.env` can never cause API calls or real emails.
* `isolated_db`: a temporary SQLite file; tests never touch `data/business_copilot.db`.
* `fake_client` / `genai_response` / `gemini_turn`: stand-ins for the Gemini SDK.
"""

from __future__ import annotations

import hashlib
import json
import smtplib
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import streamlit as st
from google.genai import types

from app import database as db
from app.config import Config

TEST_ADMIN_PASSWORD = "Test-Admin-Pw-2026"
MAIN_SCRIPT = str(Path(__file__).resolve().parent.parent / "app" / "main.py")


def start_on_assistant() -> "AppTest":
    """Run the app starting on the AI Business Assistant view.

    Since Phase 1 the public Home page is the default view; tests written for the Assistant
    start there exactly as they did before (the navigation key is preset, no extra rerun).
    """
    from streamlit.testing.v1 import AppTest

    from app.ui_common import NAV_KEY, VIEW_ASSISTANT

    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60)
    at.session_state[NAV_KEY] = VIEW_ASSISTANT
    return at.run()

# Safety net: point the app at a throwaway database for the WHOLE session, at import time.
# Even if a test reverts its monkeypatches (e.g. monkeypatch.undo()), the restored value is
# this guard file — never the real `data/business_copilot.db`.
LIVE_DB_PATH: Path = Config.DB_PATH
Config.DB_PATH = Path(tempfile.mkdtemp(prefix="nexiaflow-test-guard-")) / "guard.db"


def _file_digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


@pytest.fixture(scope="session", autouse=True)
def live_database_is_never_modified() -> Iterator[None]:
    """Fail the run if any test changed the real database file."""
    before = _file_digest(LIVE_DB_PATH)
    yield
    assert _file_digest(LIVE_DB_PATH) == before, f"Tests modified the live database {LIVE_DB_PATH}"


@pytest.fixture(autouse=True)
def offline_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Disable external services and pin settings for every test."""
    # Every test gets its own empty database (usage counters etc. never leak between tests);
    # `isolated_db` may still override this with an initialised one.
    monkeypatch.setattr(Config, "DB_PATH", tmp_path / "default-test.db")
    monkeypatch.setattr(Config, "GEMINI_SESSION_LIMIT", 30)
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 100)
    monkeypatch.setattr(Config, "APP_ENV", "production")
    monkeypatch.setattr(Config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", TEST_ADMIN_PASSWORD)
    monkeypatch.setattr(Config, "SMTP_SERVER", "smtp.gmail.com")
    monkeypatch.setattr(Config, "SMTP_PORT", 587)
    monkeypatch.setattr(Config, "SMTP_EMAIL", "")
    monkeypatch.setattr(Config, "SMTP_PASSWORD", "")
    monkeypatch.setattr(Config, "OWNER_NOTIFY_EMAIL", "")
    # No real network: unless a test mocks SMTP explicitly, any connection attempt fails fast.
    monkeypatch.setattr(smtplib, "SMTP", _NoNetworkSMTP)
    st.cache_resource.clear()  # drop any assistant cached by a previous AppTest run


class _NoNetworkSMTP:
    """Replacement for smtplib.SMTP in tests: refuses to open a real connection."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise ConnectionRefusedError("Real SMTP connections are disabled in tests")


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the app at an empty, initialised temporary SQLite database."""
    db_path = tmp_path / "data" / "test_copilot.db"
    monkeypatch.setattr(Config, "DB_PATH", db_path)
    db.init_db()
    return db_path


@pytest.fixture
def smtp_configured(monkeypatch: pytest.MonkeyPatch) -> str:
    """Fake (non-placeholder) SMTP credentials; returns the fake password."""
    password = "fake-app-password-123"
    monkeypatch.setattr(Config, "SMTP_EMAIL", "bot@nexiaflow.example.com")
    monkeypatch.setattr(Config, "SMTP_PASSWORD", password)
    monkeypatch.setattr(Config, "OWNER_NOTIFY_EMAIL", "owner@nexiaflow.example.com")
    return password


class FakeGenAIClient:
    """Stand-in for `genai.Client`: returns (or raises) a canned result, records calls."""

    def __init__(self, result: Any) -> None:
        self._results = list(result) if isinstance(result, list) else [result]
        self.calls: list[dict[str, Any]] = []
        self.models = self

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        result = self._results[min(len(self.calls), len(self._results)) - 1]
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def fake_client() -> type[FakeGenAIClient]:
    return FakeGenAIClient


@pytest.fixture
def genai_response() -> Callable[[str], types.GenerateContentResponse]:
    """Factory: a real SDK `GenerateContentResponse` whose text is the given string."""

    def _make(text: str) -> types.GenerateContentResponse:
        content = types.Content(role="model", parts=[types.Part(text=text)])
        return types.GenerateContentResponse(candidates=[types.Candidate(content=content)])

    return _make


@pytest.fixture
def gemini_turn() -> Callable[..., str]:
    """Factory: JSON text of a `GeminiTurn` with sensible defaults."""

    def _make(reply: str = "Hello!", handoff: bool = False, reason: str = "",
              intent: str = "general_question", summary: str = "", **extracted: str | None) -> str:
        fields = ("name", "email", "company", "phone", "service_interest", "budget_range",
                  "timeline", "requirements")
        return json.dumps({
            "reply": reply, "needs_human_handoff": handoff, "escalation_reason": reason,
            "intent": intent, "conversation_summary": summary,
            "extracted": {f: extracted.get(f) for f in fields},
        }, ensure_ascii=False)

    return _make
