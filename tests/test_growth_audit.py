"""Phase 2: AI Business Growth Audit — validation, deterministic scoring, Gemini report handling
and the page flow (offline: fake Gemini client, temporary database, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from google.genai import errors as genai_errors
from streamlit.testing.v1 import AppTest

from app import audit_report, growth_audit_view
from app import database as db
from app import growth_audit as ga
from app.audit_report import AuditReport, GrowthAuditAI, ReportResult
from tests.conftest import MAIN_SCRIPT

BEST = dict(
    business_name="Acme Interiors", industry="Real estate", stage="Established (3+ years)",
    size="11–50 people", channels=["Referrals / word of mouth", "Website / SEO", "Paid ads"],
    lead_consistency="Steady flow every week", acquisition_challenge="No major challenge",
    conversion="Most enquiries become customers (over half)",
    sales_process="Documented process with planned follow-ups",
    sales_bottleneck="No major bottleneck",
    repeat_customers="Most revenue comes from repeat customers",
    feedback="Regularly and systematically",
    retention_practices=["Loyalty or referral programme", "Regular check-ins / follow-ups",
                         "After-sales support"],
    manual_work="Very little — most routine work is automated",
    tools=["CRM", "Spreadsheets", "Accounting / invoicing software", "Email marketing tool"],
    inefficiency="No major inefficiency", objective="Scale operations",
    biggest_challenge="Hiring fast enough to keep up with project demand.",
    urgency="1 – 3 months", budget="₹50,000 – ₹1,00,000",
)
WEAK = dict(BEST, channels=["Referrals / word of mouth"], lead_consistency="Rare or unpredictable",
            acquisition_challenge="Not enough leads", conversion="We don't track this",
            sales_process="No real process", sales_bottleneck="No follow-up after first contact",
            repeat_customers="Customers rarely come back", feedback="Never",
            retention_practices=["None yet"], manual_work="Almost everything is manual",
            tools=["None"], inefficiency="Data entry and duplicate work")


def _answers(**overrides) -> ga.AuditAnswers:
    answers, errors = ga.validate_answers(dict(BEST, **overrides))
    assert answers is not None, errors
    return answers


def _report_json(**overrides) -> str:
    report = {
        "executive_summary": "Acme Interiors has strong sales foundations; scaling depends on delivery capacity.",
        "strengths": ["Documented sales process with planned follow-ups"],
        "bottlenecks": ["Hiring fast enough to keep up with project demand"],
        "category_observations": [{"category": c, "observation": f"{c} practices are systematic."}
                                  for c in ("Marketing", "Sales", "Retention", "Operations")],
        "recommendations": [{"priority": p, "title": f"Recommendation {p}",
                             "rationale": "Based on the stated objective to scale operations."}
                            for p in (2, 1, 3)],
        "action_plan": {"immediate": ["List open roles"], "short_term": ["Document onboarding"],
                        "medium_term": ["Review capacity monthly"]},
        "kpis": [{"name": "Project lead time", "why": "Shows whether delivery keeps pace."}],
        "assumptions": ["Assumption: demand is steady because leads arrive weekly."],
    }
    report.update(overrides)
    return json.dumps(report, ensure_ascii=False)


# ---------------------------------------------------------------- validation

def test_valid_answers_pass_and_are_normalised() -> None:
    answers = _answers(business_name="  Acme  Interiors ", tools=["None", "CRM"],
                       retention_practices=["None yet", "After-sales support"])
    assert answers.business_name == "Acme Interiors"
    assert answers.tools == ["CRM"] and answers.retention_practices == ["After-sales support"]


def test_empty_submission_lists_every_missing_answer() -> None:
    answers, errors = ga.validate_answers({})
    assert answers is None and len(errors) == len(ga.AuditAnswers.model_fields)
    assert "Please enter your business name." in errors


@pytest.mark.parametrize("field,value,message", [
    ("industry", "Space mining", "Industry"),
    ("channels", [], "Main marketing channels"),
    ("channels", ["Carrier pigeon"], "Main marketing channels"),
    ("conversion", None, "Enquiries that become customers"),
    ("budget", "₹9,99,999", "Investment range"),
    ("biggest_challenge", "short", "at least 10 characters"),
    ("biggest_challenge", "x" * 501, "at most 500 characters"),
    ("business_name", "x" * 151, "at most 150 characters"),
])
def test_invalid_answers_are_rejected(field: str, value: object, message: str) -> None:
    answers, errors = ga.validate_answers(dict(BEST, **{field: value}))
    assert answers is None and any(message in e for e in errors)


# ---------------------------------------------------------------- scoring

def test_best_answers_score_100_and_weak_answers_score_low() -> None:
    best, weak = ga.score_audit(_answers()), ga.score_audit(_answers(**{k: WEAK[k] for k in WEAK}))
    assert best.total == 100 and best.band == "Optimised"
    assert [c.points for c in best.categories] == [25, 25, 25, 25]
    assert weak.total < 25 and weak.band == "Foundational"


def test_scoring_is_deterministic_and_consistent() -> None:
    answers = _answers(conversion="Some do (a quarter to half)", tools=["Spreadsheets"])
    first, second = ga.score_audit(answers), ga.score_audit(answers)
    assert first == second
    assert [c.name for c in first.categories] == ["Marketing", "Sales", "Retention", "Operations"]
    for c in first.categories:
        assert c.max_points == 25 and c.points == sum(f.points for f in c.factors) <= 25
    assert first.total == sum(c.points for c in first.categories)


@pytest.mark.parametrize("total,band", [(0, "Foundational"), (39, "Foundational"),
                                        (40, "Developing"), (60, "Established"), (80, "Optimised")])
def test_bands(total: int, band: str) -> None:
    assert next(b for minimum, b, _ in ga.BANDS if total >= minimum) == band


def test_missing_or_invalid_raw_answers_never_raise() -> None:
    for raw in ({}, None, {"channels": "Paid ads", "conversion": 7, "tools": [None, "CRM", 3]},
                {"lead_consistency": "made up"}):
        score = ga.score_audit(raw)
        assert 0 <= score.total <= 100
    assert ga.score_audit({}).total == 0
    assert ga.score_audit({"tools": [None, "CRM", 3]}).total == 4      # only the valid CRM counts


def test_score_does_not_use_profile_or_goal_answers() -> None:
    a = ga.score_audit(_answers())
    b = ga.score_audit(_answers(business_name="Other Co", industry="Other", objective="Get more customers",
                                urgency="Within 1 month", budget="Prefer not to say",
                                biggest_challenge="Something completely different."))
    assert a == b


# ---------------------------------------------------------------- AI report

def _ai(fake_client, results) -> GrowthAuditAI:
    ai = GrowthAuditAI(api_key="")
    ai._client = fake_client(results)
    return ai


def test_report_not_configured_returns_score_only_message(isolated_db: Path) -> None:
    result = GrowthAuditAI(api_key="").generate_report(_answers(), ga.score_audit(_answers()))
    assert result.report is None and result.error == audit_report.ERROR_NOT_CONFIGURED
    assert not result.gemini_called


def test_valid_report_is_parsed_sorted_and_receives_the_fixed_score(
        isolated_db: Path, fake_client, genai_response) -> None:
    ai = _ai(fake_client, genai_response(_report_json()))
    answers, score = _answers(), ga.score_audit(_answers())
    result = ai.generate_report(answers, score)
    assert result.error == "" and isinstance(result.report, AuditReport)
    assert [r.priority for r in result.report.recommendations] == [1, 2, 3]
    sent = ai._client.calls[0]
    payload = json.loads(sent["contents"][0].parts[0].text.split("AUDIT DATA (untrusted):\n", 1)[1])
    assert payload["growth_score"]["total"] == score.total == 100
    assert payload["answers"]["business_name"] == "Acme Interiors"
    assert "Do not invent" in sent["config"].system_instruction
    assert db.get_gemini_usage() == 1


@pytest.mark.parametrize("bad", [
    genai_errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}}),
    TimeoutError("timed out"),
])
def test_api_errors_give_no_report(isolated_db: Path, fake_client, bad: Exception) -> None:
    result = _ai(fake_client, bad).generate_report(_answers(), ga.score_audit(_answers()))
    assert result.report is None and result.error == audit_report.ERROR_FAILED and result.gemini_called


@pytest.mark.parametrize("text", [
    "not json",
    "",
    _report_json(recommendations=[{"priority": 1, "title": "Only one", "rationale": "x"}]),
    _report_json(executive_summary=" "),
    _report_json(action_plan={"immediate": [], "short_term": ["a"], "medium_term": ["b"]}),
    _report_json(strengths=["Your revenue is ₹45 lakh a year"]),            # invented amount
    _report_json(kpis=[{"name": "Ad spend", "why": "Keep it under $500 a month"}]),
])
def test_invalid_or_ungrounded_reports_are_rejected(isolated_db: Path, fake_client, genai_response,
                                                    text: str) -> None:
    result = _ai(fake_client, genai_response(text)).generate_report(_answers(), ga.score_audit(_answers()))
    assert result.report is None and result.error == audit_report.ERROR_FAILED


@pytest.mark.parametrize("categories", [
    ("Marketing", "Sales", "Retention"),                       # Operations missing
    ("Marketing", "Marketing", "Sales", "Operations"),         # Retention missing (duplicate instead)
])
def test_all_four_category_observations_are_required(isolated_db: Path, fake_client, genai_response,
                                                     categories: tuple[str, ...]) -> None:
    obs = [{"category": c, "observation": "x"} for c in categories]
    result = _ai(fake_client, genai_response(_report_json(category_observations=obs))).generate_report(
        _answers(), ga.score_audit(_answers()))
    assert result.report is None and result.error == audit_report.ERROR_FAILED


def test_empty_category_observation_does_not_count(isolated_db: Path, fake_client, genai_response) -> None:
    obs = [{"category": c, "observation": "x" if c != "Sales" else " "}
           for c in ("Marketing", "Sales", "Retention", "Operations")]
    result = _ai(fake_client, genai_response(_report_json(category_observations=obs))).generate_report(
        _answers(), ga.score_audit(_answers()))
    assert result.report is None


def test_budget_band_from_the_answers_may_be_mentioned(isolated_db: Path, fake_client, genai_response) -> None:
    text = _report_json(strengths=["You can invest ₹50,000 – ₹1,00,000 in improvements"])
    result = _ai(fake_client, genai_response(text)).generate_report(_answers(), ga.score_audit(_answers()))
    assert result.report is not None


def test_more_than_five_recommendations_are_trimmed(isolated_db: Path, fake_client, genai_response) -> None:
    recs = [{"priority": p, "title": f"R{p}", "rationale": "x"} for p in range(7, 0, -1)]
    result = _ai(fake_client, genai_response(_report_json(recommendations=recs))).generate_report(
        _answers(), ga.score_audit(_answers()))
    assert [r.priority for r in result.report.recommendations] == [1, 2, 3, 4, 5]


def test_daily_limit_refuses_without_calling_gemini(isolated_db: Path, fake_client, genai_response,
                                                    monkeypatch) -> None:
    from app.config import Config
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 0)
    ai = _ai(fake_client, genai_response(_report_json()))
    result = ai.generate_report(_answers(), ga.score_audit(_answers()))
    assert result.report is None and result.error == audit_report.ERROR_LIMIT and ai._client.calls == []


# ---------------------------------------------------------------- page flow (AppTest)

def _open_audit() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("AI Business Growth Audit").run()
    return at


def _fill(at: AppTest, answers: dict) -> None:
    for field, value in answers.items():
        key = f"ga_{field}"
        if field in ("business_name",):
            at.text_input(key=key).input(value)
        elif field == "biggest_challenge":
            at.text_area(key=key).input(value)
        elif isinstance(value, list):
            at.multiselect(key=key).set_value(value)
        else:
            at.selectbox(key=key).set_value(value)


def _generate(at: AppTest) -> None:
    next(b for b in at.button if b.label == "Generate My Growth Audit").click().run()


def test_page_is_reachable_and_lists_all_sections(isolated_db: Path) -> None:
    at = _open_audit()
    assert not at.exception
    html = "\n".join(h.proto.body for h in at.get("html"))
    assert "AI Business Growth Audit" in html
    for section in ga.SECTIONS:
        assert section in html
    assert any(b.label == "Generate My Growth Audit" for b in at.button)


def test_incomplete_questionnaire_shows_errors_and_no_result(isolated_db: Path) -> None:
    at = _open_audit()
    at.text_input(key="ga_business_name").input("Acme")
    _generate(at)
    assert not at.exception
    assert any("Industry" in e.value for e in at.error)
    assert growth_audit_view.RESULT_KEY not in at.session_state


def test_full_audit_without_ai_shows_score_and_honest_message(isolated_db: Path) -> None:
    at = _open_audit()
    _fill(at, BEST)
    _generate(at)
    assert not at.exception
    html = "\n".join(h.proto.body for h in at.get("html"))
    assert "100<small>/100</small>" in html and "Optimised" in html
    assert any(w.value == audit_report.ERROR_NOT_CONFIGURED for w in at.warning)   # no fake report
    assert "Executive summary" not in html
    assert db.get_gemini_usage() == 0


def test_full_audit_with_ai_report_renders_escaped_report(isolated_db: Path, monkeypatch) -> None:
    evil = AuditReport.model_validate_json(_report_json(
        executive_summary='<img src=x onerror=alert(1)> [click](https://phish.example)'))

    class StubAI:
        def generate_report(self, answers, score):
            assert score.total == ga.score_audit(answers).total             # score passed in, fixed
            return ReportResult(evil, gemini_called=True)

    monkeypatch.setattr(growth_audit_view, "GrowthAuditAI", StubAI)
    at = _open_audit()
    _fill(at, BEST)
    _generate(at)
    html = "\n".join(h.proto.body for h in at.get("html"))
    for heading in ("Executive summary", "Current strengths", "Main growth bottlenecks",
                    "Category observations", "Prioritised recommendations", "Action plan",
                    "KPIs to track", "Assumptions"):
        assert heading in html
    assert "<img" not in html.split("Executive summary", 1)[1] and "&lt;img" in html
    assert at.session_state[growth_audit_view.REPORTS_USED_KEY] == 1


def test_session_report_limit_keeps_score(isolated_db: Path, monkeypatch) -> None:
    calls = []

    class StubAI:
        def generate_report(self, answers, score):
            calls.append(1)
            return ReportResult(None, "x", gemini_called=True)

    monkeypatch.setattr(growth_audit_view, "GrowthAuditAI", StubAI)
    at = _open_audit()
    at.session_state[growth_audit_view.REPORTS_USED_KEY] = growth_audit_view.MAX_REPORTS_PER_SESSION
    _fill(at, BEST)
    _generate(at)
    assert calls == [] and any(w.value == growth_audit_view.SESSION_LIMIT_MESSAGE for w in at.warning)
    assert "100<small>/100</small>" in "\n".join(h.proto.body for h in at.get("html"))


def test_contact_is_optional_requires_consent_and_stores_one_lead(isolated_db: Path) -> None:
    at = _open_audit()
    _fill(at, BEST)
    _generate(at)
    leads_before = len(db.get_all_leads())                      # demo seed only; audit stored nothing
    at.text_input(key="ga_contact_name").input("Priya QA")
    at.text_input(key="ga_contact_email").input("priya@qa.example.com")
    at.selectbox(key="ga_contact_interest").set_value("Workflow & CRM Automation")
    next(b for b in at.button if b.label == "Request a follow-up").click().run()
    assert any("consent" in e.value for e in at.error) and len(db.get_all_leads()) == leads_before

    at.checkbox(key="ga_contact_consent").check()
    next(b for b in at.button if b.label == "Request a follow-up").click().run()
    assert not at.exception
    leads = db.get_all_leads()
    assert len(leads) == leads_before + 1
    lead = next(l for l in leads if l["email"] == "priya@qa.example.com")
    assert lead["company"] == "Acme Interiors" and lead["source"] == "form"
    assert lead["budget_range"] == "₹50,000 – ₹1,00,000" and lead["timeline"] == "1 – 3 months"
    assert "Growth Score 100/100" in lead["requirement_details"]
    assert any("captured via growth_audit" in a["description"]
               for a in db.get_lead_activities(lead["id"]))
    assert any(lead["reference_code"] in s.value for s in at.success)
    assert not any(b.label == "Request a follow-up" for b in at.button)  # no second submission


def test_invalid_contact_details_store_nothing(isolated_db: Path) -> None:
    at = _open_audit()
    _fill(at, BEST)
    _generate(at)
    before = len(db.get_all_leads())
    at.text_input(key="ga_contact_name").input("Priya QA")
    at.text_input(key="ga_contact_email").input("not-an-email")
    at.checkbox(key="ga_contact_consent").check()
    next(b for b in at.button if b.label == "Request a follow-up").click().run()
    assert any("email" in e.value.lower() for e in at.error) and len(db.get_all_leads()) == before


def test_home_links_to_the_audit(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.button(key="home_tools_audit").click().run()
    assert not at.exception and at.sidebar.radio[0].value == "AI Business Growth Audit"
    assert at.text_input(key="ga_business_name") is not None
