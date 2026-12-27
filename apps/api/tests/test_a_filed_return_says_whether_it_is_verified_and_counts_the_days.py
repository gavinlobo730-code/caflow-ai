"""A return recorded as filed says whether it has been verified, and counts the days left (POST-A-908).

Before this the product recorded the acknowledgement and the date and nothing about the verification, so a return nobody verified looked
exactly like a finished one, and after thirty days it counts as filed late, or not at all."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from core.exceptions import ValidationError
from core.ist_clock import ist_today
from domain.compliance_names import OBLIGATION_NAMES
from domain.compliance_record_service import ComplianceRecordService
from domain.income_tax import filing_season, itr_workflow, return_verification as rule
from repositories import compliance_records_repository as repo
from services import itr_verification_service as service

FIRM, CLIENT = "ver-firm", "ver-client"
ACTOR = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "email": "ca@example.in", "role": "Partner"}
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


@pytest.fixture(autouse=True)
def _clean():
    itr_workflow._MOCK_FILINGS.clear()
    yield
    itr_workflow._MOCK_FILINGS.clear()
    repo.MOCK_COMPLIANCE_RECORDS[:] = [r for r in repo.MOCK_COMPLIANCE_RECORDS if r.get("firm_id") != FIRM]


def filed(on: date | str, fy: str = "2025-26", **over) -> dict:
    row = {"id": f"r-{len(itr_workflow._MOCK_FILINGS)}", "firm_id": FIRM, "client_id": CLIENT, "financial_year": fy, "return_type": "original",
           "itr_form": "ITR-3", "status": "filed", "acknowledgement_number": "123456789012345", "filing_date": str(on), **over}
    itr_workflow._MOCK_FILINGS[row["id"]] = row
    return row


# ── the rule ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_notifications_say_what_this_counts():
    first = " ".join((SOURCES / "income-tax" / "cbdt-notification-05-2022-systems-e-verification-30-days.txt").read_text(encoding="utf-8").split())
    then = " ".join((SOURCES / "income-tax" / "cbdt-notification-02-2024-systems-e-verification-time-limit.txt").read_text(encoding="utf-8").split())
    assert "This notification will come into effect from 01.08.2022" in first
    assert "the earlier time limit of 120 days would continue to apply" in first
    assert "Furnishing the return electronically under digital signature" in first
    assert "within 30 days of uploading" in then and "such return shall be treated as invalid" in then
    clauses = (SOURCES / "central-acts" / "general-clauses-act-1897-section-9.txt").read_text(encoding="utf-8")
    assert 'for the purpose of excluding the first in a series of days or any other period of time, to use the word "from"' in clauses


@pytest.mark.parametrize("on,last", [
    ("2026-07-20", date(2026, 8, 19)),                          # thirty days, the day of upload left out
    ("2022-08-01", date(2022, 8, 31)),                          # the first day of the shorter limit
    ("2022-07-31", date(2022, 11, 28)),                         # uploaded the day before: 120 days
])
def test_the_last_day(on, last):
    assert rule.last_day({"filing_date": on, "financial_year": "2021-22"}) == last


def test_a_return_under_the_2025_act_counts_no_days_and_says_why():
    row = {"status": "filed", "filing_date": "2027-07-20", "financial_year": "2026-27"}
    said = rule.position(row, date(2027, 7, 21))
    assert said["state"] == rule.NO_LIMIT_HELD and said["last_day"] is None and said["days_left"] is None
    assert "Income-tax Act 2025" in said["sentence"] and "30" not in said["sentence"]
    # A belated return for the 1961 Act's last year, filed in the same month, still has its thirty days.
    assert rule.last_day({**row, "financial_year": "2025-26"}) == date(2027, 8, 19)


@pytest.mark.parametrize("today,state,left", [
    (date(2026, 7, 20), rule.WAITING, 30), (date(2026, 8, 18), rule.WAITING, 1), (date(2026, 8, 19), rule.WAITING, 0),
    (date(2026, 8, 20), rule.LAPSED, None)])
def test_the_countdown(today, state, left):
    said = rule.position({"status": "filed", "filing_date": "2026-07-20", "financial_year": "2025-26"}, today)
    assert (said["state"], said["days_left"]) == (state, left)
    if state == rule.LAPSED:
        assert "No verification is recorded here" in said["sentence"], "it knows only what was recorded, never that nobody verified it"


@pytest.mark.parametrize("how,on,state,counts", [
    ("electronic", "2026-08-19", rule.VERIFIED, "2026-07-20"),
    ("electronic", "2026-08-20", rule.VERIFIED_LATE, "2026-08-20"),
    ("itr_v", "2026-09-30", rule.VERIFIED_LATE, "2026-09-30"),
    ("digital_signature", "2026-07-20", rule.SIGNED, "2026-07-20")])
def test_which_day_a_verified_return_counts_from(how, on, state, counts):
    said = rule.position({"status": "filed", "filing_date": "2026-07-20", "financial_year": "2025-26", "verified_how": how, "verified_on": on},
                         date(2026, 12, 1))
    assert (said["state"], said["counts_as_filed_on"]) == (state, counts)


def test_a_return_not_filed_has_no_position():
    assert rule.position({"status": "draft", "filing_date": None, "financial_year": "2025-26"}, date(2026, 8, 1)) is None


@pytest.mark.parametrize("over,how,on,words", [
    ({"status": "ready_for_filing", "filing_date": None}, "electronic", "2026-07-21", "record its acknowledgement first"),
    ({}, "electronic", "2026-07-19", "before it was filed"),
    ({}, "digital_signature", "2026-07-21", "on the day it was filed"),
    ({"verified_on": "2026-07-22", "verified_how": "electronic"}, "electronic", "2026-07-23", "Take that back first"),
    ({}, "by_post", "2026-07-21", "Say how")])
def test_what_cannot_be_recorded(over, how, on, words):
    assert words in rule.problem_with({"status": "filed", "filing_date": "2026-07-20", "financial_year": "2025-26", **over}, how, on)


# ── the calendar ────────────────────────────────────────────────────────────────────────────────────────────────────────

def lines() -> list[dict]:
    return [r for r in repo.compliance_records_repo.find_all(firm_id=FIRM, client_id=CLIENT) if r["obligation_type"] == rule.OBLIGATION_TYPE]


def test_recording_a_return_puts_its_countdown_on_the_deadlines():
    today = ist_today()
    said = service.start(filed(today - timedelta(days=2)), ACTOR)
    [line] = lines()
    assert said["added"] and line["due_date"] == (today + timedelta(days=28)).isoformat() and line["compliance_type"] == "Income Tax"
    assert line["status"] == "Not Started" and "FY 2025-26" in line["period_label"]
    service.start(itr_workflow._MOCK_FILINGS["r-0"], ACTOR)
    assert len(lines()) == 1, "asked again, it adds no second line"
    assert OBLIGATION_NAMES[rule.OBLIGATION_TYPE]


def test_an_old_return_typed_in_today_is_not_put_on_the_list_as_overdue():
    said = service.start(filed(ist_today() - timedelta(days=31)), ACTOR)
    assert not said["added"] and lines() == [] and "No verification is recorded here" in said["message"]


def test_a_revised_return_has_its_own_countdown():
    today = ist_today()
    service.start(filed(today - timedelta(days=20)), ACTOR)
    service.start(filed(today - timedelta(days=1), return_type="revised"), ACTOR)
    assert len(lines()) == 2 and any("revised" in r["period_label"] for r in lines())


def test_the_line_is_closed_by_the_record_and_never_by_a_tick():
    today = ist_today()
    row = filed(today - timedelta(days=5))
    service.start(row, ACTOR)
    with pytest.raises(ValidationError) as refusal:
        ComplianceRecordService().mark_filed(lines()[0]["id"], firm_id=FIRM, actor=ACTOR, filed_date=today.isoformat())
    assert "ITR Filing screen" in str(refusal.value.message)
    assert lines()[0]["status"] == "Not Started", "the refusal comes before the first step"

    on = (today - timedelta(days=1)).isoformat()
    got = service.record(row, "electronic", on, ACTOR, may_write_compliance=True)
    assert got["verification"]["state"] == rule.VERIFIED and got["compliance_obligation"]["closed"]
    assert lines()[0]["status"] == "Filed" and str(lines()[0]["filed_date"])[:10] == on


def test_a_verification_taken_back_puts_the_countdown_back_with_the_reason():
    today = ist_today()
    row = filed(today - timedelta(days=5))
    service.start(row, ACTOR)
    service.record(row, "electronic", today.isoformat(), ACTOR, may_write_compliance=True)
    with pytest.raises(ValidationError):
        ComplianceRecordService().reopen_record(lines()[0]["id"], "wrong client", firm_id=FIRM, actor=ACTOR)
    with pytest.raises(ValueError, match="Say why"):
        service.take_back(row, "  ", ACTOR, may_write_compliance=True)
    got = service.take_back(row, "It was another client's", ACTOR, may_write_compliance=True)
    assert got["verified_on"] is None and got["verification"]["state"] == rule.WAITING
    [line] = lines()
    assert line["status"] == "Ready To File" and "another client's" in line["notes"]


def test_somebody_without_compliance_access_still_records_it():
    row = filed(ist_today())
    service.start(row, ACTOR)
    got = service.record(row, "digital_signature", ist_today().isoformat(), ACTOR, may_write_compliance=False)
    assert got["verified_how"] == "digital_signature" and got["compliance_obligation"]["state"] == "not_allowed"
    # The record is there now, so a colleague with Compliance access can close the line.
    ComplianceRecordService().mark_filed(lines()[0]["id"], firm_id=FIRM, actor=ACTOR, filed_date=ist_today().isoformat())
    assert lines()[0]["status"] == "Filed"


def test_a_calendar_that_cannot_be_written_does_not_undo_the_filing(monkeypatch):
    monkeypatch.setattr(service.compliance_records_repo, "find_all", lambda **_: (_ for _ in ()).throw(RuntimeError("down")))
    said = service.start(filed(ist_today()), ACTOR)
    assert not said["added"] and "recorded as filed" in said["message"] and "Note it" in said["message"]


# ── the season's list ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_verification_is_not_a_stage():
    assert "filed" in filing_season.STAGE_LABELS and not any("verif" in stage for stage in filing_season.STAGE_LABELS)
