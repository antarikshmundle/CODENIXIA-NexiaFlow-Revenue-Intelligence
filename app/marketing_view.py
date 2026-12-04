"""AI Marketing Strategy Generator page: questionnaire → Gemini strategy (validated) → readable
strategy with a week-by-week 30-day calendar and a budget-allocation chart.

UI only. Validation lives in `app/marketing_strategy.py` and the Gemini strategy in
`app/marketing_report.py`. No contact details are collected and no lead is created. On failure
the answers stay in the form and a clear message is shown — never a substitute strategy. Every
model- or customer-written string is HTML-escaped before display.
"""

from __future__ import annotations

import html

import streamlit as st

from app import marketing_strategy as ms
from app.marketing_report import WEEKS, MarketingStrategy, MarketingStrategyAI
from app.ui_common import VIEW_QUOTE, go_to
from app.ui_theme import quote_section_html
from app.validation import MAX_COMPANY

RESULT_KEY = "mk_result"              # {"answers": dict, "strategy": MarketingStrategy}
ERROR_KEY = "mk_error"                # last generation error (answers stay in the form)
GENERATED_KEY = "mk_generated"        # Gemini requests made in this browser session
MAX_STRATEGIES_PER_SESSION = 3        # protects the shared Gemini quota
SESSION_LIMIT_MESSAGE = ("You've reached the maximum number of marketing strategies for this "
                         "session. Your answers are kept below.")
PLACEHOLDER = "Select an option"

HERO_HTML = (
    '<div class="nf-hero">'
    '<div class="nf-eyebrow"><span class="nf-dot"></span>Free AI tool · about 3 minutes · '
    'no sign-up</div>'
    '<h1 class="nf-hero-title">AI Marketing Strategy Generator</h1>'
    '<p class="nf-hero-sub">Tell us about your business, your current marketing and your '
    'budget. You get a practical strategy — channels, messaging, campaign ideas, a 30-day content '
    'calendar and your first seven actions — based only on your answers.</p>'
    '</div>'
)
PROGRESS_HTML = (
    '<ol class="nf-audit-steps" aria-label="Questionnaire sections">'
    + "".join(f'<li><span class="nf-step">{i}</span>{name}</li>'
              for i, name in enumerate(ms.SECTIONS, 1))
    + '</ol>'
)


def _select(label: str, options, key: str, column=None, **kwargs) -> None:
    (column or st).selectbox(label, list(options), index=None, placeholder=PLACEHOLDER, key=key,
                             **kwargs)


def _questionnaire() -> bool:
    """Render the questionnaire form. Returns True when it was submitted."""
    with st.container(key="nf_mkt_form"), st.form("marketing_form", border=False):
        st.html(quote_section_html("01", "Business information",
                                   "What you sell, where, and to whom."))
        left, right = st.columns(2)
        left.text_input("Business name *", key="mk_business_name", max_chars=MAX_COMPANY)
        _select("Industry *", ms.INDUSTRIES, "mk_industry", right)
        st.text_input("Location / target market *", key="mk_location", max_chars=ms.MAX_LOCATION,
                      placeholder="e.g. Pune and nearby suburbs, or online across India")
        left, right = st.columns(2)
        left.text_area("Product or service *", key="mk_offering", height=90,
                       max_chars=ms.MAX_OFFERING,
                       placeholder="e.g. Custom celebration cakes and dessert boxes")
        right.text_area("Target customer *", key="mk_target_customer", height=90,
                        max_chars=ms.MAX_CUSTOMER,
                        placeholder="e.g. Parents planning birthday parties, office admins")

        st.html(quote_section_html("02", "Marketing situation", "Where you are today."))
        left, right = st.columns(2)
        left.multiselect("Current marketing channels *", list(ms.CURRENT_CHANNELS),
                         key="mk_current_channels", placeholder="Choose one or more")
        right.multiselect("Existing online presence *", list(ms.ONLINE_PRESENCE),
                          key="mk_online_presence", placeholder="Choose one or more")
        left, right = st.columns(2)
        _select("Current marketing activity *", ms.ACTIVITY, "mk_current_activity", left)
        _select("Brand awareness *", ms.AWARENESS, "mk_awareness", right)
        _select("Biggest marketing challenge *", ms.CHALLENGES, "mk_challenge")

        st.html(quote_section_html("03", "Objectives and constraints",
                                   "What you want and what you can invest."))
        left, right = st.columns(2)
        _select("Primary objective *", ms.OBJECTIVES, "mk_objective", left)
        _select("Launch timing (only for a launch objective)", ms.LAUNCH_TIMING,
                "mk_launch_timing", right)
        left, right = st.columns(2)
        _select("Campaign duration *", ms.DURATIONS, "mk_duration", left)
        _select("Monthly marketing budget *", ms.BUDGETS, "mk_budget", right)
        _select("Team / resources available *", ms.TEAMS, "mk_team",
                help="Limits how many channels the strategy recommends, so it stays doable.")
        st.multiselect("Preferred channels (optional)", list(ms.CHANNELS),
                       key="mk_preferred_channels",
                       placeholder="Leave empty to let the AI recommend")
        st.caption("Fields marked * are required. Your answers are used only to write your "
                   "strategy; they are not saved and no contact details are needed.")
        return st.form_submit_button("Generate Marketing Strategy", type="primary",
                                     icon=":material/campaign:")


def _generate() -> bool:
    """Validate and request the strategy. Returns True when a new strategy was stored."""
    raw = {f: st.session_state.get(f"mk_{f}") for f in ms.MarketingAnswers.model_fields}
    answers, errors = ms.validate_answers(raw)
    st.session_state.pop(ERROR_KEY, None)
    if answers is None:
        for message in errors:
            st.error(message)
        return False
    used = st.session_state.get(GENERATED_KEY, 0)
    if used >= MAX_STRATEGIES_PER_SESSION:
        st.session_state[ERROR_KEY] = SESSION_LIMIT_MESSAGE
        return False
    with st.spinner("Writing your marketing strategy… this can take up to a minute."):
        result = MarketingStrategyAI().generate_strategy(answers)
    if result.gemini_called:
        st.session_state[GENERATED_KEY] = used + 1
    if result.strategy is None:
        st.session_state[ERROR_KEY] = result.error          # answers stay in the form
        return False
    st.session_state[RESULT_KEY] = {"answers": answers.model_dump(), "strategy": result.strategy}
    return True


# ---------------------------------------------------------------- strategy rendering

def _e(text: object) -> str:
    return html.escape(str(text))


def _ul(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{_e(i)}</li>" for i in items) + "</ul>" if items else "<p>—</p>"


def _block(title: str, body: str) -> str:
    return f'<div class="nf-audit-block"><h3>{_e(title)}</h3>{body}</div>'


def calendar_html(strategy: MarketingStrategy) -> str:
    weeks = []
    for n, (lo, hi) in enumerate(WEEKS, 1):
        items = "".join(
            f'<li><span class="nf-cal-day">Day {i.day}</span><strong>{_e(i.channel)}</strong>'
            f'<span>{_e(i.content)}</span><em>{_e(i.goal)}</em></li>'
            for i in strategy.content_calendar if lo <= i.day <= hi)
        weeks.append(f'<div class="nf-cal-week"><h4>Week {n} · days {lo}–{hi}</h4>'
                     f'<ul class="nf-cal-list">{items}</ul></div>')
    return f'<div class="nf-cal">{"".join(weeks)}</div>'


def budget_html(strategy: MarketingStrategy) -> str:
    rows = "".join(
        f'<div class="nf-budget-row"><div class="nf-budget-head"><span>{_e(b.item)}</span>'
        f'<b>{max(0, min(100, b.percent))}%</b></div>'
        f'<div class="nf-audit-bar"><span style="width:{max(0, min(100, b.percent))}%"></span></div>'
        f'<p>{_e(b.rationale)}</p></div>'
        for b in strategy.budget_allocation)
    return f'{rows}<p class="nf-audit-note">{_e(strategy.budget_note)}</p>'


def strategy_html(s: MarketingStrategy) -> str:
    """Escaped HTML for a validated `MarketingStrategy` (all 12 sections + assumptions)."""
    p = s.persona
    persona = (f'<p><strong>{_e(p.label)}</strong> — {_e(p.description)}</p>'
               '<div class="nf-audit-two">'
               f'<div><h4>Needs</h4>{_ul(p.needs)}</div>'
               f'<div><h4>Objections</h4>{_ul(p.objections)}</div></div>'
               f'<h4>Where to reach them</h4>{_ul(p.where_to_reach)}')
    positioning = (f'<p class="nf-mkt-statement">{_e(s.positioning.statement)}</p>'
                   f'<h4>Key messages</h4>{_ul(s.positioning.key_messages)}'
                   f'<p><strong>Tone:</strong> {_e(s.positioning.tone)}</p>')
    channels = '<ol class="nf-audit-recs">' + "".join(
        f'<li><span class="nf-step">{n}</span><div><strong>{_e(c.channel)}</strong>'
        f'<span>{_e(c.reasoning)}</span>{_ul(c.execution)}</div></li>'
        for n, c in enumerate(s.channels, 1)) + '</ol>'
    campaigns = '<div class="nf-audit-two">' + "".join(
        f'<div class="nf-mkt-card"><strong>{_e(c.name)}</strong><span class="nf-chip">{_e(c.channel)}</span>'
        f'<p>{_e(c.idea)}</p><p class="nf-audit-note">Goal: {_e(c.goal)}</p></div>'
        for c in s.campaign_ideas) + '</div>'
    pillars = '<div class="nf-audit-two">' + "".join(
        f'<div class="nf-mkt-card"><strong>{_e(c.name)}</strong><p>{_e(c.description)}</p>'
        f'{_ul(c.example_posts)}</div>' for c in s.content_pillars) + '</div>'
    funnel = '<div class="nf-mkt-funnel">' + "".join(
        f'<div><h4>{label}</h4>{_ul(items)}</div>' for label, items in (
            ("Awareness", s.funnel.awareness), ("Interest", s.funnel.interest),
            ("Conversion", s.funnel.conversion), ("Retention", s.funnel.retention))) + '</div>'
    kpis = "<ul>" + "".join(f'<li><strong>{_e(k.name)}</strong> — {_e(k.how_to_measure)} '
                            f'<em>({_e(k.frequency)})</em></li>' for k in s.kpis) + "</ul>"
    actions = '<ol class="nf-audit-recs">' + "".join(
        f'<li><span class="nf-step">{n}</span><div><strong>{_e(a)}</strong></div></li>'
        for n, a in enumerate(s.first_seven_actions, 1)) + '</ol>'
    assumptions = (_block("Assumptions (not stated in your answers)", _ul(s.assumptions))
                   if s.assumptions else "")
    return (
        '<div class="nf-audit-report">'
        + _block("1. Executive strategy summary", f"<p>{_e(s.executive_summary)}</p>")
        + _block("2. Target audience & customer persona", persona)
        + _block("3. Positioning & messaging", positioning)
        + _block("4–5. Recommended channels & how to run them", channels)
        + _block("6. Campaign ideas", campaigns)
        + _block("7. Content pillars", pillars)
        + _block("8. 30-day content calendar", calendar_html(s))
        + _block("9. Budget allocation", budget_html(s))
        + _block("10. Lead-generation funnel", funnel)
        + _block("11. KPIs & measurement plan", kpis)
        + _block("12. Your first seven actions", actions)
        + assumptions
        + '<p class="nf-audit-note">AI-generated from your answers. It is guidance, not verified '
          'facts or a promise of results.</p></div>'
    )


def _render_strategy(result: dict) -> None:
    answers = result["answers"]
    with st.container(key="nf_mkt_result"):
        st.html('<div class="nf-home-kicker">Your strategy</div>'
                f'<h2 class="nf-home-h2">Marketing strategy for {_e(answers["business_name"])}</h2>'
                f'<p class="nf-home-p">{_e(answers["objective"])} · {_e(answers["duration"])} · '
                f'{_e(answers["budget"])} · {_e(answers["team"])}</p>')
        st.html(strategy_html(result["strategy"]))
        with st.container(horizontal=True, key="nf_mkt_actions"):
            if st.button("Start a new strategy", key="mk_restart", type="tertiary",
                         icon=":material/restart_alt:"):
                for key in [RESULT_KEY, ERROR_KEY,
                            *(f"mk_{f}" for f in ms.MarketingAnswers.model_fields)]:
                    st.session_state.pop(key, None)
                st.rerun()
            if st.button("Discuss this with a specialist", key="mk_to_quote",
                         icon=":material/request_quote:"):
                go_to(VIEW_QUOTE)


def render_marketing_view() -> None:
    """AI Marketing Strategy Generator page."""
    with st.container(key="nf_mkt_hero"):
        st.html(HERO_HTML)
        st.html(PROGRESS_HTML)
    if result := st.session_state.get(RESULT_KEY):
        _render_strategy(result)
        with st.expander("Edit your answers and generate again", icon=":material/edit:"):
            submitted = _questionnaire()
    else:
        submitted = _questionnaire()
    if submitted and _generate():
        st.rerun()
    if error := st.session_state.get(ERROR_KEY):
        st.error(error, icon=":material/error:")
