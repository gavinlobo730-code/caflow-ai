"""A director's fee is charged from the first rupee, and in FY 2025-26 each head of s.194J is its own year (POST-A-722).

WHAT WAS WRONG
    * s.194J(1)(ba) charges "any remuneration or fees or commission by whatever name called, other than those on which tax is
      deductible under section 192, to a director of a company", and proviso (B) to s.194J(1) gives a limit to clauses (a), (b), (c)
      and (d) ONLY, so a director's fee has none (read 17-12-2026, docs/compliance/sources/income-tax/ita-1961-pages-0701-0800.txt).
      The 2025 Act keeps that: s.393(1) Table Sl. No. 6(iii), "(ii) for (c) of Col. B: Nil". The product had no key for it, so a
      director's fee went under 194J(B) and took that key's ₹50,000: a fee up to ₹50,000 had nothing withheld, which disallows the
      expense under s.40(a)(ia).
    * For FY 2025-26 proviso (B) gives the ₹50,000 to each head SEPARATELY ("in the case of fees for professional services, or ... fees
      for technical services, or ... royalty ... or ... sum referred to in clause (va) of section 28"), but the year's aggregate added
      every s.194J key together, so a supplier paid ₹40,000 of technical fees and ₹20,000 of professional fees had tax withheld that
      the Act does not ask for.

WHAT THIS HOLDS
    * 194J(BA) charges a ₹30,000 fee at 10% in both years, and the same fee under 194J(B) withholds nothing (the old answer).
    * `aggregate_counts` says which earlier payments a year counts: in FY 2025-26 the same key and the bare 194J only, and a director's
      fee only itself; from FY 2026-27 every head of s.194J together, a director's fee still only itself; another section never.
    * Through the bill path (services/vendor_tds.resolve_resident_tds), the FY 2025-26 professional fee after a technical fee is judged
      on its own head and withholds nothing; the same two bills in FY 2026-27 are one year and withhold. The sentence the CA reads says
      which earlier payments were counted, from the server, in each year.
"""
from __future__ import annotations

import pytest

from domain.tds.section_rates import DIRECTOR_FEE_KEY, aggregate_counts, aggregate_note
from domain.tds.tds_computer import TDSComputer
from services.vendor_tds import resolve_resident_tds
from tests.e2e_harness import FakeDB

FIRM, CLIENT, VENDOR = "F1", "C1", "00000000-0000-4000-8000-0000000000aa"
PAN = "AAKPK1234F"   # an individual: the same rate on either limb of a 10% section


@pytest.mark.parametrize("fy", ["2025-26", "2026-27"])
def test_a_directors_fee_is_charged_from_the_first_rupee(fy):
    fee = TDSComputer().resolve_tds(DIRECTOR_FEE_KEY, 30_000_00, fy=fy)
    assert fee.applies and fee.tds_paise == 3_000_00, "s.194J(1)(ba) has no threshold, so a ₹30,000 fee bears ₹3,000"
    professional = TDSComputer().resolve_tds("194J(B)", 30_000_00, fy=fy)
    assert not professional.applies and professional.tds_paise == 0, "a professional fee keeps its ₹50,000"


@pytest.mark.parametrize("fy, document, earlier, counted", [
    # FY 2025-26: proviso (B), a limit for each head
    ("2025-26", "194J(B)", "194J(B)", True),
    ("2025-26", "194J(B)", "194J", True),
    ("2025-26", "194J", "194J(A)", True),
    ("2025-26", "194J(B)", "194J(A)", False),
    ("2025-26", "194J(A)", "194J(B)", False),
    ("2025-26", DIRECTOR_FEE_KEY, "194J(B)", False),
    ("2025-26", "194J(B)", DIRECTOR_FEE_KEY, False),
    ("2025-26", DIRECTOR_FEE_KEY, DIRECTOR_FEE_KEY, True),
    # FY 2026-27: one ₹50,000 for (a), (b), (d) and (e), counted together; the director apart
    ("2026-27", "194J(B)", "194J(A)", True),
    ("2026-27", "194J(A)", "194J", True),
    ("2026-27", DIRECTOR_FEE_KEY, "194J(B)", False),
    ("2026-27", "194J(B)", DIRECTOR_FEE_KEY, False),
    # another section is never counted, and a section with one key counts itself
    ("2025-26", "194J(B)", "194C", False),
    ("2026-27", "194C", "194C", True),
    ("2025-26", "194I(A)", "194I(B)", True),
])
def test_which_earlier_payments_a_year_counts(fy, document, earlier, counted):
    assert aggregate_counts(document, earlier, fy) is counted


def test_the_note_is_said_only_where_the_text_makes_it_a_choice():
    assert aggregate_note("194C", "2025-26") is None
    assert aggregate_note(DIRECTOR_FEE_KEY, "2025-26") is None and aggregate_note(DIRECTOR_FEE_KEY, "2026-27") is None
    assert "proviso (B)" in aggregate_note("194J(B)", "2025-26")
    assert "does not say whether" in aggregate_note("194J(A)", "2026-27")


def _two_bills(day_one: str, day_two: str):
    db = FakeDB()
    vendor = db.seed("vendors", {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Kapoor Associates", "pan": PAN,
                                 "tds_section": "194J(B)", "tds_applicable": True, "is_active": True,
                                 "residential_status": "resident"})
    db.seed("purchase_bills", {"id": "b1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "bill_date": day_one,
                               "taxable_amount_paise": 40_000_00, "total_paise": 40_000_00, "tds_paise": 0,
                               "tds_section": "194J(A)", "tds_advance_adjusted_paise": 0, "status": "received",
                               "deleted_at": None})
    return db, vendor


def test_fy_2025_26_judges_a_professional_fee_on_its_own_head():
    db, vendor = _two_bills("2025-06-10", "2025-07-10")
    got = resolve_resident_tds(vendor, "194J(B)", 20_000_00, "2025-07-10", FIRM, db, None, client_id=CLIENT)
    assert got.tds_paise == 0 and not got.applies, (
        "₹20,000 of professional fees after ₹40,000 of technical fees is under each head's ₹50,000 (proviso (B))")
    assert got.fy_prior_paise == 0, "the technical fee was counted in the professional fee's year"
    assert aggregate_note("194J(B)", "2025-26") in got.why


def test_fy_2026_27_counts_the_heads_together_and_says_the_act_leaves_it_open():
    db, vendor = _two_bills("2026-06-10", "2026-07-10")
    got = resolve_resident_tds(vendor, "194J(B)", 20_000_00, "2026-07-10", FIRM, db, None, client_id=CLIENT)
    assert got.applies and got.tds_paise == 800_00 + 2_000_00, (
        "the 2025 Act's one ₹50,000 is crossed by ₹60,000 of the four heads together, and each sum bears its own rate: the ₹40,000 "
        "technical fee 2% and the ₹20,000 professional fee 10% (s.393(1) Table Sl. No. 6(iii); POST-A-874)")
    assert got.fy_prior_paise == 40_000_00
    assert aggregate_note("194J(B)", "2026-27") in got.why
