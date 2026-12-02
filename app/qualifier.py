"""Backward-compatible qualification interface (deprecated).

Earlier versions scored leads here with Gemini plus a separate rule-based fallback, which
disagreed with `app.scorer` on many inputs. To guarantee ONE source of truth, this module now
delegates entirely to `app.scorer.LeadScorer`; it keeps the `LeadQualification` model and the
`LeadQualifier.qualify_lead()` signature so existing imports keep working.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.scorer import BUDGET_OPTIONS, SERVICE_OPTIONS, TIMELINE_OPTIONS, LeadScorer  # noqa: F401


class LeadQualification(BaseModel):
    """Tier plus a one-line explanation, as stored in `leads.qualification_reason`."""

    lead_score: Literal["Hot", "Warm", "Cold"] = Field(description="Hot / Warm / Cold tier.")
    qualification_reason: str = Field(description="Explanation of the heuristic score.")


class LeadQualifier:
    """Deprecated wrapper: returns exactly what `LeadScorer` returns, in the old shape."""

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        """Arguments are accepted for compatibility and ignored (no AI scoring)."""
        self.last_used_ai = False

    def qualify_lead(
        self,
        name: str,
        company: str,
        service_interest: str,
        budget_range: str,
        timeline: str,
        requirement_details: str,
    ) -> LeadQualification:
        """Score a lead with the single source-of-truth heuristic in `app.scorer`."""
        breakdown = LeadScorer().score_lead(
            name, company, service_interest, budget_range, timeline, requirement_details
        )
        return LeadQualification(
            lead_score=breakdown.lead_score, qualification_reason=breakdown.summary_reason
        )
