"""Phase 1: public Home landing page (AI Business Growth Toolkit) and navigation.

Home is presentation only: it is the default view; every public navigation link has a target on
the page; the three planned tools are "Coming Soon" with no buttons or links; the only usable
tool offered is the existing AI Business Assistant; every button lands on an existing view.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app import home_view, ui_theme
from app.config import Config
from app.ui_common import VIEWS
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

PORTFOLIO = "https://antariksh-portfolio-six.vercel.app/"
HOME_BUTTONS = {"home_hero_assistant": "Talk to Our AI Assistant",
                "home_tools_audit": "Start Growth Audit",
                "home_tools_marketing": "Start Marketing Strategy",
                "home_tools_automation": "Find Automation Opportunities",
                "home_tools_assistant": "Open the AI Assistant",
                "home_assistant_cta": "Try AI Business Assistant",
                "home_contact_cta": "Discuss Your Business Needs"}


def _home() -> AppTest:
    return AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()


def _html(at: AppTest) -> str:
    return "\n".join(h.proto.body for h in at.get("html")).replace("&#x27;", "'")


# ---------------------------------------------------------------- rendering & copy

def test_home_is_the_default_view_and_sidebar_keeps_existing_views(isolated_db: Path) -> None:
    at = _home()
    assert not at.exception
    radio = at.sidebar.radio[0]
    assert radio.key == "nav_view" and radio.value == "Home"
    assert list(radio.options) == list(VIEWS) == ["Home", "AI Business Growth Audit",
                                                   "AI Marketing Strategy Generator",
                                                   "AI Automation Opportunity Finder",
                                                   "AI Business Assistant",
                                                   "Get a Quote / Consultation", "Admin Dashboard"]
    assert not at.chat_input and not at.metric and not at.dataframe   # no chat, no admin data


def test_hero_and_introduction_copy(isolated_db: Path) -> None:
    html = _html(_home())
    assert "Your business has untapped potential. Let's find it." in html
    assert ("Discover growth opportunities, identify repetitive tasks and find smarter ways to run "
            "your business — using free AI-powered tools.") in html
    assert "Explore Free AI Tools" in html
    assert ("NexiaFlow brings practical AI-powered business tools together to help you understand "
            "your business, discover opportunities and work smarter.") in html


def test_all_sections_render_in_order(isolated_db: Path) -> None:
    html = _html(_home())
    order = [html.index(f'id="{a}"') for a in
             ("home", "free-ai-tools", "how-it-works", "ai-assistant", "contact")]
    assert order == sorted(order)
    assert "<footer" in html and "Discover opportunities. Automate operations. Grow smarter." in html


def test_how_it_works_has_three_steps_and_separates_future_tools(isolated_db: Path) -> None:
    html = _html(_home())
    steps = html[html.index('id="how-it-works"'):html.index('id="ai-assistant"')]
    for title, text in (("Explore", "Choose a free AI tool."),
                        ("Discover", "Get useful business insights and recommendations."),
                        ("Improve", "Take action or request implementation assistance.")):
        assert f"<strong>{title}</strong><span>{text}</span>" in steps
    assert steps.count("<li>") == 3
    assert ("Available today: the AI Business Growth Audit, the AI Marketing Strategy Generator, "
            "the AI Automation Opportunity Finder and the AI Business Assistant" in steps)
    assert "coming soon" not in steps.lower()


# ---------------------------------------------------------------- public navigation

def test_public_navigation_links_all_have_targets(isolated_db: Path) -> None:
    html = _html(_home())
    nav = html[html.index('class="nf-home-nav"'):html.index("</nav>")]
    assert re.findall(r'href="#[\w-]+">([^<]+)<', nav) == ["Home", "Free AI Tools", "AI Assistant",
                                                          "How It Works", "Contact"]
    targets = set(re.findall(r'href="#([\w-]+)"', html))
    ids = set(re.findall(r'id="([\w-]+)"', html))
    assert targets and targets <= ids                                 # no broken in-page links
    assert not re.findall(r'href="(?!#)', html)                       # no external/dead links on Home


# ---------------------------------------------------------------- tools directory

def test_tools_directory_shows_available_and_coming_soon_tools(isolated_db: Path) -> None:
    html = _html(_home())
    tools = html[html.index('id="free-ai-tools"'):html.index('id="how-it-works"')]
    assert tools.count("Coming Soon") == 0 and tools.count("Available now") == 4
    assert [t[1] for t in home_view.AVAILABLE_TOOLS] == ["AI Business Growth Audit",
                                                         "AI Marketing Strategy Generator",
                                                         "AI Automation Opportunity Finder",
                                                         "AI Business Assistant"]
    for _, title, description in home_view.COMING_SOON_TOOLS:
        card = tools[tools.index(title) - 120: tools.index(title) + len(title) + len(description) + 80]
        assert "Coming Soon" in card and description in card and "href" not in card
    assert home_view.COMING_SOON_TOOLS == ()


def test_only_real_destinations_have_buttons(isolated_db: Path) -> None:
    at = _home()
    assert {b.key: b.label for b in at.main.button} == HOME_BUTTONS   # no Coming Soon buttons
    assert not at.main.get("link_button") and not at.text_input and not at.text_area  # no forms


# ---------------------------------------------------------------- CTAs into existing views

@pytest.mark.parametrize("key", ["home_hero_assistant", "home_tools_assistant", "home_assistant_cta"])
def test_assistant_ctas_open_the_existing_assistant(isolated_db: Path, key: str) -> None:
    at = _home()
    at.button(key=key).click().run()
    assert not at.exception
    assert at.sidebar.radio[0].value == "AI Business Assistant"
    assert at.chat_input and at.button(key="btn_talk_human") is not None


def test_consultation_cta_opens_the_existing_quote_form(isolated_db: Path) -> None:
    at = _home()
    at.button(key="home_contact_cta").click().run()
    assert not at.exception
    assert at.sidebar.radio[0].value == "Get a Quote / Consultation"
    assert at.text_input(key="q_name") is not None and at.text_area(key="q_requirements") is not None


# ---------------------------------------------------------------- safety

def test_home_stores_nothing_and_calls_no_ai(isolated_db: Path, monkeypatch) -> None:
    def _fail(*args, **kwargs):
        raise AssertionError("Home must not call the assistant")
    monkeypatch.setattr("app.agent.BusinessAssistant.generate_response", _fail)
    at = _home()                                    # first run seeds demo data (existing behaviour)
    before = (len(db.get_all_leads()), len(db.get_all_handoff_requests()),
              len(db.get_recent_activities(1000)), db.get_gemini_usage())
    at.run()
    at.run()
    assert not at.exception
    assert (len(db.get_all_leads()), len(db.get_all_handoff_requests()),
            len(db.get_recent_activities(1000)), db.get_gemini_usage()) == before


def test_admin_stays_protected(isolated_db: Path) -> None:
    at = _home()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    assert at.text_input(key="admin_password_input") is not None
    assert not at.metric and not at.dataframe and not at.tabs
    at.text_input(key="admin_password_input").input("wrong-password")
    next(b for b in at.button if b.label == "Log in").click().run()
    assert not at.metric and not at.dataframe
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    assert at.metric and not at.exception


def test_sidebar_brand_uses_growth_toolkit_descriptor(isolated_db: Path) -> None:
    sidebar = "\n".join(h.proto.body for h in _home().sidebar.get("html"))
    assert '<div class="nf-brand-name">NexiaFlow</div>' in sidebar
    tag = re.search(r'<div class="nf-brand-tag">(.*?)</div>', sidebar).group(1)
    assert tag == "AI Business <br>Growth Toolkit"                     # balanced two-line break
    assert re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", "", tag)) == "AI Business Growth Toolkit"
    assert "Revenue Intelligence" not in sidebar


def test_portfolio_link_is_unique_on_home(isolated_db: Path) -> None:
    at = _home()
    links = list(at.get("link_button"))
    assert len(links) == 1 and links[0].proto.url == PORTFOLIO
    assert list(at.sidebar)[-1].type == "link_button"
    assert PORTFOLIO not in _html(at)                                 # not duplicated in the page


def test_assistant_status_note_reflects_configuration(isolated_db: Path, monkeypatch) -> None:
    assert "currently offline" in home_view.assistant_intro_html(False)
    assert "currently offline" not in home_view.assistant_intro_html(True)
    assert "currently offline" in _html(_home())                       # tests run with no key
    monkeypatch.setattr(Config, "gemini_configured", classmethod(lambda cls: True))
    assert "currently offline" not in _html(_home())


def test_copy_makes_no_unsupported_claims() -> None:
    text = " ".join([home_view.NAV_HTML, home_view.HERO_HTML, home_view.INTRO_HTML,
                     *(home_view.available_tool_html(t[1], t[2]) for t in home_view.AVAILABLE_TOOLS),
                     home_view.steps_html(),
                     home_view.STEPS_NOTE_HTML, home_view.assistant_intro_html(True),
                     home_view.CONTACT_HTML, home_view.FOOTER_HTML]
                    + [t[2] for t in home_view.COMING_SOON_TOOLS])
    assert not re.search(r"[₹$]|\d+\s?%|\b\d[\d,]*\+?\s(customers|clients|businesses|leads|users)\b|"
                         r"testimonial|trusted by|@", text, re.IGNORECASE)  # no prices/stats/contacts
    assert "recorded in our activity log" in text                     # chat logging disclosed


# ---------------------------------------------------------------- styles

def test_home_styles_are_scoped_responsive_and_sanitiser_safe() -> None:
    css = ui_theme._SHELL_CSS[ui_theme._SHELL_CSS.index("Home: public landing page"):]
    assert not re.search(r"<[/\w]", css) and "!important" not in css and "st-emotion" not in css
    mobile = css[css.index("@media (max-width: 640px)"):]
    assert "grid-template-columns: minmax(0, 1fr)" in mobile          # steps stack on phones
    assert ".nf-cta { width: 100%; }" in mobile                        # full-width CTAs on phones
    assert 'nth-child(7) [data-testid="stRadioOption"]::before { content: "monitoring"; }' \
        in ui_theme._SHELL_CSS                                         # sidebar icons follow order
