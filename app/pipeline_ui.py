"""Sales Pipeline and Sales Analytics tabs of the authenticated Admin Dashboard (rendered only
after admin login, from `admin_view.render_admin_view`).

* Pipeline: leads grouped by their real status (New, Contacted, Qualified, Closed). An admin can
  move ONE lead to another valid status after an explicit confirmation; the change goes through
  `database.update_lead_status` (validated) and is logged as the existing "Status Changed"
  activity using the lead reference only. Scores and qualification are never changed, and no
  email, follow-up or external action is triggered.
* Analytics: deterministic counts from stored data (`app/sales_analytics.py`). Revenue and
  conversion rate are shown as not available because the schema cannot support them.
No names, email addresses, phone numbers or company names are displayed on these tabs.
"""

from __future__ import annotations

import html
import sqlite3
from datetime import date

import streamlit as st

from app import database as db
from app import sales_analytics as sa
from app.lead_intelligence import latest_handoffs, score_leads

FLASH_KEY = "pl_flash"
STATUS_HINTS = {"New": "Not contacted yet", "Contacted": "First contact made",
                "Qualified": "Need and fit confirmed", "Closed": "No longer active (outcome not recorded)"}


def _e(text: object) -> str:
    return html.escape(str(text))


def _load() -> list[dict] | None:
    try:
        # Summary rows only (no names, contact details, requirement text or transcripts).
        return db.get_lead_analysis_rows()
    except sqlite3.Error as exc:
        st.error(f"Lead data could not be loaded ({type(exc).__name__}).")
        return None


def board_html(leads: list[dict], handoffs: list[dict], events: dict | None) -> str:
    intel = {x.lead_id: x for x in score_leads(leads, handoffs, events)}
    linked = latest_handoffs(handoffs)
    columns = []
    for status in sa.STATUSES:
        cards = []
        for lead in (lead for lead in leads if lead.get("status") == status):
            x = intel.get(lead.get("id"))
            day = sa.created_date(lead)
            handoff = linked.get(lead.get("id"))
            cards.append(
                '<li class="nf-pl-card">'
                f'<div class="nf-pl-card-head"><strong>{_e(x.reference if x else lead.get("id"))}</strong>'
                + (f'<span class="nf-chip nf-auto-chip nf-auto-chip--{x.band.lower()}"><b>{_e(x.band)} · {x.score}</b></span>' if x else "")
                + '</div>'
                f'<span>{_e(lead.get("service_interest") or "Service not recorded")}</span>'
                f'<span class="nf-pl-meta">{_e(sa.SOURCES.get(lead.get("source"), lead.get("source") or "Unknown source"))}'
                f' · {_e(day.isoformat() if day else "Date unknown")}</span>'
                + (f'<span class="nf-pl-meta">Specialist request: {_e(handoff.get("status") or "unknown")}</span>' if handoff else "")
                + '</li>')
        body = f'<ul class="nf-pl-cards">{"".join(cards)}</ul>' if cards else '<p class="nf-pl-empty">No leads</p>'
        columns.append(f'<div class="nf-pl-col"><div class="nf-pl-col-head"><h4>{_e(status)}</h4>'
                       f'<b>{len(cards)}</b></div><p class="nf-pl-hint">{_e(STATUS_HINTS[status])}</p>{body}</div>')
    return f'<div class="nf-pl-board">{"".join(columns)}</div>'


def change_status(lead: dict, new_status: str, reference: str) -> tuple[bool, str]:
    """Validated status change + existing "Status Changed" activity (reference only, no PII)."""
    old = lead.get("status")
    if new_status not in db.LEAD_STATUSES:
        return False, "That is not a valid lead status."
    if new_status == old:
        return False, "Status unchanged."
    try:
        if not db.update_lead_status(lead["id"], new_status):
            return False, "Lead not found — nothing was changed."
    except (ValueError, sqlite3.Error) as exc:
        return False, f"Status could not be saved ({type(exc).__name__})."
    try:
        db.log_activity("Status Changed", f"Lead {reference} status '{old}' → '{new_status}' "
                                          "(Sales Pipeline).", status="Success", lead_id=lead["id"])
    except sqlite3.Error:
        pass                                           # the change itself was saved
    return True, f"{reference} moved from {old} to {new_status}. No message was sent."


def render_sales_pipeline(handoffs: list[dict], events: dict | None) -> None:
    """Sales Pipeline tab body (caller guarantees the admin is authenticated)."""
    with st.container(key="nf_pl"):
        st.caption("Leads grouped by their recorded status. Moving a lead only changes its status "
                   "and logs it — no email, follow-up or score change happens.")
        if flash := st.session_state.pop(FLASH_KEY, None):
            st.success(flash)
        leads = _load()
        if leads is None:
            return
        if not leads:
            st.info("No leads yet — the pipeline fills as quote, chat-to-quote and Growth Audit "
                    "follow-up requests arrive.", icon=":material/inbox:")
            return
        st.html(board_html(leads, handoffs, events))

        intel = {x.lead_id: x for x in score_leads(leads, handoffs, events)}
        by_id = {lead["id"]: lead for lead in leads}
        with st.form("pl_status_form"):
            st.html('<h3 class="nf-li-h3">Move a lead</h3>')
            left, right = st.columns(2)
            lead_id = left.selectbox(
                "Lead", list(by_id), key="pl_lead",
                format_func=lambda i: f"{intel[i].reference if i in intel else i} · {by_id[i].get('status')}")
            new_status = right.selectbox("New status", list(db.LEAD_STATUSES), key="pl_new_status")
            confirmed = st.checkbox("I confirm this status change", key="pl_confirm")
            submitted = st.form_submit_button("Save status change", type="primary")
        if submitted:
            lead = by_id.get(lead_id)
            if lead is None:
                st.error("Lead not found.")
            elif not confirmed:
                st.warning("Tick “I confirm this status change” to save. Nothing was changed.")
            else:
                reference = intel[lead_id].reference if lead_id in intel else f"#{lead_id}"
                ok, message = change_status(lead, new_status, reference)
                if ok:
                    st.session_state[FLASH_KEY] = message
                    st.rerun()
                st.warning(message)


def _bars(counts: dict[str, int], total: int, labels: dict[str, str] | None = None) -> str:
    rows = "".join(
        f'<div class="nf-budget-row"><div class="nf-budget-head"><span>{_e((labels or {}).get(k, k))}</span>'
        f'<b>{v} · {sa.share(v, total)}%</b></div><div class="nf-audit-bar">'
        f'<span style="width:{sa.share(v, total)}%"></span></div></div>'
        for k, v in counts.items())
    return f'<div class="nf-audit-report nf-pl-bars">{rows}</div>'


def analytics_html(a: sa.Analytics) -> str:
    cards = [("Leads", a.total), ("Open", a.open), ("Closed", a.closed),
             ("Specialist requests", a.specialist_requests), ("Pending specialist requests", a.specialist_pending),
             ("Leads with a logged status change", a.status_changes_logged)]
    stats = '<div class="nf-li-stats nf-pl-stats">' + "".join(
        f'<div class="nf-li-stat"><span>{_e(label)}</span><b>{value}</b></div>' for label, value in cards) + '</div>'
    unavailable = (
        '<div class="nf-pl-unavailable">'
        f'<div><strong>Revenue</strong><p>{_e(a.revenue_note)}</p></div>'
        f'<div><strong>Conversion rate</strong><p>{_e(a.conversion_note)}</p></div>'
        f'<p class="nf-auto-footnote">{_e(sa.SCHEMA_PROPOSAL)}</p></div>')
    peak = max(a.weekly.values(), default=0)
    weeks = "".join(
        f'<div class="nf-budget-row"><div class="nf-budget-head"><span>Week of {d.isoformat()}</span>'
        f'<b>{n}</b></div><div class="nf-audit-bar"><span style="width:{sa.share(n, peak)}%"></span></div></div>'
        for d, n in a.weekly.items()) or '<p class="nf-pl-empty">No dated leads in this selection.</p>'
    undated = (f'<p class="nf-auto-footnote">{a.undated} lead(s) have no valid creation date and are '
               'not shown in the trend.</p>' if a.undated else "")
    blocks = [("Leads by status", _bars(a.by_status, a.total)),
              ("Leads by source / intent channel", _bars(a.by_source, a.total, sa.SOURCES)),
              ("Lead Intelligence priority", _bars(a.by_band, a.total)),
              ("Original heuristic score", _bars(a.by_heuristic, a.total))]
    grid = '<div class="nf-pl-grid">' + "".join(
        f'<div class="nf-pl-panel"><h4>{_e(t)}</h4>{b}</div>' for t, b in blocks) + '</div>'
    trend = (f'<div class="nf-pl-panel"><h4>New leads per week (created date, UTC)</h4>'
             f'<div class="nf-audit-report nf-pl-bars">{weeks}</div>{undated}</div>')
    return stats + unavailable + grid + trend


def render_sales_analytics(handoffs: list[dict], events: dict | None) -> None:
    """Sales Analytics tab body (caller guarantees the admin is authenticated)."""
    with st.container(key="nf_sa"):
        st.caption("Counts calculated from stored lead records only. Nothing here is estimated.")
        leads = _load()
        if leads is None:
            return
        if not leads:
            st.info("No leads yet — analytics appear once leads are captured.", icon=":material/inbox:")
            st.html(analytics_html(sa.compute([])))
            return
        dated = [d for d in (sa.created_date(lead) for lead in leads) if d]
        first, last = (min(dated), max(dated)) if dated else (date.today(), date.today())
        with st.container(horizontal=True, key="nf_sa_filters"):
            period = st.date_input("Created between", value=(first, last), key="sa_period",
                                   format="YYYY-MM-DD")
            statuses = st.multiselect("Status", list(sa.STATUSES), key="sa_statuses", placeholder="All")
            sources = st.multiselect("Source", list(sa.SOURCES), key="sa_sources",
                                     format_func=sa.SOURCES.get, placeholder="All")
        include_undated = st.checkbox("Include leads without a valid creation date", value=True,
                                      key="sa_include_undated")
        start, end = (period if isinstance(period, (list, tuple)) and len(period) == 2
                      else (period[0], period[0]) if isinstance(period, (list, tuple)) and period
                      else (None, None))
        shown = sa.filter_leads(leads, start, end, statuses, sources, include_undated)
        intel = {x.lead_id: x for x in score_leads(shown, handoffs, events)}
        st.html(analytics_html(sa.compute(shown, handoffs, intel, events)))
