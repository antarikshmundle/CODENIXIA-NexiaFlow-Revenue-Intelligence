# NexiaFlow — Demo Script & Interview Preparation

## Before presenting (checklist)

1. A real `GEMINI_API_KEY` is configured (locally in `.env`, or in Streamlit Cloud Secrets).
   Run the smoke test in section 4 once — the AI parts of the demo depend on it.
2. `APP_ENV=development` locally **or** a strong `ADMIN_PASSWORD` in production.
3. Optional: SMTP configured with **your own test inbox** as both sender and the lead email.
   Without SMTP, show that the app honestly reports "email delivery is not configured".
4. For a rehearsal, run on a **separate temporary database** (README §7) so demo leads and
   status changes never touch real data. Each AI tool click is a real Gemini request.
5. Open two tabs: the public view and the Admin Dashboard (logged in).
6. Keep `architecture.md` open for the final segment.

## Demo sequence (≈ 9–10 minutes)

| Time | Segment | What to do and say |
|---|---|---|
| 0:00–0:40 | **Introduction** | "NexiaFlow is an AI Business Growth Toolkit: free tools for business owners, plus a sales workspace for the team." The app opens on **Home**: point out the four available tools and the How It Works steps. |
| 0:40–1:40 | **Grounded assistant** | Open the **AI Business Assistant**. Click *What services and pricing tiers do you offer?* — prices match the knowledge base exactly. Ask a follow-up that depends on context. Point out answers come only from `company_info.md`. |
| 1:40–2:30 | **Chat-to-Quote & handoff** | *We run an online store and need a support chatbot, around 70k, within a month.* → **Get a quote** pre-fills the form; submit → random reference, **no internal score**. Optionally ask for a specialist to show the handoff form. |
| 2:30–3:40 | **Growth Audit** | Fill the questionnaire → the **Growth Score is calculated by code** (show "How your score was calculated"); the AI report follows. Explain: Gemini never sets the score; if the AI fails, the score still shows with an honest message. The contact request is optional and needs consent. |
| 3:40–4:30 | **Marketing Strategy** | Generate a strategy for a small business with a part-time team → show the channel limit, the 30-day calendar by week and the budget split in percentages (never invented amounts). |
| 4:30–5:30 | **Automation Finder** | Pick 2–3 processes, mark one as *never automate* → priorities and human-review flags come from code; opportunity cards show trigger, inputs, steps and approval. "NexiaFlow designs automation; it doesn't connect to your tools." |
| 5:30–6:30 | **Admin: leads** | Log in. Leads tab → qualification breakdown, conversation, proposal draft, follow-up draft → approve → send once (or "not configured"). |
| 6:30–7:40 | **Lead Intelligence** | Scores with positive / negative / unknown factors and missing information; generate AI insights for one lead — explain only anonymised business context is sent and the follow-up message is a draft that is never sent. |
| 7:40–8:40 | **Sales Pipeline & Analytics** | Move a lead to *Contacted* (confirmation required) → logged in Activity. Analytics: counts and filters, and the explicit **"Revenue tracking not available yet" / "Conversion rate not available"** panel — explain why. |
| 8:40–9:30 | **Architecture & close** | Component diagram: deterministic scoring vs. validated Gemini reports, data minimisation, SQLite with transactions. Mention 788 offline tests and the known limitations. |

Only demonstrate what you have verified on the actual deployment.

## Short explanations

**Why this stack?** Streamlit gives a chat UI, forms and an admin dashboard in one Python
codebase with free hosting. Gemini (`gemini-3.5-flash-lite` by default) is fast, cheap and supports JSON-schema output.
SQLite needs no server and supports transactions. Everything is explainable in an interview —
no frameworks added just to look advanced.

**How does lead scoring work?** Five signals add up to 100 points: budget fit (35) compares the
customer's budget band with that service's published prices; timeline urgency (25); service
fit (15) checks the service exists and the timeline is realistic for its documented delivery
time; requirement clarity (15) by brief length; business context (10) if a company is given.
≥70 is Hot, 40–69 Warm, <40 Cold, with gates that keep a lead out of Hot if the budget is below
the starting price, the brief is very short, or the timeline is not within a month. It is a
transparent heuristic, not a probability.

**How does multi-turn extraction work?** Every turn sends the role-tagged conversation plus the
details already known. Gemini returns JSON including extracted fields. The app normalises them
to the form's allowed values, drops contact details the customer never typed, and merges them
with earlier turns — new values win, missing values never erase known ones. The list of still
unknown fields lets the assistant ask one useful follow-up question.

**How does human approval protect email automation?** Generated follow-ups are stored as drafts
(`Draft Ready`). Only an admin can approve them; any edit resets approval. Sending first
atomically changes the status from `Approved` to `Sending` in the database, so a double click
cannot send twice; the result is recorded as `Approved & Sent` or `Send Failed`.

## Likely technical questions

1. **How do you prevent hallucinated prices?** The KB is in the system instruction with explicit
   rules; proposal/follow-up drafts are scanned for currency amounts and rejected if any amount
   is not in the KB; scoring and templates use `catalog.py`, which tests verify against the KB.
2. **Why put the whole KB in the prompt instead of RAG?** It is ~7 KB — far below the context
   limit. RAG would add an embedding store and retrieval errors without benefit at this size.
3. **How do you get reliable structured output?** `response_mime_type="application/json"` with
   a Pydantic `response_schema`; responses are validated with Pydantic again, and invalid or
   empty output falls back to a safe reply.
4. **What happens if Gemini is down or the key is missing?** 30 s timeout; errors produce a safe
   message and offer a human. A missing key is shown honestly; the rest of the app still works.
5. **How do you stop prompt injection?** System rules are separate from role-tagged user turns,
   so typed "Assistant:" lines stay user text; the model is told customer text is data; and
   extracted contact details must appear verbatim in the customer's messages.
6. **How do you avoid duplicate leads?** One `BEGIN IMMEDIATE` transaction checks for an
   identical recent submission and inserts the lead with its activity rows; the form resets.
7. **What if logging fails after the lead is saved?** Post-commit steps are best-effort and
   never raise, so the customer is never told a saved lead failed.
8. **How is the admin page protected?** Fail-closed password policy in production, constant-time
   comparison, lockout after 5 failures, idle timeout, and literal rendering of customer text.
9. **How are schema changes handled?** `PRAGMA table_info` checks and additive
   `ALTER TABLE ADD COLUMN`; tested on a legacy database copy; existing rows untouched.
10. **How is it tested without API keys?** Fake Gemini clients return real SDK response objects;
    SMTP is mocked; Streamlit AppTest drives the real UI against temporary databases.

## Architecture / design questions

1. **Why separate `scorer.py`, `conversation.py` and `automation.py`?** Pure, testable logic
   without Streamlit; the UI only orchestrates.
2. **Why deterministic scoring instead of asking the LLM?** Same input → same score, every point
   explainable and testable; an LLM score can't be audited or reproduced reliably.
3. **Where is the human in the loop?** Handoffs go to people; proposals/follow-ups are drafts;
   emails need explicit approval.
4. **How would you scale it?** Managed Postgres instead of SQLite, a background job queue for
   emails, per-user admin accounts, and rate limiting at the edge.
5. **Why store conversations as JSON in a column?** One read per lead/handoff, simple schema,
   size-capped; a separate messages table is the next step if analytics are needed.

## Toolkit, privacy and analytics questions

1. **Why are the scores not AI-generated?** Same answers → same score; every point is explainable
   and tested. Gemini only writes narrative, and a report that contradicts the code's priorities
   or review flags is rejected.
2. **What is sent to Gemini for lead insights?** Only anonymised business context: service,
   budget band, timeline, status, scrubbed requirement text and the deterministic factors — never
   names, emails, phones, company names or references. Tests inspect the actual request payload.
3. **Why no revenue or conversion rate?** The database stores budget ranges, not confirmed deal
   values, and "Closed" doesn't record won vs. lost. Showing either would be invented. The fix
   is three optional columns recorded at close time.
4. **Does the dashboard load all customer data?** No — slim rows with derived facts only; one full
   record is loaded when an admin inspects a lead or requests AI insights for it.
5. **What happens when Gemini returns something wrong?** Schema and content checks reject it
   (missing sections, invented amounts, guarantees, promises in drafts); the page shows the
   deterministic result and an honest message.

## Limitations & future improvements

1. SQLite on Streamlit Community Cloud is not durable → managed database.
2. Synchronous SMTP → background queue with retries.
3. One shared admin password, session-based throttling → real accounts and server-side limits.
4. Heuristic scoring not calibrated on real outcomes → learn weights from closed-won data.
5. Chat history persists only when a quote/handoff is submitted → optional transcript storage
   with consent.
6. No revenue or conversion tracking → outcome, deal value and closed-date fields.
7. No email or WhatsApp automation configured; follow-up drafts are never sent automatically.
8. No AI sales summary; analytics are deterministic only.
9. Live AI verification gaps: the Automation report has no live response accepted under its
   final rules, and the hardened Lead insights draft prompt has not been re-verified live.
