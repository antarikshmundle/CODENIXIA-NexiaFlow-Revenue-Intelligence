"""Phase 2: Admin Command Center — grounded KPIs, priority shortlist, recent activity, and
non-regression of the existing admin tabs and sidebar navigation."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import command_center as cc
from app import database as db
from app.ui_common import VIEWS
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

EXISTING_TABS = ["📋 Leads", "🙋 Handoffs", "📜 Activity"]
INSPECTOR_TABS = ["Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity"]


def _lead(name: str, tier: str = "Warm", status: str = "New", followup: str = "Not Generated",
          score: int | None = None, created: str | None = None, proposal: str = "") -> int:
    lead_id = db.insert_lead(name, f"{name.lower()}@x.example.com", "Co", "", "Workflow & CRM Automation",
                             "", "", "Requirements.", tier, "reason", status=status,
                             followup_status=followup, proposal_draft=proposal,
                             followup_draft="Subject: Hi\n\nBody" if followup != "Not Generated" else "")
    with db._transaction() as conn:  # test-only: set fields insert_lead does not take
        conn.execute("UPDATE leads SET score_total = ?, created_at = COALESCE(?, created_at) "
                     "WHERE id = ?", (score, created, lead_id))
    return lead_id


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


# --------------------------------------------------------------------------------------------
# KPIs
# --------------------------------------------------------------------------------------------

def test_total_leads_counts_every_lead(empty_db: Path) -> None:
    for i, tier in enumerate(["Hot", "Warm", "Cold", "Cold"]):
        _lead(f"L{i}", tier, status="Closed" if i == 0 else "New")
    assert db.get_command_center_kpis()["total_leads"] == 4


def test_qualified_uses_the_status_field_only(empty_db: Path) -> None:
    _lead("A", "Cold", status="Qualified")
    _lead("B", "Hot", status="Qualified")
    _lead("C", "Hot", status="Contacted")   # Hot but not Qualified
    _lead("D", "Warm", status="Closed")
    assert db.get_command_center_kpis()["qualified_leads"] == 2


def test_hot_uses_the_lead_score_field_only(empty_db: Path) -> None:
    _lead("A", "Hot", status="New")
    _lead("B", "Hot", status="Closed")       # tier is what counts, as specified
    _lead("C", "Warm", status="Qualified", score=99)
    assert db.get_command_center_kpis()["hot_leads"] == 2


def test_pending_approvals_counts_each_lead_once(empty_db: Path) -> None:
    for i, state in enumerate(db.FOLLOWUP_STATUSES):
        _lead(f"F{i}", "Hot", followup=state, proposal="Draft proposal")  # proposals: no approval state
    _lead("Extra", "Warm", followup="Draft Ready")
    kpis = db.get_command_center_kpis()
    assert kpis["drafts_awaiting_approval"] == 2          # two 'Draft Ready'
    assert kpis["failed_sends_awaiting_reapproval"] == 1  # one 'Send Failed'
    assert kpis["pending_approvals"] == 3
    # Exactly the leads the approve action can act on — no more, no less.
    approvable = [lead for lead in db.get_lead_list()
                  if lead["followup_status"] in ("Draft Ready", "Send Failed")]
    assert kpis["pending_approvals"] == len(approvable)


def test_pending_approvals_drop_after_approval(empty_db: Path) -> None:
    lead_id = _lead("A", followup="Draft Ready")
    assert db.get_command_center_kpis()["pending_approvals"] == 1
    assert db.approve_followup(lead_id)
    assert db.get_command_center_kpis()["pending_approvals"] == 0


def test_open_handoffs_are_pending_or_in_progress(empty_db: Path) -> None:
    ids = [db.create_handoff(f"U{i}", f"u{i}@x.example.com", "Q?", "", "", "r")[0] for i in range(3)]
    db.update_handoff_status(ids[1], "In Progress")
    db.update_handoff_status(ids[2], "Resolved")
    assert db.get_command_center_kpis()["open_handoffs"] == 2


def test_kpis_on_an_empty_database(empty_db: Path) -> None:
    assert db.get_command_center_kpis() == {
        "total_leads": 0, "qualified_leads": 0, "hot_leads": 0, "drafts_awaiting_approval": 0,
        "failed_sends_awaiting_reapproval": 0, "open_handoffs": 0, "pending_approvals": 0}


def test_kpis_use_one_aggregate_query_and_existing_helper_is_unchanged(empty_db: Path,
                                                                       monkeypatch) -> None:
    _lead("A", "Hot", followup="Draft Ready")
    statements: list[str] = []
    real_connect = sqlite3.connect

    def connect(*a, **k):
        conn = real_connect(*a, **k)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)
    db.get_command_center_kpis()
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1 and "SELECT *" not in " ".join(selects[0].split()).upper()
    assert set(db.get_dashboard_kpis()) == {"total_leads", "hot_leads", "warm_leads", "cold_leads",
                                            "followups_to_approve", "pending_handoffs"}


# --------------------------------------------------------------------------------------------
# Priority shortlist
# --------------------------------------------------------------------------------------------

def test_priority_order_exclusions_and_limit(empty_db: Path) -> None:
    _lead("ColdOne", "Cold", score=95)
    _lead("ClosedHot", "Hot", status="Closed", score=99)
    warm_hi = _lead("WarmHigh", "Warm", score=60)
    hot_legacy = _lead("HotLegacy", "Hot", score=None)
    hot_old = _lead("HotOld", "Hot", score=80, created="2026-01-01T09:00:00+00:00")
    hot_new = _lead("HotNew", "Hot", score=80, created="2026-02-01T09:00:00+00:00")
    hot_top = _lead("HotTop", "Hot", score=90)
    _lead("WarmLow", "Warm", score=45)
    ids = [lead["id"] for lead in db.get_priority_leads(limit=5)]
    assert ids == [hot_top, hot_new, hot_old, hot_legacy, warm_hi]


def test_priority_rows_carry_no_contact_details(empty_db: Path) -> None:
    _lead("A", "Hot", score=88)
    lead = db.get_priority_leads()[0]
    assert tuple(lead) == db.PRIORITY_LEAD_COLUMNS
    assert not {"email", "phone", "conversation_context", "followup_draft"} & set(lead)
    row = cc.priority_rows([lead])[0]
    assert row["Score"] == "88/100" and row["Tier"] == "Hot" and row["Captured"].count(" ") == 2


# --------------------------------------------------------------------------------------------
# Recent activity formatting
# --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, shown", [
    ("2026-12-02T09:05:41+00:00", "02 Dec 2026, 09:05 UTC"),
    ("2026-12-02T14:35:00+05:30", "02 Dec 2026, 09:05 UTC"),
    ("2026-12-02T09:05:00", "02 Dec 2026, 09:05 UTC"),
    ("not a date", "not a date"),
    ("", "—"),
    (None, "—"),
])
def test_format_timestamp(raw, shown) -> None:
    assert cc.format_timestamp(raw) == shown


def test_activity_rows_newest_first_friendly_and_traceable(empty_db: Path) -> None:
    lead_id = _lead("A", "Hot")
    db.log_activity("Proposal Drafted", "secret customer text", lead_id=lead_id)
    db.log_activity("Follow-up Email", "x", status="Failed", lead_id=lead_id)
    db.log_activity("Custom Event", "y")
    acts = db.get_recent_activities(limit=50)
    rows = cc.activity_rows(acts, {lead_id: "NXF-TEST1234"})
    assert [r["Logged as"] for r in rows] == ["Custom Event", "Follow-up Email", "Proposal Drafted"]
    assert [r["Event"] for r in rows] == ["Custom Event", "Follow-up send attempt", "Proposal drafted"]
    assert rows[1]["Result"] == "Failed" and rows[1]["Lead"] == "NXF-TEST1234"
    assert rows[0]["Lead"] == "—" and rows[0]["When"].endswith("UTC")
    assert all("secret customer text" not in str(v) for r in rows for v in r.values())


def test_latest_activities_sorted_by_recorded_time_then_id() -> None:
    acts = [
        {"id": 1, "created_at": "2026-11-29T09:00:00+00:00"},
        {"id": 2, "created_at": "2026-12-02T07:00:00+00:00"},
        {"id": 3, "created_at": "2026-11-30T09:00:00+00:00"},
        {"id": 4, "created_at": "2026-12-02T07:00:00+00:00"},   # same time as id 2
        {"id": 5, "created_at": "garbage"},
        {"id": 6, "created_at": "2026-12-02T12:30:00+05:30"},   # = 07:00 UTC
    ]
    assert [a["id"] for a in cc.latest_activities(acts, limit=10)] == [6, 4, 2, 3, 1, 5]
    assert [a["id"] for a in cc.latest_activities(acts, limit=2)] == [6, 4]
    assert cc.latest_activities([]) == []


def test_every_event_type_the_app_writes_has_a_label() -> None:
    app_dir = Path(cc.__file__).parent
    source = " ".join(p.read_text(encoding="utf-8") for p in app_dir.glob("*.py")
                      if p.name != "command_center.py")
    for event_type in cc.EVENT_LABELS:
        assert f'"{event_type}"' in source  # no labels for events that are never written


# --------------------------------------------------------------------------------------------
# Rendering and non-regression
# --------------------------------------------------------------------------------------------

def test_command_center_renders_grounded_values(isolated_db: Path) -> None:
    db.seed_demo_data_if_empty()
    _lead("Q", "Hot", status="Qualified", followup="Send Failed", score=91)
    expected = db.get_command_center_kpis()
    at = _admin()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Qualified Leads"] == str(expected["qualified_leads"])
    assert metrics["Hot Opportunities"] == str(expected["hot_leads"])
    assert metrics["Pending Approvals"] == str(expected["pending_approvals"]) == "1"
    assert metrics["Open Handoffs"] == str(expected["open_handoffs"])
    assert metrics["Total Leads"] == str(expected["total_leads"])
    shortlist = at.table[0].value
    assert list(shortlist.columns) == ["Reference", "Lead", "Service", "Tier", "Score", "Status",
                                       "Captured"]
    assert len(shortlist) <= 5 and set(shortlist["Tier"]) <= {"Hot", "Warm"}
    activity = at.table[1].value
    assert len(activity) <= cc.RECENT_ACTIVITY_LIMIT and "description" not in activity.columns
    center = at.tabs[0]
    assert center.label == "Command Center"
    rendered = " ".join(str(e.value) for coll in (center.markdown, center.caption, center.info)
                        for e in coll)
    assert "Priority lead shortlist" in rendered and "Recent activity" in rendered
    for banned in ("revenue", "conversion", "recovered", "₹"):
        assert banned not in rendered.lower()


def test_command_center_empty_states(empty_db: Path) -> None:
    at = _admin()
    assert not at.exception
    infos = " ".join(i.value for i in at.info)
    assert "No open Hot or Warm leads" in infos and "No activity has been logged yet" in infos
    assert {m.label: m.value for m in at.metric}["Pending Approvals"] == "0"
    assert any("No leads captured yet" in c.value for c in at.caption)  # Leads tab unchanged


def test_existing_admin_tabs_and_kpi_row_still_render(isolated_db: Path) -> None:
    at = _admin()
    labels = [t.label for t in at.tabs]  # depth-first: inspector tabs sit inside Leads
    assert [x for x in labels if x not in INSPECTOR_TABS] == ["Command Center", "Revenue Recovery",
                                                              *EXISTING_TABS,
                                                              "Lead Intelligence", "Sales Pipeline", "Sales Analytics"]
    assert [x for x in labels if x in INSPECTOR_TABS] == INSPECTOR_TABS
    metrics = {m.label for m in at.metric}
    assert {"🔥 Hot Leads", "🌤️ Warm Leads", "❄️ Cold Leads", "Pending Handoffs",
            "Follow-ups to Approve"} <= metrics
    assert list(at.dataframe[0].value.columns) == list(db.LEAD_LIST_COLUMNS)  # leads table first
    assert at.selectbox(key="inspect_lead_id") is not None
    assert at.selectbox(key="inspect_handoff_id") is not None


def test_sidebar_navigation_is_unchanged(isolated_db: Path) -> None:
    at = _admin()
    assert len(at.sidebar.radio) == 1
    assert list(at.sidebar.radio[0].options) == list(VIEWS)
    assert at.sidebar.radio[0].value == "Admin Dashboard"


def test_shortlist_picker_preselects_the_lead_inspector(isolated_db: Path) -> None:
    db.seed_demo_data_if_empty()
    target = _lead("Picked", "Hot", score=99)
    _lead("Newer", "Cold")              # the inspector defaults to the newest lead, not the target
    at = _admin()
    assert at.selectbox(key="inspect_lead_id").value != target
    at.selectbox(key=cc.OPEN_LEAD_KEY).set_value(target).run()
    assert not at.exception
    assert at.selectbox(key="inspect_lead_id").value == target
    assert at.selectbox(key=cc.OPEN_LEAD_KEY).value is None   # one-shot picker resets
    assert not any("Session State" in w.value for w in at.warning)


def test_command_center_does_not_load_full_leads(isolated_db: Path, monkeypatch) -> None:
    db.seed_demo_data_if_empty()

    def forbidden():
        raise AssertionError("must not load every full lead")

    monkeypatch.setattr(db, "get_all_leads", forbidden)
    at = _admin()
    assert not at.exception and any(m.label == "Hot Opportunities" for m in at.metric)
