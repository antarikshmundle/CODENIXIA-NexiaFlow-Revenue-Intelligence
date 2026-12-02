"""P1-B: the admin dashboard loads a lightweight lead list and SQL-computed KPIs; full lead
records (transcripts, drafts) are loaded only for the lead opened in the inspector."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

HEAVY_FIELDS = {"conversation_context", "conversation_summary", "proposal_draft",
                "followup_draft", "requirement_details", "qualification_reason",
                "followup_message_id", "email", "phone"}


def _add_lead(name: str, tier: str, status: str = "New", followup: str = "Not Generated",
              transcript: str = "") -> int:
    lead_id = db.insert_lead(name, f"{name.lower()}@x.example.com", "Co", "+91 90000 00000",
                             "Workflow & CRM Automation", "", "", f"Requirements of {name}.",
                             tier, "reason", status=status, conversation_context=transcript,
                             followup_status=followup)
    return lead_id


@pytest.fixture
def mixed(isolated_db: Path) -> Path:
    """Demo data plus leads covering every tier, pipeline status and follow-up status."""
    db.seed_demo_data_if_empty()
    big = '{"transcript": [' + ", ".join(['{"role": "user", "content": "' + "x" * 200 + '"}'] * 40) + "]}"
    for i, (tier, status, followup) in enumerate([
        ("Hot", "Qualified", "Draft Ready"), ("Hot", "Closed", "Approved"),
        ("Warm", "Contacted", "Draft Ready"), ("Cold", "New", "Approved & Sent"),
        ("Cold", "Closed", "Needs Review"), ("Warm", "New", "Not Generated"),
    ]):
        _add_lead(f"Lead{i}", tier, status, followup, transcript=big)
    db.create_handoff("A", "a@x.example.com", "Q1", "", "", "reason")
    hid, _ = db.create_handoff("B", "b@x.example.com", "Q2", "", "", "reason")
    db.update_handoff_status(hid, "Resolved")
    return isolated_db


def _legacy_kpis() -> dict[str, int]:
    """The previous Python computation over full rows, used as the reference."""
    leads, handoffs = db.get_all_leads(), db.get_all_handoff_requests()
    tiers = [lead["lead_score"] for lead in leads]
    return {"total_leads": len(leads), "hot_leads": tiers.count("Hot"),
            "warm_leads": tiers.count("Warm"), "cold_leads": tiers.count("Cold"),
            "followups_to_approve": sum(l["followup_status"] == "Draft Ready" for l in leads),
            "pending_handoffs": sum(h["status"] == "Pending" for h in handoffs)}


# --------------------------------------------------------------------------------------------
# Queries
# --------------------------------------------------------------------------------------------

def test_list_returns_only_the_required_columns(mixed: Path) -> None:
    rows = db.get_lead_list()
    assert rows and all(tuple(row) == db.LEAD_LIST_COLUMNS for row in rows)
    assert not HEAVY_FIELDS & set(rows[0])


def test_list_query_never_reads_heavy_fields(mixed: Path, monkeypatch) -> None:
    statements: list[str] = []
    real_connect = sqlite3.connect

    def connect(*a, **k):
        conn = real_connect(*a, **k)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)
    db.get_lead_list()
    query = next(s for s in statements if s.lstrip().upper().startswith("SELECT"))
    assert "*" not in query
    assert not any(field in query for field in HEAVY_FIELDS)


def test_list_keeps_newest_first_order_and_all_leads(mixed: Path) -> None:
    ids = [row["id"] for row in db.get_lead_list()]
    assert ids == [lead["id"] for lead in db.get_all_leads()]
    assert ids == sorted(ids, reverse=True)


def test_kpis_match_the_previous_implementation(mixed: Path) -> None:
    kpis = db.get_dashboard_kpis()
    assert kpis == _legacy_kpis()
    assert kpis == {"total_leads": 9, "hot_leads": 3, "warm_leads": 3, "cold_leads": 3,
                    "followups_to_approve": 2, "pending_handoffs": 2}


def test_kpis_on_an_empty_database(isolated_db: Path) -> None:
    assert db.get_lead_list() == []
    assert db.get_dashboard_kpis() == {"total_leads": 0, "hot_leads": 0, "warm_leads": 0,
                                       "cold_leads": 0, "followups_to_approve": 0,
                                       "pending_handoffs": 0}


# --------------------------------------------------------------------------------------------
# Admin UI
# --------------------------------------------------------------------------------------------

def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


def test_dashboard_never_loads_all_full_leads(mixed: Path, monkeypatch) -> None:
    def forbidden():
        raise AssertionError("admin dashboard must not load every full lead")

    monkeypatch.setattr(db, "get_all_leads", forbidden)
    at = _admin()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert (metrics["Total Leads"], metrics["🔥 Hot Leads"], metrics["Pending Handoffs"],
            metrics["Follow-ups to Approve"]) == ("9", "3", "2", "2")
    assert list(at.dataframe[0].value.columns) == list(db.LEAD_LIST_COLUMNS)


def test_inspector_loads_the_full_record_for_any_selected_lead(mixed: Path, monkeypatch) -> None:
    loaded: list[int] = []
    real_get_lead = db.get_lead
    monkeypatch.setattr(db, "get_lead", lambda lead_id: loaded.append(lead_id) or real_get_lead(lead_id))
    at = _admin()
    for lead in db.get_lead_list():
        loaded.clear()
        at.selectbox(key="inspect_lead_id").set_value(lead["id"]).run()
        assert lead["id"] in loaded                                   # full record fetched
        full = real_get_lead(lead["id"])
        texts = " ".join(t.value for t in at.text)
        assert full["email"] in texts and full["requirement_details"] in texts
    assert not at.exception


def test_inspector_handles_a_lead_deleted_after_listing(mixed: Path, monkeypatch) -> None:
    at = _admin()
    monkeypatch.setattr(db, "get_lead", lambda lead_id: None)
    at.selectbox(key="inspect_lead_id").set_value(db.get_lead_list()[-1]["id"]).run()
    assert any("no longer available" in w.value for w in at.warning) and not at.exception


def test_status_update_still_reflected_in_list_and_kpis(mixed: Path) -> None:
    at = _admin()
    lead_id = at.selectbox(key="inspect_lead_id").value
    next(s for s in at.selectbox if s.label == "Pipeline status").set_value("Closed")
    next(b for b in at.button if b.label == "Update status").click().run()
    row = next(r for r in db.get_lead_list() if r["id"] == lead_id)
    assert row["status"] == "Closed"
    assert at.dataframe[0].value.set_index("id").loc[lead_id, "status"] == "Closed"


def test_empty_database_dashboard(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    at = _admin()
    assert {m.label: m.value for m in at.metric}["Total Leads"] == "0"
    assert any("No leads captured yet" in c.value for c in at.caption) and not at.exception
