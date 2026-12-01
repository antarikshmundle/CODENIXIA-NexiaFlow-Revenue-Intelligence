"""Streamlit entry point for the Business Growth Copilot (NexiaFlow Solutions).

Run from the project root with:
    streamlit run app/main.py

This module only handles UI concerns: page setup, startup initialisation, sidebar
navigation and rendering of each view. Configuration lives in `app.config`, the grounded
Gemini assistant in `app.agent`, and all persistence in `app.database`.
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
import re  # noqa: E402

import streamlit as st  # noqa: E402

from app import database as db  # noqa: E402
from app.agent import REASON_LLM_UNAVAILABLE, AssistantResponse, BusinessAssistant  # noqa: E402
from app.config import Config, load_knowledge_base  # noqa: E402

VIEW_ASSISTANT = "AI Business Assistant"
VIEW_QUOTE = "Get a Quote / Consultation"
VIEW_ADMIN = "Admin Dashboard"
VIEWS: tuple[str, ...] = (VIEW_ASSISTANT, VIEW_QUOTE, VIEW_ADMIN)

# Session-state keys
_AUTH_KEY = "admin_authenticated"
_FLASH_KEY = "admin_flash_message"
_CHAT_KEY = "chat_messages"
_SHOW_HANDOFF_KEY = "show_handoff_form"
_PREFILL_KEY = "handoff_prefill_question"
_CHAT_FLASH_KEY = "assistant_flash_message"

GREETING = (
    "👋 Hi! I'm the **NexiaFlow Solutions** AI Business Assistant. Ask me about our AI "
    "chatbots, workflow & CRM automation, custom LLM solutions, pricing, onboarding, or "
    "policies. If I can't answer something, I'll connect you with a human specialist."
)
SAMPLE_PROMPTS: tuple[str, ...] = (
    "What services and pricing tiers do you offer?",
    "What is your onboarding process and SLA?",
    "Can you deploy a custom air-gapped Enterprise LLM?",
)
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LOG_PREVIEW_CHARS = 120


def _truncate(text: str, limit: int = _LOG_PREVIEW_CHARS) -> str:
    """Shorten `text` to `limit` characters (single line) for activity log descriptions."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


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


@st.cache_resource(show_spinner=False)
def get_assistant() -> BusinessAssistant:
    """Create the assistant once per server process (loads the KB and Gemini client)."""
    return BusinessAssistant()


# --------------------------------------------------------------------------------------------
# View: AI Business Assistant
# --------------------------------------------------------------------------------------------

def _init_chat_state() -> None:
    """Initialise chat-related session state on first visit."""
    st.session_state.setdefault(_CHAT_KEY, [{"role": "assistant", "content": GREETING}])
    st.session_state.setdefault(_SHOW_HANDOFF_KEY, False)
    st.session_state.setdefault(_PREFILL_KEY, "")


def _reset_chat() -> None:
    """Clear the conversation and hide the handoff form."""
    st.session_state[_CHAT_KEY] = [{"role": "assistant", "content": GREETING}]
    st.session_state[_SHOW_HANDOFF_KEY] = False
    st.session_state[_PREFILL_KEY] = ""


def _safe_log(event_type: str, description: str, status: str = "Success") -> None:
    """Write an activity log entry without letting a DB error break the chat."""
    try:
        db.log_activity(event_type=event_type, description=description, status=status)
    except Exception as exc:
        st.warning(f"Could not record activity log: {exc}")


def _handle_user_message(user_message: str) -> None:
    """Send a message to the assistant, render the exchange, and trigger escalation if needed.

    Args:
        user_message: The question typed by the user or chosen from the sample prompts.
    """
    messages: list[dict[str, str]] = st.session_state[_CHAT_KEY]
    history = list(messages)  # context sent to the model, excluding the new message
    messages.append({"role": "user", "content": user_message})
    with st.chat_message("user"):
        st.markdown(user_message)

    with st.chat_message("assistant"):
        with st.spinner("Checking NexiaFlow knowledge base..."):
            try:
                response = get_assistant().generate_response(user_message, history)
            except Exception as exc:  # e.g. knowledge base missing when creating the assistant
                response = AssistantResponse(
                    reply=f"Sorry, the assistant could not start ({exc}). "
                          "A human specialist can help you instead.",
                    needs_human_handoff=True,
                    escalation_reason="Assistant initialisation failed",
                )
        st.markdown(response.reply)
    messages.append({"role": "assistant", "content": response.reply})

    service_failed = response.escalation_reason == REASON_LLM_UNAVAILABLE
    _safe_log(
        "Chat Query",
        f"Q: {_truncate(user_message)} | Escalated: {'Yes' if response.needs_human_handoff else 'No'}",
        status="Failed" if service_failed else "Success",
    )

    if response.needs_human_handoff:
        st.session_state[_SHOW_HANDOFF_KEY] = True
        st.session_state[_PREFILL_KEY] = user_message
        _safe_log(
            "Escalation Triggered",
            f"Reason: {response.escalation_reason or 'Not specified'}",
            status="Pending",
        )


def _render_handoff_form() -> None:
    """Render the inline human handoff form and save valid submissions to SQLite."""
    st.warning(
        "🙋 **Talk to a human specialist.** Share your details and a NexiaFlow specialist "
        "will reply within 24 hours on business days (Mon–Fri, 9:00 AM – 6:00 PM IST)."
    )
    with st.form("human_handoff_form"):
        name = st.text_input("Your Name *")
        email = st.text_input("Work Email *")
        question = st.text_area(
            "Question / Project Details *", value=st.session_state[_PREFILL_KEY], height=120
        )
        col_submit, col_cancel = st.columns(2)
        submitted = col_submit.form_submit_button("Request a Specialist", type="primary")
        cancelled = col_cancel.form_submit_button("Cancel")

    if cancelled:
        st.session_state[_SHOW_HANDOFF_KEY] = False
        st.rerun()
    if not submitted:
        return

    name, email, question = name.strip(), email.strip(), question.strip()
    errors: list[str] = []
    if not name:
        errors.append("Please enter your name.")
    if not _EMAIL_PATTERN.match(email):
        errors.append("Please enter a valid work email address.")
    if not question:
        errors.append("Please describe your question or project.")
    if errors:
        for error in errors:
            st.error(error)
        return

    try:
        handoff_id = db.insert_handoff_request(name, email, question)
        db.log_activity(
            event_type="Human Handoff",
            description=f"Handoff #{handoff_id} created for {name} ({email})",
            status="Pending",
        )
    except Exception as exc:
        st.error(f"Could not save your request. Please try again. ({exc})")
        return

    st.session_state[_SHOW_HANDOFF_KEY] = False
    st.session_state[_PREFILL_KEY] = ""
    st.session_state[_CHAT_FLASH_KEY] = (
        f"✅ Thanks, {name}! Your request (#{handoff_id}) has been sent to a NexiaFlow "
        f"specialist, who will reply to {email} within 24 hours on business days."
    )
    st.rerun()


def render_assistant_view() -> None:
    """Grounded AI chat assistant with sample prompts and inline human handoff."""
    _init_chat_state()

    st.header("🤖 AI Business Assistant")
    st.write(
        "Ask about NexiaFlow Solutions' services, pricing, onboarding and policies. Answers "
        "come only from our official knowledge base. Anything else is routed to a human "
        "specialist."
    )

    col_clear, col_human, _ = st.columns([1, 2, 3])
    if col_clear.button("Clear Chat", width="stretch"):
        _reset_chat()
        st.rerun()
    if col_human.button("Talk to a Human Specialist", width="stretch"):
        st.session_state[_SHOW_HANDOFF_KEY] = True

    if flash := st.session_state.pop(_CHAT_FLASH_KEY, None):
        st.success(flash)

    st.caption("Try a sample question:")
    sample_prompt: str | None = None
    for col, prompt in zip(st.columns(len(SAMPLE_PROMPTS)), SAMPLE_PROMPTS):
        if col.button(prompt, width="stretch"):
            sample_prompt = prompt

    for message in st.session_state[_CHAT_KEY]:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    typed_prompt = st.chat_input("Ask about services, pricing, onboarding, policies...")
    user_message = typed_prompt or sample_prompt
    if user_message and user_message.strip():
        _handle_user_message(user_message.strip())

    if st.session_state[_SHOW_HANDOFF_KEY]:
        _render_handoff_form()

    with st.expander("📚 View Company Knowledge Base"):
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


def _render_handoff_updater(handoffs: list[dict]) -> None:
    """Render a form to change a handoff request's status, logging the change."""
    handoffs_by_id = {h["id"]: h for h in handoffs}

    with st.form("update_handoff_status"):
        col_req, col_status, col_button = st.columns([3, 2, 1], vertical_alignment="bottom")
        handoff_id = col_req.selectbox(
            "Handoff request",
            options=list(handoffs_by_id),
            format_func=lambda i: f"#{i} — {handoffs_by_id[i]['user_name']} "
                                  f"({handoffs_by_id[i]['status']})",
        )
        new_status = col_status.selectbox("New status", options=db.HANDOFF_STATUSES)
        submitted = col_button.form_submit_button("Update handoff")

    if not submitted:
        return

    old_status = handoffs_by_id[handoff_id]["status"]
    if new_status == old_status:
        st.warning(f"Handoff #{handoff_id} is already '{old_status}'.")
        return

    try:
        if not db.update_handoff_status(handoff_id, new_status):
            st.error(f"Handoff #{handoff_id} no longer exists.")
            return
        db.log_activity(
            event_type="Handoff Status Changed",
            description=f"Handoff #{handoff_id} status changed from '{old_status}' to '{new_status}'.",
        )
    except Exception as exc:
        st.error(f"Could not update handoff status: {exc}")
        return

    st.session_state[_FLASH_KEY] = (
        f"Handoff #{handoff_id} updated: '{old_status}' → '{new_status}'."
    )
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
        _render_handoff_updater(handoffs)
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
