"""Phase 3B: Revenue Recovery tab (AppTest) — rendering, safety, session-only dismissal,
inspector navigation, failure isolation, and non-regression of the existing dashboard."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app import recovery_engine as eng
from app import recovery_ui as rui
from app.business_hours import DISCLOSURE
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

LONG_AGO = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat(timespec="seconds")
BRIEF = "We need a support chatbot for our online store with order tracking and returns."
SECRET_NAME = "[Zed Uniquename](https://phish.example)"
SECRET_EMAIL = "zed@secret.example.com"


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _recovery_tab(at: AppTest):
    tab = next(t for t in at.tabs if t.label == "Revenue Recovery")
    return tab


def _tab_text(tab) -> str:
    parts = []
    for coll in (tab.markdown, tab.text, tab.caption, tab.info, tab.error):
        parts += [str(e.value) for e in coll]
    return "\n".join(parts)


def _lead(name: str, tier: str = "Warm", status: str = "New", followup: str = "Not Generated",
          created: str = LONG_AGO, brief: str = BRIEF, email: str = "a@x.example.com") -> int:
    lead_id = db.insert_lead(name, email, "Co", "", "AI Customer Support Chatbots",
                             "₹25,000 – ₹50,000", "Within 1 month", brief, tier, "reason",
                             status=status, followup_status=followup,
                             followup_draft="Subject: Hi\n\nBody" if followup != "Not Generated" else "")
    with db._transaction() as conn:
        conn.execute("UPDATE leads SET created_at = ? WHERE id = ?", (created, lead_id))
    return lead_id


@pytest.fixture
def empty_db(isolated_db: Path, monkeypatch) -> Path:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    db.init_db()
    return isolated_db


@pytest.fixture
def mixed(empty_db: Path) -> dict[str, int]:
    """One lead per priority level, plus an unlinked old handoff."""
    ids = {
        "critical": _lead("Hot New", tier="Hot"),                                    # R1 Critical
        "failed": _lead("Failed", status="Contacted", followup="Send Failed",
                        created=datetime.now(timezone.utc).isoformat(timespec="seconds")),  # R2
        "approved": _lead("Approved", status="Contacted", followup="Approved",
                          created=datetime.now(timezone.utc).isoformat(timespec="seconds")),  # R3 Medium
        "low": _lead("Short brief", status="Closed", brief="tiny brief here",
                     created=datetime.now(timezone.utc).isoformat(timespec="seconds")),  # R8 Low
    }
    hid, _ = db.create_handoff("Anon", "anon@x.example.com", "Question?", "", "", "reason", None)
    with db._transaction() as conn:
        conn.execute("UPDATE handoff_requests SET created_at = ? WHERE id = ?", (LONG_AGO, hid))
    ids["handoff"] = hid
    return ids


def test_tab_order_and_existing_tabs_render(mixed) -> None:
    at = _admin()
    assert not at.exception
    top = [t.label for t in at.tabs if t.label not in
           ("Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity")]
    assert top == ["Command Center", "Revenue Recovery", "📋 Leads", "🙋 Handoffs", "📜 Activity",
                   "Lead Intelligence", "Sales Pipeline", "Sales Analytics"]
    assert list(at.dataframe[0].value.columns) == list(db.LEAD_LIST_COLUMNS)   # Leads table first
    assert list(at.table[0].value.columns)[0] == "Reference"                    # CC shortlist intact
    labels = [m.label for m in at.metric]
    assert labels[:6] == ["Total Leads", "🔥 Hot Leads", "🌤️ Warm Leads", "❄️ Cold Leads",
                          "Pending Handoffs", "Follow-ups to Approve"]          # KPI row unchanged
    duplicated = {label for label in labels if labels.count(label) > 1}
    assert duplicated <= {"Total Leads"}          # the pre-existing Phase 2 duplicate only
    for label in ("Active Alerts", "Critical", "High", "Medium", "Low"):
        assert labels.count(label) == 1           # recovery labels never collide


def test_all_priorities_evidence_and_limitations_are_visible(mixed) -> None:
    at = _admin()
    tab = _recovery_tab(at)
    text = _tab_text(tab)
    metrics = {m.label: m.value for m in tab.metric}
    assert int(metrics["Critical"]) >= 2 and int(metrics["High"]) >= 1
    assert int(metrics["Medium"]) >= 1 and int(metrics["Low"]) >= 1
    assert int(metrics["Active Alerts"]) == sum(int(metrics[p]) for p in eng.PRIORITIES)
    for heading in ("#### Critical", "#### High", "#### Medium", "#### Low"):
        assert heading in text
    assert eng.NO_OUTBOUND in text and eng.R2_TEXT["Send Failed"] in text
    assert "Approval time unknown" in text and "This handoff is not linked to a lead." in text
    assert DISCLOSURE in text and "Evidence" in text and "Limitations" in text


def test_no_customer_text_or_money_is_rendered(empty_db: Path) -> None:
    _lead(SECRET_NAME, tier="Hot", email=SECRET_EMAIL, brief="SECRETBRIEF " * 12)
    at = _admin()
    text = _tab_text(_recovery_tab(at))
    assert "R1 · First response overdue" in text
    for secret in ("Zed Uniquename", "phish.example", SECRET_EMAIL, "SECRETBRIEF"):
        assert secret not in text
    for banned in ("₹", "$", "revenue recovered", "recovered revenue", "pipeline value"):
        assert banned not in text.lower()


def test_empty_state_is_neutral(empty_db: Path) -> None:
    at = _admin()
    tab = _recovery_tab(at)
    assert any("No recovery alerts match the current rules" in i.value for i in tab.info)
    assert {m.label: m.value for m in tab.metric}["Active Alerts"] == "0"
    assert "recovered" not in _tab_text(tab).lower()


def test_dismissal_is_session_only_and_writes_nothing(mixed) -> None:
    def snapshot():
        with db._transaction() as conn:
            return (conn.execute("SELECT * FROM leads ORDER BY id").fetchall(),
                    conn.execute("SELECT COUNT(*) FROM activity_logs").fetchone()[0],
                    conn.execute("SELECT * FROM handoff_requests ORDER BY id").fetchall())

    at = _admin()
    before = snapshot()
    active = int({m.label: m.value for m in _recovery_tab(at).metric}["Active Alerts"])
    dismiss = next(b for b in at.button if b.key and b.key.startswith("rr_dismiss_"))
    fp = dismiss.key.removeprefix("rr_dismiss_")
    dismiss.click().run()
    assert not at.exception
    assert fp in at.session_state[rui.DISMISSED_KEY]
    assert int({m.label: m.value for m in _recovery_tab(at).metric}["Active Alerts"]) == active - 1
    assert not any(b.key == f"rr_dismiss_{fp}" for b in at.button)
    assert snapshot() == before                                     # no database write

    fresh = _admin()                                                # a new session
    assert any(b.key == f"rr_dismiss_{fp}" for b in fresh.button)

    at.button(key="rr_restore").click().run()
    assert any(b.key == f"rr_dismiss_{fp}" for b in at.button)


def test_inspector_navigation_reuses_existing_key(mixed) -> None:
    at = _admin()
    target = mixed["failed"]
    assert at.selectbox(key="inspect_lead_id").value != target
    at.selectbox(key=rui.OPEN_LEAD_KEY).set_value(target).run()
    assert not at.exception
    assert at.selectbox(key="inspect_lead_id").value == target
    assert at.selectbox(key=rui.OPEN_LEAD_KEY).value is None


def test_load_failure_stays_inside_the_tab(mixed, monkeypatch) -> None:
    def broken():
        raise sqlite3.OperationalError("boom")

    monkeypatch.setattr(db, "get_recovery_inputs", broken)
    at = _admin()
    assert not at.exception
    assert any("Revenue Recovery data could not be loaded" in e.value for e in _recovery_tab(at).error)
    assert list(at.dataframe[0].value.columns) == list(db.LEAD_LIST_COLUMNS)
    assert at.selectbox(key="inspect_handoff_id") is not None
    assert any(m.label == "Hot Opportunities" for m in at.metric)


def test_engine_failure_stays_inside_the_tab(mixed, monkeypatch) -> None:
    def broken(*a, **k):
        raise RuntimeError("rule bug")

    monkeypatch.setattr(eng, "evaluate_recovery", broken)
    at = _admin()
    assert not at.exception
    assert any("could not evaluate the rules" in e.value for e in _recovery_tab(at).error)
    assert at.selectbox(key="inspect_lead_id") is not None


def test_tab_triggers_no_email_or_workflow_action(mixed, monkeypatch) -> None:
    calls: list[str] = []
    for name in ("approve_followup", "save_followup_draft", "claim_followup_send",
                 "update_lead_status", "update_handoff_status", "update_followup_status"):
        monkeypatch.setattr(db, name, lambda *a, _n=name, **k: calls.append(_n))
    import app.admin_view as admin_view
    monkeypatch.setattr(admin_view, "send_followup_email", lambda *a, **k: calls.append("send"))
    at = _admin()
    next(b for b in at.button if b.key and b.key.startswith("rr_dismiss_")).click().run()
    at.selectbox(key=rui.OPEN_LEAD_KEY).set_value(mixed["approved"]).run()
    assert calls == [] and not at.exception


def test_smtp_state_is_reflected_without_sending(mixed) -> None:
    at = _admin()  # conftest leaves SMTP unconfigured
    assert eng.SMTP_UNAVAILABLE in _tab_text(_recovery_tab(at))


def test_demo_data_dashboard_still_renders_everything(isolated_db: Path) -> None:
    at = _admin()
    assert not at.exception
    assert any(t.label == "Revenue Recovery" for t in at.tabs)
    assert {"Command Center", "📋 Leads", "🙋 Handoffs", "📜 Activity"} <= {t.label for t in at.tabs}
