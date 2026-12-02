"""Gemini usage protection: per-session limit, global daily limit (atomic), never calling Gemini
when refused, and the customer-facing behaviour (generic message, no usage details)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from unittest import mock

import pytest
from streamlit.testing.v1 import AppTest

from app import agent as agent_module
from app import database as db
from app import gemini_support
from app.agent import BusinessAssistant
from app.config import Config
from app.gemini_support import LIMIT_REACHED_REPLY, reserve_gemini_request
from app.revenue_ai import RevenueAI
from tests.conftest import MAIN_SCRIPT


# --------------------------------------------------------------------------------------------
# Database counter
# --------------------------------------------------------------------------------------------

def test_daily_counter_stops_exactly_at_the_limit(isolated_db: Path) -> None:
    assert [db.reserve_gemini_request(3) for _ in range(5)] == [True, True, True, False, False]
    assert db.get_gemini_usage() == 3
    assert db.reserve_gemini_request(0) is False


def test_concurrent_reservations_never_exceed_the_limit(isolated_db: Path) -> None:
    results: list[bool] = []
    barrier = threading.Barrier(25)

    def worker() -> None:
        barrier.wait()
        results.append(db.reserve_gemini_request(7))

    threads = [threading.Thread(target=worker) for _ in range(25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 7 and db.get_gemini_usage() == 7


def test_counter_is_per_utc_day(isolated_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "usage_date", lambda: "2026-12-01")
    assert db.reserve_gemini_request(1) and not db.reserve_gemini_request(1)
    monkeypatch.setattr(db, "usage_date", lambda: "2026-12-02")
    assert db.reserve_gemini_request(1)
    assert (db.get_gemini_usage("2026-12-01"), db.get_gemini_usage("2026-12-02")) == (1, 1)


def test_counter_works_on_a_database_without_the_table(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(Config, "DB_PATH", tmp_path / "fresh.db")   # init_db never ran
    assert db.reserve_gemini_request(2) is True and db.get_gemini_usage() == 1


# --------------------------------------------------------------------------------------------
# Usage guard (session and daily limits independently)
# --------------------------------------------------------------------------------------------

def test_session_limit_refuses_without_touching_the_daily_counter(isolated_db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "GEMINI_SESSION_LIMIT", 2)
    assert reserve_gemini_request(1).allowed
    decision = reserve_gemini_request(2)
    assert (decision.allowed, decision.reason) == (False, "session_limit")
    assert db.get_gemini_usage() == 1


def test_daily_limit_applies_across_sessions(isolated_db, monkeypatch) -> None:
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 2)
    assert reserve_gemini_request(0).allowed and reserve_gemini_request(0).allowed
    decision = reserve_gemini_request(0)                 # a brand-new session
    assert (decision.allowed, decision.reason) == (False, "daily_limit")
    assert reserve_gemini_request(None).reason == "daily_limit"   # drafts share the daily quota


def test_usage_check_failure_fails_closed(isolated_db, monkeypatch) -> None:
    monkeypatch.setattr(db, "reserve_gemini_request",
                        mock.Mock(side_effect=sqlite3.OperationalError("locked")))
    assert reserve_gemini_request(0) == gemini_support.UsageDecision(False, "usage_check_failed")


# --------------------------------------------------------------------------------------------
# Blocked requests never reach Gemini
# --------------------------------------------------------------------------------------------

def _assistant(fake_client, result) -> BusinessAssistant:
    a = BusinessAssistant(api_key="")
    a._client = fake_client(result)
    return a


def test_session_limit_blocks_chat_before_any_api_call(isolated_db, monkeypatch, fake_client,
                                                       genai_response, gemini_turn) -> None:
    monkeypatch.setattr(Config, "GEMINI_SESSION_LIMIT", 3)
    a = _assistant(fake_client, genai_response(gemini_turn("Hi")))
    r = a.generate_response("Hello", session_request_count=3)
    assert (r.reply, r.limit_reason, r.gemini_called) == (LIMIT_REACHED_REPLY, "session_limit", False)
    assert a._client.calls == [] and db.get_gemini_usage() == 0


def test_daily_limit_blocks_chat_before_any_api_call(isolated_db, monkeypatch, fake_client,
                                                     genai_response, gemini_turn) -> None:
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 1)
    a = _assistant(fake_client, genai_response(gemini_turn("Hi")))
    assert a.generate_response("first").gemini_called is True
    blocked = a.generate_response("second")
    assert blocked.limit_reason == "daily_limit" and len(a._client.calls) == 1


def test_failed_preflight_checks_do_not_consume_quota(isolated_db) -> None:
    unconfigured = BusinessAssistant(api_key="")
    assert unconfigured.generate_response("Hello").ai_available is False
    assert unconfigured.generate_response("   ").gemini_called is False
    assert db.get_gemini_usage() == 0


def test_failed_api_call_counts_as_a_sent_request(isolated_db, fake_client) -> None:
    a = _assistant(fake_client, RuntimeError("quota"))
    r = a.generate_response("Hello")
    assert r.gemini_called is True and db.get_gemini_usage() == 1


def test_daily_limit_makes_drafts_use_templates_without_api_calls(isolated_db, monkeypatch,
                                                                  fake_client) -> None:
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 0)
    ai = RevenueAI(api_key="")
    ai._client = fake_client(RuntimeError("must not be called"))
    lead = {"name": "Meera", "service_interest": "AI Customer Support Chatbots"}
    proposal, followup = ai.generate_proposal(lead), ai.generate_followup(lead, "after_quote")
    assert proposal.source == followup.source == "template"
    assert "Daily AI request limit" in proposal.notes[0] and ai._client.calls == []


# --------------------------------------------------------------------------------------------
# Customer UI
# --------------------------------------------------------------------------------------------

@pytest.fixture
def live_like_assistant(isolated_db, monkeypatch, fake_client, genai_response, gemini_turn):
    """The real BusinessAssistant with a configured key, but a fake Gemini client."""
    client = fake_client(genai_response(gemini_turn("Happy to help!", intent="general_question")))
    monkeypatch.setattr(Config, "GEMINI_API_KEY", "fake-key-for-tests")
    monkeypatch.setattr(agent_module.genai, "Client", lambda **kwargs: client)
    return client


def _chat(at: AppTest, message: str) -> str:
    at.chat_input[0].set_value(message).run()
    return at.chat_message[-1].markdown[0].value


def test_ui_session_limit(live_like_assistant, monkeypatch) -> None:
    monkeypatch.setattr(Config, "GEMINI_SESSION_LIMIT", 2)
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    assert _chat(at, "one") == "Happy to help!" and _chat(at, "two") == "Happy to help!"
    assert _chat(at, "three") == LIMIT_REACHED_REPLY
    assert len(live_like_assistant.calls) == 2
    assert at.session_state["gemini_requests_this_session"] == 2
    events = [(a["event_type"], a["description"]) for a in db.get_recent_activities(5)]
    assert ("AI Usage Limit", "Chat request refused (session_limit).") in events
    assert not at.exception


def test_ui_daily_limit_across_sessions(live_like_assistant, monkeypatch) -> None:
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 1)
    first = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    assert _chat(first, "hello") == "Happy to help!"
    second = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()   # another visitor
    assert _chat(second, "hello") == LIMIT_REACHED_REPLY
    assert len(live_like_assistant.calls) == 1


def test_limit_message_reveals_no_usage_details() -> None:
    assert not any(ch.isdigit() for ch in LIMIT_REACHED_REPLY)
    for word in ("session", "daily", "quota", "limit of"):
        assert word not in LIMIT_REACHED_REPLY.lower()
