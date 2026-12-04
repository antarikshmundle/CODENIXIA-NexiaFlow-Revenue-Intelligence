"""AI Automation Opportunity Finder — questionnaire, validation and deterministic assessment.

Pure logic: no Streamlit, no Gemini, no database. `validate_answers()` returns an
`AutomationAnswers` model and `assess()` computes, with fixed rules, a 0–100 Automation
Opportunity Score, a per-process priority (High / Medium / Low) and which processes require human
review. Gemini (`app/automation_report.py`) only writes the narrative design; it must use these
priorities and human-review flags, never its own.

Nothing here (or anywhere in NexiaFlow) connects to or runs external automations: this tool
identifies and designs opportunities only. Time figures are the hours the user reported, not
savings estimates.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError, field_validator, model_validator

from app.growth_audit import BUDGETS, INDUSTRIES, SIZES
from app.catalog import TIMELINE_OPTIONS
from app.validation import MAX_COMPANY, _clean_block, _clean_line, error_messages

# ---------------------------------------------------------------- options

FUNCTIONS: tuple[str, ...] = (
    "Sales", "Customer support", "Operations / service delivery", "Finance & billing",
    "Marketing", "HR & admin", "Inventory & purchasing",
)
TOOLS: tuple[str, ...] = (
    "Spreadsheets", "CRM", "Accounting / invoicing software", "WhatsApp / messaging",
    "Email", "Booking / calendar tool", "E-commerce platform", "Project or task tool",
    "Paper / notebooks", "None",
)
PAPER_TOOLS = frozenset({"Paper / notebooks", "None"})

# process -> customer-facing?, involves money?
PROCESSES: dict[str, tuple[bool, bool]] = {
    "Lead collection and follow-up": (True, False),
    "Customer support and FAQs": (True, False),
    "Appointment or booking management": (True, False),
    "Invoicing and payment reminders": (True, True),
    "Inventory and order management": (False, True),
    "Data entry and reporting": (False, False),
    "Social media and marketing operations": (True, False),
    "Employee onboarding and internal communication": (False, False),
}
PROCESS_NAMES: tuple[str, ...] = tuple(PROCESSES)
MAX_PROCESSES = 5

FREQUENCY: dict[str, int] = {"Many times a day": 25, "Daily": 20, "Weekly": 12, "Monthly or less": 5}
HOURS: dict[str, int] = {"Under 1 hour a week": 3, "1–3 hours a week": 8, "3–8 hours a week": 14,
                         "8–20 hours a week": 20, "More than 20 hours a week": 25}
VOLUME: dict[str, int] = {"Under 20 a month": 3, "20–100 a month": 7, "100–500 a month": 11,
                          "More than 500 a month": 15}
PEOPLE: dict[str, int] = {"1 person": 6, "2–3 people": 4, "4 or more people": 2}
CONSISTENCY: dict[str, int] = {"Same steps every time": 20, "Mostly the same steps": 13,
                               "Varies a lot each time": 4}
ERRORS: dict[str, int] = {"Often — mistakes or delays are common": 15,
                          "Sometimes": 9, "Rarely": 3}
DATA_DIGITAL: dict[str, int] = {"Mostly digital (apps, spreadsheets, email)": 8,
                                "A mix of digital and paper": 4,
                                "Mostly paper or in people's heads": 1}
INTEGRATIONS: dict[str, int] = {"Yes — our tools connect to other tools or have APIs": 4,
                                "Not sure": 2, "No / we hardly use software": 0}
APPROVAL_CUSTOMER = "Owner must approve anything customer-facing"
APPROVAL_MONEY = "Approval only for money, legal or sensitive matters"
APPROVAL_MINIMAL = "Minimal approval needed"
APPROVAL: dict[str, int] = {APPROVAL_CUSTOMER: 5, APPROVAL_MONEY: 7, APPROVAL_MINIMAL: 9}

SECTIONS: tuple[str, ...] = ("Business and team", "Repetitive workflows",
                             "Workload and pain points", "Automation readiness")
DETAIL_FIELDS: tuple[str, ...] = ("frequency", "hours", "volume", "people", "consistency", "errors")
DETAIL_OPTIONS: dict[str, dict[str, int]] = {
    "frequency": FREQUENCY, "hours": HOURS, "volume": VOLUME, "people": PEOPLE,
    "consistency": CONSISTENCY, "errors": ERRORS}
DETAIL_LABELS: dict[str, str] = {
    "frequency": "How often", "hours": "Time spent", "volume": "Monthly volume",
    "people": "People involved", "consistency": "Are the steps the same each time?",
    "errors": "Errors or delays"}
MIN_WORKFLOW, MAX_WORKFLOW = 20, 800
MIN_BOTTLENECK, MAX_BOTTLENECK = 10, 500
MAX_NOTE = 300


# ---------------------------------------------------------------- validation

def _choice(value: object, options, label: str) -> str:
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"Please choose an option for “{label}”.")
    return value


def _choices(value: object, options, label: str, required: bool = True, exclusive=()) -> list[str]:
    items = value if isinstance(value, (list, tuple)) else []
    picked = [o for o in options if o in items]
    if required and not picked:
        raise ValueError(f"Please choose at least one option for “{label}”.")
    if exclusive and len(picked) > 1:
        picked = [o for o in picked if o not in exclusive] or picked
    return picked


def _text(value: object, label: str, minimum: int, maximum: int, block: bool = True) -> str:
    text = (_clean_block if block else _clean_line)(value if isinstance(value, str) else "")
    if len(text) < minimum:
        raise ValueError(f"Please describe “{label}” (at least {minimum} characters)."
                         if minimum > 1 else f"Please enter “{label}”.")
    if len(text) > maximum:
        raise ValueError(f"“{label}” must be at most {maximum} characters.")
    return text


class ProcessDetails(BaseModel):
    frequency: str
    hours: str
    volume: str
    people: str
    consistency: str
    errors: str


class AutomationAnswers(BaseModel):
    """Validated questionnaire answers."""

    business_name: str
    industry: str
    team_size: str
    functions: list[str]
    tools: list[str]
    processes: list[str]
    details: dict[str, ProcessDetails]
    workflow: str
    bottleneck: str
    data_digital: str
    integrations: str
    budget: str
    timeline: str
    approval: str
    never_automate: list[str] = []
    review_note: str = ""

    _name = field_validator("business_name", mode="before")(
        lambda v: _text(v, "Business name", 1, MAX_COMPANY, block=False))
    _industry = field_validator("industry", mode="before")(lambda v: _choice(v, INDUSTRIES, "Industry"))
    _size = field_validator("team_size", mode="before")(lambda v: _choice(v, SIZES, "Team size"))
    _functions = field_validator("functions", mode="before")(
        lambda v: _choices(v, FUNCTIONS, "Main business functions"))
    _tools = field_validator("tools", mode="before")(
        lambda v: _choices(v, TOOLS, "Tools you use today", exclusive=("None",)))
    _workflow = field_validator("workflow", mode="before")(
        lambda v: _text(v, "How your main repetitive process works today", MIN_WORKFLOW, MAX_WORKFLOW))
    _bottleneck = field_validator("bottleneck", mode="before")(
        lambda v: _text(v, "Biggest operational bottleneck", MIN_BOTTLENECK, MAX_BOTTLENECK))
    _digital = field_validator("data_digital", mode="before")(
        lambda v: _choice(v, DATA_DIGITAL, "Where your data lives"))
    _integrations = field_validator("integrations", mode="before")(
        lambda v: _choice(v, INTEGRATIONS, "Integrations / APIs"))
    _budget = field_validator("budget", mode="before")(lambda v: _choice(v, BUDGETS, "Budget range"))
    _timeline = field_validator("timeline", mode="before")(
        lambda v: _choice(v, TIMELINE_OPTIONS, "Implementation timeline"))
    _approval = field_validator("approval", mode="before")(
        lambda v: _choice(v, APPROVAL, "Human approval requirements"))
    _note = field_validator("review_note", mode="before")(
        lambda v: _text(v, "Anything else that needs human review", 0, MAX_NOTE))

    @field_validator("processes", mode="before")
    @classmethod
    def _processes(cls, v: object) -> list[str]:
        picked = _choices(v, PROCESS_NAMES, "Repetitive processes")
        if len(picked) > MAX_PROCESSES:
            raise ValueError(f"Please choose at most {MAX_PROCESSES} processes — your most "
                             "time-consuming ones.")
        return picked

    @field_validator("details", mode="before")
    @classmethod
    def _details(cls, v: object) -> dict:
        details = v if isinstance(v, dict) else {}
        out = {}
        for process, values in details.items():
            values = values if isinstance(values, dict) else {}
            for f in DETAIL_FIELDS:
                _choice(values.get(f), DETAIL_OPTIONS[f], f"{process}: {DETAIL_LABELS[f]}")
            out[process] = {f: values[f] for f in DETAIL_FIELDS}
        return out

    @model_validator(mode="after")
    def _consistency(self) -> "AutomationAnswers":
        missing = [p for p in self.processes if p not in self.details]
        if missing:
            raise ValueError(f"Please answer the workload questions for “{missing[0]}”.")
        self.details = {p: self.details[p] for p in self.processes}
        self.never_automate = [p for p in self.processes if p in (self.never_automate or [])]
        return self


def validate_answers(raw: dict) -> tuple[AutomationAnswers | None, list[str]]:
    """Validate raw form values. Returns (answers, []) or (None, user-facing error messages)."""
    try:
        return AutomationAnswers(**{k: raw.get(k) for k in AutomationAnswers.model_fields}), []
    except ValidationError as exc:
        return None, error_messages(exc)


# ---------------------------------------------------------------- deterministic assessment

PRIORITY_HIGH, PRIORITY_MEDIUM = 65, 40


@dataclass(frozen=True)
class ProcessAssessment:
    process: str
    score: int                       # 0–100 opportunity score for this process
    priority: str                    # High / Medium / Low
    human_review: bool
    review_reason: str
    reported_hours: str              # what the user reported (not a savings estimate)
    factors: tuple[tuple[str, int, int, str], ...]   # (factor, points, max, answer)


@dataclass(frozen=True)
class CategoryScore:
    name: str
    points: int
    max_points: int
    explanation: str

    @property
    def percent(self) -> int:
        return round(100 * self.points / self.max_points) if self.max_points else 0


@dataclass(frozen=True)
class Assessment:
    total: int
    band: str
    meaning: str
    categories: tuple[CategoryScore, ...]
    processes: tuple[ProcessAssessment, ...] = field(default_factory=tuple)

    def by_priority(self, priority: str) -> list[ProcessAssessment]:
        return [p for p in self.processes if p.priority == priority]

    def as_dict(self) -> dict:
        return {"total": self.total, "band": self.band,
                "categories": {c.name: f"{c.points}/{c.max_points}" for c in self.categories},
                "processes": [{"process": p.process, "score": p.score, "priority": p.priority,
                               "human_review_required": p.human_review,
                               "human_review_reason": p.review_reason,
                               "reported_time": p.reported_hours} for p in self.processes]}


BANDS: tuple[tuple[int, str, str], ...] = (
    (75, "Strong opportunity", "Several frequent, consistent processes and digital data: good "
                               "candidates to automate first, with the reviews you require."),
    (55, "Good opportunity", "Clear candidates exist. Standardising steps or moving data into "
                             "digital tools will make automation easier."),
    (35, "Some opportunity", "A few processes could be assisted by automation, but start by "
                             "documenting steps and digitising data."),
    (0, "Early stage", "Most processes are infrequent, variable or paper-based. Focus on "
                       "standardising and digitising before automating."),
)
SCORE_EXPLANATION = (
    "The Automation Opportunity Score (0–100) is calculated from your answers with fixed rules: "
    "how often processes repeat and their volume, the time you reported, how standard the steps "
    "are, how often errors or delays happen, how digital your data and tools are, and how much "
    "implementation complexity your team size and approval rules add. It is not a savings "
    "estimate or a guarantee."
)


def _pts(table: dict[str, int], value: object) -> int:
    return table.get(value, 0) if isinstance(value, str) else 0


def _review(process: str, approval: object, never: list) -> tuple[bool, str]:
    customer, money = PROCESSES.get(process, (False, False))
    if process in never:
        return True, "You marked this process as never automated without human review."
    if approval == APPROVAL_CUSTOMER and customer:
        return True, "Customer-facing: your policy requires owner approval."
    if approval == APPROVAL_MONEY and money:
        return True, "Involves money: your policy requires approval."
    return False, ""


def _process(process: str, d: dict, approval: object, never: list) -> ProcessAssessment:
    rows = (("Repetition", _pts(FREQUENCY, d.get("frequency")), 25, d.get("frequency")),
            ("Time spent", _pts(HOURS, d.get("hours")), 25, d.get("hours")),
            ("Standard steps", _pts(CONSISTENCY, d.get("consistency")), 20, d.get("consistency")),
            ("Errors / delays", _pts(ERRORS, d.get("errors")), 15, d.get("errors")),
            ("Volume", _pts(VOLUME, d.get("volume")), 15, d.get("volume")))
    score = sum(r[1] for r in rows)
    priority = "High" if score >= PRIORITY_HIGH else "Medium" if score >= PRIORITY_MEDIUM else "Low"
    review, reason = _review(process, approval, never)
    return ProcessAssessment(process, score, priority, review, reason,
                             d.get("hours") if isinstance(d.get("hours"), str) else "Not answered",
                             tuple((n, p, m, a if isinstance(a, str) else "Not answered")
                                   for n, p, m, a in rows))


def assess(answers: AutomationAnswers | dict) -> Assessment:
    """Deterministic assessment. Accepts validated answers or a raw dict; never raises."""
    a = answers.model_dump() if isinstance(answers, AutomationAnswers) else dict(answers or {})
    processes = [p for p in (a.get("processes") or []) if p in PROCESSES][:MAX_PROCESSES]
    details = a.get("details") if isinstance(a.get("details"), dict) else {}
    never = a.get("never_automate") if isinstance(a.get("never_automate"), list) else []
    assessed = tuple(sorted((_process(p, details.get(p) if isinstance(details.get(p), dict) else {},
                                      a.get("approval"), never) for p in processes),
                            key=lambda x: (-x.score, PROCESS_NAMES.index(x.process))))

    def avg(field_: str, table: dict[str, int], scale: float) -> int:
        if not processes:
            return 0
        values = [_pts(table, (details.get(p) or {}).get(field_) if isinstance(details.get(p), dict)
                       else None) for p in processes]
        return round(sum(values) / len(values) * scale)

    tools = [t for t in (a.get("tools") or []) if t in TOOLS] if isinstance(a.get("tools"), list) else []
    tool_pts = 3 if any(t not in PAPER_TOOLS for t in tools) else 0
    people_pts = avg("people", PEOPLE, 1)
    categories = (
        CategoryScore("Repetition & volume", min(20, avg("frequency", FREQUENCY, 0.5) + avg("volume", VOLUME, 0.5)), 20,
                      "How often your selected processes run and how many items they handle."),
        CategoryScore("Time consumption", avg("hours", HOURS, 0.8), 20,
                      "The weekly time you reported for these processes."),
        CategoryScore("Process standardisation", avg("consistency", CONSISTENCY, 0.75), 15,
                      "Consistent steps are easier and safer to automate."),
        CategoryScore("Error & delay impact", avg("errors", ERRORS, 1), 15,
                      "Frequent mistakes or delays make automation more valuable."),
        CategoryScore("Digital readiness", min(15, _pts(DATA_DIGITAL, a.get("data_digital"))
                                               + _pts(INTEGRATIONS, a.get("integrations")) + tool_pts), 15,
                      "Digital data, software tools and integrations make automation possible."),
        CategoryScore("Complexity & oversight", min(15, people_pts + _pts(APPROVAL, a.get("approval"))), 15,
                      "Fewer hand-offs are simpler to automate; approval steps add design work "
                      "but are always kept."),
    )
    total = max(0, min(100, sum(c.points for c in categories)))
    band, meaning = next((b, m) for minimum, b, m in BANDS if total >= minimum)
    return Assessment(total, band, meaning, categories, assessed)
