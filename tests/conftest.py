"""Shared pytest fixtures — every test is offline and deterministic.

* `offline_config` (autouse): production mode, a strong test admin password, NO Gemini key and
  NO SMTP credentials, so a real `.env` can never cause API calls or real emails.
* `isolated_db`: a temporary SQLite file; tests never touch `data/business_copilot.db`.
* `fake_client` / `genai_response` / `gemini_turn`: stand-ins for the Gemini SDK.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import streamlit as st
from google.genai import types

from app import database as db
from app.config import Config

TEST_ADMIN_PASSWORD = "Test-Admin-Pw-2026"
MAIN_SCRIPT = str(Path(__file__).resolve().parent.parent / "app" / "main.py")


@pytest.fixture(autouse=True)
def offline_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disable external services and pin settings for every test."""
    monkeypatch.setattr(Config, "APP_ENV", "production")
    monkeypatch.setattr(Config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", TEST_ADMIN_PASSWORD)
    monkeypatch.setattr(Config, "SMTP_SERVER", "smtp.gmail.com")
    monkeypatch.setattr(Config, "SMTP_PORT", 587)
    monkeypatch.setattr(Config, "SMTP_EMAIL", "")
    monkeypatch.setattr(Config, "SMTP_PASSWORD", "")
    monkeypatch.setattr(Config, "OWNER_NOTIFY_EMAIL", "")
    st.cache_resource.clear()  # drop any assistant cached by a previous AppTest run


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
