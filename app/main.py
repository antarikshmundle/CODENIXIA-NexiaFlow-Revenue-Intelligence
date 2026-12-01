"""Streamlit entry point for the Business Growth Copilot (NexiaFlow Solutions).

Run from the project root with:
    streamlit run app/main.py

This module only handles UI concerns: page setup, startup initialisation, sidebar
navigation and rendering of each view. Configuration lives in `app.config` and all
persistence in `app.database`.
"""

from __future__ import annotations

import sys
from pathlib import Path

# `streamlit run app/main.py` puts `app/` (not the project root) on sys.path. Add the root so
# absolute imports such as `from app.config import Config` resolve.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import hmac  # noqa: E402

import streamlit as st  # noqa: E402

from app import database as db  # noqa: E402
from app.config import Config, load_knowledge_base  # noqa: E402

VIEW_ASSISTANT = "AI Business Assistant"
VIEW_QUOTE = "Get a Quote / Consultation"
VIEW_ADMIN = "Admin Dashboard"
VIEWS: tuple[str, ...] = (VIEW_ASSISTANT, VIEW_QUOTE, VIEW_ADMIN)

_AUTH_KEY = "admin_authenticated"
_FLASH_KEY = "admin_flash_message"


# --------------------------------------------------------------------------------------------
# Startup
# --------------------------------------------------------------------------------------------

def initialise_app() -> bool:
    """Create tables and seed demo data, reporting any failure in the UI.

    Both calls are idempotent and cheap, so they run on every rerun; this also recovers
    automatically if the database file is deleted while the app is running.

    Returns:
        True if the database is ready, False otherwise.
    """
    try:
        db.init_db()
        db.seed_demo_data_if_empty()
        return True
    except Exception as exc:  # show any startup problem instead of crashing
        st.error(f"Startup failed while initialising the database: {exc}")
        return False


# --------------------------------------------------------------------------------------------
# View: AI Business Assistant (Phase 2 placeholder)
# --------------------------------------------------------------------------------------------

def render_assistant_view() -> None:
    """Placeholder for the grounded Gemini assistant, plus a knowledge base preview."""
    st.header("🤖 AI Business Assistant")
    st.info(
        "**Phase 2 placeholder.** The grounded Gemini AI Business Assistant and the Human "
        "Escalation module will be connected in Phase 2. The assistant will answer only from "
        "the knowledge base previewed below."
    )

    with st.expander("📚 Knowledge Base preview (knowledge_base/company_info.md)"):
        try:
            kb_text = load_knowledge_base()
        except (FileNotFoundError, OSError) as exc:
            st.error(str(exc))
        else:
            st.caption(f"Loaded {len(kb_text):,} characters from `{Config.KB_PATH.name}`.")
            st.markdown(kb_text)


# --------------------------------------------------------------------------------------------
# View: Get a Quote / Consultation (Phase 3 placeholder)
# --------------------------------------------------------------------------------------------

def render_quote_view() -> None:
    """Placeholder for the lead capture and qualification workflow."""
    st.header("📝 Get a Quote / Consultation")
    st.info(
        "**Phase 3 placeholder.** Smart Lead Capture, AI Lead Qualification (Hot / Warm / "
        "Cold) and the Automated Follow-Up email workflow will be connected in Phase 3."
    )


# --------------------------------------------------------------------------------------------
# View: Admin Dashboard
# --------------------------------------------------------------------------------------------

def _render_login() -> None:
    """Render the admin password form and authenticate against `Config.ADMIN_PASSWORD`."""
    st.write("Please log in to view leads, activity and handoff requests.")
    with st.form("admin_login"):
        password = st.text_input("Admin password", type="password")
        submitted = st.form_submit_button("Log in")

    if submitted:
        # Constant-time comparison avoids leaking information through response timing.
        if hmac.compare_digest(password.encode(), Config.ADMIN_PASSWORD.encode()):
            st.session_state[_AUTH_KEY] = True
            st.rerun()
        else:
            st.error("Incorrect password.")


def _render_kpis(leads: list[dict], handoffs: list[dict]) -> None:
    """Render the top-row KPI metrics."""
    scores = [lead["lead_score"] for lead in leads]
    cols = st.columns(5)
    cols[0].metric("Total Leads", len(leads))
    cols[1].metric("🔥 Hot Leads", scores.count("Hot"))
    cols[2].metric("🌤️ Warm Leads", scores.count("Warm"))
    cols[3].metric("❄️ Cold Leads", scores.count("Cold"))
    cols[4].metric("Pending Handoffs", sum(1 for h in handoffs if h["status"] == "Pending"))


def _render_status_updater(leads: list[dict]) -> None:
    """Render a form to change a lead's status, logging the change as an activity."""
    leads_by_id = {lead["id"]: lead for lead in leads}

    with st.form("update_lead_status"):
        col_lead, col_status, col_button = st.columns([3, 2, 1], vertical_alignment="bottom")
        lead_id = col_lead.selectbox(
            "Lead",
            options=list(leads_by_id),
            format_func=lambda i: f"#{i} — {leads_by_id[i]['name']} "
                                  f"({leads_by_id[i]['lead_score']}, {leads_by_id[i]['status']})",
        )
        new_status = col_status.selectbox("New status", options=db.LEAD_STATUSES)
        submitted = col_button.form_submit_button("Update status")

    if not submitted:
        return

    old_status = leads_by_id[lead_id]["status"]
    if new_status == old_status:
        st.warning(f"Lead #{lead_id} is already '{old_status}'.")
        return

    try:
        if not db.update_lead_status(lead_id, new_status):
            st.error(f"Lead #{lead_id} no longer exists.")
            return
        db.log_activity(
            event_type="Status Changed",
            description=f"Lead #{lead_id} status changed from '{old_status}' to '{new_status}'.",
            lead_id=lead_id,
        )
    except Exception as exc:
        st.error(f"Could not update lead status: {exc}")
        return

    # Show the confirmation after the rerun that refreshes the tables.
    st.session_state[_FLASH_KEY] = f"Lead #{lead_id} updated: '{old_status}' → '{new_status}'."
    st.rerun()


def render_admin_view() -> None:
    """Password-protected dashboard of leads, activity timeline and handoff queue."""
    st.header("📊 Admin Dashboard")

    if not st.session_state.get(_AUTH_KEY):
        _render_login()
        return

    if st.sidebar.button("Logout"):
        st.session_state[_AUTH_KEY] = False
        st.rerun()

    if flash := st.session_state.pop(_FLASH_KEY, None):
        st.success(flash)

    try:
        leads = db.get_all_leads()
        activities = db.get_recent_activities(limit=20)
        handoffs = db.get_all_handoff_requests()
    except Exception as exc:
        st.error(f"Could not load dashboard data: {exc}")
        return

    _render_kpis(leads, handoffs)
    st.divider()

    st.subheader("1. Captured Leads")
    if leads:
        st.dataframe(leads, width="stretch", hide_index=True)
        _render_status_updater(leads)
    else:
        st.caption("No leads captured yet.")

    st.subheader("2. Recent Automation & Activity Timeline")
    if activities:
        st.dataframe(activities, width="stretch", hide_index=True)
    else:
        st.caption("No activity recorded yet.")

    st.subheader("3. Human Handoff Queue")
    if handoffs:
        st.dataframe(handoffs, width="stretch", hide_index=True)
    else:
        st.caption("No handoff requests yet.")


# --------------------------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------------------------

def main() -> None:
    """Configure the page, initialise storage, and route to the selected view."""
    st.set_page_config(
        page_title="Business Growth Copilot | NexiaFlow Solutions",
        page_icon="🚀",
        layout="wide",
    )

    st.sidebar.title("🚀 NexiaFlow Solutions")
    st.sidebar.caption("Business Growth Copilot")
    view = st.sidebar.radio("Navigation", VIEWS)

    if not initialise_app():
        return

    renderers = {
        VIEW_ASSISTANT: render_assistant_view,
        VIEW_QUOTE: render_quote_view,
        VIEW_ADMIN: render_admin_view,
    }
    renderers[view]()


if __name__ == "__main__":
    main()
