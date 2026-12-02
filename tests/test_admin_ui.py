"""Admin Dashboard tests (AppTest): fail-closed auth, lockout, safe rendering, inspectors,
legacy leads, status validation, and the proposal → follow-up → approval → send workflow."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app.automation import process_new_lead
from app.config import Config
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

MALICIOUS_NAME = "[Verify account](https://phish.example/login)"
MALICIOUS_COMPANY = "![px](https://tracker.example/p.png) <img src=x onerror=alert(1)>"


def _open_admin(password: str | None = TEST_ADMIN_PASSWORD) -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    if password is not None and at.text_input:
        at.text_input(key="admin_password_input").input(password)
        next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _all_markdown(at: AppTest) -> str:
    return " ".join(str(e.value) for coll in (at.markdown, at.success, at.info, at.warning,
                                              at.error, at.caption, at.subheader) for e in coll)


def test_production_with_default_password_is_locked(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", "admin123")
    at = _open_admin(password=None)
    assert any("Admin access is disabled" in e.value for e in at.error)
    assert not at.text_input and not at.metric


def test_production_with_missing_password_is_locked(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", "")
    at = _open_admin(password=None)
    assert any("not set" in e.value for e in at.error)


def test_development_mode_allows_local_default(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(Config, "APP_ENV", "development")
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", "")
    at = _open_admin(password="admin123")
    assert any(m.label == "Total Leads" for m in at.metric)


def test_wrong_password_then_lockout(isolated_db: Path) -> None:
    at = _open_admin(password=None)
    for _ in range(5):
        at.text_input(key="admin_password_input").input("wrong-password")
        next(b for b in at.button if b.label == "Log in").click().run()
    assert any("locked" in e.value for e in at.error)
    assert not at.text_input  # login form hidden while locked
    assert not at.metric


def test_login_shows_leads_and_logout(isolated_db: Path) -> None:
    at = _open_admin()
    assert {m.label: m.value for m in at.metric}["Total Leads"] == "3"
    next(b for b in at.sidebar.button if b.label == "Logout").click().run()
    assert at.text_input(key="admin_password_input") is not None and not at.metric


def test_customer_content_is_rendered_literally_in_admin(isolated_db: Path) -> None:
    process_new_lead(name=MALICIOUS_NAME, email="x@x.example.com", company=MALICIOUS_COMPANY,
                     phone="", service_interest="Workflow & CRM Automation",
                     budget_range="Above ₹1,00,000", timeline="Within 1 month",
                     requirement_details="**bold** [link](https://phish.example) " * 5)
    db.create_handoff(MALICIOUS_NAME, "x@x.example.com", "![img](https://tracker.example/q.png)",
                      "[summary link](https://phish.example)", "", "reason")
    at = _open_admin()
    rendered = _all_markdown(at)
    assert "phish.example" not in rendered and "tracker.example" not in rendered
    literal = " ".join(t.value for t in at.text)
    assert MALICIOUS_NAME in literal and "tracker.example" in literal  # shown, but as text
    assert not at.exception


def test_v2_breakdown_and_legacy_lead_without_misleading_warning(isolated_db: Path) -> None:
    db.seed_demo_data_if_empty()
    lead_id = db.insert_lead("Legacy Lead", "old@x.example.com", "OldCo", "", "Workflow & CRM Automation",
                             "Next month", "Next month", "Old text", "Hot", "Old AI reason")
    at = _open_admin()
    v2_lead = next(lead for lead in db.get_all_leads() if lead["scoring_version"] == "v2")
    at.selectbox(key="inspect_lead_id").set_value(v2_lead["id"]).run()
    assert any("Recorded tier" == m.label for m in at.metric)
    assert at.get("progress")                                 # v2 lead shows point bars
    assert not any("recorded before scoring v2" in i.value for i in at.info)
    at.selectbox(key="inspect_lead_id").set_value(lead_id).run()
    assert any("recorded before scoring v2" in i.value for i in at.info)
    assert not any("earlier scoring method" in w.value for w in at.warning)
    assert any("Old AI reason" in t.value for t in at.text)


def test_lead_status_update_from_inspector(isolated_db: Path) -> None:
    at = _open_admin()
    lead_id = at.selectbox(key="inspect_lead_id").value
    next(s for s in at.selectbox if s.label == "Pipeline status").set_value("Qualified")
    next(b for b in at.button if b.label == "Update status").click().run()
    assert db.get_lead(lead_id)["status"] == "Qualified"
    assert any("updated" in s.value for s in at.success)


def test_handoff_inspector_shows_context_and_linked_lead(isolated_db: Path) -> None:
    r = process_new_lead(name="Ravi", email="ravi@medisure.example.com", company="Medisure",
                         phone="", service_interest="Custom LLM & Document Intelligence",
                         budget_range="Above ₹1,00,000", timeline="Within 1 month",
                         requirement_details="Document extraction for insurance claims at scale.")
    context = ('{"origin": "human_handoff", "summary": "Wants on-prem LLM", "details": '
               '{"company": "Medisure"}, "transcript": [{"role": "user", "content": "Can you do on-prem?"}]}')
    hid, ref = db.create_handoff("Ravi", "ravi@medisure.example.com", "Can you do on-prem?",
                                 "Wants on-prem LLM", context, "On-premise deployment request", r.lead_id)
    at = _open_admin()
    at.selectbox(key="inspect_handoff_id").set_value(hid).run()
    texts = " ".join(t.value for t in at.text)
    for expected in (ref, "On-premise deployment request", "Wants on-prem LLM",
                     "Customer: Can you do on-prem?", r.reference_code):
        assert expected in texts


def test_proposal_and_followup_workflow_requires_approval(isolated_db: Path, smtp_configured: str) -> None:
    at = _open_admin()
    lead_id = at.selectbox(key="inspect_lead_id").value
    at.button(key=f"gen_proposal_{lead_id}").click().run()
    proposal = db.get_lead(lead_id)["proposal_draft"]
    assert "PROPOSAL DRAFT" in proposal and "Not a contractual offer" in proposal

    at.button(key=f"gen_followup_{lead_id}").click().run()
    assert db.get_lead(lead_id)["followup_status"] == "Draft Ready"
    assert at.button(key=f"send_followup_{lead_id}").disabled      # cannot send before approval

    at.text_area(key=f"followup_edit_{lead_id}").input("Subject: Hello\n\nEdited body").run()
    assert at.button(key=f"approve_followup_{lead_id}").disabled   # unsaved edits block approval
    at.button(key=f"save_followup_{lead_id}").click().run()
    assert db.get_lead(lead_id)["followup_draft"] == "Subject: Hello\n\nEdited body"

    at.button(key=f"approve_followup_{lead_id}").click().run()
    assert db.get_lead(lead_id)["followup_status"] == "Approved"
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        at.button(key=f"send_followup_{lead_id}").click().run()
    assert smtp_cls.return_value.__enter__.return_value.send_message.call_count == 1
    assert db.get_lead(lead_id)["followup_status"] == "Approved & Sent"
    assert at.button(key=f"send_followup_{lead_id}").disabled      # no second send
    assert not at.exception


def test_empty_states(isolated_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    at = _open_admin()
    captions = " ".join(c.value for c in at.caption)
    assert "No leads captured yet" in captions and "No handoff requests yet" in captions
