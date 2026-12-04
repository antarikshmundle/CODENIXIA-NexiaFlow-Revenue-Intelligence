"""Phase 4B: read-only Follow-up Approval Queue inside the Command Center."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import command_center as cc
from app import database as db
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

QUEUED = ("Draft Ready", "Approved", "Sending", "Send Failed", "Needs Review")
NOT_QUEUED = ("Not Generated", "Approved & Sent")


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _center(at: AppTest):
    return next(t for t in at.tabs if t.label == "Command Center")


def _lead(name: str, followup: str, email: str | None = None) -> int:
    return db.insert_lead(name, email or f"{name.lower().replace(' ', '')}@x.example.com", "Co",
                          "+91 90000 12345", "Workflow & CRM Automation", "", "", "Requirements.",
                          "Warm", "reason", status="Contacted", followup_status=followup,
                          followup_draft="Subject: Hi\n\nBody" if followup != "Not Generated" else "")


@pytest.fixture
def empty_db(isolated_db: Path, monkeypatch) -> Path:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    db.init_db()
    return isolated_db


@pytest.fixture
def every_status(empty_db: Path) -> dict[str, int]:
    return {status: _lead(f"Lead {i}", status) for i, status in enumerate(QUEUED + NOT_QUEUED)}


# --------------------------------------------------------------------------------------------
# Pure queue selection and wording
# --------------------------------------------------------------------------------------------

def test_queue_selects_the_five_statuses_most_urgent_first() -> None:
    rows = [{"id": i, "followup_status": s} for i, s in
            enumerate(["Draft Ready", "Approved & Sent", "Approved", "Not Generated", "Sending",
                       "Send Failed", "Needs Review", None, "Draft Ready"])]
    queue = cc.approval_queue(rows)
    assert [r["followup_status"] for r in queue] == ["Needs Review", "Send Failed", "Sending",
                                                     "Approved", "Draft Ready", "Draft Ready"]
    assert [r["id"] for r in queue if r["followup_status"] == "Draft Ready"] == [0, 8]  # order kept
    assert set(cc.QUEUE_STATUSES) == set(QUEUED) and set(cc.QUEUE_STATUSES) <= set(db.FOLLOWUP_STATUSES)


def test_status_explanations_match_baseline_and_never_claim_delivery() -> None:
    assert cc.STATUS_MEANING == {
        "Draft Ready": "A follow-up draft is waiting for an admin to review and approve.",
        "Approved": "The follow-up is approved and waiting to be sent.",
        "Sending": "The system is processing the approved send. If it remains here, inspect "
                   "recovery status.",
        "Send Failed": "The previous send attempt failed. Review the draft and approve again "
                       "before retrying.",
        "Needs Review": "The previous send attempt has an uncertain outcome. Check the existing "
                        "recovery workflow before taking further action.",
    }
    assert set(cc.NEXT_STEP) == set(QUEUED)
    for text in [*cc.STATUS_MEANING.values(), *cc.NEXT_STEP.values()]:
        lowered = text.lower()
        for claim in ("delivered", "was sent", "received", "read by", "opened by"):
            assert claim not in lowered


def test_queue_rendering_makes_no_database_access(every_status) -> None:
    rows = db.get_lead_list()

    def script(rows):
        import sqlite3

        from app import command_center

        real_connect = sqlite3.connect

        def forbidden(*args, **kwargs):
            raise AssertionError("the approval queue must not query the database")

        sqlite3.connect = forbidden
        try:
            command_center._render_approval_queue(rows)
        finally:
            sqlite3.connect = real_connect

    at = AppTest.from_function(script, args=(rows,), default_timeout=30).run()
    assert not at.exception
    assert len([b for b in at.button if b.key and b.key.startswith("ap_open_")]) == 5


# --------------------------------------------------------------------------------------------
# Rendering inside the Command Center
# --------------------------------------------------------------------------------------------

def test_queue_shows_the_five_statuses_and_excludes_the_rest(every_status) -> None:
    at = _admin()
    assert not at.exception
    center = _center(at)
    buttons = [b for b in center.button if b.key and b.key.startswith("ap_open_")]
    assert sorted(int(b.key.removeprefix("ap_open_")) for b in buttons) == \
        sorted(every_status[s] for s in QUEUED)
    headings = [m.value for m in center.markdown]
    assert "#### Follow-up Approval Queue" in headings
    for status in QUEUED:
        assert f"**{status}**" in headings
    for status in NOT_QUEUED:
        assert f"**{status}**" not in headings
    captions = " ".join(c.value for c in center.caption)
    for status in QUEUED:
        assert cc.STATUS_MEANING[status] in captions and cc.NEXT_STEP[status] in captions


def test_queue_shows_no_contact_details_and_only_inspector_buttons(every_status) -> None:
    at = _admin()
    center = _center(at)
    shown = " ".join(str(e.value) for coll in (center.text, center.markdown, center.caption,
                                               center.info, center.success) for e in coll)
    assert "@x.example.com" not in shown and "+91 90000 12345" not in shown
    assert "Lead 0" in shown                       # name shown as literal text
    labels = {b.label for b in center.button}
    assert labels == {"Open in inspector"}
    assert not any(word in label.lower() for label in labels for word in ("approve", "send", "retry"))


def test_empty_state(empty_db: Path) -> None:
    _lead("Nothing pending", "Approved & Sent")
    at = _admin()
    center = _center(at)
    assert any(i.value == "No follow-ups currently need attention." for i in center.info)
    assert not [b for b in center.button if b.key and b.key.startswith("ap_open_")]


def test_open_in_inspector_preselects_the_existing_inspector(every_status) -> None:
    at = _admin()
    target = every_status["Send Failed"]
    assert at.selectbox(key="inspect_lead_id").value != target
    at.button(key=f"ap_open_{target}").click().run()
    assert not at.exception
    assert at.selectbox(key="inspect_lead_id").value == target          # existing widget key
    assert any("is selected in the Lead inspector" in s.value for s in _center(at).success)
    at.run()                                                             # message is one-shot
    assert not any("is selected in the Lead inspector" in s.value for s in _center(at).success)
    assert at.selectbox(key="inspect_lead_id").value == target          # selection persists


def test_queue_uses_rows_already_loaded_by_the_dashboard(every_status, monkeypatch) -> None:
    calls: list[int] = []
    real = db.get_lead_list
    monkeypatch.setattr(db, "get_lead_list", lambda: calls.append(1) or real())
    monkeypatch.setattr(db, "get_all_leads", lambda: (_ for _ in ()).throw(AssertionError()))
    at = _admin()
    assert not at.exception
    assert len(calls) == 1            # loaded once by the dashboard; the queue reuses those rows
    assert len([b for b in _center(at).button if b.key.startswith("ap_open_")]) == 5


def test_command_center_tables_tabs_and_workflow_keys_unchanged(every_status) -> None:
    db.log_activity("Status Changed", "x", lead_id=every_status["Draft Ready"])
    at = _admin()
    assert list(at.table[0].value.columns) == ["Reference", "Lead", "Service", "Tier", "Score",
                                               "Status", "Captured"]
    assert list(at.table[1].value.columns) == ["When", "Event", "Result", "Lead", "Logged as"]
    top = [t.label for t in at.tabs if t.label not in
           ("Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity")]
    assert top == ["Command Center", "Revenue Recovery", "📋 Leads", "🙋 Handoffs", "📜 Activity",
                   "Lead Intelligence", "Sales Pipeline", "Sales Analytics"]
    lead_id = at.selectbox(key="inspect_lead_id").value
    for key in (f"gen_followup_{lead_id}", f"approve_followup_{lead_id}", f"send_followup_{lead_id}"):
        assert at.button(key=key) is not None                           # still in the inspector
    assert list(at.dataframe[0].value.columns) == list(db.LEAD_LIST_COLUMNS)
