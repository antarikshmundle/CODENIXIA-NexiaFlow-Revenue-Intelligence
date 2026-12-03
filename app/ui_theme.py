"""NexiaFlow visual foundation: design tokens and a small, static global stylesheet.

Most of the theme lives in `.streamlit/config.toml` (dark base, palette, fonts, radius,
widget borders, semantic colours). This module only adds what Streamlit configuration cannot
express, using stable `data-testid` hooks rather than generated class names.

Safety: the stylesheet is a module-level constant built only from the tokens below. No
customer, lead, transcript or other runtime data is ever interpolated into HTML here.
Presentation only — no business logic, no database access.
"""

from __future__ import annotations

import streamlit as st

# ---------------------------------------------------------------------------------------
# Design tokens (mirrored in .streamlit/config.toml — keep both in sync)
# ---------------------------------------------------------------------------------------
BACKGROUND = "#111713"
SURFACE = "#1B231D"
RAISED = "#232D26"
BORDER_SUBTLE = "#2C382F"   # decorative lines (tables)
BORDER_CONTROL = "#6B7D70"  # widget outlines: >= 3:1 against background, surface and raised
ACCENT = "#C5F477"
SECONDARY = "#91A394"
TEXT = "#F3F5F0"
WARNING = "#E3B25A"
CRITICAL = "#E07A6E"
SUCCESS = "#7FD8A6"

FONT_SANS = "'Inter', 'Segoe UI', system-ui, -apple-system, Roboto, sans-serif"
FONT_MONO = "'JetBrains Mono', ui-monospace, 'SFMono-Regular', Consolas, monospace"
RADIUS = "6px"
SPACE = {1: "4px", 2: "8px", 3: "12px", 4: "16px", 6: "24px", 8: "32px", 12: "48px"}

# Explicit chat avatars. Streamlit's defaults colour "user" with the theme's red and
# "assistant" with its orange/yellow, which read as error/warning states in this palette.
CHAT_AVATARS = {"user": ":material/person:", "assistant": ":material/smart_toy:"}


def chat_avatar(role: str) -> str | None:
    """Neutral avatar for a chat role; unknown roles keep Streamlit's default."""
    return CHAT_AVATARS.get(role)

# ---------------------------------------------------------------------------------------
# Static global CSS (only what config.toml cannot do)
# ---------------------------------------------------------------------------------------
_CSS = f"""
:root {{
  --nf-bg: {BACKGROUND}; --nf-surface: {SURFACE}; --nf-raised: {RAISED};
  --nf-border: {BORDER_SUBTLE}; --nf-border-control: {BORDER_CONTROL};
  --nf-accent: {ACCENT}; --nf-secondary: {SECONDARY}; --nf-text: {TEXT};
  --nf-warning: {WARNING}; --nf-critical: {CRITICAL}; --nf-success: {SUCCESS};
  --nf-font-sans: {FONT_SANS}; --nf-font-mono: {FONT_MONO}; --nf-radius: {RADIUS};
}}

/* Primary buttons sit on the light lime accent: use a dark label (14.3:1, not white 1.3:1). */
[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stBaseButton-primary"] p,
[data-testid="stBaseButton-primaryFormSubmit"] p {{
  color: var(--nf-bg);
  font-weight: 600;
}}

/* Always-visible keyboard focus on every Streamlit button. */
[data-testid^="stBaseButton-"]:focus-visible {{
  outline: 2px solid var(--nf-accent);
  outline-offset: 2px;
}}

/* Numbers read as data: monospace, tabular figures. */
[data-testid="stMetricValue"] {{
  font-family: var(--nf-font-mono);
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.01em;
}}

/* Captions in the secondary tone (6.8:1 on background). */
[data-testid="stCaptionContainer"] {{
  color: var(--nf-secondary);
}}

/* Dialog backdrop: in Streamlit 1.67 the stDialog element is the full-viewport overlay that
   wraps the dialog panel. Darken it (graphite) instead of the default light wash. */
[data-testid="stDialog"] {{
  background-color: rgba(17, 23, 19, 0.72);
}}

/* ---- Responsive refinements (mobile & tablet only; desktop > 1024px is unchanged) ----
   KPI row selector: an st.columns block whose columns hold a metric directly
   (stHorizontalBlock > stColumn > stVerticalBlock > stElementContainer > stMetric), verified
   in the rendered DOM. Only the Admin Dashboard six-metric row has this shape: the Command
   Center and Revenue Recovery cards are horizontal containers without stColumn children (they
   already wrap two per row), and form/button columns contain no metrics. The block's gap is
   15px, so a column takes (100% - 15px) / 2 or (100% - 30px) / 3; 1px of slack avoids
   sub-pixel wrapping. */
@media (max-width: 640px) {{
  /* Phones: two KPI metrics per row instead of six full-width rows. */
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"] > [data-testid="stMetric"]) > [data-testid="stColumn"] {{
    flex: 1 1 calc(50% - 8.5px);
    min-width: calc(50% - 8.5px);
  }}
}}
@media (min-width: 641px) and (max-width: 1024px) {{
  /* Tablets: three KPI metrics per row so labels are not squeezed into ~64-111px columns. */
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"] > [data-testid="stMetric"]) > [data-testid="stColumn"] {{
    flex: 1 1 calc(33.333% - 11px);
    min-width: calc(33.333% - 11px);
  }}
}}
@media (max-width: 1024px) {{
  /* Touch screens: taller sidebar navigation rows (21px by default) for easier tapping.
     Scoped to the sidebar's radio group, which holds only the three navigation choices. */
  [data-testid="stSidebar"] [data-testid="stRadioGroup"] label {{
    min-height: 2.5rem;
    align-items: center;
  }}
}}
"""

STYLESHEET = f"<style>{_CSS}</style>"

# ---------------------------------------------------------------------------------------
# Product shell & Assistant workspace (Phase 5A)
#
# Hooks used (all verified in the rendered DOM of Streamlit 1.67):
#   * `.st-key-<key>` classes Streamlit adds to keyed elements/containers
#     (nf_hero, nf_actions, nf_prompts, nf_knowledge, nf_understood, btn_*, sample_*).
#   * data-testid hooks: stSidebar, stRadioGroup, stRadioOption, stChatMessage,
#     stChatMessageContent (aria-label "Chat message from user|assistant"),
#     stChatMessageAvatarCustom, stBottomBlockContainer, stChatInput, stMainBlockContainer.
#   * Our own `nf-*` classes on the static brand / hero markup below.
# Plain string (not an f-string): braces are literal; colours come from the :root tokens.
# ---------------------------------------------------------------------------------------
_SHELL_CSS = """
/* ---------- Sidebar: brand + product navigation ---------- */
.nf-brand { display: flex; align-items: center; gap: 0.75rem; padding: 0.25rem 0 1.25rem;
  border-bottom: 1px solid var(--nf-border); margin-bottom: 0.5rem; }
.nf-brand-mark { width: 2.25rem; height: 2.25rem; border-radius: 0.6rem; flex: 0 0 auto;
  display: grid; place-items: center; background: var(--nf-accent); color: var(--nf-bg);
  font: 700 1.1rem/1 var(--nf-font-sans); letter-spacing: -0.04em; }
.nf-brand-name { font: 700 1.08rem/1.2 var(--nf-font-sans); color: var(--nf-text);
  letter-spacing: -0.01em; }
.nf-brand-tag { font: 500 0.74rem/1.3 var(--nf-font-sans); color: var(--nf-secondary);
  text-transform: uppercase; letter-spacing: 0.08em; margin-top: 0.15rem; }

/* The 'Navigation' radio (same widget, label and key) presented as navigation rows. */
[data-testid="stSidebar"] .st-key-nav_view [data-testid="stWidgetLabel"] p {
  font-size: 0.7rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.1em;
  color: var(--nf-secondary); }
[data-testid="stSidebar"] .st-key-nav_view,
[data-testid="stSidebar"] .st-key-nav_view [data-testid="stRadio"] { width: 100%; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] { gap: 0.25rem; width: 100%; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div { width: 100%; }
[data-testid="stSidebar"] [data-testid="stRadioOption"] {
  display: flex; flex-direction: row; flex-wrap: nowrap;
  width: 100%; min-height: 2.6rem; padding: 0.45rem 0.75rem; margin: 0; gap: 0.65rem;
  border-radius: 0.55rem; border: 1px solid transparent; align-items: center;
  transition: background-color 120ms ease, border-color 120ms ease; }
/* Radio circle hidden: the whole row is the control; the selected row is highlighted. */
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child:not([data-testid]) {
  display: none; }
[data-testid="stSidebar"] [data-testid="stRadioOption"]::before {
  font-family: "Material Symbols Rounded"; font-size: 1.2rem; line-height: 1;
  color: var(--nf-secondary); font-feature-settings: "liga"; -webkit-font-feature-settings: "liga"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(1) [data-testid="stRadioOption"]::before { content: "forum"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(2) [data-testid="stRadioOption"]::before { content: "request_quote"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(3) [data-testid="stRadioOption"]::before { content: "monitoring"; }
[data-testid="stSidebar"] [data-testid="stRadioOption"] p { font-size: 0.92rem; font-weight: 500;
  color: var(--nf-secondary); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover { background: var(--nf-raised); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) {
  background: var(--nf-raised); border-color: var(--nf-border);
  box-shadow: inset 3px 0 0 var(--nf-accent); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p,
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked)::before {
  color: var(--nf-text); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked)::before {
  color: var(--nf-accent); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:focus-visible) {
  outline: 2px solid var(--nf-accent); outline-offset: 2px; }

/* ---------- Assistant workspace ---------- */
/* Comfortable reading width, applied only to the view that renders the assistant hero. */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_hero) {
  max-width: calc(960px + 3rem); padding: 4.75rem 1.5rem 1rem; }
.st-key-nf_hero { padding-bottom: 1.25rem; margin-bottom: 0.5rem;
  border-bottom: 1px solid var(--nf-border); }
.nf-eyebrow { display: inline-flex; align-items: center; gap: 0.5rem; padding: 0.3rem 0.7rem;
  border: 1px solid var(--nf-border); border-radius: 999px; background: var(--nf-surface);
  font: 500 0.75rem/1.2 var(--nf-font-sans); color: var(--nf-secondary); letter-spacing: 0.02em; }
.nf-dot { width: 0.5rem; height: 0.5rem; border-radius: 50%; background: var(--nf-success);
  box-shadow: 0 0 0 3px rgba(127, 216, 166, 0.15); }
.nf-dot--off { background: var(--nf-warning); box-shadow: 0 0 0 3px rgba(227, 178, 90, 0.15); }
.nf-hero-title { margin: 0.9rem 0 0.4rem; padding: 0; font: 700 2.15rem/1.15 var(--nf-font-sans);
  letter-spacing: -0.025em; color: var(--nf-text); }
.nf-hero-sub { margin: 0; max-width: 34rem; font: 400 0.98rem/1.6 var(--nf-font-sans);
  color: var(--nf-secondary); }
.st-key-nf_actions { gap: 0.5rem; }

/* Sample prompts as suggestion cards (same buttons, keys and handlers). */
.st-key-nf_prompts [data-testid="stCaptionContainer"] p {
  font-size: 0.72rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.1em; }
.st-key-nf_prompts [data-testid^="stBaseButton-"] {
  min-height: 5.75rem; padding: 0.9rem 1rem; border-radius: 0.75rem;
  flex-direction: column; align-items: flex-start; justify-content: space-between; gap: 0.6rem;
  background: var(--nf-surface); border: 1px solid var(--nf-border); text-align: left;
  transition: border-color 120ms ease, background-color 120ms ease, transform 120ms ease; }
.st-key-nf_prompts [data-testid^="stBaseButton-"]:hover {
  border-color: var(--nf-accent); background: var(--nf-raised); transform: translateY(-1px); }
/* Button internals (verified): button > div > span > [icon span, span > stMarkdownContainer].
   Left-align, stack the icon above the text, and let the prompt wrap instead of truncating. */
.st-key-nf_prompts [data-testid^="stBaseButton-"] > div,
.st-key-nf_prompts [data-testid^="stBaseButton-"] > div > span {
  width: 100%; justify-content: flex-start; align-items: flex-start; }
.st-key-nf_prompts [data-testid^="stBaseButton-"] > div > span {
  flex-direction: column; gap: 0.6rem; }
.st-key-nf_prompts [data-testid^="stBaseButton-"] [data-testid="stMarkdownContainer"] {
  white-space: normal; overflow: visible; text-overflow: clip; }
.st-key-nf_prompts [data-testid^="stBaseButton-"] p { font-size: 0.92rem; font-weight: 500;
  line-height: 1.4; text-align: left; color: var(--nf-text); white-space: normal; }
.st-key-nf_prompts [data-testid^="stBaseButton-"] [data-testid="stIconMaterial"] {
  color: var(--nf-accent); font-size: 1.15rem; }

/* Conversation: assistant rows read as content, user turns as right-aligned bubbles. */
[data-testid="stChatMessage"] { background: transparent; padding: 0.85rem 0; gap: 0.9rem; }
[data-testid="stChatMessageAvatarCustom"] { width: 2.1rem; height: 2.1rem; border-radius: 0.6rem;
  background: rgba(197, 244, 119, 0.12); border: 1px solid rgba(197, 244, 119, 0.32); }
[data-testid="stChatMessageAvatarCustom"] [data-testid="stIconMaterial"] {
  color: var(--nf-accent); font-size: 1.15rem; }
[data-testid="stChatMessageContent"] [data-testid="stMarkdownContainer"] p,
[data-testid="stChatMessageContent"] [data-testid="stMarkdownContainer"] li {
  font-size: 0.98rem; line-height: 1.65; }
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) {
  flex-direction: row-reverse; }
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"])
  [data-testid="stChatMessageAvatarCustom"] { background: var(--nf-raised);
  border-color: var(--nf-border-control); }
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"])
  [data-testid="stChatMessageAvatarCustom"] [data-testid="stIconMaterial"] { color: var(--nf-text); }
[data-testid="stChatMessageContent"][aria-label="Chat message from user"] {
  /* Streamlit centres content with auto margins; pin the bubble next to its avatar. */
  margin-left: auto; margin-right: 0;
  flex: 0 1 auto; max-width: min(78%, 40rem); padding: 0.7rem 1rem;
  background: var(--nf-raised); border: 1px solid var(--nf-border);
  border-radius: 1rem 1rem 0.3rem 1rem; }

/* Composer: the pinned chat input as the central product control. */
[data-testid="stBottomBlockContainer"] { max-width: calc(960px + 3rem);
  padding: 0.75rem 1.5rem 1.5rem; }
[data-testid="stChatInput"] { border-radius: 1rem; border: 1px solid var(--nf-border-control);
  background: var(--nf-surface); box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
  transition: border-color 120ms ease; }
[data-testid="stChatInput"]:focus-within { border-color: var(--nf-accent); }

/* Secondary information stays available but visually quiet. */
.st-key-nf_knowledge [data-testid="stExpander"] details,
.st-key-nf_understood [data-testid="stExpander"] details {
  border-color: var(--nf-border); background: transparent; }

/* ---------- Quote / Consultation workspace (Phase 5B) ---------- */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_quote_hero) {
  max-width: calc(1120px + 3rem); padding: 4.75rem 1.5rem 3rem; }
.st-key-nf_quote_hero { padding-bottom: 1.25rem; margin-bottom: 0.75rem;
  border-bottom: 1px solid var(--nf-border); }

/* The form becomes the main work surface. */
.st-key-lead_capture_form, [data-testid="stForm"]:has(.st-key-nf_service) {
  background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 1rem; padding: 1.5rem 1.5rem 1.25rem; }
.nf-section { display: flex; align-items: flex-start; gap: 0.75rem; margin: 0.5rem 0 0.25rem; }
.nf-section + .nf-section { margin-top: 1rem; }
.nf-step { flex: 0 0 auto; width: 1.75rem; height: 1.75rem; border-radius: 0.5rem;
  display: grid; place-items: center; background: rgba(197, 244, 119, 0.12);
  border: 1px solid rgba(197, 244, 119, 0.32); color: var(--nf-accent);
  font: 600 0.8rem/1 var(--nf-font-mono); }
.nf-section-title { font: 600 1.02rem/1.3 var(--nf-font-sans); color: var(--nf-text); }
.nf-section-desc { font: 400 0.86rem/1.45 var(--nf-font-sans); color: var(--nf-secondary);
  margin-top: 0.15rem; }
.nf-divider { height: 1px; background: var(--nf-border); margin: 0.75rem 0 0.5rem; }

/* Labels and controls: calmer labels, roomier inputs, clear focus. */
[data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stWidgetLabel"] p {
  font-size: 0.85rem; font-weight: 500; color: var(--nf-text); }
/* Control boxes (verified in 1.67): stTextInputRootElement, stTextAreaRootElement, and the
   bordered box of a selectbox at stSelectbox > div > div. */
[data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stTextInputRootElement"],
[data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stTextAreaRootElement"],
[data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stSelectbox"] > div > div {
  border-radius: 0.6rem; background: var(--nf-bg); }
[data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stTextInputRootElement"],
[data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stSelectbox"] > div > div {
  min-height: 2.75rem; }
/* Service is the key decision: a taller control with an accent edge. */
.st-key-nf_service [data-testid="stSelectbox"] > div > div {
  min-height: 3.25rem; border-left: 3px solid var(--nf-accent); font-weight: 500; }

/* Submission footer: explanation beside a prominent primary action. */
.st-key-nf_submit_note [data-testid="stCaptionContainer"] p { font-size: 0.84rem; }
[data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stBaseButton-primaryFormSubmit"] {
  min-height: 3rem; min-width: 12rem; padding: 0.6rem 1.5rem; border-radius: 0.65rem;
  font-size: 0.98rem; }

/* Side panel: what happens next. */
.nf-panel { background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 1rem; padding: 1.25rem 1.25rem 1.1rem; }
.nf-panel-title { font: 600 0.72rem/1.2 var(--nf-font-sans); text-transform: uppercase;
  letter-spacing: 0.1em; color: var(--nf-secondary); margin-bottom: 0.9rem; }
.nf-panel ol { list-style: none; margin: 0; padding: 0; }
.nf-panel li { display: flex; gap: 0.75rem; padding: 0.6rem 0; border-top: 1px solid var(--nf-border); }
.nf-panel li:first-child { border-top: 0; padding-top: 0; }
.nf-panel li strong { display: block; font: 600 0.92rem/1.35 var(--nf-font-sans); color: var(--nf-text); }
.nf-panel li span { display: block; font: 400 0.84rem/1.45 var(--nf-font-sans); color: var(--nf-secondary);
  margin-top: 0.15rem; }
.nf-panel-hours { margin-top: 0.9rem; padding-top: 0.8rem; border-top: 1px solid var(--nf-border);
  font: 400 0.82rem/1.45 var(--nf-font-sans); color: var(--nf-secondary); }

/* Confirmation: a success card with an accent edge (existing content and wording). */
.st-key-nf_quote_result { border-left: 3px solid var(--nf-success); background: var(--nf-surface);
  border-radius: 1rem; }
.st-key-nf_quote_result [data-testid="stHeading"] h3 { font-size: 1.35rem; letter-spacing: -0.01em; }

/* ---------- Admin control center (Phase 5C) ----------
   Scope: the admin view renders `.st-key-nf_admin_hero`; everything below is limited to it.
   Verified hooks: stTabs > div > [role=tablist] > stTab (aria-selected), nested inspector tabs
   inside stTabPanel, stTable > div > table, stMetric > div > label[stMetricLabel] +
   stMetricValue, stText, stDataFrame. Status / severity colours come from our own keyed
   containers: nf_ap_STATUS_ID and nf_rr_group_PRIORITY.
   NOTE: never write a less-than sign followed by a letter anywhere in this stylesheet (not
   even in comments): st.html sanitises with DOMPurify, which drops the whole style element. */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) {
  max-width: calc(1280px + 3rem); padding: 4.75rem 1.5rem 3rem; }
.st-key-nf_admin_hero { padding-bottom: 1rem; margin-bottom: 0.25rem; }

/* KPI strip: one surface, metrics separated by hairlines; action metrics get a lime marker. */
.st-key-nf_kpi_strip { background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 1rem; padding: 0.9rem 1.1rem 0.6rem; }
.nf-strip-label { font: 600 0.7rem/1.2 var(--nf-font-sans); text-transform: uppercase;
  letter-spacing: 0.1em; color: var(--nf-secondary); margin-bottom: 0.25rem; }
.st-key-nf_kpi_strip [data-testid="stColumn"] + [data-testid="stColumn"] {
  border-left: 1px solid var(--nf-border); padding-left: 1rem; }
.st-key-nf_kpi_strip [data-testid="stColumn"]:nth-child(n+5) [data-testid="stMetricValue"] {
  color: var(--nf-accent); }
.st-key-nf_kpi_strip [data-testid="stMetricLabel"] p { font-size: 0.8rem; color: var(--nf-secondary); }

/* Top-level admin tabs as a segmented control; inspector tabs as an underline bar. */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTabs"] [role="tablist"] {
  gap: 0.25rem; padding: 0.3rem; background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 0.8rem; width: fit-content; max-width: 100%; }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTab"] {
  padding: 0.45rem 0.9rem; border-radius: 0.6rem; }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTab"][aria-selected="true"] {
  background: var(--nf-raised); box-shadow: inset 0 0 0 1px var(--nf-border-control); }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTabPanel"] [data-testid="stTabs"] [role="tablist"] {
  background: transparent; border: 0; border-bottom: 1px solid var(--nf-border); border-radius: 0;
  padding: 0; width: 100%; }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTabPanel"] [data-testid="stTab"] {
  border-radius: 0; padding: 0.5rem 0.75rem; }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTabPanel"] [data-testid="stTab"][aria-selected="true"] {
  background: transparent; box-shadow: inset 0 -2px 0 var(--nf-accent); }

/* Section blocks: section headings with a quiet rule. */
.st-key-nf_cc_queue, .st-key-nf_cc_shortlist, .st-key-nf_cc_activity, .st-key-nf_leads_table,
.st-key-nf_handoffs, .st-key-nf_activity_log { margin-top: 0.75rem; }
.st-key-nf_cc_queue h4, .st-key-nf_cc_shortlist h4, .st-key-nf_cc_activity h4,
[class*="st-key-nf_rr_group_"] h4, .st-key-nf_inspector h4 {
  font-size: 1.05rem; font-weight: 600; letter-spacing: -0.005em; }

/* Command Center cards: action-oriented metrics (approvals, handoffs) carry a lime edge. */
.st-key-nf_cc_kpis [data-testid="stMetric"] { background: var(--nf-surface); }
.st-key-nf_cc_kpis > div:nth-child(4) [data-testid="stMetric"],
.st-key-nf_cc_kpis > div:nth-child(5) [data-testid="stMetric"] {
  box-shadow: inset 3px 0 0 var(--nf-accent); }

/* Approval queue cards: a status pill and a status-coloured edge. */
[class*="st-key-nf_ap_"] { background: var(--nf-surface); border-left-width: 3px; }
[class*="st-key-nf_ap_"] [data-testid="stMarkdownContainer"] strong {
  display: inline-block; padding: 0.15rem 0.6rem; border-radius: 999px; font-size: 0.78rem;
  letter-spacing: 0.02em; border: 1px solid currentColor; }
[class*="st-key-nf_ap_needs_review_"], [class*="st-key-nf_ap_send_failed_"] { border-left-color: var(--nf-critical); }
[class*="st-key-nf_ap_needs_review_"] strong, [class*="st-key-nf_ap_send_failed_"] strong { color: var(--nf-critical); }
[class*="st-key-nf_ap_sending_"] { border-left-color: var(--nf-warning); }
[class*="st-key-nf_ap_sending_"] strong { color: var(--nf-warning); }
[class*="st-key-nf_ap_approved_"] { border-left-color: var(--nf-success); }
[class*="st-key-nf_ap_approved_"] strong { color: var(--nf-success); }
[class*="st-key-nf_ap_draft_ready_"] { border-left-color: var(--nf-accent); }
[class*="st-key-nf_ap_draft_ready_"] strong { color: var(--nf-accent); }
[class*="st-key-nf_ap_"] [data-testid="stText"] { font-weight: 500; color: var(--nf-text); }

/* Static tables (shortlist, recent activity): quiet headers, roomy rows, own scroll. */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTable"] {
  border: 1px solid var(--nf-border); border-radius: 0.75rem; overflow: hidden; }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTable"] th {
  background: var(--nf-raised); font-size: 0.72rem; font-weight: 600; text-transform: uppercase;
  letter-spacing: 0.06em; color: var(--nf-secondary); }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTable"] td {
  font-size: 0.88rem; padding-top: 0.55rem; padding-bottom: 0.55rem; }
[data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stDataFrame"] {
  border: 1px solid var(--nf-border); border-radius: 0.75rem; overflow: hidden; }

/* Revenue Recovery: severity is visible on the group heading and on every card. */
.st-key-nf_rr_counts [data-testid="stMetric"] { background: var(--nf-surface); }
.st-key-nf_rr_counts > div:nth-child(2) [data-testid="stMetricValue"] { color: var(--nf-critical); }
.st-key-nf_rr_counts > div:nth-child(3) [data-testid="stMetricValue"] { color: var(--nf-warning); }
.st-key-nf_rr_counts > div:nth-child(4) [data-testid="stMetricValue"] { color: var(--nf-accent); }
[class*="st-key-nf_rr_group_"] h4::before { content: ""; display: inline-block; width: 0.6rem;
  height: 0.6rem; border-radius: 50%; margin-right: 0.55rem; vertical-align: 0.1rem;
  background: var(--nf-border-control); }
.st-key-nf_rr_group_critical h4::before { background: var(--nf-critical); }
.st-key-nf_rr_group_high h4::before { background: var(--nf-warning); }
.st-key-nf_rr_group_medium h4::before { background: var(--nf-accent); }
[class*="st-key-nf_rr_group_"] [class*="st-key-nf_rr_card_"] {
  background: var(--nf-surface); border-left-width: 3px; border-left-color: var(--nf-border-control); }
.st-key-nf_rr_group_critical [class*="st-key-nf_rr_card_"] { border-left-color: var(--nf-critical); }
.st-key-nf_rr_group_high [class*="st-key-nf_rr_card_"] { border-left-color: var(--nf-warning); }
.st-key-nf_rr_group_medium [class*="st-key-nf_rr_card_"] { border-left-color: var(--nf-accent); }
[class*="st-key-nf_rr_card_"] [data-testid="stText"] { line-height: 1.55; color: var(--nf-text); }
[class*="st-key-nf_rr_card_"] [data-testid="stText"]:first-of-type { color: var(--nf-secondary); }

/* Disabled primary buttons have no lime fill, so the foundation's dark label (meant for the
   lime fill) became invisible (seen on 'Send approved email'). Use a readable muted label. */
[data-testid="stBaseButton-primary"]:disabled,
[data-testid="stBaseButton-primary"]:disabled p { color: var(--nf-secondary); }

/* Lead inspector: identity header and calmer editors. */
.nf-lead-head { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 0.75rem; }
.nf-lead-ref { font: 600 1.05rem/1.2 var(--nf-font-mono); color: var(--nf-text); }
.nf-chip { display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.2rem 0.6rem;
  border-radius: 999px; border: 1px solid var(--nf-border); background: var(--nf-raised);
  font: 500 0.78rem/1.3 var(--nf-font-sans); color: var(--nf-secondary); }
.nf-chip b { color: var(--nf-text); font-weight: 600; }
.nf-chip--hot b { color: var(--nf-critical); }
.nf-chip--warm b { color: var(--nf-warning); }
.nf-chip--cold b { color: var(--nf-secondary); }
.nf-handoff-head { padding: 0.9rem 1rem; margin: 0.25rem 0 0.5rem; background: var(--nf-surface);
  border: 1px solid var(--nf-border); border-radius: 0.9rem; }
.st-key-nf_handoffs [data-testid="stText"] { line-height: 1.6; }
.st-key-nf_lead_summary { background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 1rem; padding: 1rem 1.1rem; }
.st-key-nf_lead_summary [data-testid="stText"] { font: 600 1.05rem/1.4 var(--nf-font-sans); }
.st-key-nf_inspector [data-testid="stTextAreaRootElement"] { border-radius: 0.6rem;
  background: var(--nf-bg); }
.st-key-nf_inspector [data-testid="stTextAreaRootElement"] textarea { line-height: 1.6; }

@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) { padding: 4.25rem 1rem 2rem; }
  .st-key-nf_kpi_strip [data-testid="stColumn"] + [data-testid="stColumn"] {
    border-left: 0; padding-left: 0; }
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_admin_hero) [data-testid="stTabs"] [role="tablist"] {
    width: 100%; }
}

@media (max-width: 640px) {
  .st-key-lead_capture_form, [data-testid="stForm"]:has(.st-key-nf_service) { padding: 1rem; }
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_quote_hero) { padding: 4.25rem 1rem 2rem; }
  [data-testid="stForm"]:has(.st-key-nf_service) [data-testid="stBaseButton-primaryFormSubmit"] {
    width: 100%; }
}

@media (max-width: 640px) {
  /* Phones: tighter workspace, smaller title, fuller-width user bubbles. */
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_hero) { padding: 4.25rem 1rem 1rem; }
  .nf-hero-title { font-size: 1.65rem; }
  .st-key-nf_actions { justify-content: flex-start; }
  .st-key-nf_prompts [data-testid^="stBaseButton-"] { min-height: 0; }
  [data-testid="stChatMessageContent"][aria-label="Chat message from user"] { max-width: 85%; }
  [data-testid="stBottomBlockContainer"] { padding: 0.5rem 1rem 1rem; }
}

/* ---------- Sidebar footer: developer portfolio link (all views) ----------
   Scoped to the keyed container nf_portfolio; the link button renders as an anchor. */
[data-testid="stSidebar"] .st-key-nf_portfolio {
  margin-top: 1.5rem; padding-top: 1rem; border-top: 1px solid var(--nf-border); gap: 0.5rem; }
.nf-portfolio-label { margin: 0; font: 600 0.7rem/1.2 var(--nf-font-sans);
  color: var(--nf-secondary); text-transform: uppercase; letter-spacing: 0.1em; }
[data-testid="stSidebar"] .st-key-nf_portfolio a {
  min-height: 2.25rem; padding: 0.375rem 0.75rem; background: transparent;
  border: 1px solid var(--nf-border-control); border-radius: var(--nf-radius);
  color: var(--nf-text); transition: border-color 120ms ease, background-color 120ms ease; }
[data-testid="stSidebar"] .st-key-nf_portfolio a p { font-size: 0.86rem; font-weight: 500; }
[data-testid="stSidebar"] .st-key-nf_portfolio a:hover {
  border-color: var(--nf-accent); background: var(--nf-raised); }
[data-testid="stSidebar"] .st-key-nf_portfolio a:hover p,
[data-testid="stSidebar"] .st-key-nf_portfolio a:hover span { color: var(--nf-accent); }
[data-testid="stSidebar"] .st-key-nf_portfolio a:focus-visible {
  outline: 2px solid var(--nf-accent); outline-offset: 2px; }
"""
SHELL_STYLESHEET = f"<style>{_SHELL_CSS}</style>"

# Static brand markup (no runtime data).
BRAND_HTML = (
    '<div class="nf-brand">'
    '<div class="nf-brand-mark" aria-hidden="true">N</div>'
    '<div><div class="nf-brand-name">NexiaFlow</div>'
    '<div class="nf-brand-tag">Revenue Intelligence</div></div>'
    '</div>'
)

# Sidebar footer: external developer portfolio (static; opens in a new browser tab).
PORTFOLIO_URL = "https://antariksh-portfolio-six.vercel.app/"
PORTFOLIO_BUTTON_LABEL = "Visit My Portfolio"
PORTFOLIO_LABEL_HTML = '<p class="nf-portfolio-label">Developer Portfolio</p>'


def render_portfolio_link() -> None:
    """Render the portfolio link once, at the bottom of the sidebar (called from `main()`)."""
    with st.sidebar.container(key="nf_portfolio"):
        st.html(PORTFOLIO_LABEL_HTML)
        st.link_button(PORTFOLIO_BUTTON_LABEL, PORTFOLIO_URL, icon=":material/open_in_new:",
                       icon_position="right", width="stretch")


def assistant_hero_html(ai_ready: bool) -> str:
    """Static hero markup for the Assistant workspace. The status line reflects the real
    configuration (`ai_ready`); no other runtime or customer data is interpolated."""
    status = ('<span class="nf-dot"></span>Assistant online · answers come from the knowledge base'
              if ai_ready else
              '<span class="nf-dot nf-dot--off"></span>Assistant offline · quotes and specialists '
              'are still available')
    return (
        '<div class="nf-hero">'
        f'<div class="nf-eyebrow">{status}</div>'
        '<h1 class="nf-hero-title">AI Business Assistant</h1>'
        '<p class="nf-hero-sub">Ask about NexiaFlow Solutions\' services, pricing, onboarding and '
        'policies. Answers come only from our official knowledge base.</p>'
        '</div>'
    )


def quote_hero_html() -> str:
    """Static hero for the Quote / Consultation workspace. The response-time line is the
    existing, knowledge-base-backed wording; nothing else is promised."""
    return (
        '<div class="nf-hero">'
        '<div class="nf-eyebrow"><span class="nf-dot"></span>Consultation request · '
        'a specialist follows up within 24 hours on business days</div>'
        '<h1 class="nf-hero-title">Get a quote or consultation</h1>'
        '<p class="nf-hero-sub">Tell us about your project. We\'ll prioritise your request and a '
        'NexiaFlow specialist will follow up within 24 hours on business days.</p>'
        '</div>'
    )


def quote_section_html(step: str, title: str, description: str) -> str:
    """Static numbered section heading for the quote form (arguments are constants)."""
    return (f'<div class="nf-section"><div class="nf-step">{step}</div><div>'
            f'<div class="nf-section-title">{title}</div>'
            f'<div class="nf-section-desc">{description}</div></div></div>')


# Static side panel; every statement restates existing, supported behaviour or wording.
QUOTE_NEXT_STEPS_HTML = (
    '<div class="nf-panel">'
    '<div class="nf-panel-title">What happens next</div>'
    '<ol>'
    '<li><div class="nf-step">1</div><div><strong>Your request is saved</strong>'
    '<span>You receive a reference to quote in any correspondence.</span></div></li>'
    '<li><div class="nf-step">2</div><div><strong>Your requirements are reviewed</strong>'
    '<span>The NexiaFlow team uses your details to review what you need.</span></div></li>'
    '<li><div class="nf-step">3</div><div><strong>A specialist follows up</strong>'
    '<span>Within 24 hours on business days.</span></div></li>'
    '</ol>'
    '<div class="nf-panel-hours">Business hours: Monday–Friday, 9:00 AM – 6:00 PM IST.</div>'
    '</div>'
)


def admin_hero_html() -> str:
    """Static hero for the Admin Dashboard (shown before and after login; no data)."""
    return (
        '<div class="nf-hero">'
        '<div class="nf-eyebrow"><span class="nf-dot"></span>Revenue Intelligence Control Center · '
        'internal, password-protected</div>'
        '<h1 class="nf-hero-title">Admin Dashboard</h1>'
        '<p class="nf-hero-sub">Pipeline, approvals, recovery alerts and human handoffs, computed '
        'from stored records.</p>'
        '</div>'
    )


KPI_STRIP_LABEL_HTML = '<div class="nf-strip-label">Pipeline snapshot</div>'


def lead_summary_html(lead: dict) -> str:
    """Identity chips for the lead being inspected. Every value is HTML-escaped; customer
    free text (name, email, requirements) is NOT included here — it stays in `st.text`."""
    from html import escape

    def chip(label: str, value: object, extra: str = "") -> str:
        shown = escape(str(value)) if value not in (None, "") else "—"
        return f'<span class="nf-chip{extra}">{escape(label)} <b>{shown}</b></span>'

    tier = str(lead.get("lead_score") or "")
    score = lead.get("score_total")
    reference = lead.get("reference_code") or f"#{lead.get('id')} (legacy)"
    return (
        '<div class="nf-lead-head">'
        f'<span class="nf-lead-ref">{escape(str(reference))}</span>'
        + chip("Tier", tier, f" nf-chip--{escape(tier.lower())}" if tier in ("Hot", "Warm", "Cold") else "")
        + chip("Score", f"{score}/100" if score is not None else None)
        + chip("Pipeline", lead.get("status"))
        + chip("Follow-up", lead.get("followup_status") or "Not Generated")
        + chip("Source", lead.get("source") or "form")
        + '</div>'
    )


def handoff_summary_html(handoff: dict) -> str:
    """Status header for the inspected handoff. Values are HTML-escaped; the customer's name,
    email and question are NOT included here (they stay in `st.text`)."""
    from html import escape

    status = str(handoff.get("status") or "")
    tone = {"Pending": "warm", "In Progress": "cold", "Resolved": ""}.get(status, "")
    reference = handoff.get("reference_code") or f"#{handoff.get('id')}"
    created = str(handoff.get("created_at") or "")[:16].replace("T", " ")
    linked = handoff.get("lead_id")
    return (
        '<div class="nf-lead-head nf-handoff-head">'
        f'<span class="nf-lead-ref">{escape(str(reference))}</span>'
        f'<span class="nf-chip{" nf-chip--" + tone if tone else ""}">Status <b>{escape(status) or "—"}</b></span>'
        f'<span class="nf-chip">Requested <b>{escape(created) or "—"} UTC</b></span>'
        f'<span class="nf-chip">Linked lead <b>{escape("#" + str(linked)) if linked else "none"}</b></span>'
        '</div>'
    )


def apply_theme() -> None:
    """Emit the static global stylesheets. Call exactly once per script run.

    Streamlit removes elements that are not re-rendered in a run, so the style elements must
    be emitted on every rerun to stay active; calling this once per run (from `main`) keeps a
    single copy of each rather than accumulating duplicates. `<style>`-only `st.html` blocks
    take no layout space.
    """
    st.html(STYLESHEET)
    st.html(SHELL_STYLESHEET)
