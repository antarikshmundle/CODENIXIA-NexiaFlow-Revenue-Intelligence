"""Price grounding of chat replies, using the single shared parser in `app/grounding.py`."""

from __future__ import annotations

import pytest

from app import revenue_ai
from app.agent import BusinessAssistant
from app.config import load_knowledge_base
from app.grounding import (
    DISCOUNT_CONFIRMATION_NOTE,
    DISCOUNT_CONFIRMATION_SENTENCE,
    PRICE_CONFIRMATION_SENTENCE,
    find_amounts,
    qualify_unsupported_prices,
    ungrounded_amounts,
)

KB = load_knowledge_base()


def test_one_shared_parser() -> None:
    assert revenue_ai.find_amounts is find_amounts
    assert revenue_ai.ungrounded_amounts is ungrounded_amounts


@pytest.mark.parametrize("text,expected", [
    ("₹25,000", ("INR", "25000")), ("₹25k", ("INR", "25000")), ("Rs. 20,000", ("INR", "20000")),
    ("INR 60,000", ("INR", "60000")), ("25,000 rupees", ("INR", "25000")),
    ("₹1 lakh", ("INR", "100000")), ("Rs 45 thousand", ("INR", "45000")),
    ("$300", ("USD", "300")), ("USD 750", ("USD", "750")), ("900 dollars", ("USD", "900")),
    ("₹1.5 lakh", ("INR", "150000")),
])
def test_price_formats_are_recognised(text: str, expected: tuple[str, str]) -> None:
    assert find_amounts(f"It costs {text}.") == {expected}


@pytest.mark.parametrize("text", [
    "We handle 2,000 tickets a month.", "Delivery takes 7 days or 2–3 weeks.",
    "We reply within 24 hours, Mon–Fri 9:00 AM – 6:00 PM IST.", "99.9% uptime SLA.",
    "Projects start with a 50% advance payment.", "Founded on 2026-12-02.",
    "Up to 10 automated workflows.", "Call +91 98765 43210.",
])
def test_non_price_numbers_are_ignored(text: str) -> None:
    assert find_amounts(text) == set()
    assert qualify_unsupported_prices(text, KB) == text


@pytest.mark.parametrize("reply", [
    "The Starter chatbot is ₹25,000 / $300 one-time setup.",
    "Growth is ₹60,000 ($750); Workflow Starter is ₹20,000.",
    "Custom LLM starts at ₹75k.",
])
def test_valid_kb_prices_are_left_untouched(reply: str) -> None:
    assert qualify_unsupported_prices(reply, KB) == reply


@pytest.mark.parametrize("reply,hidden", [
    ("Special offer: just ₹19,999!", "19,999"),
    ("The Starter plan is $299.", "299"),
    ("Roughly ₹30k for your setup.", "30k"),
    ("About Rs. 30,000 in total.", "30,000"),
    ("Around 30 thousand rupees.", "30 thousand"),
    ("Enterprise is around ₹1.5 lakh.", "1.5 lakh"),
    ("A larger rollout is about ₹1,50,000.", "1,50,000"),   # Indian grouping
    ("Expect roughly $500 for hosting.", "$500"),
    ("That is USD 500 per month.", "USD 500"),
    ("Budget INR 45,000 for this.", "45,000"),
])
def test_unsupported_price_sentence_is_replaced(reply: str, hidden: str) -> None:
    final = qualify_unsupported_prices(reply, KB)
    assert final == PRICE_CONFIRMATION_SENTENCE           # unsupported amount no longer shown
    assert hidden not in final and not any(ch.isdigit() for ch in final)


@pytest.mark.parametrize("text,value", [
    ("₹1,50,000", ("INR", "150000")), ("₹10,00,000", ("INR", "1000000")),
    ("Rs. 2,50,000", ("INR", "250000")), ("₹1.25 lakh", ("INR", "125000")),
])
def test_indian_number_grouping_is_parsed(text: str, value: tuple[str, str]) -> None:
    assert find_amounts(f"Cost: {text}") == {value}


def test_only_the_affected_sentence_is_replaced() -> None:
    reply = ("Our Starter chatbot is ₹25,000 / $300 one-time setup. For your scope it would be "
             "about ₹30k. Delivery takes 7 days.")
    assert qualify_unsupported_prices(reply, KB) == (
        "Our Starter chatbot is ₹25,000 / $300 one-time setup. "
        f"{PRICE_CONFIRMATION_SENTENCE} Delivery takes 7 days.")


def test_mixed_sentence_keeps_the_valid_kb_price_clause() -> None:
    final = qualify_unsupported_prices("Starter is ₹25,000, and with extras about ₹32,500.", KB)
    assert final == f"Starter is ₹25,000. {PRICE_CONFIRMATION_SENTENCE}"


def test_markdown_lists_keep_structure_and_unrelated_lines_verbatim() -> None:
    reply = ("**Pricing**\n- Starter: ₹25,000 / $300\n- Premium: Rs. 1,50,000\n"
             "- Ultra: ₹1.5 lakh\n\nWe reply within  24 hours.")
    grounded = qualify_unsupported_prices(reply, KB)
    final = grounded.split("\n")
    assert final[0] == "**Pricing**" and final[1] == "- Starter: ₹25,000 / $300"
    assert final[2] == f"- {PRICE_CONFIRMATION_SENTENCE}"        # bullet marker kept
    assert final.count(f"- {PRICE_CONFIRMATION_SENTENCE}") == 1   # repeated message shown once
    assert final[-1] == "We reply within  24 hours."               # untouched line verbatim
    assert "1,50,000" not in grounded and "lakh" not in grounded


def test_discount_claims_are_replaced_but_ordinary_percentages_are_not() -> None:
    assert qualify_unsupported_prices("You get 20% off this month! A 50% advance is required.", KB) \
        == f"{DISCOUNT_CONFIRMATION_SENTENCE} A 50% advance is required."
    assert qualify_unsupported_prices("We offer a discount of 15%.", KB) == DISCOUNT_CONFIRMATION_SENTENCE
    assert qualify_unsupported_prices("A 50% advance is required.", KB) == "A 50% advance is required."
    assert DISCOUNT_CONFIRMATION_NOTE == DISCOUNT_CONFIRMATION_SENTENCE   # old name still works


def test_abbreviations_and_decimals_do_not_break_sentences() -> None:
    reply = "Rs. 25,000 is the Starter price, e.g. for one website. Thanks!"
    assert qualify_unsupported_prices(reply, KB) == reply
    bad = "That would be roughly 30 thousand rupees or $500, e.g. for a small team. Thanks!"
    assert qualify_unsupported_prices(bad, KB) == f"{PRICE_CONFIRMATION_SENTENCE} Thanks!"


@pytest.mark.parametrize("reply", [
    "Only ₹19,999!",
    "Starter is ₹25,000, and with extras about ₹32,500.",
    "- A: ₹30k\n- B: ₹40k\nYou get 10% off.",
    PRICE_CONFIRMATION_SENTENCE,
])
def test_grounding_is_idempotent(reply: str) -> None:
    once = qualify_unsupported_prices(reply, KB)
    assert qualify_unsupported_prices(once, KB) == once
    assert once.count(PRICE_CONFIRMATION_SENTENCE) <= 1 and once.count(DISCOUNT_CONFIRMATION_SENTENCE) <= 1


def test_empty_and_clean_replies_are_returned_unchanged() -> None:
    assert qualify_unsupported_prices("", KB) == ""
    clean = "Hello!\n\nOur Workflow Growth plan is ₹50,000 / $600 with 12-day delivery."
    assert qualify_unsupported_prices(clean, KB) is clean


def test_chat_replies_are_grounded(isolated_db, fake_client, genai_response, gemini_turn) -> None:
    a = BusinessAssistant(api_key="")
    a._client = fake_client([genai_response(gemini_turn("Starter is ₹25,000 / $300.")),
                             genai_response(gemini_turn("Today only ₹9,999 with 30% off! Delivery is 7 days."))])
    assert a.generate_response("price?").reply == "Starter is ₹25,000 / $300."
    grounded = a.generate_response("any deal?").reply
    assert "9,999" not in grounded and "30%" not in grounded
    assert grounded == f"{PRICE_CONFIRMATION_SENTENCE} {DISCOUNT_CONFIRMATION_SENTENCE} Delivery is 7 days."
