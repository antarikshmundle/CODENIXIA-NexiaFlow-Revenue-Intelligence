"""Tests for the SQLite layer: CRUD, migrations, atomicity, duplicates, follow-up workflow."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from app import database as db
from app.config import Config

LEAD_KWARGS = dict(
    name="Asha Verma", email="asha@acme.example.com", company="Acme", phone="+91 90000 00000",
    service_interest="Workflow & CRM Automation", budget_range="₹25,000 – ₹50,000",
    timeline="1 – 3 months", requirement_details="Automate HubSpot lead routing with Slack alerts.",
    lead_score="Warm", qualification_reason="Defined need, moderate budget.",
)
LEAD_ROW = {k: v for k, v in LEAD_KWARGS.items()}

PRE_PHASE_A_SCHEMA = """
CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL,
  company TEXT, phone TEXT, service_interest TEXT NOT NULL, budget_range TEXT, timeline TEXT,
  requirement_details TEXT, lead_score TEXT NOT NULL CHECK (lead_score IN ('Hot','Warm','Cold')),
  qualification_reason TEXT, status TEXT NOT NULL DEFAULT 'New', created_at TEXT NOT NULL);
CREATE TABLE activity_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER REFERENCES leads(id),
  event_type TEXT NOT NULL, description TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Success',
  created_at TEXT NOT NULL);
CREATE TABLE handoff_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, user_name TEXT NOT NULL,
  user_email TEXT NOT NULL, question TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Pending',
  created_at TEXT NOT NULL);
INSERT INTO leads (name,email,company,phone,service_interest,budget_range,timeline,requirement_details,
  lead_score,qualification_reason,status,created_at) VALUES ('Legacy Lead','legacy@x.com','OldCo','1',
  'Workflow & CRM Automation','Next month','Next month','Old text','Hot','Old AI reason','Contacted',
  '2026-11-01T10:00:00+00:00');
INSERT INTO activity_logs (lead_id,event_type,description,created_at) VALUES (1,'Lead Captured','legacy','2026-11-01T10:00:00+00:00');
INSERT INTO handoff_requests (user_name,user_email,question,status,created_at)
  VALUES ('Old User','old@x.com','Legacy question?','In Progress','2026-11-02T09:00:00+00:00');
"""


def _columns(path: Path, table: str) -> list[str]:
    with sqlite3.connect(path) as conn:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


# --------------------------------------------------------------------------------------------
# Schema & migrations
# --------------------------------------------------------------------------------------------

def test_init_db_creates_tables_and_all_extended_columns(isolated_db: Path) -> None:
    for table, column, _ in db._COLUMN_MIGRATIONS:
        assert column in _columns(isolated_db, table)


def test_legacy_database_migrates_without_data_loss(tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(PRE_PHASE_A_SCHEMA)
        before = {t: conn.execute(f"SELECT * FROM {t}").fetchall()
                  for t in ("leads", "activity_logs", "handoff_requests")}
    monkeypatch.setattr(Config, "DB_PATH", path)

    db.init_db()
    db.init_db()  # repeatable

    with sqlite3.connect(path) as conn:
        for table, rows in before.items():
            width = len(rows[0])
            assert [r[:width] for r in conn.execute(f"SELECT * FROM {table}")] == rows
    lead = db.get_all_leads()[0]
    assert lead["followup_status"] == "Not Generated"
    assert lead["reference_code"] == "" and lead["scoring_version"] == ""
    assert db.get_all_handoff_requests()[0]["lead_id"] is None
    assert db.seed_demo_data_if_empty() is False  # existing data is never reseeded
    assert len(db.get_all_leads()) == 1


def test_seed_only_into_empty_database(isolated_db: Path) -> None:
    assert db.seed_demo_data_if_empty() is True
    leads = db.get_all_leads()
    assert len(leads) == 3
    assert sorted(lead["lead_score"] for lead in leads) == ["Cold", "Hot", "Warm"]
    assert all(lead["scoring_version"] == "v2" and lead["reference_code"] for lead in leads)
    assert len(db.get_recent_activities(limit=100)) == 5
    assert len(db.get_all_handoff_requests()) == 1
    assert db.seed_demo_data_if_empty() is False
    assert len(db.get_all_leads()) == 3


# --------------------------------------------------------------------------------------------
# Leads
# --------------------------------------------------------------------------------------------

def test_insert_lead_backward_compatible_positional_call(isolated_db: Path) -> None:
    lead_id = db.insert_lead(*LEAD_KWARGS.values())
    lead = db.get_lead(lead_id)
    assert lead["status"] == "New" and lead["conversation_context"] == ""
    assert re.fullmatch(r"NXF-[A-Z2-9]{8}", lead["reference_code"])


def test_insert_lead_rejects_invalid_values(isolated_db: Path) -> None:
    with pytest.raises(ValueError, match="Invalid lead_score"):
        db.insert_lead(**{**LEAD_KWARGS, "lead_score": "Lukewarm"})
    with pytest.raises(ValueError, match="Invalid lead status"):
        db.insert_lead(**{**LEAD_KWARGS, "status": "Banana"})
    assert db.get_all_leads() == []


def test_update_lead_status_validates(isolated_db: Path) -> None:
    lead_id = db.insert_lead(**LEAD_KWARGS)
    assert db.update_lead_status(lead_id, "Contacted") is True
    assert db.get_lead(lead_id)["status"] == "Contacted"
    assert db.update_lead_status(9999, "Closed") is False
    with pytest.raises(ValueError):
        db.update_lead_status(lead_id, "Banana")
    assert db.get_lead(lead_id)["status"] == "Contacted"


def test_create_lead_is_atomic(isolated_db: Path) -> None:
    """If a required activity entry fails, the lead is rolled back too."""
    with pytest.raises(sqlite3.IntegrityError):
        db.create_lead(LEAD_ROW, activities=[("Lead Captured", "ok"), (None, "breaks NOT NULL")])
    assert db.get_all_leads() == []
    assert db.get_recent_activities() == []


def test_create_lead_detects_duplicate_submission(isolated_db: Path) -> None:
    first = db.create_lead(LEAD_ROW, [("Lead Captured", "Lead {ref} captured")])
    second = db.create_lead({**LEAD_ROW, "email": "ASHA@acme.example.com"}, [("Lead Captured", "x")])
    assert first[2] is True and second[2] is False
    assert second[:2] == first[:2]
    assert len(db.get_all_leads()) == 1
    assert db.get_recent_activities()[0]["description"] == f"Lead {first[1]} captured"


def test_duplicate_window_expires(isolated_db: Path) -> None:
    lead_id, _, _ = db.create_lead(LEAD_ROW, [])
    with sqlite3.connect(isolated_db) as conn:
        conn.execute("UPDATE leads SET created_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (lead_id,))
    assert db.create_lead(LEAD_ROW, [])[2] is True
    assert len(db.get_all_leads()) == 2


def test_reference_codes_are_random_and_non_sequential() -> None:
    codes = {db.new_reference_code() for _ in range(200)}
    assert len(codes) == 200
    assert all(re.fullmatch(r"NXF-[A-Z2-9]{8}", c) for c in codes)


# --------------------------------------------------------------------------------------------
# Follow-up workflow & drafts
# --------------------------------------------------------------------------------------------

def test_followup_approval_workflow(isolated_db: Path) -> None:
    lead_id = db.insert_lead(**LEAD_KWARGS)
    assert db.approve_followup(lead_id) is False           # nothing to approve yet
    assert db.claim_followup_send(lead_id) is False         # not approved
    assert db.save_followup_draft(lead_id, "Subject: Hi\n\nBody") is True
    assert db.get_lead(lead_id)["followup_status"] == "Draft Ready"
    assert db.approve_followup(lead_id) is True
    assert db.claim_followup_send(lead_id) is True
    assert db.claim_followup_send(lead_id) is False         # double click can't send twice
    assert db.save_followup_draft(lead_id, "edit while sending") is False
    db.update_followup_status(lead_id, "Send Failed")
    assert db.approve_followup(lead_id) is True             # retry requires re-approval


def test_editing_an_approved_draft_resets_approval(isolated_db: Path) -> None:
    lead_id = db.insert_lead(**LEAD_KWARGS)
    db.save_followup_draft(lead_id, "v1")
    db.approve_followup(lead_id)
    db.save_followup_draft(lead_id, "v2")
    assert db.get_lead(lead_id)["followup_status"] == "Draft Ready"
    assert db.claim_followup_send(lead_id) is False


def test_empty_draft_cannot_be_approved(isolated_db: Path) -> None:
    lead_id = db.insert_lead(**LEAD_KWARGS)
    db.save_followup_draft(lead_id, "   ")
    assert db.approve_followup(lead_id) is False


def test_draft_helpers_and_status_validation(isolated_db: Path) -> None:
    lead_id = db.insert_lead(**LEAD_KWARGS)
    assert db.update_proposal_draft(lead_id, "Proposal v1") is True
    assert db.update_lead_drafts(lead_id, "P2", "F2") is True
    lead = db.get_lead(lead_id)
    assert (lead["proposal_draft"], lead["followup_draft"], lead["followup_status"]) == \
        ("P2", "F2", "Draft Ready")
    assert db.update_followup_status(lead_id, "Approved", updated_draft="F3") is True
    with pytest.raises(ValueError):
        db.update_followup_status(lead_id, "Sent")
    assert db.update_proposal_draft(9999, "x") is False


# --------------------------------------------------------------------------------------------
# Activity & handoffs
# --------------------------------------------------------------------------------------------

def test_log_activity_and_limits(isolated_db: Path) -> None:
    lead_id = db.insert_lead(**LEAD_KWARGS)
    ids = [db.log_activity("Test", f"event {i}", lead_id=lead_id) for i in range(5)]
    system_id = db.log_activity("System", "no lead", status="Skipped")
    assert [a["id"] for a in db.get_recent_activities(limit=3)] == [system_id, ids[4], ids[3]]
    assert len(db.get_lead_activities(lead_id)) == 5


def test_handoff_with_context_and_lead_link(isolated_db: Path) -> None:
    lead_id = db.insert_lead(**LEAD_KWARGS)
    hid, ref = db.create_handoff("Ravi", "ravi@x.example.com", "On-prem?", "Wants on-prem.",
                                 '{"transcript": []}', "On-premise request", lead_id)
    h = db.get_handoff(hid)
    assert (h["reference_code"], h["lead_id"], h["reason"], h["status"]) == \
        (ref, lead_id, "On-premise request", "Pending")
    assert h["conversation_summary"] == "Wants on-prem."
    assert db.get_recent_activities(1)[0]["event_type"] == "Human Handoff"
    # backward-compatible 3-argument insert still works
    assert db.get_handoff(db.insert_handoff_request("A", "a@x.example.com", "Q?"))["reference_code"]


def test_update_handoff_status_validates(isolated_db: Path) -> None:
    hid = db.insert_handoff_request("Ravi", "ravi@x.example.com", "Q")
    assert db.update_handoff_status(hid, "Resolved") is True
    assert db.update_handoff_status(9999, "Resolved") is False
    with pytest.raises(ValueError, match="Invalid handoff status"):
        db.update_handoff_status(hid, "Done")
