"""A supplier's PAN the CA recorded as inoperative deducts as no PAN, from the day recorded (POST-A-408).

THE TEXTS, quoted from the stored copies: Rule 114AAA(3)(iii) of the 1962 Rules, "where tax is deductible under Chapter XVIIB in case
of such person, such tax shall be deducted at higher rate, in accordance with provisions of section 206AA", with effect "from the date
specified by the Board" (sub-rule (4)), which is not held; rule 162(3)(c) of the Income-tax Rules 2026, "at higher rate, in accordance
with provisions of section 397(2)", for the period from the rule's commencement.

WHAT IS HELD: a PAN is inoperative only where the CA recorded it (`vendors.pan_inoperative_from`, migration 845), never guessed; a bill
dated on or after that day is floored as for no PAN and says why; a bill dated before it is not; the sentence says what the 1961 Rules
leave open about when the higher rate starts.
"""
from __future__ import annotations

from pathlib import Path

from services import vendor_tds
from tests.e2e_harness import FakeDB

SRC = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
FIRM, CLIENT, VENDOR = "F1", "C1", "00000000-0000-4000-8000-0000000000a1"


def _text(name: str) -> str:
    return " ".join((SRC / name).read_text(encoding="utf-8").split())


def test_the_two_rules_say_the_higher_rate_applies():
    old = _text("income-tax-rules-1962-part-6.txt")
    assert ("where tax is deductible under Chapter XVIIB in case of such person, such tax shall be deducted at higher rate, in "
            "accordance with provisions of section 206AA") in old
    assert "The provisions of sub-rule (3) shall have effect from the date specified by the Board" in old
    new = _text("income-tax-rules-2026-pages-101-200.txt")
    assert "at higher rate, in accordance with provisions of section 397(2)" in new


def test_the_recorded_day_decides():
    v = {"pan_inoperative_from": "2026-07-01"}
    assert vendor_tds.pan_inoperative_on(v, "2026-07-01") and vendor_tds.pan_inoperative_on(v, "2026-08-15")
    assert not vendor_tds.pan_inoperative_on(v, "2026-06-30")
    assert not vendor_tds.pan_inoperative_on({}, "2026-08-15"), "nothing recorded is never inoperative"


def _vendor(**kw):
    return {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Acme Services", "pan": "AAACA1234A", "tds_section": "194J",
            "tds_applicable": True, "is_active": True, "residential_status": "resident", **kw}


def _withhold(vendor, day, taxable=5_00_000_00):
    db = FakeDB()
    db.seed("vendors", vendor)
    return vendor_tds.resolve_resident_tds(vendor, "194J", taxable, day, FIRM, db, client_id=CLIENT)


def test_a_bill_after_the_day_is_floored_and_says_why():
    normal = _withhold(_vendor(), "2026-08-15")
    floored = _withhold(_vendor(pan_inoperative_from="2026-07-01"), "2026-08-15")
    assert floored.tds_paise > normal.tds_paise
    assert floored.rate_bps == 2000
    assert "recorded as inoperative from 2026-07-01" in floored.why and "rule 162(3)(c)" in floored.why


def test_a_bill_before_the_day_is_not():
    before = _withhold(_vendor(pan_inoperative_from="2026-07-01"), "2026-06-15")
    assert before.rate_bps != 2000 and "inoperative" not in before.why


def test_the_1961_rules_open_date_is_said_for_an_earlier_year():
    assert "date the Board specifies" in vendor_tds.inoperative_pan_date_note("2025-26")
    assert "rule 162(3)" in vendor_tds.inoperative_pan_date_note("2026-27")
