"""Public landing page (Home) for NexiaFlow — Phase 1 "AI Business Growth Toolkit".

Presentation only: static copy plus navigation into the EXISTING views (AI Business Assistant,
Get a Quote / Consultation). It makes no Gemini calls, reads and writes no data, and collects
nothing. Every statement describes behaviour the application actually has; the planned tools
are labelled "Coming Soon" and have no buttons or links, so nothing leads to a dead end.

Public navigation (Home, Free AI Tools, AI Assistant, How It Works, Contact) is a row of plain
in-page fragment links in Home's own header; switching to another view uses the existing
`go_to()` helper. The sidebar navigation and its three original views are unchanged.
"""

from __future__ import annotations

import streamlit as st

from app.config import Config
from app.ui_common import (VIEW_ASSISTANT, VIEW_AUDIT, VIEW_AUTOMATION, VIEW_MARKETING,
                           VIEW_QUOTE, go_to)

# (anchor, label) for the public navigation; every anchor exists on the page (tested).
SECTIONS: tuple[tuple[str, str], ...] = (
    ("home", "Home"), ("free-ai-tools", "Free AI Tools"), ("ai-assistant", "AI Assistant"),
    ("how-it-works", "How It Works"), ("contact", "Contact"),
)
_LINKS = "".join(f'<a href="#{anchor}">{label}</a>' for anchor, label in SECTIONS)

NAV_HTML = (
    '<nav class="nf-home-nav" aria-label="Public navigation">'
    '<span class="nf-home-nav-brand">NexiaFlow</span>'
    f'<div class="nf-home-nav-links">{_LINKS}</div></nav>'
)

HERO_HTML = (
    '<div class="nf-hero nf-home-hero" id="home">'
    '<div class="nf-eyebrow"><span class="nf-dot"></span>AI business growth toolkit · free, '
    'no sign-up needed</div>'
    '<h1 class="nf-hero-title nf-home-title">Your business has untapped potential. '
    'Let\'s find it.</h1>'
    '<p class="nf-hero-sub nf-home-sub">Discover growth opportunities, identify repetitive tasks '
    'and find smarter ways to run your business — using free AI-powered tools.</p>'
    '</div>'
)
EXPLORE_CTA_HTML = '<a class="nf-cta nf-cta--primary" href="#free-ai-tools">Explore Free AI Tools</a>'

AUDIENCES: tuple[str, ...] = (
    "Startups", "Small businesses", "Coaching institutes", "Educational businesses",
    "Real estate agencies", "Retail &amp; e-commerce", "Digital agencies",
    "Professional service providers", "Technology companies",
)
INTRO_HTML = (
    '<div class="nf-home-intro">'
    '<div class="nf-home-kicker">What is NexiaFlow</div>'
    '<h2 class="nf-home-h2">Practical AI tools for growing businesses</h2>'
    '<p class="nf-home-p">NexiaFlow brings practical AI-powered business tools together to help '
    'you understand your business, discover opportunities and work smarter.</p>'
    '<div class="nf-home-kicker nf-home-kicker--sub">Built for</div>'
    '<div class="nf-home-tags">'
    + "".join(f'<span class="nf-chip">{a}</span>' for a in AUDIENCES)
    + '</div></div>'
)


def section_heading_html(anchor: str, kicker: str, title: str, description: str) -> str:
    """Section heading with an in-page anchor (arguments are constants)."""
    return (f'<div class="nf-home-head" id="{anchor}">'
            f'<div class="nf-home-kicker">{kicker}</div>'
            f'<h2 class="nf-home-h2">{title}</h2>'
            f'<p class="nf-home-p">{description}</p></div>')


# Working tools: (key, title, description, button label, view).
AVAILABLE_TOOLS: tuple[tuple[str, str, str, str, str], ...] = (
    ("audit", "AI Business Growth Audit",
     "Understand your business operations, identify gaps and discover practical opportunities "
     "for improvement — with a transparent Growth Score and an AI action plan.",
     "Start Growth Audit", VIEW_AUDIT),
    ("marketing", "AI Marketing Strategy Generator",
     "Explore tailored marketing ideas, campaign suggestions and practical customer acquisition "
     "strategies — with a 30-day content calendar and your first seven actions.",
     "Start Marketing Strategy", VIEW_MARKETING),
    ("automation", "AI Automation Opportunity Finder",
     "Discover repetitive tasks and identify processes that could benefit from intelligent "
     "automation — with priorities, human-approval checkpoints and a phased roadmap.",
     "Find Automation Opportunities", VIEW_AUTOMATION),
    ("assistant", "AI Business Assistant",
     "Ask about NexiaFlow's services, pricing, onboarding and policies — free, no sign-up.",
     "Open the AI Assistant", VIEW_ASSISTANT),
)

# Planned tools: (key, title, description). Empty: every planned tool is now available.
COMING_SOON_TOOLS: tuple[tuple[str, str, str], ...] = ()


def tool_card_html(title: str, description: str) -> str:
    """Coming Soon tool card (arguments are constants; deliberately no link or button)."""
    return (f'<div class="nf-tool"><span class="nf-chip nf-chip--soon"><b>Coming Soon</b></span>'
            f'<h3 class="nf-tool-title">{title}</h3>'
            f'<p class="nf-tool-text">{description}</p></div>')


def available_tool_html(title: str, description: str) -> str:
    """'Available now' strip body for a working tool (arguments are constants)."""
    return ('<div class="nf-available">'
            '<span class="nf-chip nf-chip--live"><b>Available now</b></span>'
            f'<div><strong>{title}</strong><span>{description}</span></div></div>')

STEPS: tuple[tuple[str, str], ...] = (
    ("Explore", "Choose a free AI tool."),
    ("Discover", "Get useful business insights and recommendations."),
    ("Improve", "Take action or request implementation assistance."),
)
STEPS_NOTE_HTML = (
    '<p class="nf-home-note">Available today: the AI Business Growth Audit, the AI Marketing '
    'Strategy Generator, the AI Automation Opportunity Finder and the AI Business Assistant.</p>'
)


def steps_html() -> str:
    items = "".join(f'<li><div class="nf-step">{i}</div><div><strong>{t}</strong>'
                    f'<span>{d}</span></div></li>' for i, (t, d) in enumerate(STEPS, 1))
    return f'<ol class="nf-home-steps">{items}</ol>'


def assistant_intro_html(ai_ready: bool) -> str:
    """Assistant introduction; the status line reflects the real configuration."""
    status = ("" if ai_ready else
              '<p class="nf-home-note">The AI assistant is currently offline on this '
              'deployment. You can still request a consultation.</p>')
    return (
        section_heading_html(
            "ai-assistant", "Available today", "Meet the AI Business Assistant",
            "Our working, Gemini-powered assistant answers questions using NexiaFlow's business "
            "knowledge base.")
        + '<ul class="nf-home-list">'
        '<li>Answers questions about NexiaFlow\'s services, pricing tiers, onboarding and '
        'policies</li>'
        '<li>Keeps the context of your conversation, so you can ask follow-up questions</li>'
        '<li>Turns your conversation into a pre-filled consultation request</li>'
        '<li>Hands you over to a human specialist when you ask</li>'
        '</ul>'
        '<p class="nf-home-note">AI-generated answers are guidance, not verified facts; prices '
        'and commitments are confirmed by the NexiaFlow team. Questions you ask are recorded in '
        'our activity log; contact details are collected only when you submit a form.</p>'
        + status
    )


CONTACT_HTML = section_heading_html(
    "contact", "Contact", "Discuss your business needs",
    "Tell us about your business and what you'd like to improve through our consultation form. "
    "There's no obligation, and nothing is sent until you submit it.")

FOOTER_HTML = (
    '<footer class="nf-home-footer">'
    '<div><div class="nf-home-footer-brand">NexiaFlow</div>'
    '<div class="nf-home-footer-tag">AI Business Growth Toolkit · Discover opportunities. '
    'Automate operations. Grow smarter.</div></div>'
    f'<nav class="nf-home-footer-links" aria-label="Footer">{_LINKS}</nav>'
    '</footer>'
)


def render_home_view() -> None:
    """Public landing page. Static content; buttons only navigate to existing views."""
    with st.container(key="nf_home"):
        st.html(NAV_HTML)
        with st.container(key="nf_home_hero"):
            st.html(HERO_HTML)
            with st.container(horizontal=True, key="nf_home_ctas", vertical_alignment="center"):
                st.html(EXPLORE_CTA_HTML)
                if st.button("Talk to Our AI Assistant", key="home_hero_assistant",
                             icon=":material/forum:"):
                    go_to(VIEW_ASSISTANT)

        with st.container(key="nf_home_intro"):
            st.html(INTRO_HTML)

        with st.container(key="nf_home_tools"):
            st.html(section_heading_html(
                "free-ai-tools", "Free AI tools", "Tools to help you find your next opportunity",
                "Free, with no subscription. All four tools are available today."))
            for key, title, description, label, view in AVAILABLE_TOOLS:
                with st.container(horizontal=True, key=f"nf_home_available_{key}",
                                  vertical_alignment="center"):
                    st.html(available_tool_html(title, description))
                    if st.button(label, key=f"home_tools_{key}", type="primary",
                                 icon=":material/arrow_forward:", icon_position="right"):
                        go_to(view)
            for col, (key, title, description) in zip(
                    st.columns(len(COMING_SOON_TOOLS)) if COMING_SOON_TOOLS else [],
                    COMING_SOON_TOOLS):
                with col, st.container(border=True, key=f"nf_tool_{key}"):
                    st.html(tool_card_html(title, description))

        with st.container(key="nf_home_how"):
            st.html(section_heading_html(
                "how-it-works", "How it works", "Three simple steps",
                "From a first question to a clear next step."))
            st.html(steps_html())
            st.html(STEPS_NOTE_HTML)

        with st.container(key="nf_home_assistant"):
            st.html(assistant_intro_html(Config.gemini_configured()))
            if st.button("Try AI Business Assistant", key="home_assistant_cta", type="primary",
                         icon=":material/forum:"):
                go_to(VIEW_ASSISTANT)

        with st.container(key="nf_home_contact"):
            st.html(CONTACT_HTML)
            if st.button("Discuss Your Business Needs", key="home_contact_cta", type="primary",
                         icon=":material/request_quote:"):
                go_to(VIEW_QUOTE)

        st.html(FOOTER_HTML)
