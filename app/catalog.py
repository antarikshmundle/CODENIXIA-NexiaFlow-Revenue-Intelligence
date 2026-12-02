"""Structured service catalog and quote-form options.

This is the machine-readable view of the services, starting prices and standard delivery
times described in `knowledge_base/company_info.md` (the authoritative business source).
Scoring, proposal templates and the quote form all read from here, so they can never drift
apart. `tests/test_scoring.py` checks that every price and delivery time below appears
verbatim in the knowledge base.
"""

from __future__ import annotations

from dataclasses import dataclass

NOT_SPECIFIED = "Not specified"
SELECT_SERVICE = "— Select a service —"


@dataclass(frozen=True)
class ServiceTier:
    """One published tier of a service."""

    name: str
    price_inr: int | None          # None = custom quote (not published)
    price_label: str               # exact wording from the knowledge base
    delivery_days_max: int | None  # longest standard delivery time; None = quoted per project
    delivery_label: str
    includes: str


@dataclass(frozen=True)
class Service:
    """A service offered by NexiaFlow Solutions."""

    name: str
    tiers: tuple[ServiceTier, ...]

    @property
    def starting_price_inr(self) -> int | None:
        """Lowest published price, or None if the service is custom-quoted only."""
        prices = [t.price_inr for t in self.tiers if t.price_inr is not None]
        return min(prices) if prices else None

    @property
    def fastest_delivery_days(self) -> int | None:
        """Shortest documented standard delivery time in days, or None if not published."""
        days = [t.delivery_days_max for t in self.tiers if t.delivery_days_max is not None]
        return min(days) if days else None


SERVICES: dict[str, Service] = {
    "AI Customer Support Chatbots": Service("AI Customer Support Chatbots", (
        ServiceTier("Starter", 25_000, "₹25,000 / $300 one-time setup", 7, "7 days",
                    "AI chatbot trained on your FAQs and business documents, website embed"),
        ServiceTier("Growth", 60_000, "₹60,000 / $750 setup", 14, "14 days",
                    "Everything in Starter plus CRM sync"),
        ServiceTier("Enterprise", None, "Custom pricing & SLA", None,
                    "Quoted per project (human specialist required)",
                    "Tailored scope, integrations, and service-level agreement"),
    )),
    "Workflow & CRM Automation": Service("Workflow & CRM Automation", (
        ServiceTier("Starter", 20_000, "₹20,000 / $250", 5, "5 days",
                    "Up to 3 automated workflows"),
        ServiceTier("Growth", 50_000, "₹50,000 / $600", 12, "12 days",
                    "Up to 10 automated workflows plus webhook integrations"),
    )),
    "Custom LLM & Document Intelligence": Service("Custom LLM & Document Intelligence", (
        ServiceTier("Standard", 75_000, "Starting at ₹75,000 / $900", 21, "2–3 weeks",
                    "Internal SOP Q&A assistant and structured data extraction from documents"),
    )),
}
# Offered on the form for requests that need human scoping; it has no published price.
ENTERPRISE_SERVICE = "Enterprise Custom Solution"

SERVICE_OPTIONS: tuple[str, ...] = (*SERVICES.keys(), ENTERPRISE_SERVICE)
BUDGET_OPTIONS: tuple[str, ...] = (
    "Under ₹25,000",
    "₹25,000 – ₹50,000",
    "₹50,000 – ₹1,00,000",
    "Above ₹1,00,000",
)
TIMELINE_OPTIONS: tuple[str, ...] = (
    "Immediate (< 2 weeks)",
    "Within 1 month",
    "1 – 3 months",
    "Just exploring / No fixed timeline",
)

# Budget band -> (lowest, highest) rupees. None = open-ended.
BUDGET_BOUNDS: dict[str, tuple[int, int | None]] = {
    "Under ₹25,000": (0, 24_999),
    "₹25,000 – ₹50,000": (25_000, 50_000),
    "₹50,000 – ₹1,00,000": (50_000, 100_000),
    "Above ₹1,00,000": (100_001, None),
}
# Timeline option -> latest acceptable delivery in days. None = no deadline.
TIMELINE_MAX_DAYS: dict[str, int | None] = {
    "Immediate (< 2 weeks)": 14,
    "Within 1 month": 30,
    "1 – 3 months": 90,
    "Just exploring / No fixed timeline": None,
}

# Form choices including the "not chosen" sentinels shown first in each selectbox.
SERVICE_CHOICES: tuple[str, ...] = (SELECT_SERVICE, *SERVICE_OPTIONS)
BUDGET_CHOICES: tuple[str, ...] = (NOT_SPECIFIED, *BUDGET_OPTIONS)
TIMELINE_CHOICES: tuple[str, ...] = (NOT_SPECIFIED, *TIMELINE_OPTIONS)
