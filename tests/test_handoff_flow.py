"""Human handoff: truthful wording, no record until the form is submitted, and what gets stored.

The assistant is scripted (no Gemini call) and deliberately returns a MISLEADING reply, to prove
the application — not the model — guarantees the customer is told to submit the form.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app.agent import (
    HANDOFF_DEFAULT_LEAD_IN,
    HANDOFF_NEXT_STEP,
    AssistantResponse,
    BusinessAssistant,
    finalize_handoff_reply,
)
from app.conversation import parse_context
from tests.conftest import MAIN_SCRIPT, TEST_ADMIN_PASSWORD

REQUEST = "I want to speak with a human specialist. Please connect me to your team."
REASON = "Customer requested to speak with a human specialist."
MISLEADING_REPLY = ("I've notified our team and a specialist will contact you shortly. "
                    "Meanwhile, our Starter chatbot is ₹25,000 / $300 one-time setup.")


# --------------------------------------------------------------------------------------------
# finalize_handoff_reply (pure)
# --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("claim", [
    "Your request has been submitted.",
    "I've connected you with our team.",
    "You're now connected to a specialist.",
    "I'll connect you with a specialist right away.",
    "I am connecting you now.",
    "Let me transfer you to a colleague.",
    "A specialist will contact you shortly.",
    "Our sales team will reach out within 24 hours.",
    "The team has been notified.",
])
def test_premature_handoff_claims_are_removed(claim: str) -> None:
    final = finalize_handoff_reply(claim)
    assert claim not in final
    assert final == f"{HANDOFF_DEFAULT_LEAD_IN}\n\n{HANDOFF_NEXT_STEP}"


def test_useful_context_is_kept_and_next_step_appended() -> None:
    final = finalize_handoff_reply(MISLEADING_REPLY)
    assert "notified" not in final and "will contact you" not in final
    assert "Starter chatbot is ₹25,000 / $300" in final
    assert final.endswith(HANDOFF_NEXT_STEP)


def test_honest_reply_is_kept_and_function_is_idempotent() -> None:
    honest = "Enterprise pricing is custom, so a specialist needs to review your requirements."
    once = finalize_handoff_reply(honest)
    assert once.startswith(honest) and once.endswith(HANDOFF_NEXT_STEP)
    assert finalize_handoff_reply(once) == once
    assert "Request a Specialist" in HANDOFF_NEXT_STEP and "not sent" in HANDOFF_NEXT_STEP


# --------------------------------------------------------------------------------------------
# UI flow (AppTest, isolated temporary database)
# --------------------------------------------------------------------------------------------

@pytest.fixture
def escalated(isolated_db: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    """App after the customer asked for a human; the scripted model reply is misleading."""
    monkeypatch.setattr(BusinessAssistant, "generate_response",
                        lambda self, *a, **k: AssistantResponse(
                            reply=MISLEADING_REPLY, needs_human_handoff=True,
                            escalation_reason=REASON, intent="human_request",
                            conversation_summary="Customer wants to talk to a specialist."))
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.chat_input[0].set_value(REQUEST).run()
    return at


def _submit(at: AppTest, name: str, email: str) -> None:
    at.text_input(key="h_name").input(name)
    at.text_input(key="h_email").input(email)
    next(b for b in at.button if b.label == "Request a Specialist").click().run()


def test_escalation_alone_creates_no_handoff_record(escalated: AppTest) -> None:
    handoffs = db.get_all_handoff_requests()
    assert [h["user_name"] for h in handoffs] == ["Anita Rao"]   # seeded demo row only
    assert not escalated.exception


def test_escalation_opens_prefilled_form_with_clear_instruction(escalated: AppTest) -> None:
    assert escalated.text_area(key="h_question").value == REQUEST
    assert any(b.label == "Request a Specialist" and not b.disabled for b in escalated.button)
    assert any("not sent" in i.value and "Request a Specialist" in i.value for i in escalated.info)
    # The old button-like notice is gone.
    assert not any("Talk to a human specialist" in w.value for w in escalated.warning)


def test_displayed_and_stored_reply_explains_required_submission(escalated: AppTest) -> None:
    shown = escalated.chat_message[-1].markdown[0].value
    assert shown.endswith(HANDOFF_NEXT_STEP)
    assert "notified" not in shown and "will contact you" not in shown
    assert "₹25,000" in shown                                       # useful context kept
    stored = escalated.session_state["chat_messages"][-1]["content"]
    assert stored == shown


def test_escalation_activity_is_not_a_submitted_handoff(escalated: AppTest) -> None:
    escalation = next(a for a in db.get_recent_activities(10) if a["event_type"] == "Escalation Triggered")
    assert escalation["status"] == "Awaiting details"
    escalated.sidebar.radio[0].set_value("Admin Dashboard").run()
    escalated.text_input(key="admin_password_input").input(TEST_ADMIN_PASSWORD)
    next(b for b in escalated.button if b.label == "Log in").click().run()
    assert {m.label: m.value for m in escalated.metric}["Pending Handoffs"] == "1"  # demo only


def test_valid_submission_creates_exactly_one_record_with_reason_and_transcript(escalated: AppTest) -> None:
    _submit(escalated, "Meera Iyer", "meera@shopkart.example.com")
    handoffs = db.get_all_handoff_requests()
    assert len(handoffs) == 2
    h = handoffs[0]
    assert (h["user_name"], h["reason"], h["status"]) == ("Meera Iyer", REASON, "Pending")
    assert h["question"] == REQUEST
    assert h["conversation_summary"] == "Customer wants to talk to a specialist."
    transcript = parse_context(h["conversation_context"])["transcript"]
    assert {"role": "user", "content": REQUEST} in transcript
    assert any(m["role"] == "assistant" and m["content"].endswith(HANDOFF_NEXT_STEP) for m in transcript)
    assert any(h["reference_code"] in s.value for s in escalated.success)
    assert not any(b.label == "Request a Specialist" for b in escalated.button)  # form closed
    assert len(db.get_all_handoff_requests()) == 2                               # no duplicate


@pytest.mark.parametrize("name,email,error", [
    ("", "meera@shopkart.example.com", "name"),
    ("Meera Iyer", "", "email"),
    ("Meera Iyer", "not-an-email", "email"),
])
def test_invalid_details_create_no_record(escalated: AppTest, name: str, email: str, error: str) -> None:
    _submit(escalated, name, email)
    assert any(error in e.value for e in escalated.error)
    assert len(db.get_all_handoff_requests()) == 1
    assert any(b.label == "Request a Specialist" for b in escalated.button)      # form still open
