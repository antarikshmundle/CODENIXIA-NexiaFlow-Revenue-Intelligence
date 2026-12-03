"""Revenue Recovery tab: a read-only, explainable recovery queue for the Admin Dashboard.

Nothing here changes data. It never generates, edits, approves or sends a follow-up, changes a
status or resolves a handoff — it explains which existing control to use next. Dismissing an
alert hides it for the current browser session only (`st.session_state`, keys prefixed `rr_`).

All displayed text is produced by the recovery engine from stored states and timestamps plus
app-generated reference codes; no customer-written text reaches this tab.
"""

from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

from app import recovery_engine as engine
from app.business_hours import DISCLOSURE

DISMISSED_KEY = "rr_dismissed"
OPEN_LEAD_KEY = "rr_open_lead"
INSPECT_LEAD_KEY = "inspect_lead_id"  # the existing Lead inspector selectbox (Leads tab)


def dismissed() -> set[str]:
    """Fingerprints dismissed in this session (never persisted)."""
    return st.session_state.setdefault(DISMISSED_KEY, set())


def _dismiss(fp: str) -> None:
    dismissed().add(fp)


def _restore_all() -> None:
    st.session_state[DISMISSED_KEY] = set()


def _open_in_inspector() -> None:
    """Preselect the chosen lead in the existing Lead inspector (same pattern as the Command
    Center picker); the picker then resets itself."""
    chosen = st.session_state.get(OPEN_LEAD_KEY)
    if chosen is not None:
        st.session_state[INSPECT_LEAD_KEY] = chosen
        st.session_state[OPEN_LEAD_KEY] = None


def _render_counts(active: list[engine.RecoveryAlert]) -> None:
    with st.container(horizontal=True, wrap=True, gap="small", key="nf_rr_counts"):
        st.metric("Active Alerts", len(active), border=True, width="stretch",
                  help="Recovery alerts not dismissed in this session.")
        for priority in engine.PRIORITIES:
            st.metric(priority, sum(a.priority == priority for a in active), border=True,
                      width="stretch")


def _render_alert(alert: engine.RecoveryAlert) -> None:
    with st.container(border=True, key=f"nf_rr_card_{alert.fingerprint}"):
        st.markdown(f"**{alert.priority} · {alert.rule} · {alert.title}**")  # static engine text
        meta = [f"{'Handoff' if alert.entity_type == 'handoff' else 'Lead'}: {alert.reference}"]
        if alert.lead_tier:
            meta.append(f"Tier: {alert.lead_tier}")
        if alert.age_label:
            meta.append(f"Age: {alert.age_label}")
        st.text("   ".join(meta))
        st.text("Evidence\n" + "\n".join(f"  • {line}" for line in alert.evidence))
        st.text(f"Why it matters\n  {alert.reason}")
        st.text(f"Next best action\n  {alert.next_action}")
        if alert.uncertainties:
            st.text("Limitations\n" + "\n".join(f"  • {line}" for line in alert.uncertainties))
        st.button("Dismiss for this session", key=f"rr_dismiss_{alert.fingerprint}",
                  type="tertiary", icon=":material/visibility_off:",
                  on_click=_dismiss, args=(alert.fingerprint,))


def render_revenue_recovery(inputs: dict | None, load_error: str | None = None,
                            now: datetime | None = None, smtp_configured: bool = True) -> None:
    """Render the recovery queue. Failures stay inside this tab."""
    st.caption("A read-only queue of follow-up risks found by fixed, explainable rules (R1–R8) "
               "in NexiaFlow's stored records. Actions stay in the existing Leads and Handoffs "
               "controls; nothing here sends, approves or changes anything.")
    st.caption(DISCLOSURE)
    if load_error or inputs is None:
        st.error(f"Revenue Recovery data could not be loaded ({load_error or 'unavailable'}). "
                 "The rest of the dashboard is unaffected.")
        return
    try:
        alerts = engine.evaluate_recovery(inputs["leads"], inputs["events"], inputs["handoffs"],
                                          now or datetime.now(timezone.utc), smtp_configured)
    except Exception as exc:  # keep a rule failure inside this tab
        st.error(f"Revenue Recovery could not evaluate the rules ({type(exc).__name__}). "
                 "The rest of the dashboard is unaffected.")
        return

    hidden = dismissed()
    active = [a for a in alerts if a.fingerprint not in hidden]
    _render_counts(active)
    hidden_now = len(alerts) - len(active)
    if hidden_now:
        st.caption(f"{hidden_now} alert(s) dismissed for this session only. They return in a new "
                   "session or when the underlying evidence changes.")
        st.button("Restore dismissed alerts", key="rr_restore", on_click=_restore_all,
                  icon=":material/undo:")

    if not alerts:
        st.info("No recovery alerts match the current rules. This reflects only what NexiaFlow "
                "has recorded; work done outside the app is not visible here.")
        return
    if not active:
        st.info("All current alerts are dismissed for this session.")
        return

    lead_alerts = {}
    for alert in active:
        if alert.lead_id is not None and alert.lead_id not in lead_alerts:
            lead_alerts[alert.lead_id] = alert.reference if alert.entity_type == "lead" else \
                f"Lead #{alert.lead_id}"
    if lead_alerts:
        st.selectbox("Open a lead from this queue in the Lead inspector", list(lead_alerts),
                     index=None, key=OPEN_LEAD_KEY, on_change=_open_in_inspector,
                     placeholder="Choose a lead, then open the Leads tab",
                     format_func=lambda i: lead_alerts[i])

    for priority in engine.PRIORITIES:
        group = [a for a in active if a.priority == priority]
        if group:  # severity-keyed group wrapper (styling only)
            with st.container(key=f"nf_rr_group_{priority.lower()}"):
                st.markdown(f"#### {priority} ({len(group)})")
                for alert in group:
                    _render_alert(alert)
