"""Tests for the lead pipeline, owner-approved follow-ups, and the customer quote UI."""

from __future__ import annotations

import re
import smtplib
import sqlite3
from pathlib import Path
from unittest import mock

import pytest
from streamlit.testing.v1 import AppTest

from app import automation
from app import database as db
from app.automation import (
    EMAIL_FAILED,
    EMAIL_NOT_RESENT,
    EMAIL_SENT,
    EMAIL_SKIPPED,
    SCORING_HEURISTIC,
    LeadValidationError,
    process_new_lead,
    send_followup_email,
)
from app.config import Config
from tests.conftest import MAIN_SCRIPT

HOT_LEAD = dict(
    name="Priya Sharma", email="priya@urbancart.example.com", company="UrbanCart",
    phone="+91 98765 43210", service_interest="AI Customer Support Chatbots",
    budget_range="Above ₹1,00,000", timeline="Immediate (< 2 weeks)",
    requirement_details="Need a support chatbot for 2,000 monthly tickets with HubSpot CRM sync.",
)
TIER_PATTERN = re.compile(r"\b(Hot|Warm|Cold)\b|/100")


def _events(lead_id: int) -> list[tuple[str, str]]:
    return [(a["event_type"], a["status"]) for a in reversed(db.get_lead_activities(lead_id))]


# --------------------------------------------------------------------------------------------
# Pipeline
# --------------------------------------------------------------------------------------------

def test_lead_without_smtp_is_stored_scored_and_logged(isolated_db: Path) -> None:
    r = process_new_lead(**HOT_LEAD)
    lead = db.get_lead(r.lead_id)
    assert (r.qualification.lead_score, r.scoring_method, r.duplicate) == ("Hot", SCORING_HEURISTIC, False)
    assert (r.owner_email_status, r.customer_email_status) == (EMAIL_SKIPPED, EMAIL_SKIPPED)
    assert lead["reference_code"] == r.reference_code and lead["scoring_version"] == "v2"
    assert lead["score_total"] == r.score_breakdown.total_score
    assert _events(r.lead_id) == [("Lead Captured", "Success"), ("Lead Qualified", "Success"),
                                  ("Email Notification", "Skipped")]


@pytest.mark.parametrize("override,message", [
    ({"service_interest": "Mobile apps"}, "allowed options"),
    ({"budget_range": "₹9 crore"}, "allowed options"),
    ({"email": "not-an-email"}, "valid work email"),
    ({"email": "a@b.co\r\nBcc: victim@x.co"}, "valid work email"),
    ({"requirement_details": "short"}, "at least 10"),
    ({"requirement_details": "x" * 5000}, "at most 4000"),
    ({"name": ""}, "full name"),
])
def test_invalid_input_is_rejected_server_side(isolated_db: Path, override: dict, message: str) -> None:
    with pytest.raises(LeadValidationError) as exc:
        process_new_lead(**{**HOT_LEAD, **override})
    assert any(message in m for m in exc.value.messages)
    assert db.get_all_leads() == []


def test_repeated_submission_does_not_duplicate(isolated_db: Path, smtp_configured: str) -> None:
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        first = process_new_lead(**HOT_LEAD)
        second = process_new_lead(**HOT_LEAD)
    server = smtp_cls.return_value.__enter__.return_value
    assert second.duplicate and second.reference_code == first.reference_code
    assert second.owner_email_status == EMAIL_NOT_RESENT
    assert len(db.get_all_leads()) == 1
    assert server.send_message.call_count == 2  # only the first submission's two emails


def test_logging_failure_after_commit_never_misreports(isolated_db: Path, smtp_configured: str,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """If post-commit logging fails, the lead stays saved and no error reaches the customer."""
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(db, "log_activity", broken)
    with mock.patch("app.automation.smtplib.SMTP"):
        result = process_new_lead(**HOT_LEAD)
    assert db.get_lead(result.lead_id) is not None
    assert result.owner_email_status == EMAIL_SENT


def test_both_emails_sent_with_audience_separation(isolated_db: Path, smtp_configured: str) -> None:
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        r = process_new_lead(**HOT_LEAD)
    server = smtp_cls.return_value.__enter__.return_value
    smtp_cls.assert_called_with("smtp.gmail.com", 587, timeout=10)
    assert "context" in server.starttls.call_args.kwargs
    owner, customer = (c.args[0] for c in server.send_message.call_args_list)
    assert owner["To"] == "owner@nexiaflow.example.com" and owner["Subject"].startswith("[HOT]")
    assert "Qualification breakdown" in owner.get_content()
    assert customer["To"] == HOT_LEAD["email"] and r.reference_code in customer["Subject"]
    assert not TIER_PATTERN.search(customer.get_content() + customer["Subject"])
    assert "24 hours on business days" in " ".join(customer.get_content().split())


def test_smtp_failure_keeps_lead_and_never_leaks_credentials(isolated_db: Path, smtp_configured: str) -> None:
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        smtp_cls.return_value.__enter__.return_value.login.side_effect = \
            smtplib.SMTPAuthenticationError(535, f"bad creds {smtp_configured}".encode())
        r = process_new_lead(**HOT_LEAD)
    assert (r.owner_email_status, r.customer_email_status) == (EMAIL_FAILED, EMAIL_FAILED)
    assert db.get_lead(r.lead_id) is not None
    logs = " ".join(a["description"] for a in db.get_recent_activities(100))
    assert "SMTPAuthenticationError" in logs and smtp_configured not in logs + r.summary_message


def test_conversation_context_is_persisted(isolated_db: Path) -> None:
    r = process_new_lead(**HOT_LEAD, conversation_context='{"summary": "s"}',
                         conversation_summary="Wants a chatbot", source="chat")
    lead = db.get_lead(r.lead_id)
    assert (lead["conversation_context"], lead["conversation_summary"], lead["source"]) == \
        ('{"summary": "s"}', "Wants a chatbot", "chat")


# --------------------------------------------------------------------------------------------
# Owner-approved follow-up sending
# --------------------------------------------------------------------------------------------

def _lead_with_draft(status: str = "Draft Ready") -> int:
    r = process_new_lead(**HOT_LEAD)
    db.save_followup_draft(r.lead_id, "Subject: Next steps\n\nHi Priya, ...")
    if status == "Approved":
        db.approve_followup(r.lead_id)
    return r.lead_id


def test_followup_is_never_sent_without_approval(isolated_db: Path, smtp_configured: str) -> None:
    lead_id = _lead_with_draft()
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        ok, message = send_followup_email(lead_id)
    assert not ok and "Approve" in message and not smtp_cls.called


def test_followup_without_smtp_does_not_claim_success(isolated_db: Path) -> None:
    lead_id = _lead_with_draft("Approved")
    ok, message = send_followup_email(lead_id)
    assert not ok and "not configured" in message
    assert db.get_lead(lead_id)["followup_status"] == "Approved"


def test_approved_followup_is_sent_exactly_once(isolated_db: Path, smtp_configured: str) -> None:
    lead_id = _lead_with_draft("Approved")
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        first = send_followup_email(lead_id)
        second = send_followup_email(lead_id)
    server = smtp_cls.return_value.__enter__.return_value
    assert first[0] is True and second[0] is False
    assert server.send_message.call_count == 1
    msg = server.send_message.call_args.args[0]
    assert msg["Subject"] == "Next steps" and msg["To"] == HOT_LEAD["email"]
    assert db.get_lead(lead_id)["followup_status"] == "Approved & Sent"
    assert ("Follow-up Email", "Success") in _events(lead_id)


def test_followup_smtp_failure_is_recorded(isolated_db: Path, smtp_configured: str) -> None:
    lead_id = _lead_with_draft("Approved")
    with mock.patch("app.automation.smtplib.SMTP", side_effect=OSError("down")):
        ok, message = send_followup_email(lead_id)
    assert not ok and "re-approve" in message
    assert db.get_lead(lead_id)["followup_status"] == "Send Failed"
    assert ("Follow-up Email", "Failed") in _events(lead_id)


def test_split_followup_parses_subject() -> None:
    assert automation.split_followup("Subject:  Hello\n\nBody") == ("Hello", "Body")
    assert automation.split_followup("No subject line")[1] == "No subject line"


# --------------------------------------------------------------------------------------------
# Customer quote UI (AppTest)
# --------------------------------------------------------------------------------------------

def _button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def _fill_quote(at: AppTest, **values: str) -> None:
    for key in ("q_name", "q_email", "q_company", "q_phone", "q_requirements"):
        if key in values:
            widget = at.text_area(key=key) if key == "q_requirements" else at.text_input(key=key)
            widget.input(values[key])
    for key in ("q_service", "q_budget", "q_timeline"):
        if key in values:
            at.selectbox(key=key).set_value(values[key])


@pytest.fixture
def quote_app(isolated_db: Path) -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Get a Quote / Consultation").run()
    return at


VALID_QUOTE = dict(q_name="Rahul Nair", q_email="rahul@fintrack.example.com", q_company="FinTrack",
                   q_service="Workflow & CRM Automation", q_budget="₹50,000 – ₹1,00,000",
                   q_timeline="Within 1 month",
                   q_requirements="Automate lead routing from website forms into HubSpot with Slack alerts.")


def test_app_starts_and_greets(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    assert not at.exception
    assert "NexiaFlow Solutions" in at.chat_message[0].markdown[0].value
    assert any("not configured" in w.value for w in at.warning)  # honest AI status


def test_quote_form_validation(quote_app: AppTest) -> None:
    _button(quote_app, "Submit Request").click().run()
    errors = {e.value for e in quote_app.error}
    assert {"Please enter your full name.", "Please select the service you are interested in."} <= errors
    assert len(db.get_all_leads()) == 3  # demo leads only


def test_quote_submission_confirmation_reset_and_double_submit(quote_app: AppTest) -> None:
    _fill_quote(quote_app, **VALID_QUOTE)
    _button(quote_app, "Submit Request").click().run()
    assert not quote_app.exception
    lead = db.get_all_leads()[0]
    assert lead["name"] == "Rahul Nair" and lead["source"] == "form"
    page = " ".join(str(e.value) for coll in (quote_app.subheader, quote_app.markdown, quote_app.text,
                                              quote_app.info, quote_app.error, quote_app.warning)
                    for e in coll)
    assert lead["reference_code"] in page
    assert not TIER_PATTERN.search(page)                  # no internal scoring on customer page
    assert quote_app.text_input(key="q_name").value == ""  # form reset after success

    _fill_quote(quote_app, **VALID_QUOTE)                  # same request again
    _button(quote_app, "Submit Request").click().run()
    assert len(db.get_all_leads()) == 4                    # still one new lead
    assert any("already received" in s.value for s in quote_app.subheader)


def test_customer_markdown_is_rendered_literally(quote_app: AppTest) -> None:
    _fill_quote(quote_app, **{**VALID_QUOTE, "q_name": "[Verify](https://phish.example/x)"})
    _button(quote_app, "Submit Request").click().run()
    assert not any("phish.example" in m.value for m in quote_app.markdown)
