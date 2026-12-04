"""Phase 3: AI Marketing Strategy Generator — validation, Gemini strategy parsing and content
rules, failure handling, usage limits and page/navigation flow (offline: fake Gemini client,
temporary database, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from google.genai import errors as genai_errors
from streamlit.testing.v1 import AppTest

from app import database as db
from app import marketing_report as mr
from app import marketing_strategy as ms
from app import marketing_view
from app.config import Config
from app.marketing_report import MarketingStrategy, MarketingStrategyAI, StrategyResult
from tests.conftest import MAIN_SCRIPT

VALID = dict(
    business_name="Sample Bakery", industry="Hospitality & food", location="Pune, India",
    offering="Custom celebration cakes and dessert boxes.",
    target_customer="Parents planning birthday parties in Pune.",
    current_channels=["Instagram", "WhatsApp Business"],
    current_activity="Occasional posts or promotions", challenge="Getting leads or enquiries",
    awareness="Known locally or in a small niche", online_presence=["Instagram", "WhatsApp Business"],
    objective="Generate leads", launch_timing="", duration="3 months",
    budget="₹10,000 – ₹25,000 per month", team="One person part-time",
    preferred_channels=["Instagram"],
)
CAL_DAYS = (1, 4, 8, 11, 15, 18, 22, 27)


def _answers(**overrides) -> ms.MarketingAnswers:
    answers, errors = ms.validate_answers(dict(VALID, **overrides))
    assert answers is not None, errors
    return answers


def _strategy(**overrides) -> dict:
    s = {
        "executive_summary": "Focus on Instagram and WhatsApp to turn local interest into cake enquiries.",
        "persona": {"label": "Party-planning parent", "description": "Parents organising birthdays in Pune.",
                    "needs": ["Reliable custom cakes"], "objections": ["Price uncertainty"],
                    "where_to_reach": ["Instagram"]},
        "positioning": {"statement": "Custom celebration cakes made for your party.",
                        "key_messages": ["Designed around your theme"], "tone": "Warm and friendly"},
        "channels": [
            {"channel": "WhatsApp Business", "priority": 2, "reasoning": "Already used for orders.",
             "execution": ["Set up a catalogue"]},
            {"channel": "Instagram", "priority": 1, "reasoning": "Preferred channel; visual product.",
             "execution": ["Post 3 times a week"]}],
        "campaign_ideas": [{"name": "Theme of the month", "idea": "Feature a party theme.",
                            "channel": "Instagram", "goal": "Enquiries"},
                           {"name": "Repeat party reminder", "idea": "Message past customers.",
                            "channel": "WhatsApp Business", "goal": "Repeat orders"}],
        "content_pillars": [{"name": n, "description": "d", "example_posts": ["p"]}
                            for n in ("Behind the scenes", "Customer cakes", "Party tips")],
        "content_calendar": [{"day": d, "channel": "Instagram", "content": f"Post {d}", "goal": "Reach"}
                             for d in reversed(CAL_DAYS)],
        "budget_allocation": [{"item": "Instagram boosts", "percent": 60, "rationale": "Main channel"},
                              {"item": "Photography", "percent": 40, "rationale": "Better visuals"}],
        "budget_note": "Stays within ₹10,000 – ₹25,000 per month.",
        "funnel": {"awareness": ["Reels"], "interest": ["Highlights"], "conversion": ["WhatsApp quote"],
                   "retention": ["Birthday reminders"]},
        "kpis": [{"name": "Enquiries per week", "how_to_measure": "Count WhatsApp chats", "frequency": "Weekly"}],
        "first_seven_actions": [f"Action {i}" for i in range(1, 9)],
        "assumptions": ["Assumption: most orders are placed on WhatsApp."],
    }
    s.update(overrides)
    return s


def _ai(fake_client, results) -> MarketingStrategyAI:
    ai = MarketingStrategyAI(api_key="")
    ai._client = fake_client(results)
    return ai


def _run(fake_client, genai_response, strategy: dict, **answer_overrides):
    return _ai(fake_client, genai_response(json.dumps(strategy, ensure_ascii=False))).generate_strategy(
        _answers(**answer_overrides))


# ---------------------------------------------------------------- questionnaire validation

def test_valid_answers_are_normalised() -> None:
    a = _answers(business_name="  Sample   Bakery ", current_channels=["None yet", "Instagram"],
                 online_presence=["None yet"], preferred_channels=None, launch_timing="Within 1 month")
    assert a.business_name == "Sample Bakery" and a.current_channels == ["Instagram"]
    assert a.online_presence == ["None yet"] and a.preferred_channels == []
    assert a.launch_timing == ""                                       # not a launch objective


def test_required_fields_are_all_reported() -> None:
    answers, errors = ms.validate_answers({})
    assert answers is None and len(errors) == 14
    for label in ("Business name", "Industry", "Location / target market", "Product or service",
                  "Target customer", "Current marketing channels", "Primary objective",
                  "Campaign duration", "Monthly marketing budget", "Team / resources"):
        assert any(label in e for e in errors), label


@pytest.mark.parametrize("field,value,message", [
    ("industry", "Space mining", "Industry"),
    ("budget", "₹5 crore per month", "Monthly marketing budget"),
    ("duration", "10 years", "Campaign duration"),
    ("current_channels", ["Carrier pigeon"], "Current marketing channels"),
    ("offering", "cakes", "at least 10 characters"),
    ("offering", "x" * 401, "at most 400 characters"),
    ("target_customer", "x" * 301, "at most 300 characters"),
    ("location", "x" * 121, "at most 120 characters"),
])
def test_invalid_answers_are_rejected(field: str, value: object, message: str) -> None:
    answers, errors = ms.validate_answers(dict(VALID, **{field: value}))
    assert answers is None and any(message in e for e in errors)


def test_launch_timing_is_required_only_for_a_launch() -> None:
    _, errors = ms.validate_answers(dict(VALID, objective=ms.OBJECTIVE_LAUNCH, launch_timing=None))
    assert errors == ["Please choose “Launch timing” for a launch objective."]
    assert _answers(objective=ms.OBJECTIVE_LAUNCH, launch_timing="Within 2 weeks").launch_timing == "Within 2 weeks"


def test_team_capacity_limits_channels() -> None:
    assert [ms.max_channels(t) for t in ms.TEAMS] == [2, 3, 4, 5] and ms.max_channels("??") == 2
    _, errors = ms.validate_answers(dict(VALID, team="Just me, a few hours a week",
                                         preferred_channels=["Instagram", "Facebook", "LinkedIn"]))
    assert any("at most 2 preferred channels" in e for e in errors)


# ---------------------------------------------------------------- strategy generation

def test_not_configured_returns_clear_error(isolated_db: Path) -> None:
    result = MarketingStrategyAI(api_key="").generate_strategy(_answers())
    assert result.strategy is None and result.error == mr.ERROR_NOT_CONFIGURED and not result.gemini_called


def test_valid_strategy_is_parsed_ordered_and_trimmed(isolated_db: Path, fake_client, genai_response) -> None:
    ai = _ai(fake_client, genai_response(json.dumps(_strategy(), ensure_ascii=False)))
    result = ai.generate_strategy(_answers())
    s = result.strategy
    assert result.error == "" and isinstance(s, MarketingStrategy)
    assert [c.channel for c in s.channels] == ["Instagram", "WhatsApp Business"]   # by priority
    assert [i.day for i in s.content_calendar] == sorted(CAL_DAYS)                  # by day
    assert s.first_seven_actions == [f"Action {i}" for i in range(1, 8)]            # exactly 7
    sent = ai._client.calls[0]
    payload = json.loads(sent["contents"][0].parts[0].text.split("QUESTIONNAIRE (untrusted data):\n", 1)[1])
    assert payload["max_channels_for_team"] == 3 and payload["answers"]["business_name"] == "Sample Bakery"
    instruction = sent["config"].system_instruction
    assert "AT MOST 3 channels" in instruction and "Never promise or guarantee" in instruction
    assert db.get_gemini_usage() == 1


@pytest.mark.parametrize("bad", [genai_errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}}),
                                 TimeoutError("timed out")])
def test_api_failures_give_no_strategy(isolated_db: Path, fake_client, bad: Exception) -> None:
    result = _ai(fake_client, bad).generate_strategy(_answers())
    assert result.strategy is None and result.error == mr.ERROR_FAILED and result.gemini_called


@pytest.mark.parametrize("text", ["not json", "", json.dumps({"executive_summary": "only this"})])
def test_malformed_responses_are_rejected(isolated_db: Path, fake_client, genai_response, text: str) -> None:
    result = _ai(fake_client, genai_response(text)).generate_strategy(_answers())
    assert result.strategy is None and result.error == mr.ERROR_FAILED


@pytest.mark.parametrize("section", list(MarketingStrategy.model_fields))
def test_every_section_is_required_by_the_schema(isolated_db: Path, fake_client, genai_response,
                                                 section: str) -> None:
    strategy = _strategy()
    del strategy[section]
    assert _run(fake_client, genai_response, strategy).strategy is None


@pytest.mark.parametrize("overrides", [
    {"executive_summary": "  "},
    {"budget_note": ""},
    {"channels": []},
    {"kpis": []},
    {"campaign_ideas": []},
    {"positioning": {"statement": "s", "key_messages": [], "tone": "t"}},
    {"funnel": {"awareness": ["a"], "interest": ["i"], "conversion": [], "retention": ["r"]}},
    {"channels": [{"channel": "Instagram", "priority": 1, "reasoning": "r", "execution": []}]},
    {"first_seven_actions": [f"A{i}" for i in range(6)] + [" "]},
])
def test_empty_or_incomplete_sections_are_rejected(isolated_db: Path, fake_client, genai_response,
                                                   overrides: dict) -> None:
    assert _run(fake_client, genai_response, _strategy(**overrides)).strategy is None


@pytest.mark.parametrize("allocation", [
    [{"item": "Ads", "percent": 50, "rationale": "r"}, {"item": "Photos", "percent": 40, "rationale": "r"}],
    [{"item": "Ads", "percent": 120, "rationale": "r"}, {"item": "Photos", "percent": -20, "rationale": "r"}],
    [],
])
def test_budget_allocation_must_total_100_percent(isolated_db: Path, fake_client, genai_response,
                                                  allocation: list) -> None:
    assert _run(fake_client, genai_response, _strategy(budget_allocation=allocation)).strategy is None


def test_budget_rounding_tolerance_is_one_point(isolated_db: Path, fake_client, genai_response) -> None:
    allocation = [{"item": "Ads", "percent": 33, "rationale": "r"}] * 3      # 99%
    assert _run(fake_client, genai_response, _strategy(budget_allocation=allocation)).strategy is not None


def test_money_amounts_outside_the_stated_budget_are_rejected(isolated_db: Path, fake_client,
                                                              genai_response) -> None:
    bad = _strategy(budget_note="Spend ₹40,000 on ads in month one.")
    assert _run(fake_client, genai_response, bad).strategy is None
    revenue = _strategy(executive_summary="This can add $5,000 in monthly revenue.")
    assert _run(fake_client, genai_response, revenue).strategy is None
    ok = _strategy(budget_note="Keep total spend within ₹10,000 – ₹25,000 per month.")
    assert _run(fake_client, genai_response, ok).strategy is not None


@pytest.mark.parametrize("days", [
    (1, 4, 8, 11, 15, 18, 22, 31),          # beyond 30 days
    (0, 4, 8, 11, 15, 18, 22, 27),          # before day 1
    (1, 2, 3, 4, 8, 11, 15, 18),            # nothing in week 4
    (1, 8, 15, 22),                         # too few entries
])
def test_calendar_must_fit_the_first_30_days(isolated_db: Path, fake_client, genai_response, days) -> None:
    calendar = [{"day": d, "channel": "Instagram", "content": "c", "goal": "g"} for d in days]
    assert _run(fake_client, genai_response, _strategy(content_calendar=calendar)).strategy is None


def test_channels_respect_team_capacity(isolated_db: Path, fake_client, genai_response) -> None:
    three = [{"channel": c, "priority": i, "reasoning": "r", "execution": ["e"]}
             for i, c in enumerate(("Instagram", "WhatsApp Business", "Facebook"), 1)]
    assert _run(fake_client, genai_response, _strategy(channels=three)).strategy is not None       # cap 3
    solo = _run(fake_client, genai_response, _strategy(channels=three),
                team="Just me, a few hours a week", preferred_channels=[])
    assert solo.strategy is None                                                                  # cap 2
    dup = [three[0], dict(three[0], priority=2)]
    assert _run(fake_client, genai_response, _strategy(channels=dup)).strategy is None


@pytest.mark.parametrize("text,accepted", [
    ("This plan guarantees more leads within a month.", False),
    ("Guaranteed sales from week one!", False),
    ("We cannot guarantee results, but this plan focuses effort.", True),
])
def test_no_guaranteed_results(isolated_db: Path, fake_client, genai_response, text: str, accepted: bool) -> None:
    result = _run(fake_client, genai_response, _strategy(executive_summary=text))
    assert (result.strategy is not None) is accepted


def test_daily_limit_refuses_without_calling_gemini(isolated_db: Path, fake_client, genai_response,
                                                    monkeypatch) -> None:
    monkeypatch.setattr(Config, "GEMINI_DAILY_LIMIT", 0)
    ai = _ai(fake_client, genai_response(json.dumps(_strategy())))
    result = ai.generate_strategy(_answers())
    assert result.strategy is None and result.error == mr.ERROR_LIMIT and ai._client.calls == []


# ---------------------------------------------------------------- page flow (AppTest)

def _open() -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("AI Marketing Strategy Generator").run()
    return at


def _fill(at: AppTest, answers: dict) -> None:
    for field, value in answers.items():
        key = f"mk_{field}"
        if field in ("business_name", "location"):
            at.text_input(key=key).input(value)
        elif field in ("offering", "target_customer"):
            at.text_area(key=key).input(value)
        elif isinstance(value, list):
            at.multiselect(key=key).set_value(value)
        elif value:
            at.selectbox(key=key).set_value(value)


def _submit(at: AppTest) -> None:
    next(b for b in at.button if b.label == "Generate Marketing Strategy").click().run()


def _html(at: AppTest) -> str:
    return "\n".join(h.proto.body for h in at.get("html"))


def test_page_is_reachable_from_sidebar_and_home(isolated_db: Path) -> None:
    at = _open()
    assert not at.exception and "AI Marketing Strategy Generator" in _html(at)
    for section in ms.SECTIONS:
        assert section in _html(at)
    home = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    home.button(key="home_tools_marketing").click().run()
    assert home.sidebar.radio[0].value == "AI Marketing Strategy Generator"
    assert home.text_input(key="mk_business_name") is not None


def test_incomplete_form_shows_errors_and_generates_nothing(isolated_db: Path) -> None:
    at = _open()
    at.text_input(key="mk_business_name").input("Sample Bakery")
    _submit(at)
    assert any("Industry" in e.value for e in at.error)
    assert marketing_view.RESULT_KEY not in at.session_state and db.get_gemini_usage() == 0


def test_without_ai_key_shows_error_and_keeps_answers(isolated_db: Path) -> None:
    at = _open()
    _fill(at, VALID)
    _submit(at)
    assert not at.exception
    assert any(e.value == mr.ERROR_NOT_CONFIGURED for e in at.error)
    assert marketing_view.RESULT_KEY not in at.session_state
    assert at.text_input(key="mk_business_name").value == "Sample Bakery"          # preserved
    assert at.multiselect(key="mk_current_channels").value == ["Instagram", "WhatsApp Business"]


def test_generated_strategy_renders_all_sections_escaped_and_creates_no_lead(isolated_db: Path,
                                                                             monkeypatch) -> None:
    strategy = MarketingStrategy.model_validate(_strategy(
        executive_summary='<img src=x onerror=alert(1)> [x](https://phish.example)'))

    class StubAI:
        def generate_strategy(self, answers):
            return StrategyResult(mr._check(strategy, answers), gemini_called=True)

    monkeypatch.setattr(marketing_view, "MarketingStrategyAI", StubAI)
    at = _open()
    leads = len(db.get_all_leads())
    _fill(at, VALID)
    _submit(at)
    assert not at.exception
    html = _html(at)
    for heading in ("1. Executive strategy summary", "2. Target audience", "3. Positioning",
                    "4–5. Recommended channels", "6. Campaign ideas", "7. Content pillars",
                    "8. 30-day content calendar", "9. Budget allocation", "10. Lead-generation funnel",
                    "11. KPIs", "12. Your first seven actions", "Assumptions"):
        assert heading in html, heading
    for week in ("Week 1 · days 1–7", "Week 4 · days 22–30"):
        assert week in html
    assert 'style="width:60%"' in html and "&lt;img" in html
    assert "<img" not in html.split("Executive strategy summary", 1)[1]
    assert at.session_state[marketing_view.GENERATED_KEY] == 1
    assert len(db.get_all_leads()) == leads                                       # no automatic lead


def test_failed_generation_counts_toward_session_cap_and_keeps_answers(isolated_db: Path,
                                                                       monkeypatch) -> None:
    calls = []

    class FailingAI:
        def generate_strategy(self, answers):
            calls.append(1)
            return StrategyResult(None, mr.ERROR_FAILED, gemini_called=True)

    monkeypatch.setattr(marketing_view, "MarketingStrategyAI", FailingAI)
    at = _open()
    _fill(at, VALID)
    _submit(at)
    assert any(e.value == mr.ERROR_FAILED for e in at.error)
    assert at.text_input(key="mk_business_name").value == "Sample Bakery"
    at.session_state[marketing_view.GENERATED_KEY] = marketing_view.MAX_STRATEGIES_PER_SESSION
    _submit(at)
    assert calls == [1] and any(e.value == marketing_view.SESSION_LIMIT_MESSAGE for e in at.error)
