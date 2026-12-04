"""Lead Intelligence tab of the authenticated Admin Dashboard (rendered only after admin login,
from `admin_view.render_admin_view`).

Read-only and advisory: shows the deterministic Lead Intelligence Score for existing leads,
a prioritised view, filters and a per-lead breakdown; an admin can request anonymised Gemini
insights for one lead at a time. Nothing here creates, edits or deletes leads, changes a status,
logs activity, sends a message or triggers a follow-up. The lead table deliberately omits names,
email addresses, phone numbers and company names.
"""

from __future__ import annotations

import hashlib
import html
import json
import sqlite3

import streamlit as st

from app import database as db
from app.lead_insights import LeadInsight, LeadInsightsAI, anonymized_context
from app.lead_intelligence import (BANDS, CLOSED_STATUS, SCORE_EXPLANATION, LeadIntel,
                                   filter_leads, latest_handoffs, score_leads)

CACHE_KEY = "li_insights"          # {lead_id: {"fingerprint": str, "insight": LeadInsight}}
GENERATED_KEY = "li_generated"     # Gemini requests made in this browser session
MAX_INSIGHTS_PER_SESSION = 5
SESSION_LIMIT_MESSAGE = ("You've reached the maximum number of AI lead analyses for this session. "
                         "The Lead Intelligence Score is still shown.")
SOURCE_LABELS = {"chat": "AI assistant chat", "form": "Form"}
ADVISORY_NOTE = ("Advisory only: scores come from each lead's own record. Nothing on this tab "
                 "changes a lead, sends a message or contacts anyone.")
GROUP_TITLES = {"High": "High priority — review first",
                "Medium": "Medium priority — gather missing information",
                "Low": "Low priority — nurture or review later"}


def _e(text: object) -> str:
    return html.escape(str(text))


def stats_html(intel: list[LeadIntel]) -> str:
    counts = {g: sum(1 for x in intel if x.group == g) for g in (*BANDS, CLOSED_STATUS)}
    cards = [("Total leads", len(intel))] + [(f"{b} priority", counts[b]) for b in BANDS] + \
            [("Closed", counts[CLOSED_STATUS])]
    return '<div class="nf-li-stats">' + "".join(
        f'<div class="nf-li-stat"><span>{_e(label)}</span><b>{value}</b></div>'
        for label, value in cards) + '</div>'


def priority_html(intel: list[LeadIntel]) -> str:
    columns = []
    for band in BANDS:
        rows = [x for x in intel if x.group == band]
        items = "".join(f'<li><strong>{_e(x.reference)}</strong><span>Score {x.score}/100</span>'
                        f'<em>{_e(x.action)}</em></li>' for x in rows[:8])
        more = f'<p class="nf-auto-footnote">+{len(rows) - 8} more in the table below</p>' if len(rows) > 8 else ""
        columns.append(f'<div class="nf-auto-group nf-auto-group--{band.lower()}"><h4>{_e(GROUP_TITLES[band])}</h4>'
                       + (f'<ul class="nf-auto-list nf-li-list">{items}</ul>{more}' if rows else "<p>None</p>")
                       + '</div>')
    return f'<div class="nf-auto-groups">{"".join(columns)}</div>'


def _table_rows(intel: list[LeadIntel], leads_by_id: dict[int, dict]) -> list[dict]:
    rows = []
    for x in intel:
        lead = leads_by_id.get(x.lead_id, {})
        rows.append({
            "Reference": x.reference, "Priority": x.group, "Score": x.score,
            "Service": lead.get("service_interest") or "—", "Budget": lead.get("budget_range") or "Unknown",
            "Timeline": lead.get("timeline") or "Unknown", "Status": lead.get("status") or "—",
            "Follow-up": lead.get("followup_status") or "—",
            "Source": SOURCE_LABELS.get(lead.get("source"), lead.get("source") or "—"),
            "Specialist request": x.handoff_status or "—",
            "Main reasons": " · ".join(x.reasons) or "—",
            "Missing information": ", ".join(x.missing) or "—",
        })
    return rows


def _fingerprint(context: dict) -> str:
    return hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _ul(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{_e(i)}</li>" for i in items) + "</ul>" if items else "<p>None identified.</p>"


def insight_html(i: LeadInsight) -> str:
    signals = "<ul>" + "".join(f"<li><strong>{_e(s.signal)}</strong> — evidence: {_e(s.evidence)}</li>"
                               for s in i.buying_signals) + "</ul>" if i.buying_signals else \
        "<p>No buying signals are supported by the available data.</p>"
    blocks = [
        ("1. Lead summary", f"<p>{_e(i.lead_summary)}</p>"),
        ("2. Business need", f"<p>{_e(i.business_need)}</p>"),
        ("3. Buying signals (with evidence)", signals),
        ("4. Missing qualification information", _ul(i.missing_information)),
        ("5. Possible objections or risks (hypotheses)", _ul(i.risk_hypotheses)),
        ("6. Recommended next action", f"<p>{_e(i.recommended_next_action)}</p>"),
        ("7. Discovery questions", _ul(i.discovery_questions)),
        ("8. Service fit", f"<p><strong>{_e(i.service_fit.service)}</strong> — {_e(i.service_fit.reasoning)}</p>"),
    ]
    if i.assumptions:
        blocks.append(("Assumptions", _ul(i.assumptions)))
    return '<div class="nf-audit-report">' + "".join(
        f'<div class="nf-audit-block"><h3>{_e(t)}</h3>{b}</div>' for t, b in blocks) + '</div>'


def _render_detail(x: LeadIntel, row: dict, handoff: dict | None, events: dict | None) -> None:
    st.html(f'<div class="nf-li-detail-head"><strong>{_e(x.reference)}</strong>'
            f'<span class="nf-chip nf-auto-chip nf-auto-chip--{x.band.lower()}"><b>{_e(x.group)}'
            f'{" (closed)" if x.closed and x.group != CLOSED_STATUS else ""}</b></span>'
            f'<span class="nf-li-score">{x.score}<small>/100</small></span></div>'
            f'<p class="nf-home-p"><strong>Suggested action (advisory):</strong> {_e(x.action)}</p>')
    st.dataframe([{"Factor": f.name, "Points": f"{f.points} / {f.max_points}",
                   "Signal": {"positive": "Positive", "negative": "Negative", "unknown": "Unknown"}[f.kind],
                   "Evidence": f.evidence} for f in x.factors], hide_index=True, width="stretch")
    st.caption(SCORE_EXPLANATION)
    if x.missing:
        st.html('<p class="nf-home-p"><strong>Information to collect:</strong> '
                + _e(", ".join(x.missing)) + '</p>')

    st.html('<h3 class="nf-li-h3">AI lead insights</h3><p class="nf-auto-footnote">Only anonymised '
            'business context is sent to the AI — never names, email addresses, phone numbers or '
            'company names. The score above cannot be changed by the AI.</p>')
    # Cache key from the summary row (no personal data, no full record needed to look it up).
    fingerprint = _fingerprint({"row": row, "handoff": handoff, "events": events, "score": x.score})
    cache = st.session_state.setdefault(CACHE_KEY, {})
    cached = cache.get(x.lead_id)
    insight = cached["insight"] if cached and cached["fingerprint"] == fingerprint else None
    error_key = f"li_error_{x.lead_id}"
    if insight is None and st.button("Generate AI insights", key=f"li_generate_{x.lead_id}",
                                     type="primary", icon=":material/psychology:"):
        used = st.session_state.get(GENERATED_KEY, 0)
        if used >= MAX_INSIGHTS_PER_SESSION:
            st.session_state[error_key] = SESSION_LIMIT_MESSAGE
        else:
            try:
                lead = db.get_lead(x.lead_id) or {}  # ONE full record, only now, only to anonymise it
            except sqlite3.Error as exc:
                st.warning(f"This lead's details could not be loaded ({type(exc).__name__}).")
                return
            with st.spinner("Analysing this lead…"):
                result = LeadInsightsAI().generate(anonymized_context(lead, x, handoff, events))
            if result.gemini_called:
                st.session_state[GENERATED_KEY] = used + 1
            if result.insight is not None:
                cache[x.lead_id] = {"fingerprint": fingerprint, "insight": result.insight}
                insight = result.insight
                st.session_state.pop(error_key, None)
            else:
                st.session_state[error_key] = result.error
    if insight is not None:
        if cached and cached["fingerprint"] == fingerprint:
            st.caption("Generated earlier in this session — no new AI request was made.")
        st.html(insight_html(insight))
        st.text_area("9. Suggested follow-up message (draft — not sent)", value=insight.followup_draft,
                     key=f"li_draft_{x.lead_id}_{fingerprint[:8]}", height=180, disabled=True)
        st.caption("Nothing has been sent. Review and edit this draft, then send it yourself if "
                   "appropriate.")
    elif error := st.session_state.get(error_key):
        st.warning(error, icon=":material/info:")


def render_lead_intelligence(handoffs: list[dict], events: dict | None) -> None:
    """Lead Intelligence tab body (caller guarantees the admin is authenticated)."""
    with st.container(key="nf_li"):
        st.caption(ADVISORY_NOTE)
        try:
            # Summary rows only (no names, contact details, requirement text or transcripts);
            # the dashboard never loads every full lead record.
            leads = db.get_lead_analysis_rows()
        except sqlite3.Error as exc:
            st.error(f"Lead data could not be loaded ({type(exc).__name__}).")
            return
        if not leads:
            st.info("No leads yet. Leads appear here after a quote request, a chat-to-quote "
                    "submission or a Growth Audit follow-up request.", icon=":material/inbox:")
            return
        intel = score_leads(leads, handoffs, events)
        leads_by_id = {lead["id"]: lead for lead in leads}
        st.html(stats_html(intel))
        st.html(priority_html(intel))

        with st.container(horizontal=True, key="nf_li_filters"):
            bands = st.multiselect("Priority", list(BANDS), key="li_bands", placeholder="All")
            statuses = st.multiselect("Lead status", list(db.LEAD_STATUSES), key="li_statuses",
                                      placeholder="All")
            sources = st.multiselect("Intent channel", list(SOURCE_LABELS), key="li_sources",
                                     format_func=SOURCE_LABELS.get, placeholder="All")
        handoff_only = st.checkbox("Only leads who asked to speak to a specialist", key="li_handoff_only")
        shown = filter_leads(intel, leads_by_id, bands, statuses, sources, handoff_only)
        if not shown:
            st.caption("No leads match these filters.")
            return
        st.dataframe(_table_rows(shown, leads_by_id), hide_index=True, width="stretch")

        options = [x.lead_id for x in shown]
        labels = {x.lead_id: f"{x.reference} · {x.group} · {x.score}/100" for x in shown}
        if st.session_state.get("li_selected") not in options:
            st.session_state.pop("li_selected", None)     # filtered out: fall back to the first lead
        selected = st.selectbox("Inspect a lead", options, format_func=labels.get, key="li_selected")
        x = next(i for i in shown if i.lead_id == selected)
        handoff = latest_handoffs(handoffs).get(selected)
        with st.container(key="nf_li_detail"):
            _render_detail(x, leads_by_id[selected], handoff, (events or {}).get(selected))
