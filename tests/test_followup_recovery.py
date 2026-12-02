"""Follow-up send lifecycle: success, failure, crash/uncertain delivery, stale detection,
admin recovery via manual review, and send-once / duplicate-send protection."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest
from streamlit.testing.v1 import AppTest

from app import automation
from app import database as db
from app.automation import (
    process_new_lead,
    recover_stale_followup,
    resolve_followup_review,
    send_followup_email,
)
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

LEAD = dict(name="Priya Sharma", email="priya@urbancart.example.com", company="UrbanCart",
            phone="", service_interest="AI Customer Support Chatbots",
            budget_range="Above ₹1,00,000", timeline="Within 1 month",
            requirement_details="Support chatbot for 2,000 monthly tickets with HubSpot sync.")


class ProcessKilled(BaseException):
    """Simulates the app process dying (not caught by `except Exception`)."""


def _approved_lead() -> int:
    lead_id = process_new_lead(**LEAD).lead_id
    db.save_followup_draft(lead_id, "Subject: Next steps\n\nHi Priya, ...")
    assert db.approve_followup(lead_id)
    return lead_id


def _make_stale(lead_id: int, path: Path, minutes: int = 30) -> None:
    old = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE leads SET followup_sending_at = ? WHERE id = ?", (old, lead_id))


def _crash_after_smtp_accepted(lead_id: int) -> mock.MagicMock:
    """The SMTP server accepts the email, then the app fails before recording the outcome.

    Patches are scoped to this block (never `monkeypatch.undo()`, which would also revert the
    test-database fixture).
    """
    failing_update = mock.Mock(side_effect=sqlite3.OperationalError("disk I/O error"))
    with mock.patch.object(db, "update_followup_status", failing_update), \
            mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        send_followup_email(lead_id)
    return smtp_cls.return_value.__enter__.return_value


def _hard_crash_during_send(lead_id: int) -> None:
    """The process dies while talking to the SMTP server."""
    with mock.patch.object(automation, "send_email", side_effect=ProcessKilled()), \
            pytest.raises(ProcessKilled):
        send_followup_email(lead_id)


# --------------------------------------------------------------------------------------------
# Normal outcomes
# --------------------------------------------------------------------------------------------

def test_successful_send_records_timestamp_and_message_id(isolated_db, smtp_configured) -> None:
    lead_id = _approved_lead()
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        ok, _ = send_followup_email(lead_id)
    lead = db.get_lead(lead_id)
    sent = smtp_cls.return_value.__enter__.return_value.send_message.call_args.args[0]
    assert ok and lead["followup_status"] == "Approved & Sent"
    assert lead["followup_sending_at"] and sent["Message-ID"] == lead["followup_message_id"]
    assert recover_stale_followup(lead_id)[0] is False        # nothing to recover


def test_failed_send_is_recorded_as_send_failed(isolated_db, smtp_configured) -> None:
    lead_id = _approved_lead()
    with mock.patch("app.automation.smtplib.SMTP", side_effect=OSError("unreachable")):
        ok, message = send_followup_email(lead_id)
    assert not ok and db.get_lead(lead_id)["followup_status"] == "Send Failed"
    assert "re-approve" in message


# --------------------------------------------------------------------------------------------
# Crashes and stale detection
# --------------------------------------------------------------------------------------------

def test_hard_crash_leaves_sending_and_fresh_send_is_not_recoverable(isolated_db, smtp_configured,
                                                                     monkeypatch) -> None:
    lead_id = _approved_lead()
    _hard_crash_during_send(lead_id)
    lead = db.get_lead(lead_id)
    assert lead["followup_status"] == "Sending" and lead["followup_message_id"]
    ok, message = recover_stale_followup(lead_id)
    assert not ok and "may still be in progress" in message
    assert db.get_lead(lead_id)["followup_status"] == "Sending"


def test_stale_uncertain_send_goes_to_review_and_is_never_resent(isolated_db, smtp_configured,
                                                                  monkeypatch) -> None:
    lead_id = _approved_lead()
    server = _crash_after_smtp_accepted(lead_id)
    assert server.send_message.call_count == 1                   # it WAS delivered
    assert db.get_lead(lead_id)["followup_status"] == "Sending"  # but the outcome wasn't saved

    _make_stale(lead_id, isolated_db)
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        ok, message = recover_stale_followup(lead_id)
        retry = send_followup_email(lead_id)
    assert ok and "NOT resent" in message
    assert db.get_lead(lead_id)["followup_status"] == "Needs Review"   # not "Send Failed"
    assert retry[0] is False and "unknown outcome" in retry[1]
    assert not smtp_cls.called                                          # no automatic resend
    assert db.get_lead_activities(lead_id)[0]["event_type"] == "Follow-up Recovery"


def test_needs_review_blocks_edit_approve_claim_and_send(isolated_db, smtp_configured, monkeypatch) -> None:
    lead_id = _approved_lead()
    _crash_after_smtp_accepted(lead_id)
    _make_stale(lead_id, isolated_db)
    recover_stale_followup(lead_id)
    assert db.save_followup_draft(lead_id, "new text") is False
    assert db.approve_followup(lead_id) is False
    assert db.claim_followup_send(lead_id) is False
    assert db.get_lead(lead_id)["followup_status"] == "Needs Review"


def test_resolve_as_delivered(isolated_db, smtp_configured, monkeypatch) -> None:
    lead_id = _approved_lead()
    _crash_after_smtp_accepted(lead_id)
    _make_stale(lead_id, isolated_db)
    recover_stale_followup(lead_id)
    assert resolve_followup_review(lead_id, delivered=True)[0] is True
    assert db.get_lead(lead_id)["followup_status"] == "Approved & Sent"
    assert resolve_followup_review(lead_id, delivered=False)[0] is False  # already resolved


def test_resolve_as_not_delivered_requires_reapproval_then_sends_once(isolated_db, smtp_configured,
                                                                      monkeypatch) -> None:
    lead_id = _approved_lead()
    _hard_crash_during_send(lead_id)
    _make_stale(lead_id, isolated_db)
    recover_stale_followup(lead_id)
    assert resolve_followup_review(lead_id, delivered=False)[0] is True
    assert db.get_lead(lead_id)["followup_status"] == "Send Failed"
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        assert send_followup_email(lead_id)[0] is False            # not re-approved yet
        assert db.approve_followup(lead_id)
        assert send_followup_email(lead_id)[0] is True
        assert send_followup_email(lead_id)[0] is False
    assert smtp_cls.return_value.__enter__.return_value.send_message.call_count == 1


def test_resolve_only_applies_to_needs_review(isolated_db) -> None:
    lead_id = _approved_lead()
    assert resolve_followup_review(lead_id, delivered=True)[0] is False
    assert db.get_lead(lead_id)["followup_status"] == "Approved"


@pytest.mark.parametrize("started,expected", [
    ("", True), ("not-a-date", True), ("FRESH", False), ("OLD", True)])
def test_staleness_rules(started: str, expected: bool) -> None:
    now = datetime.now(timezone.utc)
    started = {"FRESH": (now - timedelta(minutes=1)).isoformat(),
               "OLD": (now - timedelta(minutes=6)).isoformat()}.get(started, started)
    assert db.is_followup_send_stale({"followup_status": "Sending",
                                      "followup_sending_at": started}, now) is expected
    assert db.is_followup_send_stale({"followup_status": "Approved",
                                      "followup_sending_at": ""}, now) is False


def test_legacy_sending_row_without_timestamp_is_recoverable(isolated_db) -> None:
    """A row left in 'Sending' by the previous version (no timestamp column) can be recovered."""
    lead_id = _approved_lead()
    with sqlite3.connect(isolated_db) as conn:
        conn.execute("UPDATE leads SET followup_status = 'Sending', followup_sending_at = '' "
                     "WHERE id = ?", (lead_id,))
    assert recover_stale_followup(lead_id)[0] is True
    assert db.get_lead(lead_id)["followup_status"] == "Needs Review"


# --------------------------------------------------------------------------------------------
# Duplicate-send prevention
# --------------------------------------------------------------------------------------------

def test_send_while_sending_is_blocked(isolated_db, smtp_configured, monkeypatch) -> None:
    lead_id = _approved_lead()
    assert db.claim_followup_send(lead_id, "<id@x>")
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        ok, message = send_followup_email(lead_id)
    assert not ok and "already being sent" in message and not smtp_cls.called


def test_concurrent_claims_only_one_wins(isolated_db) -> None:
    lead_id = _approved_lead()
    results: list[bool] = []
    barrier = threading.Barrier(8)

    def claim() -> None:
        barrier.wait()
        results.append(db.claim_followup_send(lead_id, "<id@x>"))

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1


def test_recovery_cannot_interrupt_a_fresh_send(isolated_db) -> None:
    lead_id = _approved_lead()
    db.claim_followup_send(lead_id, "<id@x>")
    assert db.mark_stale_followup_for_review(lead_id) is False
    assert db.get_lead(lead_id)["followup_status"] == "Sending"


# --------------------------------------------------------------------------------------------
# Admin UI
# --------------------------------------------------------------------------------------------

def test_admin_recovery_requires_confirmation(isolated_db, smtp_configured, monkeypatch) -> None:
    lead_id = _approved_lead()
    _crash_after_smtp_accepted(lead_id)
    _make_stale(lead_id, isolated_db)
    message_id = db.get_lead(lead_id)["followup_message_id"]

    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    at.selectbox(key="inspect_lead_id").set_value(lead_id).run()

    assert any("may or may not have been delivered" in w.value for w in at.warning)
    assert any(message_id in t.value for t in at.text)
    assert at.button(key=f"recover_followup_{lead_id}").disabled
    assert at.button(key=f"gen_followup_{lead_id}").disabled
    at.checkbox(key=f"confirm_recover_{lead_id}").check().run()
    with mock.patch("app.automation.smtplib.SMTP") as smtp_cls:
        at.button(key=f"recover_followup_{lead_id}").click().run()
    assert not smtp_cls.called
    assert db.get_lead(lead_id)["followup_status"] == "Needs Review"

    assert at.button(key=f"review_delivered_{lead_id}").disabled
    assert at.button(key=f"send_followup_{lead_id}").disabled
    at.checkbox(key=f"confirm_review_{lead_id}").check().run()
    at.button(key=f"review_delivered_{lead_id}").click().run()
    assert db.get_lead(lead_id)["followup_status"] == "Approved & Sent"
    assert not at.exception
