"""Phase 3B: business hours, recovery rules R1–R8, suppression, fingerprints, ordering, and the
read-only `get_recovery_inputs()` query. Engine tests are pure (no DB, fixed `now`)."""

from __future__ import annotations

import dataclasses
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import database as db
from app import recovery_engine as eng
from app.business_hours import IST, business_hours_between, parse_timestamp

UTC = timezone.utc


def ist(day: int, hour: int, minute: int = 0, month: int = 1) -> datetime:
    """2026-01-05 is a Monday; 2026-01-09 Friday; 2026-01-10/11 weekend; 2026-01-12 Monday."""
    return datetime(2026, month, day, hour, minute, tzinfo=IST)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")  # how the app stores times


def lead(lead_id: int = 1, *, status: str = "New", tier: str = "Warm", created: str | None = None,
         followup: str = "Not Generated", **extra) -> dict:
    base = {"id": lead_id, "reference_code": f"NXF-TEST{lead_id:04d}", "status": status,
            "lead_score": tier, "created_at": created if created is not None else iso(ist(5, 9)),
            "has_company": True, "has_budget": True, "has_timeline": True, "brief_word_count": 25,
            "has_proposal": False, "followup_status": followup, "has_message_id": False,
            "followup_sending_at": ""}
    return {**base, **extra}


def run(leads, events=None, handoffs=None, now=None, smtp=True):
    return eng.evaluate_recovery(leads, events or {}, handoffs or [], now or ist(5, 9), smtp)


def rules_for(alerts, entity_id=1):
    return [a.rule for a in alerts if a.entity_id == entity_id]


# --------------------------------------------------------------------------------------------
# Business hours
# --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("start, end, hours", [
    (ist(5, 9), ist(5, 18), 9.0),                  # Monday 09:00 → 18:00
    (ist(5, 8), ist(5, 9), 0.0),                   # before opening
    (ist(5, 18), ist(5, 23), 0.0),                 # Monday 18:00 onwards
    (ist(10, 10), ist(11, 17), 0.0),               # weekend only
    (ist(9, 17), ist(12, 10), 2.0),                # Friday 17:00 → Monday 10:00
    (ist(5, 9), ist(7, 18), 27.0),                 # three full working days
    (ist(5, 9), ist(7, 15), 24.0),                 # exactly 24
    (ist(5, 12, 30), ist(5, 13, 15), 0.75),        # partial hour
    (ist(5, 9), ist(12, 9), 45.0),                 # a whole week (weekend excluded)
])
def test_business_hours_between(start, end, hours) -> None:
    assert business_hours_between(start, end) == pytest.approx(hours)


def test_business_hours_ist_conversion_and_ordering() -> None:
    start_utc = datetime(2026, 1, 5, 3, 30, tzinfo=UTC)   # = Monday 09:00 IST
    assert business_hours_between(start_utc, datetime(2026, 1, 5, 12, 30, tzinfo=UTC)) == 9.0
    assert business_hours_between(ist(5, 12), ist(5, 10)) == 0.0     # end before start
    assert business_hours_between(ist(5, 12), ist(5, 12)) == 0.0     # equal


def test_business_hours_rejects_naive_and_non_datetimes() -> None:
    with pytest.raises(ValueError):
        business_hours_between(datetime(2026, 1, 5, 9), ist(5, 18))
    with pytest.raises(ValueError):
        business_hours_between(ist(5, 9), datetime(2026, 1, 5, 18))
    with pytest.raises(TypeError):
        business_hours_between("2026-01-05T09:00:00+05:30", ist(5, 18))  # type: ignore[arg-type]


@pytest.mark.parametrize("value, ok", [
    ("2026-01-05T03:30:00+00:00", True), ("2026-01-05T09:00:00+05:30", True),
    ("2026-01-05T09:00:00", False), ("garbage", False), ("", False), (None, False), (5, False),
])
def test_parse_timestamp_never_guesses_a_timezone(value, ok) -> None:
    assert (parse_timestamp(value) is not None) is ok


# --------------------------------------------------------------------------------------------
# R1 — first response overdue
# --------------------------------------------------------------------------------------------

def test_r1_boundary_and_priority() -> None:
    assert "R1" not in rules_for(run([lead()], now=ist(7, 15)))              # exactly 24
    alert = next(a for a in run([lead()], now=ist(7, 15, 1)) if a.rule == "R1")
    assert alert.priority == "High" and alert.age_label.startswith("24.0")
    hot = next(a for a in run([lead(tier="Hot")], now=ist(7, 15, 1)) if a.rule == "R1")
    assert hot.priority == "Critical"


def test_r1_wording_never_claims_no_contact() -> None:
    alert = next(a for a in run([lead()], now=ist(9, 12)) if a.rule == "R1")
    text = " ".join(alert.evidence + alert.uncertainties)
    assert eng.NO_OUTBOUND in alert.evidence
    assert "has not been contacted" not in text and "outside NexiaFlow" in text


def test_r1_only_successful_followup_email_suppresses_it() -> None:
    ev = {1: {"status_changed_at": iso(ist(5, 10)), "last_meaningful_at": iso(ist(5, 10))}}
    assert "R1" in rules_for(run([lead()], ev, now=ist(9, 12)))           # status change ≠ contact
    ev = {1: {"followup_email_success_at": iso(ist(6, 10))}}
    assert "R1" not in rules_for(run([lead()], ev, now=ist(9, 12)))


@pytest.mark.parametrize("created", ["", "garbage", "2026-01-05T09:00:00"])
def test_r1_skips_missing_invalid_or_naive_creation_time(created) -> None:
    assert "R1" not in rules_for(run([lead(created=created)], now=ist(20, 12)))


def test_r1_only_for_new_leads() -> None:
    assert "R1" not in rules_for(run([lead(status="Contacted")], now=ist(20, 12)))


def test_r1_mentions_smtp_when_unavailable() -> None:
    alert = next(a for a in run([lead()], now=ist(9, 12), smtp=False) if a.rule == "R1")
    assert eng.SMTP_UNAVAILABLE in alert.next_action


# --------------------------------------------------------------------------------------------
# R2 — failed or unverified follow-up
# --------------------------------------------------------------------------------------------

def test_r2_wording_differs_per_condition() -> None:
    now = ist(5, 12)
    failed = run([lead(followup="Send Failed", created=iso(now))], now=now)[0]
    review = run([lead(followup="Needs Review", created=iso(now))], now=now)[0]
    stale = run([lead(followup="Sending", created=iso(now),
                      followup_sending_at=iso(now - timedelta(minutes=6)))], now=now)[0]
    assert [a.rule for a in (failed, review, stale)] == ["R2"] * 3
    assert all(a.priority == "Critical" for a in (failed, review, stale))
    assert failed.evidence[0] == eng.R2_TEXT["Send Failed"]
    assert review.evidence[0] == eng.R2_TEXT["Needs Review"]
    assert stale.evidence[0] == eng.R2_TEXT["Sending"]
    assert "nothing is ever resent automatically" in failed.next_action
    assert "does not resend anything" in stale.next_action
    for alert in (failed, review, stale):
        text = " ".join(alert.evidence).lower()
        assert "was delivered" not in text and "received" not in text
        action = alert.next_action.lower()
        assert "will be resent" not in action and "resend automatically" not in action


def test_r2_non_stale_sending_is_not_an_alert() -> None:
    now = ist(5, 12)
    fresh = lead(followup="Sending", created=iso(now), followup_sending_at=iso(now - timedelta(minutes=4)))
    exact = lead(followup="Sending", created=iso(now), followup_sending_at=iso(now - timedelta(minutes=5)))
    assert "R2" not in rules_for(run([fresh], now=now)) and "R2" not in rules_for(run([exact], now=now))


@pytest.mark.parametrize("sending_at, alert_expected, note", [
    ("", True, "not recorded"), ("garbage", True, "unreadable"),
    ("2026-01-05T09:00:00", False, None),   # naive: cannot compare without guessing → not stale
])
def test_r2_unusual_sending_timestamps_do_not_crash(sending_at, alert_expected, note) -> None:
    now = ist(5, 12)
    alerts = run([lead(followup="Sending", created=iso(now), followup_sending_at=sending_at)], now=now)
    r2 = [a for a in alerts if a.rule == "R2"]
    assert bool(r2) is alert_expected
    if note:
        assert any(note in u for u in r2[0].uncertainties) and r2[0].age_label is None


def test_r2_stale_definition_matches_database() -> None:
    assert eng.STALE_SEND_AFTER == db.FOLLOWUP_SEND_STALE_AFTER


# --------------------------------------------------------------------------------------------
# R3 — approved but not sent
# --------------------------------------------------------------------------------------------

def _approved(**events):
    return [lead(followup="Approved", created=iso(ist(5, 9)))], {1: events}


def test_r3_boundary_with_current_cycle_approval() -> None:
    leads, ev = _approved(followup_drafted_at=iso(ist(5, 8)), followup_approved_at=iso(ist(5, 9)))
    assert "R3" not in rules_for(run(leads, ev, now=ist(5, 13)))           # exactly 4
    alert = next(a for a in run(leads, ev, now=ist(5, 13, 1)) if a.rule == "R3")
    assert alert.priority == "High" and alert.timestamp == iso(ist(5, 9))


@pytest.mark.parametrize("events", [
    {},                                                                     # no approval record
    {"followup_approved_at": iso(ist(5, 9)), "followup_edited_at": iso(ist(5, 10))},  # old cycle
    {"followup_approved_at": "garbage"},
    {"followup_approved_at": iso(ist(5, 9)), "followup_drafted_at": "garbage"},
])
def test_r3_unknown_approval_time_is_medium(events) -> None:
    leads, ev = _approved(**events)
    alert = next(a for a in run(leads, ev, now=ist(5, 9, 30)) if a.rule == "R3")
    assert alert.priority == "Medium" and alert.age_label is None and alert.overdue_ratio is None
    assert any("Approval time unknown" in u for u in alert.uncertainties)


def test_r3_smtp_unavailable_does_not_suggest_sending_now() -> None:
    leads, ev = _approved(followup_approved_at=iso(ist(5, 9)))
    alert = next(a for a in run(leads, ev, now=ist(8, 12), smtp=False) if a.rule == "R3")
    assert eng.SMTP_UNAVAILABLE in alert.next_action
    assert "press 'Send approved email'" not in alert.next_action


# --------------------------------------------------------------------------------------------
# R4 — unresolved handoff
# --------------------------------------------------------------------------------------------

def handoff(hid=7, status="Pending", created=None, lead_id=None):
    return {"id": hid, "reference_code": f"HND-TEST{hid:04d}", "lead_id": lead_id,
            "status": status, "created_at": created if created is not None else iso(ist(5, 9))}


def test_r4_boundary_priority_and_unlinked_handoff() -> None:
    assert run([], handoffs=[handoff()], now=ist(7, 15)) == []                 # exactly 24
    alert = run([], handoffs=[handoff()], now=ist(7, 15, 1))[0]
    assert (alert.rule, alert.priority, alert.entity_type, alert.entity_id) == ("R4", "High", "handoff", 7)
    assert alert.lead_id is None and any("not linked" in e for e in alert.evidence)
    assert alert.timestamp == iso(ist(5, 9))                                   # aged from creation


def test_r4_in_progress_discloses_missing_transition_time() -> None:
    alert = run([], handoffs=[handoff(status="In Progress")], now=ist(9, 12))[0]
    assert eng.R4_IN_PROGRESS in alert.uncertainties


def test_r4_skips_missing_time_and_resolved() -> None:
    assert run([], handoffs=[handoff(created="")], now=ist(20, 9)) == []
    assert run([], handoffs=[handoff(status="Resolved")], now=ist(20, 9)) == []


def test_r4_uses_linked_lead_tier_for_ordering() -> None:
    alert = run([lead(status="Closed", tier="Hot", has_company=True)],
                handoffs=[handoff(lead_id=1)], now=ist(9, 12))
    assert next(a for a in alert if a.rule == "R4").lead_tier == "Hot"


# --------------------------------------------------------------------------------------------
# R5 — draft awaiting approval
# --------------------------------------------------------------------------------------------

def _draft(**events):
    return [lead(followup="Draft Ready", created=iso(ist(5, 9)), status="Contacted")], {1: events}


def test_r5_boundary_and_edit_counts_as_latest_draft() -> None:
    leads, ev = _draft(followup_drafted_at=iso(ist(5, 9)))
    assert "R5" not in rules_for(run(leads, ev, now=ist(5, 18)))             # exactly 9
    assert next(a for a in run(leads, ev, now=ist(6, 9, 1)) if a.rule == "R5").priority == "Medium"
    leads, ev = _draft(followup_drafted_at=iso(ist(5, 9)), followup_edited_at=iso(ist(6, 9)))
    assert "R5" not in rules_for(run(leads, ev, now=ist(6, 18)))             # 9 since the edit


@pytest.mark.parametrize("events", [
    {}, {"followup_drafted_at": "garbage"},
    {"followup_drafted_at": iso(ist(5, 9)), "followup_approved_at": iso(ist(5, 10))},
])
def test_r5_unknown_waiting_time_is_low_and_claims_no_duration(events) -> None:
    leads, ev = _draft(**events)
    alert = next(a for a in run(leads, ev, now=ist(5, 9, 30)) if a.rule == "R5")
    assert alert.priority == "Low" and alert.age_label is None
    text = " ".join(alert.evidence + alert.uncertainties)
    assert "Waiting time unknown" in text and "day" not in text


# --------------------------------------------------------------------------------------------
# R6 — proposal without follow-up
# --------------------------------------------------------------------------------------------

def _proposal(followup="Not Generated", **events):
    return [lead(followup=followup, status="Contacted", has_proposal=True)], {1: events}


def test_r6_boundary_and_mandatory_wording() -> None:
    leads, ev = _proposal(proposal_drafted_at=iso(ist(5, 9)))
    assert "R6" not in rules_for(run(leads, ev, now=ist(7, 18)))             # exactly 27
    alert = next(a for a in run(leads, ev, now=ist(8, 9, 1)) if a.rule == "R6")
    assert alert.priority == "Medium" and alert.evidence[0] == eng.R6_TEXT
    text = " ".join(alert.evidence).lower()
    assert "was sent" not in text and "delivered to" not in text


def test_r6_not_when_a_followup_exists_or_no_proposal() -> None:
    leads, ev = _proposal("Draft Ready", proposal_drafted_at=iso(ist(5, 9)))
    assert "R6" not in rules_for(run(leads, ev, now=ist(20, 9)))
    no_proposal = [lead(status="Contacted", has_proposal=False)]
    assert "R6" not in rules_for(run(no_proposal, {1: {"proposal_drafted_at": iso(ist(5, 9))}},
                                     now=ist(20, 9)))


def test_r6_unknown_proposal_time_is_low() -> None:
    leads, ev = _proposal()
    alert = next(a for a in run(leads, ev, now=ist(5, 10)) if a.rule == "R6")
    assert alert.priority == "Low" and alert.age_label is None
    assert any("Waiting time unknown" in u for u in alert.uncertainties)


# --------------------------------------------------------------------------------------------
# R7 — inactivity
# --------------------------------------------------------------------------------------------

def test_r7_boundary_priority_and_meaningful_activity() -> None:
    now = ist(20, 12)
    contacted = lead(status="Contacted", created=iso(ist(1, 9)))
    ev = {1: {"last_meaningful_at": iso(now - timedelta(days=7)), "event_count": 3}}
    assert "R7" not in rules_for(run([contacted], ev, now=now))               # exactly 7 days
    ev = {1: {"last_meaningful_at": iso(now - timedelta(days=7, minutes=1)), "event_count": 3}}
    assert next(a for a in run([contacted], ev, now=now) if a.rule == "R7").priority == "Medium"
    cold = {**contacted, "lead_score": "Cold"}
    assert next(a for a in run([cold], ev, now=now) if a.rule == "R7").priority == "Low"
    recent = {1: {"last_meaningful_at": iso(now - timedelta(days=1)), "event_count": 3}}
    assert "R7" not in rules_for(run([contacted], recent, now=now))


def test_r7_fallback_to_creation_is_disclosed() -> None:
    now = ist(20, 12)
    contacted = lead(status="Qualified", created=iso(ist(1, 9)))
    none = next(a for a in run([contacted], {}, now=now) if a.rule == "R7")
    assert any("No activity records" in u for u in none.uncertainties)
    automated = next(a for a in run([contacted], {1: {"event_count": 2}}, now=now) if a.rule == "R7")
    assert any("Only automated events" in u for u in automated.uncertainties)
    assert automated.timestamp == contacted["created_at"]


def test_r7_skips_closed_and_unknown_times() -> None:
    now = ist(20, 12)
    assert "R7" not in rules_for(run([lead(status="Closed", created=iso(ist(1, 9)))], now=now))
    assert "R7" not in rules_for(run([lead(status="Contacted", created="garbage")], now=now))


def test_r1_suppresses_r7() -> None:
    alerts = run([lead(created=iso(ist(1, 9)))], now=ist(20, 12))
    assert "R1" in rules_for(alerts) and "R7" not in rules_for(alerts)


# --------------------------------------------------------------------------------------------
# R8 — incomplete qualification
# --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fields, missing", [
    ({"has_company": False}, ["Company"]),
    ({"has_budget": False}, ["Budget"]),
    ({"has_timeline": False}, ["Timeline"]),
    ({"brief_word_count": 9}, ["Requirement brief (fewer than 10 words)"]),
    ({"brief_word_count": 10}, []),
    ({"brief_word_count": 11}, []),
    ({"has_company": False, "has_timeline": False}, ["Company", "Timeline"]),
])
def test_r8_missing_fields(fields, missing) -> None:
    alerts = [a for a in run([lead(**fields)]) if a.rule == "R8"]
    assert (alerts[0].evidence[0] if alerts else "") == (
        "Missing or too short: " + ", ".join(missing) + "." if missing else "")
    if alerts:
        assert alerts[0].priority == "Low"


# --------------------------------------------------------------------------------------------
# Suppression, fingerprints, ordering
# --------------------------------------------------------------------------------------------

def _synthetic(rule: str, entity_id: int = 1, priority: str = "Medium", ratio=None, tier="Warm"):
    return eng.RecoveryAlert(
        fingerprint=eng.fingerprint("lead", entity_id, rule), rule=rule, entity_type="lead",
        entity_id=entity_id, reference="x", priority=priority, title=eng.RULE_NAMES[rule],
        evidence=(), reason="", next_action="", uncertainties=(), timestamp=None, age_label=None,
        overdue_ratio=ratio, lead_id=entity_id, lead_tier=tier)


def test_suppression_r2_over_r3_r5_and_r1_over_r7_per_lead() -> None:
    alerts = [_synthetic(r) for r in ("R2", "R3", "R5", "R1", "R7", "R8")]
    alerts += [_synthetic("R3", 2), _synthetic("R7", 2)]                   # other lead untouched
    kept = {(a.entity_id, a.rule) for a in eng.apply_suppression(alerts)}
    assert kept == {(1, "R2"), (1, "R1"), (1, "R8"), (2, "R3"), (2, "R7")}


def test_fingerprints_are_deterministic_and_evidence_sensitive() -> None:
    a1 = next(a for a in run([lead()], now=ist(9, 12)) if a.rule == "R1")
    a2 = next(a for a in run([lead()], now=ist(12, 12)) if a.rule == "R1")  # later, same evidence
    assert a1.fingerprint == a2.fingerprint == eng.fingerprint("lead", 1, "R1", lead()["created_at"])
    moved = next(a for a in run([lead(created=iso(ist(5, 10)))], now=ist(9, 12)) if a.rule == "R1")
    assert moved.fingerprint != a1.fingerprint
    leads, ev = _approved()
    u1 = next(a for a in run(leads, ev, now=ist(5, 10)) if a.rule == "R3")
    u2 = next(a for a in run(leads, ev, now=ist(9, 10)) if a.rule == "R3")
    assert u1.fingerprint == u2.fingerprint == eng.fingerprint("lead", 1, "R3", eng.UNKNOWN)
    r8a = next(a for a in run([lead(has_company=False, has_budget=False)]) if a.rule == "R8")
    assert r8a.fingerprint == eng.fingerprint("lead", 1, "R8", "Budget,Company")


def test_ordering_priority_tier_overdue_unknown_then_id() -> None:
    alerts = [
        _synthetic("R8", 9, "Low"), _synthetic("R5", 5, "Medium", None, "Hot"),
        _synthetic("R5", 4, "Medium", 1.5, "Hot"), _synthetic("R5", 3, "Medium", 3.0, "Hot"),
        _synthetic("R5", 2, "Medium", 9.0, "Warm"), _synthetic("R2", 8, "Critical", None, "Cold"),
        _synthetic("R5", 6, "Medium", 1.5, "Hot"),
    ]
    ordered = [(a.priority, a.entity_id) for a in sorted(alerts, key=eng.sort_key)]
    assert ordered == [("Critical", 8), ("Medium", 3), ("Medium", 4), ("Medium", 6),
                       ("Medium", 5), ("Medium", 2), ("Low", 9)]


def test_evaluate_requires_an_aware_now_and_is_repeatable() -> None:
    with pytest.raises(ValueError):
        eng.evaluate_recovery([lead()], {}, [], datetime(2026, 1, 9, 12))
    first = run([lead(), lead(2, tier="Hot", has_budget=False)], now=ist(9, 12))
    again = run([lead(), lead(2, tier="Hot", has_budget=False)], now=ist(9, 12))
    assert first == again and all(dataclasses.is_dataclass(a) for a in first)


# --------------------------------------------------------------------------------------------
# get_recovery_inputs() — read-only, minimal, aggregated
# --------------------------------------------------------------------------------------------

SECRETS = ("Zed Uniquename", "zed@secret.example.com", "+91 99999 11111", "SECRETBRIEF",
           "SECRETPROPOSAL", "SECRETDRAFT", "SECRETQUESTION", "SECRETCOMPANY", "SECRETDESCRIPTION")


@pytest.fixture
def empty_db(isolated_db: Path, monkeypatch) -> Path:
    monkeypatch.setattr(db, "seed_demo_data_if_empty", lambda: False)
    db.init_db()
    return isolated_db


def _set_event_time(lead_id: int, event_type: str, moment: str) -> None:
    with db._transaction() as conn:
        conn.execute("UPDATE activity_logs SET created_at = ? WHERE lead_id = ? AND event_type = ?",
                     (moment, lead_id, event_type))


def _secret_lead() -> int:
    lead_id = db.insert_lead("Zed Uniquename", "zed@secret.example.com", "SECRETCOMPANY",
                             "+91 99999 11111", "Workflow & CRM Automation", "Not specified", "   ",
                             "SECRETBRIEF " * 3, "Hot", "reason", proposal_draft="SECRETPROPOSAL",
                             followup_draft="SECRETDRAFT", followup_status="Draft Ready")
    db.log_activity("Follow-up Drafted", "SECRETDESCRIPTION", lead_id=lead_id)
    db.create_handoff("Zed Uniquename", "zed@secret.example.com", "SECRETQUESTION",
                      "summary", '{"transcript": []}', "reason", lead_id)
    return lead_id


def test_inputs_return_only_minimal_fields_and_no_customer_text(empty_db: Path) -> None:
    lead_id = _secret_lead()
    inputs = db.get_recovery_inputs()
    dump = repr(inputs)
    for secret in SECRETS:
        assert secret not in dump
    row = inputs["leads"][0]
    assert set(row) == {"id", "reference_code", "status", "lead_score", "created_at", "has_company",
                        "has_budget", "has_timeline", "brief_word_count", "has_proposal",
                        "followup_status", "has_message_id", "followup_sending_at"}
    assert (row["has_company"], row["has_budget"], row["has_timeline"]) == (True, False, False)
    assert row["brief_word_count"] == 3 and row["has_proposal"] is True
    assert set(inputs["handoffs"][0]) == {"id", "reference_code", "lead_id", "status", "created_at"}
    assert inputs["handoffs"][0]["lead_id"] == lead_id
    assert inputs["events"][lead_id]["followup_drafted_at"]


def test_inputs_are_select_only_constant_query_count_and_schema_unchanged(empty_db: Path,
                                                                          monkeypatch) -> None:
    def statements_for_inputs() -> list[str]:
        seen: list[str] = []
        real_connect = sqlite3.connect

        def connect(*a, **k):
            conn = real_connect(*a, **k)
            conn.set_trace_callback(seen.append)
            return conn

        monkeypatch.setattr(sqlite3, "connect", connect)
        db.get_recovery_inputs()
        monkeypatch.setattr(sqlite3, "connect", real_connect)
        return [" ".join(s.split()).upper() for s in seen]

    def schema() -> list[tuple]:
        with db._transaction() as conn:
            return conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall()

    _secret_lead()
    before = schema()
    one = statements_for_inputs()
    for i in range(10):
        db.insert_lead(f"L{i}", f"l{i}@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                       "brief", "Warm", "r")
    ten = statements_for_inputs()
    assert schema() == before
    for stmts in (one, ten):
        selects = [s for s in stmts if s.startswith("SELECT")]
        assert len(selects) == 3                                           # no N+1
        assert all(s.startswith(("SELECT", "PRAGMA FOREIGN_KEYS")) for s in stmts)
        assert not any(re.search(r"(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|REPLACE)", s)
                       for s in stmts)


def test_inputs_never_call_get_all_leads(empty_db: Path, monkeypatch) -> None:
    _secret_lead()
    monkeypatch.setattr(db, "get_all_leads", lambda: (_ for _ in ()).throw(AssertionError()))
    assert db.get_recovery_inputs()["leads"]


def test_event_summary_latest_times_and_meaningful_whitelist(empty_db: Path) -> None:
    lead_id = db.insert_lead("A", "a@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                             "brief", "Warm", "r", status="Contacted")
    for event_type in ("Lead Qualified", "Email Notification", "Status Changed"):
        db.log_activity(event_type, "x", lead_id=lead_id)
    _set_event_time(lead_id, "Status Changed", "2026-01-02T00:00:00+00:00")
    _set_event_time(lead_id, "Lead Qualified", "2026-01-09T00:00:00+00:00")       # newer, automated
    _set_event_time(lead_id, "Email Notification", "2026-01-09T00:00:00+00:00")   # newer, automated
    ev = db.get_recovery_inputs()["events"][lead_id]
    assert ev["last_meaningful_at"] == "2026-01-02T00:00:00+00:00"
    assert ev["status_changed_at"] == "2026-01-02T00:00:00+00:00"
    assert ev["followup_email_success_at"] is None and ev["event_count"] == 3


def test_automatic_acknowledgement_does_not_satisfy_r1(empty_db: Path) -> None:
    lead_id = db.insert_lead("A", "a@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                             "one two three four five six seven eight nine ten", "Warm", "r")
    db.log_activity("Email Notification", "Customer acknowledgement: sent.", lead_id=lead_id)
    with db._transaction() as conn:
        conn.execute("UPDATE leads SET created_at = '2026-01-01T03:30:00+00:00' WHERE id = ?", (lead_id,))
    inputs = db.get_recovery_inputs()
    alerts = eng.evaluate_recovery(inputs["leads"], inputs["events"], inputs["handoffs"], ist(20, 12))
    assert "R1" in [a.rule for a in alerts if a.entity_id == lead_id]


def test_successful_followup_email_event_satisfies_r1(empty_db: Path) -> None:
    lead_id = db.insert_lead("A", "a@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                             "one two three four five six seven eight nine ten", "Warm", "r")
    db.log_activity("Follow-up Email", "x", status="Success", lead_id=lead_id)
    with db._transaction() as conn:
        conn.execute("UPDATE leads SET created_at = '2026-01-01T03:30:00+00:00' WHERE id = ?", (lead_id,))
    inputs = db.get_recovery_inputs()
    alerts = eng.evaluate_recovery(inputs["leads"], inputs["events"], inputs["handoffs"],
                                   datetime.now(UTC) + timedelta(days=30))
    assert "R1" not in [a.rule for a in alerts if a.entity_id == lead_id]


def test_invalid_event_timestamps_are_ignored_not_trusted(empty_db: Path) -> None:
    lead_id = db.insert_lead("A", "a@x.example.com", "Co", "", "Workflow & CRM Automation", "", "",
                             "brief", "Warm", "r", status="Contacted")
    db.log_activity("Status Changed", "x", lead_id=lead_id)
    _set_event_time(lead_id, "Status Changed", "not-a-date")
    ev = db.get_recovery_inputs()["events"][lead_id]
    assert ev["status_changed_at"] is None and ev["last_meaningful_at"] is None
    assert ev["event_count"] == 1


@pytest.mark.parametrize("value, provided", [
    ("Acme", True), ("", False), ("   ", False), ("Not specified", False), ("N/A", False),
    ("none", False),
])
def test_placeholder_values_count_as_missing(empty_db: Path, value, provided) -> None:
    db.insert_lead("A", "a@x.example.com", value, "", "Workflow & CRM Automation", value, value,
                   "brief", "Warm", "r")
    row = db.get_recovery_inputs()["leads"][0]
    assert row["has_company"] is row["has_budget"] is row["has_timeline"] is provided
