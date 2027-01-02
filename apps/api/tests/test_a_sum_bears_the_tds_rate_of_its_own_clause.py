"""A sum bears the TDS rate of its own clause, whichever document brings the year or the month over the limit (POST-A-874).

WHAT WAS WRONG
    Two sections name a rate for each KIND of sum and test one limit on sums of both kinds added together:

      * s.194J (fees): 2% on a technical fee, a film royalty or a call-centre's fee and 10% "in other cases". From FY 2026-27 the
        product adds the heads together against the 2025 Act's one Rs 50,000 (`aggregate_counts`); in FY 2025-26 and earlier a sum
        under the bare key "194J" is added to a sum under "194J(A)".
      * s.194-I (rent): 2% for machinery, plant or equipment and 10% for land, building, furniture or fittings, tested on the rent of
        a month to one payee.

    The engine priced the WHOLE aggregate at the rate of the document in hand and took off the tax already withheld. So:

      * a Rs 40,000 technical fee (nothing due, under the limit) followed by a Rs 20,000 professional fee withheld Rs 6,000
        (Rs 60,000 at 10%), where the Act asks Rs 800 + Rs 2,000 = Rs 2,800: an over-deduction of Rs 3,200 from the payee;
      * a Rs 1,00,000 professional fee (Rs 10,000 withheld) followed by a Rs 50,000 technical fee withheld NOTHING (Rs 1,50,000 at
        2% is Rs 3,000, less the Rs 10,000), where the Act asks Rs 1,000: an under-deduction, which disallows 30% of the expense
        under s.40(a)(ia) and makes the payer an assessee in default under s.201;
      * the same two failures for rent of a building and rent of plant paid to one landlord in one month.

THE TEXTS THAT SETTLE IT (read 25-12-2026, docs/compliance/sources/income-tax/)
    * s.194J(1) of the 1961 Act: "deduct an amount equal to two per cent of such sum in case of fees for technical services (not being
      a professional services), or royalty where such royalty is in the nature of consideration for sale, distribution or exhibition of
      cinematographic films and ten per cent of such sum in other cases". The rate is of "such sum", each sum's own.
    * s.194-I: "deduct income-tax thereon at the rate of (a) two per cent for the use of any machinery or plant or equipment; and (b)
      ten per cent for the use of any land or building ...".
    * s.393(1) of the 2025 Act, Table Sl. No. 6(iii): "Rate: (a) 2% of such sum in case of ... (b) 10% of such sum in cases other than
      (a)", and Sl. No. 2(ii): "Rate: (a) 2%, for the use of any machinery or plant or equipment; and (b) 10%, for the use of any land,
      or building ...".
    In each the limit is a test of WHETHER tax is deducted; no text prices one kind of sum at the other kind's rate.

WHAT THIS HOLDS
    * The words above are in the stored texts, and the registry's rates for the four keys are the texts' figures.
    * The engine charges each earlier part at its own key's rate, the rest at the document's, for a fee and for rent, in either
      order, with and without a PAN; a caller that passes no division gets the old answer; a section charged on the excess only is
      untouched.
    * A s.197 certificate that reaches the whole aggregate prices all of it; one that reaches a part of an aggregate holding two rates
      takes the part outside it from the higher rate first, cannot under-deduct, and says it may over-deduct.
    * Through the real bill path (services/vendor_tds.resolve_resident_tds) the division is read from every source of the year: bills,
      advances, deductions typed on the TDS screen, what was credited before the books came here and another record of the same PAN;
      and for rent from the month's other documents. The sentence the CA reads names each clause's part and rate.
    * The typed register for a payee that names no supplier (routers/tds_workspace) divides its earlier rows the same way.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.tds.section_rates import tds_rates_for
from domain.tds.tds_computer import TDSComputer
from services.vendor_tds import aggregate_so_far, resolve_resident_tds
from tests.e2e_harness import FakeDB

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
FIRM, CLIENT, VENDOR, SECOND = "F1", "C1", "00000000-0000-4000-8000-0000000000aa", "00000000-0000-4000-8000-0000000000ab"
PAN = "AAKPK1234F"            # an individual
TECHNICAL, PROFESSIONAL, BARE = "194J(A)", "194J(B)", "194J"
PLANT, BUILDING = "194I(A)", "194I(B)"


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8", errors="ignore").split())


# ── the texts ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_1961_act_gives_each_sum_its_own_rate():
    act = _flat("ita-1961-pages-0701-0800.txt")
    assert ("deduct an amount equal to two per cent of such sum in case of fees for technical services (not being a professional "
            "services), or royalty where such royalty is in the nature of consideration for sale, distribution or exhibition of "
            "cinematographic films and ten per cent of such sum in other cases") in act
    assert "(a) two per cent for the use of any machinery or plant or equipment; and" in act
    assert "(b) ten per cent for the use of any land or building (including factory building)" in act
    assert ("where the income by way of rent credited or paid for a month or part of a month by such person to the account of, or to, "
            "the payee, does not exceed fifty thousand rupees") in act


def test_the_2025_act_gives_each_sum_its_own_rate():
    """The table is printed in columns, so a row's words interleave with its neighbours': each phrase is pinned where it stands."""
    act = (SOURCES / "income-tax-act-2025.txt").read_text(encoding="utf-8", errors="ignore")
    fees = act[act.index("(iii) Any sum by way"):act.index("7. Dividend")]
    assert re.search(r"Rate: \(a\) 2% of such\s", fees) and re.search(r"\(b\) 10% of such sum in\s", fees)
    assert re.search(r"cases other than \(a\)\.", fees)
    assert re.search(r"\(a\), \(b\), \(d\) and \(e\) of Col\.", fees) and "₹ 50,000." in fees
    rent = act[act.index("2. Rent"):act.index("Note 1.––In serial number 2(i)")]
    assert re.search(r"Rate: \(a\) 2%, for the\s", rent) and re.search(r"\(b\) 10%, for the use of\s", rent)
    assert re.search(r"Threshold limit \[for \(a\)\s", rent) and re.search(r"and \(b\)\]: ₹ 50,000 for a\s", rent)


@pytest.mark.parametrize("fy", ["2025-26", "2026-27"])
def test_the_registry_holds_the_texts_rates(fy):
    held = tds_rates_for(fy).sections
    for two, ten in ((TECHNICAL, PROFESSIONAL), (PLANT, BUILDING)):
        assert (held[two].individual_rate_bps, held[two].company_rate_bps) == (200, 200)
        assert (held[ten].individual_rate_bps, held[ten].company_rate_bps) == (1000, 1000)


# ── the engine ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _engine(section, own, prior, prior_tds=0, by_key=None, fy="2026-27", **kw):
    return TDSComputer().resolve_tds(section, own, fy_prior_taxable_paise=prior, fy_prior_tds_paise=prior_tds, fy=fy,
                                     fy_prior_by_key=by_key, **kw)


def test_a_professional_fee_that_crosses_the_limit_leaves_the_technical_fee_at_two_per_cent():
    got = _engine(PROFESSIONAL, 20_000_00, 40_000_00, by_key={TECHNICAL: 40_000_00})
    assert got.applies and got.tds_paise == 800_00 + 2_000_00, "₹40,000 at 2% and ₹20,000 at 10%, not ₹60,000 at 10%"
    assert got.other_key_parts == ((TECHNICAL, 40_000_00, 200),) and got.rate_bps == 1000
    assert not got.uncertified_part_is_a_ceiling


def test_a_technical_fee_that_crosses_the_limit_leaves_the_professional_fee_at_ten_per_cent():
    got = _engine(TECHNICAL, 20_000_00, 40_000_00, by_key={PROFESSIONAL: 40_000_00})
    assert got.applies and got.tds_paise == 4_000_00 + 400_00, "₹40,000 at 10% and ₹20,000 at 2%, not ₹60,000 at 2%"


def test_tax_withheld_at_ten_per_cent_is_not_credited_against_a_year_priced_at_two():
    got = _engine(TECHNICAL, 50_000_00, 1_00_000_00, prior_tds=10_000_00, by_key={PROFESSIONAL: 1_00_000_00})
    assert got.tds_paise == 1_000_00, "the technical fee bears its own 2%; the old answer was nothing"


def test_a_caller_that_does_not_divide_the_year_gets_the_old_answer():
    assert _engine(PROFESSIONAL, 20_000_00, 40_000_00).tds_paise == 6_000_00
    assert _engine(PROFESSIONAL, 20_000_00, 40_000_00, by_key={}).other_key_parts == ()


def test_a_part_at_the_same_rate_or_under_the_documents_own_key_is_not_a_separate_part():
    same = _engine(PROFESSIONAL, 20_000_00, 40_000_00, by_key={BARE: 30_000_00, PROFESSIONAL: 10_000_00})
    assert same.other_key_parts == () and same.tds_paise == 6_000_00


def test_the_division_never_accounts_for_more_than_the_year_holds():
    got = _engine(PROFESSIONAL, 20_000_00, 40_000_00, by_key={TECHNICAL: 90_000_00})
    assert got.other_key_parts == ((TECHNICAL, 40_000_00, 200),) and got.tds_paise == 2_800_00


def test_a_key_the_year_does_not_hold_is_left_at_the_documents_rate():
    assert _engine(PROFESSIONAL, 20_000_00, 40_000_00, by_key={"194ZZ": 40_000_00}).tds_paise == 6_000_00


def test_without_a_pan_every_part_bears_the_floor():
    got = _engine(PROFESSIONAL, 20_000_00, 40_000_00, by_key={TECHNICAL: 40_000_00}, has_pan=False)
    assert got.tds_paise == 12_000_00 and got.other_key_parts == (), "20% on both parts (s.206AA), so there is one rate again"


def test_rent_of_plant_and_rent_of_a_building_in_one_month_each_bear_their_own_rate():
    plant_after = _engine(PLANT, 20_000_00, 60_000_00, prior_tds=6_000_00, by_key={BUILDING: 60_000_00})
    assert plant_after.tds_paise == 400_00, "the month is over ₹50,000, so the plant's ₹20,000 bears 2%; the old answer was nothing"
    building_after = _engine(BUILDING, 20_000_00, 40_000_00, by_key={PLANT: 40_000_00})
    assert building_after.tds_paise == 800_00 + 2_000_00


def test_a_section_charged_on_the_excess_only_is_untouched():
    plain = _engine("194Q", 10_00_000_00, 50_00_000_00)
    assert _engine("194Q", 10_00_000_00, 50_00_000_00, by_key={"194Q": 50_00_000_00}).tds_paise == plain.tds_paise


def test_a_certificate_that_reaches_the_whole_aggregate_prices_all_of_it():
    got = _engine(PROFESSIONAL, 60_000_00, 40_000_00, by_key={TECHNICAL: 40_000_00},
                  certified_base_paise=1_00_000_00, certificate_rate_bps=100)
    assert got.tds_paise == 1_000_00 and not got.uncertified_part_is_a_ceiling


def test_a_certificate_that_reaches_a_part_takes_the_rest_from_the_higher_rate_first_and_says_so():
    got = _engine(PROFESSIONAL, 60_000_00, 40_000_00, by_key={TECHNICAL: 40_000_00},
                  certified_base_paise=50_000_00, certificate_rate_bps=100)
    # ₹50,000 at the certificate's 1%, and the ₹50,000 outside it from the 10% part first.
    assert got.tds_paise == 500_00 + 5_000_00 and got.uncertified_part_is_a_ceiling
    # It cannot be under what any division of the certificate over the two clauses would give.
    lowest_possible = 500_00 + 40_000_00 * 200 // 10000 + 10_000_00 * 1000 // 10000
    assert got.tds_paise >= lowest_possible


# ── the bill path ────────────────────────────────────────────────────────────────────────────────────────────────────

def _supplier(db, vid=VENDOR, section=PROFESSIONAL, **over):
    return db.seed("vendors", {"id": vid, "firm_id": FIRM, "client_id": CLIENT, "name": "Kapoor Associates", "pan": PAN,
                               "tds_section": section, "tds_applicable": True, "is_active": True,
                               "residential_status": "resident", **over})


def _bill(db, bid, day, rupees, section, tds_rupees=0, vendor=VENDOR, **over):
    return db.seed("purchase_bills", {"id": bid, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": vendor, "bill_date": day,
                                      "taxable_amount_paise": rupees * 100, "total_paise": rupees * 100,
                                      "tds_paise": tds_rupees * 100, "tds_section": section, "tds_advance_adjusted_paise": 0,
                                      "status": "received", "deleted_at": None, "rent_month_from": None,
                                      "rent_month_count": None, "tds_by_month": None, **over})


def _charge(db, vendor, section, rupees, day):
    return resolve_resident_tds(vendor, section, rupees * 100, day, FIRM, db, None, client_id=CLIENT)


def test_fy_2026_27_a_technical_fee_then_a_professional_fee():
    db = FakeDB()
    vendor = _supplier(db)
    _bill(db, "b1", "2026-06-10", 40_000, TECHNICAL)
    got = _charge(db, vendor, PROFESSIONAL, 20_000, "2026-07-10")
    assert got.applies and got.tds_paise == 2_800_00
    assert "₹40,000 recorded under §194J(A) at 2%" in got.why and "the other ₹20,000 at 10%" in got.why
    assert "each sum at the rate of its own clause" in got.why


def test_fy_2026_27_a_professional_fee_then_a_technical_fee():
    db = FakeDB()
    vendor = _supplier(db, section=TECHNICAL)
    _bill(db, "b1", "2026-06-10", 40_000, PROFESSIONAL)
    got = _charge(db, vendor, TECHNICAL, 20_000, "2026-07-10")
    assert got.tds_paise == 4_400_00
    assert "₹40,000 recorded under §194J(B) at 10%" in got.why and "the other ₹20,000 at 2%" in got.why


def test_fy_2026_27_a_technical_fee_after_a_taxed_professional_fee_is_not_let_off():
    db = FakeDB()
    vendor = _supplier(db, section=TECHNICAL)
    _bill(db, "b1", "2026-06-10", 1_00_000, PROFESSIONAL, tds_rupees=10_000)
    assert _charge(db, vendor, TECHNICAL, 50_000, "2026-07-10").tds_paise == 1_000_00


def test_fy_2025_26_an_earlier_sum_under_the_bare_key_is_added_to_a_professional_fee():
    """A bill recorded before the clause was asked (POST-A-998) keeps its bare section and still counts; a new one is asked which clause."""
    db = FakeDB()
    vendor = _supplier(db, section=PROFESSIONAL)
    _bill(db, "b1", "2025-06-10", 40_000, BARE)
    assert _charge(db, vendor, PROFESSIONAL, 20_000, "2025-07-10").tds_paise == 6_000_00
    with pytest.raises(HTTPException) as asked:
        _charge(db, vendor, BARE, 20_000, "2025-07-10")
    assert asked.value.status_code == 422 and "194J(a)" in asked.value.detail and "194J(b)" in asked.value.detail


def test_two_bills_under_one_clause_read_as_before():
    db = FakeDB()
    vendor = _supplier(db)
    _bill(db, "b1", "2026-06-10", 40_000, PROFESSIONAL)
    got = _charge(db, vendor, PROFESSIONAL, 20_000, "2026-07-10")
    assert got.tds_paise == 6_000_00
    assert "§194J(B) at 10% on the year's aggregate of ₹60,000" in got.why and "its own clause" not in got.why


def test_the_division_is_read_from_every_source_of_the_year():
    """A bill, an advance, a typed deduction, what was credited before the books came here, and a bill on another record of the same
    PAN: ₹10,000 of technical fees from each, then a ₹50,000 professional fee."""
    db = FakeDB()
    vendor = _supplier(db)
    _supplier(db, vid=SECOND, name="Kapoor Associates (Pune)")
    _bill(db, "b1", "2026-06-10", 10_000, TECHNICAL)
    _bill(db, "b2", "2026-06-11", 10_000, TECHNICAL, vendor=SECOND)
    db.seed("purchase_payments", {"id": "p1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "payment_date": "2026-06-12",
                                  "tds_base_paise": 10_000_00, "tds_paise": 0, "tds_section": TECHNICAL, "is_reversed": False})
    db.seed("tds_deductions", {"id": "t1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "deductee_pan": PAN,
                               "section": TECHNICAL, "transaction_date": "2026-06-13", "payment_amount_paise": 10_000_00,
                               "tds_paise": 0, "purchase_bill_id": None, "purchase_payment_id": None})
    db.seed("vendor_tds_carried_in", {"id": "c1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR,
                                      "financial_year": "2026-27", "section": TECHNICAL, "credited_paise": 10_000_00,
                                      "tds_paise": 0, "up_to": "2026-04-30"})
    agg = aggregate_so_far(db, firm_id=FIRM, vendor_id=VENDOR, section=PROFESSIONAL, on_date="2026-07-10", client_id=CLIENT,
                           vendor_pan=PAN)
    assert agg.base_paise == 50_000_00 and agg.base_by_key == {TECHNICAL: 50_000_00}
    got = _charge(db, vendor, PROFESSIONAL, 50_000, "2026-07-10")
    assert got.tds_paise == 1_000_00 + 5_000_00, "₹50,000 at 2% from five sources and ₹50,000 at 10%"


def test_rent_of_a_building_then_rent_of_plant_in_one_month():
    db = FakeDB()
    vendor = _supplier(db, section=PLANT, name="Mehta Properties")
    _bill(db, "b1", "2026-06-05", 60_000, BUILDING, tds_rupees=6_000)
    got = _charge(db, vendor, PLANT, 20_000, "2026-06-20")
    assert got.applies and got.tds_paise == 400_00 and got.tds_by_month == {"2026-06": 400_00}
    assert "₹60,000 recorded under §194I(B) at 10% and the other ₹20,000 at 2%" in got.why
    assert "each clause's rent is charged at its own rate" in got.why


def test_rent_of_plant_then_rent_of_a_building_in_one_month():
    db = FakeDB()
    vendor = _supplier(db, section=BUILDING, name="Mehta Properties")
    _bill(db, "b1", "2026-06-05", 40_000, PLANT)
    got = _charge(db, vendor, BUILDING, 20_000, "2026-06-20")
    assert got.tds_paise == 800_00 + 2_000_00


def test_rent_under_one_clause_reads_as_before():
    db = FakeDB()
    vendor = _supplier(db, section=BUILDING, name="Mehta Properties")
    _bill(db, "b1", "2026-06-05", 30_000, BUILDING)
    got = _charge(db, vendor, BUILDING, 30_000, "2026-06-20")
    assert got.tds_paise == 6_000_00 and "so the whole month is charged at 10%" in got.why


# ── the typed register, for a payee that names no supplier ───────────────────────────────────────────────────────────

def test_a_typed_deduction_divides_the_payees_earlier_rows_by_clause(monkeypatch):
    import routers.tds_workspace as mod
    db = FakeDB()
    db.seed("tds_deductions", {"id": "t1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": None, "deductee_pan": PAN,
                               "section": TECHNICAL, "transaction_date": "2026-06-10", "payment_amount_paise": 40_000_00,
                               "tds_paise": 0, "purchase_bill_id": None, "purchase_payment_id": None})
    body = {"client_id": CLIENT, "deductee_name": "Kapoor Associates", "deductee_pan": PAN, "section": PROFESSIONAL,
            "payment_amount_paise": 20_000_00, "transaction_date": "2026-07-10"}
    row = mod._resolve_manual_deduction(db, FIRM, CLIENT, body)["row"]
    assert row["tds_paise"] == 2_800_00, "₹40,000 typed as a technical fee at 2% and this ₹20,000 at 10%"
