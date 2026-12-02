"""Lead automation: validate → score → store (atomic) → notify → log, plus approved follow-ups.

`process_new_lead()` pipeline:
    1. Validate every field server-side (`app.validation.LeadSubmission`).
    2. Score with the explainable heuristic (`app.scorer.LeadScorer`, single source of truth).
    3. Store the lead AND its "Lead Captured"/"Lead Qualified" activity entries in one
       transaction (`database.create_lead`). An identical submission from the same email within
       10 minutes returns the existing lead instead of creating a duplicate.
    4. Once the lead is committed, emails and their log entries are best-effort: a failure
       there is recorded but can never undo the lead or make the UI claim it was not saved.
    5. Return an `AutomationResult`.

`send_followup_email()` sends an owner-APPROVED follow-up draft. Nothing is ever sent
automatically: drafts must be approved first, and `claim_followup_send()` guarantees a draft is
sent at most once even if the button is clicked twice.

Audience separation: tiers and point breakdowns appear only in the owner alert and the Admin
Dashboard — never in customer emails or customer-facing pages.
"""

from __future__ import annotations

import logging
import smtplib
import sqlite3
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid

from pydantic import ValidationError

from app import database as db
from app.config import Config, is_real_value
from app.qualifier import LeadQualification
from app.scorer import LeadScorer, ScoreBreakdown
from app.validation import LeadSubmission, error_messages, is_valid_email

logger = logging.getLogger(__name__)

SMTP_TIMEOUT_SECONDS = 10
PLACEHOLDER_SMTP_VALUES: frozenset[str] = frozenset({"your_email@gmail.com", "your_app_password_here"})

EMAIL_SENT = "Sent"
EMAIL_SKIPPED = "Skipped (SMTP unconfigured)"
EMAIL_FAILED = "Failed"
EMAIL_NOT_RESENT = "Not re-sent (duplicate submission)"

SCORING_AI = "AI (Gemini)"                # kept for backward compatibility; unused
SCORING_FALLBACK = "Rule-based fallback"  # kept for backward compatibility; unused
SCORING_HEURISTIC = "Explainable Heuristic Rubric (100-pt)"
DEFAULT_FOLLOWUP_SUBJECT = "Following up on your enquiry – NexiaFlow Solutions"


class LeadValidationError(ValueError):
    """Raised when a submission fails server-side validation (nothing is stored)."""

    def __init__(self, messages: list[str]) -> None:
        super().__init__("; ".join(messages))
        self.messages = messages


@dataclass(frozen=True)
class AutomationResult:
    """Outcome of `process_new_lead`.

    Customer-safe: `reference_code`, `duplicate` and the email statuses. Internal (admin only):
    `qualification`, `score_breakdown`, `summary_message`.
    """

    lead_id: int
    qualification: LeadQualification
    owner_email_status: str
    customer_email_status: str
    summary_message: str
    scoring_method: str = SCORING_HEURISTIC
    score_breakdown: ScoreBreakdown | None = None
    reference_code: str = ""
    duplicate: bool = False


# --------------------------------------------------------------------------------------------
# Email helpers
# --------------------------------------------------------------------------------------------

def is_smtp_configured() -> bool:
    """True only if SMTP server, sender email and password are real (non-placeholder) values."""
    values = (Config.SMTP_SERVER, Config.SMTP_EMAIL, Config.SMTP_PASSWORD)
    return all(is_real_value(v) and v.strip() not in PLACEHOLDER_SMTP_VALUES for v in values)


def send_email(to_email: str, subject: str, body: str, message_id: str = "") -> tuple[bool, str]:
    """Send a plain-text email over SMTP + STARTTLS.

    Args:
        message_id: Optional Message-ID header (used for follow-ups so an admin can find the
            exact email in the sender's mailbox if the delivery outcome is uncertain).

    Returns:
        (True, "Sent") or (False, "Failed: <ErrorType>"). Only the error type is reported,
        so credentials or server messages never leak into logs or the UI.
    """
    if not is_valid_email(to_email):
        return False, f"{EMAIL_FAILED}: InvalidRecipient"
    try:
        message = EmailMessage()
        message["From"] = f"NexiaFlow Solutions <{Config.SMTP_EMAIL}>"
        message["To"] = to_email
        message["Subject"] = subject
        if message_id:
            message["Message-ID"] = message_id
        message.set_content(body)
        with smtplib.SMTP(Config.SMTP_SERVER, Config.SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(Config.SMTP_EMAIL, Config.SMTP_PASSWORD)
            server.send_message(message)
        return True, EMAIL_SENT
    except Exception as exc:  # connection, auth, header or send errors
        logger.warning("Email delivery failed: %s", type(exc).__name__)
        return False, f"{EMAIL_FAILED}: {type(exc).__name__}"


def send_owner_lead_alert(reference: str, lead_data: dict,
                          breakdown: ScoreBreakdown) -> tuple[bool, str]:
    """Email the owner an internal alert (includes tier and heuristic breakdown)."""
    badge = f"[{breakdown.lead_score.upper()}]"
    recipient = Config.OWNER_NOTIFY_EMAIL.strip() if is_real_value(Config.OWNER_NOTIFY_EMAIL) \
        else Config.SMTP_EMAIL
    subject = f"{badge} New lead {reference}: {lead_data['name']} – {lead_data['service_interest']}"
    factors = "\n".join(f"  - {f}" for f in breakdown.factors + breakdown.gates)
    body = f"""New lead captured by NexiaFlow AI.

Reference:        {reference}
Priority:         {badge} {breakdown.total_score}/100 (heuristic triage score, not a probability)

Name:             {lead_data['name']}
Company:          {lead_data.get('company') or 'Not provided'}
Email:            {lead_data['email']}
Phone:            {lead_data.get('phone') or 'Not provided'}
Service:          {lead_data['service_interest']}
Budget:           {lead_data.get('budget_range') or 'Not provided'}
Timeline:         {lead_data.get('timeline') or 'Not provided'}

Requirements:
{lead_data['requirement_details']}

Qualification breakdown:
{factors}

Review the lead, generate a proposal and approve any follow-up in the Admin Dashboard.
"""
    return send_email(recipient, subject, body)


def send_customer_acknowledgement(reference: str, lead_data: dict) -> tuple[bool, str]:
    """Email the customer a confirmation (no internal scoring information)."""
    subject = f"We've received your enquiry – NexiaFlow Solutions ({reference})"
    body = f"""Hi {lead_data['name']},

Thank you for contacting NexiaFlow Solutions. We have received your enquiry.

Reference:           {reference}
Service of interest: {lead_data['service_interest']}
Target timeline:     {lead_data.get('timeline') or 'Not specified'}

A NexiaFlow specialist will review your requirements and reply within 24 hours on business
days (Monday–Friday, 9:00 AM – 6:00 PM IST).

If you have any questions in the meantime, contact support@nexiaflow.example.com and quote
reference {reference}.

Best regards,
The NexiaFlow Solutions Team
"""
    return send_email(lead_data["email"], subject, body)


def _safe_log(event_type: str, description: str, status: str = "Success",
              lead_id: int | None = None) -> None:
    """Best-effort activity log used AFTER the lead is committed: never raises."""
    try:
        db.log_activity(event_type, description, status=status, lead_id=lead_id)
    except sqlite3.Error as exc:
        logger.warning("Could not write activity log (%s): %s", event_type, type(exc).__name__)


# --------------------------------------------------------------------------------------------
# Lead pipeline
# --------------------------------------------------------------------------------------------

def process_new_lead(
    name: str,
    email: str,
    company: str,
    phone: str,
    service_interest: str,
    budget_range: str,
    timeline: str,
    requirement_details: str,
    conversation_context: str = "",
    conversation_summary: str = "",
    source: str = "form",
) -> AutomationResult:
    """Validate, score, atomically store and notify for a new lead.

    Raises:
        LeadValidationError: Input is invalid (nothing stored).
        sqlite3.Error: The lead could not be stored (nothing stored — the transaction rolled
            back). Any error after the commit is logged, never raised.
    """
    try:
        lead_in = LeadSubmission(
            name=name, email=email, company=company, phone=phone,
            service_interest=service_interest, budget_range=budget_range, timeline=timeline,
            requirement_details=requirement_details)
    except ValidationError as exc:
        raise LeadValidationError(error_messages(exc)) from exc

    lead_data = lead_in.model_dump()
    breakdown = LeadScorer().score_lead(
        lead_in.name, lead_in.company, lead_in.service_interest, lead_in.budget_range,
        lead_in.timeline, lead_in.requirement_details)
    qualification = LeadQualification(lead_score=breakdown.lead_score,
                                      qualification_reason=breakdown.summary_reason)

    lead_id, reference, created = db.create_lead(
        {**lead_data,
         "lead_score": breakdown.lead_score, "qualification_reason": breakdown.summary_reason,
         "score_total": breakdown.total_score, "scoring_version": breakdown.scoring_version,
         "conversation_context": conversation_context,
         "conversation_summary": conversation_summary[:600],
         "source": source if source in db.LEAD_SOURCES else "form",
         "status": "New"},
        activities=[
            ("Lead Captured", f"Lead {{ref}} captured via {source}: {lead_in.name} "
                              f"({lead_in.company or 'no company'}) – {lead_in.service_interest}."),
            ("Lead Qualified", f"Scored {breakdown.lead_score}: {breakdown.summary_reason}"),
        ],
    )

    if not created:
        owner_status = customer_status = EMAIL_NOT_RESENT
        _safe_log("Duplicate Submission",
                  f"Identical submission for lead {reference} ignored (no new lead, no emails).",
                  status="Skipped", lead_id=lead_id)
    elif not is_smtp_configured():
        owner_status = customer_status = EMAIL_SKIPPED
        _safe_log("Email Notification",
                  "Owner alert and customer acknowledgement not sent: SMTP is not configured.",
                  status="Skipped", lead_id=lead_id)
    else:
        owner_ok, owner_detail = send_owner_lead_alert(reference, lead_data, breakdown)
        _safe_log("Email Notification", f"Owner lead alert: {owner_detail}.",
                  status="Success" if owner_ok else "Failed", lead_id=lead_id)
        customer_ok, customer_detail = send_customer_acknowledgement(reference, lead_data)
        _safe_log("Email Notification", f"Customer acknowledgement: {customer_detail}.",
                  status="Success" if customer_ok else "Failed", lead_id=lead_id)
        owner_status = EMAIL_SENT if owner_ok else EMAIL_FAILED
        customer_status = EMAIL_SENT if customer_ok else EMAIL_FAILED

    summary = (f"Lead {reference} {'stored' if created else 'already existed'}; scored "
               f"{breakdown.lead_score} ({breakdown.total_score}/100). Owner alert: "
               f"{owner_status}. Customer acknowledgement: {customer_status}.")
    return AutomationResult(
        lead_id=lead_id, qualification=qualification, owner_email_status=owner_status,
        customer_email_status=customer_status, summary_message=summary,
        score_breakdown=breakdown, reference_code=reference, duplicate=not created,
    )


# --------------------------------------------------------------------------------------------
# Owner-approved follow-up emails
# --------------------------------------------------------------------------------------------

def split_followup(draft: str) -> tuple[str, str]:
    """Split a stored draft "Subject: ...\\n\\nbody" into (subject, body)."""
    text = (draft or "").strip()
    first, _, rest = text.partition("\n")
    if first.lower().startswith("subject:"):
        subject = first[len("subject:"):].strip() or DEFAULT_FOLLOWUP_SUBJECT
        return " ".join(subject.split()), rest.strip()
    return DEFAULT_FOLLOWUP_SUBJECT, text


def send_followup_email(lead_id: int) -> tuple[bool, str]:
    """Send an owner-approved follow-up draft to the lead. Never sends without approval.

    Returns:
        (sent, message for the admin). The follow-up status and activity log are updated
        to reflect exactly what happened.
    """
    lead = db.get_lead(lead_id)
    if lead is None:
        return False, "Lead not found."
    if not is_smtp_configured():
        return False, ("Email delivery is not configured (SMTP settings missing). The approved "
                       "draft is saved; nothing was sent.")
    status = lead.get("followup_status")
    if status == "Sending":
        return False, "This follow-up is already being sent; nothing was sent again."
    if status == "Needs Review":
        return False, ("The previous send attempt has an unknown outcome. Resolve the manual "
                       "review first; nothing was sent.")
    if status != "Approved":
        return False, "Approve the follow-up draft before sending."
    if not is_valid_email(lead.get("email") or ""):
        return False, "The lead's email address is invalid; nothing was sent."
    subject, body = split_followup(lead.get("followup_draft") or "")
    if not body:
        return False, "The follow-up draft is empty; nothing was sent."
    message_id = make_msgid(domain="nexiaflow.example.com")
    if not db.claim_followup_send(lead_id, message_id):
        return False, "This follow-up is already being sent or is no longer approved."

    # From here until the final status is written the outcome is uncertain. If the app stops
    # in this window the lead stays 'Sending' and is recovered via manual review, never resent.
    ok, detail = send_email(lead["email"], subject, body, message_id)
    try:
        db.update_followup_status(lead_id, "Approved & Sent" if ok else "Send Failed")
    except sqlite3.Error as exc:
        logger.warning("Could not update follow-up status: %s", type(exc).__name__)
    _safe_log("Follow-up Email", f"Approved follow-up to lead #{lead_id}: {detail}.",
              status="Success" if ok else "Failed", lead_id=lead_id)
    return ok, ("Follow-up email sent." if ok else
                f"Sending failed ({detail}). The draft is kept; re-approve to retry.")


def recover_stale_followup(lead_id: int) -> tuple[bool, str]:
    """Admin recovery for a follow-up stuck in 'Sending' after a crash. Never resends.

    Only a STALE send (older than `db.FOLLOWUP_SEND_STALE_AFTER`) can be recovered; it moves to
    'Needs Review' because the email may already have been delivered.
    """
    lead = db.get_lead(lead_id)
    if lead is None:
        return False, "Lead not found."
    if lead.get("followup_status") != "Sending":
        return False, "This follow-up is not stuck in 'Sending'."
    if not db.is_followup_send_stale(lead):
        return False, "This send started recently and may still be in progress. Try again later."
    if not db.mark_stale_followup_for_review(lead_id):
        return False, "The follow-up status changed in the meantime; nothing was modified."
    _safe_log("Follow-up Recovery",
              f"Stale send (started {lead.get('followup_sending_at') or 'unknown'}, Message-ID "
              f"{lead.get('followup_message_id') or 'unknown'}) marked for manual review; "
              "not resent.", status="Pending", lead_id=lead_id)
    return True, ("Marked for manual review. The email was NOT resent. Check the sender's Sent "
                  "folder for the Message-ID shown, then record the outcome.")


def resolve_followup_review(lead_id: int, delivered: bool) -> tuple[bool, str]:
    """Record the admin's verified outcome for a follow-up in 'Needs Review'."""
    if not db.resolve_followup_review(lead_id, delivered):
        return False, "This follow-up is not awaiting manual review."
    _safe_log("Follow-up Review Resolved",
              "Admin confirmed the email WAS delivered." if delivered else
              "Admin confirmed the email was NOT delivered; re-approval required before resending.",
              status="Success", lead_id=lead_id)
    return True, ("Recorded as sent." if delivered else
                  "Recorded as not delivered. Re-approve the draft if you want to send it.")
