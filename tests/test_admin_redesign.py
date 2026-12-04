"""Phase 5C: Admin control-center redesign — presentation only. Same auth gate, tabs, KPI
labels/order, tables, keys and workflows; escaped identity headers; scoped, DOMPurify-safe CSS."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app import ui_theme
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

TOP_TABS = ["Command Center", "Revenue Recovery", "📋 Leads", "🙋 Handoffs", "📜 Activity",
            "Lead Intelligence", "Sales Pipeline", "Sales Analytics"]
SUB_TABS = ["Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity"]
KPI_ROW = ["Total Leads", "🔥 Hot Leads", "🌤️ Warm Leads", "❄️ Cold Leads", "Pending Handoffs",
           "Follow-ups to Approve"]
EVIL = '<img src=x onerror=alert(1)>[x](https://phish.example)'


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


@pytest.fixture
def seeded(isolated_db: Path) -> Path:
    db.seed_demo_data_if_empty()
    return isolated_db


def test_stylesheets_never_contain_tag_like_sequences() -> None:
    # st.html sanitises with DOMPurify, which silently drops a <style> containing "<" + letter.
    for css in (ui_theme._CSS, ui_theme._SHELL_CSS):
        assert not re.search(r"<[/\w]", css)


def test_disabled_primary_button_label_stays_readable() -> None:
    assert '[data-testid="stBaseButton-primary"]:disabled p { color: var(--nf-secondary); }' \
        in ui_theme._SHELL_CSS


def test_admin_styles_are_scoped_and_safe() -> None:
    css = ui_theme._SHELL_CSS
    admin = css[css.index("Admin control center (Phase 5C)"):]
    assert "!important" not in css and "st-emotion" not in css and "javascript" not in css.lower()
    body = re.sub(r"/\*.*?\*/", "", admin, flags=re.S)
    for selector_group in re.findall(r"([^{}]+)\{", body):
        for selector in selector_group.split(","):
            if re.search(r'data-testid="(stTabs|stTab|stTable|stDataFrame)"', selector):
                assert ":has(.st-key-nf_admin_hero)" in selector, selector.strip()


def test_login_gate_unchanged(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    assert at.text_input(key="admin_password_input") is not None
    assert not at.metric and not at.tabs and not at.dataframe        # nothing before login


def test_structure_kpis_tabs_and_tables_unchanged(seeded: Path) -> None:
    at = _admin()
    assert not at.exception
    assert [m.label for m in at.metric][:6] == KPI_ROW
    labels = [t.label for t in at.tabs]
    assert [x for x in labels if x not in SUB_TABS] == TOP_TABS
    assert [x for x in labels if x in SUB_TABS] == SUB_TABS
    assert list(at.dataframe[0].value.columns) == list(db.LEAD_LIST_COLUMNS)
    assert list(at.table[0].value.columns)[0] == "Reference"
    assert list(at.table[-1].value.columns)[0] == "When"
    center = next(t for t in at.tabs if t.label == "Command Center")
    assert {b.label for b in center.button} <= {"Open in inspector"}


def test_dismiss_controls_keep_keys_and_behaviour(seeded: Path) -> None:
    db.insert_lead("No Company", "nc@x.example.com", "", "", "Workflow & CRM Automation", "", "",
                   "short", "Cold", "r")                              # always triggers R8
    at = _admin()
    dismiss = [b for b in at.button if b.key and b.key.startswith("rr_dismiss_")]
    assert dismiss
    assert all(b.label == "Dismiss for this session" and b.proto.type == "tertiary" for b in dismiss)
    dismiss[0].click().run()
    assert at.button(key="rr_restore").label == "Restore dismissed alerts"


def test_lead_identity_header_escapes_and_excludes_customer_text() -> None:
    lead = {"id": 7, "reference_code": "NXF-TEST<b>", "lead_score": "Hot", "score_total": 88,
            "status": "Contacted", "followup_status": "Draft Ready", "source": "chat",
            "name": EVIL, "email": "victim@example.com", "requirement_details": EVIL}
    html = ui_theme.lead_summary_html(lead)
    assert "NXF-TEST&lt;b&gt;" in html and "88/100" in html and "nf-chip--hot" in html
    assert "phish.example" not in html and "victim@example.com" not in html and "<img" not in html


def test_handoff_header_escapes_and_excludes_customer_text() -> None:
    handoff = {"id": 3, "reference_code": "HND-TEST", "status": "Pending", "lead_id": None,
               "created_at": "2026-12-02T09:05:00+00:00", "user_name": EVIL,
               "user_email": "victim@example.com", "question": EVIL}
    html = ui_theme.handoff_summary_html(handoff)
    assert "HND-TEST" in html and "Pending" in html and "2026-12-02 09:05 UTC" in html
    assert "phish.example" not in html and "victim@example.com" not in html and "<img" not in html


def test_inspector_shows_name_as_literal_text(isolated_db: Path) -> None:
    db.insert_lead(EVIL, "x@x.example.com", "EvilCo", "", "Workflow & CRM Automation", "", "",
                   "Requirements.", "Warm", "r")
    at = _admin()
    assert any(EVIL in t.value for t in at.text)                       # literal, not markdown
    assert not any("phish.example" in str(m.value) for m in at.markdown)


def test_handoff_and_activity_tables_keep_data_and_gain_labels(seeded: Path) -> None:
    at = _admin()
    handoff_df = next(d for d in at.dataframe if "user_email" in d.value.columns)
    assert set(handoff_df.value.columns) >= {"reference_code", "created_at", "user_name", "user_email",
                                             "reason", "status", "lead_id"}
    config = json.loads(handoff_df.proto.columns)
    assert config["created_at"]["label"] == "Requested (UTC)" and config["user_email"]["label"] == "Email"
    activity_df = next(d for d in at.dataframe if "event_type" in d.value.columns
                       and "lead_id" in d.value.columns and "user_email" not in d.value.columns)
    assert json.loads(activity_df.proto.columns)["event_type"]["label"] == "Event"
    assert at.selectbox(key="inspect_handoff_id") is not None
