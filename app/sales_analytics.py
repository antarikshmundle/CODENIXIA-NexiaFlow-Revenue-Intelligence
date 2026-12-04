"""Sales Pipeline & Analytics — deterministic, read-only metrics from stored lead data only.

What the schema really stores (and therefore what can be measured):
* `leads.status` — one of New, Contacted, Qualified, Closed (`database.LEAD_STATUSES`);
* `leads.source` — "form" or "chat"; `leads.created_at` — ISO-8601 timestamp;
* `leads.lead_score` — the original Hot/Warm/Cold heuristic; the Lead Intelligence band is
  computed on the fly (`app/lead_intelligence.py`);
* handoff requests linked to leads; the latest logged status change per lead (activity log).

What it does NOT store: deal values, payments, invoices, or whether a Closed lead was won or
lost. Revenue and conversion rate are therefore reported as NOT AVAILABLE — they are never
inferred from budget ranges, quotes, lead counts or pipeline status.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.business_hours import parse_timestamp
from app.lead_intelligence import BANDS, LeadIntel

STATUSES: tuple[str, ...] = ("New", "Contacted", "Qualified", "Closed")
OPEN_STATUSES: tuple[str, ...] = ("New", "Contacted", "Qualified")
SOURCES: dict[str, str] = {"form": "Quote / consultation form", "chat": "AI assistant chat"}
HEURISTIC_SCORES: tuple[str, ...] = ("Hot", "Warm", "Cold")
REVENUE_UNAVAILABLE = (
    "Revenue tracking not available yet. Leads store a stated budget range, not a confirmed deal "
    "value or payment, so no revenue is shown or estimated.")
CONVERSION_UNAVAILABLE = (
    "Conversion rate not available. The “Closed” status does not record whether a deal was won "
    "or lost, so no conversion rate is calculated.")
SCHEMA_PROPOSAL = (
    "Smallest safe change to enable both: three optional, additive lead columns — "
    "deal_outcome (Won / Lost), deal_value_inr (confirmed amount) and closed_at — added "
    "through the existing repeatable column migrations, recorded only when an admin closes a "
    "lead. Existing leads would stay unknown (never back-filled). Not implemented in this phase.")


def created_date(lead: dict) -> date | None:
    """The lead's creation date (UTC), or None when the timestamp is missing or invalid."""
    moment = parse_timestamp(lead.get("created_at")) if isinstance(lead, dict) else None
    return moment.date() if moment else None


def filter_leads(leads: list[dict], start: date | None = None, end: date | None = None,
                 statuses=None, sources=None, include_undated: bool = True) -> list[dict]:
    """Filter by creation date range (inclusive), status and source. Leads without a valid
    timestamp are kept only when `include_undated` is True."""
    out = []
    for lead in leads or []:
        if not isinstance(lead, dict):
            continue
        if statuses and lead.get("status") not in statuses:
            continue
        if sources and lead.get("source") not in sources:
            continue
        day = created_date(lead)
        if day is None:
            if not include_undated:
                continue
        elif (start and day < start) or (end and day > end):
            continue
        out.append(lead)
    return out


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


@dataclass(frozen=True)
class Analytics:
    total: int
    by_status: dict[str, int]
    by_source: dict[str, int]
    by_band: dict[str, int]
    by_heuristic: dict[str, int]
    open: int
    closed: int
    specialist_requests: int            # handoff requests linked to these leads
    specialist_pending: int
    status_changes_logged: int          # leads with at least one logged status change
    weekly: dict[date, int] = field(default_factory=dict)   # week start (Mon) -> new leads
    undated: int = 0
    revenue: None = None                # never available from this schema
    conversion_rate: None = None        # never available from this schema
    revenue_note: str = REVENUE_UNAVAILABLE
    conversion_note: str = CONVERSION_UNAVAILABLE


def compute(leads: list[dict], handoffs: list[dict] | None = None,
            intel: dict[int, LeadIntel] | None = None, events: dict | None = None) -> Analytics:
    """Deterministic metrics for the given (already filtered) leads. Never raises on odd data."""
    leads = [lead for lead in leads or [] if isinstance(lead, dict)]
    ids = {lead.get("id") for lead in leads}
    status = Counter(lead.get("status") if lead.get("status") in STATUSES else "Other" for lead in leads)
    source = Counter(lead.get("source") if lead.get("source") in SOURCES else "other" for lead in leads)
    heuristic = Counter(lead.get("lead_score") if lead.get("lead_score") in HEURISTIC_SCORES else "Unscored"
                        for lead in leads)
    bands = Counter((intel or {})[lead.get("id")].band for lead in leads if lead.get("id") in (intel or {}))
    linked = [h for h in handoffs or [] if isinstance(h, dict) and h.get("lead_id") in ids]
    days = [created_date(lead) for lead in leads]
    weekly = Counter(_week_start(d) for d in days if d is not None)
    changed = sum(1 for lead in leads
                  if ((events or {}).get(lead.get("id")) or {}).get("status_changed_at"))
    return Analytics(
        total=len(leads),
        by_status={s: status.get(s, 0) for s in (*STATUSES, *(["Other"] if status.get("Other") else []))},
        by_source={s: source.get(s, 0) for s in (*SOURCES, *(["other"] if source.get("other") else []))},
        by_band={b: bands.get(b, 0) for b in BANDS},
        by_heuristic={h: heuristic.get(h, 0) for h in (*HEURISTIC_SCORES,
                                                      *(["Unscored"] if heuristic.get("Unscored") else []))},
        open=sum(status.get(s, 0) for s in OPEN_STATUSES),
        closed=status.get("Closed", 0),
        specialist_requests=len(linked),
        specialist_pending=sum(1 for h in linked if h.get("status") == "Pending"),
        status_changes_logged=changed,
        weekly=dict(sorted(weekly.items())),
        undated=sum(1 for d in days if d is None),
    )


def share(part: int, whole: int) -> int:
    """Whole-number percentage of a stored count (0 when there is nothing to divide)."""
    return round(100 * part / whole) if whole else 0
