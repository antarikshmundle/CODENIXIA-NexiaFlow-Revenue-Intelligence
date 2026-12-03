"""Phase 4H: wording consistency fixes — the 'Lead Qualified' scoring event gets a label that
cannot be confused with the 'Qualified' pipeline status, the approval message does not imply
delivery, and empty activity states say nothing was *logged* (not that nothing happened)."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import command_center as cc
from app import database as db
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


@pytest.fixture
def empty_db(isolated_db: Path, monkeypatch) -> Path:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    db.init_db()
    return isolated_db


def test_lead_qualified_event_is_labelled_as_scoring_and_stays_traceable() -> None:
    assert cc.event_label("Lead Qualified") == "Lead scored"
    row = cc.activity_rows([{"event_type": "Lead Qualified", "status": "Success", "lead_id": 1,
                             "created_at": "2026-01-05T03:30:00+00:00"}], {1: "NXF-TEST0001"})[0]
    assert row["Event"] == "Lead scored" and row["Logged as"] == "Lead Qualified"
    assert "qualified" not in row["Event"].lower()           # not confused with pipeline status


def test_command_center_shows_the_scoring_label(empty_db: Path) -> None:
    lead_id = db.insert_lead("A", "a@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                             "Requirements.", "Warm", "r")
    db.log_activity("Lead Qualified", "Scored Warm", lead_id=lead_id)
    at = _admin()
    activity = at.table[-1].value
    assert list(activity["Event"]) == ["Lead scored"] and list(activity["Logged as"]) == ["Lead Qualified"]


def test_approval_message_does_not_imply_delivery(empty_db: Path) -> None:
    lead_id = db.insert_lead("A", "a@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                             "Requirements.", "Warm", "r", followup_status="Draft Ready",
                             followup_draft="Subject: Hi\n\nBody")
    at = _admin()
    at.button(key=f"approve_followup_{lead_id}").click().run()
    assert db.get_lead(lead_id)["followup_status"] == "Approved"      # behaviour unchanged
    messages = [s.value for s in at.success]
    assert "Follow-up approved. Press 'Send approved email' to send it." in messages
    assert not any("deliver" in m.lower() for m in messages)


def test_empty_activity_states_say_nothing_was_logged(empty_db: Path) -> None:
    db.insert_lead("A", "a@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                   "Requirements.", "Warm", "r")
    at = _admin()
    captions = [c.value for c in at.caption]
    assert "No activity has been logged for this lead yet." in captions   # inspector sub-tab
    assert "No activity has been logged yet." in captions                 # Activity tab
    assert not any(c in captions for c in ("No activity for this lead yet.",
                                           "No activity recorded yet."))
