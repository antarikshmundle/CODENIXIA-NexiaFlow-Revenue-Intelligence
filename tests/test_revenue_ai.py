"""Tests for proposal and follow-up draft generation (grounding, missing data, fallbacks)."""

from __future__ import annotations

import json

import pytest

from app.config import load_knowledge_base
from app.revenue_ai import (
    FOLLOWUP_SCENARIOS,
    RevenueAI,
    find_amounts,
    template_followup,
    template_proposal,
    ungrounded_amounts,
)

LEAD = {"id": 1, "name": "Meera Iyer", "company": "ShopKart", "reference_code": "NXF-ABCDEFGH",
        "service_interest": "AI Customer Support Chatbots", "budget_range": "",
        "timeline": "", "requirement_details": "Chatbot for order tracking.",
        "conversation_summary": "Wants a support chatbot."}
KB = load_knowledge_base()


def test_amount_detection_and_grounding() -> None:
    assert find_amounts("₹25,000 or $300") == {("INR", "25000"), ("USD", "300")}
    assert ungrounded_amounts("Only ₹25,000 / $300", KB) == set()
    assert ungrounded_amounts("Special price ₹19,999", KB) == {("INR", "19999")}


@pytest.mark.parametrize("service", ["AI Customer Support Chatbots", "Workflow & CRM Automation",
                                     "Custom LLM & Document Intelligence", "Enterprise Custom Solution", ""])
def test_template_proposal_is_grounded_and_flags_missing_data(service: str) -> None:
    text = template_proposal({**LEAD, "service_interest": service})
    assert ungrounded_amounts(text, KB) == set()
    assert "Not a contractual offer" in text
    assert "Customer budget: To be confirmed" in text and "Customer timeline: To be confirmed" in text


def test_template_followups_cover_all_scenarios() -> None:
    for scenario in FOLLOWUP_SCENARIOS:
        text = template_followup(LEAD, scenario)
        assert text.startswith("Subject: ") and "Hi Meera," in text
        assert ungrounded_amounts(text, KB) == set()
    assert "approximate budget" in template_followup(LEAD, "need_info")


def test_without_key_templates_are_used(isolated_db) -> None:
    result = RevenueAI(api_key="").generate_proposal(LEAD)
    assert result.source == "template" and "not configured" in result.notes[0]


def _ai(fake_client, result) -> RevenueAI:
    ai = RevenueAI(api_key="")
    ai._client = fake_client(result)
    return ai


PROPOSAL = {"title": "Chatbot proposal for ShopKart", "customer_summary": "ShopKart needs order tracking.",
            "recommended_service": "AI Customer Support Chatbots – Starter",
            "scope": ["FAQ training"], "deliverables": ["Website chatbot"],
            "pricing_notes": "Starter is ₹25,000 / $300 one-time setup.",
            "timeline_notes": "7 days", "next_steps": ["Discovery Call"],
            "items_to_confirm": ["Budget"]}


def test_grounded_ai_proposal_is_accepted(fake_client, genai_response) -> None:
    ai = _ai(fake_client, genai_response(json.dumps(PROPOSAL)))
    result = ai.generate_proposal(LEAD)
    assert result.source == "ai" and "₹25,000" in result.text
    call = ai._client.calls[0]
    assert "untrusted" in call["contents"][0].parts[0].text
    assert "=== KNOWLEDGE BASE START ===" in call["config"].system_instruction


def test_ai_proposal_with_invented_price_is_rejected(fake_client, genai_response) -> None:
    bad = {**PROPOSAL, "pricing_notes": "Special discounted price ₹19,999!"}
    result = _ai(fake_client, genai_response(json.dumps(bad))).generate_proposal(LEAD)
    assert result.source == "template" and "19999" in result.notes[0]
    assert "19,999" not in result.text


def test_ai_followup_and_failures_fall_back(fake_client, genai_response) -> None:
    ok = _ai(fake_client, genai_response(json.dumps({"subject": "Next steps", "body": "Hi Meera"})))
    assert ok.generate_followup(LEAD, "after_quote").text == "Subject: Next steps\n\nHi Meera"
    for failure in (RuntimeError("quota"), genai_response("{broken")):
        result = _ai(fake_client, failure).generate_followup(LEAD, "after_quote")
        assert result.source == "template" and result.text.startswith("Subject: ")
