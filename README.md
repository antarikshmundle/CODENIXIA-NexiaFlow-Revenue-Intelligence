# NexiaFlow AI — AI Revenue Intelligence Platform

An AI-powered business automation assistant for **NexiaFlow Solutions** (a fictional B2B AI
and automation consultancy), built for the Codenixia *AI-Powered Business Automation
Assistant* assessment.

**Stack:** Python 3.11+ · Streamlit · Google Gemini (`gemini-2.5-flash` via `google-genai`) ·
SQLite · Pydantic · smtplib · pytest

> Architecture diagrams and design details: **[architecture.md](architecture.md)** ·
> Demo script and interview prep: **[DEMO.md](DEMO.md)**

---

## 1. Problem

Small B2B service companies lose revenue in the gap between a website visitor's first
question and a sales follow-up: questions go unanswered after hours, requirements are captured
inconsistently, every enquiry looks equally urgent, and follow-ups are slow or forgotten.

## 2. Solution

NexiaFlow AI connects the whole workflow in one app:

**AI chat → detail extraction → quote / human handoff → lead qualification → proposal draft →
follow-up draft → owner approval → email → admin dashboard**

## 3. Key features

| Area | What it does |
|---|---|
| 🤖 **AI Business Assistant** | Multi-turn chat grounded **only** in `knowledge_base/company_info.md`. Structured JSON output with role-tagged history. Extracts service, budget, timeline, company and requirements as the customer mentions them, merges them across turns, and asks at most one natural follow-up question for a missing detail. Never invents details. |
| 📝 **Chat-to-Quote** | One click pre-fills the quote form from the conversation; the customer reviews, edits and explicitly submits. The transcript and summary are stored with the lead. |
| 🙋 **Human handoff** | Customers can ask for a specialist anytime; the assistant also escalates out-of-scope requests (Enterprise pricing, legal/compliance, on-premise, unlisted services). The handoff stores the reason, summary, transcript and linked lead. |
| 🎯 **Lead qualification** | Deterministic, explainable 100-point heuristic (budget fit vs. published prices, timeline, service fit, clarity, business context) → Hot/Warm/Cold. Visible to admins only. |
| ⚙️ **Automation** | Validated, atomic lead storage with duplicate protection, owner alert + customer acknowledgement emails (when SMTP is configured), and a full activity log. |
| 📄 **Proposal & follow-up drafts** | Gemini (or grounded templates) draft proposals and follow-up emails from the lead and conversation. Drafts mentioning prices not in the knowledge base are rejected. |
| ✅ **Owner approval** | Follow-ups are never sent automatically: edit → approve → send, and each approved draft can be sent only once. |
| 📊 **Admin dashboard** | Password-protected KPIs, leads, qualification breakdowns, conversation transcripts, handoff inspector and activity timeline. Customer content is displayed safely as plain text. |

## 4. Tech stack and rationale

| Technology | Why |
|---|---|
| Streamlit | One Python codebase for a chat UI, forms and an admin dashboard; free public hosting. |
| Gemini 2.5 Flash (`google-genai`) | Fast, low-cost, supports JSON schema output (`response_schema`) for reliable typed results. |
| Pydantic | Defines and validates LLM output schemas and all customer input. |
| SQLite (`sqlite3`) | Zero-setup relational storage with transactions; enough for a single-instance demo. |
| smtplib | Standard-library email with STARTTLS; no extra service needed. |
| pytest + Streamlit AppTest | Offline tests of logic **and** real UI flows. |

No LangChain, vector database or extra infrastructure: the knowledge base is small enough to
be placed directly in the system instruction, which keeps answers grounded and the design
easy to explain.

## 5. Architecture overview

```text
Customer ─► Streamlit (app/main.py)
              ├─ AI Business Assistant ─► Gemini (KB-grounded JSON) ─► detail merge
              │     ├─ Chat-to-Quote ─► quote form (prefilled, customer submits)
              │     └─ Human Handoff ─► SQLite (summary + transcript)
              └─ Quote form ─► validation ─► LeadScorer ─► SQLite (atomic) ─► SMTP notifications
Owner ─► Admin Dashboard (app/admin_view.py)
              ├─ lead inspector, qualification breakdown, conversation
              ├─ proposal draft ─► follow-up draft ─► APPROVE ─► send once
              └─ handoff inspector, activity timeline
```

See [architecture.md](architecture.md) for Mermaid component and sequence diagrams.

## 6. Project structure

```
chat-bot/
├── app/
│   ├── main.py          # Streamlit entry: assistant, chat-to-quote, handoff, quote form
│   ├── admin_view.py    # Admin dashboard: auth, inspectors, draft/approval workflow
│   ├── ui_common.py     # navigation + safe (literal) rendering helpers
│   ├── agent.py         # BusinessAssistant: grounded multi-turn Gemini chat + extraction
│   ├── conversation.py  # detail normalisation, merging, missing fields, transcript JSON
│   ├── automation.py    # process_new_lead pipeline, emails, approved follow-up sending
│   ├── revenue_ai.py    # proposal / follow-up drafts with price-grounding guard
│   ├── scorer.py        # 100-point lead scoring (single source of truth)
│   ├── qualifier.py     # deprecated wrapper delegating to scorer.py
│   ├── catalog.py       # services, prices, delivery times, form options (from the KB)
│   ├── validation.py    # server-side input validation and limits
│   ├── database.py      # SQLite schema, migrations, transactions, CRUD
│   └── config.py        # env / st.secrets configuration, admin password policy
├── knowledge_base/company_info.md   # authoritative business facts
├── tests/               # 126 offline pytest tests (logic + Streamlit AppTest UI flows)
├── .streamlit/config.toml
├── .env.example  requirements.txt  architecture.md  DEMO.md  README.md
└── data/                # SQLite database (git-ignored, created automatically)
```

## 7. Installation and local run

**Prerequisites:** Python 3.11+ and Git.

Windows (PowerShell):
```powershell
git clone <repo-url> chat-bot; cd chat-bot
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env          # then edit .env
.\.venv\Scripts\python -m streamlit run app/main.py
```

macOS / Linux:
```bash
git clone <repo-url> chat-bot && cd chat-bot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # then edit .env
streamlit run app/main.py
```

Open http://localhost:8501.

## 8. Configuration

Settings come from environment variables / `.env` first, then Streamlit secrets.

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `production` | Set `development` locally. In production the admin dashboard is **locked** unless `ADMIN_PASSWORD` is strong. |
| `ADMIN_PASSWORD` | — | Production: required, ≥ 10 characters, not a common/default password. Development: empty falls back to `admin123` (local only). |
| `GEMINI_API_KEY` | — | From [Google AI Studio](https://aistudio.google.com/app/apikey). Without it the app runs and the assistant clearly says AI is not configured. |
| `GEMINI_TIMEOUT_SECONDS` | `30` | Per-request timeout. |
| `SMTP_SERVER` / `SMTP_PORT` | `smtp.gmail.com` / `587` | STARTTLS. |
| `SMTP_EMAIL` / `SMTP_PASSWORD` | — | Gmail: enable 2-Step Verification, then create an [App Password](https://myaccount.google.com/apppasswords). |
| `OWNER_NOTIFY_EMAIL` | `SMTP_EMAIL` | Receives new-lead alerts. |
| `DATABASE_PATH` | `data/business_copilot.db` | Optional SQLite location. |

Never commit `.env` (it is git-ignored). Placeholder values from `.env.example` are treated as
"not configured".

## 9. Database behaviour

* Created automatically on first run; **3 demo leads, 5 activities and 1 handoff are seeded
  only if the `leads` table is empty** — existing data is never reseeded or overwritten.
* Schema changes are additive and repeatable (`PRAGMA table_info` + `ALTER TABLE ADD COLUMN`);
  older databases upgrade in place without data loss.
* A lead and its required activity entries are written in one transaction. An identical
  submission (same email, service and requirements within 10 minutes) returns the original
  lead instead of creating a duplicate.
* Customers see a random reference such as `NXF-7K2P9QXM`, not the sequential database id.

## 10. How it works

**AI assistant.** Each turn sends the role-tagged conversation (last 12 messages) and a system
instruction containing the full knowledge base, the rules, and the details already known (as
JSON data). Gemini returns JSON: reply, handoff decision, intent, a running summary and
extracted details. The app validates the details: categories must match the allowed options,
and name/email/company/phone must literally appear in the customer's own messages, otherwise
they are discarded. New values are merged with earlier ones; omitted values never erase
known ones.

**Lead scoring.** A transparent 100-point rubric — see the table in
[architecture.md](architecture.md#4-lead-scoring-v2). Example: a chatbot request with a
₹50k–₹1L budget, an immediate timeline, a 23-word brief and a company name scores
25 + 25 + 15 + 15 + 10 = **90 → Hot**. The score ranks follow-up priority; it is not a
probability of conversion. Customers never see it.

**Chat-to-Quote.** "Get a Quote / Consultation" in the chat copies the extracted details into
the quote form, filling only empty fields. Unknown details stay "Not specified". Nothing is
submitted until the customer presses **Submit Request**; the form clears after success.

**Human handoff.** "Talk to a Human Specialist" (or an assistant escalation) opens a short
form pre-filled with known details. The request stores the reason, conversation summary,
transcript and — if the customer already submitted a quote in this session — the linked lead.

**Proposals and follow-ups.** In the admin lead inspector: *Generate proposal draft* and
*Generate follow-up draft* (scenarios: initial inquiry, after quote, after proposal, request
missing info). With a Gemini key the drafts are AI-written; any price not found in the
knowledge base causes the AI draft to be replaced by a grounded template. Without a key,
templates built from the service catalog are used. Follow-ups: **edit → save → approve →
send**. Edits reset approval; a draft can be sent only once.

## 11. Admin dashboard

Open **Admin Dashboard** and log in with `ADMIN_PASSWORD`.

* **Leads tab:** KPIs, lead table, and the inspector with *Qualification* (point breakdown and
  gates), *Details & conversation* (transcript, status update), *Proposal*, *Follow-up*
  (approval workflow) and *Activity*.
* **Handoffs tab:** reason, question, conversation summary, captured details, transcript,
  linked lead and status updates.
* **Activity tab:** the 50 most recent automation events.

Leads recorded before scoring v2 are shown exactly as recorded, without a point breakdown.

## 12. Testing

```powershell
.\.venv\Scripts\python -m pytest -q
```

126 tests, fully offline (Gemini and SMTP are mocked; each test uses a temporary database;
credentials are blanked by an autouse fixture). Coverage includes configuration and admin
password policy, schema conversion with the installed SDK, role-tagged history and injection
attempts, extraction/merging, scoring boundaries and every option combination, KB/catalog
consistency, migrations on a legacy database, atomic writes, duplicate submissions, the
follow-up approval state machine, email failures without credential leaks, and Streamlit UI
flows (chat, Chat-to-Quote, handoff, quote form, admin login/lockout, inspectors, safe
rendering, proposal → approval → send).

## 13. Deployment (Streamlit Community Cloud)

1. Push the repository to GitHub (`.env`, databases and backups are git-ignored).
2. On [share.streamlit.io](https://share.streamlit.io) create an app: main file `app/main.py`,
   Python 3.12.
3. In **Advanced settings → Secrets** add:
   ```toml
   APP_ENV = "production"
   ADMIN_PASSWORD = "a-long-unique-password"
   GEMINI_API_KEY = "your-key"
   SMTP_SERVER = "smtp.gmail.com"
   SMTP_PORT = "587"
   SMTP_EMAIL = "you@gmail.com"
   SMTP_PASSWORD = "your-app-password"
   OWNER_NOTIFY_EMAIL = "you@gmail.com"
   ```
4. Deploy, then verify: chat answers a pricing question, a quote can be submitted, and the
   admin dashboard opens only with the configured password.

## 14. Known limitations

* **SQLite on Streamlit Community Cloud is not durable** — data can be lost on redeploys or
  container restarts. Fine for a demo; production would move `database.py` to a managed
  database such as PostgreSQL.
* Real Gemini and real SMTP delivery must be verified with real credentials (automated tests
  use mocks by design).
* Chat history lives in the browser session; it is persisted only when the customer submits a
  quote or a handoff.
* Admin login throttling is per browser session; there is a single shared admin password.
* Emails are sent synchronously during submission (10 s timeout each); no retry queue.
* Follow-up questions are guided by the model within the rules; "already asked" tracking is a
  simple heuristic.
* The scoring rubric is a hand-designed heuristic and has not been calibrated on real sales data.
