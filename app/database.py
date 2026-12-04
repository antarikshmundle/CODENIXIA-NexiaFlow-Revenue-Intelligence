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
      moves 'Approved' -> 'Sending' (recording a timestamp and Message-ID), so a double click
      can never send twice.
    * A 'Sending' state older than `FOLLOWUP_SEND_STALE_AFTER` means the app stopped mid-send.
      The email may or may not have been delivered, so it is NEVER resent automatically:
      `mark_stale_followup_for_review()` moves it to 'Needs Review', and an admin resolves it
      with `resolve_followup_review()` after checking the sender's mailbox.
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import Config
from app.scorer import LeadScorer

LEAD_SCORES: tuple[str, ...] = ("Hot", "Warm", "Cold")
LEAD_STATUSES: tuple[str, ...] = ("New", "Contacted", "Qualified", "Closed")
HANDOFF_STATUSES: tuple[str, ...] = ("Pending", "In Progress", "Resolved")
FOLLOWUP_STATUSES: tuple[str, ...] = (
    "Not Generated", "Draft Ready", "Approved", "Sending", "Approved & Sent", "Send Failed",
    "Needs Review",
)
# Statuses in which the draft must not be edited, regenerated or re-approved, because an
# email may be in flight or may already have been delivered.
FOLLOWUP_LOCKED_STATUSES: tuple[str, ...] = ("Sending", "Needs Review")
# A send takes at most ~40 s (4 SMTP steps x 10 s timeout). Anything far older is a crash.
FOLLOWUP_SEND_STALE_AFTER = timedelta(minutes=5)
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
    ("leads", "followup_sending_at", "TEXT DEFAULT ''"),
    ("leads", "followup_message_id", "TEXT DEFAULT ''"),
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

_USAGE_TABLE = """
CREATE TABLE IF NOT EXISTS gemini_usage (
    usage_date    TEXT PRIMARY KEY,              -- UTC calendar date, YYYY-MM-DD
    request_count INTEGER NOT NULL DEFAULT 0 CHECK (request_count >= 0)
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
        conn.executescript(_USAGE_TABLE + _INDEXES)


# Databases already initialised by this process: {resolved path: file identity after init}.
_INITIALISED: dict[str, tuple[int, int]] = {}
_INIT_LOCK = threading.Lock()


def _file_identity(path: Path) -> tuple[int, int] | None:
    """(device, inode / Windows file-id) of an initialised-looking database file.

    Returns None for a missing or empty (0-byte, i.e. freshly created) file, so those are
    always (re)initialised. Timestamps are deliberately not used: on Linux the ctime changes
    on every write, which would defeat the once-per-process cache.
    """
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return None if st.st_size == 0 else (st.st_dev, st.st_ino)


def ensure_db_initialized() -> bool:
    """Run `init_db()` once per process for the current `Config.DB_PATH`.

    Streamlit reruns the app on every click; schema creation and migration checks only need
    to happen once per database file. The registry is keyed by the resolved path, so each
    database (e.g. each test's temporary file) is initialised independently, and it remembers
    the file's identity, so a database file that was deleted or replaced is initialised again.

    Returns:
        True if `init_db()` ran now, False if this database was already initialised.
    """
    path = Path(Config.DB_PATH)
    key = str(path.resolve())
    with _INIT_LOCK:
        identity = _file_identity(path)
        if identity is not None and _INITIALISED.get(key) == identity:
            return False
        init_db()
        _INITIALISED[key] = _file_identity(path)
        return True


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

    Runs on every page load, so the common case is cheap: a plain read checks for leads and
    returns WITHOUT taking the write lock. Only an empty table enters a BEGIN IMMEDIATE
    transaction, where the count is checked again — so concurrent first starts can never seed
    twice (the second one sees the first one's rows).

    Returns:
        True if demo data was inserted, False if leads already existed.
    """
    with closing(_get_connection()) as conn:
        if conn.execute("SELECT EXISTS (SELECT 1 FROM leads)").fetchone()[0]:
            return False          # already seeded / real data: no write lock taken
    with _transaction(immediate=True) as conn:
        if conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] > 0:
            return False          # another process seeded it in the meantime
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


# Columns the admin lead table and lead selector need — deliberately excludes transcripts,
# drafts, requirements and other large or JSON fields (loaded per lead via `get_lead`).
LEAD_LIST_COLUMNS: tuple[str, ...] = (
    "id", "reference_code", "created_at", "name", "company", "service_interest",
    "budget_range", "timeline", "lead_score", "score_total", "status", "followup_status",
    "source",
)


def get_lead_list() -> list[dict]:
    """Lightweight lead rows for the admin table (newest first): `LEAD_LIST_COLUMNS` only."""
    return _fetch_all(f"SELECT {', '.join(LEAD_LIST_COLUMNS)} FROM leads ORDER BY id DESC")


_WS = "char(32, 9, 10, 13)"   # trim set matching Python str.strip() for spaces, tabs, newlines


def get_lead_analysis_rows() -> list[dict]:
    """Read-only rows for Lead Intelligence, the Sales Pipeline and Sales Analytics (newest first).

    Only what scoring and analytics need. Names, email addresses, phone numbers, company names,
    requirement text, transcripts and drafts are never returned — only derived facts:
    `has_company`, `has_phone`, `detail_chars` (trimmed length of requirements + summary) and
    `user_turns` (customer messages in the stored conversation). Full records are loaded one at a
    time with `get_lead` when an admin explicitly asks for AI insights.
    """
    return _fetch_all(f"""
        SELECT id, reference_code, status, source, created_at, lead_score, score_total,
               service_interest, budget_range, timeline, followup_status,
               length(trim(coalesce(company, ''), {_WS})) > 0 AS has_company,
               length(trim(coalesce(phone, ''), {_WS})) > 0 AS has_phone,
               length(trim(coalesce(requirement_details, ''), {_WS}))
                 + length(trim(coalesce(conversation_summary, ''), {_WS})) AS detail_chars,
               CASE WHEN json_valid(conversation_context) THEN
                   (SELECT count(*) FROM json_each(conversation_context, '$.transcript') AS m
                    WHERE json_extract(m.value, '$.role') = 'user')
               ELSE 0 END AS user_turns
        FROM leads ORDER BY id DESC""")


def get_dashboard_kpis() -> dict[str, int]:
    """Admin KPI counts computed in SQL (one aggregate query, no rows loaded).

    Returns:
        total_leads, hot_leads, warm_leads, cold_leads, followups_to_approve
        (followup_status 'Draft Ready') and pending_handoffs (handoff status 'Pending').
    """
    row = _fetch_one(
        """
        SELECT COUNT(*)                                              AS total_leads,
               COALESCE(SUM(lead_score = 'Hot'), 0)                  AS hot_leads,
               COALESCE(SUM(lead_score = 'Warm'), 0)                 AS warm_leads,
               COALESCE(SUM(lead_score = 'Cold'), 0)                 AS cold_leads,
               COALESCE(SUM(followup_status = 'Draft Ready'), 0)     AS followups_to_approve,
               (SELECT COUNT(*) FROM handoff_requests WHERE status = 'Pending') AS pending_handoffs
        FROM leads
        """
    )
    return {key: int(value) for key, value in (row or {}).items()}


def get_command_center_kpis() -> dict[str, int]:
    """Command Center counts computed in SQL (one aggregate query, no lead rows loaded).

    Every value is a plain count of stored states — nothing is estimated:
        total_leads, qualified_leads (status 'Qualified'), hot_leads (lead_score 'Hot'),
        drafts_awaiting_approval (followup_status 'Draft Ready'),
        failed_sends_awaiting_reapproval (followup_status 'Send Failed'; `approve_followup`
        must run again before a resend), pending_approvals (the sum of the two — a lead has
        exactly one followup_status, so nothing is counted twice; proposals have no approval
        state and are not counted) and open_handoffs (handoff status 'Pending' or 'In Progress').
    """
    row = _fetch_one(
        """
        SELECT COUNT(*)                                              AS total_leads,
               COALESCE(SUM(status = 'Qualified'), 0)                AS qualified_leads,
               COALESCE(SUM(lead_score = 'Hot'), 0)                  AS hot_leads,
               COALESCE(SUM(followup_status = 'Draft Ready'), 0)     AS drafts_awaiting_approval,
               COALESCE(SUM(followup_status = 'Send Failed'), 0)     AS failed_sends_awaiting_reapproval,
               (SELECT COUNT(*) FROM handoff_requests
                 WHERE status IN ('Pending', 'In Progress'))         AS open_handoffs
        FROM leads
        """
    )
    kpis = {key: int(value) for key, value in (row or {}).items()}
    kpis["pending_approvals"] = (kpis.get("drafts_awaiting_approval", 0)
                                 + kpis.get("failed_sends_awaiting_reapproval", 0))
    return kpis


# Columns for the Command Center shortlist (no contact details, transcripts or drafts).
PRIORITY_LEAD_COLUMNS: tuple[str, ...] = (
    "id", "reference_code", "created_at", "name", "service_interest", "lead_score",
    "score_total", "status",
)


def get_priority_leads(limit: int = 5) -> list[dict]:
    """Up to `limit` open Hot/Warm leads: Hot first, then Warm; within a tier by recorded
    score (unscored legacy leads last), then newest first. 'Closed' leads are excluded."""
    return _fetch_all(
        f"""
        SELECT {', '.join(PRIORITY_LEAD_COLUMNS)} FROM leads
        WHERE lead_score IN ('Hot', 'Warm') AND status != 'Closed'
        ORDER BY CASE lead_score WHEN 'Hot' THEN 0 ELSE 1 END,
                 score_total IS NULL, score_total DESC, created_at DESC, id DESC
        LIMIT ?
        """,
        (limit,),
    )


# Revenue Recovery inputs ------------------------------------------------------------------

# Values treated as "not provided" for company / budget / timeline (case-insensitive).
_MISSING_VALUE_PLACEHOLDERS = frozenset({"", "not specified", "n/a", "na", "none", "-", "—"})

# Activity that reflects a business interaction with the lead (used for inactivity). Automated
# events (Lead Qualified scoring, Email Notification, chat/limit events) are deliberately absent.
RECOVERY_MEANINGFUL_EVENTS: tuple[str, ...] = (
    "Lead Captured", "Status Changed", "Proposal Drafted", "Proposal Edited",
    "Follow-up Drafted", "Follow-up Edited", "Follow-up Approved", "Follow-up Email",
    "Human Handoff",
)

# Only ISO-8601-looking timestamps take part in MAX(); anything else is ignored so it cannot
# win a text comparison against real timestamps (it is reported as unknown downstream).
_ISO_LIKE = "created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*'"


def _latest(alias: str, condition: str) -> str:
    return f"MAX(CASE WHEN {condition} AND {_ISO_LIKE} THEN created_at END) AS {alias}"


_EVENT_SUMMARY_SQL = f"""
    SELECT lead_id,
           {_latest("followup_email_success_at", "event_type = 'Follow-up Email' AND status = 'Success'")},
           {_latest("followup_email_at", "event_type = 'Follow-up Email'")},
           {_latest("followup_approved_at", "event_type = 'Follow-up Approved'")},
           {_latest("followup_drafted_at", "event_type = 'Follow-up Drafted'")},
           {_latest("followup_edited_at", "event_type = 'Follow-up Edited'")},
           {_latest("followup_review_resolved_at", "event_type = 'Follow-up Review Resolved'")},
           {_latest("proposal_drafted_at", "event_type = 'Proposal Drafted'")},
           {_latest("proposal_edited_at", "event_type = 'Proposal Edited'")},
           {_latest("status_changed_at", "event_type = 'Status Changed'")},
           {_latest("last_meaningful_at",
                    "event_type IN (" + ", ".join("?" * len(RECOVERY_MEANINGFUL_EVENTS)) + ")"
                    " AND (event_type != 'Follow-up Email' OR status IN ('Success', 'Failed'))")},
           COUNT(*) AS event_count
    FROM activity_logs
    WHERE lead_id IS NOT NULL
    GROUP BY lead_id
"""


def _is_provided(value: object) -> bool:
    return isinstance(value, str) and value.strip().lower() not in _MISSING_VALUE_PLACEHOLDERS


def get_recovery_inputs() -> dict[str, Any]:
    """Minimal, read-only inputs for the Revenue Recovery engine (three SELECTs, one connection).

    Returns:
        {"leads": [...], "events": {lead_id: {...}}, "handoffs": [...]}

        * leads — id, reference_code, status, lead_score, created_at, has_company,
          has_budget, has_timeline, brief_word_count, has_proposal, followup_status,
          has_message_id, followup_sending_at. Names, contact details, the brief, proposal
          and draft texts are never returned (the brief is only word-counted here).
        * events — per lead, the latest timestamp of each event type the rules need,
          `last_meaningful_at` (see `RECOVERY_MEANINGFUL_EVENTS`) and `event_count`.
          Aggregated in SQL; descriptions are never read.
        * handoffs — open ('Pending' / 'In Progress') handoffs: id, reference_code, lead_id,
          status, created_at. No names, emails, questions or transcripts.
    """
    with closing(_get_connection()) as conn:
        lead_rows = conn.execute(
            """
            SELECT id, reference_code, status, lead_score, created_at, company, budget_range,
                   timeline, requirement_details, followup_status, followup_sending_at,
                   trim(COALESCE(proposal_draft, '')) != ''       AS has_proposal,
                   trim(COALESCE(followup_message_id, '')) != ''  AS has_message_id
            FROM leads ORDER BY id
            """
        ).fetchall()
        event_rows = conn.execute(_EVENT_SUMMARY_SQL, RECOVERY_MEANINGFUL_EVENTS).fetchall()
        handoff_rows = conn.execute(
            "SELECT id, reference_code, lead_id, status, created_at FROM handoff_requests "
            "WHERE status IN ('Pending', 'In Progress') ORDER BY id"
        ).fetchall()

    leads = [{
        "id": row["id"],
        "reference_code": row["reference_code"] or "",
        "status": row["status"],
        "lead_score": row["lead_score"],
        "created_at": row["created_at"],
        "has_company": _is_provided(row["company"]),
        "has_budget": _is_provided(row["budget_range"]),
        "has_timeline": _is_provided(row["timeline"]),
        "brief_word_count": len((row["requirement_details"] or "").split()),
        "has_proposal": bool(row["has_proposal"]),
        "followup_status": row["followup_status"] or "Not Generated",
        "has_message_id": bool(row["has_message_id"]),
        "followup_sending_at": row["followup_sending_at"] or "",
    } for row in lead_rows]
    events = {row["lead_id"]: {k: row[k] for k in row.keys() if k != "lead_id"}
              for row in event_rows}
    handoffs = [dict(row) for row in handoff_rows]
    return {"leads": leads, "events": events, "handoffs": handoffs}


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

    Any edit requires fresh approval. A draft that is being sent, or whose delivery outcome
    is under review, cannot be edited (that could lead to a duplicate send).
    """
    with _transaction() as conn:
        return conn.execute(
            "UPDATE leads SET followup_draft = ?, followup_status = 'Draft Ready' "
            "WHERE id = ? AND followup_status NOT IN ('Sending', 'Needs Review')",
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


def claim_followup_send(lead_id: int, message_id: str = "") -> bool:
    """Atomically move 'Approved' -> 'Sending'. Only one caller can ever win the claim.

    Records when the send started (to detect crashes) and the Message-ID that will be put on
    the email (so an admin can look for it in the sender's mailbox during manual review).
    """
    with _transaction(immediate=True) as conn:
        return conn.execute(
            "UPDATE leads SET followup_status = 'Sending', followup_sending_at = ?, "
            "followup_message_id = ? WHERE id = ? AND followup_status = 'Approved'",
            (_now_iso(), message_id, lead_id),
        ).rowcount > 0


def is_followup_send_stale(lead: dict, now: datetime | None = None) -> bool:
    """True if a lead has been 'Sending' longer than `FOLLOWUP_SEND_STALE_AFTER`.

    A missing or unparseable start time counts as stale (the send cannot still be running).
    """
    if lead.get("followup_status") != "Sending":
        return False
    started = lead.get("followup_sending_at") or ""
    try:
        started_at = datetime.fromisoformat(started)
    except ValueError:
        return True
    return (now or datetime.now(timezone.utc)) - started_at > FOLLOWUP_SEND_STALE_AFTER


def mark_stale_followup_for_review(lead_id: int) -> bool:
    """Admin recovery: move a STALE 'Sending' follow-up to 'Needs Review'. Never resends.

    The delivery outcome is unknown (the SMTP server may have accepted the email before the
    app stopped), so it is not treated as failed. The status check, staleness check and
    update happen in one locked transaction, so an in-progress send is never interrupted.

    Returns:
        True if the follow-up was moved to 'Needs Review'.
    """
    cutoff = _now_iso(-FOLLOWUP_SEND_STALE_AFTER)
    with _transaction(immediate=True) as conn:
        return conn.execute(
            "UPDATE leads SET followup_status = 'Needs Review' WHERE id = ? "
            "AND followup_status = 'Sending' "
            "AND (followup_sending_at IS NULL OR followup_sending_at = '' "
            "     OR followup_sending_at < ?)",
            (lead_id, cutoff),
        ).rowcount > 0


def resolve_followup_review(lead_id: int, delivered: bool) -> bool:
    """Admin decision after checking the mailbox for an uncertain send.

    delivered=True  -> 'Approved & Sent' (the email was found; nothing more to do).
    delivered=False -> 'Send Failed' (confirmed not delivered; a resend still requires a
                       fresh approval, so nothing is ever resent automatically).

    Returns:
        True if the follow-up was in 'Needs Review' and has been resolved.
    """
    new_status = "Approved & Sent" if delivered else "Send Failed"
    with _transaction(immediate=True) as conn:
        return conn.execute(
            "UPDATE leads SET followup_status = ? WHERE id = ? AND followup_status = 'Needs Review'",
            (new_status, lead_id),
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
# Gemini usage quota
# --------------------------------------------------------------------------------------------

def usage_date() -> str:
    """Today's quota day: the UTC calendar date (same clock as every stored timestamp)."""
    return datetime.now(timezone.utc).date().isoformat()


def reserve_gemini_request(daily_limit: int) -> bool:
    """Atomically reserve one Gemini request in today's quota.

    The increment happens in a single conditional UPDATE inside a BEGIN IMMEDIATE transaction,
    so concurrent sessions can never push the count above `daily_limit`.

    Returns:
        True if a slot was reserved, False if today's limit is already reached.
    """
    if daily_limit <= 0:
        return False
    day = usage_date()
    with _transaction(immediate=True) as conn:
        conn.execute(_USAGE_TABLE.strip())
        conn.execute("INSERT OR IGNORE INTO gemini_usage (usage_date, request_count) VALUES (?, 0)",
                     (day,))
        return conn.execute(
            "UPDATE gemini_usage SET request_count = request_count + 1 "
            "WHERE usage_date = ? AND request_count < ?",
            (day, daily_limit),
        ).rowcount == 1


def get_gemini_usage(day: str | None = None) -> int:
    """Gemini requests reserved on `day` (default: today, UTC). 0 if none."""
    with closing(_get_connection()) as conn:
        conn.execute(_USAGE_TABLE.strip())
        row = conn.execute("SELECT request_count FROM gemini_usage WHERE usage_date = ?",
                           (day or usage_date(),)).fetchone()
    return int(row["request_count"]) if row else 0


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
