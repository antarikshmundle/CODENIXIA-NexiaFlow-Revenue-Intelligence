"""Sidebar developer-portfolio link: one native link button, last in the sidebar, on every view."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import ui_theme
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

URL = "https://antariksh-portfolio-six.vercel.app/"


def _links(at: AppTest) -> list:
    return list(at.sidebar.get("link_button"))


def _assert_single_portfolio_link_last(at: AppTest) -> None:
    assert not at.exception
    links = _links(at)
    assert len(links) == 1                                   # no duplicates
    link = links[0]
    assert link.proto.label == "Visit My Portfolio" and link.proto.url == URL
    assert list(at.sidebar)[-1].type == "link_button"         # last sidebar item (flattened tree)


@pytest.mark.parametrize("view", ["Home", "AI Business Growth Audit", "AI Marketing Strategy Generator",
                                  "AI Automation Opportunity Finder",
                                  "AI Business Assistant",
                                  "Get a Quote / Consultation", "Admin Dashboard"])
def test_link_on_every_view(isolated_db: Path, view: str) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value(view).run()
    _assert_single_portfolio_link_last(at)
    assert at.sidebar.radio[0].options == ["Home", "AI Business Growth Audit",
                                           "AI Marketing Strategy Generator",
                                           "AI Automation Opportunity Finder", "AI Business Assistant",
                                           "Get a Quote / Consultation", "Admin Dashboard"]


def test_link_stays_below_logout_after_admin_login(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    assert [b.label for b in at.sidebar.button] == ["Logout"]           # admin controls unchanged
    _assert_single_portfolio_link_last(at)


def test_link_is_static_and_styles_are_scoped() -> None:
    assert ui_theme.PORTFOLIO_URL == URL and ui_theme.PORTFOLIO_URL.startswith("https://")
    css = ui_theme._SHELL_CSS[ui_theme._SHELL_CSS.index("developer portfolio link"):]
    assert ".st-key-nf_portfolio" in css and "!important" not in css and "st-emotion" not in css
