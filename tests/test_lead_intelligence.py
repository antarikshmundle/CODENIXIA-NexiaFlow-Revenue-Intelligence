"""Phase 5: AI Lead Intelligence Engine — deterministic scoring, filters, admin-only access,
PII-free Gemini payloads, insight validation, failure handling, usage limits, caching and
no mutation / no outbound actions (offline: fake Gemini client, temporary database)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from google.genai import errors as genai_errors
from streamlit.testing.v1 import AppTest

from app import automation
from app import database as db
from app import lead_insights as lin
from app import lead_intel_ui
from app import lead_intelligence as li
from app.config import Config
from app.lead_insights import InsightResult, LeadInsight, LeadInsightsAI, anonymized_context
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

FULL = dict(id=1, reference_code="NXF-FULL", name="Priya Sharma", email="priya@urbancart.example.com",
            phone="+91 98765 43210", company="UrbanCart", service_interest="AI Customer Support Chatbots",
            budget_range="₹50,000 – ₹1,00,000", timeline="Immediate (< 2 weeks)",
            requirement_details="We get 2,000 support emails a month and want a chatbot that answers "
                                "order questions and syncs leads to our CRM before the festive sale.",
            source="chat", status="New", followup_status="Not Generated", created_at="2026-12-01T09:00:00+00:00",
            conversation_context=json.dumps({"transcript": [{"role": "user", "content": "hi"}] * 3}),
            conversation_summary="Wants a support chatbot with CRM sync.")
THIN = dict(id=2, reference_code="NXF-THIN", name="Sam Lee", email="sam@example.com", phone="", company="",
            service_interest="Workflow & CRM Automation", budget_range="", timeline="",
            requirement_details="Need help", source="form", status="New", followup_status="Not Generated",
            created_at="2026-12-02T09:00:00+00:00", conversation_context="", conversation_summary="")


def _insight(**overrides) -> dict:
    i = {"lead_summary": "A retailer wants a support chatbot with CRM sync.",
         "business_need": "Reduce manual replies to order questions.",
         "buying_signals": [{"signal": "Immediate timeline", "evidence": "timeline: Immediate (< 2 weeks)"}],
         "missing_information": ["Expected number of chatbot users"],
         "risk_hypotheses": ["Hypothesis: CRM integration scope may be larger than expected."],
         "recommended_next_action": "Book a scoping conversation to confirm CRM details.",
         "discovery_questions": ["Which CRM do you use?", "Who maintains FAQs?", "What is the go-live date?"],
         "service_fit": {"service": "AI Customer Support Chatbots", "reasoning": "Requested a support chatbot."},
         "followup_draft": "Hi [Name],\n\nThanks for your enquiry about a support chatbot. Could you share which CRM you use?",
         "assumptions": ["Assumption: the festive sale is the main deadline."]}
    i.update(overrides)
    return i


# ---------------------------------------------------------------- deterministic scoring

def test_complete_engaged_lead_scores_high_with_explained_factors() -> None:
    x = li.score_lead(FULL, {"status": "Pending", "id": 9})
    assert x.score == 100 and x.band == "High" and x.missing == ()
    assert [f.name for f in x.factors] == ["Service fit", "Clarity of need", "Budget fit", "Urgency",
                                           "Engagement signals", "Completeness"]
    assert sum(f.max_points for f in x.factors) == 100
    assert all(f.kind == "positive" for f in x.factors)
    assert x.action == "Respond to the pending specialist request first."


def test_unknown_is_not_treated_as_negative() -> None:
    x = li.score_lead(THIN)
    kinds = {f.name: f.kind for f in x.factors}
    assert kinds["Budget fit"] == "unknown" and kinds["Urgency"] == "unknown"
    assert kinds["Engagement signals"] == "unknown" and kinds["Clarity of need"] == "negative"
    assert set(x.missing) == {"Company name", "Phone number", "Budget range", "Timeline",
                              "More detail about requirements"}
    assert x.band == "Low" and x.score == 15 + 7


def test_negative_signals_lower_the_score() -> None:
    low_budget = li.score_lead(dict(FULL, budget_range="Under ₹25,000"))     # chatbot starts at ₹25,000
    budget = next(f for f in low_budget.factors if f.name == "Budget fit")
    assert budget.kind == "negative" and budget.points == 5 and "below the lowest published" in budget.evidence
    exploring = li.score_lead(dict(FULL, timeline="Just exploring / No fixed timeline"))
    assert next(f for f in exploring.factors if f.name == "Urgency").kind == "negative"


def test_bands_and_boundaries() -> None:
    assert li.score_lead(dict(FULL, source="form", conversation_context="")).band == "High"   # 85
    medium = li.score_lead(dict(THIN, budget_range="Above ₹1,00,000", timeline="Within 1 month"))
    assert medium.band == "Medium" and 45 <= medium.score < 70


def test_closed_leads_are_grouped_separately_and_scoring_is_deterministic() -> None:
    closed = li.score_lead(dict(FULL, status="Closed"))
    assert closed.group == "Closed" and closed.band == "High" and "closed" in closed.action
    assert li.score_lead(FULL) == li.score_lead(FULL)


@pytest.mark.parametrize("lead", [{}, None, {"service_interest": 5, "budget_range": ["x"], "timeline": None},
                                  {"budget_range": "₹1 crore", "conversation_context": "not json"}])
def test_missing_or_invalid_fields_never_raise(lead) -> None:
    x = li.score_lead(lead)
    assert 0 <= x.score <= 100 and x.band in li.BANDS


def test_score_leads_orders_and_links_latest_handoff() -> None:
    handoffs = [{"id": 1, "lead_id": 2, "status": "Resolved"}, {"id": 5, "lead_id": 2, "status": "Pending"},
                {"id": 6, "lead_id": None, "status": "Pending"}]
    intel = li.score_leads([THIN, FULL, dict(FULL, id=3, status="Closed")], handoffs)
    assert [x.lead_id for x in intel] == [1, 2, 3]
    assert next(x for x in intel if x.lead_id == 2).handoff_status == "Pending"


def test_filters() -> None:
    leads = [FULL, THIN, dict(FULL, id=3, status="Contacted", source="form")]
    intel = li.score_leads(leads, [{"id": 1, "lead_id": 1, "status": "Pending"}])
    by_id = {lead["id"]: lead for lead in leads}
    assert [x.lead_id for x in li.filter_leads(intel, by_id, bands=["Low"])] == [2]
    assert [x.lead_id for x in li.filter_leads(intel, by_id, statuses=["Contacted"])] == [3]
    assert sorted(x.lead_id for x in li.filter_leads(intel, by_id, sources=["form"])) == [2, 3]
    assert [x.lead_id for x in li.filter_leads(intel, by_id, handoff_only=True)] == [1]


# ---------------------------------------------------------------- summary rows (no full records)

def _store(**fields) -> int:
    base = dict(name="Test Person", email="t@x.example.com", company="", phone="",
                service_interest="AI Customer Support Chatbots", budget_range="", timeline="",
                requirement_details="", lead_score="Warm", qualification_reason="r", score_total=50,
                scoring_version="v", source="form", status="New", conversation_context="",
                conversation_summary="")
    base.update(fields)
    lead_id, _, _ = db.create_lead(base, activities=[])
    return lead_id


def test_analysis_rows_score_exactly_like_full_records(isolated_db: Path) -> None:
    db.seed_demo_data_if_empty()
    _store(company="  ", phone="\t", requirement_details="  \n  ", conversation_context="not json")
    _store(company="Acme", phone="+91 1", requirement_details="  " + "x" * 59 + "\n",
           conversation_summary="", source="chat",
           conversation_context=json.dumps({"transcript": [{"role": "user"}, {"role": "assistant"},
                                                           {"role": "user"}, {"role": "user"}]}))
    _store(requirement_details="y" * 100, conversation_summary="z" * 50, budget_range="Under ₹25,000",
           timeline="Within 1 month", conversation_context=json.dumps({"summary": "no transcript"}))
    full = {lead["id"]: lead for lead in db.get_all_leads()}
    rows = db.get_lead_analysis_rows()
    assert len(rows) == len(full) >= 6
    for row in rows:
        assert li.score_lead(row) == li.score_lead(full[row["id"]]), row["id"]


def test_analysis_rows_contain_no_personal_or_free_text_fields(isolated_db: Path) -> None:
    db.seed_demo_data_if_empty()
    rows = db.get_lead_analysis_rows()
    assert rows and not {"name", "email", "phone", "company", "requirement_details",
                         "conversation_context", "conversation_summary", "proposal_draft",
                         "followup_draft"} & set(rows[0])
    full = db.get_all_leads()
    flat = json.dumps(rows, ensure_ascii=False, default=str)
    for lead in full:
        for field in ("name", "email"):
            assert lead[field] not in flat


# ---------------------------------------------------------------- PII removal

PII = ("Priya", "Sharma", "priya@urbancart.example.com", "98765", "UrbanCart", "NXF-FULL", "sam@x.example.com")


def test_anonymized_context_contains_no_identifiers() -> None:
    lead = dict(FULL, requirement_details="I'm Priya Sharma from UrbanCart, mail priya@urbancart.example.com "
                                          "or call +91 98765 43210 or see https://urbancart.example.com. "
                                          "Also cc sam@x.example.com. We need a support chatbot.",
                conversation_summary="Priya (UrbanCart) wants a chatbot.")
    handoff = {"status": "Pending", "reason": "Customer requested a specialist",
               "question": "Can Priya get a call on 98765 43210?"}
    ctx = anonymized_context(lead, li.score_lead(lead, handoff), handoff)
    text = json.dumps(ctx, ensure_ascii=False)
    for value in PII:
        assert value.lower() not in text.lower(), value
    assert not {"name", "email", "phone", "company", "reference_code", "id"} & set(ctx)
    assert "[name]" in text and "[company]" in text and "[email]" in text and "[phone]" in text
    assert "need a support chatbot" in ctx["requirements"]                # business context kept
    assert ctx["company_provided"] is True and ctx["phone_provided"] is True


def test_gemini_request_payload_has_no_pii(isolated_db: Path, fake_client, genai_response) -> None:
    ai = LeadInsightsAI(api_key="")
    ai._client = fake_client(genai_response(json.dumps(_insight(), ensure_ascii=False)))
    lead = dict(FULL, requirement_details="Priya Sharma here, priya@urbancart.example.com, +91 98765 43210. "
                                          "Need a chatbot for UrbanCart orders.")
    result = ai.generate(anonymized_context(lead, li.score_lead(lead)))
    assert result.insight is not None
    sent = ai._client.calls[0]
    everything = sent["contents"][0].parts[0].text + sent["config"].system_instruction
    for value in PII:
        assert value.lower() not in everything.lower(), value
    assert db.get_gemini_usage() == 1


# ---------------------------------------------------------------- insight validation

def _run(fake_client, genai_response, insight: dict, lead: dict = FULL) -> InsightResult:
    ai = LeadInsightsAI(api_key="")
    ai._client = fake_client(genai_response(json.dumps(insight, ensure_ascii=False)))
    return ai.generate(anonymized_context(lead, li.score_lead(lead)))


def test_valid_insight_is_parsed(isolated_db: Path, fake_client, genai_response) -> None:
    result = _run(fake_client, genai_response, _insight())
    assert result.error == "" and isinstance(result.insight, LeadInsight)
    assert "score" not in LeadInsight.model_fields                       # AI cannot set a score


def test_not_configured(isolated_db: Path) -> None:
    result = LeadInsightsAI(api_key="").generate(anonymized_context(FULL, li.score_lead(FULL)))
    assert result.insight is None and result.error == lin.ERROR_NOT_CONFIGURED and not result.gemini_called


@pytest.mark.parametrize("bad", [genai_errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}}),
                                 TimeoutError("timed out")])
def test_api_failures(isolated_db: Path, fake_client, bad: Exception) -> None:
    ai = LeadInsightsAI(api_key="")
    ai._client = fake_client(bad)
    result = ai.generate(anonymized_context(FULL, li.score_lead(FULL)))
    assert result.insight is None and result.error == lin.ERROR_FAILED and result.gemini_called


@pytest.mark.parametrize("text", ["not json", "", json.dumps({"lead_summary": "only"})])
def test_malformed_responses(isolated_db: Path, fake_client, genai_response, text: str) -> None:
    ai = LeadInsightsAI(api_key="")
    ai._client = fake_client(genai_response(text))
    assert ai.generate(anonymized_context(FULL, li.score_lead(FULL))).insight is None


@pytest.mark.parametrize("section", list(LeadInsight.model_fields))
def test_every_section_is_required(isolated_db: Path, fake_client, genai_response, section: str) -> None:
    insight = _insight()
    del insight[section]
    assert _run(fake_client, genai_response, insight).insight is None


@pytest.mark.parametrize("overrides", [
    {"lead_summary": " "}, {"recommended_next_action": ""}, {"followup_draft": ""},
    {"discovery_questions": ["Only one?", "Two?"]},
    {"buying_signals": [{"signal": "Urgent", "evidence": ""}]},
    {"service_fit": {"service": "Blockchain consulting", "reasoning": "x"}},
    {"lead_summary": "This lead will definitely convert this month."},
    {"recommended_next_action": "They will buy the Growth tier."},
    {"followup_draft": "Hi [Name], as we discussed on our call, here is the plan."},
    {"followup_draft": "Hi [Name], reach me at sales@nexiaflow.example.com or +91 99999 88888."},
    {"followup_draft": "Hi [Name], the Growth tier is ₹60,000."},
])
def test_invalid_insights_are_rejected(isolated_db: Path, fake_client, genai_response, overrides: dict) -> None:
    assert _run(fake_client, genai_response, _insight(**overrides)).insight is None


@pytest.mark.parametrize("draft", [
    # the exact sentence from the Phase 5 live response
    "Hi [Name], Thank you for contacting NexiaFlow Solutions. A specialist will be in touch with you shortly.",
    "Hi [Name], our team will contact you tomorrow.",
    "Hi [Name], we will get back to you within 24 hours.",
    "Hi [Name], we have scheduled a call for Monday.",
    "Hi [Name], your request has been assigned to our specialist.",
    "Hi [Name], I've arranged a demo for you.",
])
def test_followup_draft_cannot_promise_unconfirmed_next_steps(isolated_db: Path, fake_client, genai_response,
                                                              draft: str) -> None:
    assert _run(fake_client, genai_response, _insight(followup_draft=draft)).insight is None


@pytest.mark.parametrize("draft", [
    "Hi [Name], thanks for your enquiry about a support chatbot. If it would help, we could set up a "
    "short call — would that suit you?",
    "Hi [Name], could you share which CRM you use? That would help us suggest the right next step.",
])
def test_conditional_followup_drafts_are_accepted(isolated_db: Path, fake_client, genai_response,
                                                  draft: str) -> None:
    assert _run(fake_client, genai_response, _insight(followup_draft=draft)).insight is not None


def test_prompt_forbids_promises(isolated_db: Path, fake_client, genai_response) -> None:
    ai = LeadInsightsAI(api_key="")
    ai._client = fake_client(genai_response(json.dumps(_insight())))
    ai.generate(anonymized_context(FULL, li.score_lead(FULL)))
    assert "Do not promise any next step" in ai._client.calls[0]["config"].system_instruction


def test_missing_information_cannot_be_omitted_when_known(isolated_db: Path, fake_client, genai_response) -> None:
    assert _run(fake_client, genai_response, _insight(missing_information=[]), lead=THIN).insight is None
    assert _run(fake_client, genai_response, _insight(missing_information=[]), lead=FULL).insight is not None


def test_insufficient_evidence_service_fit_and_budget_band_allowed(isolated_db: Path, fake_client,
                                                                   genai_response) -> None:
    ok = _insight(service_fit={"service": lin.NO_FIT, "reasoning": "Not enough detail."},
                  lead_summary="Budget ₹50,000 – ₹1,00,000 was stated.")
    assert _run(fake_client, genai_response, ok).insight is not None


def test_daily_limit(isolated_db: Path, fake_client, genai_response, monkeypatch) -> None:
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 0)
    ai = LeadInsightsAI(api_key="")
    ai._client = fake_client(genai_response(json.dumps(_insight())))
    result = ai.generate(anonymized_context(FULL, li.score_lead(FULL)))
    assert result.insight is None and result.error == lin.ERROR_LIMIT and ai._client.calls == []


# ---------------------------------------------------------------- dashboard (AppTest)

def _admin(login: bool = True) -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    if login:
        at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
        next(b for b in at.button if b.label == "Log in").click().run()
    return at


def _tab_html(at: AppTest) -> str:
    tab = next(t for t in at.tabs if t.label == "Lead Intelligence")
    return "\n".join(h.proto.body for h in tab.get("html"))


def _db_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_not_visible_without_admin_login(isolated_db: Path) -> None:
    at = _admin(login=False)
    assert not any(t.label == "Lead Intelligence" for t in at.tabs)
    assert at.text_input(key="admin_password_input") is not None and not at.dataframe
    home = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    visible = "\n".join(h.proto.body for h in home.get("html") if not h.proto.body.startswith("<style"))
    assert "Lead Intelligence" not in visible                             # stylesheet comments excluded
    assert "Lead Intelligence" not in home.sidebar.radio[0].options


def test_empty_lead_database_shows_empty_state(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    at = _admin()
    assert not at.exception and db.get_all_leads() == []
    tab = next(t for t in at.tabs if t.label == "Lead Intelligence")
    assert any("No leads yet" in i.value for i in tab.info)


def test_dashboard_lists_scored_leads_without_contact_details(isolated_db: Path) -> None:
    at = _admin()                                    # demo leads seeded into the temp database
    assert not at.exception
    leads = db.get_all_leads()
    html = _tab_html(at)
    assert f"<span>Total leads</span><b>{len(leads)}</b>" in html
    assert "High priority — review first" in html
    tab = next(t for t in at.tabs if t.label == "Lead Intelligence")
    table = next(d.value for d in tab.dataframe if "Reference" in d.value.columns)
    assert len(table) == len(leads)
    assert not {"name", "email", "phone", "company"} & {c.lower() for c in table.columns}
    flat = table.astype(str).to_string()
    for lead in leads:
        assert lead["email"] not in flat and lead["name"] not in flat


def test_filters_in_the_dashboard(isolated_db: Path) -> None:
    at = _admin()
    at.multiselect(key="li_sources").set_value(["chat"]).run()
    tab = next(t for t in at.tabs if t.label == "Lead Intelligence")
    expected = sum(1 for lead in db.get_all_leads() if lead["source"] == "chat")
    if expected:
        assert len(next(d.value for d in tab.dataframe if "Reference" in d.value.columns)) == expected
    else:
        assert any("No leads match" in c.value for c in tab.caption)


def test_ai_insights_are_cached_render_draft_unsent_and_change_nothing(isolated_db: Path, monkeypatch) -> None:
    calls = []

    class StubAI:
        def generate(self, context):
            calls.append(context)
            return InsightResult(LeadInsight.model_validate(_insight(
                lead_summary='<img src=x onerror=alert(1)>')), gemini_called=True)

    def no_email(*args, **kwargs):
        raise AssertionError("no email may be sent")

    monkeypatch.setattr(lead_intel_ui, "LeadInsightsAI", StubAI)
    monkeypatch.setattr(automation, "send_email", no_email)
    at = _admin()
    before = (_db_digest(isolated_db), db.get_all_leads(), len(db.get_recent_activities(1000)))
    lead_id = at.selectbox(key="li_selected").value
    at.button(key=f"li_generate_{lead_id}").click().run()
    assert not at.exception and len(calls) == 1
    lead = db.get_lead(lead_id)
    sent = json.dumps(calls[0], ensure_ascii=False)
    for field in ("name", "email", "phone", "company"):
        if lead.get(field):
            assert lead[field] not in sent
    html = _tab_html(at)
    assert "1. Lead summary" in html and "&lt;img" in html and "<img" not in html.split("1. Lead summary", 1)[1]
    draft = next(t for t in at.text_area if t.key.startswith(f"li_draft_{lead_id}_"))
    assert draft.disabled and draft.value.startswith("Hi [Name]")
    at.run()                                                              # revisit: no new request
    assert len(calls) == 1 and any("no new AI request" in c.value for c in at.caption)
    after = (_db_digest(isolated_db), db.get_all_leads(), len(db.get_recent_activities(1000)))
    assert after == before                                               # nothing created/changed


def test_full_record_is_loaded_only_when_insights_are_requested(isolated_db: Path, monkeypatch) -> None:
    # Track only this tab's calls (the existing Leads-tab inspector legitimately loads one record).
    loaded: list[int] = []

    class TrackingDB:
        def __getattr__(self, name):
            return getattr(db, name)

        def get_lead(self, lead_id):
            loaded.append(lead_id)
            return db.get_lead(lead_id)

    class StubAI:
        def generate(self, context):
            return InsightResult(LeadInsight.model_validate(_insight()), gemini_called=True)

    monkeypatch.setattr(lead_intel_ui, "LeadInsightsAI", StubAI)
    monkeypatch.setattr(lead_intel_ui, "db", TrackingDB())
    at = _admin()                                                # browse the tab: no full records
    lead_id = at.selectbox(key="li_selected").value
    assert loaded == []
    at.button(key=f"li_generate_{lead_id}").click().run()
    assert loaded == [lead_id]                                   # exactly one, on explicit request
    at.run()                                                     # cached revisit: none loaded again
    assert loaded == [lead_id]


def test_failure_keeps_score_and_session_cap(isolated_db: Path, monkeypatch) -> None:
    calls = []

    class FailingAI:
        def generate(self, context):
            calls.append(1)
            return InsightResult(None, lin.ERROR_FAILED, gemini_called=True)

    monkeypatch.setattr(lead_intel_ui, "LeadInsightsAI", FailingAI)
    at = _admin()
    lead_id = at.selectbox(key="li_selected").value
    at.button(key=f"li_generate_{lead_id}").click().run()
    tab = next(t for t in at.tabs if t.label == "Lead Intelligence")
    assert any(w.value == lin.ERROR_FAILED for w in tab.warning)
    assert "<small>/100</small>" in _tab_html(at)                           # deterministic score kept
    at.session_state[lead_intel_ui.GENERATED_KEY] = lead_intel_ui.MAX_INSIGHTS_PER_SESSION
    at.button(key=f"li_generate_{lead_id}").click().run()
    assert calls == [1] and any(w.value == lead_intel_ui.SESSION_LIMIT_MESSAGE
                                for w in next(t for t in at.tabs if t.label == "Lead Intelligence").warning)
