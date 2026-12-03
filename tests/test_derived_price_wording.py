"""Phase 6C.1 (F1): derived amounts (price differences / savings) in chat replies.

Published prices stay verbatim; a difference worked out from them is not a published figure, so
it is removed and replaced by a note that says so — without broken fragments and without the
generic "confirm the price" message casting doubt on the published prices. Offline only.
"""

from __future__ import annotations

import re

import pytest

from app.agent import BusinessAssistant
from app.config import load_knowledge_base
from app.grounding import (
    DERIVED_AMOUNT_CLAUSE,
    DERIVED_AMOUNT_SENTENCE,
    DISCOUNT_CONFIRMATION_SENTENCE,
    PRICE_CONFIRMATION_SENTENCE,
    find_amounts,
    qualify_unsupported_prices,
)

KB = load_knowledge_base()
STARTER = "The Starter tier for our AI Customer Support Chatbots is ₹25,000 / $300 one-time setup, with delivery in 7 days."
F1_REPLY = STARTER + " Compared to the Growth tier (₹60,000 / $750), that's a difference of ₹35,000 / $450."


def _assert_natural(text: str) -> None:
    assert not re.search(r"\s[.,;:]|[.,;:]{2}|\(\s*\)|\s{2}", text), text
    assert text[-1:] in ".!?"


def test_f1_reproduction_is_fixed() -> None:
    final = qualify_unsupported_prices(F1_REPLY, KB)
    assert final == (STARTER + " Compared to the Growth tier (₹60,000 / $750), "
                     + DERIVED_AMOUNT_CLAUSE + ".")
    assert "35,000" not in final and "$450" not in final                 # B: derived amount removed
    assert "₹25,000 / $300" in final and "₹60,000 / $750" in final        # A: published prices verbatim
    assert PRICE_CONFIRMATION_SENTENCE not in final                       # C: no generic caveat
    _assert_natural(final)


@pytest.mark.parametrize("reply", [
    STARTER,
    "The Growth tier is ₹60,000 / $750 setup, with delivery in 14 days.",
    "Starter is ₹25,000 / $300 and Growth is ₹60,000 / $750.",
])
def test_published_prices_alone_are_untouched(reply: str) -> None:
    assert qualify_unsupported_prices(reply, KB) == reply


@pytest.mark.parametrize("reply,expected", [
    ("That's a difference of ₹35,000 / $450.", DERIVED_AMOUNT_SENTENCE),
    ("Choosing Starter saves you ₹35,000.", DERIVED_AMOUNT_SENTENCE),
    ("Growth is ₹60,000 / $750, which is ₹35,000 / $450 more than Starter.",
     f"Growth is ₹60,000 / $750. {DERIVED_AMOUNT_SENTENCE}"),
    ("Starter (₹25,000) is ₹35,000 cheaper than Growth (₹60,000).", DERIVED_AMOUNT_SENTENCE),
])
def test_derived_amounts_are_removed_with_a_specific_note(reply: str, expected: str) -> None:
    final = qualify_unsupported_prices(reply, KB)
    assert final == expected
    assert "35,000" not in final and "450" not in final
    assert PRICE_CONFIRMATION_SENTENCE not in final
    _assert_natural(final)


def test_no_saving_or_discount_claim_survives() -> None:
    final = qualify_unsupported_prices(
        "Compared to Growth (₹60,000), you save ₹35,000 with Starter.", KB)
    assert not re.search(r"\bsave|\bsaving|discount", final, re.IGNORECASE)
    assert find_amounts(final) <= find_amounts(KB)                        # only published amounts left
    _assert_natural(final)


def test_non_derived_unsupported_price_keeps_the_generic_protection() -> None:
    # A derived amount next to an invented price: the invented one still gets the generic message.
    final = qualify_unsupported_prices(
        "Growth is ₹60,000, which is ₹35,000 more than Starter, and Enterprise is ₹2,00,000.", KB)
    assert "35,000" not in final and "2,00,000" not in final
    assert PRICE_CONFIRMATION_SENTENCE in final and "₹60,000" in final


def test_discount_protection_is_unchanged_next_to_a_derived_amount() -> None:
    final = qualify_unsupported_prices("You save ₹35,000 and get 10% off.", KB)
    assert DISCOUNT_CONFIRMATION_SENTENCE in final and "10%" not in final and "35,000" not in final


@pytest.mark.parametrize("reply", [
    F1_REPLY,
    "That's a difference of ₹35,000 / $450. Starter saves ₹35,000.",
    DERIVED_AMOUNT_SENTENCE,
])
def test_derived_handling_is_idempotent_and_said_once(reply: str) -> None:
    once = qualify_unsupported_prices(reply, KB)
    assert qualify_unsupported_prices(once, KB) == once
    assert once.count(DERIVED_AMOUNT_SENTENCE) <= 1
    assert not any(ch.isdigit() for ch in DERIVED_AMOUNT_SENTENCE + DERIVED_AMOUNT_CLAUSE)


def test_system_prompt_forbids_self_calculated_amounts(isolated_db) -> None:
    instruction = BusinessAssistant(api_key="")._build_system_instruction()
    assert "Never calculate amounts yourself (price differences, savings or totals)" in instruction
    assert "the difference is not a published figure" in instruction


def test_chat_reply_with_derived_amount_is_grounded(isolated_db, fake_client, genai_response,
                                                    gemini_turn) -> None:
    assistant = BusinessAssistant(api_key="")
    assistant._client = fake_client([genai_response(gemini_turn(F1_REPLY))])
    reply = assistant.generate_response("What's the price difference?").reply
    assert reply == qualify_unsupported_prices(F1_REPLY, KB)
    assert "35,000" not in reply and "₹60,000 / $750" in reply
