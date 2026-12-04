"""AI Automation Opportunity Finder page: questionnaire → deterministic assessment (always shown)
→ Gemini opportunity report (validated) with opportunity cards, roadmap, risks and approvals.

UI only. Validation and scoring live in `app/automation_finder.py`, the Gemini report in
`app/automation_report.py`. No contact details, no lead, no email, and no external automation is
ever executed: the page identifies and designs opportunities. Plain widgets (not a form) are used
so the workload questions can follow the processes the user selects; nothing is sent to Gemini
until the Generate button is pressed. Every model- or customer-written string is escaped.
"""

from __future__ import annotations

import html

import streamlit as st

from app import automation_finder as af
from app.automation_report import AutomationFinderAI, AutomationReport, AutomationResult
from app.ui_common import VIEW_QUOTE, go_to
from app.ui_theme import quote_section_html

RESULT_KEY = "af_result"            # {"answers": dict, "assessment": Assessment, "report", "error"}
GENERATED_KEY = "af_generated"      # Gemini requests made in this browser session
MAX_REPORTS_PER_SESSION = 3
SESSION_LIMIT_MESSAGE = ("You've reached the maximum number of AI reports for this session. Your "
                         "automation assessment above is complete; the written report was not "
                         "generated.")
PLACEHOLDER = "Select an option"
NOT_EXECUTED_NOTE = ("NexiaFlow has not connected to or automated any of your tools. This is a "
                     "design to review with your team or an implementation partner.")

HERO_HTML = (
    '<div class="nf-hero">'
    '<div class="nf-eyebrow"><span class="nf-dot"></span>Free AI tool · about 4 minutes · '
    'no sign-up · no technical knowledge needed</div>'
    '<h1 class="nf-hero-title">AI Automation Opportunity Finder</h1>'
    '<p class="nf-hero-sub">Tell us which tasks your team repeats and how they work today. You get '
    'a transparent Automation Opportunity Score, priorities for each process and an AI-designed '
    'automation plan that keeps the human checks you need.</p>'
    '</div>'
)
PROGRESS_HTML = (
    '<ol class="nf-audit-steps" aria-label="Assessment sections">'
    + "".join(f'<li><span class="nf-step">{i}</span>{name}</li>'
              for i, name in enumerate(af.SECTIONS, 1))
    + '</ol>'
)


def _key(process: str, field: str) -> str:
    return f"af_p{af.PROCESS_NAMES.index(process)}_{field}"


def _select(label: str, options, key: str, column=None, **kwargs) -> None:
    (column or st).selectbox(label, list(options), index=None, placeholder=PLACEHOLDER, key=key,
                             **kwargs)


def _questionnaire() -> bool:
    """Render the assessment questions. Returns True when Generate was pressed."""
    with st.container(key="nf_auto_form"):
        st.html(quote_section_html("01", "Business and team", "Who you are and what you use today."))
        left, right = st.columns(2)
        left.text_input("Business name *", key="af_business_name", max_chars=150)
        _select("Industry *", af.INDUSTRIES, "af_industry", right)
        left, right = st.columns(2)
        _select("Team size *", af.SIZES, "af_team_size", left)
        right.multiselect("Main business functions *", list(af.FUNCTIONS), key="af_functions",
                          placeholder="Choose one or more")
        st.multiselect("Tools and software you use today *", list(af.TOOLS), key="af_tools",
                       placeholder="Choose one or more (pick “Paper / notebooks” if that's how you work)")

        st.html(quote_section_html("02", "Repetitive workflows",
                                   f"Pick up to {af.MAX_PROCESSES} tasks your team repeats most."))
        processes = st.multiselect("Repetitive processes *", list(af.PROCESS_NAMES),
                                   key="af_processes", max_selections=af.MAX_PROCESSES,
                                   placeholder="Choose the processes that take the most time")
        st.text_area("How does your main repetitive process work today? *", key="af_workflow",
                     height=110, max_chars=af.MAX_WORKFLOW,
                     placeholder="e.g. Customers message us on WhatsApp, we check availability in "
                                 "a paper diary, reply, then copy the booking into a spreadsheet.")

        st.html(quote_section_html("03", "Workload and pain points",
                                   "Rough answers are fine — no exact numbers needed."))
        if not processes:
            st.caption("Choose your repetitive processes above to answer these questions.")
        for process in processes:
            with st.container(border=True, key=f"nf_auto_proc_{af.PROCESS_NAMES.index(process)}"):
                st.html(f'<div class="nf-auto-proc-title">{html.escape(process)}</div>')
                cols = st.columns(3)
                for i, field in enumerate(af.DETAIL_FIELDS):
                    _select(f"{af.DETAIL_LABELS[field]} *", af.DETAIL_OPTIONS[field],
                            _key(process, field), cols[i % 3])
        st.text_area("Biggest operational bottleneck *", key="af_bottleneck", height=90,
                     max_chars=af.MAX_BOTTLENECK,
                     placeholder="e.g. Invoices go out late because someone has to type them up.")

        st.html(quote_section_html("04", "Automation readiness",
                                   "Where your data lives, your constraints and your checks."))
        left, right = st.columns(2)
        _select("Where does your business data live? *", af.DATA_DIGITAL, "af_data_digital", left)
        _select("Do your tools connect to other tools (integrations / APIs)? *", af.INTEGRATIONS,
                "af_integrations", right)
        left, right = st.columns(2)
        _select("Budget range *", af.BUDGETS, "af_budget", left)
        _select("Implementation timeline *", af.TIMELINE_OPTIONS, "af_timeline", right)
        _select("Human approval requirements *", af.APPROVAL, "af_approval")
        st.multiselect("Processes that must never run without human review (optional)",
                       processes, key="af_never_automate",
                       placeholder="Choose any of your selected processes")
        st.text_area("Anything else that must always have human review? (optional)",
                     key="af_review_note", height=70, max_chars=af.MAX_NOTE)
        st.caption("Fields marked * are required. Your answers are used only for this assessment; "
                   "they are not saved and no contact details are needed.")
        return st.button("Generate My Automation Assessment", type="primary", key="af_generate",
                         icon=":material/settings_suggest:")


def _raw() -> dict:
    s = st.session_state
    processes = [p for p in (s.get("af_processes") or []) if p in af.PROCESSES]
    raw = {f: s.get(f"af_{f}") for f in af.AutomationAnswers.model_fields}
    raw["details"] = {p: {f: s.get(_key(p, f)) for f in af.DETAIL_FIELDS} for p in processes}
    return raw


def _generate() -> bool:
    """Validate, assess and (if allowed) request the AI report. True when a result was stored."""
    answers, errors = af.validate_answers(_raw())
    if answers is None:
        for message in errors:
            st.error(message)
        return False
    assessment = af.assess(answers)
    used = st.session_state.get(GENERATED_KEY, 0)
    if used >= MAX_REPORTS_PER_SESSION:
        result = AutomationResult(None, SESSION_LIMIT_MESSAGE)
    else:
        with st.spinner("Designing your automation opportunities… this can take up to a minute."):
            result = AutomationFinderAI().generate_report(answers, assessment)
        if result.gemini_called:
            st.session_state[GENERATED_KEY] = used + 1
    st.session_state[RESULT_KEY] = {"answers": answers.model_dump(), "assessment": assessment,
                                    "report": result.report, "error": result.error}
    return True


# ---------------------------------------------------------------- rendering

def _e(text: object) -> str:
    return html.escape(str(text))


def _ul(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{_e(i)}</li>" for i in items) + "</ul>" if items else "<p>—</p>"


def _block(title: str, body: str) -> str:
    return f'<div class="nf-audit-block"><h3>{_e(title)}</h3>{body}</div>'


def _chip(label: str, kind: str) -> str:
    return f'<span class="nf-chip nf-auto-chip nf-auto-chip--{kind}"><b>{_e(label)}</b></span>'


def assessment_html(a: af.Assessment) -> str:
    cats = "".join(
        f'<div class="nf-audit-cat"><div class="nf-audit-cat-head"><span>{_e(c.name)}</span>'
        f'<b>{c.points}<small>/{c.max_points}</small></b></div>'
        f'<div class="nf-audit-bar"><span style="width:{c.percent}%"></span></div>'
        f'<p class="nf-auto-cat-note">{_e(c.explanation)}</p></div>' for c in a.categories)
    groups = []
    for priority in ("High", "Medium", "Low"):
        items = "".join(
            f'<li><strong>{_e(p.process)}</strong><span>Score {p.score}/100 · you reported '
            f'{_e(p.reported_hours.lower())}</span>'
            + (f'{_chip("Human review required", "review")}<span class="nf-auto-reason">'
               f'{_e(p.review_reason)}</span>' if p.human_review else "")
            + '</li>' for p in a.by_priority(priority))
        groups.append(f'<div class="nf-auto-group nf-auto-group--{priority.lower()}">'
                      f'<h4>{priority} priority</h4>'
                      + (f'<ul class="nf-auto-list">{items}</ul>' if items else '<p>None</p>')
                      + '</div>')
    return (
        '<div class="nf-audit-score">'
        f'<div class="nf-audit-total"><div class="nf-audit-number">{a.total}<small>/100</small></div>'
        f'<span class="nf-chip nf-chip--live"><b>{_e(a.band)}</b></span></div>'
        f'<div class="nf-audit-meaning"><strong>What this means</strong><p>{_e(a.meaning)}</p>'
        f'<p class="nf-audit-note">{_e(af.SCORE_EXPLANATION)}</p></div></div>'
        f'<div class="nf-audit-cats nf-auto-cats">{cats}</div>'
        f'<div class="nf-auto-groups">{"".join(groups)}</div>'
        '<p class="nf-auto-footnote">Time figures are what you reported — not estimated savings. '
        'Priorities come from fixed rules: High is 65+, Medium 40–64, Low under 40.</p>'
    )


def _field(label: str, body: str) -> str:
    return f'<div class="nf-auto-field"><h4>{_e(label)}</h4>{body}</div>'


def opportunity_html(o) -> str:
    approval = (_chip("Human approval required", "review") if o.human_approval_required
                else _chip("No approval step", "none"))
    suitability = _chip("Suitable" if o.suitable else "Not suitable yet",
                        "suitable" if o.suitable else "unsuitable")
    steps = '<ol class="nf-auto-steps">' + "".join(f"<li>{_e(s)}</li>" for s in o.workflow_steps) + '</ol>'
    return (
        '<div class="nf-auto-opp">'
        f'<div class="nf-auto-opp-head"><h3>{_e(o.process)}</h3><div class="nf-auto-chips">'
        f'{_chip(o.priority + " priority", o.priority.lower())}'
        f'{_chip(o.complexity + " complexity", "complexity")}{approval}{suitability}</div></div>'
        '<div class="nf-auto-compare">'
        + _field("Today", f"<p>{_e(o.current_process)}</p>")
        + _field("Proposed automated process", f"<p>{_e(o.proposed_process)}</p>")
        + '</div><div class="nf-auto-grid">'
        + _field("Trigger", f"<p>{_e(o.trigger)}</p>")
        + _field("Input data", _ul(o.input_data))
        + _field("Expected output", f"<p>{_e(o.expected_output)}</p>")
        + '</div>'
        + _field("Suggested workflow", steps)
        + '<div class="nf-auto-grid">'
        + _field("Tool / technology categories", _ul(o.tool_categories))
        + _field("Integrations & data needed", _ul(o.integrations_and_data))
        + _field("Dependencies", _ul(o.dependencies))
        + '</div>'
        + _field("Human approval", f"<p>{_e(o.human_approval.strip() or 'No approval step required by your answers.')}</p>")
        + _field("Why it is suitable or unsuitable", f"<p>{_e(o.suitability)}</p>")
        + _field("Priority rationale", f"<p>{_e(o.priority_rationale)}</p>")
        + '</div>'
    )


def report_html(r: AutomationReport) -> str:
    roadmap = '<div class="nf-auto-roadmap">' + "".join(
        f'<div><span class="nf-step">{n}</span><h4>{_e(p.phase)}</h4>'
        f'<p class="nf-audit-note">{_e(p.timeframe)}</p>{_ul(p.items)}</div>'
        for n, p in enumerate(r.roadmap, 1)) + '</div>'
    risks = "<ul>" + "".join(f"<li><strong>{_e(x.risk)}</strong> — {_e(x.mitigation)}</li>"
                             for x in r.risks) + "</ul>"
    kpis = "<ul>" + "".join(f"<li><strong>{_e(k.name)}</strong> — {_e(k.how_to_measure)}</li>"
                            for k in r.kpis) + "</ul>"
    actions = '<ol class="nf-audit-recs">' + "".join(
        f'<li><span class="nf-step">{n}</span><div><strong>{_e(a)}</strong></div></li>'
        for n, a in enumerate(r.first_seven_actions, 1)) + '</ol>'
    assumptions = (_block("Assumptions (not stated in your answers)", _ul(r.assumptions))
                   if r.assumptions else "")
    return (
        '<div class="nf-audit-report">'
        + _block("1. Executive summary", f"<p>{_e(r.executive_summary)}</p>")
        + _block("2. Current operational bottlenecks", _ul(r.bottlenecks))
        + '<div class="nf-auto-opps"><h3 class="nf-auto-opps-title">3–10. Automation opportunities</h3>'
        + "".join(opportunity_html(o) for o in r.opportunities) + '</div>'
        + _block("11. Risks, privacy & failure handling", risks)
        + _block("12. Phased implementation roadmap", roadmap)
        + _block("13. KPIs to measure success", kpis)
        + _block("14. Your first seven actions", actions)
        + assumptions
        + f'<p class="nf-audit-note">AI-generated from your answers. {_e(NOT_EXECUTED_NOTE)} '
          'Benefits are not guaranteed.</p></div>'
    )


def _render_results(result: dict) -> None:
    assessment: af.Assessment = result["assessment"]
    with st.container(key="nf_auto_result"):
        st.html('<div class="nf-home-kicker">Your results</div>'
                '<h2 class="nf-home-h2">Automation Opportunity Score</h2>')
        st.html(assessment_html(assessment))
        with st.expander("How your score was calculated"):
            st.dataframe([{"Process": p.process, "Factor": f, "Your answer": ans,
                           "Points": f"{pts} / {mx}"}
                          for p in assessment.processes for f, pts, mx, ans in p.factors],
                         hide_index=True, width="stretch")
        st.html('<h2 class="nf-home-h2">AI automation opportunity report</h2>')
        if result["report"] is not None:
            st.html(report_html(result["report"]))
            covered = {o.process for o in result["report"].opportunities}
            omitted = [p.process for p in assessment.processes if p.process not in covered]
            if omitted:
                st.caption("Not covered by the AI report (Low priority — see the assessment above): "
                           + ", ".join(omitted) + ".")
        else:
            st.warning(result["error"], icon=":material/info:")
        with st.container(horizontal=True, key="nf_auto_actions"):
            if st.button("Start a new assessment", key="af_restart", type="tertiary",
                         icon=":material/restart_alt:"):
                for key in [k for k in st.session_state if str(k).startswith("af_")
                            and k != GENERATED_KEY]:
                    del st.session_state[key]
                st.rerun()
            if st.button("Discuss implementation with a specialist", key="af_to_quote",
                         icon=":material/request_quote:"):
                go_to(VIEW_QUOTE)


def render_automation_view() -> None:
    """AI Automation Opportunity Finder page."""
    with st.container(key="nf_auto_hero"):
        st.html(HERO_HTML)
        st.html(PROGRESS_HTML)
    if result := st.session_state.get(RESULT_KEY):
        _render_results(result)
        with st.expander("Edit your answers and run the assessment again", icon=":material/edit:"):
            pressed = _questionnaire()
    else:
        pressed = _questionnaire()
    if pressed and _generate():
        st.rerun()
