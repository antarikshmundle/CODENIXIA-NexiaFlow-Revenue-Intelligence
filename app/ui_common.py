"""Shared Streamlit helpers: session-state keys and SAFE rendering of untrusted text.

Rule used across the UI: anything a customer (or the model, quoting a customer) wrote is
rendered with `st.text` or inside a dataframe — never with `st.markdown`, `st.write`,
`st.success` etc., which interpret Markdown (links, images). Static labels may use Markdown.
"""

from __future__ import annotations

import streamlit as st

# Navigation. Home (the public landing page) is first, so it is the default view; the three
# original views keep their labels, order and keys.
VIEW_HOME = "Home"
VIEW_AUDIT = "AI Business Growth Audit"
VIEW_MARKETING = "AI Marketing Strategy Generator"
VIEW_AUTOMATION = "AI Automation Opportunity Finder"
VIEW_ASSISTANT = "AI Business Assistant"
VIEW_QUOTE = "Get a Quote / Consultation"
VIEW_ADMIN = "Admin Dashboard"
VIEWS: tuple[str, ...] = (VIEW_HOME, VIEW_AUDIT, VIEW_MARKETING, VIEW_AUTOMATION, VIEW_ASSISTANT,
                          VIEW_QUOTE, VIEW_ADMIN)
NAV_KEY = "nav_view"
PENDING_NAV_KEY = "_pending_nav"


def go_to(view: str) -> None:
    """Navigate to `view` on the next run (the nav widget can't be changed after it renders)."""
    st.session_state[PENDING_NAV_KEY] = view
    st.rerun()


def apply_pending_navigation() -> None:
    """Call BEFORE the navigation widget is created: applies a pending `go_to`."""
    pending = st.session_state.pop(PENDING_NAV_KEY, None)
    if pending in VIEWS:
        st.session_state[NAV_KEY] = pending


def text_field(label: str, value: object) -> None:
    """Render 'label: value' with the value as literal text (no Markdown interpretation)."""
    shown = str(value).strip() if value not in (None, "") else "—"
    st.text(f"{label}: {shown}")


def text_fields(pairs: list[tuple[str, object]]) -> None:
    """Render several label/value pairs as one literal text block."""
    width = max((len(label) for label, _ in pairs), default=0)
    lines = []
    for label, value in pairs:
        shown = str(value).strip() if value not in (None, "") else "—"
        lines.append(f"{label.ljust(width)} : {shown}")
    st.text("\n".join(lines))


def transcript(messages: list[dict]) -> None:
    """Render a stored chat transcript literally (customer and model text are untrusted)."""
    if not messages:
        st.caption("No conversation transcript was captured.")
        return
    for message in messages:
        speaker = "Customer" if message.get("role") == "user" else "Assistant"
        st.text(f"{speaker}: {message.get('content', '')}")
