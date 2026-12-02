"""Multi-turn chat, Chat-to-Quote prefill and context-aware human handoff (AppTest).

The assistant is replaced by a scripted fake so tests are deterministic and offline; each test
uses its own temporary database.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app.agent import AssistantResponse, BusinessAssistant
from app.conversation import LeadDetails, parse_context
from tests.conftest import MAIN_SCRIPT

SCRIPT = [
    AssistantResponse(reply="Hello! How can I help?", intent="greeting"),
    AssistantResponse(reply="Our chatbot Starter is ₹25,000. What's your budget?",
                      intent="buying_interest", conversation_summary="Wants a support chatbot.",
                      details=LeadDetails(service_interest="AI Customer Support Chatbots",
                                          requirements="Support chatbot for an online store")),
    AssistantResponse(reply="Great, thanks! When would you like to launch?", intent="buying_interest",
                      conversation_summary="Support chatbot, ₹50k–1L budget.",
                      details=LeadDetails(budget_range="₹50,000 – ₹1,00,000", company="ShopKart")),
    AssistantResponse(reply="Perfect — within a month works.", intent="buying_interest",
                      conversation_summary="Support chatbot for ShopKart within a month.",
                      details=LeadDetails(timeline="Within 1 month", name="Meera")),
]


@pytest.fixture
def scripted_assistant(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Replace the model with SCRIPT; records what the UI passed in on each turn."""
    calls: list[dict] = []

    def fake(self, user_message, chat_history=None, known_details=None, asked_fields=None,
             session_request_count=0):
        calls.append({"message": user_message, "known": known_details,
                      "history_len": len(chat_history or []), "asked": list(asked_fields or []),
                      "session_requests": session_request_count})
        return SCRIPT[min(len(calls), len(SCRIPT)) - 1]

    monkeypatch.setattr(BusinessAssistant, "generate_response", fake)
    return calls


def _chat(at: AppTest, *messages: str) -> AppTest:
    for message in messages:
        at.chat_input[0].set_value(message).run()
    return at


@pytest.fixture
def chat_app(isolated_db: Path, scripted_assistant) -> AppTest:
    return AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()


def test_multi_turn_details_are_merged_and_passed_back(chat_app: AppTest, scripted_assistant) -> None:
    _chat(chat_app, "hi", "We need a support chatbot for our store",
          "Budget around 70k, we're ShopKart", "I'm Meera, within a month please")
    known = scripted_assistant[-1]["known"]
    assert known.service_interest == "AI Customer Support Chatbots"   # from turn 2, retained
    assert known.budget_range == "₹50,000 – ₹1,00,000"               # from turn 3
    assert scripted_assistant[-1]["history_len"] == 7                  # greeting + 3 exchanges
    assert "budget_range" in scripted_assistant[2]["asked"]           # a question was tracked
    assert not any(b.label == "Request a Specialist" for b in chat_app.button)  # no forced handoff
    assert not chat_app.exception


def test_customer_messages_render_as_literal_text(chat_app: AppTest) -> None:
    _chat(chat_app, "[click me](https://phish.example)")
    assert any("phish.example" in t.value for t in chat_app.text)
    assert not any("phish.example" in m.value for m in chat_app.markdown)


def test_chat_to_quote_prefills_and_keeps_unknowns_empty(chat_app: AppTest) -> None:
    _chat(chat_app, "hi", "We need a support chatbot", "Budget around 70k, we're ShopKart")
    chat_app.button(key="btn_chat_to_quote").click().run()
    assert chat_app.sidebar.radio[0].value == "Get a Quote / Consultation"
    assert chat_app.selectbox(key="q_service").value == "AI Customer Support Chatbots"
    assert chat_app.selectbox(key="q_budget").value == "₹50,000 – ₹1,00,000"
    assert chat_app.text_input(key="q_company").value == "ShopKart"
    assert chat_app.selectbox(key="q_timeline").value == "Not specified"   # never invented
    assert chat_app.text_input(key="q_email").value == ""
    assert len(db.get_all_leads()) == 3                                     # nothing auto-submitted


def test_chat_to_quote_submission_stores_conversation(chat_app: AppTest) -> None:
    _chat(chat_app, "hi", "We need a support chatbot", "Budget around 70k, we're ShopKart")
    chat_app.button(key="btn_chat_to_quote").click().run()
    chat_app.text_input(key="q_name").input("Meera Iyer")          # manual edits
    chat_app.text_input(key="q_email").input("meera@shopkart.example.com")
    chat_app.text_area(key="q_requirements").input(
        "Support chatbot for our online store with order tracking and returns FAQ.")
    next(b for b in chat_app.button if b.label == "Submit Request").click().run()
    lead = db.get_all_leads()[0]
    assert (lead["name"], lead["company"], lead["source"]) == ("Meera Iyer", "ShopKart", "chat")
    context = parse_context(lead["conversation_context"])
    assert context["origin"] == "chat_to_quote"
    assert any(m["content"] == "We need a support chatbot" for m in context["transcript"])
    assert lead["conversation_summary"] == "Support chatbot, ₹50k–1L budget."
    assert not chat_app.exception


def test_manual_values_survive_navigation_and_win_over_prefill(chat_app: AppTest) -> None:
    """Committed form values (here: after a failed submit) are kept; prefill fills only gaps."""
    chat_app.sidebar.radio[0].set_value("Get a Quote / Consultation").run()
    chat_app.text_input(key="q_company").input("My Real Company")
    chat_app.text_input(key="q_name").input("Meera Iyer")
    next(b for b in chat_app.button if b.label == "Submit Request").click().run()  # fails: no service
    assert chat_app.error
    chat_app.sidebar.radio[0].set_value("AI Business Assistant").run()
    _chat(chat_app, "hi", "We need a support chatbot", "Budget around 70k, we're ShopKart")
    chat_app.button(key="btn_chat_to_quote").click().run()
    assert chat_app.text_input(key="q_company").value == "My Real Company"   # manual value wins
    assert chat_app.text_input(key="q_name").value == "Meera Iyer"
    assert chat_app.selectbox(key="q_service").value == "AI Customer Support Chatbots"  # gap filled


def test_clear_chat_drops_stale_details(chat_app: AppTest) -> None:
    _chat(chat_app, "hi", "We need a support chatbot")
    chat_app.button(key="btn_clear_chat").click().run()
    chat_app.button(key="btn_chat_to_quote").click().run()
    assert chat_app.selectbox(key="q_service").value == "— Select a service —"


def test_human_handoff_includes_conversation_context(chat_app: AppTest) -> None:
    _chat(chat_app, "hi", "We need a support chatbot")
    chat_app.button(key="btn_talk_human").click().run()
    chat_app.text_input(key="h_name").input("Meera")
    chat_app.text_input(key="h_email").input("meera@shopkart.example.com")
    assert "Support chatbot" in chat_app.text_area(key="h_question").value   # prefilled
    next(b for b in chat_app.button if b.label == "Request a Specialist").click().run()
    h = db.get_all_handoff_requests()[0]
    assert h["user_name"] == "Meera" and h["reason"] == "Customer requested a specialist"
    assert h["conversation_summary"] == "Wants a support chatbot."
    assert len(parse_context(h["conversation_context"])["transcript"]) >= 4
    assert any(h["reference_code"] in s.value for s in chat_app.success)


def test_empty_handoff_is_rejected(chat_app: AppTest) -> None:
    chat_app.button(key="btn_talk_human").click().run()
    next(b for b in chat_app.button if b.label == "Request a Specialist").click().run()
    assert any("name" in e.value for e in chat_app.error)
    assert len(db.get_all_handoff_requests()) == 1  # demo handoff only


def test_model_escalation_opens_prefilled_handoff(isolated_db: Path, monkeypatch) -> None:
    monkeypatch.setattr(BusinessAssistant, "generate_response",
                        lambda self, *a, **k: AssistantResponse(
                            reply="A specialist will help with that.", needs_human_handoff=True,
                            escalation_reason="On-premise deployment request"))
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    _chat(at, "Can you deploy on-prem?")
    assert at.text_area(key="h_question").value == "Can you deploy on-prem?"


def test_ai_not_configured_does_not_force_handoff(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()   # real assistant, no key
    _chat(at, "Hi")
    assert "not configured" in at.chat_message[-1].markdown[0].value
    assert not any(b.label == "Request a Specialist" for b in at.button)
