"""Phase 4D: KPI tooltips and the Command Center relation note explain how related counts differ
— labels, order, values and calculations are unchanged."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import admin_view as av
from app import command_center as cc
from app import database as db
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

TOP_ROW = ["Total Leads", "🔥 Hot Leads", "🌤️ Warm Leads", "❄️ Cold Leads", "Pending Handoffs",
           "Follow-ups to Approve"]
CC_CARDS = ["Total Leads", "Qualified Leads", "Hot Opportunities", "Pending Approvals",
            "Open Handoffs"]


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _metrics(at: AppTest) -> list[tuple[str, str, str]]:
    return [(m.label, m.value, m.proto.help) for m in at.metric]


@pytest.fixture
def mixed(isolated_db: Path, monkeypatch) -> Path:
    """Every follow-up status, every tier, and handoffs in every status."""
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    db.init_db()
    tiers = ("Hot", "Warm", "Cold")
    for i, status in enumerate(db.FOLLOWUP_STATUSES):
        db.insert_lead(f"L{i}", f"l{i}@x.example.com", "Co", "", "Workflow & CRM Automation", "",
                       "", "Requirements.", tiers[i % 3], "r",
                       status="Closed" if i == 0 else "Contacted", followup_status=status,
                       followup_draft="" if status == "Not Generated" else "Subject: x\n\ny")
    for i, status in enumerate(("Pending", "Pending", "In Progress", "Resolved")):
        hid, _ = db.create_handoff(f"U{i}", f"u{i}@x.example.com", "Q?", "", "", "r")
        db.update_handoff_status(hid, status)
    return isolated_db


# --------------------------------------------------------------------------------------------
# Wording matches the source-verified definitions
# --------------------------------------------------------------------------------------------

def test_follow_ups_to_approve_and_pending_approvals_are_explained() -> None:
    top = av.KPI_HELP["Follow-ups to Approve"]
    assert "'Draft Ready' only" in top and "'Send Failed'" in top and "fresh approval" in top
    card = cc.CC_KPI_HELP["Pending Approvals"]
    assert "'Draft Ready'" in card and "'Send Failed'" in card and "fresh approval" in card
    assert "'Follow-ups to Approve' in the row above counts 'Draft Ready' only" in card


def test_pending_and_open_handoffs_are_explained() -> None:
    assert "'Pending' only" in av.KPI_HELP["Pending Handoffs"]
    assert "'In Progress'" in av.KPI_HELP["Pending Handoffs"]
    card = cc.CC_KPI_HELP["Open Handoffs"]
    assert "'Pending' plus 'In Progress'" in card and "no longer awaiting initial pickup" in card


def test_both_total_leads_are_the_same_count() -> None:
    assert "same count" in av.KPI_HELP["Total Leads"]
    assert "same count" in cc.CC_KPI_HELP["Total Leads"]


def test_hot_leads_and_hot_opportunities_are_the_same_population() -> None:
    assert "same leads" in av.KPI_HELP["🔥 Hot Leads"]
    assert "same set of leads" in cc.CC_KPI_HELP["Hot Opportunities"]


def test_relation_note_is_accurate_and_concise() -> None:
    note = cc.KPI_RELATION_NOTE
    assert "by design" in note and "inconsistent" not in note.lower() and len(note) < 260


# --------------------------------------------------------------------------------------------
# Rendered: tooltips attached, labels / order / values unchanged
# --------------------------------------------------------------------------------------------

def test_rendered_tooltips_labels_order_and_values(mixed) -> None:
    at = _admin()
    assert not at.exception
    rendered = _metrics(at)
    top, cards = rendered[:6], rendered[6:11]
    assert [label for label, _, _ in top] == TOP_ROW                          # unchanged order
    assert [label for label, _, _ in cards] == CC_CARDS
    for label, _, help_text in top:
        assert help_text == av.KPI_HELP[label]
    for label, _, help_text in cards:
        assert help_text == cc.CC_KPI_HELP[label]

    legacy = db.get_dashboard_kpis()                                          # same query path
    assert [value for _, value, _ in top] == [str(legacy[k]) for k in (
        "total_leads", "hot_leads", "warm_leads", "cold_leads", "pending_handoffs",
        "followups_to_approve")]
    current = db.get_command_center_kpis()
    assert [value for _, value, _ in cards] == [str(current[k]) for k in (
        "total_leads", "qualified_leads", "hot_leads", "pending_approvals", "open_handoffs")]

    # The documented relationships hold on real data.
    assert legacy["total_leads"] == current["total_leads"] == 7
    assert legacy["hot_leads"] == current["hot_leads"]
    assert legacy["followups_to_approve"] == 1 and current["pending_approvals"] == 2
    assert legacy["pending_handoffs"] == 2 and current["open_handoffs"] == 3
    center = next(t for t in at.tabs if t.label == "Command Center")
    assert cc.KPI_RELATION_NOTE in [c.value for c in center.caption]


def test_queue_tables_tabs_and_subtabs_intact(mixed) -> None:
    db.log_activity("Status Changed", "x", lead_id=1)
    at = _admin()
    center = next(t for t in at.tabs if t.label == "Command Center")
    assert "#### Follow-up Approval Queue" in [m.value for m in center.markdown]
    assert len([b for b in center.button if b.key and b.key.startswith("ap_open_")]) == 5
    assert list(at.table[0].value.columns)[0] == "Reference"
    assert list(at.table[1].value.columns)[0] == "When"
    assert list(at.dataframe[0].value.columns) == list(db.LEAD_LIST_COLUMNS)
    labels = [t.label for t in at.tabs]
    sub = ["Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity"]
    assert [x for x in labels if x not in sub] == ["Command Center", "Revenue Recovery",
                                                   "📋 Leads", "🙋 Handoffs", "📜 Activity",
                                                   "Lead Intelligence", "Sales Pipeline", "Sales Analytics"]
    assert [x for x in labels if x in sub] == sub
