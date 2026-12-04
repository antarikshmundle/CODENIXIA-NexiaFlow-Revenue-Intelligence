"""Lead Intelligence Engine — deterministic, explainable lead scoring and prioritisation.

Pure and read-only: works on lead dictionaries already loaded by the admin dashboard
(`database.get_lead_analysis_rows()` summary rows or full lead records), linked handoff requests and the per-lead activity summary from
`database.get_recovery_inputs()["events"]`. It never writes to the database, never changes a
status and never triggers a follow-up — every action it suggests is advisory.

Only fields that exist in the lead schema are used. Each factor is labelled:
* "positive" — evidence that raises the score;
* "negative" — evidence that lowers it (e.g. a budget below the lowest published price);
* "unknown"  — the information was not provided. Unknown scores 0 but is listed as missing
  information to collect; it is never treated as a negative signal.

This is separate from the original 100-point heuristic stored on each lead (`score_total`,
Hot/Warm/Cold), which is left untouched. Gemini never sets or changes this score.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.catalog import (BUDGET_BOUNDS, BUDGET_OPTIONS, ENTERPRISE_SERVICE, SERVICE_OPTIONS,
                         SERVICES, TIMELINE_OPTIONS)
from app.conversation import parse_context

BAND_HIGH, BAND_MEDIUM = 70, 45
BANDS: tuple[str, ...] = ("High", "Medium", "Low")
CLOSED_STATUS = "Closed"
ACTIONS: dict[str, str] = {
    "High": "Review first: confirm scope and agree a next step with the lead.",
    "Medium": "Gather the missing information before investing more time.",
    "Low": "Nurture or review later: limited urgency or information so far.",
    "Closed": "No action suggested — the lead is closed.",
}
URGENCY_POINTS: dict[str, int] = {
    "Immediate (< 2 weeks)": 15, "Within 1 month": 12, "1 – 3 months": 8,
    "Just exploring / No fixed timeline": 3,
}
MIN_DETAIL_CHARS = 60
SCORE_EXPLANATION = (
    "The Lead Intelligence Score (0–100) is calculated by fixed rules from the lead's own record: "
    "service fit 15, clarity of the stated need 20, budget fit 20, urgency 15, engagement "
    "signals 15 and completeness 15. Unknown information scores 0 and is listed as missing — it "
    "is not counted as a negative signal. It does not predict whether the lead will buy."
)


@dataclass(frozen=True)
class Factor:
    name: str
    points: int
    max_points: int
    kind: str          # "positive" | "negative" | "unknown"
    evidence: str


@dataclass(frozen=True)
class LeadIntel:
    lead_id: int
    reference: str
    score: int
    band: str
    factors: tuple[Factor, ...]
    missing: tuple[str, ...]
    action: str
    handoff_status: str            # "" when no handoff is linked
    closed: bool = False
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def group(self) -> str:
        return CLOSED_STATUS if self.closed else self.band


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


# Accessors that accept a full lead record OR a summary row from
# `database.get_lead_analysis_rows()` (which carries derived facts instead of personal text).
def _detail_chars(lead: dict) -> int:
    if "detail_chars" in lead:
        return lead["detail_chars"] if isinstance(lead["detail_chars"], int) else 0
    return len(_text(lead.get("requirement_details"))) + len(_text(lead.get("conversation_summary")))


def _has(lead: dict, field_: str) -> bool:
    flag = f"has_{field_}"
    return bool(lead[flag]) if flag in lead else bool(_text(lead.get(field_)))


def _user_turns(lead: dict) -> int:
    if "user_turns" in lead:
        return lead["user_turns"] if isinstance(lead["user_turns"], int) else 0
    transcript = parse_context(lead.get("conversation_context")).get("transcript") or []
    return sum(1 for m in transcript if isinstance(m, dict) and m.get("role") == "user")


def _min_price(service: str) -> int | None:
    svc = SERVICES.get(service)
    return svc.starting_price_inr if svc is not None else None


def _service(lead: dict) -> Factor:
    service = _text(lead.get("service_interest"))
    if service in SERVICE_OPTIONS:
        return Factor("Service fit", 15, 15, "positive", f"Interested in {service}.")
    return Factor("Service fit", 0, 15, "unknown", "Service of interest not recorded.")


def _need(lead: dict) -> Factor:
    chars = _detail_chars(lead)
    if chars == 0:
        return Factor("Clarity of need", 0, 20, "unknown", "No requirements described.")
    if chars >= 150:
        return Factor("Clarity of need", 20, 20, "positive", "Requirements described in detail.")
    if chars >= MIN_DETAIL_CHARS:
        return Factor("Clarity of need", 14, 20, "positive", "Requirements described briefly.")
    return Factor("Clarity of need", 7, 20, "negative", "Requirements are very brief.")


def _budget(lead: dict) -> Factor:
    budget = _text(lead.get("budget_range"))
    if budget not in BUDGET_OPTIONS:
        return Factor("Budget fit", 0, 20, "unknown", "Budget not provided.")
    service = _text(lead.get("service_interest"))
    low, high = BUDGET_BOUNDS[budget]
    minimum = _min_price(service)
    if service == ENTERPRISE_SERVICE or minimum is None:
        return Factor("Budget fit", 15, 20, "positive",
                      f"Budget {budget} stated; custom scope must be quoted by a specialist.")
    if high is None or high >= minimum:
        return Factor("Budget fit", 20, 20, "positive",
                      f"Budget {budget} covers the lowest published price for this service.")
    return Factor("Budget fit", 5, 20, "negative",
                  f"Budget {budget} is below the lowest published price for this service.")


def _urgency(lead: dict) -> Factor:
    timeline = _text(lead.get("timeline"))
    if timeline not in TIMELINE_OPTIONS:
        return Factor("Urgency", 0, 15, "unknown", "Timeline not provided.")
    points = URGENCY_POINTS[timeline]
    kind = "negative" if points <= 3 else "positive"
    return Factor("Urgency", points, 15, kind, f"Timeline: {timeline}.")


def _engagement(lead: dict, handoff: dict | None, events: dict | None) -> Factor:
    points, notes = 0, []
    if _text(lead.get("source")) == "chat":
        points += 5
        notes.append("came from the AI assistant chat")
    user_turns = _user_turns(lead)
    if user_turns >= 3:
        points += 4
        notes.append(f"{user_turns} customer messages in the conversation")
    if handoff:
        points += 6
        notes.append("asked to speak to a specialist")
    if not notes:
        return Factor("Engagement signals", 0, 15, "unknown",
                      "No chat, conversation or specialist request recorded (submitted via form).")
    return Factor("Engagement signals", min(points, 15), 15, "positive", "Lead " + "; ".join(notes) + ".")


def _completeness(lead: dict) -> tuple[Factor, list[str]]:
    missing, points = [], 0
    if _has(lead, "company"):
        points += 5
    else:
        missing.append("Company name")
    if _has(lead, "phone"):
        points += 5
    else:
        missing.append("Phone number")
    budget_ok = _text(lead.get("budget_range")) in BUDGET_OPTIONS
    timeline_ok = _text(lead.get("timeline")) in TIMELINE_OPTIONS
    if budget_ok and timeline_ok:
        points += 5
    if not budget_ok:
        missing.append("Budget range")
    if not timeline_ok:
        missing.append("Timeline")
    if _detail_chars(lead) < MIN_DETAIL_CHARS:
        missing.append("More detail about requirements")
    if _text(lead.get("service_interest")) not in SERVICE_OPTIONS:
        missing.append("Service of interest")
    kind = "positive" if points == 15 else "unknown"
    note = "Contact and qualification details complete." if points == 15 else \
        f"{len(missing)} item(s) still to collect."
    return Factor("Completeness", points, 15, kind, note), missing


def score_lead(lead: dict, handoff: dict | None = None, events: dict | None = None) -> LeadIntel:
    """Deterministic, explainable score for one lead. Never raises on missing/odd fields."""
    lead = lead if isinstance(lead, dict) else {}
    complete, missing = _completeness(lead)
    factors = (_service(lead), _need(lead), _budget(lead), _urgency(lead),
               _engagement(lead, handoff, events), complete)
    score = max(0, min(100, sum(f.points for f in factors)))
    band = "High" if score >= BAND_HIGH else "Medium" if score >= BAND_MEDIUM else "Low"
    closed = _text(lead.get("status")) == CLOSED_STATUS
    handoff_status = _text((handoff or {}).get("status"))
    if closed:
        action = ACTIONS["Closed"]
    elif handoff_status == "Pending":
        action = "Respond to the pending specialist request first."
    elif band == "Medium" and missing:
        action = "Gather missing information: " + ", ".join(missing[:3]) + "."
    else:
        action = ACTIONS[band]
    reasons = tuple(f.evidence for f in sorted(factors, key=lambda f: (-f.points, f.name))
                    if f.kind == "positive")[:2] + tuple(f.evidence for f in factors if f.kind == "negative")
    lead_id = lead.get("id") if isinstance(lead.get("id"), int) else 0
    return LeadIntel(lead_id, _text(lead.get("reference_code")) or f"#{lead_id}", score, band,
                     factors, tuple(missing), action, handoff_status, closed, reasons)


def latest_handoffs(handoffs: list[dict]) -> dict[int, dict]:
    """Most recent handoff per linked lead id (handoffs without a lead are ignored)."""
    out: dict[int, dict] = {}
    for h in handoffs or []:
        lead_id = h.get("lead_id") if isinstance(h, dict) else None
        if isinstance(lead_id, int) and (lead_id not in out or (h.get("id") or 0) > (out[lead_id].get("id") or 0)):
            out[lead_id] = h
    return out


def score_leads(leads: list[dict], handoffs: list[dict] | None = None,
                events: dict | None = None) -> list[LeadIntel]:
    """Score every lead; sorted by group (High, Medium, Low, Closed) then score, newest first."""
    linked = latest_handoffs(handoffs or [])
    scored = [score_lead(lead, linked.get(lead.get("id")), (events or {}).get(lead.get("id")))
              for lead in leads or [] if isinstance(lead, dict)]
    order = {"High": 0, "Medium": 1, "Low": 2, CLOSED_STATUS: 3}
    return sorted(scored, key=lambda x: (order[x.group], -x.score, -x.lead_id))


def filter_leads(intel: list[LeadIntel], leads_by_id: dict[int, dict], bands=None, statuses=None,
                 sources=None, handoff_only: bool = False) -> list[LeadIntel]:
    """Filter by qualification band, lead status, source (intent channel) and specialist request."""
    out = []
    for x in intel:
        lead = leads_by_id.get(x.lead_id, {})
        if bands and x.band not in bands:
            continue
        if statuses and lead.get("status") not in statuses:
            continue
        if sources and lead.get("source") not in sources:
            continue
        if handoff_only and not x.handoff_status:
            continue
        out.append(x)
    return out
