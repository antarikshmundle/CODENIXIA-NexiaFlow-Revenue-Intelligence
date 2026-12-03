"""Revenue Recovery engine: deterministic, explainable follow-up alerts (rules R1–R8).

Pure and side-effect free: no database access, no writes, no Gemini, no email, no Streamlit.
Inputs are the minimal records from `database.get_recovery_inputs()` plus an explicit `now`.

Honesty rules applied throughout:
    * Only recorded facts are stated as facts. A missing activity record never proves that
      something did not happen, and SMTP acceptance is never treated as delivery.
    * When a time cannot be established (missing, unparseable, timezone-naive, or from an
      earlier draft/approval cycle) the age is reported as unknown — never invented.
    * No revenue, value, conversion or "recovered" claims are produced.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.business_hours import business_hours_between, is_aware, parse_timestamp

# Thresholds (strictly greater than).
R1_FIRST_RESPONSE_HOURS = 24.0    # business hours
R3_APPROVED_UNSENT_HOURS = 4.0    # business hours
R4_HANDOFF_HOURS = 24.0           # business hours
R5_DRAFT_WAITING_HOURS = 9.0      # business hours (one working day)
R6_PROPOSAL_HOURS = 27.0          # business hours (3 x 9 working hours)
R7_INACTIVITY = timedelta(days=7)  # calendar time
# Same definition as `database.FOLLOWUP_SEND_STALE_AFTER` (kept in sync by a test).
STALE_SEND_AFTER = timedelta(minutes=5)

PRIORITIES: tuple[str, ...] = ("Critical", "High", "Medium", "Low")
TIERS: tuple[str, ...] = ("Hot", "Warm", "Cold")
ACTIVE_LEAD_STATUSES: tuple[str, ...] = ("New", "Contacted", "Qualified")
OPEN_HANDOFF_STATUSES: tuple[str, ...] = ("Pending", "In Progress")
UNKNOWN = "unknown"

RULE_NAMES: dict[str, str] = {
    "R1": "First response overdue",
    "R2": "Follow-up failed or unverified",
    "R3": "Approved follow-up not sent",
    "R4": "Unresolved handoff",
    "R5": "Follow-up draft awaiting approval",
    "R6": "Proposal drafted without recorded follow-up",
    "R7": "No recent recorded activity",
    "R8": "Incomplete qualification",
}

NO_OUTBOUND = "No successful outbound follow-up is recorded in NexiaFlow."
OUTSIDE_APP = ("Calls, personal emails and other contact made outside NexiaFlow are not "
               "visible here.")
SMTP_UNAVAILABLE = ("Email delivery is not configured (SMTP settings missing), so NexiaFlow "
                    "cannot send follow-ups right now.")
R2_TEXT = {
    "Send Failed": ("Follow-up sending failed or was marked unsuccessful. Customer delivery is "
                    "not confirmed."),
    "Needs Review": ("The previous send outcome is uncertain. Manual verification is "
                     "required."),
    "Sending": ("The application has a stale Sending state. The final email outcome is "
                "unverified."),
}
R4_IN_PROGRESS = ("The handoff is currently In Progress. Its transition time is unavailable, "
                  "so age is measured from original creation.")
R6_TEXT = ("A proposal draft exists, but no subsequent follow-up is recorded. Proposal "
           "delivery is not tracked.")


@dataclass(frozen=True)
class RecoveryAlert:
    """One explainable recovery alert. `evidence` holds recorded facts only; everything that
    could not be established goes in `uncertainties`."""

    fingerprint: str
    rule: str
    entity_type: str            # "lead" | "handoff"
    entity_id: int
    reference: str
    priority: str
    title: str
    evidence: tuple[str, ...]
    reason: str
    next_action: str
    uncertainties: tuple[str, ...]
    timestamp: str | None       # the stored timestamp the age is measured from, if any
    age_label: str | None       # human-readable elapsed time, only when calculable
    overdue_ratio: float | None  # elapsed / threshold, only when calculable (for ordering)
    lead_id: int | None
    lead_tier: str | None


# --------------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------------

def fingerprint(entity_type: str, entity_id: int, rule: str, *evidence: object) -> str:
    """Deterministic identity (SHA-256 of the identifying parts; never Python's `hash()`)."""
    raw = "|".join([entity_type, str(entity_id), rule, *(str(part) for part in evidence)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _fmt_time(moment: datetime) -> str:
    """'02 Dec 2026, 09:05 UTC' (stored times are UTC; shown in UTC like the rest of the admin)."""
    return moment.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def _business_age(hours: float) -> str:
    return f"{hours:.1f} business hours"


def _calendar_age(delta: timedelta) -> str:
    days = delta.total_seconds() / 86400
    return f"{days:.1f} calendar days"


def _lead_ref(lead: dict) -> str:
    return lead.get("reference_code") or f"Lead #{lead['id']}"


def _latest_valid(*values: object) -> tuple[datetime | None, bool]:
    """(latest parseable timestamp, any_value_unreadable) over the non-empty `values`."""
    parsed, unreadable = [], False
    for value in values:
        if value in (None, ""):
            continue
        moment = parse_timestamp(value)
        if moment is None:
            unreadable = True
        else:
            parsed.append(moment)
    return (max(parsed) if parsed else None), unreadable


def _alert(lead: dict | None, *, rule: str, priority: str, evidence: list[str], reason: str,
           next_action: str, uncertainties: list[str], fp_parts: tuple, timestamp: str | None,
           age_label: str | None = None, overdue_ratio: float | None = None,
           handoff: dict | None = None, lead_tier: str | None = None) -> RecoveryAlert:
    if handoff is not None:
        entity_type, entity_id = "handoff", int(handoff["id"])
        reference = handoff.get("reference_code") or f"Handoff #{entity_id}"
        lead_id = handoff.get("lead_id")
    else:
        assert lead is not None
        entity_type, entity_id = "lead", int(lead["id"])
        reference, lead_id, lead_tier = _lead_ref(lead), int(lead["id"]), lead.get("lead_score")
    return RecoveryAlert(
        fingerprint=fingerprint(entity_type, entity_id, rule, *fp_parts),
        rule=rule, entity_type=entity_type, entity_id=entity_id, reference=reference,
        priority=priority, title=RULE_NAMES[rule], evidence=tuple(evidence), reason=reason,
        next_action=next_action, uncertainties=tuple(uncertainties), timestamp=timestamp,
        age_label=age_label, overdue_ratio=overdue_ratio, lead_id=lead_id, lead_tier=lead_tier)


# --------------------------------------------------------------------------------------------
# Rules (each returns an alert or None; they never read the clock)
# --------------------------------------------------------------------------------------------

def rule_r1(lead: dict, ev: dict, now: datetime, smtp_configured: bool = True) -> RecoveryAlert | None:
    """New lead, no recorded successful outbound follow-up, > 24 business hours old."""
    if lead.get("status") != "New" or ev.get("followup_email_success_at"):
        return None
    created = parse_timestamp(lead.get("created_at"))
    if created is None:
        return None
    hours = business_hours_between(created, now)
    if hours <= R1_FIRST_RESPONSE_HOURS:
        return None
    action = ("Open the lead in the Lead inspector and prepare a follow-up in its Follow-up tab "
              "(owner approval is required before anything is sent). If the customer was already "
              "contacted outside NexiaFlow, update the pipeline status in the inspector.")
    if not smtp_configured:
        action += " " + SMTP_UNAVAILABLE
    return _alert(
        lead, rule="R1", priority="Critical" if lead.get("lead_score") == "Hot" else "High",
        evidence=[f"Pipeline status is New; lead captured {_fmt_time(created)}.",
                  f"{_business_age(hours)} have passed since capture (threshold: more than "
                  f"{R1_FIRST_RESPONSE_HOURS:.0f}).",
                  NO_OUTBOUND],
        reason="A new enquiry without a recorded first follow-up is at risk of going cold.",
        next_action=action,
        uncertainties=[OUTSIDE_APP, "Automatic acknowledgement emails and status changes are not "
                       "counted as a follow-up."],
        fp_parts=(lead.get("created_at"),), timestamp=lead.get("created_at"),
        age_label=_business_age(hours), overdue_ratio=hours / R1_FIRST_RESPONSE_HOURS)


def _stale_sending(value: object, now: datetime) -> tuple[bool, str | None]:
    """(is_stale, uncertainty) using the existing stale-send semantics without crashing.

    Mirrors `database.is_followup_send_stale`: a missing or unparseable start counts as stale
    (the send cannot still be running). A timezone-naive start cannot be compared without
    guessing a timezone, so it is NOT classified as stale here.
    """
    text = value if isinstance(value, str) else ""
    if not text.strip():
        return True, "The send start time was not recorded."
    try:
        started = datetime.fromisoformat(text.strip())
    except ValueError:
        return True, "The recorded send start time is unreadable."
    if not is_aware(started):
        return False, None
    return now - started > STALE_SEND_AFTER, None


def rule_r2(lead: dict, ev: dict, now: datetime, smtp_configured: bool = True) -> RecoveryAlert | None:
    """Follow-up 'Send Failed', 'Needs Review', or a stale 'Sending'."""
    status = lead.get("followup_status")
    uncertainties = ["SMTP acceptance is not proof of delivery, and customer receipt is never "
                     "tracked by NexiaFlow."]
    sending_at = lead.get("followup_sending_at") or ""
    if status == "Send Failed":
        action = ("Open the lead's Follow-up tab. If the follow-up should still go out, review the "
                  "draft and re-approve it; nothing is ever resent automatically.")
    elif status == "Needs Review":
        action = ("Open the lead's Follow-up tab, search the sender's mailbox for the Message-ID "
                  "shown there, and record whether the email was delivered.")
    elif status == "Sending":
        stale, note = _stale_sending(sending_at, now)
        if not stale:
            return None
        if note:
            uncertainties.append(note)
        action = ("Open the lead's Follow-up tab and use 'Mark for manual review'. This does not "
                  "resend anything.")
    else:
        return None
    if status != "Needs Review" and not smtp_configured:
        action += " " + SMTP_UNAVAILABLE
    evidence = [R2_TEXT[status], f"Follow-up status is '{status}'."]
    if lead.get("has_message_id"):
        evidence.append("A Message-ID was recorded for the send attempt (see the Follow-up tab).")
    started = parse_timestamp(sending_at)
    if started is not None:
        evidence.append(f"The last send attempt started {_fmt_time(started)}.")
    return _alert(
        lead, rule="R2", priority="Critical", evidence=evidence,
        reason="A follow-up the owner approved may not have reached the customer.",
        next_action=action, uncertainties=uncertainties,
        fp_parts=(status, sending_at or "no-send-time"), timestamp=sending_at or None)


def rule_r3(lead: dict, ev: dict, now: datetime, smtp_configured: bool = True) -> RecoveryAlert | None:
    """Follow-up 'Approved' for > 4 business hours (approval time from the current cycle)."""
    if lead.get("followup_status") != "Approved":
        return None
    approved_raw = ev.get("followup_approved_at")
    approved = parse_timestamp(approved_raw)
    later, unreadable = _latest_valid(ev.get("followup_drafted_at"), ev.get("followup_edited_at"),
                                      ev.get("followup_email_at"))
    current_cycle = approved is not None and not unreadable and (later is None or approved >= later)
    if smtp_configured:
        action = ("Open the lead's Follow-up tab and press 'Send approved email' if the follow-up "
                  "should still go out.")
        reason = "An approved follow-up is waiting to be sent."
    else:
        action = (SMTP_UNAVAILABLE + " Configure SMTP for this deployment, then send it from the "
                  "lead's Follow-up tab.")
        reason = "An approved follow-up cannot be sent until email delivery is configured."
    if not current_cycle:
        return _alert(
            lead, rule="R3", priority="Medium",
            evidence=["Follow-up status is 'Approved'; it has not been sent."],
            reason=reason, next_action=action,
            uncertainties=["Approval time unknown: no approval record for the current draft could "
                           "be found, so how long it has waited cannot be calculated."],
            fp_parts=(UNKNOWN,), timestamp=None)
    hours = business_hours_between(approved, now)
    if hours <= R3_APPROVED_UNSENT_HOURS:
        return None
    return _alert(
        lead, rule="R3", priority="High",
        evidence=["Follow-up status is 'Approved'; it has not been sent.",
                  f"Approved {_fmt_time(approved)} — {_business_age(hours)} ago (threshold: more "
                  f"than {R3_APPROVED_UNSENT_HOURS:.0f})."],
        reason=reason, next_action=action, uncertainties=[],
        fp_parts=(approved_raw,), timestamp=approved_raw,
        age_label=_business_age(hours), overdue_ratio=hours / R3_APPROVED_UNSENT_HOURS)


def rule_r4(handoff: dict, now: datetime, lead_tier: str | None = None) -> RecoveryAlert | None:
    """Handoff 'Pending' or 'In Progress' for > 24 business hours since creation."""
    status = handoff.get("status")
    if status not in OPEN_HANDOFF_STATUSES:
        return None
    created = parse_timestamp(handoff.get("created_at"))
    if created is None:
        return None
    hours = business_hours_between(created, now)
    if hours <= R4_HANDOFF_HOURS:
        return None
    uncertainties = [R4_IN_PROGRESS] if status == "In Progress" else []
    evidence = [f"Handoff status is '{status}'; requested {_fmt_time(created)}.",
                f"{_business_age(hours)} since the request (threshold: more than "
                f"{R4_HANDOFF_HOURS:.0f})."]
    if not handoff.get("lead_id"):
        evidence.append("This handoff is not linked to a lead.")
    return _alert(
        None, handoff=handoff, lead_tier=lead_tier, rule="R4", priority="High",
        evidence=evidence,
        reason="A customer asked for a human specialist and the request is still open.",
        next_action=("Open the Handoffs tab, select this handoff, reply to the customer, and "
                     "update its status when it is resolved."),
        uncertainties=uncertainties, fp_parts=(handoff.get("created_at"),),
        timestamp=handoff.get("created_at"), age_label=_business_age(hours),
        overdue_ratio=hours / R4_HANDOFF_HOURS)


def rule_r5(lead: dict, ev: dict, now: datetime, smtp_configured: bool = True) -> RecoveryAlert | None:
    """Follow-up 'Draft Ready' for > 9 business hours since the current draft event."""
    if lead.get("followup_status") != "Draft Ready":
        return None
    drafted, draft_unreadable = _latest_valid(ev.get("followup_drafted_at"),
                                              ev.get("followup_edited_at"))
    later, later_unreadable = _latest_valid(ev.get("followup_approved_at"),
                                            ev.get("followup_email_at"))
    known = (drafted is not None and not draft_unreadable and not later_unreadable
             and (later is None or drafted >= later))
    action = ("Open the lead's Follow-up tab, review the draft, and approve it (or edit and save "
              "it first). Approval does not send anything.")
    evidence = ["Follow-up status is 'Draft Ready': a draft is waiting for owner approval."]
    if not known:
        return _alert(
            lead, rule="R5", priority="Low", evidence=evidence,
            reason="A prepared follow-up is not moving until it is reviewed.",
            next_action=action,
            uncertainties=["Waiting time unknown: no draft record for the current draft could be "
                           "found."],
            fp_parts=(UNKNOWN,), timestamp=None)
    hours = business_hours_between(drafted, now)
    if hours <= R5_DRAFT_WAITING_HOURS:
        return None
    raw = drafted.isoformat(timespec="seconds")
    evidence.append(f"Draft last generated or edited {_fmt_time(drafted)} — {_business_age(hours)} "
                    f"ago (threshold: more than {R5_DRAFT_WAITING_HOURS:.0f}).")
    return _alert(
        lead, rule="R5", priority="Medium", evidence=evidence,
        reason="A prepared follow-up is not moving until it is reviewed.",
        next_action=action, uncertainties=[], fp_parts=(raw,), timestamp=raw,
        age_label=_business_age(hours), overdue_ratio=hours / R5_DRAFT_WAITING_HOURS)


def rule_r6(lead: dict, ev: dict, now: datetime, smtp_configured: bool = True) -> RecoveryAlert | None:
    """Proposal draft exists, follow-up 'Not Generated', > 27 business hours since the proposal."""
    if not lead.get("has_proposal") or lead.get("followup_status") != "Not Generated":
        return None
    proposed, unreadable = _latest_valid(ev.get("proposal_drafted_at"), ev.get("proposal_edited_at"))
    action = ("Open the lead's Follow-up tab and generate a follow-up draft that references the "
              "proposal (owner approval is required before anything is sent).")
    evidence = [R6_TEXT]
    if proposed is None or unreadable:
        return _alert(
            lead, rule="R6", priority="Low", evidence=evidence,
            reason="Proposal work has no recorded next step.", next_action=action,
            uncertainties=["Waiting time unknown: no proposal draft record with a readable time "
                           "exists for this lead."],
            fp_parts=(UNKNOWN,), timestamp=None)
    hours = business_hours_between(proposed, now)
    if hours <= R6_PROPOSAL_HOURS:
        return None
    raw = proposed.isoformat(timespec="seconds")
    evidence.append(f"Proposal last drafted or edited {_fmt_time(proposed)} — {_business_age(hours)} "
                    f"ago (threshold: more than {R6_PROPOSAL_HOURS:.0f}).")
    return _alert(
        lead, rule="R6", priority="Medium", evidence=evidence,
        reason="Proposal work has no recorded next step.", next_action=action, uncertainties=[],
        fp_parts=(raw,), timestamp=raw, age_label=_business_age(hours),
        overdue_ratio=hours / R6_PROPOSAL_HOURS)


def rule_r7(lead: dict, ev: dict, now: datetime, smtp_configured: bool = True) -> RecoveryAlert | None:
    """Active lead with no meaningful recorded activity for > 7 calendar days."""
    if lead.get("status") not in ACTIVE_LEAD_STATUSES:
        return None
    uncertainties = [OUTSIDE_APP]
    last = parse_timestamp(ev.get("last_meaningful_at"))
    if last is not None:
        basis, raw = "last recorded activity", ev.get("last_meaningful_at")
    else:
        last = parse_timestamp(lead.get("created_at"))
        if last is None:
            return None
        basis, raw = "lead capture (no business activity is recorded)", lead.get("created_at")
        if ev.get("event_count"):
            uncertainties.append("Only automated events (such as scoring or notification emails) "
                                 "are recorded for this lead, so age is measured from capture.")
        else:
            uncertainties.append("No activity records exist for this lead, so age is measured "
                                 "from capture.")
    elapsed = now - last
    if elapsed <= R7_INACTIVITY:
        return None
    return _alert(
        lead, rule="R7", priority="Low" if lead.get("lead_score") == "Cold" else "Medium",
        evidence=[f"Pipeline status is {lead.get('status')}.",
                  f"{_calendar_age(elapsed)} since {basis} on {_fmt_time(last)} (threshold: more "
                  "than 7)."],
        reason="Open leads without recent recorded activity tend to stall.",
        next_action=("Open the lead in the Lead inspector, review its history, and decide on the "
                     "next step — a follow-up draft, a status update, or closing it."),
        uncertainties=uncertainties, fp_parts=(raw,), timestamp=raw,
        age_label=_calendar_age(elapsed), overdue_ratio=elapsed / R7_INACTIVITY)


def missing_qualification_fields(lead: dict) -> list[str]:
    """Labels of missing qualification inputs (never the values themselves)."""
    missing = []
    if not lead.get("has_company"):
        missing.append("Company")
    if not lead.get("has_budget"):
        missing.append("Budget")
    if not lead.get("has_timeline"):
        missing.append("Timeline")
    if int(lead.get("brief_word_count") or 0) < 10:
        missing.append("Requirement brief (fewer than 10 words)")
    return missing


def rule_r8(lead: dict, ev: dict, now: datetime, smtp_configured: bool = True) -> RecoveryAlert | None:
    """Missing company, budget or timeline, or a brief under 10 words (informational)."""
    missing = missing_qualification_fields(lead)
    if not missing:
        return None
    return _alert(
        lead, rule="R8", priority="Low",
        evidence=["Missing or too short: " + ", ".join(missing) + "."],
        reason="Incomplete details make the lead harder to qualify and price.",
        next_action=("Open the lead in the Lead inspector and, in your next follow-up, ask for the "
                     "missing details."),
        uncertainties=["Recorded tier and score are unchanged; scoring is not re-run."],
        fp_parts=(",".join(sorted(missing)),), timestamp=None)


LEAD_RULES = (rule_r1, rule_r2, rule_r3, rule_r5, rule_r6, rule_r7, rule_r8)
SUPPRESSES: dict[str, tuple[str, ...]] = {"R2": ("R3", "R5"), "R1": ("R7",)}


# --------------------------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------------------------

def apply_suppression(alerts: list[RecoveryAlert]) -> list[RecoveryAlert]:
    """Drop alerts suppressed by a stronger alert on the same lead (R2 → R3, R5; R1 → R7)."""
    present = {(a.entity_type, a.entity_id, a.rule) for a in alerts}
    return [a for a in alerts
            if not any((a.entity_type, a.entity_id, strong) in present and a.rule in weak
                       for strong, weak in SUPPRESSES.items())]


def sort_key(alert: RecoveryAlert) -> tuple:
    """Priority, then tier, then most overdue (known ages before unknown), then entity id."""
    tier = TIERS.index(alert.lead_tier) if alert.lead_tier in TIERS else len(TIERS)
    known = alert.overdue_ratio is not None
    return (PRIORITIES.index(alert.priority), tier, 0 if known else 1,
            -(alert.overdue_ratio or 0.0), alert.entity_type, alert.entity_id, alert.rule)


def evaluate_recovery(leads: list[dict], events: dict[int, dict], handoffs: list[dict],
                      now: datetime, smtp_configured: bool = True) -> list[RecoveryAlert]:
    """Evaluate R1–R8 for every lead and open handoff at `now` (timezone-aware).

    Returns the alerts after suppression, ordered by `sort_key`.
    """
    if not isinstance(now, datetime) or not is_aware(now):
        raise ValueError("now must be a timezone-aware datetime")
    alerts: list[RecoveryAlert] = []
    tiers = {lead["id"]: lead.get("lead_score") for lead in leads}
    for lead in leads:
        ev = events.get(lead["id"], {})
        for rule in LEAD_RULES:
            alert = rule(lead, ev, now, smtp_configured)
            if alert is not None:
                alerts.append(alert)
    for handoff in handoffs:
        alert = rule_r4(handoff, now, tiers.get(handoff.get("lead_id")))
        if alert is not None:
            alerts.append(alert)
    return sorted(apply_suppression(alerts), key=sort_key)
