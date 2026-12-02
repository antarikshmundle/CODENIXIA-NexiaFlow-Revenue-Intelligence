"""SQLite persistence layer for NexiaFlow AI.

Owns the schema and every read/write, using only Python's built-in `sqlite3`. Each public
function opens a short-lived connection (safe across Streamlit reruns and threads). All SQL
uses bound parameters; the only interpolated identifiers are the constant table/column names
in `_COLUMN_MIGRATIONS`.

Tables:
    leads             prospects from the quote form or chat-to-quote flow
    activity_logs     audit trail of automation events
    handoff_requests  questions escalated to a human specialist

Schema evolution is additive and repeatable: `init_db()` creates missing tables, then adds
missing columns (`_ensure_column`, checked with PRAGMA table_info). Existing rows are never
modified or deleted by a migration.

Reliability:
    * `create_lead()` stores the lead and its required activity entries in ONE transaction
      (BEGIN IMMEDIATE), so a lead is never half-saved, and detects an identical submission
      from the same email within `DUPLICATE_WINDOW` instead of storing it twice.
    * Follow-up emails move through explicit statuses; `claim_followup_send()` atomically
      moves 'Approved' -> 'Sending', so a double click can never send twice.
"""

from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import Config
from app.scorer import LeadScorer

LEAD_SCORES: tuple[str, ...] = ("Hot", "Warm", "Cold")
LEAD_STATUSES: tuple[str, ...] = ("New", "Contacted", "Qualified", "Closed")
HANDOFF_STATUSES: tuple[str, ...] = ("Pending", "In Progress", "Resolved")
FOLLOWUP_STATUSES: tuple[str, ...] = (
    "Not Generated", "Draft Ready", "Approved", "Sending", "Approved & Sent", "Send Failed",
)
LEAD_SOURCES: tuple[str, ...] = ("form", "chat")
DUPLICATE_WINDOW = timedelta(minutes=10)
_REF_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I confusion

# Columns added after the original schema: (table, column, definition). Repeatable.
_COLUMN_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("leads", "conversation_context", "TEXT DEFAULT ''"),
    ("leads", "proposal_draft", "TEXT DEFAULT ''"),
    ("leads", "followup_draft", "TEXT DEFAULT ''"),
    ("leads", "followup_status", "TEXT DEFAULT 'Not Generated'"),
    ("leads", "reference_code", "TEXT DEFAULT ''"),
    ("leads", "score_total", "INTEGER"),
    ("leads", "scoring_version", "TEXT DEFAULT ''"),
    ("leads", "conversation_summary", "TEXT DEFAULT ''"),
    ("leads", "source", "TEXT DEFAULT 'form'"),
    ("handoff_requests", "conversation_summary", "TEXT DEFAULT ''"),
    ("handoff_requests", "conversation_context", "TEXT DEFAULT ''"),
    ("handoff_requests", "reason", "TEXT DEFAULT ''"),
    ("handoff_requests", "lead_id", "INTEGER REFERENCES leads(id)"),
    ("handoff_requests", "reference_code", "TEXT DEFAULT ''"),
)

_LEAD_EXTENDED_DEFAULTS: dict[str, Any] = {
    "status": "New",
    "conversation_context": "",
    "proposal_draft": "",
    "followup_draft": "",
    "followup_status": "Not Generated",
    "reference_code": "",
    "score_total": None,
    "scoring_version": "",
    "conversation_summary": "",
    "source": "form",
}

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

_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_leads_email_created ON leads(email, created_at);
CREATE INDEX IF NOT EXISTS idx_activity_lead ON activity_logs(lead_id);
"""


# --------------------------------------------------------------------------------------------
# Internal helpers
# --------------------------------------------------------------------------------------------

def _now_iso(offset: timedelta | None = None) -> str:
    """Current UTC time (optionally shifted) as an ISO-8601 string."""
    moment = datetime.now(timezone.utc)
    if offset is not None:
        moment += offset
    return moment.isoformat(timespec="seconds")


def new_reference_code(prefix: str = "NXF") -> str:
    """Random, non-sequential public reference such as 'NXF-7K2P9QXM'."""
    return f"{prefix}-" + "".join(secrets.choice(_REF_ALPHABET) for _ in range(8))


def _get_connection() -> sqlite3.Connection:
    """Open a connection (creating `data/` if needed) with dict-like rows and FKs enforced."""
    Config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(Config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _transaction(immediate: bool = False) -> Iterator[sqlite3.Connection]:
    """Explicit transaction: commit on success, roll back on any error, always close.

    `immediate=True` takes the write lock up front (BEGIN IMMEDIATE), so check-then-insert
    logic (duplicate detection) cannot race with a concurrent identical submission.
    """
    conn = _get_connection()
    conn.isolation_level = None  # manual transaction control
    try:
        conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _fetch_all(query: str, params: tuple[Any, ...] = ()) -> list[dict]:
    """Run a SELECT and return rows as plain dictionaries."""
    with closing(_get_connection()) as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def _fetch_one(query: str, params: tuple[Any, ...] = ()) -> dict | None:
    """Run a SELECT and return the first row as a dictionary, or None."""
    rows = _fetch_all(query, params)
    return rows[0] if rows else None


def _ensure_column(conn: sqlite3.Connection, table_name: str, column_name: str,
                   column_def: str) -> bool:
    """Add a column if missing (idempotent). Only called with constant names.

    Returns:
        True if the column was added, False if it already existed.
    """
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})")}
    if column_name in existing:
        return False
    conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}")
    return True


def _validate(value: str, allowed: tuple[str, ...], label: str) -> None:
    """Raise ValueError if `value` is not one of `allowed`."""
    if value not in allowed:
        raise ValueError(f"Invalid {label} '{value}'. Expected one of {allowed}.")


def _insert_lead_row(conn: sqlite3.Connection, lead: dict[str, Any]) -> int:
    """Insert one lead with an existing connection; missing extended fields get defaults."""
    row = {**_LEAD_EXTENDED_DEFAULTS, **lead}
    _validate(row["lead_score"], LEAD_SCORES, "lead_score")
    _validate(row["followup_status"], FOLLOWUP_STATUSES, "followup_status")
    _validate(row["status"], LEAD_STATUSES, "lead status")
    cursor = conn.execute(
        """
        INSERT INTO leads (
            name, email, company, phone, service_interest, budget_range, timeline,
            requirement_details, lead_score, qualification_reason, status, created_at,
            conversation_context, proposal_draft, followup_draft, followup_status,
            reference_code, score_total, scoring_version, conversation_summary, source
        ) VALUES (
            :name, :email, :company, :phone, :service_interest, :budget_range, :timeline,
            :requirement_details, :lead_score, :qualification_reason, :status, :created_at,
            :conversation_context, :proposal_draft, :followup_draft, :followup_status,
            :reference_code, :score_total, :scoring_version, :conversation_summary, :source
        )
        """,
        row,
    )
    return int(cursor.lastrowid)


def _insert_activity_row(conn: sqlite3.Connection, event_type: str, description: str,
                         status: str, lead_id: int | None, created_at: str) -> int:
    """Insert one activity log entry with an existing connection."""
    cursor = conn.execute(
        "INSERT INTO activity_logs (lead_id, event_type, description, status, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (lead_id, event_type, description, status, created_at),
    )
    return int(cursor.lastrowid)


def _insert_handoff_row(conn: sqlite3.Connection, user_name: str, user_email: str,
                        question: str, created_at: str, conversation_summary: str = "",
                        conversation_context: str = "", reason: str = "",
                        lead_id: int | None = None, reference_code: str = "") -> int:
    """Insert one handoff request with an existing connection."""
    cursor = conn.execute(
        """
        INSERT INTO handoff_requests (user_name, user_email, question, created_at,
            conversation_summary, conversation_context, reason, lead_id, reference_code)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_name, user_email, question, created_at, conversation_summary,
         conversation_context, reason, lead_id, reference_code or new_reference_code("HND")),
    )
    return int(cursor.lastrowid)


# --------------------------------------------------------------------------------------------
# Schema & seed data
# --------------------------------------------------------------------------------------------

def init_db() -> None:
    """Create missing tables, add missing columns and indexes. Safe on every startup."""
    with closing(_get_connection()) as conn, conn:
        conn.executescript(_SCHEMA)
        for table_name, column_name, column_def in _COLUMN_MIGRATIONS:
            _ensure_column(conn, table_name, column_name, column_def)
        conn.executescript(_INDEXES)


def _scored_demo_lead(lead: dict[str, Any]) -> dict[str, Any]:
    """Attach the heuristic score fields to a demo lead."""
    b = LeadScorer().score_lead(lead["name"], lead["company"], lead["service_interest"],
                                lead["budget_range"], lead["timeline"],
                                lead["requirement_details"])
    return {**lead, "lead_score": b.lead_score, "qualification_reason": b.summary_reason,
            "score_total": b.total_score, "scoring_version": b.scoring_version,
            "reference_code": new_reference_code()}


def seed_demo_data_if_empty() -> bool:
    """Seed 3 demo leads, 5 activities and 1 handoff — ONLY into an empty `leads` table.

    Existing data is never modified, so a database that already holds real records is left
    untouched.

    Returns:
        True if demo data was inserted, False if leads already existed.
    """
    with _transaction(immediate=True) as conn:
        if conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] > 0:
            return False
        demo = [
            {"name": "Priya Sharma", "email": "priya.sharma@urbancart.example.com",
             "company": "UrbanCart Retail Pvt. Ltd.", "phone": "+91 98765 43210",
             "service_interest": "AI Customer Support Chatbots",
             "budget_range": "₹50,000 – ₹1,00,000", "timeline": "Immediate (< 2 weeks)",
             "requirement_details": (
                 "Handling ~1,500 customer queries a month by email and website chat. Need a "
                 "chatbot trained on our return/shipping policies with HubSpot CRM sync."),
             "status": "Contacted", "created_at": _now_iso(timedelta(days=-3))},
            {"name": "Daniel Mehta", "email": "daniel.mehta@brightpath-logistics.example.com",
             "company": "BrightPath Logistics", "phone": "+91 99887 66554",
             "service_interest": "Workflow & CRM Automation",
             "budget_range": "₹25,000 – ₹50,000", "timeline": "1 – 3 months",
             "requirement_details": (
                 "Evaluating options to automate lead routing and follow-up emails between "
                 "Google Workspace and Slack. Comparing a few vendors."),
             "status": "New", "created_at": _now_iso(timedelta(days=-1))},
            {"name": "Sam Lee", "email": "sam.lee@example.com", "company": "", "phone": "",
             "service_interest": "Custom LLM & Document Intelligence",
             "budget_range": "Under ₹25,000", "timeline": "Just exploring / No fixed timeline",
             "requirement_details": "Curious what AI could do for a small side project.",
             "status": "New", "created_at": _now_iso(timedelta(hours=-6))},
        ]
        ids = []
        for lead in demo:
            scored = _scored_demo_lead(lead)
            lead_id = _insert_lead_row(conn, scored)
            ids.append((lead_id, scored))
            _insert_activity_row(conn, "Lead Captured",
                                 f"Demo lead {scored['reference_code']} captured: {lead['name']}.",
                                 "Success", lead_id, lead["created_at"])
        hot_id, hot = ids[0]
        _insert_activity_row(conn, "Status Changed",
                             f"Lead #{hot_id} status changed from 'New' to 'Contacted'.",
                             "Success", hot_id, _now_iso(timedelta(days=-2)))
        _insert_activity_row(conn, "Human Handoff",
                             "Demo handoff: on-premise deployment enquiry escalated.",
                             "Pending", None, _now_iso(timedelta(hours=-2)))
        _insert_handoff_row(
            conn, user_name="Anita Rao", user_email="anita.rao@medisure.example.com",
            question=("Can NexiaFlow deploy the document intelligence solution on-premise on "
                      "our own servers for compliance reasons? What would that cost?"),
            created_at=_now_iso(timedelta(hours=-2)),
            conversation_summary="Asked about on-premise deployment and pricing for compliance.",
            reason="On-premise deployment request",
        )
    return True


# --------------------------------------------------------------------------------------------
# Leads
# --------------------------------------------------------------------------------------------

def create_lead(
    lead: dict[str, Any],
    activities: list[tuple[str, str]],
) -> tuple[int, str, bool]:
    """Atomically store a lead plus its required activity entries, or return a duplicate.

    Args:
        lead: Lead columns (name, email, company, phone, service_interest, budget_range,
            timeline, requirement_details, lead_score, qualification_reason, and optional
            extended fields). `reference_code` and `created_at` are generated.
        activities: (event_type, description) entries logged in the same transaction; the
            placeholder "{ref}" in a description is replaced by the reference code.

    Returns:
        (lead_id, reference_code, created). `created` is False when an identical submission
        (same email, service and requirements) was stored within `DUPLICATE_WINDOW`; that
        existing lead is returned and nothing new is written.
    """
    since = _now_iso(-DUPLICATE_WINDOW)
    with _transaction(immediate=True) as conn:
        existing = conn.execute(
            """
            SELECT id, reference_code FROM leads
            WHERE lower(email) = lower(?) AND service_interest = ?
              AND requirement_details = ? AND created_at >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (lead["email"], lead["service_interest"], lead["requirement_details"], since),
        ).fetchone()
        if existing is not None:
            return int(existing["id"]), existing["reference_code"], False

        reference = new_reference_code()
        created_at = _now_iso()
        lead_id = _insert_lead_row(conn, {**lead, "reference_code": reference,
                                          "created_at": created_at})
        for event_type, description in activities:
            _insert_activity_row(conn, event_type, description.replace("{ref}", reference),
                                 "Success", lead_id, created_at)
        return lead_id, reference, True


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
    conversation_context: str = "",
    proposal_draft: str = "",
    followup_draft: str = "",
    followup_status: str = "Not Generated",
) -> int:
    """Insert a lead directly (backward-compatible API; prefer `create_lead` for new code).

    Raises:
        ValueError: If `lead_score`, `status` or `followup_status` is invalid.
    """
    with _transaction() as conn:
        return _insert_lead_row(conn, {
            "name": name, "email": email, "company": company, "phone": phone,
            "service_interest": service_interest, "budget_range": budget_range,
            "timeline": timeline, "requirement_details": requirement_details,
            "lead_score": lead_score, "qualification_reason": qualification_reason,
            "status": status, "created_at": _now_iso(),
            "conversation_context": conversation_context, "proposal_draft": proposal_draft,
            "followup_draft": followup_draft, "followup_status": followup_status,
            "reference_code": new_reference_code(),
        })


def get_all_leads() -> list[dict]:
    """All leads as dictionaries, newest first."""
    return _fetch_all("SELECT * FROM leads ORDER BY id DESC")


def get_lead(lead_id: int) -> dict | None:
    """One lead by id, or None."""
    return _fetch_one("SELECT * FROM leads WHERE id = ?", (lead_id,))


def update_lead_status(lead_id: int, new_status: str) -> bool:
    """Update a lead's pipeline status.

    Raises:
        ValueError: If `new_status` is not one of `LEAD_STATUSES`.

    Returns:
        True if a lead was updated, False if no lead has that id.
    """
    _validate(new_status, LEAD_STATUSES, "lead status")
    with _transaction() as conn:
        return conn.execute("UPDATE leads SET status = ? WHERE id = ?",
                            (new_status, lead_id)).rowcount > 0


# --------------------------------------------------------------------------------------------
# Proposal & follow-up drafts
# --------------------------------------------------------------------------------------------

def update_lead_drafts(lead_id: int, proposal_draft: str, followup_draft: str,
                       followup_status: str = "Draft Ready") -> bool:
    """Store both drafts at once (backward-compatible helper)."""
    _validate(followup_status, FOLLOWUP_STATUSES, "followup_status")
    with _transaction() as conn:
        return conn.execute(
            "UPDATE leads SET proposal_draft = ?, followup_draft = ?, followup_status = ? "
            "WHERE id = ?",
            (proposal_draft, followup_draft, followup_status, lead_id),
        ).rowcount > 0


def update_proposal_draft(lead_id: int, proposal_draft: str) -> bool:
    """Save (or replace) a lead's proposal draft. Returns False if the lead does not exist."""
    with _transaction() as conn:
        return conn.execute("UPDATE leads SET proposal_draft = ? WHERE id = ?",
                            (proposal_draft, lead_id)).rowcount > 0


def save_followup_draft(lead_id: int, followup_draft: str) -> bool:
    """Save a (new or edited) follow-up draft and reset it to 'Draft Ready'.

    Any edit requires fresh approval. A draft that is currently being sent cannot be edited.
    """
    with _transaction() as conn:
        return conn.execute(
            "UPDATE leads SET followup_draft = ?, followup_status = 'Draft Ready' "
            "WHERE id = ? AND followup_status != 'Sending'",
            (followup_draft, lead_id),
        ).rowcount > 0


def approve_followup(lead_id: int) -> bool:
    """Owner approval: 'Draft Ready' or 'Send Failed' -> 'Approved' (needs a non-empty draft)."""
    with _transaction() as conn:
        return conn.execute(
            "UPDATE leads SET followup_status = 'Approved' WHERE id = ? "
            "AND followup_status IN ('Draft Ready', 'Send Failed') AND trim(followup_draft) != ''",
            (lead_id,),
        ).rowcount > 0


def claim_followup_send(lead_id: int) -> bool:
    """Atomically move 'Approved' -> 'Sending'. Only one caller can ever win the claim."""
    with _transaction(immediate=True) as conn:
        return conn.execute(
            "UPDATE leads SET followup_status = 'Sending' WHERE id = ? "
            "AND followup_status = 'Approved'",
            (lead_id,),
        ).rowcount > 0


def update_followup_status(lead_id: int, new_status: str,
                           updated_draft: str | None = None) -> bool:
    """Set a follow-up status directly (optionally replacing the draft).

    Raises:
        ValueError: If `new_status` is not one of `FOLLOWUP_STATUSES`.
    """
    _validate(new_status, FOLLOWUP_STATUSES, "followup_status")
    with _transaction() as conn:
        if updated_draft is None:
            cur = conn.execute("UPDATE leads SET followup_status = ? WHERE id = ?",
                               (new_status, lead_id))
        else:
            cur = conn.execute(
                "UPDATE leads SET followup_status = ?, followup_draft = ? WHERE id = ?",
                (new_status, updated_draft, lead_id))
        return cur.rowcount > 0


# --------------------------------------------------------------------------------------------
# Activity logs
# --------------------------------------------------------------------------------------------

def log_activity(event_type: str, description: str, status: str = "Success",
                 lead_id: int | None = None) -> int:
    """Record an automation/audit event, optionally linked to a lead. Returns its id."""
    with _transaction() as conn:
        return _insert_activity_row(conn, event_type, description, status, lead_id, _now_iso())


def get_recent_activities(limit: int = 20) -> list[dict]:
    """Up to `limit` activity entries, newest first."""
    return _fetch_all("SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,))


def get_lead_activities(lead_id: int) -> list[dict]:
    """All activity entries for one lead, newest first."""
    return _fetch_all("SELECT * FROM activity_logs WHERE lead_id = ? ORDER BY id DESC",
                      (lead_id,))


# --------------------------------------------------------------------------------------------
# Human handoff requests
# --------------------------------------------------------------------------------------------

def insert_handoff_request(user_name: str, user_email: str, question: str,
                           conversation_summary: str = "", conversation_context: str = "",
                           reason: str = "", lead_id: int | None = None) -> int:
    """Store a question escalated to a human specialist. Returns its id (status 'Pending')."""
    with _transaction() as conn:
        return _insert_handoff_row(conn, user_name, user_email, question, _now_iso(),
                                   conversation_summary, conversation_context, reason, lead_id)


def create_handoff(user_name: str, user_email: str, question: str, conversation_summary: str,
                   conversation_context: str, reason: str,
                   lead_id: int | None = None) -> tuple[int, str]:
    """Atomically store a handoff request and its 'Human Handoff' activity entry.

    Returns:
        (handoff_id, reference_code)
    """
    reference = new_reference_code("HND")
    with _transaction() as conn:
        handoff_id = _insert_handoff_row(conn, user_name, user_email, question, _now_iso(),
                                         conversation_summary, conversation_context, reason,
                                         lead_id, reference)
        _insert_activity_row(conn, "Human Handoff",
                             f"Handoff {reference} created (reason: {reason or 'customer request'}).",
                             "Pending", lead_id, _now_iso())
    return handoff_id, reference


def get_all_handoff_requests() -> list[dict]:
    """All handoff requests, newest first."""
    return _fetch_all("SELECT * FROM handoff_requests ORDER BY id DESC")


def get_handoff(handoff_id: int) -> dict | None:
    """One handoff request by id, or None."""
    return _fetch_one("SELECT * FROM handoff_requests WHERE id = ?", (handoff_id,))


def update_handoff_status(handoff_id: int, new_status: str) -> bool:
    """Update a handoff request's status.

    Raises:
        ValueError: If `new_status` is not one of `HANDOFF_STATUSES`.
    """
    _validate(new_status, HANDOFF_STATUSES, "handoff status")
    with _transaction() as conn:
        return conn.execute("UPDATE handoff_requests SET status = ? WHERE id = ?",
                            (new_status, handoff_id)).rowcount > 0
