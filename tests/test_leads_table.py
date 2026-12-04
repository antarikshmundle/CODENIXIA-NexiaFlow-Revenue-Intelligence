"""Phase 4E: Leads table readability — presentation-only column configuration. Rows, values,
column names, order and selection behaviour are unchanged."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from app import admin_view as av
from app import database as db
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

ORIGINAL_ORDER = ("reference_code", "created_at", "name", "company", "service_interest",
                  "budget_range", "timeline", "lead_score", "score_total", "status",
                  "followup_status", "source")
LABELS = {"reference_code": "Reference", "created_at": "Captured (UTC)", "name": "Name",
          "company": "Company", "service_interest": "Service", "budget_range": "Budget",
          "timeline": "Timeline", "lead_score": "Tier", "score_total": "Score /100",
          "status": "Pipeline", "followup_status": "Follow-up", "source": "Source"}


def _admin() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    return at


@pytest.fixture
def leads(isolated_db: Path) -> list[int]:
    """Demo leads (scored v2) plus a legacy lead without a score."""
    db.seed_demo_data_if_empty()
    legacy = db.insert_lead("Legacy Lead", "legacy@x.example.com", "", "", "Workflow & CRM Automation",
                            "", "", "Old requirements.", "Cold", "Old reason")
    return [row["id"] for row in db.get_lead_list()] + [legacy]


def _config(at: AppTest) -> dict:
    """Per-column config; `_index` comes from the existing `hide_index=True` setting."""
    config = json.loads(at.dataframe[0].proto.columns)
    assert config.pop("_index", {}).get("hidden") is True
    return config


def test_rows_values_and_order_are_unchanged(leads) -> None:
    at = _admin()
    shown = at.dataframe[0].value
    expected = pd.DataFrame(db.get_lead_list())
    assert list(shown.columns) == list(db.LEAD_LIST_COLUMNS)        # underlying names unchanged
    assert list(shown["id"]) == list(expected["id"])                 # newest first, as before
    assert list(shown["id"]) == sorted(shown["id"], reverse=True)
    pd.testing.assert_frame_equal(shown.reset_index(drop=True).astype(object).where(shown.notna(), None),
                                  expected.astype(object).where(expected.notna(), None),
                                  check_dtype=False)
    assert shown["created_at"].tolist() == expected["created_at"].tolist()   # raw strings kept


def test_display_order_and_hidden_id_are_unchanged(leads) -> None:
    at = _admin()
    assert av._LEAD_COLUMNS == ORIGINAL_ORDER
    assert tuple(at.dataframe[0].proto.column_order) == ORIGINAL_ORDER   # 'id' stays hidden
    assert set(_config(at)) == set(ORIGINAL_ORDER)


def test_labels_and_formats(leads) -> None:
    config = _config(_admin())
    assert {column: cfg["label"] for column, cfg in config.items()} == LABELS
    assert config["created_at"]["type_config"] == {"type": "datetime", "format": "D MMM YYYY, HH:mm",
                                                   "timezone": "UTC"}
    assert config["score_total"]["type_config"] == {"type": "number", "format": "%d"}
    assert "before scoring v2" in config["score_total"]["help"]
    assert config["service_interest"]["width"] == "medium"           # long text capped
    for column in ("reference_code", "created_at", "lead_score", "score_total", "status"):
        assert "width" not in config[column]                         # short columns auto-fit
    text_columns = set(ORIGINAL_ORDER) - {"created_at", "score_total"}
    assert all(config[c]["type_config"] == {"type": "text"} for c in text_columns)


def test_score_column_has_no_delta_and_values_are_untouched(leads) -> None:
    at = _admin()
    config = _config(at)["score_total"]
    assert config["type_config"]["type"] == "number" and "delta" not in json.dumps(config)
    shown = at.dataframe[0].value.set_index("id")["score_total"]
    for row in db.get_lead_list():
        stored = row["score_total"]
        assert (pd.isna(shown[row["id"]]) if stored is None else shown[row["id"]] == stored)


def test_table_is_read_only_without_selection_or_sorting_arguments(leads) -> None:
    at = _admin()
    proto = at.dataframe[0].proto
    assert not proto.selection_mode                                  # no row selection added
    assert proto.editing_mode == 0                                   # read-only, as before


def test_inspector_selection_and_preselection_unchanged(leads) -> None:
    at = _admin()
    newest = db.get_lead_list()[0]["id"]
    assert at.selectbox(key="inspect_lead_id").value == newest      # default: newest lead
    target = leads[-2]
    at.selectbox(key="inspect_lead_id").set_value(target).run()
    assert at.selectbox(key="inspect_lead_id").value == target and not at.exception
    at.selectbox(key="cc_open_lead").set_value(db.get_priority_leads()[0]["id"]).run()
    assert at.selectbox(key="inspect_lead_id").value == db.get_priority_leads()[0]["id"]


def test_tabs_and_inspector_subtabs_unchanged(leads) -> None:
    labels = [t.label for t in _admin().tabs]
    sub = ["Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity"]
    assert [x for x in labels if x not in sub] == ["Command Center", "Revenue Recovery",
                                                   "📋 Leads", "🙋 Handoffs", "📜 Activity",
                                                   "Lead Intelligence", "Sales Pipeline", "Sales Analytics"]
    assert [x for x in labels if x in sub] == sub


def test_empty_database_still_shows_the_empty_state(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    at = _admin()
    assert not at.dataframe and not at.exception
    assert any("No leads captured yet" in c.value for c in at.caption)
