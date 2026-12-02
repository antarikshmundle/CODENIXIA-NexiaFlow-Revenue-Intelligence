"""Tests for multi-turn conversation state: normalisation, merging, missing fields, storage."""

from __future__ import annotations

import json

from app.conversation import (
    MAX_CONTEXT_CHARS,
    LeadDetails,
    build_context_json,
    empty_extraction,
    fallback_summary,
    merge_details,
    missing_fields,
    normalise_extracted,
    parse_context,
)


def _turn(customer_text: str, **fields) -> LeadDetails:
    raw = empty_extraction().model_copy(update=fields)
    return normalise_extracted(raw, customer_text)


def test_details_supplied_across_turns_in_any_order_are_merged() -> None:
    said = ""
    known = LeadDetails()
    for text, fields in [
        ("Our budget is about 70k", {"budget_range": "₹50,000 – ₹1,00,000"}),
        ("We need a support chatbot", {"service_interest": "AI Customer Support Chatbots"}),
        ("Ideally within a month", {"timeline": "Within 1 month"}),
    ]:
        said += "\n" + text
        known = merge_details(known, _turn(said, **fields))
    assert (known.budget_range, known.service_interest, known.timeline) == \
        ("₹50,000 – ₹1,00,000", "AI Customer Support Chatbots", "Within 1 month")


def test_omitted_fields_never_erase_known_values() -> None:
    known = LeadDetails(service_interest="Workflow & CRM Automation", company="Acme")
    merged = merge_details(known, _turn("thanks!"))
    assert merged == known


def test_corrections_replace_earlier_values() -> None:
    known = LeadDetails(timeline="1 – 3 months")
    merged = merge_details(known, _turn("actually it's urgent", timeline="Immediate (< 2 weeks)"))
    assert merged.timeline == "Immediate (< 2 weeks)"


def test_missing_fields_stay_unknown_and_are_prioritised() -> None:
    details = _turn("We want automation", service_interest="Workflow & CRM Automation")
    assert details.budget_range == "" and details.timeline == ""
    assert missing_fields(details) == ["requirements", "budget_range", "timeline", "company"]
    assert missing_fields(LeadDetails(service_interest="x", requirements="y", budget_range="z",
                                      timeline="t", company="c")) == []


def test_contact_details_must_be_stated_by_customer() -> None:
    text = "I'm Ravi from Medisure, email ravi@medisure.example.com, phone +91 98765 43210"
    d = _turn(text, name="Ravi", company="Medisure", email="ravi@medisure.example.com",
              phone="+91 98765 43210")
    assert (d.name, d.company, d.email, d.phone) == \
        ("Ravi", "Medisure", "ravi@medisure.example.com", "+91 98765 43210")
    fabricated = _turn("hello", name="John Doe", company="Globex", email="john@globex.example.com")
    assert (fabricated.name, fabricated.company, fabricated.email) == ("", "", "")


def test_invalid_option_values_are_rejected() -> None:
    d = _turn("x", service_interest="Mobile app development", budget_range="₹5 crore",
              timeline="next year")
    assert (d.service_interest, d.budget_range, d.timeline) == ("", "", "")


def test_context_json_round_trip_and_size_cap() -> None:
    messages = [{"role": "user" if i % 2 else "assistant", "content": "x" * 500} for i in range(60)]
    raw = build_context_json(messages, LeadDetails(company="Acme"), "Needs a bot", "chat_to_quote")
    assert len(raw) <= MAX_CONTEXT_CHARS
    data = parse_context(raw)
    assert data["origin"] == "chat_to_quote" and data["details"] == {"company": "Acme"}
    assert data["summary"] == "Needs a bot" and 0 < len(data["transcript"]) <= 40


def test_parse_context_handles_legacy_and_empty_values() -> None:
    assert parse_context("") == {}
    assert parse_context("plain old text")["raw"] == "plain old text"
    assert parse_context(json.dumps([1, 2])) == {}


def test_fallback_summary_excludes_contact_details() -> None:
    s = fallback_summary(LeadDetails(email="a@b.co", phone="123456", company="Acme"))
    assert "Acme" in s and "a@b.co" not in s
