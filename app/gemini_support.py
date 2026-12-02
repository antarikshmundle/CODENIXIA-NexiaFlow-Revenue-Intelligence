"""Shared Gemini safeguards: usage limits and safe error descriptions.

Usage protection (`reserve_gemini_request`), checked BEFORE every Gemini call:
    1. Per-session limit (`Config.GEMINI_SESSION_LIMIT`) — customer chat only; costs nothing.
    2. Global daily limit (`Config.GEMINI_DAILY_LIMIT`) — every Gemini request (chat and
       drafts), reserved with one atomic SQL UPDATE so concurrent sessions can never exceed it.
       The day is the UTC calendar date, matching the UTC timestamps used across the database.
If a check fails the request is refused and Gemini is never called. If the usage counter
itself cannot be read or written, the request is refused (fail closed).

Error observability (`describe_api_error`): returns only the exception class, a category, the
HTTP status code and Google's status word (e.g. NOT_FOUND). It never includes exception
messages, request payloads, headers or keys, because those can echo secrets or customer text.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass

from google.genai import errors as genai_errors

from app import database as db
from app.config import Config

logger = logging.getLogger(__name__)

LIMIT_REACHED_REPLY = (
    "Our AI assistant has reached its usage limit for now, so I can't answer automatically at "
    "the moment. You can still **request a quote** or **talk to a human specialist** using the "
    "buttons above."
)
_STATUS_WORD = re.compile(r"^[A-Z][A-Z_]{0,39}$")


@dataclass(frozen=True)
class UsageDecision:
    """Whether a Gemini request may be sent, and why not (internal reason, never shown)."""

    allowed: bool
    reason: str = ""   # "", "session_limit", "daily_limit" or "usage_check_failed"


def reserve_gemini_request(session_request_count: int | None) -> UsageDecision:
    """Check the limits and, if allowed, atomically reserve one request in today's quota.

    Args:
        session_request_count: Gemini requests already made in this customer session, or
            None for requests that are not customer-session based (admin drafts).
    """
    if session_request_count is not None and session_request_count >= Config.GEMINI_SESSION_LIMIT:
        return UsageDecision(False, "session_limit")
    try:
        reserved = db.reserve_gemini_request(Config.GEMINI_DAILY_LIMIT)
    except sqlite3.Error as exc:
        logger.warning("Gemini usage check failed (%s); request refused.", type(exc).__name__)
        return UsageDecision(False, "usage_check_failed")
    return UsageDecision(True) if reserved else UsageDecision(False, "daily_limit")


def describe_api_error(exc: BaseException) -> str:
    """Safe, log-friendly description of a Gemini failure (no messages, payloads or secrets)."""
    name = type(exc).__name__
    if isinstance(exc, genai_errors.APIError):
        code = exc.code if isinstance(exc.code, int) else None
        status = exc.status if isinstance(exc.status, str) and _STATUS_WORD.match(exc.status) else "UNKNOWN"
        if code == 429:
            category = "rate_limited"
        elif code in (401, 403):
            category = "auth_or_permission"
        elif code == 404:
            category = "not_found"
        elif code is not None and 400 <= code < 500:
            category = "client_error"
        elif code is not None and code >= 500:
            category = "server_error"
        else:
            category = "api_error"
        return f"{name} (category={category}, http_status={code}, status={status})"
    lowered = name.lower()
    if "timeout" in lowered:
        category = "timeout"
    elif "connect" in lowered or isinstance(exc, (ConnectionError, OSError)):
        category = "network"
    elif isinstance(exc, ValueError):
        category = "invalid_response"
    else:
        category = "unexpected"
    return f"{name} (category={category})"
