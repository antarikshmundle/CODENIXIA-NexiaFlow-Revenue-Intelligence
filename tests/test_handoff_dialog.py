"""Specialist request dialog (st.dialog) and chat-transcript transparency on the quote form."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from app import database as db
from app import main
from app.agent import AssistantResponse, BusinessAssistant
from app.conversation import LeadDetails, parse_context
from tests.conftest import MAIN_SCRIPT

REQUEST = "Please connect me to a human specialist."


def _dialog_contents(at: AppTest) -> tuple[str | None, list[str]]:
    """Title of the open dialog and the labels of the widgets inside it (None if no dialog)."""
    def walk(node, inside):
        for child in getattr(node, "children", {}).values():
            proto = getattr(child, "proto", None)
            is_dialog = False
            if type(child).__name__ == "Block" and proto is not None:
                try:
                    is_dialog = proto.WhichOneof("type") == "dialog"
                except ValueError:
                    is_dialog = False
            if is_dialog:
                found["title"] = proto.dialog.title
            if inside or is_dialog:
                label = getattr(child, "label", None)
                if label:
                    found["labels"].append(label)
            walk(child, inside or is_dialog)
    found: dict = {"title": None, "labels": []}
    walk(at._tree, False)
    return found["title"], found["labels"]


@pytest.fixture
def escalated(isolated_db: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setattr(BusinessAssistant, "generate_response",
                        lambda self, *a, **k: AssistantResponse(
                            reply="A specialist can help with that.", needs_human_handoff=True,
                            escalation_reason="Customer asked for a human", intent="human_request",
                            conversation_summary="Wants a specialist."))
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.chat_input[0].set_value(REQUEST).run()
    return at


def test_handoff_opens_automatically_in_a_dialog_with_prefill(escalated: AppTest) -> None:
    title, labels = _dialog_contents(escalated)
    assert title == "🙋 Talk to a human specialist"
    assert {"Your Name *", "Work Email *", "Question / Project Details *",
            "Request a Specialist", "Cancel"} <= set(labels)
    assert escalated.text_area(key="h_question").value == REQUEST


def test_talk_to_human_button_opens_the_dialog(isolated_db: Path) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    assert _dialog_contents(at)[0] is None
    at.button(key="btn_talk_human").click().run()
    assert _dialog_contents(at)[0] == "🙋 Talk to a human specialist"


@pytest.mark.parametrize("name,email", [("", "a@b.example.com"), ("Meera", "nope")])
def test_dialog_validation_keeps_dialog_open_and_stores_nothing(escalated: AppTest, name, email) -> None:
    escalated.text_input(key="h_name").input(name)
    escalated.text_input(key="h_email").input(email)
    next(b for b in escalated.button if b.label == "Request a Specialist").click().run()
    assert escalated.error and _dialog_contents(escalated)[0] is not None
    assert len(db.get_all_handoff_requests()) == 1          # demo row only


def test_dialog_cancel_closes_and_stores_nothing(escalated: AppTest) -> None:
    next(b for b in escalated.button if b.label == "Cancel").click().run()
    assert _dialog_contents(escalated)[0] is None
    assert escalated.session_state["show_handoff_form"] is False
    assert len(db.get_all_handoff_requests()) == 1


def test_dismissing_the_dialog_closes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The × / Esc dismissal callback (not clickable in AppTest) closes the handoff."""
    state = {main.SHOW_HANDOFF_KEY: True}
    monkeypatch.setattr(main.st, "session_state", state)
    main._dismiss_handoff()
    assert state[main.SHOW_HANDOFF_KEY] is False


def test_successful_dialog_submission_creates_exactly_one_record(escalated: AppTest) -> None:
    escalated.text_input(key="h_name").input("Meera Iyer")
    escalated.text_input(key="h_email").input("meera@shopkart.example.com")
    next(b for b in escalated.button if b.label == "Request a Specialist").click().run()
    handoffs = db.get_all_handoff_requests()
    assert len(handoffs) == 2 and _dialog_contents(escalated)[0] is None
    h = handoffs[0]
    assert (h["user_name"], h["reason"], h["question"]) == ("Meera Iyer", "Customer asked for a human", REQUEST)
    assert {"role": "user", "content": REQUEST} in parse_context(h["conversation_context"])["transcript"]
    assert any(h["reference_code"] in s.value for s in escalated.success)


def test_inline_fallback_without_dialog_support() -> None:
    assert main._make_handoff_renderer(SimpleNamespace()) is main._render_handoff_form

    calls = []

    def old_dialog(title, **kwargs):
        if kwargs:
            raise TypeError("unexpected keyword")
        calls.append(title)
        return lambda fn: ("wrapped", fn)

    assert main._make_handoff_renderer(SimpleNamespace(dialog=old_dialog)) == \
        ("wrapped", main._render_handoff_form)
    assert calls == ["🙋 Talk to a human specialist"]


# --------------------------------------------------------------------------------------------
# Transcript transparency
# --------------------------------------------------------------------------------------------

def test_chat_prefilled_quote_explains_transcript_storage(isolated_db, monkeypatch) -> None:
    monkeypatch.setattr(BusinessAssistant, "generate_response",
                        lambda self, *a, **k: AssistantResponse(
                            reply="Sure!", intent="buying_interest",
                            details=LeadDetails(service_interest="AI Customer Support Chatbots")))
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.chat_input[0].set_value("We need a support chatbot").run()
    at.button(key="btn_chat_to_quote").click().run()
    notice = " ".join(i.value for i in at.info)
    assert "copy of your chat" in notice and "saved with your request" in notice
    assert "database" not in notice.lower() and "conversation_context" not in notice


def test_plain_quote_form_has_no_transcript_notice(isolated_db) -> None:
    at = AppTest.from_file(MAIN_SCRIPT, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Get a Quote / Consultation").run()
    assert not any("copy of your chat" in i.value for i in at.info)
