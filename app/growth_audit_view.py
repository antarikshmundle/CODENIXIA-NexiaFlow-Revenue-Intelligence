"""AI Business Growth Audit page: questionnaire → deterministic Growth Score → AI report →
optional, consented contact request.

UI only. Validation and scoring live in `app/growth_audit.py`, the Gemini report in
`app/audit_report.py`, and contact details go through the existing lead pipeline
(`app.automation.process_new_lead`: validation, scoring, duplicate protection, activity log).
Viewing the audit never requires contact details. Every model- or customer-written string is
HTML-escaped before display.
"""

from __future__ import annotations

import html
import sqlite3

import streamlit as st

from app import growth_audit as ga
from app.audit_report import GrowthAuditAI, ReportResult
from app.automation import LeadValidationError, process_new_lead
from app.catalog import BUDGET_OPTIONS, SERVICE_OPTIONS
from app.ui_theme import quote_section_html
from app.validation import MAX_EMAIL, MAX_NAME, MAX_PHONE

RESULT_KEY = "ga_result"          # {"answers": dict, "score": AuditScore, "report": ..., "error": str}
LEAD_KEY = "ga_lead"              # {"reference": str, "duplicate": bool} after a contact request
REPORTS_USED_KEY = "ga_reports_used"
MAX_REPORTS_PER_SESSION = 3       # protects the shared Gemini quota
SESSION_LIMIT_MESSAGE = ("You've reached the maximum number of AI reports for this session. Your "
                         "Growth Score above is complete; the written report was not generated.")
PLACEHOLDER = "Select an option"

HERO_HTML = (
    '<div class="nf-hero">'
    '<div class="nf-eyebrow"><span class="nf-dot"></span>Free AI tool · about 3 minutes · '
    'no sign-up</div>'
    '<h1 class="nf-hero-title">AI Business Growth Audit</h1>'
    '<p class="nf-hero-sub">Answer a few questions about how you win, convert and keep customers '
    'and how you run day-to-day work. You get a transparent Growth Score and an AI-written '
    'action plan based only on your answers.</p>'
    '</div>'
)
PROGRESS_HTML = (
    '<ol class="nf-audit-steps" aria-label="Questionnaire sections">'
    + "".join(f'<li><span class="nf-step">{i}</span>{name}</li>'
              for i, name in enumerate(ga.SECTIONS, 1))
    + '</ol>'
)


def _select(label: str, options, key: str, column=None, **kwargs) -> None:
    (column or st).selectbox(label, list(options), index=None, placeholder=PLACEHOLDER, key=key,
                             **kwargs)


def _questionnaire() -> bool:
    """Render the questionnaire form. Returns True when it was submitted."""
    with st.container(key="nf_audit_form"), st.form("growth_audit_form", border=False):
        st.html(quote_section_html("01", "Business profile", "Who you are and where you are today."))
        left, right = st.columns(2)
        left.text_input("Business name *", key="ga_business_name", max_chars=150)
        _select("Industry *", ga.INDUSTRIES, "ga_industry", right)
        _select("Business stage *", ga.STAGES, "ga_stage", left)
        _select("Business size *", ga.SIZES, "ga_size", right)

        st.html(quote_section_html("02", "Customer acquisition", "How new customers find you."))
        st.multiselect("Main marketing channels *", list(ga.CHANNELS), key="ga_channels",
                       placeholder="Choose one or more")
        left, right = st.columns(2)
        _select("How consistently do new leads come in? *", ga.LEAD_CONSISTENCY,
                "ga_lead_consistency", left)
        _select("Biggest customer acquisition challenge *", ga.ACQUISITION_CHALLENGES,
                "ga_acquisition_challenge", right)

        st.html(quote_section_html("03", "Sales", "How enquiries turn into customers."))
        left, right = st.columns(2)
        _select("How many enquiries become customers? *", ga.CONVERSION, "ga_conversion", left)
        _select("How do you handle the sales process? *", ga.SALES_PROCESS, "ga_sales_process", right)
        _select("Main sales bottleneck *", ga.SALES_BOTTLENECKS, "ga_sales_bottleneck", left)

        st.html(quote_section_html("04", "Customer retention", "How you keep customers coming back."))
        left, right = st.columns(2)
        _select("Repeat customers *", ga.REPEAT_CUSTOMERS, "ga_repeat_customers", left)
        _select("Do you collect customer feedback? *", ga.FEEDBACK, "ga_feedback", right)
        st.multiselect("Retention practices you use *", list(ga.RETENTION_PRACTICES),
                       key="ga_retention_practices", placeholder="Choose one or more")

        st.html(quote_section_html("05", "Operations", "How day-to-day work gets done."))
        left, right = st.columns(2)
        _select("How much of your work is manual or repetitive? *", ga.MANUAL_WORK,
                "ga_manual_work", left)
        _select("Main operational inefficiency *", ga.INEFFICIENCIES, "ga_inefficiency", right)
        st.multiselect("Tools you use today *", list(ga.TOOLS), key="ga_tools",
                       placeholder="Choose one or more")

        st.html(quote_section_html("06", "Growth goals", "What you want to achieve next."))
        left, right = st.columns(2)
        _select("Primary business objective *", ga.OBJECTIVES, "ga_objective", left)
        _select("How soon do you want to act? *", ga.URGENCY, "ga_urgency", right)
        _select("Investment you could make in improvements *", ga.BUDGETS, "ga_budget", left)
        st.text_area("Your biggest current challenge *", key="ga_biggest_challenge", height=100,
                     max_chars=ga.MAX_CHALLENGE,
                     placeholder="e.g. Enquiries come in on WhatsApp and we lose track of who "
                                 "needs a follow-up.")
        st.caption("Fields marked * are required. Your answers are used only to calculate your "
                   "score and write your report; they are not saved unless you choose to send "
                   "your contact details afterwards.")
        return st.form_submit_button("Generate My Growth Audit", type="primary",
                                     icon=":material/insights:")


def _run_audit() -> bool:
    """Validate, score and (if allowed) request the AI report; store the result for display.
    Returns True when a new result was stored."""
    raw = {field: st.session_state.get(f"ga_{field}") for field in ga.AuditAnswers.model_fields}
    answers, errors = ga.validate_answers(raw)
    if answers is None:
        for message in errors:
            st.error(message)
        return False
    score = ga.score_audit(answers)
    used = st.session_state.get(REPORTS_USED_KEY, 0)
    if used >= MAX_REPORTS_PER_SESSION:
        result = ReportResult(None, SESSION_LIMIT_MESSAGE)
    else:
        with st.spinner("Generating your Growth Audit…"):
            result = GrowthAuditAI().generate_report(answers, score)
        if result.gemini_called:
            st.session_state[REPORTS_USED_KEY] = used + 1
    st.session_state[RESULT_KEY] = {"answers": answers.model_dump(), "score": score,
                                    "report": result.report, "error": result.error}
    st.session_state.pop(LEAD_KEY, None)
    return True


# ---------------------------------------------------------------- results

def _e(text: object) -> str:
    return html.escape(str(text))


def score_html(score: ga.AuditScore) -> str:
    cats = "".join(
        f'<div class="nf-audit-cat"><div class="nf-audit-cat-head"><span>{c.name}</span>'
        f'<b>{c.points}<small>/{c.max_points}</small></b></div>'
        f'<div class="nf-audit-bar"><span style="width:{c.percent}%"></span></div></div>'
        for c in score.categories)
    return (
        '<div class="nf-audit-score">'
        f'<div class="nf-audit-total"><div class="nf-audit-number">{score.total}<small>/100</small>'
        f'</div><span class="nf-chip nf-chip--live"><b>{_e(score.band)}</b></span></div>'
        f'<div class="nf-audit-meaning"><strong>What this means</strong><p>{_e(score.meaning)}</p>'
        f'<p class="nf-audit-note">{_e(ga.SCORE_EXPLANATION)}</p></div>'
        '</div>'
        f'<div class="nf-audit-cats">{cats}</div>'
    )


def _list_html(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{_e(i)}</li>" for i in items) + "</ul>" if items else "<p>—</p>"


def report_html(report) -> str:
    """Escaped HTML for a validated `AuditReport`."""
    obs = "".join(f'<li><strong>{_e(o.category)}</strong> — {_e(o.observation)}</li>'
                  for o in report.category_observations)
    recs = "".join(f'<li><span class="nf-step">{i}</span><div><strong>{_e(r.title)}</strong>'
                   f'<span>{_e(r.rationale)}</span></div></li>'
                   for i, r in enumerate(report.recommendations, 1))
    plan = report.action_plan
    kpis = "".join(f'<li><strong>{_e(k.name)}</strong> — {_e(k.why)}</li>' for k in report.kpis)
    assumptions = (f'<div class="nf-audit-block"><h3>Assumptions (not stated in your answers)</h3>'
                   f'{_list_html(report.assumptions)}</div>' if report.assumptions else "")
    return (
        '<div class="nf-audit-report">'
        f'<div class="nf-audit-block"><h3>Executive summary</h3><p>{_e(report.executive_summary)}</p></div>'
        '<div class="nf-audit-two">'
        f'<div class="nf-audit-block"><h3>Current strengths</h3>{_list_html(report.strengths)}</div>'
        f'<div class="nf-audit-block"><h3>Main growth bottlenecks</h3>{_list_html(report.bottlenecks)}</div>'
        '</div>'
        f'<div class="nf-audit-block"><h3>Category observations</h3><ul>{obs}</ul></div>'
        f'<div class="nf-audit-block"><h3>Prioritised recommendations</h3>'
        f'<ol class="nf-audit-recs">{recs}</ol></div>'
        '<div class="nf-audit-block"><h3>Action plan</h3><div class="nf-audit-plan">'
        f'<div><h4>Immediate · next 2 weeks</h4>{_list_html(plan.immediate)}</div>'
        f'<div><h4>Short term · 1–3 months</h4>{_list_html(plan.short_term)}</div>'
        f'<div><h4>Medium term · 3–6 months</h4>{_list_html(plan.medium_term)}</div>'
        '</div></div>'
        f'<div class="nf-audit-block"><h3>KPIs to track</h3><ul>{kpis}</ul></div>'
        f'{assumptions}'
        '<p class="nf-audit-note">AI-generated from your answers and the Growth Score above. It is '
        'guidance, not verified facts or professional advice.</p>'
        '</div>'
    )


def _render_results(result: dict) -> None:
    score: ga.AuditScore = result["score"]
    with st.container(key="nf_audit_result"):
        st.html('<div class="nf-home-kicker">Your results</div>'
                '<h2 class="nf-home-h2">Growth Score</h2>')
        st.html(score_html(score))
        with st.expander("How your score was calculated"):
            rows = [{"Category": c.name, "Factor": f.label, "Your answer": f.answer,
                     "Points": f"{f.points} / {f.max_points}"}
                    for c in score.categories for f in c.factors]
            st.dataframe(rows, hide_index=True, width="stretch")
        st.html('<h2 class="nf-home-h2">AI Growth Audit report</h2>')
        if result["report"] is not None:
            st.html(report_html(result["report"]))
        else:
            st.warning(result["error"], icon=":material/info:")
        if st.button("Start a new audit", key="ga_restart", type="tertiary",
                     icon=":material/restart_alt:"):
            for key in [RESULT_KEY, LEAD_KEY, *(f"ga_{f}" for f in ga.AuditAnswers.model_fields)]:
                st.session_state.pop(key, None)
            st.rerun()


def _lead_summary(answers: dict, score: ga.AuditScore) -> str:
    cats = ", ".join(f"{c.name} {c.points}/{c.max_points}" for c in score.categories)
    return (f"AI Business Growth Audit — Growth Score {score.total}/100 ({score.band}); {cats}. "
            f"Industry: {answers['industry']}; size: {answers['size']}; objective: "
            f"{answers['objective']}. Biggest challenge: {answers['biggest_challenge']}")


def _render_contact(result: dict) -> None:
    with st.container(key="nf_audit_contact"):
        st.html('<div class="nf-home-kicker">Optional</div>'
                '<h2 class="nf-home-h2">Want help putting this into action?</h2>'
                '<p class="nf-home-p">Share your details only if you would like a NexiaFlow '
                'specialist to discuss your audit with you. This is not required.</p>')
        if lead := st.session_state.get(LEAD_KEY):
            st.success(f"Thank you — your request has been received (reference "
                       f"{lead['reference']}). A NexiaFlow specialist will reply within 24 hours "
                       "on business days.")
            return
        with st.form("ga_contact_form"):
            left, right = st.columns(2)
            left.text_input("Your name *", key="ga_contact_name", max_chars=MAX_NAME)
            right.text_input("Email *", key="ga_contact_email", max_chars=MAX_EMAIL)
            left.text_input("Phone (optional)", key="ga_contact_phone", max_chars=MAX_PHONE)
            right.selectbox("Area of interest *", list(SERVICE_OPTIONS), index=None,
                            placeholder=PLACEHOLDER, key="ga_contact_interest")
            st.checkbox("I agree that NexiaFlow may store these details with my audit results "
                        "and contact me about this request.", key="ga_contact_consent")
            submitted = st.form_submit_button("Request a follow-up", type="primary")
        if not submitted:
            return
        if not st.session_state.get("ga_contact_consent"):
            st.error("Please tick the consent box if you'd like us to contact you. Nothing was "
                     "sent.")
            return
        answers, score = result["answers"], result["score"]
        summary = _lead_summary(answers, score)
        try:
            lead = process_new_lead(
                name=st.session_state.get("ga_contact_name", ""),
                email=st.session_state.get("ga_contact_email", ""),
                company=answers["business_name"],
                phone=st.session_state.get("ga_contact_phone", ""),
                service_interest=st.session_state.get("ga_contact_interest") or "",
                budget_range=answers["budget"] if answers["budget"] in BUDGET_OPTIONS else "",
                timeline=answers["urgency"], requirement_details=summary,
                conversation_summary=summary, source="growth_audit")
        except LeadValidationError as exc:
            for message in exc.messages:
                st.error(message)
            return
        except sqlite3.Error:
            st.error("Sorry, we couldn't save your request — nothing was stored. Please try again.")
            return
        st.session_state[LEAD_KEY] = {"reference": lead.reference_code, "duplicate": lead.duplicate}
        st.rerun()


def render_growth_audit_view() -> None:
    """AI Business Growth Audit page."""
    with st.container(key="nf_audit_hero"):
        st.html(HERO_HTML)
        st.html(PROGRESS_HTML)
    if result := st.session_state.get(RESULT_KEY):
        # Results first; the (still filled-in) questionnaire stays available for a re-run.
        _render_results(result)
        _render_contact(result)
        with st.expander("Edit your answers and run the audit again", icon=":material/edit:"):
            submitted = _questionnaire()
    else:
        submitted = _questionnaire()
    if submitted and _run_audit():
        st.rerun()
