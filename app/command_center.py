"""Admin Command Center: a grounded operational overview inside the Admin Dashboard.

Everything shown is read from stored records — lead counts and states, follow-up states,
handoff states and the activity log. Nothing is estimated, forecast or inferred (no revenue,
conversion or recovery figures). Customer-written text is never rendered here: activity
descriptions are omitted (they can quote customer messages) and the remaining values are
shown in static tables, which do not interpret Markdown.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from app import database as db

OPEN_LEAD_KEY = "cc_open_lead"
INSPECT_LEAD_KEY = "inspect_lead_id"  # the existing Lead inspector selectbox (Leads tab)
RECENT_ACTIVITY_LIMIT = 8

# Friendly names for event types the app writes. Unknown types are shown as stored.
EVENT_LABELS: dict[str, str] = {
    "Lead Captured": "Lead captured",
    # Written at capture with the score; NOT the 'Qualified' pipeline status.
    "Lead Qualified": "Lead scored",
    "Duplicate Submission": "Duplicate request ignored",
    "Email Notification": "Lead notification email",
    "Status Changed": "Lead status changed",
    "Proposal Drafted": "Proposal drafted",
    "Proposal Edited": "Proposal edited",
    "Follow-up Drafted": "Follow-up drafted",
    "Follow-up Edited": "Follow-up edited",
    "Follow-up Approved": "Follow-up approved",
    "Follow-up Email": "Follow-up send attempt",
    "Follow-up Recovery": "Interrupted send moved to review",
    "Follow-up Review Resolved": "Delivery review resolved",
    "Human Handoff": "Handoff requested",
    "Handoff Status Changed": "Handoff status changed",
    "Escalation Triggered": "Assistant suggested a specialist",
    "Chat Query": "Assistant question",
    "AI Usage Limit": "AI usage limit reached",
}


def event_label(event_type: str) -> str:
    """Friendly label for a stored event type (the stored value if it is not mapped)."""
    return EVENT_LABELS.get(event_type, event_type)


def format_timestamp(value: str | None) -> str:
    """'2026-12-02T09:05:00+00:00' -> '02 Dec 2026, 09:05 UTC'. Unparseable values are shown
    as stored; empty values as '—'. Naive timestamps are treated as UTC (how they are written)."""
    if not value:
        return "—"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def format_date(value: str | None) -> str:
    """Date part only, e.g. '02 Dec 2026'."""
    text = format_timestamp(value)
    return text.split(",")[0] if text.endswith("UTC") else text


def priority_rows(leads: list[dict]) -> list[dict]:
    """Display rows for the shortlist (order preserved from `db.get_priority_leads`)."""
    return [{
        "Reference": lead.get("reference_code") or f"#{lead['id']}",
        "Lead": lead["name"],
        "Service": lead["service_interest"],
        "Tier": lead["lead_score"],
        "Score": f"{lead['score_total']}/100" if lead.get("score_total") is not None else "—",
        "Status": lead["status"],
        "Captured": format_date(lead.get("created_at")),
    } for lead in leads]


def activity_rows(activities: list[dict], references: dict[int, str]) -> list[dict]:
    """Display rows for recent activity, newest first (input order preserved).

    `references` maps lead id -> reference code. Descriptions are deliberately left out.
    """
    rows = []
    for act in activities:
        lead_id = act.get("lead_id")
        rows.append({
            "When": format_timestamp(act.get("created_at")),
            "Event": event_label(act["event_type"]),
            "Result": act.get("status") or "—",
            "Lead": (references.get(lead_id) or f"#{lead_id}") if lead_id else "—",
            "Logged as": act["event_type"],
        })
    return rows


def _sort_key(act: dict) -> tuple[float, int]:
    """(timestamp, id) for newest-first ordering; unparseable timestamps sort last."""
    try:
        moment = datetime.fromisoformat(act.get("created_at") or "")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        stamp = moment.timestamp()
    except ValueError:
        stamp = float("-inf")
    return stamp, act.get("id") or 0


def latest_activities(activities: list[dict], limit: int = RECENT_ACTIVITY_LIMIT) -> list[dict]:
    """The `limit` most recent entries by recorded time (log id breaks ties), newest first."""
    return sorted(activities, key=_sort_key, reverse=True)[:limit]


def _open_in_inspector() -> None:
    """Preselect the chosen shortlisted lead in the existing Lead inspector."""
    chosen = st.session_state.get(OPEN_LEAD_KEY)
    if chosen is not None:
        st.session_state[INSPECT_LEAD_KEY] = chosen
        st.session_state[OPEN_LEAD_KEY] = None  # acts as a one-shot picker


# Tooltips for the Command Center cards (definitions match `db.get_command_center_kpis()`).
CC_KPI_HELP: dict[str, str] = {
    "Total Leads": ("Every lead stored in the database — the same count as 'Total Leads' in the "
                    "row above."),
    "Qualified Leads": "Leads whose pipeline status is 'Qualified'.",
    "Hot Opportunities": ("Leads whose recorded tier is 'Hot', in any pipeline status. This is "
                          "currently the same set of leads as '🔥 Hot Leads' in the row above."),
    "Pending Approvals": ("Follow-ups waiting for owner approval: new drafts ('Draft Ready') plus "
                          "failed sends ('Send Failed'), because retrying a failed send needs a "
                          "fresh approval. 'Follow-ups to Approve' in the row above counts "
                          "'Draft Ready' only."),
    "Open Handoffs": ("Handoff requests that are still open: 'Pending' plus 'In Progress'. "
                      "'In Progress' requests are no longer awaiting initial pickup, so "
                      "'Pending Handoffs' in the row above counts 'Pending' only."),
}
KPI_RELATION_NOTE = ("Some cards overlap with the row above by design: 'Pending Approvals' and "
                     "'Open Handoffs' cover more statuses than 'Follow-ups to Approve' and "
                     "'Pending Handoffs'. Each card's ⓘ icon gives its exact definition.")


def _render_kpis(kpis: dict[str, int]) -> None:
    with st.container(horizontal=True, wrap=True, gap="small", key="nf_cc_kpis"):
        st.metric("Total Leads", kpis["total_leads"], border=True, width="stretch",
                  help=CC_KPI_HELP["Total Leads"])
        st.metric("Qualified Leads", kpis["qualified_leads"], border=True, width="stretch",
                  help=CC_KPI_HELP["Qualified Leads"])
        st.metric("Hot Opportunities", kpis["hot_leads"], border=True, width="stretch",
                  help=CC_KPI_HELP["Hot Opportunities"])
        st.metric("Pending Approvals", kpis["pending_approvals"], border=True, width="stretch",
                  help=CC_KPI_HELP["Pending Approvals"])
        st.metric("Open Handoffs", kpis["open_handoffs"], border=True, width="stretch",
                  help=CC_KPI_HELP["Open Handoffs"])
    st.caption(f"Pending approvals: {kpis['drafts_awaiting_approval']} new follow-up draft(s), "
               f"{kpis['failed_sends_awaiting_reapproval']} failed send(s) to re-approve. "
               "Counts come straight from stored records; nothing is estimated.")
    st.caption(KPI_RELATION_NOTE)


def _render_shortlist(leads: list[dict]) -> None:
    st.markdown("#### Priority lead shortlist")
    st.caption("Open Hot and Warm leads (not Closed), ordered by tier, then recorded score, "
               "then newest. A sorting aid only — not a prediction of intent or value.")
    if not leads:
        st.info("No open Hot or Warm leads right now.")
        return
    st.table(pd.DataFrame(priority_rows(leads)), hide_index=True)
    by_id = {lead["id"]: lead for lead in leads}
    st.selectbox("Open a shortlisted lead in the Lead inspector", list(by_id), index=None,
                 key=OPEN_LEAD_KEY, on_change=_open_in_inspector,
                 placeholder="Choose a lead, then open the Leads tab",
                 format_func=lambda i: by_id[i].get("reference_code") or f"#{i}")


def _render_activity(activities: list[dict], references: dict[int, str]) -> None:
    st.markdown("#### Recent activity")
    if not activities:
        st.info("No activity has been logged yet.")
    else:
        rows = activity_rows(latest_activities(activities), references)
        st.table(pd.DataFrame(rows), hide_index=True)
    st.caption("The log lists actions recorded by this app. An action missing from the log is "
               "not proof that it never happened. Full details are in the Activity tab.")


# Follow-up Approval Queue (read-only) -------------------------------------------------------

APPROVAL_OPENED_KEY = "ap_opened"  # reference of the lead last opened from the queue
# Follow-up states that need an admin's attention, most urgent first. 'Approved & Sent' and
# 'Not Generated' are deliberately absent: nothing is waiting on an admin for them.
QUEUE_STATUSES: tuple[str, ...] = ("Needs Review", "Send Failed", "Sending", "Approved",
                                   "Draft Ready")
STATUS_MEANING: dict[str, str] = {
    "Draft Ready": "A follow-up draft is waiting for an admin to review and approve.",
    "Approved": "The follow-up is approved and waiting to be sent.",
    "Sending": ("The system is processing the approved send. If it remains here, inspect "
                "recovery status."),
    "Send Failed": ("The previous send attempt failed. Review the draft and approve again before "
                    "retrying."),
    "Needs Review": ("The previous send attempt has an uncertain outcome. Check the existing "
                     "recovery workflow before taking further action."),
}
NEXT_STEP: dict[str, str] = {
    "Draft Ready": "Open the lead's Follow-up tab, review the draft and approve it. Approving "
                   "does not send anything.",
    "Approved": "Open the lead's Follow-up tab and send it when ready. Editing the draft resets "
                "the approval.",
    "Sending": "If it is still Sending after a few minutes, open the lead's Follow-up tab to see "
               "the recovery options. Nothing is resent automatically.",
    "Send Failed": "Open the lead's Follow-up tab, review the draft, and approve it again if it "
                   "should be retried.",
    "Needs Review": "Open the lead's Follow-up tab and complete the manual delivery check first.",
}


def approval_queue(leads: list[dict]) -> list[dict]:
    """Leads whose follow-up awaits admin attention, most urgent status first (input order —
    newest first from `get_lead_list` — is kept within a status). Pure: no database access."""
    queued = [lead for lead in leads if lead.get("followup_status") in QUEUE_STATUSES]
    return sorted(queued, key=lambda lead: QUEUE_STATUSES.index(lead["followup_status"]))


def _open_from_queue(lead_id: int, reference: str) -> None:
    """Preselect the lead in the existing Lead inspector (same mechanism as the shortlist
    picker: write `inspect_lead_id` in a callback, before the inspector renders)."""
    st.session_state[INSPECT_LEAD_KEY] = lead_id
    st.session_state[APPROVAL_OPENED_KEY] = reference


def _render_approval_queue(leads: list[dict]) -> None:
    st.markdown("#### Follow-up Approval Queue")
    queue = approval_queue(leads)
    if not queue:
        st.info("No follow-ups currently need attention.")
        return
    st.caption(f"{len(queue)} follow-up(s) need attention. This queue is read-only: review, "
               "approve and send happen in each lead's Follow-up tab.")
    if opened := st.session_state.pop(APPROVAL_OPENED_KEY, None):  # shown once after a click
        st.success(f"{opened} is selected in the Lead inspector. Open the Leads tab, then its "
                   "Follow-up sub-tab.")
    for lead in queue:
        status = lead["followup_status"]  # one of QUEUE_STATUSES (validated on write)
        reference = lead.get("reference_code") or f"#{lead['id']}"
        slug = status.lower().replace(" ", "_")
        with st.container(border=True, key=f"nf_ap_{slug}_{lead['id']}"):
            st.markdown(f"**{status}**")
            details = [reference, (lead.get("name") or "")[:60]]
            if lead.get("service_interest"):
                details.append(lead["service_interest"])
            st.text(" · ".join(part for part in details if part))  # customer text: literal
            st.caption(STATUS_MEANING[status])
            st.caption("Next step: " + NEXT_STEP[status])
            st.button("Open in inspector", key=f"ap_open_{lead['id']}",
                      on_click=_open_from_queue, args=(lead["id"], reference))


def render_command_center(kpis: dict[str, int], priority_leads: list[dict],
                          activities: list[dict], references: dict[int, str],
                          leads: list[dict] | None = None) -> None:
    """Render the Command Center from data already loaded by the Admin Dashboard.

    `leads` are the `get_lead_list()` rows the dashboard already loaded (used by the Follow-up
    Approval Queue; no extra query).
    """
    st.caption("Operational overview of leads, approvals, handoffs and recent activity.")
    _render_kpis(kpis)
    with st.container(key="nf_cc_queue"):
        _render_approval_queue(leads or [])
    with st.container(key="nf_cc_shortlist"):
        _render_shortlist(priority_leads)
    with st.container(key="nf_cc_activity"):
        _render_activity(activities, references)
