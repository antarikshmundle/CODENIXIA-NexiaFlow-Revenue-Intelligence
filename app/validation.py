"""Server-side validation for everything customers submit.

The UI also validates, but these models are the authoritative check: `process_new_lead`
and the handoff flow validate here, so out-of-list values, oversized text or malformed
emails can never reach the database or the email layer, whatever the caller.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ValidationError, field_validator

from app.catalog import (
    BUDGET_OPTIONS,
    NOT_SPECIFIED,
    SELECT_SERVICE,
    SERVICE_OPTIONS,
    TIMELINE_OPTIONS,
)

MAX_NAME = 100
MAX_EMAIL = 254
MAX_COMPANY = 150
MAX_PHONE = 30
MIN_REQUIREMENTS = 10
MAX_REQUIREMENTS = 4000
MAX_QUESTION = 2000
MAX_CHAT_MESSAGE = 2000

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
PHONE_PATTERN = re.compile(r"^[0-9+()\-.\s]{6,30}$")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def is_valid_email(email: str) -> bool:
    """Basic structural email check (also rejects newlines, so no header injection)."""
    return len(email) <= MAX_EMAIL and bool(EMAIL_PATTERN.match(email))


def _clean_line(value: str) -> str:
    """Strip, remove control characters and collapse whitespace for single-line fields."""
    return " ".join(_CONTROL_CHARS.sub("", value or "").split())


def _clean_block(value: str) -> str:
    """Strip and remove control characters for multi-line text (newlines kept)."""
    return _CONTROL_CHARS.sub("", value or "").strip()


def normalise_choice(value: str | None, options: tuple[str, ...]) -> str:
    """Map a UI choice to a stored value: a valid option, or "" for 'not specified'.

    Raises:
        ValueError: If the value is neither empty/sentinel nor a valid option.
    """
    value = (value or "").strip()
    if value in ("", NOT_SPECIFIED, SELECT_SERVICE):
        return ""
    if value not in options:
        raise ValueError(f"'{value}' is not one of the allowed options.")
    return value


class LeadSubmission(BaseModel):
    """A validated quote/consultation request."""

    name: str
    email: str
    company: str = ""
    phone: str = ""
    service_interest: str
    budget_range: str = ""
    timeline: str = ""
    requirement_details: str

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = _clean_line(v)
        if not v:
            raise ValueError("Please enter your full name.")
        if len(v) > MAX_NAME:
            raise ValueError(f"Name must be at most {MAX_NAME} characters.")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = (v or "").strip()
        if not is_valid_email(v):
            raise ValueError("Please enter a valid work email address (e.g. name@company.com).")
        return v

    @field_validator("company")
    @classmethod
    def _company(cls, v: str) -> str:
        v = _clean_line(v)
        if len(v) > MAX_COMPANY:
            raise ValueError(f"Company name must be at most {MAX_COMPANY} characters.")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        v = _clean_line(v)
        if v and not PHONE_PATTERN.match(v):
            raise ValueError("Please enter a valid phone number (digits, spaces, + - ( ) only).")
        return v

    @field_validator("service_interest")
    @classmethod
    def _service(cls, v: str) -> str:
        v = normalise_choice(v, SERVICE_OPTIONS)
        if not v:
            raise ValueError("Please select the service you are interested in.")
        return v

    @field_validator("budget_range")
    @classmethod
    def _budget(cls, v: str) -> str:
        return normalise_choice(v, BUDGET_OPTIONS)

    @field_validator("timeline")
    @classmethod
    def _timeline(cls, v: str) -> str:
        return normalise_choice(v, TIMELINE_OPTIONS)

    @field_validator("requirement_details")
    @classmethod
    def _requirements(cls, v: str) -> str:
        v = _clean_block(v)
        if len(v) < MIN_REQUIREMENTS:
            raise ValueError(
                f"Please describe your project requirements (at least {MIN_REQUIREMENTS} characters)."
            )
        if len(v) > MAX_REQUIREMENTS:
            raise ValueError(f"Requirements must be at most {MAX_REQUIREMENTS} characters.")
        return v


class HandoffSubmission(BaseModel):
    """A validated request to talk to a human specialist."""

    user_name: str
    user_email: str
    question: str

    @field_validator("user_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = _clean_line(v)
        if not v:
            raise ValueError("Please enter your name.")
        if len(v) > MAX_NAME:
            raise ValueError(f"Name must be at most {MAX_NAME} characters.")
        return v

    @field_validator("user_email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = (v or "").strip()
        if not is_valid_email(v):
            raise ValueError("Please enter a valid work email address.")
        return v

    @field_validator("question")
    @classmethod
    def _question(cls, v: str) -> str:
        v = _clean_block(v)
        if not v:
            raise ValueError("Please describe your question or project.")
        if len(v) > MAX_QUESTION:
            raise ValueError(f"Question must be at most {MAX_QUESTION} characters.")
        return v


def error_messages(exc: ValidationError) -> list[str]:
    """Turn a pydantic ValidationError into user-friendly messages (one per field)."""
    messages = []
    for err in exc.errors():
        msg = str(err.get("msg", "Invalid value"))
        messages.append(msg.removeprefix("Value error, "))
    return messages
