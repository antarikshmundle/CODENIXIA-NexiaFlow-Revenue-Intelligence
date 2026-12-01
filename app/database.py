"""SQLite persistence layer for the Business Growth Copilot.

Owns the database schema and every read/write against it, using only Python's built-in
`sqlite3` module. Each public function opens a short-lived connection, which keeps it safe
to call from Streamlit reruns (no connection is shared between threads).

Tables:
    leads             -- prospects captured from the quote/consultation flow
    activity_logs     -- audit trail of automation events (lead captured, status changed, ...)
    handoff_requests  -- questions escalated from the AI assistant to a human specialist
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import Config

LEAD_SCORES: tuple[str, ...] = ("Hot", "Warm", "Cold")
LEAD_STATUSES: tuple[str, ...] = ("New", "Contacted", "Qualified", "Closed")
HANDOFF_STATUSES: tuple[str, ...] = ("Pending", "In Progress", "Resolved")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    name                 TEXT NOT NULL,
    email                TEXT NOT NULL,
    company              TEXT,
    phone                TEXT,
    service_interest     TEXT NOT NULL,
    budget_range         TEXT,
    timeline             TEXT,
    requirement_details  TEXT,
    lead_score           TEXT NOT NULL CHECK (lead_score IN ('Hot', 'Warm', 'Cold')),
    qualification_reason TEXT,
    status               TEXT NOT NULL DEFAULT 'New',
    created_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id     INTEGER REFERENCES leads(id),
    event_type  TEXT NOT NULL,
    description TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'Success',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handoff_requests (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_name  TEXT NOT NULL,
    user_email TEXT NOT NULL,
    question   TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'Pending',
    created_at TEXT NOT NULL
);
"""


# --------------------------------------------------------------------------------------------
# Internal helpers
# --------------------------------------------------------------------------------------------

def _now_iso(offset: timedelta | None = None) -> str:
    """Return the current UTC time, optionally shifted by `offset`, as an ISO-8601 string."""
    moment = datetime.now(timezone.utc)
    if offset is not None:
        moment += offset
    return moment.isoformat(timespec="seconds")


def _get_connection() -> sqlite3.Connection:
    """Open a connection to the SQLite database, creating the `data/` directory if needed.

    Rows are returned as `sqlite3.Row`, which converts cleanly to `dict`. Callers use it as
    `with closing(_get_connection()) as conn, conn:` so the transaction commits on success,
    rolls back on error, and the connection is always closed.

    Returns:
        An open `sqlite3.Connection` with foreign keys enforced.
    """
    Config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(Config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _fetch_all(query: str, params: tuple[Any, ...] = ()) -> list[dict]:
    """Run a SELECT query and return the rows as plain dictionaries."""
    with closing(_get_connection()) as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def _validate_lead_score(lead_score: str) -> None:
    """Raise `ValueError` if `lead_score` is not one of `LEAD_SCORES`."""
    if lead_score not in LEAD_SCORES:
        raise ValueError(f"Invalid lead_score '{lead_score}'. Expected one of {LEAD_SCORES}.")


def _insert_lead_row(conn: sqlite3.Connection, lead: dict[str, Any]) -> int:
    """Insert one lead using an existing connection and return its id."""
    _validate_lead_score(lead["lead_score"])
    cursor = conn.execute(
        """
        INSERT INTO leads (
            name, email, company, phone, service_interest, budget_range, timeline,
            requirement_details, lead_score, qualification_reason, status, created_at
        ) VALUES (
            :name, :email, :company, :phone, :service_interest, :budget_range, :timeline,
            :requirement_details, :lead_score, :qualification_reason, :status, :created_at
        )
        """,
        lead,
    )
    return int(cursor.lastrowid)


def _insert_activity_row(
    conn: sqlite3.Connection,
    event_type: str,
    description: str,
    status: str,
    lead_id: int | None,
    created_at: str,
) -> int:
    """Insert one activity log entry using an existing connection and return its id."""
    cursor = conn.execute(
        """
        INSERT INTO activity_logs (lead_id, event_type, description, status, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (lead_id, event_type, description, status, created_at),
    )
    return int(cursor.lastrowid)


def _insert_handoff_row(
    conn: sqlite3.Connection, user_name: str, user_email: str, question: str, created_at: str
) -> int:
    """Insert one handoff request using an existing connection and return its id."""
    cursor = conn.execute(
        """
        INSERT INTO handoff_requests (user_name, user_email, question, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (user_name, user_email, question, created_at),
    )
    return int(cursor.lastrowid)


# --------------------------------------------------------------------------------------------
# Schema & seed data
# --------------------------------------------------------------------------------------------

def init_db() -> None:
    """Create all tables if they do not already exist. Safe to call on every startup."""
    with closing(_get_connection()) as conn, conn:
        conn.executescript(_SCHEMA)


def seed_demo_data_if_empty() -> bool:
    """Insert demo leads, activity logs and a handoff request if the `leads` table is empty.

    Seeds 3 leads (one Hot, one Warm, one Cold), 5 activity log entries and 1 handoff request
    in a single transaction, so the Admin Dashboard looks populated out-of-the-box. Existing
    data is never modified.

    Returns:
        True if demo data was inserted, False if leads already existed.
    """
    with closing(_get_connection()) as conn, conn:
        if conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] > 0:
            return False

        hot_id = _insert_lead_row(conn, {
            "name": "Priya Sharma",
            "email": "priya.sharma@urbancart.example.com",
            "company": "UrbanCart Retail Pvt. Ltd.",
            "phone": "+91 98765 43210",
            "service_interest": "AI Customer Support Chatbots",
            "budget_range": "₹50,000 – ₹1,00,000",
            "timeline": "Immediately (within 2 weeks)",
            "requirement_details": (
                "Handling ~1,500 customer queries a month by email and website chat. Need a "
                "chatbot trained on our return/shipping policies with HubSpot CRM sync."
            ),
            "lead_score": "Hot",
            "qualification_reason": (
                "Budget matches the Chatbot Growth tier (₹60,000), immediate timeline, and a "
                "clearly defined use case on a supported integration (HubSpot)."
            ),
            "status": "Contacted",
            "created_at": _now_iso(timedelta(days=-3)),
        })
        warm_id = _insert_lead_row(conn, {
            "name": "Daniel Mehta",
            "email": "daniel.mehta@brightpath-logistics.example.com",
            "company": "BrightPath Logistics",
            "phone": "+91 99887 66554",
            "service_interest": "Workflow & CRM Automation",
            "budget_range": "₹20,000 – ₹50,000",
            "timeline": "Next month",
            "requirement_details": (
                "Evaluating options to automate lead routing and follow-up emails between "
                "Google Workspace and Slack. Comparing a few vendors."
            ),
            "lead_score": "Warm",
            "qualification_reason": (
                "Budget fits the Workflow Starter/Growth tiers and tools are supported, but "
                "still comparing vendors with a next-month timeline."
            ),
            "status": "New",
            "created_at": _now_iso(timedelta(days=-1)),
        })
        cold_id = _insert_lead_row(conn, {
            "name": "Sam Lee",
            "email": "sam.lee@example.com",
            "company": "",
            "phone": "",
            "service_interest": "Custom LLM & Document Intelligence",
            "budget_range": "Under ₹10,000",
            "timeline": "Just browsing",
            "requirement_details": "Curious what AI could do for a small personal side project.",
            "lead_score": "Cold",
            "qualification_reason": (
                "Budget is well below the ₹75,000 starting price, no company context, and no "
                "defined timeline."
            ),
            "status": "New",
            "created_at": _now_iso(timedelta(hours=-6)),
        })

        activities: list[tuple[str, str, str, int | None, timedelta]] = [
            ("Lead Captured", "New Hot lead captured: Priya Sharma (UrbanCart Retail).",
             "Success", hot_id, timedelta(days=-3)),
            ("Status Changed", "Lead #%d status changed from 'New' to 'Contacted'." % hot_id,
             "Success", hot_id, timedelta(days=-2)),
            ("Lead Captured", "New Warm lead captured: Daniel Mehta (BrightPath Logistics).",
             "Success", warm_id, timedelta(days=-1)),
            ("Lead Captured", "New Cold lead captured: Sam Lee.",
             "Success", cold_id, timedelta(hours=-6)),
            ("Handoff Requested", "Question escalated to a human specialist: on-premise "
             "deployment enquiry.", "Success", None, timedelta(hours=-2)),
        ]
        for event_type, description, status, lead_id, offset in activities:
            _insert_activity_row(conn, event_type, description, status, lead_id, _now_iso(offset))

        _insert_handoff_row(
            conn,
            user_name="Anita Rao",
            user_email="anita.rao@medisure.example.com",
            question=(
                "Can NexiaFlow deploy the document intelligence solution on-premise on our own "
                "servers for compliance reasons? What would that cost?"
            ),
            created_at=_now_iso(timedelta(hours=-2)),
        )
    return True


# --------------------------------------------------------------------------------------------
# Leads
# --------------------------------------------------------------------------------------------

def insert_lead(
    name: str,
    email: str,
    company: str,
    phone: str,
    service_interest: str,
    budget_range: str,
    timeline: str,
    requirement_details: str,
    lead_score: str,
    qualification_reason: str,
    status: str = "New",
) -> int:
    """Insert a new lead.

    Args:
        name, email, company, phone: Contact details of the prospect.
        service_interest: Service the prospect is interested in.
        budget_range, timeline, requirement_details: Qualification inputs.
        lead_score: One of 'Hot', 'Warm', 'Cold'.
        qualification_reason: Short explanation of the score.
        status: Pipeline status, defaults to 'New'.

    Returns:
        The id of the new lead.

    Raises:
        ValueError: If `lead_score` is not 'Hot', 'Warm' or 'Cold'.
    """
    with closing(_get_connection()) as conn, conn:
        return _insert_lead_row(conn, {
            "name": name,
            "email": email,
            "company": company,
            "phone": phone,
            "service_interest": service_interest,
            "budget_range": budget_range,
            "timeline": timeline,
            "requirement_details": requirement_details,
            "lead_score": lead_score,
            "qualification_reason": qualification_reason,
            "status": status,
            "created_at": _now_iso(),
        })


def get_all_leads() -> list[dict]:
    """Return all leads as dictionaries, newest first (ordered by id DESC)."""
    return _fetch_all("SELECT * FROM leads ORDER BY id DESC")


def update_lead_status(lead_id: int, new_status: str) -> bool:
    """Update a lead's pipeline status (e.g. 'New', 'Contacted', 'Qualified', 'Closed').

    Args:
        lead_id: Id of the lead to update.
        new_status: The new status value.

    Returns:
        True if a lead was updated, False if no lead has that id.
    """
    with closing(_get_connection()) as conn, conn:
        cursor = conn.execute("UPDATE leads SET status = ? WHERE id = ?", (new_status, lead_id))
        return cursor.rowcount > 0


# --------------------------------------------------------------------------------------------
# Activity logs
# --------------------------------------------------------------------------------------------

def log_activity(
    event_type: str,
    description: str,
    status: str = "Success",
    lead_id: int | None = None,
) -> int:
    """Record an automation/audit event, optionally linked to a lead.

    Args:
        event_type: Short category, e.g. 'Lead Captured' or 'Status Changed'.
        description: Human-readable details of the event.
        status: Outcome of the event, defaults to 'Success'.
        lead_id: Related lead id, or None for system-level events.

    Returns:
        The id of the new activity log entry.
    """
    with closing(_get_connection()) as conn, conn:
        return _insert_activity_row(conn, event_type, description, status, lead_id, _now_iso())


def get_recent_activities(limit: int = 20) -> list[dict]:
    """Return up to `limit` activity log entries, newest first (ordered by id DESC)."""
    return _fetch_all("SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,))


# --------------------------------------------------------------------------------------------
# Human handoff requests
# --------------------------------------------------------------------------------------------

def insert_handoff_request(user_name: str, user_email: str, question: str) -> int:
    """Store a question escalated to a human specialist.

    Args:
        user_name: Name of the person asking.
        user_email: Email address for the specialist's reply.
        question: The question that could not be answered automatically.

    Returns:
        The id of the new handoff request (status defaults to 'Pending').
    """
    with closing(_get_connection()) as conn, conn:
        return _insert_handoff_row(conn, user_name, user_email, question, _now_iso())


def get_all_handoff_requests() -> list[dict]:
    """Return all handoff requests, newest first (ordered by id DESC)."""
    return _fetch_all("SELECT * FROM handoff_requests ORDER BY id DESC")


def update_handoff_status(handoff_id: int, new_status: str) -> bool:
    """Update the status of a human handoff request.

    Args:
        handoff_id: Id of the handoff request to update.
        new_status: One of 'Pending', 'In Progress', 'Resolved'.

    Returns:
        True if a request was updated, False if no request has that id.

    Raises:
        ValueError: If `new_status` is not a valid handoff status.
    """
    if new_status not in HANDOFF_STATUSES:
        raise ValueError(f"Invalid handoff status '{new_status}'. Expected one of {HANDOFF_STATUSES}.")
    with closing(_get_connection()) as conn, conn:
        cursor = conn.execute(
            "UPDATE handoff_requests SET status = ? WHERE id = ?", (new_status, handoff_id)
        )
        return cursor.rowcount > 0
