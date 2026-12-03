"""Phase 4C: persistent follow-up status explanations, the regenerate-after-send warning, and
disabled-button explanations — text only; keys, handlers and disabled conditions unchanged."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import admin_view as av
from app import database as db
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

LOCKED = ("Sending", "Needs Review")


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _followup_tab(at: AppTest):
    return next(t for t in at.tabs if t.label == "Follow-up")


def _texts(tab) -> str:
    return "\n".join(str(e.value) for coll in (tab.caption, tab.warning, tab.info, tab.markdown)
                     for e in coll)


@pytest.fixture
def leads(isolated_db: Path, monkeypatch) -> dict[str, int]:
    """One lead per follow-up status ('Sending' has no start time, so it counts as stale)."""
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    db.init_db()
    return {status: db.insert_lead(
        f"Lead {i}", f"lead{i}@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
        "Requirements.", "Warm", "reason", status="Contacted", followup_status=status,
        followup_draft="" if status == "Not Generated" else "Subject: Hi\n\nBody")
        for i, status in enumerate(db.FOLLOWUP_STATUSES)}


def _open(at: AppTest, lead_id: int):
    at.selectbox(key="inspect_lead_id").set_value(lead_id).run()
    assert not at.exception
    return _followup_tab(at)


# --------------------------------------------------------------------------------------------
# Status explanations
# --------------------------------------------------------------------------------------------

def test_every_status_has_the_approved_explanation() -> None:
    assert set(av.FOLLOWUP_STATUS_MEANING) == set(db.FOLLOWUP_STATUSES)
    assert av.FOLLOWUP_STATUS_MEANING == {
        "Not Generated": "No follow-up draft has been created yet.",
        "Draft Ready": "A draft is waiting for an admin to review and approve.",
        "Approved": "The draft is approved and waiting to be sent.",
        "Sending": "The system is processing the approved send. If it remains here, inspect "
                   "recovery status.",
        "Approved & Sent": "The SMTP server accepted the email submission. This does not confirm "
                           "delivery or that the recipient read it.",
        "Send Failed": "The previous send attempt failed. Review the draft and approve again "
                       "before retrying.",
        "Needs Review": "The previous send attempt has an uncertain outcome. Check the recovery "
                        "workflow before taking further action.",
    }
    for status, text in av.FOLLOWUP_STATUS_MEANING.items():
        assert "was delivered" not in text.lower() and "has been read" not in text.lower()


def test_every_status_explanation_is_rendered(leads) -> None:
    at = _admin()
    for status, lead_id in leads.items():
        tab = _open(at, lead_id)
        assert f"**Follow-up status:** `{status}`" in [m.value for m in tab.markdown]
        assert av.FOLLOWUP_STATUS_MEANING[status] in [c.value for c in tab.caption]


def test_send_failed_explanation_persists_across_reruns(leads) -> None:
    at = _admin()
    tab = _open(at, leads["Send Failed"])
    assert av.FOLLOWUP_STATUS_MEANING["Send Failed"] in _texts(tab)
    at.run()
    assert av.FOLLOWUP_STATUS_MEANING["Send Failed"] in _texts(_followup_tab(at))
    fresh = _admin()                                   # a later visit in a new session
    assert av.FOLLOWUP_STATUS_MEANING["Send Failed"] in _texts(_open(fresh, leads["Send Failed"]))


def test_approved_and_sent_distinguishes_acceptance_from_delivery(leads) -> None:
    at = _admin()
    text = _texts(_open(at, leads["Approved & Sent"]))
    assert "SMTP server accepted the email submission" in text
    assert "does not confirm delivery or that the recipient read it" in text


# --------------------------------------------------------------------------------------------
# Regeneration warning
# --------------------------------------------------------------------------------------------

def test_regeneration_warning_only_for_approved_and_sent(leads) -> None:
    at = _admin()
    for status, lead_id in leads.items():
        warnings = [w.value for w in _open(at, lead_id).warning]
        assert (av.REGENERATE_AFTER_SEND_WARNING in warnings) is (status == "Approved & Sent")
        assert at.button(key=f"gen_followup_{lead_id}").disabled is (status in LOCKED)


def test_regeneration_warning_explains_another_email() -> None:
    text = av.REGENERATE_AFTER_SEND_WARNING.lower()
    assert "new approval and send cycle" in text
    assert "email the same customer again" in text
    assert "only if another follow-up is intentional" in text


# --------------------------------------------------------------------------------------------
# Disabled-button explanations follow the existing conditions exactly
# --------------------------------------------------------------------------------------------

def _expected_disabled(status: str, dirty: bool) -> dict[str, bool]:
    locked = status in LOCKED                       # copied from the existing disabled= args
    return {"generate": locked, "save": not dirty or locked,
            "approve": dirty or status not in ("Draft Ready", "Send Failed"),
            "send": dirty or status != "Approved"}


@pytest.mark.parametrize("status", db.FOLLOWUP_STATUSES)
@pytest.mark.parametrize("dirty", [False, True])
def test_reason_exists_exactly_when_the_condition_disables(status, dirty) -> None:
    reasons = av._followup_disabled_reasons(status, dirty, status in LOCKED)
    for control, disabled in _expected_disabled(status, dirty).items():
        if control == "generate" and dirty:
            continue                                 # generate ignores unsaved edits
        assert (reasons[control] is not None) is disabled, (control, status, dirty)


def test_disabled_states_and_adjacent_reasons_in_the_ui(leads) -> None:
    # A fresh session per lead: revisiting a lead in one session hits a pre-existing editor
    # issue (`_synced_editor` re-renders empty), which is reported separately, not tested here.
    keys = {"generate": "gen_followup_{}", "save": "save_followup_{}",
            "approve": "approve_followup_{}", "send": "send_followup_{}"}
    for status, lead_id in leads.items():
        if status == "Not Generated":
            continue                                 # no draft: only Generate is rendered
        for make_dirty in (False, True):
            at = _admin()
            _open(at, lead_id)
            if make_dirty:
                at.text_area(key=f"followup_edit_{lead_id}").input("Subject: X\n\nEdited").run()
            dirty = at.text_area(key=f"followup_edit_{lead_id}").value != "Subject: Hi\n\nBody"
            assert dirty is make_dirty
            captions = [c.value for c in _followup_tab(at).caption]
            expected = _expected_disabled(status, dirty)
            reasons = av._followup_disabled_reasons(status, dirty, status in LOCKED)
            for control, key in keys.items():
                assert at.button(key=key.format(lead_id)).disabled is expected[control],                     (control, status, dirty)
                if expected[control]:
                    assert reasons[control] in captions, (control, status, dirty)
                else:
                    assert reasons[control] is None or control == "generate"


def test_recovery_confirmation_reasons(leads) -> None:
    at = _admin()
    tab = _open(at, leads["Sending"])               # no start time → stale → recovery shown
    assert at.button(key=f"recover_followup_{leads['Sending']}").disabled
    assert "Tick the confirmation above to enable 'Mark for manual review'." in \
        [c.value for c in tab.caption]
    at.checkbox(key=f"confirm_recover_{leads['Sending']}").check().run()
    assert not at.button(key=f"recover_followup_{leads['Sending']}").disabled
    assert "Tick the confirmation above" not in _texts(_followup_tab(at))

    tab = _open(at, leads["Needs Review"])
    assert at.button(key=f"review_delivered_{leads['Needs Review']}").disabled
    assert "Tick the mailbox-check confirmation above to enable these buttons." in \
        [c.value for c in tab.caption]


def test_existing_controls_labels_and_keys_unchanged(leads) -> None:
    at = _admin()
    lead_id = leads["Draft Ready"]
    _open(at, lead_id)
    labels = {at.button(key=f"{name}_{lead_id}").label for name in
              ("gen_followup", "save_followup", "approve_followup", "send_followup")}
    assert labels == {"✨ Generate follow-up draft", "💾 Save edits", "✅ Approve draft",
                      "📤 Send approved email"}
    assert at.selectbox(key=f"scenario_{lead_id}") is not None
    assert at.text_area(key=f"followup_edit_{lead_id}") is not None
    top = [t.label for t in at.tabs]
    assert [x for x in top if x in ("Qualification", "Details & conversation", "Proposal",
                                    "Follow-up", "Activity")] == \
        ["Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity"]
