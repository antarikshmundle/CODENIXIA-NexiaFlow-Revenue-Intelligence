# Architecture — NexiaFlow AI (AI Revenue Intelligence Platform)

NexiaFlow AI is a single-process **Streamlit** application backed by **SQLite** and the
**Google Gemini API** (`gemini-3.5-flash-lite` by default; configurable with the optional
`GEMINI_MODEL` setting). It turns customer conversations into qualified,
followed-up leads:

**AI chat → intent & detail extraction → quote / handoff → heuristic qualification →
proposal draft → follow-up draft → owner approval → email → admin dashboard**

---

## 1. Component diagram

```mermaid
flowchart TD
    Customer(["Customer"])
    Owner(["Business owner / Admin"])

    subgraph UI["Streamlit app"]
        Main["app/main.py<br/>Assistant + Quote views, handoff dialog"]
        Admin["app/admin_view.py<br/>Admin Dashboard (password-protected)"]
        Common["app/ui_common.py<br/>safe text rendering, navigation"]
    end

    subgraph Logic["Business logic"]
        Agent["app/agent.py<br/>BusinessAssistant"]
        GemSup["app/gemini_support.py<br/>usage limits, safe error descriptions"]
        Ground["app/grounding.py<br/>price parser, unsupported-price replacement"]
        Conv["app/conversation.py<br/>details merge, transcript"]
        Valid["app/validation.py<br/>server-side checks"]
        Auto["app/automation.py<br/>process_new_lead, send_followup_email"]
        Scorer["app/scorer.py<br/>100-pt heuristic (v2)"]
        Catalog["app/catalog.py<br/>services, prices, options"]
        Rev["app/revenue_ai.py<br/>proposal and follow-up drafts"]
        DB["app/database.py<br/>SQLite, migrations, transactions"]
        Cfg["app/config.py<br/>env / st.secrets"]
    end

    KB[("knowledge_base/company_info.md")]
    SQLite[("SQLite: leads, activity_logs, handoff_requests, gemini_usage")]
    Gemini{{"Gemini API (GEMINI_MODEL)"}}
    SMTP{{"SMTP server"}}

    Customer --> Main
    Owner --> Admin
    Main --> Agent
    Main --> Conv
    Main --> Auto
    Main --> DB
    Admin --> Rev
    Admin --> Auto
    Admin --> DB
    Agent --> Conv
    Agent -->|"reserve request first"| GemSup
    Rev -->|"reserve request first"| GemSup
    GemSup -->|"atomic daily counter"| DB
    GemSup --> Cfg
    Agent -->|"replace unsupported prices"| Ground
    Rev -->|"reject drafts with non-KB prices"| Ground
    Agent -->|"role-tagged contents, JSON schema"| Gemini
    Rev -->|"JSON schema"| Gemini
    Auto --> Valid
    Auto --> Scorer
    Auto --> DB
    Auto -->|"alerts and approved follow-ups"| SMTP
    Scorer --> Catalog
    Rev --> Catalog
    Agent --> KB
    Rev --> KB
    Catalog -. "verified against by tests" .-> KB
    DB --> SQLite
    Agent --> Cfg
    Auto --> Cfg
    DB --> Cfg
```

Simplified view of the same flow:

```text
Customer ──► Streamlit (main.py)
               ├─► AI Business Assistant
               │        ├─ usage guard (gemini_support.py): session limit, then atomic daily
               │        │  reservation in SQLite — refused requests never reach Gemini
               │        ├─ Gemini (KB-grounded, structured JSON, role-tagged history)
               │        ├─ price grounding (grounding.py): unsupported prices/discounts replaced
               │        │  extracted details merged across turns (conversation.py)
               │        ├─► Chat-to-Quote (prefilled form, customer reviews & submits)
               │        └─► Human Handoff (st.dialog form, inline fallback; record created only
               │             on submit: summary + transcript + reason)
               └─► Quote form ──► validation ──► LeadScorer (v2) ──► SQLite (atomic)
                                                         │
                                 owner alert / customer ack (SMTP, best-effort)
Owner ──► Admin Dashboard (admin_view.py, fail-closed auth)
               ├─► Slim lead list + SQL KPIs; lead inspector loads one full lead
               ├─► Lead inspector: qualification breakdown, conversation, status
               ├─► Proposal draft (Gemini or catalog template, price-grounding guard)
               ├─► Follow-up draft ──► edit ──► APPROVE ──► send once (SMTP)
               │        └─ stale send ──► Needs Review (never resent) ──► admin records outcome
               └─► Handoff inspector & activity timeline
```

## 2. Lead automation sequence

```mermaid
sequenceDiagram
    autonumber
    actor C as Customer
    participant UI as main.py
    participant A as BusinessAssistant
    participant G as Gemini
    participant P as process_new_lead
    participant S as LeadScorer
    participant D as SQLite
    participant M as SMTP
    actor O as Owner

    C->>UI: Chat messages
    UI->>A: generate_response(message, history, known details, session count)
    A->>D: reserve request (session limit, then atomic daily counter)
    alt limit reached
        A-->>UI: generic usage-limit message (Gemini is not called)
    else within limits
        A->>G: role-tagged contents + system instruction with KB
        G-->>A: JSON reply, intent, summary, extracted details
        A->>A: replace sentences with prices or discounts not in the KB
        A-->>UI: grounded reply and validated details (unstated contacts dropped)
    end
    UI->>UI: merge details across turns
    C->>UI: Get a Quote (form prefilled, customer edits)
    C->>UI: Submit Request
    UI->>P: process_new_lead(fields, conversation context)
    P->>P: server-side validation
    P->>S: score_lead
    S-->>P: ScoreBreakdown (points, gates, tier)
    P->>D: BEGIN IMMEDIATE, duplicate check, insert lead and 2 activity rows, COMMIT
    alt SMTP configured
        P->>M: owner alert (tier) and customer ack (no tier)
        P->>D: log email results (best-effort)
    else not configured
        P->>D: log Email Notification Skipped
    end
    P-->>UI: AutomationResult (reference code)
    UI-->>C: Confirmation without internal scores
    O->>UI: Admin generates proposal and follow-up drafts
    O->>UI: Edit, Approve, Send
    UI->>D: claim Approved to Sending with timestamp and Message-ID (only one click wins)
    UI->>M: send approved email
    UI->>D: status Approved and Sent or Send Failed, activity log
    Note over UI,D: If the app stops mid-send the status stays Sending. After 5 minutes an admin moves it to Needs Review (never resent) and records the outcome.
```

## 3. Module responsibilities

| Module | Responsibility | Key functions / classes | Failure strategy |
|---|---|---|---|
| `config.py` | Settings from env → `st.secrets` → defaults (local `.env` loaded without overriding the environment unless `DOTENV_OVERRIDE=true` is set in it); model, timeout and usage-limit settings; admin password policy | `Config`, `load_local_env()`, `effective_admin_password()`, `admin_password_problem()` | Production fails closed (admin locked); shadowed `.env` values logged by name only |
| `catalog.py` | Services, published prices, delivery times, form options | `SERVICES`, `BUDGET_BOUNDS`, `TIMELINE_MAX_DAYS` | Tests verify every price/delivery string exists in the KB |
| `validation.py` | Authoritative server-side input checks and length limits | `LeadSubmission`, `HandoffSubmission`, `is_valid_email` | Invalid input never reaches DB or SMTP |
| `scorer.py` | **Single source of truth** for lead scoring (v2) | `LeadScorer.score_lead()`, `ScoreBreakdown` | Unknown values score 0; never raises |
| `qualifier.py` | Deprecated compatibility wrapper | `LeadQualifier` → delegates to `LeadScorer` | Test asserts it equals the scorer |
| `conversation.py` | Multi-turn state: normalise, anti-fabrication, merge, missing fields, transcript JSON | `normalise_extracted`, `merge_details`, `missing_fields`, `build_context_json` | Pure functions, fully unit-tested |
| `agent.py` | Grounded multi-turn chat with structured extraction; usage check before each request; price grounding of replies; truthful handoff wording | `BusinessAssistant.generate_response`, `build_contents`, `finalize_handoff_reply` | Timeout; any error → safe reply; missing key reported honestly; refused requests never call Gemini |
| `gemini_support.py` | Shared Gemini safeguards: per-session and global daily usage limits; safe error descriptions | `reserve_gemini_request`, `UsageDecision`, `describe_api_error`, `LIMIT_REACHED_REPLY` | Usage-counter failure refuses the request (fail closed); logs class, category, HTTP status only |
| `grounding.py` | The single price parser (₹/Rs/INR/$/USD, k/thousand/lakh/crore, Indian grouping); discount-claim detection; unsupported-price replacement in chat replies | `find_amounts`, `ungrounded_amounts`, `qualify_unsupported_prices` | Ignores numbers without a currency marker; idempotent; unrelated text kept verbatim |
| `automation.py` | Lead pipeline, owner-approved follow-up sending, stale-send recovery | `process_new_lead`, `send_followup_email`, `recover_stale_followup`, `resolve_followup_review` | Atomic DB write; email/log failures after commit are recorded, never raised; uncertain sends are never resent |
| `revenue_ai.py` | Proposal and follow-up drafts | `RevenueAI`, `template_proposal`, `template_followup` | Falls back to catalog templates (no key, daily limit reached, error); AI drafts with non-KB prices are rejected |
| `database.py` | Schema, additive migrations, transactions, CRUD, usage counter, admin list/KPI queries | `init_db`, `ensure_db_initialized`, `seed_demo_data_if_empty`, `create_lead`, `create_handoff`, `approve_followup`, `claim_followup_send`, `mark_stale_followup_for_review`, `reserve_gemini_request`, `get_lead_list`, `get_dashboard_kpis` | Parameterised SQL; BEGIN IMMEDIATE for check-then-write; schema initialised once per process per file; seed check is read-only unless the database is empty |
| `main.py` | Customer views, Chat-to-Quote, handoff dialog | `render_assistant_view`, `render_quote_view`, `_render_handoff_form`, `_make_handoff_renderer` | Truthful messages based on what was stored; `st.dialog` with inline fallback |
| `admin_view.py` | Admin auth, dashboards, inspectors, draft workflow, send recovery | `render_admin_view`, `_render_send_recovery` | Lockout, idle timeout, literal rendering; slim lead list + SQL KPIs, full lead loaded only in the inspector |
| `ui_common.py` | Navigation and safe-rendering helpers | `go_to`, `text_fields`, `transcript` | Customer text only via `st.text` |

## 4. Lead scoring (v2)

A deterministic **100-point heuristic** — not an AI confidence score and not a conversion
probability. Prices and delivery times come from `catalog.py` (mirrored from the KB).

| Signal | Max | Rule |
|---|---|---|
| Budget fit | 35 | 35 covers the top published tier · 25 covers the starting price · 15 partly covers it · 5 below it · custom Enterprise: by band size · 0 not provided |
| Timeline urgency | 25 | Immediate 25 · within 1 month 20 · 1–3 months 12 · exploring 3 · not provided 0 |
| Service fit | 15 | 15 published service with a feasible timeline · 8 timeline shorter than documented delivery, or Enterprise custom scoping · 0 not specified |
| Requirement clarity | 15 | ≥20 words 15 · 10–19 10 · 5–9 5 · <5 0 |
| Business context | 10 | company provided 10 |

Tiers: **Hot ≥ 70, Warm 40–69, Cold < 40.** Hot gates cap a lead at Warm when the budget is
below the starting price, the brief is under 10 words, or the timeline is not within a month.
The tier, total and `scoring_version` are stored with each lead; leads recorded before v2 are
displayed as recorded (no re-scoring, no misleading warnings).

## 5. Database schema

SQLite file `data/business_copilot.db` (override with `DATABASE_PATH`). Original columns are
created by `CREATE TABLE IF NOT EXISTS`; newer columns are added by `_ensure_column` (PRAGMA
table_info check, `ALTER TABLE ADD COLUMN`), which never modifies existing rows.

**leads** — `id` PK · `name`, `email`, `service_interest` NOT NULL · `company`, `phone`,
`budget_range`, `timeline`, `requirement_details` · `lead_score` NOT NULL CHECK Hot/Warm/Cold ·
`qualification_reason` · `status` (New/Contacted/Qualified/Closed, validated) · `created_at` ·
*migrated:* `conversation_context` (JSON: origin, summary, details, transcript) ·
`conversation_summary` · `proposal_draft` · `followup_draft` · `followup_status`
(Not Generated → Draft Ready → Approved → Sending → Approved & Sent / Send Failed; a stale
Sending → Needs Review) · `followup_sending_at` · `followup_message_id` ·
`reference_code` (random `NXF-XXXXXXXX`) · `score_total` · `scoring_version` · `source` (form/chat).

**activity_logs** — `id` PK · `lead_id` FK → leads · `event_type` · `description` · `status` ·
`created_at`.

**handoff_requests** — `id` PK · `user_name`, `user_email`, `question` NOT NULL · `status`
(Pending/In Progress/Resolved) · `created_at` · *migrated:* `conversation_summary`,
`conversation_context`, `reason`, `lead_id` FK → leads, `reference_code` (`HND-XXXXXXXX`).

**gemini_usage** — `usage_date` PK (UTC calendar date, `YYYY-MM-DD`) · `request_count`
(CHECK ≥ 0). One row per day; incremented by a single conditional `UPDATE` inside a
`BEGIN IMMEDIATE` transaction, so concurrent sessions cannot exceed `GEMINI_DAILY_LIMIT`.

## 6. Security and reliability

| Concern | Design |
|---|---|
| Secrets | Read only from env / `st.secrets` (local `.env` for development); never logged. Gemini errors are logged via `describe_api_error`: exception class, category, HTTP status and Google status word only — never messages, payloads, headers or keys. `.env`, `secrets.toml`, databases, SQLite journal/WAL/SHM files and backups are git-ignored. |
| AI usage limits | Per-session limit (`GEMINI_SESSION_LIMIT`, default 30) and global daily limit (`GEMINI_DAILY_LIMIT`, default 100, all users; chat and drafts) checked before every Gemini request. Refused requests never call Gemini; customers see a generic message without usage details. |
| Admin access | Production (default) requires an explicit password ≥ 10 chars that is not a known default — otherwise the dashboard is locked. Constant-time comparison, 5 failures → 5-minute lockout (per session), 30-minute idle timeout, logout. |
| Markdown/HTML injection | Customer text (and transcripts) is rendered with `st.text` or in dataframes only; tests assert malicious links/images never reach Markdown elements. |
| Prompt injection | System instructions are separate from role-tagged `user`/`model` contents; fake "Assistant:" labels stay inside user turns; extracted contact details must literally appear in the customer's messages. |
| Hallucination | KB-only rules; prices quoted verbatim. Chat replies: any sentence (or clause) stating a price or discount not in the KB is replaced by a neutral "please confirm pricing with the NexiaFlow team" sentence (`grounding.py`). Proposal/follow-up drafts containing amounts not present in the KB are rejected in favour of the grounded template. |
| Data integrity | Lead + required activity rows in one `BEGIN IMMEDIATE` transaction; duplicate submissions (same email, service, requirements within 10 minutes) return the original lead. |
| Email | Validated recipients, STARTTLS, 10 s timeout. Nothing is sent automatically except the two notifications on a new lead; follow-ups require owner approval and are claimed atomically so they send at most once. A send interrupted by an app stop stays `Sending`; after 5 minutes an admin can move it to `Needs Review` (never resent automatically) and record whether it was delivered, using the stored Message-ID. |
| Human handoff | The specialist form opens in an `st.dialog` (inline fallback if dialogs are unavailable). A handoff record is created only after valid name and email are submitted; assistant replies never claim the request was already sent. |
| AI availability | 30 s Gemini timeout; errors and malformed output degrade to safe replies. A missing key is reported honestly instead of pretending to answer. |

## 7. Deployment notes

Target: Streamlit Community Cloud (`app/main.py`). Configuration through the Secrets panel.
**SQLite on Community Cloud is not durable**: the container filesystem can be reset on
redeploys/restarts, so stored leads can be lost. This is acceptable for an assessment demo;
for production, the smallest change is pointing `database.py` at a managed database (e.g.
PostgreSQL) — the module boundary already isolates all SQL.

## 8. Verification status

* **Automated tests:** 489 offline tests (pytest + Streamlit `AppTest`) with mocked Gemini and
  SMTP, temporary databases, blocked real SMTP connections and a guard that fails the run if
  the live database file changes.
* **Externally verified:** a real Gemini request with the structured response schema
  succeeded; AI-generated drafts were produced in local use.
* **Not yet verified externally:** real SMTP delivery (SMTP not configured), the handoff
  dialog in a real browser, and price replacement and usage limits against real Gemini replies.
* **Deployment:** not deployed yet.
