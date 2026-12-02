"""Safe Gemini error observability: category and HTTP status are logged, secrets never are."""

from __future__ import annotations

import logging

import pytest
from google.genai import errors

from app.agent import UNAVAILABLE_REPLY, BusinessAssistant
from app.gemini_support import describe_api_error
from app.revenue_ai import RevenueAI

SECRET = "AIzaSyFAKE-secret-key-0123456789"
CUSTOMER = "meera@shopkart.example.com"


def _api_error(code: int, status: str) -> errors.APIError:
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, {"error": {"code": code, "status": status,
                                "message": f"key={SECRET} request for {CUSTOMER} failed"}})


@pytest.mark.parametrize("code,status,category", [
    (404, "NOT_FOUND", "not_found"), (429, "RESOURCE_EXHAUSTED", "rate_limited"),
    (403, "PERMISSION_DENIED", "auth_or_permission"), (400, "INVALID_ARGUMENT", "client_error"),
    (503, "UNAVAILABLE", "server_error"),
])
def test_api_errors_report_category_code_and_status_only(code: int, status: str, category: str) -> None:
    text = describe_api_error(_api_error(code, status))
    assert f"category={category}" in text and f"http_status={code}" in text and f"status={status}" in text
    assert SECRET not in text and CUSTOMER not in text and "key=" not in text


@pytest.mark.parametrize("exc,category", [
    (TimeoutError(f"timed out {SECRET}"), "timeout"),
    (ConnectionError(f"refused {SECRET}"), "network"),
    (ValueError(f"bad json {CUSTOMER}"), "invalid_response"),
    (RuntimeError(f"boom {SECRET}"), "unexpected"),
])
def test_other_errors_never_include_their_message(exc: Exception, category: str) -> None:
    text = describe_api_error(exc)
    assert text == f"{type(exc).__name__} (category={category})"


def test_unsafe_status_value_is_not_logged() -> None:
    err = errors.ClientError(400, {"error": {"code": 400, "status": f"bad {SECRET}", "message": "x"}})
    assert "status=UNKNOWN" in describe_api_error(err) and SECRET not in describe_api_error(err)


def test_chat_failure_logs_safely_and_keeps_fallback(isolated_db, fake_client, caplog) -> None:
    a = BusinessAssistant(api_key="")
    a._client = fake_client(_api_error(404, "NOT_FOUND"))
    with caplog.at_level(logging.WARNING, logger="app.agent"):
        r = a.generate_response(f"Hi, I'm {CUSTOMER}")
    assert r.reply == UNAVAILABLE_REPLY and r.needs_human_handoff is True   # unchanged fallback
    logged = caplog.text
    assert "http_status=404" in logged and "status=NOT_FOUND" in logged
    assert SECRET not in logged and CUSTOMER not in logged


def test_draft_failure_logs_safely(isolated_db, fake_client, caplog) -> None:
    ai = RevenueAI(api_key="")
    ai._client = fake_client(_api_error(429, "RESOURCE_EXHAUSTED"))
    with caplog.at_level(logging.WARNING, logger="app.revenue_ai"):
        result = ai.generate_followup({"name": "Meera"}, "after_quote")
    assert result.source == "template"
    assert "category=rate_limited" in caplog.text and SECRET not in caplog.text
