"""Phase 5A: Assistant workspace redesign — presentation only. Same widget keys, handlers,
navigation and session behaviour; static, truthful markup; scoped shell stylesheet."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import main as app_main
from app import ui_theme
from tests.conftest import MAIN_SCRIPT, start_on_assistant


def _app(isolated_db: Path) -> AppTest:
    return start_on_assistant()


def test_action_buttons_keep_keys_and_get_clear_roles(isolated_db: Path) -> None:
    at = _app(isolated_db)
    assert not at.exception
    clear, human, quote = (at.button(key=k) for k in ("btn_clear_chat", "btn_talk_human",
                                                     "btn_chat_to_quote"))
    assert (clear.label, human.label, quote.label) == ("Clear chat", "Talk to a specialist",
                                                       "Get a quote")
    assert quote.proto.type == "primary" and clear.proto.type == "tertiary"


def test_actions_behave_exactly_as_before(isolated_db: Path) -> None:
    at = _app(isolated_db)
    at.chat_input[0].set_value("Hello").run()
    assert len(at.chat_message) == 3
    at.button(key="btn_clear_chat").click().run()                   # resets the conversation
    assert len(at.chat_message) == 1
    at.button(key="btn_talk_human").click().run()                   # opens the handoff form
    assert at.session_state[app_main.SHOW_HANDOFF_KEY] is True
    at = _app(isolated_db)
    at.button(key="btn_chat_to_quote").click().run()                # navigates to the quote view
    assert at.sidebar.radio[0].value == "Get a Quote / Consultation"


def test_navigation_widget_unchanged(isolated_db: Path) -> None:
    radio = _app(isolated_db).sidebar.radio[0]
    assert radio.label == "Navigation" and radio.key == "nav_view"
    # Phase 1 adds "Home" first; the original three views keep their labels and order.
    assert list(radio.options) == ["Home", "AI Business Growth Audit", "AI Marketing Strategy Generator",
                                   "AI Automation Opportunity Finder", "AI Business Assistant",
                                   "Get a Quote / Consultation", "Admin Dashboard"]


def test_sample_prompts_keep_keys_labels_and_gain_icons(isolated_db: Path) -> None:
    at = _app(isolated_db)
    buttons = [at.button(key=f"sample_{i}") for i in range(len(app_main.SAMPLE_PROMPTS))]
    assert [b.label for b in buttons] == list(app_main.SAMPLE_PROMPTS)
    assert len(app_main.SAMPLE_PROMPT_ICONS) == len(app_main.SAMPLE_PROMPTS)
    assert all(icon.startswith(":material/") for icon in app_main.SAMPLE_PROMPT_ICONS)


def test_hero_markup_is_static_and_reports_real_ai_status() -> None:
    online, offline = ui_theme.assistant_hero_html(True), ui_theme.assistant_hero_html(False)
    assert "Assistant online" in online and "nf-dot--off" not in online
    assert "Assistant offline" in offline and "nf-dot--off" in offline
    for html in (online, offline, ui_theme.BRAND_HTML):
        assert "<script" not in html.lower() and "onerror" not in html.lower()


def test_shell_stylesheet_is_static_scoped_and_separate() -> None:
    css = ui_theme._SHELL_CSS
    assert ui_theme.SHELL_STYLESHEET == f"<style>{css}</style>"
    assert ui_theme.STYLESHEET == f"<style>{ui_theme._CSS}</style>"      # foundation untouched
    for hook in (".st-key-nf_hero", ".st-key-nf_prompts", '[aria-label="Chat message from user"]',
                 '[data-testid="stRadioOption"]', '[data-testid="stChatInput"]'):
        assert hook in css
    assert "javascript" not in css.lower() and "st-emotion" not in css
    assert css.count("!important") == 0


def test_offline_warning_and_greeting_still_render(isolated_db: Path) -> None:
    at = _app(isolated_db)
    assert any("not configured" in w.value for w in at.warning)
    assert "NexiaFlow Solutions" in at.chat_message[0].markdown[0].value
