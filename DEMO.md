# NexiaFlow AI — Demo Script & Interview Preparation

## Before presenting (checklist)

1. A real `GEMINI_API_KEY` is configured (locally in `.env`, or in Streamlit Cloud Secrets).
   Run the smoke test in section 4 once — the AI parts of the demo depend on it.
2. `APP_ENV=development` locally **or** a strong `ADMIN_PASSWORD` in production.
3. Optional: SMTP configured with **your own test inbox** as both sender and the lead email.
   Without SMTP, show that the app honestly reports "email delivery is not configured".
4. Open two tabs: the customer view and the Admin Dashboard (logged in).
5. Keep `architecture.md` open for the final segment.

## Demo sequence (≈ 6–7 minutes)

| Time | Segment | What to do and say |
|---|---|---|
| 0:00–0:40 | **Introduction** | "Small B2B service firms lose leads between the first question and the sales follow-up. NexiaFlow AI turns conversations into qualified, followed-up leads: chat → extraction → quote/handoff → scoring → proposal → approved follow-up." |
| 0:40–1:40 | **Grounded assistant** | Click *What services and pricing tiers do you offer?* — prices match the knowledge base exactly. Ask *What is your refund policy?* Point out answers come only from `company_info.md`. |
| 1:40–2:40 | **Multi-turn extraction** | Type: *We run an online store and need a support chatbot.* → assistant answers and asks one question (e.g. budget). Reply: *Around 70k, we're ShopKart.* Then *We'd like it within a month.* Open "What we've understood so far": service, budget band, company, timeline. Mention: nothing is guessed — unknown fields stay empty; contact details are kept only if the customer typed them. |
| 2:40–3:30 | **Chat-to-Quote & handoff** | Click **Get a Quote / Consultation** → form is pre-filled; add name/email, adjust a field, submit → confirmation shows a random reference, **no internal score**. Back in chat: *Can you deploy an air-gapped on-prem LLM?* → assistant escalates; submit the handoff form. |
| 3:30–4:40 | **Admin dashboard** | Log in. KPIs → select the new lead → *Qualification*: 100-point breakdown with reasons and gates. *Details & conversation*: transcript and summary saved from the chat. *Handoffs* tab: reason, summary, transcript, linked lead. Show the *Activity* tab audit trail. |
| 4:40–5:40 | **Proposal & follow-up** | *Generate proposal draft* — prices only from the KB, missing items marked "to be confirmed". *Generate follow-up draft* → edit a line → **Save** → **Approve** → **Send** (or show the "not configured" message). Explain: nothing is emailed without owner approval, and it can only be sent once. |
| 5:40–6:30 | **Architecture & close** | Show the component diagram: Streamlit, Gemini with JSON schemas, SQLite with transactions, SMTP. Key differentiator: one connected revenue workflow with explainable scoring and human approval. Mention 489 offline tests. |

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

## Limitations & future improvements

1. SQLite on Streamlit Community Cloud is not durable → managed database.
2. Synchronous SMTP → background queue with retries.
3. One shared admin password, session-based throttling → real accounts and server-side limits.
4. Heuristic scoring not calibrated on real outcomes → learn weights from closed-won data.
5. Chat history persists only when a quote/handoff is submitted → optional transcript storage
   with consent.
