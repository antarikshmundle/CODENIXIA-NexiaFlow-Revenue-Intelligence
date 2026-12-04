"""AI Marketing Strategy Generator — questionnaire options, validation and capacity rules.

Pure logic: no Streamlit, no Gemini, no database. The UI (`app/marketing_view.py`) collects the
answers, `validate_answers()` returns a `MarketingAnswers` model, and `max_channels()` turns the
stated team capacity into a hard limit on how many channels a strategy may recommend. The
strategy itself is written by Gemini (`app/marketing_report.py`) and validated against these
answers before it is shown.
"""

from __future__ import annotations

from pydantic import BaseModel, ValidationError, field_validator, model_validator

from app.growth_audit import INDUSTRIES
from app.validation import MAX_COMPANY, _clean_block, _clean_line, error_messages

# ---------------------------------------------------------------- options

CHANNELS: tuple[str, ...] = (
    "Instagram", "Facebook", "LinkedIn", "YouTube", "Google Search / SEO", "Google Ads",
    "Google Business Profile", "WhatsApp Business", "Email marketing", "Content / blog",
    "Referral programme", "Local events / partnerships", "Marketplaces",
)
NONE_YET = "None yet"
CURRENT_CHANNELS: tuple[str, ...] = (*CHANNELS, NONE_YET)
ACTIVITY: tuple[str, ...] = (
    "No regular marketing", "Occasional posts or promotions",
    "Regular activity on 1–2 channels", "Consistent multi-channel marketing",
)
CHALLENGES: tuple[str, ...] = (
    "Not enough people know about us", "Getting leads or enquiries",
    "Turning interest into sales", "Creating content consistently",
    "Knowing what works / measuring results", "Very limited budget",
)
AWARENESS: tuple[str, ...] = (
    "New — almost nobody knows us yet", "Known locally or in a small niche",
    "Well known in our market",
)
ONLINE_PRESENCE: tuple[str, ...] = (
    "Website", "Google Business Profile", "Instagram", "Facebook", "LinkedIn", "YouTube",
    "WhatsApp Business", "Marketplace listing", NONE_YET,
)
OBJECTIVE_LAUNCH = "Launch a new product or service"
OBJECTIVES: tuple[str, ...] = (
    "Build awareness", "Generate leads", "Increase sales", "Improve customer retention",
    OBJECTIVE_LAUNCH,
)
LAUNCH_TIMING: tuple[str, ...] = ("Within 2 weeks", "Within 1 month", "In 1–3 months")
DURATIONS: tuple[str, ...] = ("1 month", "3 months", "6 months", "Ongoing")
BUDGET_ORGANIC = "No paid budget (organic only)"
BUDGETS: tuple[str, ...] = (
    BUDGET_ORGANIC, "Under ₹10,000 per month", "₹10,000 – ₹25,000 per month",
    "₹25,000 – ₹1,00,000 per month", "Above ₹1,00,000 per month",
)
# Team capacity -> the maximum number of channels a strategy may recommend (hard limit).
TEAM_CAPACITY: dict[str, int] = {
    "Just me, a few hours a week": 2,
    "One person part-time": 3,
    "Small team (2–3 people)": 4,
    "Dedicated marketing team or agency": 5,
}
TEAMS: tuple[str, ...] = tuple(TEAM_CAPACITY)

SECTIONS: tuple[str, ...] = ("Business information", "Marketing situation",
                             "Objectives and constraints")
MAX_LOCATION = 120
MIN_TEXT, MAX_OFFERING, MAX_CUSTOMER = 10, 400, 300


# ---------------------------------------------------------------- validation

def _choice(value: object, options: tuple[str, ...], label: str) -> str:
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"Please choose an option for “{label}”.")
    return value


def _choices(value: object, options: tuple[str, ...], label: str, required: bool = True,
             exclusive: str = "") -> list[str]:
    items = value if isinstance(value, (list, tuple)) else []
    picked = [o for o in options if o in items]                # option order, no duplicates
    if required and not picked:
        raise ValueError(f"Please choose at least one option for “{label}”.")
    if exclusive and exclusive in picked and len(picked) > 1:
        picked = [o for o in picked if o != exclusive]         # "None yet" + others -> others
    return picked


def _text(value: object, label: str, minimum: int, maximum: int, block: bool = True) -> str:
    text = (_clean_block if block else _clean_line)(value if isinstance(value, str) else "")
    if len(text) < minimum:
        raise ValueError(f"Please describe “{label}” (at least {minimum} characters)."
                         if minimum > 1 else f"Please enter “{label}”.")
    if len(text) > maximum:
        raise ValueError(f"“{label}” must be at most {maximum} characters.")
    return text


class MarketingAnswers(BaseModel):
    """Validated questionnaire answers (choices must be one of the listed options)."""

    business_name: str
    industry: str
    location: str
    offering: str
    target_customer: str
    current_channels: list[str]
    current_activity: str
    challenge: str
    awareness: str
    online_presence: list[str]
    objective: str
    launch_timing: str = ""
    duration: str
    budget: str
    team: str
    preferred_channels: list[str] = []

    _name = field_validator("business_name", mode="before")(
        lambda v: _text(v, "Business name", 1, MAX_COMPANY, block=False))
    _industry = field_validator("industry", mode="before")(lambda v: _choice(v, INDUSTRIES, "Industry"))
    _location = field_validator("location", mode="before")(
        lambda v: _text(v, "Location / target market", 1, MAX_LOCATION, block=False))
    _offering = field_validator("offering", mode="before")(
        lambda v: _text(v, "Product or service", MIN_TEXT, MAX_OFFERING))
    _customer = field_validator("target_customer", mode="before")(
        lambda v: _text(v, "Target customer", MIN_TEXT, MAX_CUSTOMER))
    _current = field_validator("current_channels", mode="before")(
        lambda v: _choices(v, CURRENT_CHANNELS, "Current marketing channels", exclusive=NONE_YET))
    _activity = field_validator("current_activity", mode="before")(
        lambda v: _choice(v, ACTIVITY, "Current marketing activity"))
    _challenge = field_validator("challenge", mode="before")(
        lambda v: _choice(v, CHALLENGES, "Biggest marketing challenge"))
    _awareness = field_validator("awareness", mode="before")(
        lambda v: _choice(v, AWARENESS, "Brand awareness"))
    _presence = field_validator("online_presence", mode="before")(
        lambda v: _choices(v, ONLINE_PRESENCE, "Existing online presence", exclusive=NONE_YET))
    _objective = field_validator("objective", mode="before")(
        lambda v: _choice(v, OBJECTIVES, "Primary objective"))
    _timing = field_validator("launch_timing", mode="before")(
        lambda v: v if v in LAUNCH_TIMING else "")
    _duration = field_validator("duration", mode="before")(
        lambda v: _choice(v, DURATIONS, "Campaign duration"))
    _budget = field_validator("budget", mode="before")(
        lambda v: _choice(v, BUDGETS, "Monthly marketing budget"))
    _team = field_validator("team", mode="before")(lambda v: _choice(v, TEAMS, "Team / resources"))
    _preferred = field_validator("preferred_channels", mode="before")(
        lambda v: _choices(v, CHANNELS, "Preferred channels", required=False))

    @model_validator(mode="after")
    def _conditional(self) -> "MarketingAnswers":
        # Conditional question: launch timing is required only for a launch objective.
        if self.objective == OBJECTIVE_LAUNCH and not self.launch_timing:
            raise ValueError("Please choose “Launch timing” for a launch objective.")
        if self.objective != OBJECTIVE_LAUNCH:
            self.launch_timing = ""
        if len(self.preferred_channels) > max_channels(self.team):
            raise ValueError(f"Please choose at most {max_channels(self.team)} preferred channels "
                             "for your team size (or leave it empty).")
        return self


def max_channels(team: str) -> int:
    """Hard limit on recommended channels for the stated team capacity (unknown -> 2)."""
    return TEAM_CAPACITY.get(team, 2)


def validate_answers(raw: dict) -> tuple[MarketingAnswers | None, list[str]]:
    """Validate raw form values. Returns (answers, []) or (None, user-facing error messages)."""
    try:
        return MarketingAnswers(**{k: raw.get(k) for k in MarketingAnswers.model_fields}), []
    except ValidationError as exc:
        return None, error_messages(exc)
