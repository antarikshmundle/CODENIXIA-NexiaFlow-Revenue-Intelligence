# NexiaFlow — AI Business Growth Toolkit

*Discover opportunities. Automate operations. Grow smarter.*

A Streamlit application for **NexiaFlow Solutions** (a fictional B2B AI and automation
consultancy). It started as the Codenixia *AI-Powered Business Automation Assistant* assessment
(grounded AI assistant, lead capture, storage, automation, password-protected admin dashboard)
and now also offers four free public AI tools and an admin-only sales workspace.

**Stack:** Python 3.12 · Streamlit 1.67 · Google Gemini (`gemini-3.5-flash-lite` by default, via
`google-genai`) · SQLite · Pydantic · smtplib · pytest

> Architecture and design details: **[architecture.md](architecture.md)** ·
> Demo script: **[DEMO.md](DEMO.md)**

---

## 1. What the application does

**For visitors (public, no sign-up):**

| Tool | What it does | Where the numbers come from |
|---|---|---|
| 🏠 **Home** | Landing page (default view): product introduction, free-tools directory, How It Works, assistant and consultation sections, in-page navigation. Static content — no AI calls, nothing stored. | — |
| 📈 **AI Business Growth Audit** | Six-section questionnaire → Growth Score (0–100) with a Marketing / Sales / Retention / Operations breakdown → AI-written report (summary, strengths, bottlenecks, observations for all four categories, 3–5 recommendations, action plan, KPIs, labelled assumptions) → optional consented contact request. | Score: fixed rules in code. Report: Gemini. |
| 📣 **AI Marketing Strategy Generator** | Three-section questionnaire → AI strategy with 12 sections: summary, persona, positioning, channels and execution, campaigns, content pillars, a 30-day content calendar, budget split in percentages, funnel, KPIs, first seven actions, assumptions. Channel count is capped by the stated team capacity. | Gemini, validated against the answers. |
| ⚙️ **AI Automation Opportunity Finder** | Questionnaire about repetitive processes (with per-process workload questions) → Automation Opportunity Score (0–100), High/Medium/Low priority per process and human-review flags → AI report with one opportunity card per process (trigger, inputs, output, workflow steps, tool categories, integrations, dependencies, approval, complexity), risks, roadmap, KPIs and first actions. Designs automation only — NexiaFlow does not connect to or run any external tool. | Score, priorities and review flags: fixed rules in code. Report: Gemini. |
| 🤖 **AI Business Assistant** | Multi-turn chat grounded only in `knowledge_base/company_info.md`; extracts service, budget, timeline, company and requirements across turns; Chat-to-Quote pre-fills the quote form; human specialist handoff. | Gemini, with price grounding. |
| 📝 **Get a Quote / Consultation** | Validated quote form → stored lead with a random reference (e.g. `NXF-7K2P9QXM`). | — |

**For the business owner (Admin Dashboard, password-protected):** eight tabs —
Command Center, Revenue Recovery, Leads (inspector, proposal and follow-up drafts with
approval), Handoffs, Activity, **Lead Intelligence**, **Sales Pipeline** and **Sales Analytics**
(see section 6).

## 2. Deterministic scores vs. Gemini-generated content

Every number that ranks or scores something is calculated by application code with fixed,
documented rules; Gemini never sets or changes a score, priority or review requirement.

| Calculated in code (same input → same result) | Written by Gemini (validated, never trusted blindly) |
|---|---|
| Lead heuristic score Hot/Warm/Cold (`scorer.py`) | Assistant replies (`agent.py`) |
| Growth Score (`growth_audit.py`) | Growth Audit report (`audit_report.py`) |
| Automation Opportunity Score, process priorities, human-review flags (`automation_finder.py`) | Marketing strategy (`marketing_report.py`) |
| Lead Intelligence Score and bands (`lead_intelligence.py`) | Automation opportunity report (`automation_report.py`) |
| Sales analytics counts (`sales_analytics.py`) | Lead insights for one lead (`lead_insights.py`) |
| Revenue Recovery alerts (`recovery_engine.py`) | Proposal / follow-up drafts (`revenue_ai.py`) |

Every Gemini output uses a Pydantic JSON schema and extra content checks. A report that is
malformed, incomplete, mentions money amounts that are not in the user's data, promises
guaranteed results, or contradicts the deterministic results is **rejected, not repaired**; the
page then shows the deterministic part with an honest message and never a substitute report.

## 3. Privacy and data minimisation

* **Admin-only data.** Lead Intelligence, Sales Pipeline and Sales Analytics are rendered only
  after the existing admin login (`admin_view.render_admin_view` returns before the tabs are
  created otherwise). Nothing about leads appears on public pages.
* **No bulk loading of full lead records.** The dashboard reads slim rows:
  `get_lead_list()` for the Leads table and `get_lead_analysis_rows()` for Lead Intelligence,
  the pipeline and analytics. The latter returns status, source, dates, service, budget band,
  timeline, follow-up status, the stored heuristic score and *derived facts only*
  (`has_company`, `has_phone`, `detail_chars`, `user_turns`) — never names, emails, phones,
  company names, requirement text, transcripts or drafts. A full record is loaded with
  `get_lead()` only for the lead an admin opens in the inspector, or when an admin presses
  *Generate AI insights* for one lead. Tests fail if the dashboard calls `get_all_leads()`.
* **No personal data sent to Gemini for lead insights.** `anonymized_context()` sends business
  context only; names, emails, phones, company names and reference codes are never included,
  and customer-written text is scrubbed of the lead's own identifiers and of any email
  address, phone number or URL. Public tools send only the questionnaire answers the visitor
  typed (no contact details are asked for before the result).
* **Pipeline and analytics views** show references, service, source, dates, status and scores —
  no names or contact details. Status changes are logged with the lead reference only.
* Customer-written text is rendered literally (`st.text`, dataframes or HTML-escaped).

## 4. Tech stack and rationale

| Technology | Why |
|---|---|
| Streamlit | One Python codebase for public tools, chat, forms and the admin dashboard. |
| Gemini (`google-genai`) | Fast, low-cost, supports JSON-schema output (`response_schema`). |
| Pydantic | Validates all user input and every LLM response. |
| SQLite (`sqlite3`) | Zero-setup relational storage with transactions; suitable for a single-instance demo. |
| smtplib | Standard-library email with STARTTLS (only used when SMTP is configured). |
| pytest + Streamlit AppTest | Offline tests of logic **and** real UI flows. |

No LangChain, vector database or extra infrastructure: the knowledge base (~7 KB) fits in the
system instruction.

## 5. Project structure

```
chat-bot/
├── app/
│   ├── main.py                # entry point: navigation, assistant, chat-to-quote, handoff, quote form
│   ├── home_view.py           # Home landing page (static)
│   ├── growth_audit.py        # Growth Audit questionnaire, validation, deterministic Growth Score
│   ├── audit_report.py        # Gemini Growth Audit report (validated)
│   ├── growth_audit_view.py   # Growth Audit page (+ optional consented contact request)
│   ├── marketing_strategy.py  # Marketing questionnaire, validation, team-capacity channel limits
│   ├── marketing_report.py    # Gemini marketing strategy (validated)
│   ├── marketing_view.py      # Marketing Strategy page
│   ├── automation_finder.py   # Automation questionnaire, deterministic score, priorities, review flags
│   ├── automation_report.py   # Gemini automation opportunity report (validated)
│   ├── automation_view.py     # Automation Opportunity Finder page
│   ├── admin_view.py          # Admin dashboard: auth, tabs, lead inspector, draft/approval workflow
│   ├── command_center.py      # Command Center tab
│   ├── recovery_engine.py     # deterministic Revenue Recovery rules R1–R8 (no I/O)
│   ├── recovery_ui.py         # Revenue Recovery tab
│   ├── lead_intelligence.py   # deterministic Lead Intelligence Score (read-only)
│   ├── lead_insights.py       # anonymised Gemini lead insights (validated)
│   ├── lead_intel_ui.py       # Lead Intelligence tab
│   ├── sales_analytics.py     # deterministic sales metrics (read-only)
│   ├── pipeline_ui.py         # Sales Pipeline and Sales Analytics tabs
│   ├── agent.py               # grounded multi-turn Gemini assistant + extraction
│   ├── gemini_support.py      # Gemini usage limits and safe error descriptions
│   ├── grounding.py           # price parser; unsupported-price replacement
│   ├── conversation.py        # detail normalisation/merging, transcript JSON
│   ├── automation.py          # lead pipeline, notification emails, approved follow-up sending
│   ├── revenue_ai.py          # proposal / follow-up drafts
│   ├── scorer.py              # 100-point heuristic lead score (Hot/Warm/Cold)
│   ├── qualifier.py           # deprecated wrapper delegating to scorer.py
│   ├── catalog.py             # services, prices, options (mirrors the KB)
│   ├── validation.py          # server-side input validation and limits
│   ├── business_hours.py      # Mon–Fri 09:00–18:00 IST arithmetic, timestamp parsing
│   ├── database.py            # SQLite schema, migrations, transactions, queries, usage counter
│   ├── ui_theme.py            # design tokens and scoped stylesheets
│   ├── ui_common.py           # navigation and safe rendering helpers
│   └── config.py              # env / st.secrets / .env configuration, admin password policy
├── knowledge_base/company_info.md   # authoritative business facts
├── tests/                     # offline pytest suite (logic + Streamlit AppTest UI flows)
├── .streamlit/config.toml
├── .env.example  requirements.txt  architecture.md  DEMO.md  README.md
└── data/                      # SQLite database (git-ignored, created automatically)
```

## 6. Admin workflow

Open **Admin Dashboard** and log in with `ADMIN_PASSWORD`.

* **Command Center** — KPI cards from stored records, follow-up approval queue, priority
  shortlist, recent activity (read-only).
* **Revenue Recovery** — explainable follow-up alerts from fixed rules R1–R8 (read-only; no
  revenue claims).
* **Leads** — lead table and inspector: qualification breakdown, details and conversation,
  status update, proposal draft, follow-up draft → edit → **approve** → send once.
* **Handoffs / Activity** — specialist requests and the audit trail.
* **Lead Intelligence** — Lead Intelligence Score (0–100) per lead with factors labelled
  positive, negative or unknown, missing information, an advisory next action, filters
  (priority, status, intent channel, specialist request) and optional anonymised AI insights for
  one lead (cached per session; max 5 per session). The suggested follow-up message is a
  **draft only, shown read-only and never sent**; drafts that promise an unconfirmed next step
  (a call, "a specialist will be in touch", something "scheduled") are rejected.
* **Sales Pipeline** — leads grouped by their stored status (New, Contacted, Qualified,
  Closed). An admin can move one lead to another valid status after ticking a confirmation box;
  the change is logged as "Status Changed" with the lead reference. Scores, follow-ups and
  emails are not affected.
* **Sales Analytics** — counts from stored data with date, status and source filters: leads,
  open/closed, by status, by source, by Lead Intelligence priority, by heuristic score,
  specialist requests, leads with a logged status change, and new leads per week (UTC; leads
  without a valid timestamp are counted separately). **Revenue and conversion rate are shown as
  not available** (see section 11).

## 7. Installation and local run

**Prerequisites:** Python 3.12 and Git (verified with Python 3.12.10; other versions untested).

Windows (PowerShell):
```powershell
git clone <repo-url> chat-bot; cd chat-bot
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env          # then edit .env (Gemini key, admin password)
.\.venv\Scripts\python -m streamlit run app/main.py
```

macOS / Linux:
```bash
git clone <repo-url> chat-bot && cd chat-bot
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # then edit .env
streamlit run app/main.py
```

Open http://localhost:8501.

**Safe local testing with a separate database** (keeps your real database untouched and the
app off your network):
```powershell
$env:DATABASE_PATH = Join-Path $env:TEMP "nexiaflow-dev\nexiaflow_dev.db"
New-Item -ItemType Directory -Force -Path (Split-Path $env:DATABASE_PATH) | Out-Null
.\.venv\Scripts\python.exe -m streamlit run app/main.py --server.address 127.0.0.1 --server.port 8502
```
This server still reads `.env`, so AI features make real Gemini requests if a key is set.

## 8. Configuration

Settings come from environment variables / `.env` first, then Streamlit secrets. Never commit
`.env` (git-ignored); placeholder values from `.env.example` count as "not configured".

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `production` | Set `development` locally. In production the admin dashboard is **locked** unless `ADMIN_PASSWORD` is strong. |
| `ADMIN_PASSWORD` | — | Production: required, ≥ 10 characters, not a common/default password. Development: empty falls back to `admin123` (local only). |
| `GEMINI_API_KEY` | — | Without it the app runs; AI features say clearly that AI is not configured. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model for all Gemini features. |
| `GEMINI_TIMEOUT_SECONDS` | `30` | Per-request timeout. |
| `GEMINI_SESSION_LIMIT` | `30` | Max assistant chat requests per visitor session. |
| `GEMINI_DAILY_LIMIT` | `100` | Max Gemini requests per UTC day across all features and users, counted atomically in SQLite. |
| `SMTP_SERVER` / `SMTP_PORT` | `smtp.gmail.com` / `587` | STARTTLS. |
| `SMTP_EMAIL` / `SMTP_PASSWORD` | — | Leave empty to disable email (the app logs "Skipped"). |
| `OWNER_NOTIFY_EMAIL` | `SMTP_EMAIL` | Receives new-lead alerts when SMTP is configured. |
| `DATABASE_PATH` | `data/business_copilot.db` | Optional SQLite location (use a temporary path for local testing). |

Per-tool session caps (not configurable): Growth Audit and Marketing Strategy 3, Automation
Finder 3, Lead insights 5 per browser session — on top of the daily limit. A shell variable
wins over the same key in `.env`; settings are read once at start-up, so restart after edits.

## 9. Database behaviour

* Created automatically on first run; **3 demo leads, 5 activities and 1 handoff are seeded only
  if the `leads` table is empty** — existing data is never reseeded or overwritten.
* Schema changes are additive and repeatable (`ALTER TABLE ADD COLUMN`); no migration was added
  by the toolkit phases.
* A lead and its required activity entries are written in one transaction; an identical
  submission within 10 minutes returns the original lead.
* Lead statuses: New, Contacted, Qualified, Closed. Lead sources: `form`, `chat` (Growth Audit
  contact requests are stored as `form`; their origin is visible in the activity log).
* Public tool answers (Growth Audit, Marketing, Automation) are **not stored** unless a visitor
  submits the optional Growth Audit contact request.
* No deal values, payments or won/lost outcomes are stored.

## 10. Testing

```powershell
.\.venv\Scripts\python -m pytest -q
```

788 tests at the time of writing, fully offline: Gemini is replaced by fake clients that return
real SDK response objects, SMTP connections are blocked, credentials are blanked, every test uses
a temporary database, and a session guard fails the run if the live database file changes.
Coverage includes the original assessment flows (config, scoring, extraction, grounding, usage
limits, follow-up state machine, admin security, UI flows) and every toolkit feature:
questionnaire validation, deterministic scores, report schemas and every content rule,
failure/limit handling, PII removal before Gemini requests, summary-row vs. full-record score
parity, admin-only access, no database mutation, no automatic emails, and navigation.

**External verification (real Gemini, fictional data, temporary databases, one request each):**

| Feature | Result |
|---|---|
| AI Business Assistant | Real replies verified in Phase 6C (grounded prices, multi-turn context, unanswerable question). |
| Growth Audit report | Accepted with all sections; every number grounded in the answers. |
| Marketing strategy | Accepted with all 12 sections (budget 100%, channel cap respected). The later prompt guidance for 2–4 campaigns and 3–4 pillars has not been re-verified live. |
| Automation report | Two live responses were rejected by validation rules that were then corrected (approval text only required when approval is required; Low-priority processes may be omitted). Both saved responses pass the current rules offline; **no live request has been accepted end to end under the final rules.** |
| Lead insights | Accepted; no personal identifier in the request or response. The draft in that response promised "a specialist will be in touch shortly", which the later hardening now **rejects**; the hardened prompt has not been re-verified live. |

Also verified: headless-browser QA (Chrome, 390 / 768 / 1440 px) of all public tools and admin
tabs on temporary databases with Gemini and SMTP disabled. **Not verified:** real SMTP delivery
(SMTP not configured), Python versions other than 3.12.

## 11. Known limitations

* **Revenue tracking is not available.** Leads store a stated budget range, not a confirmed deal
  value or payment; no revenue is shown or estimated.
* **Conversion rate is not available.** The `Closed` status does not distinguish Won from Lost.
  The smallest safe schema change (not implemented) would be three optional, additive lead
  columns — deal outcome, confirmed deal value and closed date — recorded only when an admin
  closes a lead.
* **No AI sales summary** is implemented; Sales Analytics is deterministic only.
* **No email or WhatsApp automation is configured.** SMTP sending is implemented (new-lead
  notifications; owner-approved follow-ups sent once) but not configured in the verified
  environment; there is no WhatsApp integration. Lead Intelligence follow-up messages are drafts
  only and are never sent automatically.
* **SQLite on Streamlit Community Cloud is not durable** across every restart/redeploy; there is
  no automated backup or tested restore. Suitable for a controlled demo, not for production
  customer storage.
* **Growth Audit leads are not distinguishable in analytics** (stored with source `form`).
* **No stage history**: only the latest logged status change per lead is available.
* **Live AI verification gaps** — see the table in section 10.
* AI report quality is enforced structurally (schemas, required sections, grounding checks), not
  by judging content quality; a complete but weak report can still be shown.
* Session caps reset in a new browser session; the daily limit is the global safeguard.
* Admin access: one shared password, per-session lockout; on phones the eight admin tabs scroll
  horizontally.
* Branding leftovers: the browser tab title ("NexiaFlow AI | Revenue Intelligence Platform") and
  the Admin page eyebrow ("Revenue Intelligence Control Center") still use the earlier name.
* Scores are hand-designed heuristics, not calibrated on real sales outcomes, and never predict
  whether a lead will buy.
* Emails (when configured) are sent synchronously during submission; no retry queue.

## 12. Deployment (Streamlit Community Cloud)

1. Push the repository to GitHub (`.env`, databases and backups are git-ignored).
2. Create an app on [share.streamlit.io](https://share.streamlit.io): main file `app/main.py`,
   **Python 3.12** in Advanced settings.
3. Add Secrets (placeholders — use your own values, and a random admin password of 16+
   characters): `APP_ENV = "production"`, `ADMIN_PASSWORD`, `GEMINI_API_KEY`; leave the SMTP
   settings out unless you want email, because when configured every new lead triggers an owner
   alert and a customer acknowledgement.
4. Reboot the app after changing Secrets.

Never deploy with `APP_ENV = "development"` (it accepts the weak local password). The toolkit
features on the `phase1-growth-toolkit` branch have not been deployed.
