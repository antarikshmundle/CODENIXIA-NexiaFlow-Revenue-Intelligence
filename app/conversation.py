"""Conversation state for the multi-turn sales assistant (pure logic, no Streamlit, no API).

Responsibilities:
    * `LeadDetails` — the customer details known so far in a chat session.
    * `normalise_extracted()` — turn the model's raw extraction into validated values and drop
      anything that was not actually stated by the customer (anti-fabrication).
    * `merge_details()` — combine turns: new valid values win, omitted values are kept.
    * `missing_fields()` — what is still unknown, in priority order, for follow-up questions.
    * `build_context_json()` / `parse_context()` — the transcript + details stored with a lead
      or handoff (`conversation_context` columns), capped in size.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel

from app.catalog import BUDGET_OPTIONS, SERVICE_OPTIONS, TIMELINE_OPTIONS
from app.validation import MAX_COMPANY, MAX_NAME, MAX_REQUIREMENTS, PHONE_PATTERN, is_valid_email

MAX_CONTEXT_MESSAGES = 40
MAX_CONTEXT_CHARS = 12_000
MAX_SUMMARY_CHARS = 600

FIELD_LABELS: dict[str, str] = {
    "service_interest": "service",
    "requirements": "project requirements",
    "budget_range": "budget",
    "timeline": "timeline",
    "company": "company",
    "name": "name",
    "email": "email",
}
# Order in which missing details are worth asking about (most useful first).
FOLLOW_UP_PRIORITY: tuple[str, ...] = (
    "service_interest", "requirements", "budget_range", "timeline", "company",
)


class ExtractedDetails(BaseModel):
    """Raw details as returned by the model (every field nullable, no defaults)."""

    name: str | None
    email: str | None
    company: str | None
    phone: str | None
    service_interest: str | None
    budget_range: str | None
    timeline: str | None
    requirements: str | None


class LeadDetails(BaseModel):
    """Validated customer details known in a session. "" means unknown (never guessed)."""

    name: str = ""
    email: str = ""
    company: str = ""
    phone: str = ""
    service_interest: str = ""
    budget_range: str = ""
    timeline: str = ""
    requirements: str = ""

    def known(self) -> dict[str, str]:
        """Only the fields that have a value."""
        return {k: v for k, v in self.model_dump().items() if v}


def empty_extraction() -> ExtractedDetails:
    """An extraction with every field null."""
    return ExtractedDetails(name=None, email=None, company=None, phone=None,
                            service_interest=None, budget_range=None, timeline=None,
                            requirements=None)


def _match_option(value: str | None, options: tuple[str, ...]) -> str:
    """Return the option that `value` names (exact or case/space-insensitive), else ""."""
    if not value:
        return ""
    key = re.sub(r"\s+", " ", value).strip().casefold()
    for option in options:
        if key == option.casefold():
            return option
    return ""


def _stated_by_customer(value: str, customer_text: str) -> bool:
    """True if `value` literally appears in what the customer typed (case-insensitive)."""
    normalised = " ".join(value.split()).casefold()
    return bool(normalised) and normalised in " ".join(customer_text.split()).casefold()


def normalise_extracted(raw: ExtractedDetails, customer_text: str) -> LeadDetails:
    """Validate a raw model extraction against the customer's own words.

    * Categorical fields must exactly name an allowed option, otherwise they stay unknown.
    * Name, email, company and phone are kept only if they literally occur in the customer's
      messages, so a model cannot invent contact details.
    * Requirements are a free-text summary, length-capped.
    """
    details = LeadDetails(
        service_interest=_match_option(raw.service_interest, SERVICE_OPTIONS),
        budget_range=_match_option(raw.budget_range, BUDGET_OPTIONS),
        timeline=_match_option(raw.timeline, TIMELINE_OPTIONS),
        requirements=(raw.requirements or "").strip()[:MAX_REQUIREMENTS],
    )
    name = (raw.name or "").strip()
    if name and len(name) <= MAX_NAME and _stated_by_customer(name, customer_text):
        details.name = name
    email = (raw.email or "").strip()
    if email and is_valid_email(email) and _stated_by_customer(email, customer_text):
        details.email = email
    company = (raw.company or "").strip()
    if company and len(company) <= MAX_COMPANY and _stated_by_customer(company, customer_text):
        details.company = company
    phone = (raw.phone or "").strip()
    if phone and PHONE_PATTERN.match(phone) and _stated_by_customer(phone, customer_text):
        details.phone = phone
    return details


def merge_details(known: LeadDetails, new: LeadDetails) -> LeadDetails:
    """Merge a turn's details into what is already known.

    New non-empty values replace old ones (corrections); empty values never erase knowledge.
    """
    merged = known.model_dump()
    for field, value in new.model_dump().items():
        if value:
            merged[field] = value
    return LeadDetails(**merged)


def missing_fields(details: LeadDetails) -> list[str]:
    """Unknown details worth asking about, most useful first."""
    return [f for f in FOLLOW_UP_PRIORITY if not getattr(details, f)]


def fallback_summary(details: LeadDetails) -> str:
    """Deterministic one-line summary of known details (used when no model summary exists)."""
    parts = [f"{FIELD_LABELS.get(k, k).capitalize()}: {v}" for k, v in details.known().items()
             if k not in ("email", "phone")]
    return ("; ".join(parts) or "No customer details captured yet.")[:MAX_SUMMARY_CHARS]


def build_context_json(messages: list[dict[str, str]], details: LeadDetails, summary: str,
                       origin: str) -> str:
    """Serialise the conversation for storage with a lead or handoff (size-capped JSON).

    Args:
        messages: Chat messages {"role": "user"|"assistant", "content": str}, oldest first.
        details: Details known at the time.
        summary: Conversation summary.
        origin: "chat_to_quote" or "human_handoff".
    """
    transcript = [{"role": m.get("role", ""), "content": str(m.get("content", ""))}
                  for m in messages[-MAX_CONTEXT_MESSAGES:]]
    payload = {"origin": origin, "summary": summary[:MAX_SUMMARY_CHARS],
               "details": details.known(), "transcript": transcript}
    text = json.dumps(payload, ensure_ascii=False)
    while len(text) > MAX_CONTEXT_CHARS and payload["transcript"]:
        payload["transcript"] = payload["transcript"][1:]   # drop oldest messages first
        text = json.dumps(payload, ensure_ascii=False)
    return text


def parse_context(raw: str | None) -> dict:
    """Parse a stored `conversation_context`; tolerates empty or legacy plain-text values."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {"summary": "", "details": {}, "transcript": [], "raw": str(raw)}
    return data if isinstance(data, dict) else {}
