# Architecture — NexiaFlow AI (AI Revenue Intelligence Platform)

NexiaFlow AI is a single-process **Streamlit** application backed by **SQLite** and the
**Google Gemini API** (`gemini-2.5-flash`). It turns customer conversations into qualified,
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
        Main["app/main.py<br/>Assistant + Quote views"]
        Admin["app/admin_view.py<br/>Admin Dashboard"]
        Common["app/ui_common.py<br/>safe text rendering, navigation"]
    end

    subgraph Logic["Business logic"]
        Agent["app/agent.py<br/>BusinessAssistant"]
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
    SQLite[("SQLite: leads, activity_logs, handoff_requests")]
    Gemini{{"Gemini 2.5 Flash API"}}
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
               ├─► AI Business Assistant ──► Gemini (KB-grounded, structured JSON)
               │        │  extracted details merged across turns (conversation.py)
               │        ├─► Chat-to-Quote (prefilled form, customer reviews & submits)
               │        └─► Human Handoff (summary + transcript + reason)
               └─► Quote form ──► validation ──► LeadScorer (v2) ──► SQLite (atomic)
                                                         │
                                 owner alert / customer ack (SMTP, best-effort)
Owner ──► Admin Dashboard (admin_view.py, fail-closed auth)
               ├─► Lead inspector: qualification breakdown, conversation, status
               ├─► Proposal draft (Gemini or catalog template, price-grounding guard)
               ├─► Follow-up draft ──► edit ──► APPROVE ──► send once (SMTP)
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
    UI->>A: generate_response(message, history, known details)
    A->>G: role-tagged contents + system instruction with KB
    G-->>A: JSON reply, intent, summary, extracted details
    A-->>UI: validated details (unstated contacts dropped)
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
    UI->>D: claim Approved to Sending (only one click wins)
    UI->>M: send approved email
    UI->>D: status Approved and Sent or Send Failed, activity log
```

## 3. Module responsibilities

| Module | Responsibility | Key functions / classes | Failure strategy |
|---|---|---|---|
| `config.py` | Settings from env → `st.secrets` → defaults; admin password policy | `Config`, `effective_admin_password()`, `admin_password_problem()` | Production fails closed (admin locked) |
| `catalog.py` | Services, published prices, delivery times, form options | `SERVICES`, `BUDGET_BOUNDS`, `TIMELINE_MAX_DAYS` | Tests verify every price/delivery string exists in the KB |
| `validation.py` | Authoritative server-side input checks and length limits | `LeadSubmission`, `HandoffSubmission`, `is_valid_email` | Invalid input never reaches DB or SMTP |
| `scorer.py` | **Single source of truth** for lead scoring (v2) | `LeadScorer.score_lead()`, `ScoreBreakdown` | Unknown values score 0; never raises |
| `qualifier.py` | Deprecated compatibility wrapper | `LeadQualifier` → delegates to `LeadScorer` | Test asserts it equals the scorer |
| `conversation.py` | Multi-turn state: normalise, anti-fabrication, merge, missing fields, transcript JSON | `normalise_extracted`, `merge_details`, `missing_fields`, `build_context_json` | Pure functions, fully unit-tested |
| `agent.py` | Grounded multi-turn chat with structured extraction | `BusinessAssistant.generate_response`, `build_contents` | Timeout; any error → safe reply; missing key reported honestly |
| `automation.py` | Lead pipeline and owner-approved follow-up sending | `process_new_lead`, `send_followup_email` | Atomic DB write; email/log failures after commit are recorded, never raised |
| `revenue_ai.py` | Proposal and follow-up drafts | `RevenueAI`, `template_proposal`, `ungrounded_amounts` | Falls back to catalog templates; AI drafts with non-KB prices are rejected |
| `database.py` | Schema, additive migrations, transactions, CRUD | `init_db`, `create_lead`, `create_handoff`, `approve_followup`, `claim_followup_send` | Parameterised SQL; BEGIN IMMEDIATE for check-then-write |
| `main.py` | Customer views, Chat-to-Quote, handoff | `render_assistant_view`, `render_quote_view` | Truthful messages based on what was stored |
| `admin_view.py` | Admin auth, dashboards, inspectors, draft workflow | `render_admin_view` | Lockout, idle timeout, literal rendering |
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
(Not Generated → Draft Ready → Approved → Sending → Approved & Sent / Send Failed) ·
`reference_code` (random `NXF-XXXXXXXX`) · `score_total` · `scoring_version` · `source` (form/chat).

**activity_logs** — `id` PK · `lead_id` FK → leads · `event_type` · `description` · `status` ·
`created_at`.

**handoff_requests** — `id` PK · `user_name`, `user_email`, `question` NOT NULL · `status`
(Pending/In Progress/Resolved) · `created_at` · *migrated:* `conversation_summary`,
`conversation_context`, `reason`, `lead_id` FK → leads, `reference_code` (`HND-XXXXXXXX`).

## 6. Security and reliability

| Concern | Design |
|---|---|
| Secrets | Read only from env / `st.secrets`; never logged (errors log the exception type only). `.env`, `secrets.toml`, DBs and backups are git-ignored. |
| Admin access | Production (default) requires an explicit password ≥ 10 chars that is not a known default — otherwise the dashboard is locked. Constant-time comparison, 5 failures → 5-minute lockout (per session), 30-minute idle timeout, logout. |
| Markdown/HTML injection | Customer text (and transcripts) is rendered with `st.text` or in dataframes only; tests assert malicious links/images never reach Markdown elements. |
| Prompt injection | System instructions are separate from role-tagged `user`/`model` contents; fake "Assistant:" labels stay inside user turns; extracted contact details must literally appear in the customer's messages. |
| Hallucination | KB-only rules; prices quoted verbatim; proposal/follow-up drafts containing amounts not present in the KB are rejected in favour of the grounded template. |
| Data integrity | Lead + required activity rows in one `BEGIN IMMEDIATE` transaction; duplicate submissions (same email, service, requirements within 10 minutes) return the original lead. |
| Email | Validated recipients, STARTTLS, 10 s timeout. Nothing is sent automatically except the two notifications on a new lead; follow-ups require owner approval and are claimed atomically so they send at most once. |
| AI availability | 30 s Gemini timeout; errors and malformed output degrade to safe replies. A missing key is reported honestly instead of pretending to answer. |

## 7. Deployment notes

Target: Streamlit Community Cloud (`app/main.py`). Configuration through the Secrets panel.
**SQLite on Community Cloud is not durable**: the container filesystem can be reset on
redeploys/restarts, so stored leads can be lost. This is acceptable for an assessment demo;
for production, the smallest change is pointing `database.py` at a managed database (e.g.
PostgreSQL) — the module boundary already isolates all SQL.
