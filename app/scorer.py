"""Explainable lead qualification heuristic (scoring v2) — the single source of truth.

`LeadScorer` ranks inbound leads with a transparent, deterministic **100-point rubric** and
returns an itemised `ScoreBreakdown`. Every point is traceable to one documented rule, and the
same inputs always produce the same score.

Important: this is a **rule-based prioritisation heuristic** for internal sales triage. It is
NOT a machine-learned model, NOT an AI confidence score and NOT a probability of conversion.

Rubric (max 100), grounded in the service catalog (`app/catalog.py`, mirrored from the KB):

    Budget fit (35)       budget band vs the chosen service's published prices
                            35 band covers even the highest published tier
                            25 band covers the starting price
                            15 band partly covers it (only its upper end reaches the price)
                             5 band is below the starting price
                            custom-quoted service: 35/20/10/5 by band size
                             0 budget not provided
    Timeline urgency (25)   Immediate 25 · Within 1 month 20 · 1–3 months 12 · exploring 3 ·
                            not provided 0
    Service fit (15)        15 catalog service and the timeline allows its documented delivery
                             8 catalog service but the timeline is shorter than documented
                               delivery, or a custom (Enterprise) request needing scoping
                             0 service not specified / unknown
    Requirement clarity (15) ≥20 words 15 · 10–19 10 · 5–9 5 · <5 0
    Business context (10)   company/organisation provided 10, else 0

Tiers: Hot ≥ 70, Warm 40–69, Cold < 40 — with three Hot gates. A lead is capped at Warm if
its budget is below the service's starting price, its brief has fewer than 10 words, or its
timeline is not within one month (Hot means "act now").
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.catalog import (  # re-exported for backward compatibility
    BUDGET_BOUNDS,
    BUDGET_OPTIONS,
    ENTERPRISE_SERVICE,
    SERVICE_OPTIONS,
    SERVICES,
    TIMELINE_MAX_DAYS,
    TIMELINE_OPTIONS,
)

SCORING_VERSION = "v2"

MAX_BUDGET_POINTS = 35
MAX_TIMELINE_POINTS = 25
MAX_SERVICE_FIT_POINTS = 15
MAX_CLARITY_POINTS = 15
MAX_COMPANY_POINTS = 10
MAX_TOTAL_POINTS = (MAX_BUDGET_POINTS + MAX_TIMELINE_POINTS + MAX_SERVICE_FIT_POINTS
                    + MAX_CLARITY_POINTS + MAX_COMPANY_POINTS)

TIMELINE_POINTS: dict[str, int] = {
    "Immediate (< 2 weeks)": 25,
    "Within 1 month": 20,
    "1 – 3 months": 12,
    "Just exploring / No fixed timeline": 3,
}
# Budget points for custom-quoted services (no published price to compare with).
CUSTOM_SERVICE_BUDGET_POINTS: dict[str, int] = {
    "Above ₹1,00,000": 35,
    "₹50,000 – ₹1,00,000": 20,
    "₹25,000 – ₹50,000": 10,
    "Under ₹25,000": 5,
}
# (minimum word count, points, label) — checked from the top down.
CLARITY_BANDS: tuple[tuple[int, int, str], ...] = (
    (20, 15, "detailed brief"),
    (10, 10, "moderate detail"),
    (5, 5, "brief"),
    (0, 0, "minimal detail"),
)
MIN_COMPANY_CHARS = 2
HOT_THRESHOLD = 70
WARM_THRESHOLD = 40
HOT_GATE_MIN_CLARITY = 10
HOT_GATE_TIMELINES: frozenset[str] = frozenset({"Immediate (< 2 weeks)", "Within 1 month"})

LeadTier = Literal["Hot", "Warm", "Cold"]


class ScoreBreakdown(BaseModel):
    """Itemised result of the 100-point qualification heuristic.

    Attributes:
        total_score: Sum of all component points (0-100). A triage score, not a probability.
        lead_score: Tier after applying thresholds and Hot gates.
        budget_points, timeline_points, service_fit_points, clarity_points, company_points:
            Points per signal.
        factors: One human-readable line per signal explaining the points awarded.
        gates: Explanations of any Hot gate that capped the tier (empty if none applied).
        summary_reason: Single-line explanation stored in `leads.qualification_reason`.
        scoring_version: Rubric version, stored with the lead for auditability.
    """

    total_score: int = Field(ge=0, le=MAX_TOTAL_POINTS)
    lead_score: LeadTier
    budget_points: int = Field(ge=0, le=MAX_BUDGET_POINTS)
    timeline_points: int = Field(ge=0, le=MAX_TIMELINE_POINTS)
    service_fit_points: int = Field(ge=0, le=MAX_SERVICE_FIT_POINTS)
    clarity_points: int = Field(ge=0, le=MAX_CLARITY_POINTS)
    company_points: int = Field(ge=0, le=MAX_COMPANY_POINTS)
    factors: list[str]
    gates: list[str] = []
    summary_reason: str
    scoring_version: str = SCORING_VERSION

    @property
    def components(self) -> list[tuple[str, int, int]]:
        """(label, points, maximum) for each signal, in display order."""
        return [
            ("Budget fit", self.budget_points, MAX_BUDGET_POINTS),
            ("Timeline urgency", self.timeline_points, MAX_TIMELINE_POINTS),
            ("Service fit", self.service_fit_points, MAX_SERVICE_FIT_POINTS),
            ("Requirement clarity", self.clarity_points, MAX_CLARITY_POINTS),
            ("Business context", self.company_points, MAX_COMPANY_POINTS),
        ]


def tier_for_score(total_score: int) -> LeadTier:
    """Map a 0-100 heuristic score to its tier before Hot gates are applied."""
    if total_score >= HOT_THRESHOLD:
        return "Hot"
    if total_score >= WARM_THRESHOLD:
        return "Warm"
    return "Cold"


def _rupees(amount: int) -> str:
    """Format an amount in the Indian style used by the knowledge base (₹1,00,000)."""
    digits = str(amount)
    if len(digits) <= 3:
        return f"₹{digits}"
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail])


class LeadScorer:
    """Deterministic, explainable 100-point lead qualification heuristic (see module doc)."""

    def score_lead(
        self,
        name: str,
        company: str,
        service_interest: str,
        budget_range: str,
        timeline: str,
        requirement_details: str,
    ) -> ScoreBreakdown:
        """Score a lead. Unknown or missing values earn 0 points for that signal (never guessed).

        Args:
            name: Lead's name (not scored; kept for a consistent signature).
            company: Company or organisation (business context signal).
            service_interest: One of `SERVICE_OPTIONS`, or "" if not specified.
            budget_range: One of `BUDGET_OPTIONS`, or "" if not specified.
            timeline: One of `TIMELINE_OPTIONS`, or "" if not specified.
            requirement_details: Free-text brief, scored by word count.

        Returns:
            A `ScoreBreakdown` whose component points always sum to `total_score`.
        """
        company = company or ""
        service = SERVICES.get(service_interest or "")
        is_custom = service_interest == ENTERPRISE_SERVICE

        budget_points, budget_note = self._budget(service, is_custom, budget_range or "")
        timeline_points = TIMELINE_POINTS.get(timeline or "", 0)
        timeline_note = timeline if timeline in TIMELINE_POINTS else "not provided"
        fit_points, fit_note = self._service_fit(service, is_custom, timeline or "")

        word_count = len((requirement_details or "").split())
        clarity_points, clarity_label = next(
            (pts, label) for min_words, pts, label in CLARITY_BANDS if word_count >= min_words
        )
        has_company = len(company.strip()) >= MIN_COMPANY_CHARS
        company_points = MAX_COMPANY_POINTS if has_company else 0
        company_note = "company provided" if has_company else "not provided"

        total = budget_points + timeline_points + fit_points + clarity_points + company_points
        tier = tier_for_score(total)

        gates: list[str] = []
        if tier == "Hot":
            if budget_note.startswith("below"):
                gates.append("Capped at Warm: budget is below the service's starting price.")
            if clarity_points < HOT_GATE_MIN_CLARITY:
                gates.append("Capped at Warm: requirement brief has fewer than 10 words.")
            if timeline not in HOT_GATE_TIMELINES:
                gates.append("Capped at Warm: timeline is not within one month.")
            if gates:
                tier = "Warm"

        words = f"{word_count} word{'s' if word_count != 1 else ''}"
        factors = [
            f"Budget fit: +{budget_points}/{MAX_BUDGET_POINTS} — {budget_note}",
            f"Timeline urgency: +{timeline_points}/{MAX_TIMELINE_POINTS} — {timeline_note}",
            f"Service fit: +{fit_points}/{MAX_SERVICE_FIT_POINTS} — {fit_note}",
            f"Requirement clarity: +{clarity_points}/{MAX_CLARITY_POINTS} — {clarity_label} ({words})",
            f"Business context: +{company_points}/{MAX_COMPANY_POINTS} — {company_note}",
        ]
        summary = (
            f"Score {total}/{MAX_TOTAL_POINTS} ({tier}) — Budget +{budget_points}, "
            f"Timeline +{timeline_points}, Service fit +{fit_points}, "
            f"Clarity +{clarity_points}, Context +{company_points}."
            + (" " + " ".join(gates) if gates else "")
        )
        return ScoreBreakdown(
            total_score=total, lead_score=tier, budget_points=budget_points,
            timeline_points=timeline_points, service_fit_points=fit_points,
            clarity_points=clarity_points, company_points=company_points,
            factors=factors, gates=gates, summary_reason=summary,
        )

    @staticmethod
    def _budget(service, is_custom: bool, budget_range: str) -> tuple[int, str]:
        """Budget points and explanation for the chosen service."""
        if budget_range not in BUDGET_BOUNDS:
            return 0, "budget not provided"
        if is_custom or service is None or service.starting_price_inr is None:
            points = CUSTOM_SERVICE_BUDGET_POINTS[budget_range]
            label = "custom-quoted service" if is_custom else "service not specified"
            return points, f"{budget_range} ({label}; scored by budget size)"
        low, high = BUDGET_BOUNDS[budget_range]
        price = service.starting_price_inr
        top = max(t.price_inr for t in service.tiers if t.price_inr is not None)
        if low >= top:
            return 35, f"{budget_range} covers the highest published tier ({_rupees(top)})"
        if low >= price:
            return 25, f"{budget_range} covers the starting price ({_rupees(price)})"
        if high is None or high >= price:
            return 15, f"{budget_range} partly covers the starting price ({_rupees(price)})"
        return 5, f"below the starting price ({_rupees(price)}; budget {budget_range})"

    @staticmethod
    def _service_fit(service, is_custom: bool, timeline: str) -> tuple[int, str]:
        """Service-fit points: is this a known service, and is the timeline realistic for it?"""
        if is_custom:
            return 8, "custom Enterprise request — needs scoping by a specialist"
        if service is None:
            return 0, "service not specified"
        fastest = service.fastest_delivery_days
        deadline = TIMELINE_MAX_DAYS.get(timeline)
        if fastest is not None and deadline is not None and deadline < fastest:
            return 8, (f"{service.name}: requested timeline is shorter than the documented "
                       f"delivery time — needs confirmation")
        return 15, f"{service.name} is a published service and the timeline is feasible"


__all__ = [
    "BUDGET_OPTIONS", "SERVICE_OPTIONS", "TIMELINE_OPTIONS", "LeadScorer", "ScoreBreakdown",
    "tier_for_score", "SCORING_VERSION", "HOT_THRESHOLD", "WARM_THRESHOLD", "MAX_TOTAL_POINTS",
]
