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
# Main workspace: warm off-white, white cards, graphite text.
BACKGROUND = "#F7F6F2"      # page
SURFACE = "#FFFFFF"         # cards
RAISED = "#F1F0EA"          # soft neutral: inputs, nested panels, hover
BORDER_SUBTLE = "#E4E2DA"   # decorative lines and card borders
BORDER_CONTROL = "#8C897E"  # widget outlines: >= 3:1 against background, surface and raised
ACCENT = "#C5F477"          # brand lime — fills only (primary actions, brand mark)
ACCENT_INK = "#3F6212"      # lime-family text on light backgrounds (7.4:1 on white)
ACCENT_STRONG = "#5C8A14"   # bars, outlines, accent borders (>= 3:1 on white and raised)
ON_ACCENT = "#111713"       # text on the lime accent (14.3:1)
SECONDARY = "#5B6157"       # secondary text (6.1:1 on background)
TEXT = "#1B211C"            # primary text (15.6:1 on background)
WARNING = "#8A5300"
CRITICAL = "#B42318"
SUCCESS = "#1E7A47"
SHADOW = "0 1px 2px rgba(27, 33, 28, 0.05), 0 4px 14px rgba(27, 33, 28, 0.05)"
# Sidebar: dark graphite brand rail (unchanged identity).
SIDEBAR_BG = "#141A16"
SIDEBAR_SURFACE = "#1B231D"
SIDEBAR_RAISED = "#232D26"
SIDEBAR_BORDER = "#2C382F"
SIDEBAR_BORDER_CONTROL = "#6B7D70"
SIDEBAR_SECONDARY = "#A3B3A6"
SIDEBAR_TEXT = "#F3F5F0"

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
  --nf-accent: {ACCENT}; --nf-accent-ink: {ACCENT_INK}; --nf-accent-strong: {ACCENT_STRONG};
  --nf-on-accent: {ON_ACCENT}; --nf-accent-tint: rgba(197, 244, 119, 0.34);
  --nf-accent-tint-border: rgba(92, 138, 20, 0.35);
  --nf-secondary: {SECONDARY}; --nf-text: {TEXT};
  --nf-warning: {WARNING}; --nf-critical: {CRITICAL}; --nf-success: {SUCCESS};
  --nf-shadow: {SHADOW};
  --nf-font-sans: {FONT_SANS}; --nf-font-mono: {FONT_MONO}; --nf-radius: {RADIUS};
}}
/* The sidebar stays a dark graphite rail: re-declare the tokens inside it so every existing
   sidebar rule renders exactly as before (lime is readable on graphite). */
[data-testid="stSidebar"] {{
  --nf-bg: {SIDEBAR_BG}; --nf-surface: {SIDEBAR_SURFACE}; --nf-raised: {SIDEBAR_RAISED};
  --nf-border: {SIDEBAR_BORDER}; --nf-border-control: {SIDEBAR_BORDER_CONTROL};
  --nf-secondary: {SIDEBAR_SECONDARY}; --nf-text: {SIDEBAR_TEXT};
  --nf-accent-ink: {ACCENT}; --nf-accent-strong: {ACCENT};
  --nf-accent-tint: rgba(197, 244, 119, 0.12); --nf-accent-tint-border: rgba(197, 244, 119, 0.32);
}}

/* Primary actions use the lime brand fill with a graphite label (14.3:1, not white 1.3:1).
   Streamlit's primaryColor (config.toml) is the darker olive used for checkboxes, focus and
   tab indicators, so the lime fill is set here. */
button[data-testid="stBaseButton-primary"],
button[data-testid="stBaseButton-primaryFormSubmit"] {{
  background-color: var(--nf-accent);
  border: 1px solid var(--nf-accent-tint-border);
}}
button[data-testid="stBaseButton-primary"]:hover,
button[data-testid="stBaseButton-primaryFormSubmit"]:hover {{
  background-color: #B6E85E;
  border-color: var(--nf-accent-strong);
}}
button[data-testid="stBaseButton-primary"]:disabled {{
  background-color: var(--nf-raised);
  border-color: var(--nf-border);
}}
[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stBaseButton-primary"] p,
[data-testid="stBaseButton-primaryFormSubmit"] p {{
  color: var(--nf-on-accent);
  font-weight: 600;
}}

/* Forms read as cards: soft border, white surface, restrained shadow (widget outlines inside
   keep the stronger control border for 3:1 non-text contrast). */
[data-testid="stForm"] {{
  border-color: var(--nf-border);
  background-color: var(--nf-surface);
  box-shadow: var(--nf-shadow);
}}
/* Borderless forms already inside a card wrapper (Growth Audit, Marketing): no second card. */
.st-key-nf_audit_form [data-testid="stForm"], .st-key-nf_mkt_form [data-testid="stForm"] {{
  box-shadow: none;
}}

/* Always-visible keyboard focus on every Streamlit button. */
[data-testid^="stBaseButton-"]:focus-visible {{
  outline: 2px solid var(--nf-accent-strong);
  outline-offset: 2px;
}}

/* Numbers read as data: monospace, tabular figures. */
[data-testid="stMetricValue"] {{
  font-family: var(--nf-font-mono);
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.01em;
}}

/* Captions in the secondary tone at full opacity (6.1:1 on the light background; Streamlit's
   default 60% caption opacity would drop it below 3:1). */
[data-testid="stCaptionContainer"] {{
  color: var(--nf-secondary);
  opacity: 1;
}}

/* Dialog backdrop: in Streamlit 1.67 the stDialog element is the full-viewport overlay that
   wraps the dialog panel. A soft graphite wash keeps the dialog in focus. */
[data-testid="stDialog"] {{
  background-color: rgba(17, 23, 19, 0.45);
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
  display: grid; place-items: center; background: var(--nf-accent); color: var(--nf-on-accent);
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
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(1) [data-testid="stRadioOption"]::before { content: "home"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(2) [data-testid="stRadioOption"]::before { content: "insights"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(3) [data-testid="stRadioOption"]::before { content: "campaign"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(4) [data-testid="stRadioOption"]::before { content: "settings_suggest"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(5) [data-testid="stRadioOption"]::before { content: "forum"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(6) [data-testid="stRadioOption"]::before { content: "request_quote"; }
[data-testid="stSidebar"] [data-testid="stRadioGroup"] > div:nth-child(7) [data-testid="stRadioOption"]::before { content: "monitoring"; }
[data-testid="stSidebar"] [data-testid="stRadioOption"] p { font-size: 0.92rem; font-weight: 500;
  color: var(--nf-secondary); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover { background: var(--nf-raised); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) {
  background: var(--nf-raised); border-color: var(--nf-border);
  box-shadow: inset 3px 0 0 var(--nf-accent-strong); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p,
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked)::before {
  color: var(--nf-text); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked)::before {
  color: var(--nf-accent-ink); }
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:focus-visible) {
  outline: 2px solid var(--nf-accent-strong); outline-offset: 2px; }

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
  border-color: var(--nf-accent-ink); background: var(--nf-raised); transform: translateY(-1px); }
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
  color: var(--nf-accent-ink); font-size: 1.15rem; }

/* Conversation: assistant rows read as content, user turns as right-aligned bubbles. */
[data-testid="stChatMessage"] { background: transparent; padding: 0.85rem 0; gap: 0.9rem; }
[data-testid="stChatMessageAvatarCustom"] { width: 2.1rem; height: 2.1rem; border-radius: 0.6rem;
  background: var(--nf-accent-tint); border: 1px solid var(--nf-accent-tint-border); }
[data-testid="stChatMessageAvatarCustom"] [data-testid="stIconMaterial"] {
  color: var(--nf-accent-ink); font-size: 1.15rem; }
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
  background: var(--nf-surface); box-shadow: var(--nf-shadow);
  transition: border-color 120ms ease; }
[data-testid="stChatInput"]:focus-within { border-color: var(--nf-accent-ink); }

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
  display: grid; place-items: center; background: var(--nf-accent-tint);
  border: 1px solid var(--nf-accent-tint-border); color: var(--nf-accent-ink);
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
  min-height: 3.25rem; border-left: 3px solid var(--nf-accent-strong); font-weight: 500; }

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
  color: var(--nf-accent-ink); }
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
  background: transparent; box-shadow: inset 0 -2px 0 var(--nf-accent-strong); }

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
  box-shadow: inset 3px 0 0 var(--nf-accent-strong); }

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
[class*="st-key-nf_ap_draft_ready_"] { border-left-color: var(--nf-accent-ink); }
[class*="st-key-nf_ap_draft_ready_"] strong { color: var(--nf-accent-ink); }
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
.st-key-nf_rr_counts > div:nth-child(4) [data-testid="stMetricValue"] { color: var(--nf-accent-ink); }
[class*="st-key-nf_rr_group_"] h4::before { content: ""; display: inline-block; width: 0.6rem;
  height: 0.6rem; border-radius: 50%; margin-right: 0.55rem; vertical-align: 0.1rem;
  background: var(--nf-border-control); }
.st-key-nf_rr_group_critical h4::before { background: var(--nf-critical); }
.st-key-nf_rr_group_high h4::before { background: var(--nf-warning); }
.st-key-nf_rr_group_medium h4::before { background: var(--nf-accent-strong); }
[class*="st-key-nf_rr_group_"] [class*="st-key-nf_rr_card_"] {
  background: var(--nf-surface); border-left-width: 3px; border-left-color: var(--nf-border-control); }
.st-key-nf_rr_group_critical [class*="st-key-nf_rr_card_"] { border-left-color: var(--nf-critical); }
.st-key-nf_rr_group_high [class*="st-key-nf_rr_card_"] { border-left-color: var(--nf-warning); }
.st-key-nf_rr_group_medium [class*="st-key-nf_rr_card_"] { border-left-color: var(--nf-accent-ink); }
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
  border-color: var(--nf-accent-ink); background: var(--nf-raised); }
[data-testid="stSidebar"] .st-key-nf_portfolio a:hover p,
[data-testid="stSidebar"] .st-key-nf_portfolio a:hover span { color: var(--nf-accent-ink); }
[data-testid="stSidebar"] .st-key-nf_portfolio a:focus-visible {
  outline: 2px solid var(--nf-accent-strong); outline-offset: 2px; }

/* ---------- Home: public landing page (Phase 1) ----------
   Scoped to the keyed container nf_home and our own nf-home / nf-tool / nf-cta classes. */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_home) {
  max-width: calc(1120px + 3rem); padding: 3.75rem 1.5rem 3rem; }
.st-key-nf_home { gap: 0; }
.st-key-nf_home [id] { scroll-margin-top: 4.5rem; }
.nf-home-nav { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 0.5rem 1.5rem; padding: 0.25rem 0 1rem; border-bottom: 1px solid var(--nf-border); }
.nf-home-nav-brand { font: 700 1rem/1.2 var(--nf-font-sans); color: var(--nf-text);
  letter-spacing: -0.01em; }
.nf-home-nav-links { display: flex; flex-wrap: wrap; gap: 0.25rem 1.25rem; }
.nf-home-nav-links a { font: 500 0.88rem/1.6 var(--nf-font-sans); color: var(--nf-secondary);
  text-decoration: none; border-radius: 4px; }
.nf-home-nav-links a:hover { color: var(--nf-accent-ink); }
.nf-home-nav-links a:focus-visible, .nf-cta:focus-visible, .nf-home-footer a:focus-visible {
  outline: 2px solid var(--nf-accent-strong); outline-offset: 2px; }

.st-key-nf_home_hero { padding: 3.5rem 0 3rem; gap: 1.5rem; }
.nf-home-title { max-width: 46rem; font-size: 3rem; line-height: 1.08; letter-spacing: -0.035em; }
.nf-home-sub { max-width: 40rem; font-size: 1.08rem; }
.st-key-nf_home_ctas { gap: 0.75rem; }
.st-key-nf_home_ctas > [data-testid="stElementContainer"] { flex: 0 0 auto; width: auto; }
.nf-cta { display: inline-flex; align-items: center; justify-content: center; min-height: 2.5rem;
  padding: 0.25rem 1.1rem; border-radius: var(--nf-radius); font: 600 0.95rem/1.2 var(--nf-font-sans);
  text-decoration: none; white-space: nowrap; transition: filter 120ms ease; }
.nf-cta--primary { background: var(--nf-accent); color: var(--nf-on-accent); border: 1px solid var(--nf-accent-tint-border); }
.nf-cta--primary:hover { filter: brightness(0.95); color: var(--nf-on-accent); }

.st-key-nf_home_intro, .st-key-nf_home_tools, .st-key-nf_home_how,
.st-key-nf_home_assistant, .st-key-nf_home_contact {
  padding: 2.75rem 0; border-top: 1px solid var(--nf-border); gap: 1rem; }
.nf-home-kicker { font: 600 0.72rem/1.2 var(--nf-font-sans); color: var(--nf-accent-ink);
  text-transform: uppercase; letter-spacing: 0.1em; }
.nf-home-kicker--sub { margin-top: 1.25rem; color: var(--nf-secondary); }
.nf-home-h2 { margin: 0.5rem 0 0.4rem; padding: 0; font: 700 1.65rem/1.2 var(--nf-font-sans);
  letter-spacing: -0.02em; color: var(--nf-text); }
.nf-home-p { margin: 0; max-width: 44rem; font: 400 0.98rem/1.6 var(--nf-font-sans);
  color: var(--nf-secondary); }
.nf-home-tags { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.6rem; }

/* Equal-height tool cards per row: the column's block and the wrapper around each card grow. */
.st-key-nf_home_tools [data-testid="stColumn"] > [data-testid="stVerticalBlock"],
.st-key-nf_home_tools [data-testid="stLayoutWrapper"]:has(> [class*="st-key-nf_tool_"]) {
  flex: 1 1 auto; }
[class*="st-key-nf_tool_"] { flex: 1 1 auto; background: var(--nf-surface);
  border-color: var(--nf-border); border-radius: 0.9rem; padding: 1.25rem; gap: 1rem;
  justify-content: space-between; }
.nf-tool-title { margin: 0.75rem 0 0.35rem; padding: 0; font: 600 1.12rem/1.3 var(--nf-font-sans);
  color: var(--nf-text); }
.nf-tool-text { margin: 0; font: 400 0.92rem/1.55 var(--nf-font-sans); color: var(--nf-secondary); }
.nf-chip--live { border-color: var(--nf-accent-ink); }
.nf-chip--live b { color: var(--nf-accent-ink); }
.nf-chip--soon b { color: var(--nf-secondary); }

/* 'Available now' strip above the Coming Soon cards: the one working tool. */
[class*="st-key-nf_home_available_"] { gap: 1rem; padding: 1rem 1.25rem; background: var(--nf-surface);
  border: 1px solid var(--nf-border-control); border-radius: 0.9rem; }
[class*="st-key-nf_home_available_"] > [data-testid="stElementContainer"]:first-child { flex: 1 1 18rem; }
.nf-available { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 1rem; }
.nf-available strong { display: block; font: 600 1.02rem/1.35 var(--nf-font-sans); color: var(--nf-text); }
.nf-available span:not(.nf-chip) { display: block; font: 400 0.9rem/1.5 var(--nf-font-sans);
  color: var(--nf-secondary); }

.st-key-nf_home_how .nf-home-steps { list-style: none; margin: 0.5rem 0 0; padding: 0; display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem; }
.st-key-nf_home_how .nf-home-steps li { margin: 0; display: flex; flex-direction: column; gap: 0.75rem; padding: 1.1rem;
  background: var(--nf-surface); border: 1px solid var(--nf-border); border-radius: 0.9rem; }
.nf-home-steps strong { display: block; font: 600 0.98rem/1.35 var(--nf-font-sans); color: var(--nf-text); }
.nf-home-steps span { display: block; margin-top: 0.3rem; font: 400 0.88rem/1.5 var(--nf-font-sans);
  color: var(--nf-secondary); }
.nf-home-list { margin: 0.5rem 0 0.75rem; padding-left: 1.2rem; color: var(--nf-text);
  font: 400 0.95rem/1.7 var(--nf-font-sans); }
.nf-home-list li::marker { color: var(--nf-accent-ink); }
.nf-home-note { margin: 0.25rem 0 0; max-width: 44rem; font: 400 0.86rem/1.5 var(--nf-font-sans);
  color: var(--nf-secondary); }
.st-key-nf_home_assistant [data-testid^="stBaseButton-"],
.st-key-nf_home_contact [data-testid^="stBaseButton-"] { width: fit-content; }

.nf-home-footer { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 1rem 2rem;
  padding: 2rem 0 0.5rem; border-top: 1px solid var(--nf-border); }
.nf-home-footer-brand { font: 700 1rem/1.2 var(--nf-font-sans); color: var(--nf-text); }
.nf-home-footer-tag { margin-top: 0.3rem; font: 400 0.88rem/1.5 var(--nf-font-sans);
  color: var(--nf-secondary); }
.nf-home-footer-links { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 1.25rem; }
.nf-home-footer-links a { font: 500 0.86rem/1.6 var(--nf-font-sans); color: var(--nf-secondary);
  text-decoration: none; border-radius: 4px; }
.nf-home-footer-links a:hover { color: var(--nf-accent-ink); }

@media (max-width: 1024px) {
  .nf-home-title { font-size: 2.5rem; }
}
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_home) { padding: 3.5rem 1rem 2rem; }
  .st-key-nf_home_hero { padding: 2.25rem 0 2rem; }
  .nf-home-title { font-size: 2rem; }
  .st-key-nf_home_how .nf-home-steps { grid-template-columns: minmax(0, 1fr); }
  .st-key-nf_home_ctas > [data-testid="stElementContainer"],
  [class*="st-key-nf_home_available_"] > [data-testid="stElementContainer"] { flex: 1 1 100%; width: 100%; }
  .nf-cta { width: 100%; }
  .st-key-nf_home_ctas [data-testid="stButton"],
  .st-key-nf_home_ctas [data-testid^="stBaseButton-"],
  [class*="st-key-nf_home_available_"] > [data-testid="stElementContainer"],
  [class*="st-key-nf_home_available_"] [data-testid="stButton"],
  [class*="st-key-nf_home_available_"] [data-testid^="stBaseButton-"],
  .st-key-home_assistant_cta, .st-key-home_contact_cta,
  .st-key-nf_home_assistant [data-testid="stButton"],
  .st-key-nf_home_contact [data-testid="stButton"],
  .st-key-nf_home_assistant [data-testid^="stBaseButton-"],
  .st-key-nf_home_contact [data-testid^="stBaseButton-"] { width: 100%; }
}

/* ---------- AI Business Growth Audit (Phase 2) ----------
   Scoped to the audit's keyed containers, its form and our own nf-audit classes. */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_audit_hero) {
  max-width: calc(1120px + 3rem); padding: 4.75rem 1.5rem 3rem; }
.st-key-nf_audit_hero { padding-bottom: 1.25rem; margin-bottom: 0.75rem; gap: 1rem;
  border-bottom: 1px solid var(--nf-border); }
.st-key-nf_audit_hero .nf-audit-steps { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem;
  list-style: none; margin: 0; padding: 0; }
.st-key-nf_audit_hero .nf-audit-steps li { display: flex; align-items: center; gap: 0.5rem; margin: 0;
  font: 500 0.86rem/1.4 var(--nf-font-sans); color: var(--nf-secondary); }
.st-key-nf_audit_form { background: var(--nf-surface);
  border: 1px solid var(--nf-border); border-radius: 1rem; padding: 1.5rem; }

.st-key-nf_audit_result, .st-key-nf_audit_contact { gap: 1rem; padding: 1.5rem 0;
  border-bottom: 1px solid var(--nf-border); }
.nf-audit-score { display: grid; grid-template-columns: minmax(12rem, auto) 1fr; gap: 1.5rem;
  align-items: center; padding: 1.25rem 1.5rem; background: var(--nf-surface);
  border: 1px solid var(--nf-border-control); border-radius: 1rem; }
.nf-audit-total { display: flex; flex-direction: column; align-items: flex-start; gap: 0.6rem; }
.nf-audit-number { font: 700 3.5rem/1 var(--nf-font-sans); letter-spacing: -0.04em;
  color: var(--nf-accent-ink); }
.nf-audit-number small { font-size: 1.1rem; color: var(--nf-secondary); letter-spacing: 0; }
.nf-audit-meaning strong { font: 600 1rem/1.3 var(--nf-font-sans); color: var(--nf-text); }
.nf-audit-meaning p { margin: 0.35rem 0 0; font: 400 0.95rem/1.55 var(--nf-font-sans);
  color: var(--nf-text); }
.nf-audit-meaning .nf-audit-note, .nf-audit-report .nf-audit-note { color: var(--nf-secondary);
  font-size: 0.85rem; }
.nf-audit-cats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1rem;
  margin-top: 1rem; }
.nf-audit-cat { padding: 1rem; background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 0.9rem; }
.nf-audit-cat-head { display: flex; justify-content: space-between; align-items: baseline;
  font: 600 0.95rem/1.3 var(--nf-font-sans); color: var(--nf-text); }
.nf-audit-cat-head b { font: 700 1.35rem/1 var(--nf-font-sans); color: var(--nf-text); }
.nf-audit-cat-head small { font-size: 0.8rem; color: var(--nf-secondary); font-weight: 500; }
.nf-audit-bar { height: 0.5rem; margin-top: 0.75rem; border-radius: 999px; background: var(--nf-raised);
  overflow: hidden; }
.nf-audit-bar span { display: block; height: 100%; border-radius: 999px; background: var(--nf-accent-strong); }

.nf-audit-report { display: flex; flex-direction: column; gap: 1rem; }
.nf-audit-report .nf-audit-block { padding: 1.1rem 1.25rem; background: var(--nf-surface);
  border: 1px solid var(--nf-border); border-radius: 0.9rem; }
.nf-audit-report .nf-audit-block h3 { margin: 0 0 0.5rem; padding: 0;
  font: 600 1.02rem/1.3 var(--nf-font-sans); color: var(--nf-text); }
.nf-audit-report .nf-audit-block h4 { margin: 0 0 0.4rem; padding: 0;
  font: 600 0.8rem/1.3 var(--nf-font-sans); color: var(--nf-accent-ink); text-transform: uppercase;
  letter-spacing: 0.06em; }
.nf-audit-report .nf-audit-block p, .nf-audit-report .nf-audit-block li {
  font: 400 0.93rem/1.6 var(--nf-font-sans); color: var(--nf-text); }
.nf-audit-report .nf-audit-block p { margin: 0; }
.nf-audit-report .nf-audit-block ul { margin: 0; padding-left: 1.2rem; }
.nf-audit-report .nf-audit-block li::marker { color: var(--nf-accent-ink); }
.nf-audit-report .nf-audit-two, .nf-audit-report .nf-audit-plan { display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem; }
.nf-audit-report .nf-audit-plan { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.nf-audit-report .nf-audit-recs { list-style: none; margin: 0; padding: 0; display: flex;
  flex-direction: column; gap: 0.75rem; }
.nf-audit-report .nf-audit-recs > li { display: flex; gap: 0.75rem; margin: 0; }
.nf-audit-report .nf-audit-recs strong { display: block; font-weight: 600; }
.nf-audit-report .nf-audit-recs span:not(.nf-step) { display: block; color: var(--nf-secondary);
  font-size: 0.9rem; }

@media (max-width: 1024px) {
  .nf-audit-cats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_audit_hero) { padding: 4.25rem 1rem 2rem; }
  .st-key-nf_audit_form { padding: 1rem; }
  .nf-audit-score, .nf-audit-cats, .nf-audit-report .nf-audit-two,
  .nf-audit-report .nf-audit-plan { grid-template-columns: minmax(0, 1fr); }
  .nf-audit-number { font-size: 2.75rem; }
}

/* ---------- AI Marketing Strategy Generator (Phase 3) ----------
   Scoped to the page's keyed containers and nf-mkt / nf-cal / nf-budget classes; the strategy
   body reuses the Growth Audit report blocks (nf-audit-report / nf-audit-block). */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_mkt_hero) {
  max-width: calc(1120px + 3rem); padding: 4.75rem 1.5rem 3rem; }
.st-key-nf_mkt_hero { padding-bottom: 1.25rem; margin-bottom: 0.75rem; gap: 1rem;
  border-bottom: 1px solid var(--nf-border); }
.st-key-nf_mkt_hero .nf-audit-steps { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem;
  list-style: none; margin: 0; padding: 0; }
.st-key-nf_mkt_hero .nf-audit-steps li { display: flex; align-items: center; gap: 0.5rem; margin: 0;
  font: 500 0.86rem/1.4 var(--nf-font-sans); color: var(--nf-secondary); }
.st-key-nf_mkt_form { background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 1rem; padding: 1.5rem; }
.st-key-nf_mkt_result { gap: 1rem; padding: 1.5rem 0; border-bottom: 1px solid var(--nf-border); }
.st-key-nf_mkt_actions { gap: 0.75rem; }

.nf-audit-report .nf-mkt-statement { font-size: 1.02rem; font-weight: 500; color: var(--nf-accent-ink); }
.nf-audit-report .nf-mkt-card { display: flex; flex-direction: column; gap: 0.4rem; padding: 0.9rem 1rem;
  background: var(--nf-bg); border: 1px solid var(--nf-border); border-radius: 0.75rem; }
.nf-audit-report .nf-mkt-card .nf-chip { width: fit-content; }
.nf-audit-report .nf-mkt-funnel { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0.75rem; }
.nf-audit-report .nf-mkt-funnel > div { padding: 0.8rem 0.9rem; background: var(--nf-bg);
  border: 1px solid var(--nf-border); border-top: 3px solid var(--nf-accent-strong); border-radius: 0.75rem; }

.nf-audit-report .nf-cal { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.75rem; }
.nf-audit-report .nf-cal-week { padding: 0.8rem 0.9rem; background: var(--nf-bg);
  border: 1px solid var(--nf-border); border-radius: 0.75rem; }
.nf-audit-report .nf-cal-week .nf-cal-list { list-style: none; margin: 0; padding: 0; display: flex;
  flex-direction: column; gap: 0.6rem; }
.nf-audit-report .nf-cal-week .nf-cal-list li { display: flex; flex-direction: column; gap: 0.1rem;
  padding-top: 0.6rem; border-top: 1px solid var(--nf-border); font-size: 0.86rem; line-height: 1.45; }
.nf-audit-report .nf-cal-week .nf-cal-list li:first-child { border-top: 0; padding-top: 0; }
.nf-audit-report .nf-cal-day { font: 600 0.72rem/1.2 var(--nf-font-sans); color: var(--nf-accent-ink);
  text-transform: uppercase; letter-spacing: 0.06em; }
.nf-audit-report .nf-cal-list em { color: var(--nf-secondary); font-style: normal; font-size: 0.8rem; }

.nf-audit-report .nf-budget-row { margin-bottom: 0.9rem; }
.nf-audit-report .nf-budget-head { display: flex; justify-content: space-between; gap: 1rem;
  font: 600 0.92rem/1.3 var(--nf-font-sans); color: var(--nf-text); }
.nf-audit-report .nf-budget-head b { color: var(--nf-accent-ink); }
.nf-audit-report .nf-budget-row p { margin: 0.35rem 0 0; color: var(--nf-secondary); font-size: 0.86rem; }

@media (max-width: 1024px) {
  .nf-audit-report .nf-cal, .nf-audit-report .nf-mkt-funnel { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_mkt_hero) { padding: 4.25rem 1rem 2rem; }
  .st-key-nf_mkt_form { padding: 1rem; }
  .nf-audit-report .nf-cal, .nf-audit-report .nf-mkt-funnel { grid-template-columns: minmax(0, 1fr); }
}

/* ---------- AI Automation Opportunity Finder (Phase 4) ----------
   Scoped to the page's keyed containers and nf-auto classes; report blocks reuse nf-audit-*. */
[data-testid="stMainBlockContainer"]:has(.st-key-nf_auto_hero) {
  max-width: calc(1120px + 3rem); padding: 4.75rem 1.5rem 3rem; }
.st-key-nf_auto_hero { padding-bottom: 1.25rem; margin-bottom: 0.75rem; gap: 1rem;
  border-bottom: 1px solid var(--nf-border); }
.st-key-nf_auto_hero .nf-audit-steps { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem;
  list-style: none; margin: 0; padding: 0; }
.st-key-nf_auto_hero .nf-audit-steps li { display: flex; align-items: center; gap: 0.5rem; margin: 0;
  font: 500 0.86rem/1.4 var(--nf-font-sans); color: var(--nf-secondary); }
.st-key-nf_auto_form { background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 1rem; padding: 1.5rem; }
[class*="st-key-nf_auto_proc_"] { background: var(--nf-bg); border-color: var(--nf-border);
  border-radius: 0.75rem; }
.nf-auto-proc-title { font: 600 0.95rem/1.3 var(--nf-font-sans); color: var(--nf-accent-ink); }
.st-key-nf_auto_result { gap: 1rem; padding: 1.5rem 0; border-bottom: 1px solid var(--nf-border); }
.st-key-nf_auto_actions { gap: 0.75rem; }

.nf-audit-cats.nf-auto-cats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.nf-auto-cat-note { margin: 0.5rem 0 0; font: 400 0.8rem/1.4 var(--nf-font-sans); color: var(--nf-secondary); }
.nf-auto-groups { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem; margin-top: 1rem; }
.nf-auto-group { padding: 1rem; background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-top: 3px solid var(--nf-secondary); border-radius: 0.9rem; }
.nf-auto-group--high { border-top-color: var(--nf-accent-ink); }
.nf-auto-group--medium { border-top-color: var(--nf-warning); }
.nf-auto-group h4 { margin: 0 0 0.6rem; padding: 0; font: 600 0.8rem/1.2 var(--nf-font-sans);
  text-transform: uppercase; letter-spacing: 0.06em; color: var(--nf-text); }
.nf-auto-group p { margin: 0; color: var(--nf-secondary); font-size: 0.88rem; }
.nf-auto-group .nf-auto-list { list-style: none; margin: 0; padding: 0; display: flex;
  flex-direction: column; gap: 0.75rem; }
.nf-auto-group .nf-auto-list li { display: flex; flex-direction: column; align-items: flex-start;
  gap: 0.25rem; margin: 0; }
.nf-auto-list strong { font: 600 0.92rem/1.35 var(--nf-font-sans); color: var(--nf-text); }
.nf-auto-list span { font: 400 0.82rem/1.4 var(--nf-font-sans); color: var(--nf-secondary); }
.nf-auto-list .nf-auto-reason { font-size: 0.78rem; }
.nf-auto-footnote { margin: 0.75rem 0 0; font: 400 0.82rem/1.5 var(--nf-font-sans); color: var(--nf-secondary); }

.nf-auto-chip b { font-weight: 600; }
.nf-auto-chip--high { border-color: var(--nf-accent-ink); }
.nf-auto-chip--high b { color: var(--nf-accent-ink); }
.nf-auto-chip--medium b, .nf-auto-chip--review b { color: var(--nf-warning); }
.nf-auto-chip--review { border-color: var(--nf-warning); }
.nf-auto-chip--unsuitable b { color: var(--nf-critical); }
.nf-auto-chip--suitable b { color: var(--nf-success); }

.nf-auto-opps { display: flex; flex-direction: column; gap: 1rem; }
.nf-audit-report .nf-auto-opps-title { margin: 0.5rem 0 0; padding: 0;
  font: 600 1.02rem/1.3 var(--nf-font-sans); color: var(--nf-text); }
.nf-auto-opp { display: flex; flex-direction: column; gap: 0.9rem; padding: 1.2rem 1.25rem;
  background: var(--nf-surface); border: 1px solid var(--nf-border-control); border-radius: 0.9rem; }
.nf-auto-opp-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
  gap: 0.5rem 1rem; }
.nf-audit-report .nf-auto-opp-head h3 { margin: 0; padding: 0; font: 600 1.08rem/1.3 var(--nf-font-sans);
  color: var(--nf-text); }
.nf-auto-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; }
.nf-auto-compare, .nf-auto-grid { display: grid; gap: 0.75rem; }
.nf-auto-compare { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.nf-auto-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.nf-auto-field { padding: 0.75rem 0.85rem; background: var(--nf-bg); border: 1px solid var(--nf-border);
  border-radius: 0.7rem; }
.nf-audit-report .nf-auto-field h4 { margin: 0 0 0.35rem; padding: 0; font: 600 0.74rem/1.2 var(--nf-font-sans);
  color: var(--nf-accent-ink); text-transform: uppercase; letter-spacing: 0.06em; }
.nf-audit-report .nf-auto-field p, .nf-audit-report .nf-auto-field li {
  margin: 0; font: 400 0.9rem/1.55 var(--nf-font-sans); color: var(--nf-text); }
.nf-audit-report .nf-auto-field ul, .nf-audit-report .nf-auto-steps { margin: 0; padding-left: 1.2rem; }
.nf-audit-report .nf-auto-steps li::marker { color: var(--nf-accent-ink); font-weight: 600; }
.nf-auto-roadmap { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.75rem; }
.nf-auto-roadmap > div { padding: 0.9rem; background: var(--nf-bg); border: 1px solid var(--nf-border);
  border-radius: 0.75rem; }
.nf-audit-report .nf-auto-roadmap h4 { margin: 0.5rem 0 0.15rem; padding: 0;
  font: 600 0.95rem/1.3 var(--nf-font-sans); color: var(--nf-text); }

@media (max-width: 1024px) {
  .nf-audit-cats.nf-auto-cats, .nf-auto-roadmap { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .nf-auto-groups, .nf-auto-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"]:has(.st-key-nf_auto_hero) { padding: 4.25rem 1rem 2rem; }
  .st-key-nf_auto_form { padding: 1rem; }
  .nf-audit-cats.nf-auto-cats, .nf-auto-roadmap, .nf-auto-compare { grid-template-columns: minmax(0, 1fr); }
}

/* ---------- Admin: Lead Intelligence tab (Phase 5) ----------
   Scoped to nf-li classes and the tab's keyed containers; priority columns reuse nf-auto-group. */
.st-key-nf_li { gap: 1rem; }
.st-key-nf_li_filters { gap: 1rem; }
.nf-li-stats { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 0.75rem; }
.nf-li-stat { display: flex; flex-direction: column; gap: 0.3rem; padding: 0.85rem 1rem;
  background: var(--nf-surface); border: 1px solid var(--nf-border); border-radius: 0.8rem; }
.nf-li-stat span { font: 500 0.78rem/1.2 var(--nf-font-sans); color: var(--nf-secondary); }
.nf-li-stat b { font: 700 1.6rem/1 var(--nf-font-sans); color: var(--nf-text); }
.nf-li-list em { font: 400 0.8rem/1.4 var(--nf-font-sans); font-style: normal; color: var(--nf-text); }
.st-key-nf_li_detail { gap: 0.75rem; padding: 1.1rem 1.25rem; background: var(--nf-surface);
  border: 1px solid var(--nf-border-control); border-radius: 0.9rem; }
.nf-li-detail-head { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 0.9rem; }
.nf-li-detail-head strong { font: 600 1.05rem/1.2 var(--nf-font-mono); color: var(--nf-text); }
.nf-li-score { margin-left: auto; font: 700 1.6rem/1 var(--nf-font-sans); color: var(--nf-accent-ink); }
.nf-li-score small { font-size: 0.85rem; color: var(--nf-secondary); }
.nf-li-h3 { margin: 0.75rem 0 0; padding: 0; font: 600 1.02rem/1.3 var(--nf-font-sans); color: var(--nf-text); }

@media (max-width: 1024px) {
  .nf-li-stats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  .nf-li-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

/* ---------- Admin: Sales Pipeline & Analytics tabs (Phase 6) ----------
   Scoped to nf-pl classes and the tabs' keyed containers; bars reuse nf-audit / nf-budget. */
.st-key-nf_pl, .st-key-nf_sa { gap: 1rem; }
.st-key-nf_sa_filters { gap: 1rem; }
.nf-pl-board { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.75rem; }
.nf-pl-col { padding: 0.85rem; background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 0.9rem; min-width: 0; }
.nf-pl-col-head { display: flex; justify-content: space-between; align-items: baseline; }
.nf-pl-col-head h4 { margin: 0; padding: 0; font: 600 0.82rem/1.2 var(--nf-font-sans);
  text-transform: uppercase; letter-spacing: 0.06em; color: var(--nf-text); }
.nf-pl-col-head b { font: 700 1.1rem/1 var(--nf-font-sans); color: var(--nf-accent-ink); }
.nf-pl-hint, .nf-pl-empty { margin: 0.25rem 0 0.6rem; font: 400 0.78rem/1.4 var(--nf-font-sans);
  color: var(--nf-secondary); }
.nf-pl-col .nf-pl-cards { list-style: none; margin: 0; padding: 0; display: flex;
  flex-direction: column; gap: 0.5rem; }
.nf-pl-col .nf-pl-card { display: flex; flex-direction: column; gap: 0.2rem; margin: 0;
  padding: 0.6rem 0.7rem; background: var(--nf-bg); border: 1px solid var(--nf-border);
  border-radius: 0.6rem; font: 400 0.84rem/1.4 var(--nf-font-sans); color: var(--nf-text); }
.nf-pl-card-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0.3rem;
  align-items: center; }
.nf-pl-card-head strong { font: 600 0.84rem/1.2 var(--nf-font-mono); }
.nf-pl-meta { font-size: 0.76rem; color: var(--nf-secondary); }
.nf-li-stats.nf-pl-stats { grid-template-columns: repeat(6, minmax(0, 1fr)); }
.nf-pl-unavailable { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem;
  padding: 1rem; background: var(--nf-surface); border: 1px dashed var(--nf-border-control);
  border-radius: 0.9rem; }
.nf-pl-unavailable strong { font: 600 0.9rem/1.3 var(--nf-font-sans); color: var(--nf-warning); }
.nf-pl-unavailable p { margin: 0.25rem 0 0; font: 400 0.86rem/1.5 var(--nf-font-sans); color: var(--nf-text); }
.nf-pl-unavailable .nf-auto-footnote { grid-column: 1 / -1; }
.nf-pl-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem; }
.nf-pl-panel { padding: 1rem; background: var(--nf-surface); border: 1px solid var(--nf-border);
  border-radius: 0.9rem; }
.nf-pl-panel h4 { margin: 0 0 0.75rem; padding: 0; font: 600 0.85rem/1.3 var(--nf-font-sans); color: var(--nf-text); }
.nf-pl-bars { gap: 0; }

@media (max-width: 1024px) {
  .nf-pl-board { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .nf-li-stats.nf-pl-stats { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .nf-pl-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 640px) {
  .nf-pl-board, .nf-pl-unavailable { grid-template-columns: minmax(0, 1fr); }
  .nf-li-stats.nf-pl-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

/* ---------- Light workspace: one shared card treatment ----------
   White cards with a subtle border and restrained shadow across public tools and admin tabs.
   Nested panels inside cards keep the soft neutral (--nf-bg) without a shadow. */
.nf-audit-score, .nf-audit-report .nf-audit-block, .nf-audit-cat, .nf-auto-opp, .nf-auto-group,
.nf-li-stat, .nf-pl-col, .nf-pl-panel, .nf-pl-unavailable, .nf-panel, .nf-tool,
.st-key-nf_home_how .nf-home-steps li, [class*="st-key-nf_home_available_"], [class*="st-key-nf_tool_"],
.st-key-nf_audit_form, .st-key-nf_mkt_form, .st-key-nf_auto_form, .st-key-nf_li_detail,
.st-key-lead_capture_form, [data-testid="stForm"]:has(.st-key-nf_service) {
  box-shadow: var(--nf-shadow); }
.nf-pl-col .nf-pl-card, .nf-auto-field, .nf-cal-week, .nf-mkt-card { box-shadow: none; }
"""
SHELL_STYLESHEET = f"<style>{_SHELL_CSS}</style>"

# Static brand markup (no runtime data).
BRAND_HTML = (
    '<div class="nf-brand">'
    '<div class="nf-brand-mark" aria-hidden="true">N</div>'
    '<div><div class="nf-brand-name">NexiaFlow</div>'
    '<div class="nf-brand-tag">AI Business <br>Growth Toolkit</div></div>'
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
