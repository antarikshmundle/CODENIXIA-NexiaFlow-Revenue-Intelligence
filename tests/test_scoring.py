"""Tests for the single source-of-truth scorer (v2) and its grounding in the knowledge base."""

from __future__ import annotations

import itertools

import pytest

from app.catalog import BUDGET_OPTIONS, SERVICE_OPTIONS, SERVICES, TIMELINE_OPTIONS
from app.config import load_knowledge_base
from app.qualifier import LeadQualifier
from app.scorer import (
    HOT_THRESHOLD,
    MAX_TOTAL_POINTS,
    WARM_THRESHOLD,
    LeadScorer,
    tier_for_score,
)

W = lambda n: " ".join(["word"] * n)  # noqa: E731
score = LeadScorer().score_lead


def test_catalog_prices_and_delivery_match_knowledge_base() -> None:
    kb = load_knowledge_base()
    for service in SERVICES.values():
        assert service.name in kb
        for tier in service.tiers:
            assert tier.price_label in kb, tier.price_label
            assert tier.delivery_label in kb, tier.delivery_label


@pytest.mark.parametrize("total,tier", [(100, "Hot"), (70, "Hot"), (69, "Warm"), (40, "Warm"),
                                        (39, "Cold"), (0, "Cold")])
def test_tier_thresholds(total: int, tier: str) -> None:
    assert tier_for_score(total) == tier
    assert (HOT_THRESHOLD, WARM_THRESHOLD) == (70, 40)


def test_every_combination_is_consistent_and_deterministic() -> None:
    choices = (["", *SERVICE_OPTIONS], ["", *BUDGET_OPTIONS], ["", *TIMELINE_OPTIONS],
               [0, 4, 7, 15, 25], ["", "Acme"])
    for service, budget, timeline, words, company in itertools.product(*choices):
        b = score("N", company, service, budget, timeline, W(words))
        assert b == score("N", company, service, budget, timeline, W(words))  # deterministic
        assert sum(points for _, points, _ in b.components) == b.total_score <= MAX_TOTAL_POINTS
        expected = tier_for_score(b.total_score)
        if b.gates:
            assert expected == "Hot" and b.lead_score == "Warm"
        else:
            assert b.lead_score == expected
        assert b.summary_reason.startswith(f"Score {b.total_score}/100 ({b.lead_score})")
        assert len(b.factors) == 5


def test_missing_information_scores_zero_and_is_never_guessed() -> None:
    b = score("N", "", "", "", "", "")
    assert (b.total_score, b.lead_score) == (0, "Cold")
    assert "budget not provided" in b.factors[0] and "not provided" in b.factors[1]
    assert "service not specified" in b.factors[2]


def test_budget_fit_uses_published_prices_per_service() -> None:
    # Workflow Starter is ₹20,000 (KB) — a budget under ₹25,000 can partly cover it.
    assert score("N", "", "Workflow & CRM Automation", "Under ₹25,000", "", "").budget_points == 15
    # AI chatbot Starter is ₹25,000 — a budget under ₹25,000 is below it.
    assert score("N", "", "AI Customer Support Chatbots", "Under ₹25,000", "", "").budget_points == 5
    # ₹50k–1L covers the chatbot starting price but not the ₹60,000 Growth tier.
    assert score("N", "", "AI Customer Support Chatbots", "₹50,000 – ₹1,00,000", "", "").budget_points == 25
    assert score("N", "", "AI Customer Support Chatbots", "Above ₹1,00,000", "", "").budget_points == 35
    # Custom LLM starts at ₹75,000.
    assert score("N", "", "Custom LLM & Document Intelligence", "₹25,000 – ₹50,000", "", "").budget_points == 5


def test_high_budget_with_poor_service_fit_is_not_hot() -> None:
    enterprise = score("N", "Acme", "Enterprise Custom Solution", "₹25,000 – ₹50,000",
                       "Immediate (< 2 weeks)", W(25))
    assert enterprise.lead_score != "Hot"
    no_service = score("N", "Acme", "", "Above ₹1,00,000", "Immediate (< 2 weeks)", W(25))
    assert no_service.service_fit_points == 0


def test_unrealistic_timeline_reduces_service_fit() -> None:
    llm = "Custom LLM & Document Intelligence"  # documented delivery 2–3 weeks
    tight = score("N", "Acme", llm, "Above ₹1,00,000", "Immediate (< 2 weeks)", W(25))
    feasible = score("N", "Acme", llm, "Above ₹1,00,000", "Within 1 month", W(25))
    assert (tight.service_fit_points, feasible.service_fit_points) == (8, 15)
    assert "needs confirmation" in tight.factors[2]


@pytest.mark.parametrize("budget,timeline,words,gate", [
    ("Under ₹25,000", "Immediate (< 2 weeks)", 25, "budget is below"),
    ("Above ₹1,00,000", "Immediate (< 2 weeks)", 3, "fewer than 10 words"),
    ("Above ₹1,00,000", "1 – 3 months", 25, "not within one month"),
])
def test_hot_gates_cap_tier_at_warm(budget: str, timeline: str, words: int, gate: str) -> None:
    b = score("N", "Acme", "AI Customer Support Chatbots", budget, timeline, W(words))
    if b.total_score >= HOT_THRESHOLD:
        assert b.lead_score == "Warm" and any(gate in g for g in b.gates)


def test_demo_like_leads_get_sensible_tiers() -> None:
    hot = score("N", "UrbanCart", "AI Customer Support Chatbots", "₹50,000 – ₹1,00,000",
                "Immediate (< 2 weeks)", W(23))
    warm = score("N", "BrightPath", "Workflow & CRM Automation", "₹25,000 – ₹50,000",
                 "1 – 3 months", W(18))
    cold = score("N", "", "Custom LLM & Document Intelligence", "Under ₹25,000",
                 "Just exploring / No fixed timeline", W(10))
    assert (hot.lead_score, warm.lead_score, cold.lead_score) == ("Hot", "Warm", "Cold")


def test_invalid_values_are_handled_safely() -> None:
    b = score("N", None, "Not a service", "₹ 9 crore", "yesterday", None)  # type: ignore[arg-type]
    assert b.total_score == 0 and b.lead_score == "Cold"


def test_legacy_qualifier_is_identical_to_scorer() -> None:
    """One source of truth: the deprecated qualifier must never disagree with the scorer."""
    for service, budget, timeline, words in itertools.product(
            SERVICE_OPTIONS, BUDGET_OPTIONS, TIMELINE_OPTIONS, (3, 15, 25)):
        q = LeadQualifier(api_key="anything").qualify_lead("N", "Acme", service, budget, timeline, W(words))
        b = score("N", "Acme", service, budget, timeline, W(words))
        assert (q.lead_score, q.qualification_reason) == (b.lead_score, b.summary_reason)
