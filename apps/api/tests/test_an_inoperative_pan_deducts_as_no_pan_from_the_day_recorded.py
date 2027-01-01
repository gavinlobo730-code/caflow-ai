"""A supplier's PAN the CA recorded as inoperative deducts as no PAN, from the day recorded (POST-A-408).

THE TEXTS, quoted from the stored copies: Rule 114AAA(3)(iii) of the 1962 Rules, "where tax is deductible under Chapter XVIIB in case
of such person, such tax shall be deducted at higher rate, in accordance with provisions of section 206AA", with effect "from the date
specified by the Board" (sub-rule (4)), which CBDT Circular 3 of 2023 made 1 July 2023; rule 162(3)(c) of the Income-tax Rules 2026, "at higher rate, in accordance
with provisions of section 397(2)", for the period from the rule's commencement.

WHAT IS HELD: a PAN is inoperative only where the CA recorded it (`vendors.pan_inoperative_from`, migration 845), never guessed; a bill
dated on or after that day is floored as for no PAN and says why; a bill dated before it is not; and no bill dated before 1 July 2023
bears the higher rate for it, whatever day was recorded.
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
    return {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Acme Services", "pan": "AAACA1234A", "tds_section": "194J(B)",
            "tds_applicable": True, "is_active": True, "residential_status": "resident", **kw}


def _withhold(vendor, day, taxable=5_00_000_00):
    db = FakeDB()
    db.seed("vendors", vendor)
    return vendor_tds.resolve_resident_tds(vendor, "194J(B)", taxable, day, FIRM, db, client_id=CLIENT)


def test_a_bill_after_the_day_is_floored_and_says_why():
    normal = _withhold(_vendor(), "2026-08-15")
    floored = _withhold(_vendor(pan_inoperative_from="2026-07-01"), "2026-08-15")
    assert floored.tds_paise > normal.tds_paise
    assert floored.rate_bps == 2000
    assert "recorded as inoperative from 2026-07-01" in floored.why and "rule 162(3)(c)" in floored.why


def test_a_bill_before_the_day_is_not():
    before = _withhold(_vendor(pan_inoperative_from="2026-07-01"), "2026-06-15")
    assert before.rate_bps != 2000 and "inoperative" not in before.why


def test_the_board_gave_it_effect_from_1_july_2023():
    """Circular 3 of 2023, paragraph 2. Until 26-12-2026 the date was "not held here": the floor reached a bill of any earlier day the
    CA's recorded date covered, and the sentence sent the CA to find the date."""
    circular = _text("cbdt-circular-03-2023-inoperative-pan.txt")
    assert "These consequences shall take effect from 1st July, 2023 and continue till the PAN becomes operative." in circular
    assert "such tax shall be deducted at higher rate, in accordance with the provisions of section 206AA" in circular
    early = {"pan_inoperative_from": "2022-04-01"}
    assert not vendor_tds.pan_inoperative_on(early, "2023-06-30") and vendor_tds.pan_inoperative_on(early, "2023-07-01")


def test_the_relief_for_a_pan_made_operative_in_time_is_said():
    """Circular 9 of 2025, paragraph 3: no liability at the higher rate where the PAN is made operative in time, by the day of the
    payment or credit. A CA who floored a bill and was then told the PAN had been linked had nothing on the screen saying so."""
    circular = _text("cbdt-circular-09-2025-inoperative-pan-relief.txt")
    assert "Where the amount is paid or credited from 01.04.2024 to 31.07.2025 and the PAN is made operative" in circular
    assert "on or before 30.09.2025" in circular and "within two months from the end of the month in which the amount is paid or credited" in circular
    assert "for transactions entered into upto 31.03.2024, where the PAN becomes operative" in circular
    relief = vendor_tds.inoperative_pan_relief
    assert relief("2023-06-30") == ""
    assert "by 31 May 2024 (CBDT Circular 6 of 2024)" in relief("2023-07-01") and "by 31 May 2024" in relief("2024-03-31")
    assert "by 30 September 2025 (CBDT Circular 9 of 2025)" in relief("2024-04-01") and "by 30 September 2025" in relief("2025-07-31")
    for day in ("2025-08-01", "2026-08-15"):
        assert "within two months from the end of the month of the payment or credit" in relief(day)
    assert "s.536(2)(j)" in relief("2026-04-01") and "s.536(2)(j)" not in relief("2026-03-31")
    assert "within two months" in _withhold(_vendor(pan_inoperative_from="2025-05-01"), "2025-09-10").why
    assert "within two months" not in _withhold(_vendor(pan=None), "2025-09-10").why, "a missing PAN has no such relief"


def test_the_sentence_names_the_date_for_an_earlier_year():
    assert "from 1 July 2023" in vendor_tds.inoperative_pan_date_note("2025-26")
    assert "not held" not in vendor_tds.inoperative_pan_date_note("2025-26")
    assert "rule 162(3)" in vendor_tds.inoperative_pan_date_note("2026-27")
