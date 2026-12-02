"""Streamlit entry point for NexiaFlow AI — AI Revenue Intelligence Platform.

Run from the project root with:
    streamlit run app/main.py

Customer views live here (the admin view is in `app/admin_view.py`):
    * AI Business Assistant — grounded multi-turn chat that extracts lead details, asks
      sensible follow-up questions, and offers Chat-to-Quote and Human Handoff.
    * Get a Quote / Consultation — the lead form (optionally pre-filled from the chat; the
      customer reviews and submits explicitly).

Audience separation: customer pages never show internal tiers or scores. Customer-provided text
is rendered literally (`st.text`), never as Markdown.
"""

from __future__ import annotations

import sys
from pathlib import Path

# `streamlit run app/main.py` puts `app/` (not the project root) on sys.path.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import sqlite3  # noqa: E402

import streamlit as st  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from app import admin_view  # noqa: E402
from app import database as db  # noqa: E402
from app.agent import AssistantResponse, BusinessAssistant, finalize_handoff_reply  # noqa: E402
from app.automation import (  # noqa: E402
    EMAIL_NOT_RESENT,
    EMAIL_SENT,
    EMAIL_SKIPPED,
    AutomationResult,
    LeadValidationError,
    process_new_lead,
)
from app.catalog import (  # noqa: E402
    BUDGET_CHOICES,
    NOT_SPECIFIED,
    SELECT_SERVICE,
    SERVICE_CHOICES,
    TIMELINE_CHOICES,
)
from app.config import Config, load_knowledge_base  # noqa: E402
from app.conversation import (  # noqa: E402
    FIELD_LABELS,
    LeadDetails,
    build_context_json,
    fallback_summary,
    merge_details,
    missing_fields,
)
from app.ui_common import (  # noqa: E402
    NAV_KEY,
    VIEW_ADMIN,
    VIEW_ASSISTANT,
    VIEW_QUOTE,
    VIEWS,
    apply_pending_navigation,
    go_to,
    text_fields,
)
from app.validation import (  # noqa: E402
    MAX_CHAT_MESSAGE,
    MAX_COMPANY,
    MAX_EMAIL,
    MAX_NAME,
    MAX_PHONE,
    MAX_QUESTION,
    MAX_REQUIREMENTS,
    HandoffSubmission,
    error_messages,
)

# Session-state keys (customer side)
CHAT_KEY = "chat_messages"
DETAILS_KEY = "lead_details"
SUMMARY_KEY = "conversation_summary"
ASKED_KEY = "asked_fields"
SHOW_HANDOFF_KEY = "show_handoff_form"
HANDOFF_REASON_KEY = "handoff_reason"
HANDOFF_PREFILL_KEY = "_handoff_prefill"
HANDOFF_RESET_KEY = "_handoff_reset"
CHAT_FLASH_KEY = "assistant_flash_message"
QUOTE_PREFILL_KEY = "_quote_prefill"
QUOTE_RESET_KEY = "_quote_reset"
QUOTE_FROM_CHAT_KEY = "quote_from_chat"
QUOTE_SAVED_KEY = "_quote_saved_values"
LAST_LEAD_KEY = "last_lead_result"
LAST_LEAD_ID_KEY = "last_lead_id"
SUBMISSIONS_KEY = "quote_submissions"
MAX_SUBMISSIONS_PER_SESSION = 5
GEMINI_REQUESTS_KEY = "gemini_requests_this_session"
QUOTE_FROM_CHAT_NOTICE = (
    "We've pre-filled what you told our assistant. Please review and complete the details — "
    "nothing is sent until you press **Submit Request**.\n\n"
    "🔒 **About your conversation:** when you submit, a copy of your chat with our assistant "
    "(the messages and a short summary) is saved with your request, so our specialist has the "
    "full context. It is only used to respond to your enquiry."
)
ESCALATION_ACTIVITY_STATUS = "Awaiting details"  # escalation seen, form not yet submitted
HANDOFF_FORM_INSTRUCTION = (
    "**One more step:** enter your name and work email, then press "
    "**Request a Specialist**. Your request is **not sent** until you do. A NexiaFlow "
    "specialist replies within 24 hours on business days (Mon–Fri, 9:00 AM – 6:00 PM IST), "
    "and your conversation so far will be shared with them."
)

QUOTE_FIELDS: dict[str, str] = {  # widget key -> default value
    "q_name": "", "q_email": "", "q_company": "", "q_phone": "",
    "q_service": SELECT_SERVICE, "q_budget": NOT_SPECIFIED, "q_timeline": NOT_SPECIFIED,
    "q_requirements": "",
}
HANDOFF_FIELDS: dict[str, str] = {"h_name": "", "h_email": "", "h_question": ""}

GREETING = (
    "👋 Hi! I'm the **NexiaFlow Solutions** AI Business Assistant. Ask me about our AI "
    "chatbots, workflow & CRM automation, custom LLM solutions, pricing, onboarding or policies. "
    "When you're ready, I can turn our conversation into a quote request."
)
SAMPLE_PROMPTS: tuple[str, ...] = (
    "What services and pricing tiers do you offer?",
    "What is your onboarding process and SLA?",
    "We need a support chatbot for our online store",
)


# --------------------------------------------------------------------------------------------
# Startup
# --------------------------------------------------------------------------------------------

def initialise_app() -> bool:
    """Create/migrate tables and seed demo data into an EMPTY database only."""
    try:
        db.ensure_db_initialized()   # schema/migrations: once per process per database file
        db.seed_demo_data_if_empty()  # cheap read-only check unless the database is empty
        return True
    except sqlite3.Error as exc:
        st.error(f"Startup failed while initialising the database ({type(exc).__name__}).")
        return False


@st.cache_resource(show_spinner=False)
def get_assistant() -> BusinessAssistant:
    """Create the assistant once per server process (loads the KB and Gemini client)."""
    return BusinessAssistant()


def _safe_log(event_type: str, description: str, status: str = "Success") -> None:
    """Activity log that never breaks the customer experience."""
    try:
        db.log_activity(event_type=event_type, description=description, status=status)
    except sqlite3.Error:
        pass


def _truncate(text: str, limit: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------------------------
# Chat state
# --------------------------------------------------------------------------------------------

def _init_chat_state() -> None:
    st.session_state.setdefault(CHAT_KEY, [{"role": "assistant", "content": GREETING}])
    st.session_state.setdefault(DETAILS_KEY, LeadDetails().model_dump())
    st.session_state.setdefault(SUMMARY_KEY, "")
    st.session_state.setdefault(ASKED_KEY, [])
    st.session_state.setdefault(SHOW_HANDOFF_KEY, False)
    st.session_state.setdefault(HANDOFF_REASON_KEY, "")


def _details() -> LeadDetails:
    return LeadDetails(**st.session_state.get(DETAILS_KEY, {}))


def _summary() -> str:
    return st.session_state.get(SUMMARY_KEY) or fallback_summary(_details())


def _reset_chat() -> None:
    """Start a fresh conversation and drop anything derived from the old one."""
    st.session_state[CHAT_KEY] = [{"role": "assistant", "content": GREETING}]
    st.session_state[DETAILS_KEY] = LeadDetails().model_dump()
    st.session_state[SUMMARY_KEY] = ""
    st.session_state[ASKED_KEY] = []
    st.session_state[SHOW_HANDOFF_KEY] = False
    st.session_state[HANDOFF_REASON_KEY] = ""
    for key in (QUOTE_PREFILL_KEY, QUOTE_FROM_CHAT_KEY, HANDOFF_PREFILL_KEY):
        st.session_state.pop(key, None)


def _open_handoff(reason: str, question: str = "") -> None:
    """Show the handoff form, pre-filled with what we know (applied before it renders)."""
    details = _details()
    st.session_state[SHOW_HANDOFF_KEY] = True
    st.session_state[HANDOFF_REASON_KEY] = reason
    st.session_state[HANDOFF_PREFILL_KEY] = {
        "h_name": details.name, "h_email": details.email,
        "h_question": question or details.requirements,
    }


def _handle_user_message(user_message: str) -> None:
    """Run one chat turn: ask the assistant, merge extracted details, maybe open handoff."""
    messages: list[dict[str, str]] = st.session_state[CHAT_KEY]
    history = list(messages)
    known = _details()
    messages.append({"role": "user", "content": user_message})
    with st.chat_message("user"):
        st.text(user_message)

    with st.chat_message("assistant"):
        with st.spinner("Checking NexiaFlow knowledge base..."):
            try:
                response = get_assistant().generate_response(
                    user_message, history, known, st.session_state[ASKED_KEY],
                    session_request_count=st.session_state.get(GEMINI_REQUESTS_KEY, 0))
            except (FileNotFoundError, OSError):
                response = AssistantResponse(
                    reply="Sorry, the assistant could not load the company knowledge base. "
                          "A human specialist can help you instead.",
                    needs_human_handoff=True, escalation_reason="Knowledge base unavailable",
                    ai_available=False)
        if response.gemini_called:
            st.session_state[GEMINI_REQUESTS_KEY] = st.session_state.get(GEMINI_REQUESTS_KEY, 0) + 1
        # Enforced in code, not just the prompt: a handoff reply never claims the request was
        # already sent, and always tells the customer to submit the specialist request form.
        reply = finalize_handoff_reply(response.reply) if response.needs_human_handoff \
            else response.reply
        st.markdown(reply)
    messages.append({"role": "assistant", "content": reply})

    merged = merge_details(known, response.details)
    st.session_state[DETAILS_KEY] = merged.model_dump()
    if response.conversation_summary:
        st.session_state[SUMMARY_KEY] = response.conversation_summary
    # If the assistant asked a question, remember the top missing detail as "asked".
    still_missing = missing_fields(merged)
    if response.ai_available and "?" in reply and still_missing:
        asked = st.session_state[ASKED_KEY]
        if still_missing[0] not in asked:
            asked.append(still_missing[0])

    _safe_log("Chat Query",
              f"Q: {_truncate(user_message)} | intent={response.intent} | "
              f"handoff={'yes' if response.needs_human_handoff else 'no'}",
              status="Success" if response.ai_available and not response.limit_reason else "Skipped")
    if response.limit_reason:  # internal log only; customers see a generic message
        _safe_log("AI Usage Limit", f"Chat request refused ({response.limit_reason}).", "Skipped")
    if response.needs_human_handoff:
        _open_handoff(response.escalation_reason or "Escalated by assistant", user_message)
        # Not a handoff yet: a handoff record exists only after the form is submitted.
        _safe_log("Escalation Triggered", f"Reason: {response.escalation_reason}",
                  ESCALATION_ACTIVITY_STATUS)


def _start_quote_from_chat() -> None:
    """Chat-to-Quote: queue the extracted details as form prefill, then navigate."""
    d = _details()
    st.session_state[QUOTE_PREFILL_KEY] = {
        "q_name": d.name, "q_email": d.email, "q_company": d.company, "q_phone": d.phone,
        "q_service": d.service_interest, "q_budget": d.budget_range, "q_timeline": d.timeline,
        "q_requirements": d.requirements,
    }
    st.session_state[QUOTE_FROM_CHAT_KEY] = True
    st.session_state.pop(LAST_LEAD_KEY, None)  # don't show an older confirmation
    go_to(VIEW_QUOTE)


# --------------------------------------------------------------------------------------------
# Human handoff form
# --------------------------------------------------------------------------------------------

def _prepare_form_state(fields: dict[str, str], prefill_key: str, reset_key: str,
                        saved_key: str | None = None) -> None:
    """Before a form renders: reset it if requested, restore committed values, then fill
    only EMPTY fields from a prefill (manual entries always win).

    Streamlit drops widget state when a view is not rendered, so committed values are mirrored
    under `saved_key` (see `_remember_form_values`) and restored here.
    """
    if st.session_state.pop(reset_key, False):
        for key, default in fields.items():
            st.session_state[key] = default
        if saved_key:
            st.session_state.pop(saved_key, None)
    saved = st.session_state.get(saved_key, {}) if saved_key else {}
    for key, default in fields.items():
        if key not in st.session_state:
            st.session_state[key] = saved.get(key, default)
    prefill = st.session_state.pop(prefill_key, None) or {}
    for key, value in prefill.items():
        if value and st.session_state.get(key) in ("", fields.get(key)):
            st.session_state[key] = value


def _render_handoff_form() -> None:
    """Inline human handoff form; stores the request with conversation context."""
    _prepare_form_state(HANDOFF_FIELDS, HANDOFF_PREFILL_KEY, HANDOFF_RESET_KEY)
    st.info(HANDOFF_FORM_INSTRUCTION)
    with st.form("human_handoff_form"):
        st.text_input("Your Name *", key="h_name", max_chars=MAX_NAME)
        st.text_input("Work Email *", key="h_email", max_chars=MAX_EMAIL)
        st.text_area("Question / Project Details *", key="h_question", height=110,
                     max_chars=MAX_QUESTION)
        col_submit, col_cancel = st.columns(2)
        submitted = col_submit.form_submit_button("Request a Specialist", type="primary")
        cancelled = col_cancel.form_submit_button("Cancel")

    if cancelled:
        st.session_state[SHOW_HANDOFF_KEY] = False
        st.rerun()
    if not submitted:
        return
    try:
        handoff = HandoffSubmission(user_name=st.session_state.h_name,
                                    user_email=st.session_state.h_email,
                                    question=st.session_state.h_question)
    except ValidationError as exc:
        for message in error_messages(exc):
            st.error(message)
        return
    summary = _summary()
    context = build_context_json(st.session_state[CHAT_KEY], _details(), summary, "human_handoff")
    try:
        _, reference = db.create_handoff(
            handoff.user_name, handoff.user_email, handoff.question, summary, context,
            st.session_state.get(HANDOFF_REASON_KEY) or "Customer requested a specialist",
            st.session_state.get(LAST_LEAD_ID_KEY))
    except sqlite3.Error:
        st.error("Sorry, we couldn't save your request — nothing was stored. Please try again.")
        return
    st.session_state[SHOW_HANDOFF_KEY] = False
    st.session_state[HANDOFF_RESET_KEY] = True
    st.session_state[CHAT_FLASH_KEY] = (
        f"✅ Your request has been sent to a NexiaFlow specialist (reference {reference}). "
        "We'll reply by email within 24 hours on business days.")
    st.rerun()


def _dismiss_handoff() -> None:
    """Closing the dialog (× / Esc / click outside) closes the handoff; nothing is stored."""
    st.session_state[SHOW_HANDOFF_KEY] = False


def _make_handoff_renderer(streamlit_module=st):
    """Wrap the handoff form in a modal dialog when supported; otherwise render it inline.

    Streamlit 1.67 provides `st.dialog(..., on_dismiss=...)`. The inline fallback keeps the
    exact same form and workflow for environments without dialog support.
    """
    dialog = getattr(streamlit_module, "dialog", None)
    if not callable(dialog):
        return _render_handoff_form
    try:
        return dialog("🙋 Talk to a human specialist", width="medium",
                      on_dismiss=_dismiss_handoff)(_render_handoff_form)
    except TypeError:  # older dialog API without these keyword arguments
        return dialog("🙋 Talk to a human specialist")(_render_handoff_form)


render_handoff = _make_handoff_renderer()


# --------------------------------------------------------------------------------------------
# View: AI Business Assistant
# --------------------------------------------------------------------------------------------

def render_assistant_view() -> None:
    """Grounded multi-turn chat with Chat-to-Quote and Human Handoff."""
    _init_chat_state()
    st.header("🤖 AI Business Assistant")
    st.write("Ask about NexiaFlow Solutions' services, pricing, onboarding and policies. Answers "
             "come only from our official knowledge base.")
    if not Config.gemini_configured():
        st.warning("The AI assistant is not configured on this deployment (missing Gemini API "
                   "key). You can still request a quote or talk to a specialist.")

    col_clear, col_quote, col_human = st.columns(3)
    if col_clear.button("🧹 Clear Chat", width="stretch", key="btn_clear_chat"):
        _reset_chat()
        st.rerun()
    if col_quote.button("📝 Get a Quote / Consultation", width="stretch", type="primary",
                        key="btn_chat_to_quote"):
        _start_quote_from_chat()
    if col_human.button("🙋 Talk to a Human Specialist", width="stretch", key="btn_talk_human"):
        _open_handoff("Customer requested a specialist")

    if flash := st.session_state.pop(CHAT_FLASH_KEY, None):
        st.success(flash)  # static text + random reference only

    known = _details().known()
    if known:
        with st.expander("🧾 What we've understood so far (used to pre-fill your quote)"):
            text_fields([(FIELD_LABELS.get(k, k).capitalize(), v) for k, v in known.items()])

    st.caption("Try a sample question:")
    sample_prompt: str | None = None
    for col, prompt in zip(st.columns(len(SAMPLE_PROMPTS)), SAMPLE_PROMPTS):
        if col.button(prompt, width="stretch", key=f"sample_{SAMPLE_PROMPTS.index(prompt)}"):
            sample_prompt = prompt

    for message in st.session_state[CHAT_KEY]:
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.text(message["content"])      # customer text: literal
            else:
                st.markdown(message["content"])  # assistant formatting

    typed = st.chat_input("Ask about services, pricing, onboarding, policies...",
                          max_chars=MAX_CHAT_MESSAGE)
    user_message = (typed or sample_prompt or "").strip()
    if user_message:
        _handle_user_message(user_message[:MAX_CHAT_MESSAGE])

    if st.session_state[SHOW_HANDOFF_KEY]:
        render_handoff()  # modal dialog; opens automatically when a handoff is triggered

    with st.expander("📚 View Company Knowledge Base"):
        try:
            st.markdown(load_knowledge_base())  # trusted, company-authored content
        except (FileNotFoundError, OSError) as exc:
            st.error(str(exc))


# --------------------------------------------------------------------------------------------
# View: Get a Quote / Consultation
# --------------------------------------------------------------------------------------------

_SPECIALIST_TEXT = {
    EMAIL_SENT: "✅ Our specialist team has been notified by email.",
    EMAIL_SKIPPED: "⏭️ Email alerts are not enabled on this deployment. Your request is in our "
                   "specialist team's queue.",
    EMAIL_NOT_RESENT: "ℹ️ We already had this request, so no new alert was sent.",
}
_CONFIRMATION_TEXT = {
    EMAIL_SENT: "✅ A confirmation email has been sent to you.",
    EMAIL_SKIPPED: "⏭️ Confirmation emails are not enabled on this deployment. Please keep your "
                   "reference.",
    EMAIL_NOT_RESENT: "ℹ️ No new confirmation was sent for this repeated submission.",
}


def _render_lead_result(submission: dict) -> None:
    """Customer-facing confirmation — no tiers, scores or breakdowns; user text shown literally."""
    result: AutomationResult = submission["result"]
    with st.container(border=True):
        if result.duplicate:
            st.subheader("ℹ️ We already received this request")
            st.write("An identical request was submitted moments ago, so we kept the original "
                     "instead of creating a duplicate.")
        else:
            st.subheader("✅ Thank you! Your request has been received.")
        text_fields([("Reference", result.reference_code), ("Service", submission["service"]),
                     ("Target timeline", submission["timeline"] or NOT_SPECIFIED)])
        st.markdown("**What happens next**")
        st.markdown("\n".join([
            "- ✅ **Request logged** under your reference",
            "- **Specialist alert:** " + _SPECIALIST_TEXT.get(
                result.owner_email_status,
                "⚠️ The email alert could not be sent, but your request is safely in our queue."),
            "- **Confirmation email:** " + _CONFIRMATION_TEXT.get(
                result.customer_email_status,
                "⚠️ We couldn't send your confirmation email. Please keep your reference."),
        ]))
        st.info("A NexiaFlow specialist will reply within **24 hours on business days** "
                "(Monday–Friday, 9:00 AM – 6:00 PM IST). Please quote your reference in any "
                "correspondence.")


def render_quote_view() -> None:
    """Lead form (optionally pre-filled from chat). Submitting runs the lead automation."""
    st.header("📝 Get a Quote / Consultation")
    st.write("Tell us about your project. We'll prioritise your request and a NexiaFlow "
             "specialist will follow up within 24 hours on business days.")
    from_chat = bool(st.session_state.get(QUOTE_FROM_CHAT_KEY))
    _prepare_form_state(QUOTE_FIELDS, QUOTE_PREFILL_KEY, QUOTE_RESET_KEY, QUOTE_SAVED_KEY)
    if from_chat:
        st.info(QUOTE_FROM_CHAT_NOTICE)

    with st.form("lead_capture_form"):
        left, right = st.columns(2)
        left.text_input("Full Name *", key="q_name", max_chars=MAX_NAME)
        right.text_input("Work Email *", key="q_email", max_chars=MAX_EMAIL)
        left.text_input("Company / Organization", key="q_company", max_chars=MAX_COMPANY)
        right.text_input("Phone / WhatsApp Number", key="q_phone", max_chars=MAX_PHONE)
        left.selectbox("Service of Interest *", SERVICE_CHOICES, key="q_service")
        right.selectbox("Estimated Budget Range", BUDGET_CHOICES, key="q_budget")
        left.selectbox("Target Implementation Timeline", TIMELINE_CHOICES, key="q_timeline")
        st.text_area("Project Requirements & Goals *", key="q_requirements", height=140,
                     max_chars=MAX_REQUIREMENTS,
                     placeholder="e.g. We receive ~1,000 support emails a month and want a chatbot "
                                 "that answers order questions and syncs leads to HubSpot.")
        submitted = st.form_submit_button("Submit Request", type="primary")

    # Mirror committed values so they survive navigating to the chat and back.
    st.session_state[QUOTE_SAVED_KEY] = {k: st.session_state.get(k, d) for k, d in QUOTE_FIELDS.items()}
    if submitted:
        _submit_quote(from_chat)
    if submission := st.session_state.get(LAST_LEAD_KEY):
        _render_lead_result(submission)


def _submit_quote(from_chat: bool) -> None:
    """Validate and process the quote form; show truthful feedback."""
    if st.session_state.get(SUBMISSIONS_KEY, 0) >= MAX_SUBMISSIONS_PER_SESSION:
        st.error("You've reached the maximum number of requests for this session. Please "
                 "contact support@nexiaflow.example.com.")
        return
    s = st.session_state
    context = summary = ""
    if from_chat:
        summary = _summary()
        context = build_context_json(s.get(CHAT_KEY, []), _details(), summary, "chat_to_quote")
    with st.spinner("Submitting your request..."):
        try:
            result = process_new_lead(
                name=s.q_name, email=s.q_email, company=s.q_company, phone=s.q_phone,
                service_interest=s.q_service, budget_range=s.q_budget, timeline=s.q_timeline,
                requirement_details=s.q_requirements, conversation_context=context,
                conversation_summary=summary, source="chat" if from_chat else "form")
        except LeadValidationError as exc:
            for message in exc.messages:
                st.error(message)
            return
        except sqlite3.Error:
            st.error("Sorry, we couldn't save your request — nothing was stored. Please try again.")
            return
    s[SUBMISSIONS_KEY] = s.get(SUBMISSIONS_KEY, 0) + (0 if result.duplicate else 1)
    s[LAST_LEAD_KEY] = {"result": result, "service": s.q_service,
                        "timeline": "" if s.q_timeline == NOT_SPECIFIED else s.q_timeline}
    s[LAST_LEAD_ID_KEY] = result.lead_id
    s[QUOTE_RESET_KEY] = True          # clear the form on the next run
    s.pop(QUOTE_FROM_CHAT_KEY, None)
    st.rerun()


# --------------------------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------------------------

def main() -> None:
    """Configure the page, initialise storage, and route to the selected view."""
    st.set_page_config(page_title="NexiaFlow AI | Revenue Intelligence Platform",
                       page_icon="🚀", layout="wide")
    apply_pending_navigation()
    st.sidebar.title("🚀 NexiaFlow AI")
    st.sidebar.caption("AI Revenue Intelligence Platform · NexiaFlow Solutions")
    view = st.sidebar.radio("Navigation", VIEWS, key=NAV_KEY)

    if not initialise_app():
        return
    {VIEW_ASSISTANT: render_assistant_view, VIEW_QUOTE: render_quote_view,
     VIEW_ADMIN: admin_view.render_admin_view}[view]()


if __name__ == "__main__":
    main()
