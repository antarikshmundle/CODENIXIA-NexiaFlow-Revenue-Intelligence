"""AI Business Growth Audit — questionnaire, validation and deterministic Growth Score.

Pure logic: no Streamlit, no Gemini, no database. The UI (`app/growth_audit_view.py`) collects
answers, `validate_answers()` turns them into an `AuditAnswers` model, and `score_audit()`
computes a transparent 0–100 Growth Score. Gemini never decides the score; it only writes the
narrative report (`app/audit_report.py`) from the validated answers and this score.

Scoring: four categories (Marketing, Sales, Retention, Operations), 25 points each. Every
category has three factors whose points come from fixed tables below, so the same answers
always give the same score. Business profile and growth-goal answers give context for the
report but are not scored. Unknown or missing answers score 0 for that factor (never an error).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError, field_validator

from app.catalog import BUDGET_OPTIONS, TIMELINE_OPTIONS
from app.validation import MAX_COMPANY, _clean_block, _clean_line, error_messages

# ---------------------------------------------------------------- questionnaire options

INDUSTRIES: tuple[str, ...] = (
    "Retail & e-commerce", "Coaching & education", "Real estate", "Digital agency",
    "Professional services", "Technology / SaaS", "Healthcare & wellness",
    "Hospitality & food", "Manufacturing & trade", "Other",
)
STAGES: tuple[str, ...] = (
    "Idea / pre-launch", "Early stage (under 1 year)", "Growing (1–3 years)",
    "Established (3+ years)",
)
SIZES: tuple[str, ...] = ("Just me", "2–10 people", "11–50 people", "51–200 people", "200+ people")

CHANNELS: tuple[str, ...] = (
    "Referrals / word of mouth", "Social media", "Website / SEO", "Paid ads",
    "Email / WhatsApp marketing", "Marketplaces / listings", "Events / networking",
    "Direct outreach / cold calling",
)
LEAD_CONSISTENCY: dict[str, int] = {        # option -> points (max 10)
    "Steady flow every week": 10,
    "Good some months, slow in others": 6,
    "Rare or unpredictable": 2,
    "Not sure / we don't track it": 1,
}
ACQUISITION_CHALLENGES: dict[str, int] = {  # option -> points (max 5)
    "No major challenge": 5,
    "Don't know which channels work": 2,
    "Leads are low quality": 2,
    "Marketing is too expensive": 2,
    "Not enough leads": 1,
}
CONVERSION: dict[str, int] = {              # max 10
    "Most enquiries become customers (over half)": 10,
    "Some do (a quarter to half)": 7,
    "Few do (under a quarter)": 3,
    "We don't track this": 1,
}
SALES_PROCESS: dict[str, int] = {           # max 10
    "Documented process with planned follow-ups": 10,
    "Informal but consistent": 6,
    "Depends on who handles the enquiry": 3,
    "No real process": 0,
}
SALES_BOTTLENECKS: dict[str, int] = {       # max 5
    "No major bottleneck": 5,
    "Long decision cycles": 3,
    "Price objections": 3,
    "Slow response to enquiries": 1,
    "No follow-up after first contact": 1,
}
REPEAT_CUSTOMERS: dict[str, int] = {        # max 10
    "Most revenue comes from repeat customers": 10,
    "Some customers come back": 6,
    "Customers rarely come back": 2,
    "Not applicable (one-time service)": 5,
}
FEEDBACK: dict[str, int] = {                # max 8
    "Regularly and systematically": 8,
    "Occasionally": 4,
    "Never": 0,
}
RETENTION_PRACTICES: tuple[str, ...] = (
    "Loyalty or referral programme", "Regular check-ins / follow-ups",
    "Email or WhatsApp updates", "After-sales support", "None yet",
)
MANUAL_WORK: dict[str, int] = {             # max 10
    "Very little — most routine work is automated": 10,
    "Some repetitive tasks": 7,
    "A lot of repetitive manual work": 3,
    "Almost everything is manual": 1,
}
TOOLS: tuple[str, ...] = (
    "Spreadsheets", "CRM", "Accounting / invoicing software", "Project or task management tool",
    "WhatsApp / messaging for business", "Email marketing tool", "None",
)
INEFFICIENCIES: dict[str, int] = {          # max 5
    "No major inefficiency": 5,
    "Reporting": 3,
    "Scheduling and coordination": 2,
    "Customer communication": 2,
    "Invoicing and payments": 2,
    "Data entry and duplicate work": 1,
}
OBJECTIVES: tuple[str, ...] = (
    "Get more customers", "Convert more enquiries into sales", "Keep customers coming back",
    "Save time through automation", "Scale operations",
)
URGENCY: tuple[str, ...] = TIMELINE_OPTIONS                # reused: maps to the lead timeline
BUDGET_PREFER_NOT = "Prefer not to say"
BUDGETS: tuple[str, ...] = (*BUDGET_OPTIONS, BUDGET_PREFER_NOT)   # reused: maps to lead budget

MIN_CHALLENGE, MAX_CHALLENGE = 10, 500

# Display order of the questionnaire sections (also used for the progress guide).
SECTIONS: tuple[str, ...] = ("Business profile", "Customer acquisition", "Sales",
                             "Customer retention", "Operations", "Growth goals")


# ---------------------------------------------------------------- validation

def _choice(value: object, options: tuple[str, ...] | dict[str, int], label: str) -> str:
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"Please choose an option for “{label}”.")
    return value


def _choices(value: object, options: tuple[str, ...], label: str, exclusive: str = "") -> list[str]:
    items = value if isinstance(value, (list, tuple)) else []
    picked = [o for o in options if o in items]                 # option order, no duplicates
    if not picked:
        raise ValueError(f"Please choose at least one option for “{label}”.")
    if exclusive and exclusive in picked and len(picked) > 1:
        picked = [o for o in picked if o != exclusive]          # "None" + others -> others
    return picked


class AuditAnswers(BaseModel):
    """Validated questionnaire answers (every choice must be one of the listed options)."""

    business_name: str
    industry: str
    stage: str
    size: str
    channels: list[str]
    lead_consistency: str
    acquisition_challenge: str
    conversion: str
    sales_process: str
    sales_bottleneck: str
    repeat_customers: str
    feedback: str
    retention_practices: list[str]
    manual_work: str
    tools: list[str]
    inefficiency: str
    objective: str
    biggest_challenge: str
    urgency: str
    budget: str

    @field_validator("business_name", mode="before")
    @classmethod
    def _name(cls, v: object) -> str:
        v = _clean_line(v if isinstance(v, str) else "")
        if not v:
            raise ValueError("Please enter your business name.")
        if len(v) > MAX_COMPANY:
            raise ValueError(f"Business name must be at most {MAX_COMPANY} characters.")
        return v

    @field_validator("biggest_challenge", mode="before")
    @classmethod
    def _challenge(cls, v: object) -> str:
        v = _clean_block(v if isinstance(v, str) else "")
        if len(v) < MIN_CHALLENGE:
            raise ValueError(f"Please describe your biggest current challenge "
                             f"(at least {MIN_CHALLENGE} characters).")
        if len(v) > MAX_CHALLENGE:
            raise ValueError(f"Biggest challenge must be at most {MAX_CHALLENGE} characters.")
        return v

    _industry = field_validator("industry", mode="before")(
        lambda v: _choice(v, INDUSTRIES, "Industry"))
    _stage = field_validator("stage", mode="before")(lambda v: _choice(v, STAGES, "Business stage"))
    _size = field_validator("size", mode="before")(lambda v: _choice(v, SIZES, "Business size"))
    _channels = field_validator("channels", mode="before")(
        lambda v: _choices(v, CHANNELS, "Main marketing channels"))
    _consistency = field_validator("lead_consistency", mode="before")(
        lambda v: _choice(v, LEAD_CONSISTENCY, "How consistently new leads come in"))
    _acq = field_validator("acquisition_challenge", mode="before")(
        lambda v: _choice(v, ACQUISITION_CHALLENGES, "Biggest customer acquisition challenge"))
    _conversion = field_validator("conversion", mode="before")(
        lambda v: _choice(v, CONVERSION, "Enquiries that become customers"))
    _process = field_validator("sales_process", mode="before")(
        lambda v: _choice(v, SALES_PROCESS, "Sales process"))
    _bottleneck = field_validator("sales_bottleneck", mode="before")(
        lambda v: _choice(v, SALES_BOTTLENECKS, "Main sales bottleneck"))
    _repeat = field_validator("repeat_customers", mode="before")(
        lambda v: _choice(v, REPEAT_CUSTOMERS, "Repeat customers"))
    _feedback = field_validator("feedback", mode="before")(
        lambda v: _choice(v, FEEDBACK, "Customer feedback collection"))
    _retention = field_validator("retention_practices", mode="before")(
        lambda v: _choices(v, RETENTION_PRACTICES, "Retention practices", exclusive="None yet"))
    _manual = field_validator("manual_work", mode="before")(
        lambda v: _choice(v, MANUAL_WORK, "Manual or repetitive work"))
    _tools = field_validator("tools", mode="before")(
        lambda v: _choices(v, TOOLS, "Tools you use today", exclusive="None"))
    _inefficiency = field_validator("inefficiency", mode="before")(
        lambda v: _choice(v, INEFFICIENCIES, "Main operational inefficiency"))
    _objective = field_validator("objective", mode="before")(
        lambda v: _choice(v, OBJECTIVES, "Primary business objective"))
    _urgency = field_validator("urgency", mode="before")(
        lambda v: _choice(v, URGENCY, "How soon you want to act"))
    _budget = field_validator("budget", mode="before")(
        lambda v: _choice(v, BUDGETS, "Investment range"))


def validate_answers(raw: dict) -> tuple[AuditAnswers | None, list[str]]:
    """Validate raw form values. Returns (answers, []) or (None, user-facing error messages)."""
    try:
        return AuditAnswers(**{k: raw.get(k) for k in AuditAnswers.model_fields}), []
    except ValidationError as exc:
        return None, error_messages(exc)


# ---------------------------------------------------------------- scoring

@dataclass(frozen=True)
class Factor:
    label: str
    points: int
    max_points: int
    answer: str


@dataclass(frozen=True)
class CategoryScore:
    name: str
    points: int
    max_points: int
    factors: tuple[Factor, ...]

    @property
    def percent(self) -> int:
        return round(100 * self.points / self.max_points) if self.max_points else 0


@dataclass(frozen=True)
class AuditScore:
    total: int                                     # 0–100
    band: str
    meaning: str
    categories: tuple[CategoryScore, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict:
        return {"total": self.total, "band": self.band,
                "categories": {c.name: {"points": c.points, "max": c.max_points,
                                        "factors": [{"factor": f.label, "answer": f.answer,
                                                     "points": f.points, "max": f.max_points}
                                                    for f in c.factors]}
                               for c in self.categories}}


BANDS: tuple[tuple[int, str, str], ...] = (       # (minimum score, band, meaning)
    (80, "Optimised", "Strong, repeatable practices across most areas. Focus on fine-tuning "
                      "and scaling what already works."),
    (60, "Established", "Solid foundations with a few clear gaps. Fixing the weakest category "
                        "is likely to have the biggest effect."),
    (40, "Developing", "Some good habits, but several areas depend on ad-hoc effort. A few "
                       "structured improvements can make growth more predictable."),
    (0, "Foundational", "Most growth activities are not yet systematic. Start with the basics "
                        "in your lowest-scoring categories."),
)
SCORE_EXPLANATION = (
    "The Growth Score (0–100) measures how systematic your marketing, sales, retention and "
    "operations practices are, based only on your answers. Each category is worth 25 points. "
    "It is not a measure of revenue, profit or business value."
)


def _lookup(table: dict[str, int], value: object) -> int:
    return table.get(value, 0) if isinstance(value, str) else 0


def _list(value: object) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, (list, tuple)) else []


def _channels_points(value: object) -> int:                    # max 10
    n = len({c for c in _list(value) if c in CHANNELS})
    return {0: 0, 1: 4, 2: 7}.get(n, 10)


def _retention_points(value: object) -> int:                   # max 7
    n = len({p for p in _list(value) if p in RETENTION_PRACTICES and p != "None yet"})
    return {0: 0, 1: 3, 2: 5}.get(n, 7)


def _tools_points(value: object) -> int:                       # max 10
    tools = {t for t in _list(value) if t in TOOLS and t != "None"}
    points = 0
    if "CRM" in tools:
        points += 4
    if tools & {"Accounting / invoicing software", "Project or task management tool"}:
        points += 3
    if tools & {"Email marketing tool", "WhatsApp / messaging for business"}:
        points += 2
    if "Spreadsheets" in tools:
        points += 1
    return min(points, 10)


def _text(value: object, items: bool = False) -> str:
    if items:
        return ", ".join(_list(value)) or "Not answered"
    return value if isinstance(value, str) and value else "Not answered"


def score_audit(answers: AuditAnswers | dict) -> AuditScore:
    """Deterministic 0–100 Growth Score. Accepts validated answers or a raw dict (unknown or
    missing values score 0 for that factor; this function never raises on bad input)."""
    a = answers.model_dump() if isinstance(answers, AuditAnswers) else dict(answers or {})
    g = a.get

    def cat(name: str, *factors: Factor) -> CategoryScore:
        return CategoryScore(name, sum(f.points for f in factors),
                             sum(f.max_points for f in factors), factors)

    categories = (
        cat("Marketing",
            Factor("Marketing channels in use", _channels_points(g("channels")), 10,
                   _text(g("channels"), items=True)),
            Factor("Lead flow consistency", _lookup(LEAD_CONSISTENCY, g("lead_consistency")), 10,
                   _text(g("lead_consistency"))),
            Factor("Acquisition challenge", _lookup(ACQUISITION_CHALLENGES, g("acquisition_challenge")),
                   5, _text(g("acquisition_challenge")))),
        cat("Sales",
            Factor("Enquiry-to-customer conversion", _lookup(CONVERSION, g("conversion")), 10,
                   _text(g("conversion"))),
            Factor("Sales process", _lookup(SALES_PROCESS, g("sales_process")), 10,
                   _text(g("sales_process"))),
            Factor("Sales bottleneck", _lookup(SALES_BOTTLENECKS, g("sales_bottleneck")), 5,
                   _text(g("sales_bottleneck")))),
        cat("Retention",
            Factor("Repeat customers", _lookup(REPEAT_CUSTOMERS, g("repeat_customers")), 10,
                   _text(g("repeat_customers"))),
            Factor("Feedback collection", _lookup(FEEDBACK, g("feedback")), 8, _text(g("feedback"))),
            Factor("Retention practices", _retention_points(g("retention_practices")), 7,
                   _text(g("retention_practices"), items=True))),
        cat("Operations",
            Factor("Manual or repetitive work", _lookup(MANUAL_WORK, g("manual_work")), 10,
                   _text(g("manual_work"))),
            Factor("Tools in use", _tools_points(g("tools")), 10, _text(g("tools"), items=True)),
            Factor("Main inefficiency", _lookup(INEFFICIENCIES, g("inefficiency")), 5,
                   _text(g("inefficiency")))),
    )
    total = max(0, min(100, sum(c.points for c in categories)))
    band, meaning = next((b, m) for minimum, b, m in BANDS if total >= minimum)
    return AuditScore(total=total, band=band, meaning=meaning, categories=categories)
