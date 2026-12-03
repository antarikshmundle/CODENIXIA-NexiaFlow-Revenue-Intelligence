"""Phase 4C.1: the follow-up and proposal editors keep each lead's stored draft across lead
switches (Streamlit discards an unrendered widget's state); an empty editor can never come from
lost state, and deleting a draft still requires an explicit Save."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

DRAFTS = {"A": ("Subject: A\n\nAlpha follow-up body", "PROPOSAL A text"),
          "B": ("Subject: B\n\nBeta follow-up body", "PROPOSAL B text"),
          "C": ("", "")}


@pytest.fixture
def leads(isolated_db: Path, monkeypatch) -> dict[str, int]:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    db.init_db()
    return {name: db.insert_lead(
        f"Lead {name}", f"{name.lower()}@x.example.com", "Co", "", "Workflow & CRM Automation", "",
        "", "Requirements.", "Warm", "r", status="Contacted", proposal_draft=proposal,
        followup_draft=followup, followup_status="Draft Ready" if followup else "Not Generated")
        for name, (followup, proposal) in DRAFTS.items()}


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _open(at: AppTest, lead_id: int) -> None:
    at.selectbox(key="inspect_lead_id").set_value(lead_id).run()
    assert not at.exception


def _followup(at, lead_id):
    return at.text_area(key=f"followup_edit_{lead_id}")


def _proposal(at, lead_id):
    return at.text_area(key=f"proposal_edit_{lead_id}")


def _stored(lead_id: int) -> tuple[str, str]:
    lead = db.get_lead(lead_id)
    return lead["followup_draft"], lead["proposal_draft"]


# --------------------------------------------------------------------------------------------
# Restoration across lead switches
# --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("editor, save_key, index", [
    (_followup, "save_followup_{}", 0), (_proposal, "save_proposal_{}", 1)])
def test_a_b_a_restores_each_leads_stored_text(leads, editor, save_key, index) -> None:
    at = _admin()
    for name in ("A", "B", "A", "B", "A"):
        _open(at, leads[name])
        assert editor(at, leads[name]).value == DRAFTS[name][index]      # never another lead's text
        assert at.button(key=save_key.format(leads[name])).disabled      # nothing looks edited


def test_lead_without_drafts_inherits_nothing_and_does_not_disturb_others(leads) -> None:
    at = _admin()
    for name in ("A", "C", "A", "C"):
        _open(at, leads[name])
        if name == "C":
            with pytest.raises(KeyError):
                _followup(at, leads["C"])                                # no editor at all
            with pytest.raises(KeyError):
                _proposal(at, leads["C"])
            assert any(i.value == "No follow-up draft yet." for i in at.info)
        else:
            assert _followup(at, leads["A"]).value == DRAFTS["A"][0]
            assert _proposal(at, leads["A"]).value == DRAFTS["A"][1]


def test_unsaved_edits_are_discarded_safely_on_switch(leads) -> None:
    at = _admin()
    _open(at, leads["A"])
    _followup(at, leads["A"]).input("Subject: A\n\nUNSAVED").run()
    _proposal(at, leads["A"]).input("PROPOSAL UNSAVED").run()
    assert not at.button(key=f"save_followup_{leads['A']}").disabled     # edits are live here
    _open(at, leads["B"])
    _open(at, leads["A"])
    assert _followup(at, leads["A"]).value == DRAFTS["A"][0]             # stored text, not blank
    assert _proposal(at, leads["A"]).value == DRAFTS["A"][1]
    assert at.button(key=f"save_followup_{leads['A']}").disabled
    assert at.button(key=f"save_proposal_{leads['A']}").disabled
    assert _stored(leads["A"]) == DRAFTS["A"]                            # nothing written


def test_no_accidental_empty_overwrite_after_switching(leads) -> None:
    at = _admin()
    for name in ("A", "B", "A"):
        _open(at, leads[name])
    assert _followup(at, leads["A"]).value != ""
    assert at.button(key=f"save_followup_{leads['A']}").disabled
    assert at.button(key=f"save_proposal_{leads['A']}").disabled
    at.run()
    assert _stored(leads["A"]) == DRAFTS["A"] and _stored(leads["B"]) == DRAFTS["B"]


# --------------------------------------------------------------------------------------------
# Deliberate edits and deletions still work
# --------------------------------------------------------------------------------------------

def test_intentional_edit_saves_and_resets_approval(leads) -> None:
    at = _admin()
    _open(at, leads["A"])
    _followup(at, leads["A"]).input("Subject: A\n\nNew wording").run()
    at.button(key=f"save_followup_{leads['A']}").click().run()
    assert db.get_lead(leads["A"])["followup_draft"] == "Subject: A\n\nNew wording"
    assert db.get_lead(leads["A"])["followup_status"] == "Draft Ready"
    assert _followup(at, leads["A"]).value == "Subject: A\n\nNew wording"
    _proposal(at, leads["A"]).input("PROPOSAL A revised").run()
    at.button(key=f"save_proposal_{leads['A']}").click().run()
    assert db.get_lead(leads["A"])["proposal_draft"] == "PROPOSAL A revised"
    assert _stored(leads["B"]) == DRAFTS["B"]                            # other lead untouched


def test_deliberate_deletion_is_kept_until_explicitly_saved(leads) -> None:
    at = _admin()
    _open(at, leads["A"])
    _followup(at, leads["A"]).input("").run()                            # admin clears the text
    assert _followup(at, leads["A"]).value == ""                         # not re-seeded on rerun
    at.run()
    assert _followup(at, leads["A"]).value == ""
    assert not at.button(key=f"save_followup_{leads['A']}").disabled    # a real, saveable edit
    assert at.button(key=f"approve_followup_{leads['A']}").disabled      # unsaved: cannot approve
    assert _stored(leads["A"])[0] == DRAFTS["A"][0]                      # nothing written yet
    at.button(key=f"save_followup_{leads['A']}").click().run()           # explicit action
    assert db.get_lead(leads["A"])["followup_draft"] == ""
    assert any(i.value == "No follow-up draft yet." for i in at.info)


def test_cleared_but_unsaved_editor_is_restored_after_switching(leads) -> None:
    at = _admin()
    _open(at, leads["A"])
    _proposal(at, leads["A"]).input("").run()
    _open(at, leads["B"])
    _open(at, leads["A"])
    assert _proposal(at, leads["A"]).value == DRAFTS["A"][1]
    assert _stored(leads["A"]) == DRAFTS["A"]


# --------------------------------------------------------------------------------------------
# Keys and dirty-state behaviour unchanged
# --------------------------------------------------------------------------------------------

def test_editor_keys_and_source_markers_unchanged(leads) -> None:
    at = _admin()
    _open(at, leads["A"])
    lead_id = leads["A"]
    assert _followup(at, lead_id) is not None and _proposal(at, lead_id) is not None
    assert at.session_state[f"followup_edit_{lead_id}__source"] == DRAFTS["A"][0]
    assert at.session_state[f"proposal_edit_{lead_id}__source"] == DRAFTS["A"][1]


def test_dirty_state_and_buttons_after_switching(leads) -> None:
    at = _admin()
    for name in ("A", "B", "A"):
        _open(at, leads[name])
    lead_id = leads["A"]
    assert at.button(key=f"save_followup_{lead_id}").disabled           # clean after return
    assert not at.button(key=f"approve_followup_{lead_id}").disabled    # Draft Ready + clean
    assert not any("unsaved edits" in c.value for c in at.caption)
    _followup(at, lead_id).input("Subject: A\n\nchanged").run()
    assert not at.button(key=f"save_followup_{lead_id}").disabled
    assert at.button(key=f"approve_followup_{lead_id}").disabled
    assert any("unsaved edits" in c.value for c in at.caption)
