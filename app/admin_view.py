"""Password-protected Admin Dashboard (internal revenue triage).

Workflow per lead: Qualification → Proposal draft → Follow-up draft → Owner approval → Send.

Security:
    * Fails closed: in production (APP_ENV != development) the dashboard is locked unless a
      strong ADMIN_PASSWORD is configured (`Config.effective_admin_password`).
    * Constant-time password check, 5 failed attempts → 5-minute lockout (per session),
      30-minute idle timeout, explicit logout.
    * All customer-provided text is rendered literally (`st.text` / dataframes).
"""

from __future__ import annotations

import hmac
import sqlite3
import time

import streamlit as st

from app import database as db
from app.automation import (
    is_smtp_configured,
    recover_stale_followup,
    resolve_followup_review,
    send_followup_email,
)
from app.config import Config, admin_password_problem
from app.conversation import parse_context
from app.revenue_ai import FOLLOWUP_SCENARIOS, RevenueAI
from app.scorer import (
    HOT_THRESHOLD,
    MAX_TOTAL_POINTS,
    SCORING_VERSION,
    WARM_THRESHOLD,
    LeadScorer,
)
from app.ui_common import text_field, text_fields, transcript

AUTH_KEY = "admin_authenticated"
FAILED_KEY = "admin_failed_attempts"
LOCK_KEY = "admin_locked_until"
LAST_SEEN_KEY = "admin_last_seen"
FLASH_KEY = "admin_flash_message"
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 300
IDLE_TIMEOUT_SECONDS = 1800

_TIER_ICON = {"Hot": "🔥", "Warm": "🌤️", "Cold": "❄️"}
_LEAD_COLUMNS = ("reference_code", "created_at", "name", "company", "service_interest",
                 "budget_range", "timeline", "lead_score", "score_total", "status",
                 "followup_status", "source")


# --------------------------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------------------------

def _logout() -> None:
    st.session_state[AUTH_KEY] = False
    st.session_state.pop(LAST_SEEN_KEY, None)


def _is_authenticated() -> bool:
    """True if logged in and not idle for longer than the timeout."""
    if not st.session_state.get(AUTH_KEY):
        return False
    last_seen = st.session_state.get(LAST_SEEN_KEY, 0.0)
    if time.monotonic() - last_seen > IDLE_TIMEOUT_SECONDS:
        _logout()
        st.info("Your admin session expired after 30 minutes of inactivity. Please log in again.")
        return False
    st.session_state[LAST_SEEN_KEY] = time.monotonic()
    return True


def _render_login() -> None:
    """Login form with fail-closed configuration check and attempt limiting."""
    expected = Config.effective_admin_password()
    if expected is None:
        st.error("🔒 Admin access is disabled on this deployment: "
                 f"{admin_password_problem(Config.ADMIN_PASSWORD)} Set a strong ADMIN_PASSWORD "
                 "(at least 10 characters) in the deployment secrets, or APP_ENV=development "
                 "for local demos.")
        return
    if Config.is_development() and admin_password_problem(expected):
        st.warning("Development mode: a weak/default admin password is accepted. Never use "
                   "APP_ENV=development for a public deployment.")

    locked_until = st.session_state.get(LOCK_KEY, 0.0)
    if time.monotonic() < locked_until:
        st.error(f"Login is temporarily locked after too many failed attempts. Try again in "
                 f"{int(locked_until - time.monotonic()) // 60 + 1} minute(s).")
        return

    st.write("Please log in to view leads, handoffs and activity.")
    with st.form("admin_login"):
        password = st.text_input("Admin password", type="password", key="admin_password_input")
        submitted = st.form_submit_button("Log in")
    if not submitted:
        return
    if hmac.compare_digest(password.encode(), expected.encode()):
        st.session_state[AUTH_KEY] = True
        st.session_state[FAILED_KEY] = 0
        st.session_state[LAST_SEEN_KEY] = time.monotonic()
        st.rerun()
    failures = st.session_state.get(FAILED_KEY, 0) + 1
    st.session_state[FAILED_KEY] = failures
    if failures >= MAX_FAILED_ATTEMPTS:
        st.session_state[LOCK_KEY] = time.monotonic() + LOCKOUT_SECONDS
        st.session_state[FAILED_KEY] = 0
        st.rerun()  # re-render immediately without the login form
    else:
        st.error("Incorrect password.")


# --------------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------------

def _flash(message: str) -> None:
    st.session_state[FLASH_KEY] = message
    st.rerun()


def _synced_editor(label: str, key: str, stored: str, height: int = 260) -> str:
    """Text area that shows the stored DB value, but keeps the admin's unsaved edits.

    The editor is refreshed only when the stored value itself changes (e.g. after a new
    generation or a save), never on ordinary reruns.
    """
    source_key = f"{key}__source"
    if st.session_state.get(source_key) != stored:
        st.session_state[key] = stored
        st.session_state[source_key] = stored
    return st.text_area(label, key=key, height=height)


def _safe_log(event_type: str, description: str, status: str = "Success",
              lead_id: int | None = None) -> None:
    try:
        db.log_activity(event_type, description, status=status, lead_id=lead_id)
    except sqlite3.Error:
        pass


# --------------------------------------------------------------------------------------------
# Leads
# --------------------------------------------------------------------------------------------

def _render_kpis(kpis: dict[str, int]) -> None:
    """KPI row from `db.get_dashboard_kpis()` (counted in SQL, no lead rows loaded)."""
    cols = st.columns(6)
    cols[0].metric("Total Leads", kpis["total_leads"])
    cols[1].metric("🔥 Hot Leads", kpis["hot_leads"])
    cols[2].metric("🌤️ Warm Leads", kpis["warm_leads"])
    cols[3].metric("❄️ Cold Leads", kpis["cold_leads"])
    cols[4].metric("Pending Handoffs", kpis["pending_handoffs"])
    cols[5].metric("Follow-ups to Approve", kpis["followups_to_approve"])


def _render_qualification(lead: dict) -> None:
    """Scoring breakdown for v2 leads; legacy leads are shown as recorded (no false warnings)."""
    st.caption(f"Explainable 100-point heuristic (Hot ≥ {HOT_THRESHOLD}, Warm "
               f"{WARM_THRESHOLD}–{HOT_THRESHOLD - 1}, Cold < {WARM_THRESHOLD}). It ranks follow-up "
               "priority; it is not an AI confidence score or a conversion probability.")
    if lead.get("scoring_version") == SCORING_VERSION:
        b = LeadScorer().score_lead(lead["name"], lead.get("company") or "",
                                    lead["service_interest"], lead.get("budget_range") or "",
                                    lead.get("timeline") or "", lead.get("requirement_details") or "")
        st.metric("Recorded tier", f"{_TIER_ICON[lead['lead_score']]} {lead['lead_score']}",
                  f"{lead.get('score_total')}/{MAX_TOTAL_POINTS} points", delta_color="off")
        for (label, points, maximum), factor in zip(b.components, b.factors):
            st.progress(points / maximum, text=f"{label}: {points}/{maximum}")
            st.text(f"   {factor}")
        for gate in b.gates:
            st.warning(gate)
    else:
        st.metric("Recorded tier", f"{_TIER_ICON.get(lead['lead_score'], '')} {lead['lead_score']}")
        st.info("This lead was recorded before scoring v2, so it is shown exactly as recorded and "
                "has no point breakdown. It is not re-scored automatically.")
        text_field("Recorded reason", lead.get("qualification_reason"))


def _render_details(lead: dict) -> None:
    text_fields([
        ("Reference", lead.get("reference_code") or f"#{lead['id']} (legacy)"),
        ("Name", lead["name"]), ("Company", lead.get("company")), ("Email", lead["email"]),
        ("Phone", lead.get("phone")), ("Service", lead["service_interest"]),
        ("Budget", lead.get("budget_range")), ("Timeline", lead.get("timeline")),
        ("Source", lead.get("source") or "form"), ("Captured", lead["created_at"]),
    ])
    st.markdown("**Requirements**")
    st.text(lead.get("requirement_details") or "—")
    context = parse_context(lead.get("conversation_context"))
    summary = lead.get("conversation_summary") or context.get("summary")
    if summary or context:
        st.markdown("**Conversation summary**")
        st.text(summary or "—")
        with st.expander("Conversation transcript"):
            transcript(context.get("transcript", []))
            if context.get("raw"):
                st.text(context["raw"])

    with st.form(f"lead_status_{lead['id']}"):
        new_status = st.selectbox("Pipeline status", db.LEAD_STATUSES,
                                  index=db.LEAD_STATUSES.index(lead["status"])
                                  if lead["status"] in db.LEAD_STATUSES else 0)
        if st.form_submit_button("Update status"):
            if new_status == lead["status"]:
                st.warning("Status unchanged.")
            else:
                db.update_lead_status(lead["id"], new_status)
                _safe_log("Status Changed",
                          f"Lead #{lead['id']} status '{lead['status']}' → '{new_status}'.",
                          lead_id=lead["id"])
                _flash(f"Lead status updated to '{new_status}'.")


def _render_proposal(lead: dict) -> None:
    st.caption("AI drafts are for internal review — never a contractual offer. Prices come only "
               "from the knowledge base.")
    if st.button("✨ Generate proposal draft", key=f"gen_proposal_{lead['id']}"):
        with st.spinner("Drafting proposal..."):
            draft = RevenueAI().generate_proposal(lead)
        db.update_proposal_draft(lead["id"], draft.text)
        _safe_log("Proposal Drafted", f"Proposal draft generated ({draft.source}).",
                  lead_id=lead["id"])
        _flash("Proposal draft generated (" + draft.source + "). " + " ".join(draft.notes))
    stored = lead.get("proposal_draft") or ""
    if not stored:
        st.info("No proposal draft yet.")
        return
    edited = _synced_editor("Proposal draft (editable)", f"proposal_edit_{lead['id']}", stored, 360)
    if st.button("💾 Save proposal edits", key=f"save_proposal_{lead['id']}",
                 disabled=edited == stored):
        db.update_proposal_draft(lead["id"], edited)
        _safe_log("Proposal Edited", "Proposal draft edited by admin.", lead_id=lead["id"])
        _flash("Proposal draft saved.")


def _render_send_recovery(lead: dict) -> None:
    """Recovery controls for a send whose outcome is unknown. Nothing here ever resends."""
    lead_id = lead["id"]
    status = lead.get("followup_status")
    attempt = (f"Send started: {lead.get('followup_sending_at') or 'unknown'}\n"
               f"Message-ID:   {lead.get('followup_message_id') or 'unknown'}")
    if status == "Sending":
        if not db.is_followup_send_stale(lead):
            st.info("This follow-up is being sent right now. Refresh in a moment.")
            return
        st.warning("⚠️ This send did not finish — the app stopped while sending. The email may or "
                   "may not have been delivered, so it will NOT be resent automatically.")
        st.text(attempt)
        confirm = st.checkbox("I understand the email may already have been delivered. Move it to "
                              "manual review (this does not resend anything).",
                              key=f"confirm_recover_{lead_id}")
        if st.button("🛠️ Mark for manual review", key=f"recover_followup_{lead_id}",
                     disabled=not confirm):
            ok, message = recover_stale_followup(lead_id)
            _flash(("✅ " if ok else "⚠️ ") + message)
    elif status == "Needs Review":
        st.warning("🔎 Delivery outcome unknown. Search the sender's Sent folder (or the mail "
                   "provider's logs) for the Message-ID below, then record what you found. "
                   "Editing, approving and sending are disabled until this is resolved.")
        st.text(attempt)
        confirm = st.checkbox("I have checked the sender's mailbox for this Message-ID.",
                              key=f"confirm_review_{lead_id}")
        c1, c2 = st.columns(2)
        if c1.button("📬 It was delivered", key=f"review_delivered_{lead_id}", disabled=not confirm):
            ok, message = resolve_followup_review(lead_id, delivered=True)
            _flash(("✅ " if ok else "⚠️ ") + message)
        if c2.button("📭 It was NOT delivered", key=f"review_not_delivered_{lead_id}",
                     disabled=not confirm):
            ok, message = resolve_followup_review(lead_id, delivered=False)
            _flash(("✅ " if ok else "⚠️ ") + message)


def _render_followup(lead: dict) -> None:
    lead_id = lead["id"]
    status = lead.get("followup_status") or "Not Generated"
    locked = status in db.FOLLOWUP_LOCKED_STATUSES
    st.markdown(f"**Follow-up status:** `{status}`")
    _render_send_recovery(lead)
    if not is_smtp_configured():
        st.info("Email delivery is not configured (SMTP settings missing). Drafts and approvals "
                "work, but nothing can be sent until SMTP is configured.")
    cols = st.columns([2, 1])
    scenario = cols[0].selectbox("Scenario", list(FOLLOWUP_SCENARIOS),
                                 format_func=FOLLOWUP_SCENARIOS.get, key=f"scenario_{lead_id}")
    if cols[1].button("✨ Generate follow-up draft", key=f"gen_followup_{lead_id}",
                      disabled=locked):
        with st.spinner("Drafting follow-up..."):
            draft = RevenueAI().generate_followup(lead, scenario)
        db.save_followup_draft(lead_id, draft.text)
        _safe_log("Follow-up Drafted", f"Follow-up draft generated ({draft.source}, {scenario}).",
                  lead_id=lead_id)
        _flash("Follow-up draft generated (" + draft.source + "). It is NOT sent until you "
               "approve and send it. " + " ".join(draft.notes))

    stored = lead.get("followup_draft") or ""
    if not stored:
        st.info("No follow-up draft yet.")
        return
    edited = _synced_editor("Follow-up email (first line 'Subject: …')", f"followup_edit_{lead_id}",
                            stored, 300)
    dirty = edited != stored
    c1, c2, c3 = st.columns(3)
    if c1.button("💾 Save edits", key=f"save_followup_{lead_id}", disabled=not dirty or locked):
        db.save_followup_draft(lead_id, edited)
        _safe_log("Follow-up Edited", "Follow-up draft edited (approval reset).", lead_id=lead_id)
        _flash("Follow-up saved. Edits require approval again.")
    if c2.button("✅ Approve draft", key=f"approve_followup_{lead_id}",
                 disabled=dirty or status not in ("Draft Ready", "Send Failed")):
        if db.approve_followup(lead_id):
            _safe_log("Follow-up Approved", "Owner approved the follow-up draft.", lead_id=lead_id)
            _flash("Follow-up approved. Press 'Send approved email' to deliver it.")
    if c3.button("📤 Send approved email", key=f"send_followup_{lead_id}", type="primary",
                 disabled=dirty or status != "Approved"):
        with st.spinner("Sending..."):
            ok, message = send_followup_email(lead_id)
        _flash(("✅ " if ok else "⚠️ ") + message)
    if dirty:
        st.caption("You have unsaved edits — save them before approving or sending.")


def _render_lead_inspector(leads: list[dict]) -> None:
    """Lead selector built from lightweight list rows; the FULL record (transcript, drafts,
    requirements) is loaded with `db.get_lead()` only for the lead being inspected."""
    st.markdown("#### 🔍 Lead inspector")
    by_id = {lead["id"]: lead for lead in leads}
    lead_id = st.selectbox(
        "Select a lead", list(by_id), key="inspect_lead_id",
        format_func=lambda i: f"{by_id[i].get('reference_code') or '#' + str(i)} — "
                              f"{by_id[i]['name'][:40]} ({by_id[i]['lead_score']})")
    lead = db.get_lead(lead_id)
    if lead is None:  # removed since the list was loaded; list rows are not full records
        st.warning("This lead is no longer available. Refresh the dashboard.")
        return
    tabs = st.tabs(["Qualification", "Details & conversation", "Proposal", "Follow-up", "Activity"])
    with tabs[0]:
        _render_qualification(lead)
    with tabs[1]:
        _render_details(lead)
    with tabs[2]:
        _render_proposal(lead)
    with tabs[3]:
        _render_followup(lead)
    with tabs[4]:
        acts = db.get_lead_activities(lead_id)
        if acts:
            st.dataframe(acts, width="stretch", hide_index=True,
                         column_order=("created_at", "event_type", "status", "description"))
        else:
            st.caption("No activity for this lead yet.")


# --------------------------------------------------------------------------------------------
# Handoffs
# --------------------------------------------------------------------------------------------

def _render_handoffs(handoffs: list[dict]) -> None:
    if not handoffs:
        st.caption("No handoff requests yet.")
        return
    st.dataframe(handoffs, width="stretch", hide_index=True,
                 column_order=("reference_code", "created_at", "user_name", "user_email",
                               "reason", "status", "lead_id"))
    by_id = {h["id"]: h for h in handoffs}
    hid = st.selectbox("Inspect handoff", list(by_id), key="inspect_handoff_id",
                       format_func=lambda i: f"{by_id[i].get('reference_code') or '#' + str(i)} — "
                                             f"{by_id[i]['user_name'][:40]} ({by_id[i]['status']})")
    h = by_id[hid]
    text_fields([("Reference", h.get("reference_code") or f"#{hid}"), ("Name", h["user_name"]),
                 ("Email", h["user_email"]), ("Reason", h.get("reason")),
                 ("Status", h["status"]), ("Created", h["created_at"])])
    st.markdown("**Customer question**")
    st.text(h["question"])
    context = parse_context(h.get("conversation_context"))
    st.markdown("**Conversation summary**")
    st.text(h.get("conversation_summary") or context.get("summary") or "No summary captured.")
    if context.get("details"):
        st.markdown("**Details captured in chat**")
        text_fields(list(context["details"].items()))
    with st.expander("Conversation transcript"):
        transcript(context.get("transcript", []))
    if h.get("lead_id"):
        linked = db.get_lead(h["lead_id"])
        if linked:
            st.markdown("**Linked lead**")
            text_fields([("Lead", linked.get("reference_code") or f"#{linked['id']}"),
                         ("Name", linked["name"]), ("Tier", linked["lead_score"]),
                         ("Service", linked["service_interest"])])
    with st.form(f"handoff_status_{hid}"):
        new_status = st.selectbox("Handoff status", db.HANDOFF_STATUSES,
                                  index=db.HANDOFF_STATUSES.index(h["status"])
                                  if h["status"] in db.HANDOFF_STATUSES else 0)
        if st.form_submit_button("Update handoff"):
            if new_status == h["status"]:
                st.warning("Status unchanged.")
            else:
                db.update_handoff_status(hid, new_status)
                _safe_log("Handoff Status Changed", f"Handoff #{hid} '{h['status']}' → '{new_status}'.")
                _flash(f"Handoff status updated to '{new_status}'.")


# --------------------------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------------------------

def render_admin_view() -> None:
    """Internal dashboard: KPIs, leads (+inspector & follow-up workflow), handoffs, activity."""
    st.header("📊 Admin Dashboard")
    if not _is_authenticated():
        _render_login()
        return
    if st.sidebar.button("Logout", key="admin_logout"):
        _logout()
        st.rerun()
    if flash := st.session_state.pop(FLASH_KEY, None):
        st.success(flash)  # admin-generated status text only

    try:
        kpis = db.get_dashboard_kpis()     # counted in SQL
        leads = db.get_lead_list()         # table columns only — no transcripts or drafts
        handoffs = db.get_all_handoff_requests()
        activities = db.get_recent_activities(limit=50)
    except sqlite3.Error as exc:
        st.error(f"Could not load dashboard data ({type(exc).__name__}).")
        return

    _render_kpis(kpis)
    tab_leads, tab_handoffs, tab_activity = st.tabs(["📋 Leads", "🙋 Handoffs", "📜 Activity"])
    with tab_leads:
        if leads:
            st.dataframe(leads, width="stretch", hide_index=True, column_order=_LEAD_COLUMNS,
                         column_config={"lead_score": "Tier", "score_total": "Score /100",
                                        "reference_code": "Reference"})
            _render_lead_inspector(leads)
        else:
            st.caption("No leads captured yet. Leads appear here after a quote request.")
    with tab_handoffs:
        _render_handoffs(handoffs)
    with tab_activity:
        if activities:
            st.dataframe(activities, width="stretch", hide_index=True,
                         column_order=("created_at", "event_type", "status", "lead_id", "description"))
        else:
            st.caption("No activity recorded yet.")
