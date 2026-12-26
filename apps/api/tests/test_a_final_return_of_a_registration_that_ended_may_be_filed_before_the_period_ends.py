"""A GSTR-1 of a casual taxable person or of a registration that ended inside the period, and the GSTR-3B of a quarterly
registration cancelled before the quarter's last month, may be recorded on the day they were filed (POST-A-732, 24-12-2026).

WHAT WAS WRONG
    Three doors (the two GST workspace screens through `checked_filed_date`, and the compliance calendar's Mark as Filed
    through `_assert_return_period_has_ended` and `_filed_date_for`) refused every date before the end of the period the
    return declares. GSTN's own FAQs give that rule for GSTR-1 WITH two exceptions, and say that a quarterly filer whose
    registration is cancelled files GSTR-3B the month after, which is before the end of the quarter this product holds as
    that return's period. So a true filing date was refused, and the only way to record the filing was to type a false one,
    which is the date the period lock quotes and the s.37(3)/39(9)/16(4) correction window is measured from.

WHAT IS HELD HERE
    The stored words of both FAQs, the rule (`earliest_filing_day`) case by case, and each of the three doors. The refusal
    names the two exceptions, and what to record for one, since POST-A-851; the nightly browser drive speaks it.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.exceptions import ValidationError
from domain import compliance_record_service as crs
from domain.gst import registrations as reg
from services import gst_filing_record_service as svc
from services.gst_filing_record_service import (
    FILING_TYPE_GSTR1, FILING_TYPE_GSTR3B, FiledDateRefused, checked_filed_date, earliest_filing_day,
)

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gstn-faqs"


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _registration(kind: str = reg.REGULAR, ended: str | None = None):
    return SimpleNamespace(registration_type=kind, effective_to=ended)


# ── the texts ───────────────────────────────────────────────────────────────

def test_the_rule_and_its_two_exceptions_are_gstns_gstr1_faq():
    faq = _flat("gst-portal-faqs-gstr-1.txt")
    assert ("A taxpayer cannot file Form GSTR-1 before the end of the current tax period. However, following are the exceptions "
            "to this rule: a. Casual Taxpayers after the closure of their business can file Form GSTR-1 before the end of the "
            "current tax period b. A taxpayer who has applied for cancellation of registration will be allowed to file Form GSTR-1 "
            "after confirmation of receipt of the application before the end of the current tax period.") in faq


def test_a_cancelled_quarterly_filer_files_gstr3b_the_month_after_in_gstns_gstr3b_faq():
    faq = _flat("gst-portal-faqs-gstr-3b.txt")
    assert ("In case your registration gets cancelled in any of the months of a quarter, you will be required to file Form "
            "GSTR-3B in the same month.") in faq
    assert ("If your registration gets cancelled or suspended during the month of October, you will be required to file Form "
            "GSTR-3B for October in November itself, which you would have otherwise filed in the month of January.") in faq


def test_the_casual_type_is_the_registration_modules_own_word():
    assert svc._CASUAL == reg.CASUAL


# ── the rule ────────────────────────────────────────────────────────────────

SEPTEMBER = ("2026-09-01", "2026-09-30")
QUARTER = ("2026-10-01", "2026-12-31")


@pytest.mark.parametrize("filing_type,bounds,registrations,expected", [
    (FILING_TYPE_GSTR1, SEPTEMBER, (), "2026-09-30"),
    (FILING_TYPE_GSTR1, SEPTEMBER, (_registration(),), "2026-09-30"),
    (FILING_TYPE_GSTR1, SEPTEMBER, (_registration(reg.CASUAL),), "2026-09-01"),
    (FILING_TYPE_GSTR1, SEPTEMBER, (_registration(ended="2026-09-12"),), "2026-09-01"),
    (FILING_TYPE_GSTR1, SEPTEMBER, (_registration(ended="2026-08-31"),), "2026-09-30"),
    (FILING_TYPE_GSTR1, SEPTEMBER, (_registration(ended="2026-10-01"),), "2026-09-30"),
    (FILING_TYPE_GSTR1, SEPTEMBER, (_registration(), _registration(ended="2026-09-30")), "2026-09-01"),
    (FILING_TYPE_GSTR1, QUARTER, (_registration(ended="2026-11-05"),), "2026-10-01"),
    (FILING_TYPE_GSTR3B, SEPTEMBER, (_registration(ended="2026-09-12"),), "2026-09-30"),
    (FILING_TYPE_GSTR3B, SEPTEMBER, (_registration(reg.CASUAL),), "2026-09-30"),
    (FILING_TYPE_GSTR3B, QUARTER, (_registration(ended="2026-10-20"),), "2026-10-31"),
    (FILING_TYPE_GSTR3B, QUARTER, (_registration(ended="2026-11-05"),), "2026-11-30"),
    (FILING_TYPE_GSTR3B, QUARTER, (_registration(ended="2026-12-10"),), "2026-12-31"),
    (FILING_TYPE_GSTR3B, QUARTER, (_registration(ended="2026-09-30"),), "2026-12-31"),
    (FILING_TYPE_GSTR3B, QUARTER, (), "2026-12-31"),
], ids=["gstr1-none", "gstr1-live", "gstr1-casual", "gstr1-ended-inside", "gstr1-ended-before", "gstr1-ended-after",
        "gstr1-one-of-two-ended", "gstr1-quarter-ended-inside", "gstr3b-month-ended-inside", "gstr3b-casual",
        "gstr3b-quarter-ended-month-1", "gstr3b-quarter-ended-month-2", "gstr3b-quarter-ended-month-3",
        "gstr3b-quarter-ended-before", "gstr3b-none"])
def test_the_first_day_a_return_could_have_been_filed(filing_type, bounds, registrations, expected):
    assert earliest_filing_day(filing_type, *bounds, registrations) == expected


def test_another_return_type_keeps_its_periods_end():
    assert earliest_filing_day("GSTR-9", "2026-04-01", "2027-03-31", (_registration(reg.CASUAL, "2026-06-30"),)) == "2027-03-31"


# ── the workspace door ──────────────────────────────────────────────────────

def test_a_final_gstr1_is_recorded_on_the_day_it_was_filed():
    ended = (_registration(ended="2026-09-12"),)
    assert checked_filed_date(FILING_TYPE_GSTR1, "2026-09-15", period="092026", registrations=ended) == "2026-09-15"
    assert checked_filed_date(FILING_TYPE_GSTR1, "2026-09-15", period="092026",
                              registrations=(_registration(reg.CASUAL),)) == "2026-09-15"


def test_a_live_registration_is_refused_in_the_sentence_the_drive_speaks():
    for registrations in ((), (_registration(),)):
        with pytest.raises(FiledDateRefused) as e:
            checked_filed_date(FILING_TYPE_GSTR1, "2026-09-15", period="092026", registrations=registrations)
        assert e.value.sentence == ("A return cannot have been filed on 15 Sep 2026, before the period it declares ended on 30 Sep 2026. The portal allows it "
                                    "earlier only for a casual taxable person and for a registration being cancelled. If this is one, record it first: the "
                                    "registration's type on GST > Registrations, or the day the registration ended.")


def test_no_return_was_filed_before_its_period_began_whatever_the_registration():
    with pytest.raises(FiledDateRefused):
        checked_filed_date(FILING_TYPE_GSTR1, "2026-08-31", period="092026", registrations=(_registration(ended="2026-09-12"),))


def test_a_cancelled_quarterly_gstr3b_is_recorded_the_month_after_and_not_in_the_month_itself():
    ended = (_registration(ended="2026-10-20"),)
    kwargs = dict(period="102026", frequency=reg.QUARTERLY, registrations=ended)
    assert checked_filed_date(FILING_TYPE_GSTR3B, "2026-11-18", **kwargs) == "2026-11-18"
    with pytest.raises(FiledDateRefused):
        checked_filed_date(FILING_TYPE_GSTR3B, "2026-10-25", **kwargs)


def test_recording_the_filing_row_takes_the_same_exception():
    """`record_filing` judges the date again, inside a `try` that logs and carries on: without the registrations it would
    refuse there, after the status had moved, and the return would be Filed with no lock."""
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    with pytest.raises(FiledDateRefused):
        svc.record_filing(db, firm_id="f", client_id="c", filing_type=FILING_TYPE_GSTR1, period="092026", filed_date="2026-09-15")
    assert db.rows("filings") == []
    svc.record_filing(db, firm_id="f", client_id="c", filing_type=FILING_TYPE_GSTR1, period="092026",
                      filed_date="2026-09-15", registrations=(_registration(ended="2026-09-12"),))
    (row,) = db.rows("filings")
    assert row["filed_date"] == "2026-09-15" and (row["period_start"], row["period_end"]) == ("2026-09-01", "2026-09-30")


def test_the_workspace_hands_the_returns_own_registration_to_all_three_calls():
    source = (Path(__file__).resolve().parents[1] / "routers" / "gst_workspace.py").read_text(encoding="utf-8")
    assert source.count("registrations=((reg,) if reg else ())") == 1
    assert source.count("registrations=((_reg,) if _reg else ())") == 2


# ── the compliance calendar's door ──────────────────────────────────────────

def _obligation(kind: str = "GSTR1", start: str = "2026-09-01", end: str = "2026-09-30") -> dict:
    return {"obligation_type": kind, "period_start": start, "period_end": end, "firm_id": "f", "client_id": "c"}


@pytest.fixture
def held(monkeypatch):
    """The registrations the calendar's door will be told the client holds."""
    box: dict = {"registrations": []}
    monkeypatch.setattr(svc, "registrations_of", lambda db, firm_id, client_id: list(box["registrations"]))
    monkeypatch.setattr(crs, "_filing_db", lambda: object())
    return box


def test_the_calendar_takes_a_final_gstr1s_true_date(held):
    held["registrations"] = [_registration(ended="2026-09-12")]
    assert crs._filed_date_for(_obligation(), {"filed_date": "2026-09-15"}) == "2026-09-15"


def test_the_calendar_still_refuses_a_live_registration_in_the_same_words(held):
    held["registrations"] = [_registration()]
    with pytest.raises(ValidationError) as e:
        crs._filed_date_for(_obligation(), {"filed_date": "2026-09-15"})
    assert "A return cannot have been filed on 15 Sep 2026, before the period it declares ended on 30 Sep 2026." in str(e.value)


def test_the_calendar_reads_no_registration_for_an_ordinary_filing(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a date on or after the period's end needs no registration read")
    monkeypatch.setattr(svc, "registrations_of", boom)
    assert crs._filed_date_for(_obligation(), {"filed_date": "2026-10-11"}) == "2026-10-11"


def test_a_tds_statement_keeps_the_ordinary_rule_whatever_the_gst_registration(held):
    held["registrations"] = [_registration(reg.CASUAL, "2026-09-12")]
    with pytest.raises(ValidationError):
        crs._filed_date_for(_obligation("TDS26Q", "2026-07-01", "2026-09-30"), {"filed_date": "2026-09-15"})


def test_marking_filed_before_the_period_ends_follows_the_same_rule(held, monkeypatch):
    monkeypatch.setattr(crs, "ist_today", lambda: date(2026, 9, 15))
    with pytest.raises(ValidationError):
        crs._assert_return_period_has_ended(_obligation())
    held["registrations"] = [_registration(ended="2026-09-12")]
    crs._assert_return_period_has_ended(_obligation())
    with pytest.raises(ValidationError):
        crs._assert_return_period_has_ended(_obligation("GSTR3B"))


def test_the_obligations_filing_row_is_written_with_the_clients_registrations(monkeypatch):
    seen = {}
    monkeypatch.setattr(svc, "registrations_of", lambda db, firm_id, client_id: ["the client's"])
    monkeypatch.setattr(svc, "record_filing", lambda db, **kw: seen.update(kw) or {})
    svc.record_obligation_filing(object(), record=_obligation(), filed_date="2026-09-15")
    assert seen["registrations"] == ["the client's"] and seen["bounds"] == ("2026-09-01", "2026-09-30")


def test_an_unreadable_registration_list_is_the_ordinary_rule(monkeypatch):
    from services import client_gst_registration_service as regs

    def boom(*a, **k):
        raise RuntimeError("the read failed")
    monkeypatch.setattr(regs, "held", boom)
    assert svc.registrations_of(object(), "f", "c") == []
    assert svc.registrations_of(None, "f", "c") == []
