"""Phase 5B: Quote / Consultation redesign — presentation only. Same widgets, keys, options,
validation, submission and confirmation; static, truthful markup; scoped styles."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app import main as app_main
from app import ui_theme
from app.catalog import BUDGET_CHOICES, SERVICE_CHOICES, TIMELINE_CHOICES
from tests.conftest import MAIN_SCRIPT

NO_NEW_PROMISES = ("guarantee", "price", "proposal has been sent", "already reviewed",
                   "instant", "immediately", "within 1 hour", "same day")


@pytest.fixture
def quote(isolated_db: Path) -> AppTest:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Get a Quote / Consultation").run()
    return at


def test_widgets_keep_labels_keys_options_and_limits(quote: AppTest) -> None:
    assert not quote.exception
    assert list(quote.selectbox(key="q_service").options) == list(SERVICE_CHOICES)
    assert list(quote.selectbox(key="q_budget").options) == list(BUDGET_CHOICES)
    assert list(quote.selectbox(key="q_timeline").options) == list(TIMELINE_CHOICES)
    assert quote.text_area(key="q_requirements").label == "Project Requirements & Goals *"
    assert {t.key for t in quote.text_input} == {"q_name", "q_email", "q_company", "q_phone"}
    submit = next(b for b in quote.button if b.label == "Submit Request")
    assert submit.proto.type == "primary" and len(quote.button) == 1   # no decorative buttons


def test_required_hint_and_submit_explanation_still_shown(quote: AppTest) -> None:
    captions = [c.value for c in quote.caption]
    assert app_main.QUOTE_REQUIRED_HINT in captions
    assert app_main.QUOTE_SUBMIT_EXPLANATION in captions


def test_static_markup_restates_existing_wording_only() -> None:
    hero = ui_theme.quote_hero_html()
    assert "within 24 hours on business days" in hero
    panel = ui_theme.QUOTE_NEXT_STEPS_HTML
    assert "Monday–Friday, 9:00 AM – 6:00 PM IST" in panel and "within 24 hours" in panel.lower()
    for html in (hero, panel, ui_theme.quote_section_html("01", "Project requirements", "x")):
        lowered = html.lower()
        assert "<script" not in lowered and "onerror" not in lowered
        for claim in NO_NEW_PROMISES:
            assert claim not in lowered


def test_validation_and_submission_unchanged(quote: AppTest) -> None:
    next(b for b in quote.button if b.label == "Submit Request").click().run()
    assert len(quote.error) == 4 and len(db.get_all_leads()) == 3
    quote.text_input(key="q_name").input("Demo Visitor")
    quote.text_input(key="q_email").input("demo.visitor@example.com")
    quote.text_input(key="q_phone").input("not-a-phone!")
    quote.selectbox(key="q_service").set_value("Workflow & CRM Automation")
    quote.text_area(key="q_requirements").input("Automate lead routing into our CRM with alerts.")
    next(b for b in quote.button if b.label == "Submit Request").click().run()
    assert any("valid phone number" in e.value for e in quote.error)   # phone rule intact
    assert len(db.get_all_leads()) == 3
    quote.text_input(key="q_phone").input("+91 98765 43210")
    next(b for b in quote.button if b.label == "Submit Request").click().run()
    lead = db.get_all_leads()[0]
    assert lead["name"] == "Demo Visitor" and lead["source"] == "form"
    assert any("Thank you" in s.value for s in quote.subheader)
    assert lead["reference_code"] in " ".join(t.value for t in quote.text)


def test_assistant_to_quote_prefill_still_works(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.session_state[app_main.DETAILS_KEY] = {**at.session_state[app_main.DETAILS_KEY],
                                              "name": "Prefilled Person",
                                              "service_interest": "Workflow & CRM Automation"}
    at.button(key="btn_chat_to_quote").click().run()
    assert at.sidebar.radio[0].value == "Get a Quote / Consultation"
    assert at.text_input(key="q_name").value == "Prefilled Person"
    assert at.selectbox(key="q_service").value == "Workflow & CRM Automation"
    assert any("pre-filled" in i.value for i in at.info)


def test_quote_styles_are_scoped_and_use_verified_hooks() -> None:
    css = ui_theme._SHELL_CSS
    quote_css = css[css.index("Quote / Consultation workspace"):]
    for hook in (".st-key-nf_quote_hero", ".st-key-nf_service", ".st-key-nf_quote_result",
                 '[data-testid="stTextInputRootElement"]', '[data-testid="stSelectbox"] > div > div',
                 '[data-testid="stBaseButton-primaryFormSubmit"]'):
        assert hook in quote_css
    assert "data-baseweb" not in quote_css                    # not rendered by 1.67 selectboxes
    assert "!important" not in css and "st-emotion" not in css
    for selector in re.findall(r"\[data-testid=\"stForm\"\][^{,]*", quote_css):
        assert ":has(.st-key-nf_service)" in selector         # never styles other forms
