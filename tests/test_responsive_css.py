"""Phase 4F: responsive CSS is confined to mobile/tablet media queries, uses only verified,
scoped `data-testid` hooks, and leaves the desktop stylesheet and app structure unchanged."""

from __future__ import annotations

import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import ui_theme
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD, start_on_assistant

KPI_ROW = ('[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > '
           '[data-testid="stVerticalBlock"] > [data-testid="stElementContainer"] > '
           '[data-testid="stMetric"]) > [data-testid="stColumn"]')
SIDEBAR_NAV = '[data-testid="stSidebar"] [data-testid="stRadioGroup"] label'


def _media_blocks(css: str) -> dict[str, str]:
    """{media condition: block body} using brace matching."""
    blocks = {}
    for match in re.finditer(r"@media\s*([^{]+)\{", css):
        depth, i = 1, match.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        blocks[" ".join(match.group(1).split())] = css[match.end():i - 1]
    return blocks


def _without_media(css: str) -> str:
    out, blocks = css, _media_blocks(css)
    for body in blocks.values():
        out = out.replace(body, "")
    return out


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_responsive_rules_live_only_in_mobile_and_tablet_media_queries() -> None:
    css = _strip_comments(ui_theme._CSS)
    blocks = _media_blocks(css)
    assert set(blocks) == {"(max-width: 640px)", "(min-width: 641px) and (max-width: 1024px)",
                           "(max-width: 1024px)"}
    desktop = _without_media(css)
    assert "stHorizontalBlock" not in desktop and "stRadioGroup" not in desktop
    assert ":has(" not in desktop                       # nothing new applies above 1024px


def test_kpi_rules_two_per_row_on_phones_three_on_tablets() -> None:
    blocks = _media_blocks(_strip_comments(ui_theme._CSS))
    phone, tablet = blocks["(max-width: 640px)"], blocks["(min-width: 641px) and (max-width: 1024px)"]
    assert KPI_ROW in phone and "calc(50% - 8.5px)" in phone
    assert KPI_ROW in tablet and "calc(33.333% - 11px)" in tablet
    for body in (phone, tablet):                        # layout only: no colours, fonts, hiding
        assert not re.search(r"\b(color|font|display\s*:\s*none|visibility|overflow)\b", body)


def test_sidebar_navigation_touch_rows_are_scoped() -> None:
    body = _media_blocks(_strip_comments(ui_theme._CSS))["(max-width: 1024px)"]
    assert SIDEBAR_NAV in body and "min-height: 2.5rem" in body
    assert "position" not in body and "transform" not in body   # no fake auto-close tricks


def test_selectors_are_scoped_data_testid_hooks_without_generated_classes() -> None:
    css = _strip_comments(ui_theme._CSS)
    for body in _media_blocks(css).values():
        for selector in re.findall(r"([^{}]+)\{", body):
            selector = selector.strip()
            assert selector.startswith('[data-testid="'), selector
    assert not re.search(r"st-emotion|\.css-[a-z0-9]|\.e[0-9a-z]{6,}", css)
    assert "<script" not in ui_theme.STYLESHEET.lower() and "javascript" not in css.lower()


def test_stylesheet_is_still_static_and_applied_once_per_run(isolated_db: Path) -> None:
    assert ui_theme.STYLESHEET == f"<style>{ui_theme._CSS}</style>"
    at = start_on_assistant()
    assert not at.exception
    at.sidebar.radio[0].set_value("Admin Dashboard").run()
    at.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in at.button if b.label == "Log in").click().run()
    assert not at.exception
    assert list(at.sidebar.radio[0].options) == ["Home", "AI Business Growth Audit",  # Phases 1–3
                                                 "AI Marketing Strategy Generator",
                                                 "AI Automation Opportunity Finder",
                                                 "AI Business Assistant",
                                                 "Get a Quote / Consultation", "Admin Dashboard"]
    assert [m.label for m in at.metric][:6] == ["Total Leads", "🔥 Hot Leads", "🌤️ Warm Leads",
                                                "❄️ Cold Leads", "Pending Handoffs",
                                                "Follow-ups to Approve"]
