"""Phase 4G: Assistant sample questions collapse once a conversation starts (same buttons, keys
and handler), and the Quote view explains required fields / what submitting does and shows the
confirmation above the form. Chat, validation and submission behaviour are unchanged."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app import main as app_main
from app.catalog import NOT_SPECIFIED, SELECT_SERVICE
from app.validation import MIN_REQUIREMENTS
from tests.conftest import MAIN_SCRIPT

SAMPLE_KEYS = ["sample_0", "sample_1", "sample_2"]
# AppTest lists widgets column by column (left column, then right) — the form's two-column
# layout is unchanged, so this is the same order the form has always produced.
QUOTE_INPUTS = [("Full Name *", "q_name"), ("Company / Organization", "q_company"),
                ("Work Email *", "q_email"), ("Phone / WhatsApp Number", "q_phone")]
QUOTE_SELECTS = [("Service of Interest *", "q_service"),
                 ("Target Implementation Timeline", "q_timeline"),
                 ("Estimated Budget Range", "q_budget")]
VALID_QUOTE = dict(q_name="Demo Visitor", q_email="demo.visitor@example.com", q_company="DemoCo",
                   q_service="Workflow & CRM Automation",
                   q_requirements="Automate lead routing from our website into the CRM with alerts.")


def _walk(node):
    yield node
    for child in getattr(node, "children", {}).values():
        yield from _walk(child)


def _sample_buttons(at: AppTest) -> list:
    return [at.button(key=k) for k in SAMPLE_KEYS]


def _samples_expander(at: AppTest):
    return [e for e in at.expander if e.label == app_main.SAMPLES_EXPANDER_LABEL]


@pytest.fixture
def chat(isolated_db: Path) -> AppTest:
    return AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()


@pytest.fixture
def quote(isolated_db: Path) -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Get a Quote / Consultation").run()
    return at


# --------------------------------------------------------------------------------------------
# Assistant
# --------------------------------------------------------------------------------------------

def test_initial_greeting_and_open_sample_questions(chat: AppTest) -> None:
    assert not chat.exception
    assert "NexiaFlow Solutions" in chat.chat_message[0].markdown[0].value     # greeting
    assert any(c.value == "Try a sample question:" for c in chat.caption)
    assert [b.label for b in _sample_buttons(chat)] == list(app_main.SAMPLE_PROMPTS)
    assert not _samples_expander(chat)                                       # not collapsed yet


def test_samples_collapse_in_the_same_run_as_the_first_typed_message(chat: AppTest) -> None:
    chat.chat_input[0].set_value("Hello, what do you offer?").run()
    assert not chat.exception
    assert len(chat.chat_message) == 3                                       # greeting + 2
    expander = _samples_expander(chat)
    assert len(expander) == 1
    assert [b.key for b in expander[0].button] == SAMPLE_KEYS                # still accessible
    assert not any(c.value == "Try a sample question:" for c in chat.caption)


def test_sample_click_runs_the_same_flow_and_collapses_immediately(chat: AppTest) -> None:
    chat.button(key="sample_0").click().run()
    assert not chat.exception
    assert [m.name for m in chat.chat_message] == ["assistant", "user", "assistant"]
    assert chat.chat_message[1].text[0].value == app_main.SAMPLE_PROMPTS[0]  # literal user text
    assert _samples_expander(chat)
    chat.button(key="sample_1").click().run()                                # usable from expander
    assert len(chat.chat_message) == 5
    assert chat.chat_message[3].text[0].value == app_main.SAMPLE_PROMPTS[1]
    events = [a["event_type"] for a in db.get_recent_activities(limit=10)]
    assert events.count("Chat Query") == 2                                   # handled as before


def test_history_survives_reruns_and_clear_chat_restores_samples(chat: AppTest) -> None:
    chat.chat_input[0].set_value("First question").run()
    chat.chat_input[0].set_value("Second question").run()
    history = [(m.name, len(m.children)) for m in chat.chat_message]
    for _ in range(3):
        chat.run()
        assert [(m.name, len(m.children)) for m in chat.chat_message] == history
        assert _samples_expander(chat)
    assert [m.text[0].value for m in chat.chat_message if m.name == "user"] == \
        ["First question", "Second question"]
    chat.button(key="btn_clear_chat").click().run()
    assert len(chat.chat_message) == 1 and not _samples_expander(chat)
    assert any(c.value == "Try a sample question:" for c in chat.caption)


def test_typed_message_still_wins_over_a_sample(chat: AppTest) -> None:
    chat.chat_input[0].set_value("Typed question")
    chat.button(key="sample_2").click().run()
    users = [m.text[0].value for m in chat.chat_message if m.name == "user"]
    assert users == ["Typed question"]                                       # same precedence


# --------------------------------------------------------------------------------------------
# Quote / Consultation
# --------------------------------------------------------------------------------------------

def test_quote_fields_order_labels_keys_and_defaults_unchanged(quote: AppTest) -> None:
    assert [(t.label, t.key) for t in quote.text_input] == QUOTE_INPUTS
    assert [(s.label, s.key) for s in quote.selectbox] == QUOTE_SELECTS
    assert [(a.label, a.key) for a in quote.text_area] == [("Project Requirements & Goals *",
                                                            "q_requirements")]
    assert quote.selectbox(key="q_service").value == SELECT_SERVICE
    assert quote.selectbox(key="q_budget").value == NOT_SPECIFIED
    assert [b.label for b in quote.button] == ["Submit Request"]


def test_instruction_wording_is_accurate_and_promises_nothing_new(quote: AppTest) -> None:
    captions = [c.value for c in quote.caption]
    assert app_main.QUOTE_REQUIRED_HINT in captions and app_main.QUOTE_SUBMIT_EXPLANATION in captions
    hint = app_main.QUOTE_REQUIRED_HINT
    assert f"at least {MIN_REQUIREMENTS} characters" in hint
    for required in ("name", "work email", "service", "description of your project"):
        assert required in hint
    explanation = app_main.QUOTE_SUBMIT_EXPLANATION.lower()
    for claim in ("guarantee", "proposal has been sent", "has reviewed", "already reviewed",
                  "within", "hours", "price"):
        assert claim not in hint.lower() and claim not in explanation


def test_validation_messages_unchanged(quote: AppTest) -> None:
    next(b for b in quote.button if b.label == "Submit Request").click().run()
    errors = {e.value for e in quote.error}
    assert errors == {"Please enter your full name.",
                      "Please enter a valid work email address (e.g. name@company.com).",
                      "Please select the service you are interested in.",
                      f"Please describe your project requirements (at least {MIN_REQUIREMENTS} "
                      "characters)."}
    assert len(db.get_all_leads()) == 3                                      # demo leads only


def test_submission_persists_and_confirmation_is_above_the_form(quote: AppTest) -> None:
    for key in ("q_name", "q_email", "q_company"):
        quote.text_input(key=key).input(VALID_QUOTE[key])
    quote.selectbox(key="q_service").set_value(VALID_QUOTE["q_service"])
    quote.text_area(key="q_requirements").input(VALID_QUOTE["q_requirements"])
    next(b for b in quote.button if b.label == "Submit Request").click().run()
    assert not quote.exception
    lead = db.get_all_leads()[0]
    assert (lead["name"], lead["source"], lead["status"]) == ("Demo Visitor", "form", "New")
    assert quote.text_input(key="q_name").value == ""                        # form reset as before
    nodes = list(_walk(quote.main))
    confirmation = next(i for i, n in enumerate(nodes)
                        if n in list(quote.subheader) and "Thank you" in n.value)
    first_field = next(i for i, n in enumerate(nodes) if n is quote.text_input(key="q_name"))
    assert confirmation < first_field
    page = " ".join(t.value for t in quote.text)
    assert lead["reference_code"] in page


def test_all_three_views_render(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    for view in ("AI Business Assistant", "Get a Quote / Consultation", "Admin Dashboard"):
        at.sidebar.radio[0].set_value(view).run()
        assert not at.exception
