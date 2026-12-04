"""Phase 4: AI Automation Opportunity Finder — validation, deterministic scoring and priorities,
human-review rules, Gemini report parsing and content rules, failure handling, usage limits and
page/navigation flow (offline: fake Gemini client, temporary database, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from google.genai import errors as genai_errors
from streamlit.testing.v1 import AppTest

from app import automation_finder as af
from app import automation_report as ar
from app import automation_view
from app import database as db
from app.automation_report import AutomationFinderAI, AutomationReport, AutomationResult
from app.config import Config
from tests.conftest import MAIN_SCRIPT

BOOKING, DATA = "Appointment or booking management", "Data entry and reporting"
HIGH = dict(frequency="Many times a day", hours="More than 20 hours a week",
            volume="More than 500 a month", people="1 person", consistency="Same steps every time",
            errors="Often — mistakes or delays are common")
LOW = dict(frequency="Monthly or less", hours="Under 1 hour a week", volume="Under 20 a month",
           people="4 or more people", consistency="Varies a lot each time", errors="Rarely")
MEDIUM = dict(frequency="Daily", hours="3–8 hours a week", volume="20–100 a month",
              people="2–3 people", consistency="Mostly the same steps", errors="Sometimes")
VALID = dict(
    business_name="Sample Dental Clinic", industry="Healthcare & wellness", team_size="2–10 people",
    functions=["Customer support", "Finance & billing"], tools=["Spreadsheets", "WhatsApp / messaging"],
    processes=[BOOKING, DATA], details={BOOKING: HIGH, DATA: LOW},
    workflow="Patients message on WhatsApp, we check a paper diary and reply by hand.",
    bottleneck="Double bookings happen every week.",
    data_digital="A mix of digital and paper", integrations="Not sure", budget="Under ₹25,000",
    timeline="Within 1 month", approval=af.APPROVAL_CUSTOMER, never_automate=[], review_note="",
)


def _answers(**overrides) -> af.AutomationAnswers:
    answers, errors = af.validate_answers(dict(VALID, **overrides))
    assert answers is not None, errors
    return answers


def _opp(process: str, priority: str, approval: bool = True, **overrides) -> dict:
    o = {"process": process, "current_process": "Done by hand from WhatsApp messages.",
         "proposed_process": "A booking form fills a shared calendar; staff confirm.",
         "trigger": "A new booking request arrives", "input_data": ["Name", "Preferred time"],
         "expected_output": "A confirmed calendar slot", "workflow_steps": ["Capture request", "Check slot", "Confirm"],
         "suitability": "High volume and the same steps every time.", "suitable": True,
         "tool_categories": ["Online booking tool"], "integrations_and_data": ["Calendar access (check availability)"],
         "human_approval_required": approval, "human_approval": "Front desk approves each confirmation.",
         "dependencies": ["Digital calendar"], "complexity": "Medium", "priority": priority,
         "priority_rationale": "Highest score in the assessment."}
    o.update(overrides)
    return o


def _report(**overrides) -> dict:
    r = {"executive_summary": "Bookings are the clearest automation opportunity; reporting is low priority.",
         "bottlenecks": ["Double bookings every week"],
         "opportunities": [_opp(DATA, "Low", approval=False), _opp(BOOKING, "High")],
         "risks": [{"risk": "Patient data exposure", "mitigation": "Limit access and keep consent records."}],
         "roadmap": [{"phase": "Phase 1", "timeframe": "Weeks 1–2", "items": ["Digitise the diary"]},
                     {"phase": "Phase 2", "timeframe": "Weeks 3–6", "items": ["Pilot online booking"]}],
         "kpis": [{"name": "Double bookings per week", "how_to_measure": "Count calendar conflicts"}],
         "first_seven_actions": [f"Action {i}" for i in range(1, 9)],
         "assumptions": ["Assumption: the clinic can use a shared online calendar."]}
    r.update(overrides)
    return r


def _ai(fake_client, results) -> AutomationFinderAI:
    ai = AutomationFinderAI(api_key="")
    ai._client = fake_client(results)
    return ai


def _run(fake_client, genai_response, report: dict, answers=None):
    answers = answers or _answers()
    return _ai(fake_client, genai_response(json.dumps(report, ensure_ascii=False))).generate_report(
        answers, af.assess(answers))


# ---------------------------------------------------------------- questionnaire validation

def test_required_fields_are_all_reported() -> None:
    answers, errors = af.validate_answers({})
    assert answers is None and len(errors) == 14
    for label in ("Business name", "Industry", "Team size", "Main business functions",
                  "Tools you use today", "Repetitive processes", "Where your data lives",
                  "Budget range", "Human approval requirements"):
        assert any(label in e for e in errors), label


def test_valid_answers_are_normalised() -> None:
    a = _answers(tools=["None", "Spreadsheets"], never_automate=[DATA, "Not a selected process"],
                 business_name="  Sample   Dental Clinic ")
    assert a.business_name == "Sample Dental Clinic" and a.tools == ["Spreadsheets"]
    assert a.never_automate == [DATA] and list(a.details) == [BOOKING, DATA]


@pytest.mark.parametrize("overrides,message", [
    ({"details": {BOOKING: HIGH}}, "workload questions for “Data entry and reporting”"),
    ({"details": {BOOKING: HIGH, DATA: dict(LOW, hours="forever")}}, "Data entry and reporting: Time spent"),
    ({"processes": list(af.PROCESS_NAMES)[:6]}, "at most 5 processes"),
    ({"processes": ["Teleportation"]}, "Repetitive processes"),
    ({"workflow": "too short"}, "at least 20 characters"),
    ({"bottleneck": "x" * 501}, "at most 500 characters"),
    ({"approval": "Whatever"}, "Human approval requirements"),
    ({"budget": "₹1 crore"}, "Budget range"),
])
def test_invalid_answers_are_rejected(overrides: dict, message: str) -> None:
    answers, errors = af.validate_answers(dict(VALID, **overrides))
    assert answers is None and any(message in e for e in errors), errors


# ---------------------------------------------------------------- deterministic assessment

def test_scoring_is_deterministic_and_categories_total_100() -> None:
    a = _answers()
    first, second = af.assess(a), af.assess(a)
    assert first == second
    assert sum(c.max_points for c in first.categories) == 100
    assert first.total == sum(c.points for c in first.categories)
    assert [c.name for c in first.categories] == ["Repetition & volume", "Time consumption",
                                                  "Process standardisation", "Error & delay impact",
                                                  "Digital readiness", "Complexity & oversight"]


def test_process_priorities_follow_fixed_thresholds() -> None:
    a = af.assess(_answers(processes=[BOOKING, DATA, "Customer support and FAQs"],
                           details={BOOKING: HIGH, DATA: LOW, "Customer support and FAQs": MEDIUM}))
    by = {p.process: p for p in a.processes}
    assert by[BOOKING].score == 100 and by[BOOKING].priority == "High"
    assert by["Customer support and FAQs"].priority == "Medium" and 40 <= by["Customer support and FAQs"].score < 65
    assert by[DATA].score == 18 and by[DATA].priority == "Low"
    assert [p.process for p in a.processes][0] == BOOKING                       # sorted by score
    assert [p.process for p in a.by_priority("High")] == [BOOKING]


def test_human_review_rules() -> None:
    customer = {p.process: p for p in af.assess(_answers(approval=af.APPROVAL_CUSTOMER)).processes}
    assert customer[BOOKING].human_review and not customer[DATA].human_review
    money = {p.process: p for p in af.assess(_answers(
        approval=af.APPROVAL_MONEY, processes=[BOOKING, "Invoicing and payment reminders"],
        details={BOOKING: HIGH, "Invoicing and payment reminders": MEDIUM})).processes}
    assert money["Invoicing and payment reminders"].human_review and not money[BOOKING].human_review
    never = {p.process: p for p in af.assess(_answers(approval=af.APPROVAL_MINIMAL,
                                                      never_automate=[DATA])).processes}
    assert never[DATA].human_review and "never automated" in never[DATA].review_reason
    assert not never[BOOKING].human_review


def test_more_digital_and_simpler_setups_score_higher() -> None:
    paper = af.assess(_answers(tools=["Paper / notebooks"], data_digital="Mostly paper or in people's heads",
                               integrations="No / we hardly use software"))
    digital = af.assess(_answers(tools=["CRM"], data_digital="Mostly digital (apps, spreadsheets, email)",
                                 integrations="Yes — our tools connect to other tools or have APIs"))
    assert digital.total > paper.total
    assert {c.name: c.points for c in digital.categories}["Digital readiness"] == 15


def test_missing_or_invalid_raw_answers_never_raise() -> None:
    for raw in ({}, None, {"processes": [BOOKING, "x"], "details": "nope"},
                {"processes": [BOOKING], "details": {BOOKING: {"frequency": 3}}}):
        a = af.assess(raw)
        assert 0 <= a.total <= 100
    assert af.assess({}).total == 0 and af.assess({}).processes == ()


# ---------------------------------------------------------------- AI report

def test_not_configured_keeps_assessment_only(isolated_db: Path) -> None:
    result = AutomationFinderAI(api_key="").generate_report(_answers(), af.assess(_answers()))
    assert result.report is None and result.error == ar.ERROR_NOT_CONFIGURED and not result.gemini_called


def test_valid_report_is_parsed_and_ordered(isolated_db: Path, fake_client, genai_response) -> None:
    ai = _ai(fake_client, genai_response(json.dumps(_report(), ensure_ascii=False)))
    answers = _answers()
    result = ai.generate_report(answers, af.assess(answers))
    assert result.error == "" and isinstance(result.report, AutomationReport)
    assert [o.process for o in result.report.opportunities] == [BOOKING, DATA]   # assessment order
    assert len(result.report.first_seven_actions) == 7
    sent = ai._client.calls[0]
    payload = json.loads(sent["contents"][0].parts[0].text.split("ASSESSMENT DATA (untrusted):\n", 1)[1])
    procs = {p["process"]: p for p in payload["assessment"]["processes"]}
    assert procs[BOOKING]["priority"] == "High" and procs[BOOKING]["human_review_required"] is True
    assert "never say NexiaFlow" in sent["config"].system_instruction
    assert db.get_gemini_usage() == 1


@pytest.mark.parametrize("bad", [genai_errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}}),
                                 TimeoutError("timed out")])
def test_api_failures_give_no_report(isolated_db: Path, fake_client, bad: Exception) -> None:
    result = _ai(fake_client, bad).generate_report(_answers(), af.assess(_answers()))
    assert result.report is None and result.error == ar.ERROR_FAILED and result.gemini_called


@pytest.mark.parametrize("text", ["not json", "", json.dumps({"executive_summary": "only"})])
def test_malformed_responses_are_rejected(isolated_db: Path, fake_client, genai_response, text: str) -> None:
    result = _ai(fake_client, genai_response(text)).generate_report(_answers(), af.assess(_answers()))
    assert result.report is None and result.error == ar.ERROR_FAILED


@pytest.mark.parametrize("section", list(AutomationReport.model_fields))
def test_every_section_is_required(isolated_db: Path, fake_client, genai_response, section: str) -> None:
    report = _report()
    del report[section]
    assert _run(fake_client, genai_response, report).report is None


@pytest.mark.parametrize("overrides", [
    {"executive_summary": " "}, {"bottlenecks": []}, {"risks": []}, {"kpis": []},
    {"roadmap": [{"phase": "Only phase", "timeframe": "Now", "items": ["x"]}]},
    {"first_seven_actions": ["a"] * 6},
    {"risks": [{"risk": "Data loss", "mitigation": ""}]},
])
def test_empty_sections_are_rejected(isolated_db: Path, fake_client, genai_response, overrides: dict) -> None:
    assert _run(fake_client, genai_response, _report(**overrides)).report is None


@pytest.mark.parametrize("field,value", [
    ("trigger", ""), ("input_data", []), ("current_process", " "), ("proposed_process", ""),
    ("expected_output", ""), ("workflow_steps", ["Only one step"]), ("tool_categories", []),
    ("human_approval", ""), ("priority_rationale", ""),
])
def test_incomplete_opportunities_are_rejected(isolated_db: Path, fake_client, genai_response,
                                               field: str, value: object) -> None:
    report = _report(opportunities=[_opp(DATA, "Low", approval=False), _opp(BOOKING, "High", **{field: value})])
    assert _run(fake_client, genai_response, report).report is None


@pytest.mark.parametrize("opportunities", [
    [_opp(BOOKING, "Medium"), _opp(DATA, "Low", approval=False)],               # priority changed
    [_opp(BOOKING, "Urgent"), _opp(DATA, "Low", approval=False)],               # invalid priority
    [_opp(BOOKING, "High", complexity="Trivial"), _opp(DATA, "Low", approval=False)],  # invalid complexity
    [_opp(DATA, "Low", approval=False)],                                        # High process missing
    [_opp(BOOKING, "High"), _opp(DATA, "Low", approval=False), _opp("Payroll", "Low")],  # unrelated
    [_opp(BOOKING, "High"), _opp(BOOKING, "High")],                             # duplicate
])
def test_opportunities_must_match_the_assessment(isolated_db: Path, fake_client, genai_response,
                                                 opportunities: list) -> None:
    assert _run(fake_client, genai_response, _report(opportunities=opportunities)).report is None


def test_low_priority_process_may_be_omitted_but_not_medium(isolated_db: Path, fake_client,
                                                            genai_response) -> None:
    # Regression from the Phase 5 live check: the model omitted a Low priority, never-automate
    # process. Low may be omitted; High and Medium may not.
    only_high = _report(opportunities=[_opp(BOOKING, "High")])                  # DATA (Low) omitted
    assert _run(fake_client, genai_response, only_high).report is not None
    answers = _answers(processes=[BOOKING, DATA, "Customer support and FAQs"],
                       details={BOOKING: HIGH, DATA: LOW, "Customer support and FAQs": MEDIUM})
    missing_medium = _report(opportunities=[_opp(BOOKING, "High"), _opp(DATA, "Low", approval=False)])
    assert _run(fake_client, genai_response, missing_medium, answers).report is None


def test_omitted_low_priority_process_is_listed_on_the_page(isolated_db: Path, monkeypatch) -> None:
    class StubAI:
        def generate_report(self, answers, assessment):
            report = AutomationReport.model_validate(_report(opportunities=[_opp(BOOKING, "High")]))
            return AutomationResult(ar._check(report, answers, assessment), gemini_called=True)

    monkeypatch.setattr(automation_view, "AutomationFinderAI", StubAI)
    at = _open()
    _fill(at, VALID)
    at.button(key="af_generate").click().run()
    assert any("Not covered by the AI report" in c.value and DATA in c.value for c in at.caption)


def test_omitted_never_automate_process_stays_visible_with_human_review(isolated_db: Path,
                                                                       monkeypatch) -> None:
    # Approved Phase 4 rule: a Low priority process may be omitted from the AI report, but the
    # deterministic results still list it, and never-automate / human-review stay authoritative.
    answers = dict(VALID, approval=af.APPROVAL_MINIMAL, never_automate=[DATA])

    class StubAI:
        def generate_report(self, answers_, assessment):
            report = AutomationReport.model_validate(_report(opportunities=[_opp(BOOKING, "High", approval=False)]))
            return AutomationResult(ar._check(report, answers_, assessment), gemini_called=True)

    monkeypatch.setattr(automation_view, "AutomationFinderAI", StubAI)
    at = _open()
    _fill(at, answers)
    at.button(key="af_generate").click().run()
    html = _html(at)
    low = html[html.index("Low priority</h4>"):]
    assert DATA in low.split("</div>")[0] and "Human review required" in low.split("</div>")[0]
    assert "never automated without human review" in html
    assert any("Not covered by the AI report" in c.value and DATA in c.value for c in at.caption)
    # and a report that includes the never-automate process must keep its approval step
    with_data = _report(opportunities=[_opp(BOOKING, "High", approval=False),
                                       _opp(DATA, "Low", approval=False)])
    a = _answers(approval=af.APPROVAL_MINIMAL, never_automate=[DATA])
    with pytest.raises(ValueError):
        ar._check(AutomationReport.model_validate(with_data), a, af.assess(a))


def test_approval_description_needed_only_when_approval_is_required(isolated_db: Path, fake_client,
                                                                     genai_response) -> None:
    # Regression from the real Gemini check: a process without an approval step may leave the
    # description empty; a process that requires approval must describe it.
    no_step = _report(opportunities=[_opp(BOOKING, "High"), _opp(DATA, "Low", approval=False, human_approval="")])
    assert _run(fake_client, genai_response, no_step).report is not None
    undescribed = _report(opportunities=[_opp(BOOKING, "High", human_approval=" "),
                                         _opp(DATA, "Low", approval=False)])
    assert _run(fake_client, genai_response, undescribed).report is None


def test_required_human_approval_cannot_be_removed(isolated_db: Path, fake_client, genai_response) -> None:
    report = _report(opportunities=[_opp(BOOKING, "High", approval=False), _opp(DATA, "Low", approval=False)])
    assert _run(fake_client, genai_response, report).report is None
    # a process that does not require review may still add an approval step
    extra = _report(opportunities=[_opp(BOOKING, "High"), _opp(DATA, "Low", approval=True)])
    assert _run(fake_client, genai_response, extra).report is not None


@pytest.mark.parametrize("claim", [
    "This will save 10 hours a week.",
    "Automation reduces errors by 80%.",
    "Guaranteed time savings for your team.",
    "It will eliminate all double bookings.",
    "Bookings become 100% accurate.",
    "NexiaFlow has connected your calendar.",
    "We have already automated your reminders.",
    "Expect ₹50,000 in extra revenue.",
])
def test_unsupported_claims_are_rejected(isolated_db: Path, fake_client, genai_response, claim: str) -> None:
    assert _run(fake_client, genai_response, _report(executive_summary=claim)).report is None


@pytest.mark.parametrize("ok", [
    "Automation can reduce manual re-typing, though results are not guaranteed.",
    "This fits within the Under ₹25,000 budget.",
    "We cannot guarantee savings; benefits depend on adoption.",
])
def test_qualitative_and_budget_statements_are_allowed(isolated_db: Path, fake_client, genai_response,
                                                       ok: str) -> None:
    assert _run(fake_client, genai_response, _report(executive_summary=ok)).report is not None


def test_daily_limit_refuses_without_calling_gemini(isolated_db: Path, fake_client, genai_response,
                                                    monkeypatch) -> None:
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 0)
    ai = _ai(fake_client, genai_response(json.dumps(_report())))
    result = ai.generate_report(_answers(), af.assess(_answers()))
    assert result.report is None and result.error == ar.ERROR_LIMIT and ai._client.calls == []


# ---------------------------------------------------------------- page flow (AppTest)

def _open() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("AI Automation Opportunity Finder").run()
    return at


def _fill(at: AppTest, answers: dict) -> None:
    at.multiselect(key="af_processes").set_value(answers["processes"]).run()   # reveals workload questions
    for field, value in answers.items():
        key = f"af_{field}"
        if field == "details":
            for process, values in value.items():
                for f, v in values.items():
                    at.selectbox(key=automation_view._key(process, f)).set_value(v)
        elif field == "business_name":
            at.text_input(key=key).input(value)
        elif field in ("workflow", "bottleneck", "review_note"):
            if value:
                at.text_area(key=key).input(value)
        elif field == "processes":
            continue
        elif isinstance(value, list):
            at.multiselect(key=key).set_value(value)
        else:
            at.selectbox(key=key).set_value(value)


def _html(at: AppTest) -> str:
    return "\n".join(h.proto.body for h in at.get("html"))


def test_page_reachable_from_sidebar_and_home(isolated_db: Path) -> None:
    at = _open()
    assert not at.exception and "AI Automation Opportunity Finder" in _html(at)
    for section in af.SECTIONS:
        assert section in _html(at)
    home = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    home.button(key="home_tools_automation").click().run()
    assert home.sidebar.radio[0].value == "AI Automation Opportunity Finder"


def test_workload_questions_follow_selected_processes(isolated_db: Path) -> None:
    at = _open()
    assert not any(s.key and s.key.startswith("af_p") for s in at.selectbox)
    at.multiselect(key="af_processes").set_value([BOOKING]).run()
    keys = {s.key for s in at.selectbox if s.key and s.key.startswith("af_p")}
    assert keys == {automation_view._key(BOOKING, f) for f in af.DETAIL_FIELDS}


def test_incomplete_assessment_shows_errors(isolated_db: Path) -> None:
    at = _open()
    at.button(key="af_generate").click().run()
    assert any("Business name" in e.value for e in at.error)
    assert automation_view.RESULT_KEY not in at.session_state


def test_without_ai_shows_assessment_and_honest_message(isolated_db: Path) -> None:
    at = _open()
    _fill(at, VALID)
    at.button(key="af_generate").click().run()
    assert not at.exception
    html = _html(at)
    total = af.assess(_answers()).total
    assert f"{total}<small>/100</small>" in html and "High priority" in html
    assert "Human review required" in html                                    # booking is customer-facing
    assert any(w.value == ar.ERROR_NOT_CONFIGURED for w in at.warning)
    assert "Executive summary" not in html and db.get_gemini_usage() == 0


def test_report_renders_escaped_with_approvals_and_creates_nothing(isolated_db: Path, monkeypatch) -> None:
    leads = None

    class StubAI:
        def generate_report(self, answers, assessment):
            report = AutomationReport.model_validate(_report(
                executive_summary='<img src=x onerror=alert(1)> [x](https://phish.example)'))
            return AutomationResult(ar._check(report, answers, assessment), gemini_called=True)

    monkeypatch.setattr(automation_view, "AutomationFinderAI", StubAI)
    at = _open()
    leads = len(db.get_all_leads())
    _fill(at, VALID)
    at.button(key="af_generate").click().run()
    assert not at.exception
    html = _html(at)
    for heading in ("1. Executive summary", "2. Current operational bottlenecks",
                    "3–10. Automation opportunities", "11. Risks, privacy", "12. Phased implementation roadmap",
                    "13. KPIs", "14. Your first seven actions", "Assumptions", "Trigger", "Input data",
                    "Expected output", "Suggested workflow", "Human approval required", "Dependencies"):
        assert heading in html, heading
    assert automation_view.NOT_EXECUTED_NOTE in html
    assert "&lt;img" in html and "<img" not in html.split("Executive summary", 1)[1]
    assert at.session_state[automation_view.GENERATED_KEY] == 1
    assert len(db.get_all_leads()) == leads


def test_session_cap_keeps_assessment(isolated_db: Path, monkeypatch) -> None:
    calls = []

    class StubAI:
        def generate_report(self, answers, assessment):
            calls.append(1)
            return AutomationResult(None, "x", gemini_called=True)

    monkeypatch.setattr(automation_view, "AutomationFinderAI", StubAI)
    at = _open()
    at.session_state[automation_view.GENERATED_KEY] = automation_view.MAX_REPORTS_PER_SESSION
    _fill(at, VALID)
    at.button(key="af_generate").click().run()
    assert calls == [] and any(w.value == automation_view.SESSION_LIMIT_MESSAGE for w in at.warning)
    assert "Automation Opportunity Score" in _html(at)
