"""Phase 6: Sales Pipeline & Analytics — deterministic metrics, filters, missing timestamps,
revenue/conversion unavailability, validated status changes with activity logging, admin-only
access and no outbound actions (offline, temporary database)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import automation
from app import database as db
from app import pipeline_ui
from app import sales_analytics as sa
from app.lead_intelligence import score_leads
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD


def _lead(i: int, status="New", source="form", created="2026-11-30T10:00:00+00:00", score="Warm", **kw) -> dict:
    return dict(id=i, reference_code=f"NXF-{i:04d}", name=f"Person {i}", email=f"p{i}@x.example.com",
                status=status, source=source, created_at=created, lead_score=score,
                service_interest="Workflow & CRM Automation", **kw)


LEADS = [_lead(1, "New", "form", "2026-11-23T09:00:00+00:00", "Hot"),
         _lead(2, "Contacted", "chat", "2026-11-25T09:00:00+00:00", "Warm"),
         _lead(3, "Qualified", "chat", "2026-12-01T09:00:00+00:00", "Cold"),
         _lead(4, "Closed", "form", "2026-12-02T09:00:00+00:00", "Warm"),
         _lead(5, "New", "form", "", "Hot"),                                  # missing timestamp
         _lead(6, "New", "form", "not a date", "Hot")]                        # invalid timestamp


# ---------------------------------------------------------------- analytics definitions

def test_statuses_match_the_schema() -> None:
    assert sa.STATUSES == db.LEAD_STATUSES
    assert set(sa.OPEN_STATUSES) | {"Closed"} == set(db.LEAD_STATUSES)


def test_counts_and_distributions() -> None:
    handoffs = [{"id": 1, "lead_id": 2, "status": "Pending"}, {"id": 2, "lead_id": 3, "status": "Resolved"},
                {"id": 3, "lead_id": 99, "status": "Pending"}, {"id": 4, "lead_id": None, "status": "Pending"}]
    events = {2: {"status_changed_at": "2026-11-26T09:00:00+00:00"}, 3: {"status_changed_at": None}}
    intel = {x.lead_id: x for x in score_leads(LEADS, handoffs)}
    a = sa.compute(LEADS, handoffs, intel, events)
    assert a.total == 6 and a.open == 5 and a.closed == 1
    assert a.by_status == {"New": 3, "Contacted": 1, "Qualified": 1, "Closed": 1}
    assert a.by_source == {"form": 4, "chat": 2}
    assert a.by_heuristic == {"Hot": 3, "Warm": 2, "Cold": 1}
    assert sum(a.by_band.values()) == 6 and set(a.by_band) == {"High", "Medium", "Low"}
    assert a.specialist_requests == 2 and a.specialist_pending == 1      # only handoffs linked to these leads
    assert a.status_changes_logged == 1


def test_weekly_trend_and_missing_timestamps() -> None:
    a = sa.compute(LEADS)
    assert a.weekly == {date(2026, 11, 23): 2, date(2026, 11, 30): 2}    # Monday week starts
    assert a.undated == 2


def test_revenue_and_conversion_are_never_calculated() -> None:
    a = sa.compute(LEADS + [_lead(7, budget_range="Above ₹1,00,000")])
    assert a.revenue is None and a.conversion_rate is None
    assert a.revenue_note == sa.REVENUE_UNAVAILABLE and "not available" in a.revenue_note
    assert "won or lost" in a.conversion_note
    html = pipeline_ui.analytics_html(a)
    assert sa.REVENUE_UNAVAILABLE in html and sa.CONVERSION_UNAVAILABLE in html
    assert "₹" not in html.split(sa.SCHEMA_PROPOSAL)[0]                   # no amounts, budgets or estimates


def test_empty_and_odd_data_never_raise() -> None:
    empty = sa.compute([])
    assert empty.total == 0 and empty.weekly == {} and empty.open == 0 and sa.share(1, 0) == 0
    odd = sa.compute([{"status": "Archived", "source": "fax", "lead_score": None}, None, "x"])
    assert odd.by_status["Other"] == 1 and odd.by_source["other"] == 1 and odd.by_heuristic["Unscored"] == 1


def test_filters() -> None:
    assert [x["id"] for x in sa.filter_leads(LEADS, date(2026, 11, 25), date(2026, 12, 1))] == [2, 3, 5, 6]
    assert [x["id"] for x in sa.filter_leads(LEADS, date(2026, 11, 25), date(2026, 12, 1),
                                             include_undated=False)] == [2, 3]
    assert [x["id"] for x in sa.filter_leads(LEADS, statuses=["New"], include_undated=False)] == [1]
    assert [x["id"] for x in sa.filter_leads(LEADS, sources=["chat"])] == [2, 3]
    assert sa.filter_leads(LEADS, date(2027, 1, 1), date(2027, 1, 2), include_undated=False) == []


# ---------------------------------------------------------------- status changes

def _real_lead(isolated_db: Path) -> dict:
    lead_id, ref, _ = db.create_lead(dict(
        name="Meera Iyer", email="meera@shopkart.example.com", company="ShopKart", phone="",
        service_interest="AI Customer Support Chatbots", budget_range="", timeline="",
        requirement_details="Support chatbot for orders.", lead_score="Warm",
        qualification_reason="r", score_total=55, scoring_version="v", source="form", status="New"),
        activities=[])
    return db.get_lead(lead_id)


def test_valid_status_change_is_saved_and_logged_without_pii(isolated_db: Path) -> None:
    lead = _real_lead(isolated_db)
    ok, message = pipeline_ui.change_status(lead, "Contacted", lead["reference_code"])
    assert ok and "No message was sent" in message
    after = db.get_lead(lead["id"])
    assert after["status"] == "Contacted"
    assert (after["lead_score"], after["score_total"]) == (lead["lead_score"], lead["score_total"])
    entry = db.get_lead_activities(lead["id"])[0]
    assert entry["event_type"] == "Status Changed" and lead["reference_code"] in entry["description"]
    assert "'New' → 'Contacted'" in entry["description"]
    for pii in ("Meera", "meera@shopkart.example.com", "ShopKart"):
        assert pii not in entry["description"]


@pytest.mark.parametrize("status,expected", [("Won", "not a valid lead status"), ("New", "Status unchanged")])
def test_invalid_or_unchanged_status_is_refused(isolated_db: Path, status: str, expected: str) -> None:
    lead = _real_lead(isolated_db)
    ok, message = pipeline_ui.change_status(lead, status, lead["reference_code"])
    assert not ok and expected in message
    assert db.get_lead(lead["id"])["status"] == "New" and db.get_lead_activities(lead["id"]) == []


def test_missing_lead_changes_nothing(isolated_db: Path) -> None:
    ok, message = pipeline_ui.change_status({"id": 999, "status": "New"}, "Closed", "#999")
    assert not ok and "not found" in message


# ---------------------------------------------------------------- dashboard (AppTest)

def _admin(login: bool = True) -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    if login:
        at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
        next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _tab(at: AppTest, label: str):
    return next(t for t in at.tabs if t.label == label)


def _html(tab) -> str:
    return "\n".join(h.proto.body for h in tab.get("html"))


def test_tabs_are_admin_only(isolated_db: Path) -> None:
    at = _admin(login=False)
    assert not any(t.label in ("Sales Pipeline", "Sales Analytics") for t in at.tabs)
    assert "Sales Pipeline" not in AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run().sidebar.radio[0].options


def test_empty_database_states(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    at = _admin()
    assert not at.exception and db.get_all_leads() == []
    assert any("No leads yet" in i.value for i in _tab(at, "Sales Pipeline").info)
    analytics = _tab(at, "Sales Analytics")
    assert any("No leads yet" in i.value for i in analytics.info)
    assert sa.REVENUE_UNAVAILABLE in _html(analytics)


def test_board_groups_leads_by_status_without_pii(isolated_db: Path) -> None:
    at = _admin()                                     # demo leads seeded into the temp database
    leads = db.get_all_leads()
    html = _html(_tab(at, "Sales Pipeline"))
    for status in db.LEAD_STATUSES:
        count = sum(1 for lead in leads if lead["status"] == status)
        assert f"<h4>{status}</h4><b>{count}</b>" in html
    for lead in leads:
        assert lead["reference_code"] in html
        assert lead["email"] not in html and lead["name"] not in html


def test_status_change_needs_confirmation_then_saves_and_sends_nothing(isolated_db: Path, monkeypatch) -> None:
    def no_email(*args, **kwargs):
        raise AssertionError("no email may be sent")

    monkeypatch.setattr(automation, "send_email", no_email)
    at = _admin()
    lead_id = at.selectbox(key="pl_lead").value
    before = db.get_lead(lead_id)
    target = next(s for s in db.LEAD_STATUSES if s != before["status"])
    at.selectbox(key="pl_new_status").set_value(target)
    next(b for b in at.button if b.label == "Save status change").click().run()
    assert any("confirm" in w.value.lower() for w in _tab(at, "Sales Pipeline").warning)
    assert db.get_lead(lead_id)["status"] == before["status"]           # unconfirmed: nothing saved

    at.checkbox(key="pl_confirm").check()
    next(b for b in at.button if b.label == "Save status change").click().run()
    assert not at.exception
    after = db.get_lead(lead_id)
    assert after["status"] == target
    assert (after["lead_score"], after["score_total"], after["followup_status"]) == \
        (before["lead_score"], before["score_total"], before["followup_status"])
    assert db.get_lead_activities(lead_id)[0]["event_type"] == "Status Changed"
    assert any("No message was sent" in s.value for s in _tab(at, "Sales Pipeline").success)


def test_analytics_tab_filters_and_never_shows_revenue(isolated_db: Path) -> None:
    at = _admin()
    leads = db.get_all_leads()
    html = _html(_tab(at, "Sales Analytics"))
    assert f"<span>Leads</span><b>{len(leads)}</b>" in html
    assert sa.REVENUE_UNAVAILABLE in html and sa.CONVERSION_UNAVAILABLE in html
    at.multiselect(key="sa_sources").set_value(["chat"]).run()
    chat = sum(1 for lead in leads if lead["source"] == "chat")
    assert f"<span>Leads</span><b>{chat}</b>" in _html(_tab(at, "Sales Analytics"))
    at.multiselect(key="sa_sources").set_value([]).run()
    # (st.date_input only accepts dates within 10 years of its default, so use an in-range window)
    at.date_input(key="sa_period").set_value((date(2026, 1, 1), date(2026, 1, 2))).run()
    at.checkbox(key="sa_include_undated").uncheck().run()
    assert "<span>Leads</span><b>0</b>" in _html(_tab(at, "Sales Analytics"))
