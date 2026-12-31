"""Rent TDS is tested on each month's rent to the payee, not on each bill (POST-A-723).

WHAT WAS WRONG
    s.194-I was tested on each bill against ₹50,000 on its own. The proviso to s.194-I, as the Finance Act 2025's s.64 put it, excuses
    rent "credited or paid for a month or part of a month by such person to the account of, or to, the payee" up to fifty thousand
    rupees (read 17-12-2026, docs/compliance/sources/income-tax/ita-1961-pages-0701-0800.txt), and the 2025 Act's s.393(1) Table
    Sl. No. 2(ii) keeps "₹ 50,000 for a month or part of a month" with s.393(1)(a)'s "on the entire amount". So two ₹30,000 bills from
    one landlord for June withheld nothing, and a ₹1,20,000 bill for a quarter (₹40,000 a month) was charged ₹12,000.

WHAT THIS HOLDS
    * The registry: the rent keys add up a MONTH in both years, every other section a year.
    * Through the bill path (services/vendor_tds.resolve_resident_tds): two ₹30,000 bills for one month charge the whole month on the
      second; the same two bills in different months charge nothing; a quarter's ₹1,20,000 is ₹40,000 a month and charges nothing; a
      quarter's ₹1,80,000 charges each month; a later bill in a month already over the limit charges its own share, crediting what was
      withheld for that month (s.200), read from `tds_by_month` where an earlier bill recorded it.
    * The typed register adds up the month for rent, and the year for everything else.
    * The request: both months or neither, a first day, one to twelve months; and the bill path refuses months for a supplier whose
      section is not rent.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.tds import manual_register
from domain.tds.section_rates import aggregation_window, is_monthly
from services.vendor_tds import capped_by_month, rent_months_of, resolve_resident_tds, spread_over
from tests.e2e_harness import FakeDB

FIRM, CLIENT, VENDOR = "F1", "C1", "00000000-0000-4000-8000-0000000000bb"
PAN = "AAKPK1234F"   # an individual landlord: 10% on land or a building, s.194-I(b)
RENT = "194I(B)"


@pytest.mark.parametrize("fy", ["2025-26", "2026-27"])
def test_the_rent_keys_add_up_a_month_and_every_other_section_a_year(fy):
    for key in ("194I", "194I(A)", "194I(B)"):
        assert is_monthly(key, fy), f"{key} is the rent of a month in {fy}"
    for key in ("194C", "194J(B)", "194H"):
        assert not is_monthly(key, fy)
    assert aggregation_window(RENT, date(2025, 6, 17)) == ("2025-06-01", "2025-06-30")
    assert aggregation_window(RENT, "2024-02-10") == ("2024-02-01", "2024-02-29")
    assert aggregation_window("194C", date(2025, 6, 17)) is None


def test_the_months_a_document_is_for_and_how_it_is_spread():
    assert rent_months_of("2025-06-17") == ["2025-06"]
    assert rent_months_of("2025-06-17", "2025-11-01", 3) == ["2025-11", "2025-12", "2026-01"]
    assert spread_over(1_00_000_01, ["2025-04", "2025-05", "2025-06"]) == {"2025-04": 33_333_33, "2025-05": 33_333_33,
                                                                             "2025-06": 33_333_35}
    assert capped_by_month({"2025-04": 6_000_00, "2025-05": 6_000_00}, 7_000_00) == {"2025-04": 6_000_00, "2025-05": 1_000_00}
    assert capped_by_month(None, 5) is None


def _landlord(*bills: dict):
    db = FakeDB()
    vendor = db.seed("vendors", {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Mehta Properties", "pan": PAN,
                                 "tds_section": RENT, "tds_applicable": True, "is_active": True, "residential_status": "resident"})
    for i, b in enumerate(bills):
        db.seed("purchase_bills", {"id": f"b{i}", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "tds_section": RENT,
                                   "tds_advance_adjusted_paise": 0, "status": "received", "deleted_at": None,
                                   "rent_month_from": None, "rent_month_count": None, "tds_by_month": None, **b})
    return db, vendor


def test_two_bills_of_thirty_thousand_for_one_month_charge_the_whole_month_on_the_second():
    db, vendor = _landlord({"bill_date": "2025-06-05", "taxable_amount_paise": 30_000_00, "tds_paise": 0})
    got = resolve_resident_tds(vendor, RENT, 30_000_00, "2025-06-20", FIRM, db, None, client_id=CLIENT)
    assert got.applies and got.tds_paise == 6_000_00, "₹60,000 of June's rent is over ₹50,000, so the whole month is charged at 10%"
    assert got.tds_by_month == {"2025-06": 6_000_00} and got.aggregate_period == "month"
    assert got.fy_prior_paise == 30_000_00
    assert "June 2025" in got.why and "proviso to s.194-I" in got.why


def test_the_same_two_bills_in_different_months_charge_nothing():
    db, vendor = _landlord({"bill_date": "2025-05-05", "taxable_amount_paise": 30_000_00, "tds_paise": 0})
    got = resolve_resident_tds(vendor, RENT, 30_000_00, "2025-06-20", FIRM, db, None, client_id=CLIENT)
    assert not got.applies and got.tds_paise == 0, "each month's ₹30,000 is under ₹50,000"
    assert got.fy_prior_paise == 0, "May's rent was counted in June's month"


def test_a_quarters_rent_of_one_lakh_twenty_thousand_is_forty_thousand_a_month_and_charges_nothing():
    db, vendor = _landlord()
    got = resolve_resident_tds(vendor, RENT, 1_20_000_00, "2025-04-01", FIRM, db, None, client_id=CLIENT,
                               rent_month_from="2025-04-01", rent_month_count=3)
    assert not got.applies and got.tds_paise == 0, "the old per-bill test charged ₹12,000 on a quarter of ₹40,000 a month"
    assert got.tds_by_month == {"2025-04": 0, "2025-05": 0, "2025-06": 0}
    assert "spread evenly over the 3 months" in got.why


def test_a_quarters_rent_over_the_limit_each_month_charges_each_month():
    db, vendor = _landlord()
    got = resolve_resident_tds(vendor, RENT, 1_80_000_00, "2025-04-01", FIRM, db, None, client_id=CLIENT,
                               rent_month_from="2025-04-01", rent_month_count=3)
    assert got.applies and got.tds_paise == 18_000_00
    assert got.tds_by_month == {"2025-04": 6_000_00, "2025-05": 6_000_00, "2025-06": 6_000_00}


def test_a_later_bill_in_a_month_over_the_limit_charges_its_own_share_crediting_that_month():
    db, vendor = _landlord({"bill_date": "2025-06-05", "taxable_amount_paise": 60_000_00, "tds_paise": 6_000_00})
    got = resolve_resident_tds(vendor, RENT, 10_000_00, "2025-06-25", FIRM, db, None, client_id=CLIENT)
    assert got.tds_paise == 1_000_00, "₹70,000 at 10% is ₹7,000, less the ₹6,000 already withheld for June (s.200)"
    assert "already withheld for the month" in got.why


def test_a_quarter_bill_recorded_by_month_credits_each_month_what_it_withheld_for_it():
    db, vendor = _landlord({"bill_date": "2025-04-01", "taxable_amount_paise": 1_80_000_00, "tds_paise": 18_000_00,
                            "rent_month_from": "2025-04-01", "rent_month_count": 3,
                            "tds_by_month": {"2025-04": 6_000_00, "2025-05": 6_000_00, "2025-06": 6_000_00}})
    got = resolve_resident_tds(vendor, RENT, 20_000_00, "2025-05-15", FIRM, db, None, client_id=CLIENT)
    assert got.fy_prior_paise == 60_000_00, "May holds ₹60,000 of the quarter bill"
    assert got.tds_paise == 2_000_00, "₹80,000 at 10% less the ₹6,000 the quarter bill withheld for May"
    later = resolve_resident_tds(vendor, RENT, 20_000_00, "2025-08-15", FIRM, db, None, client_id=CLIENT)
    assert later.tds_paise == 0 and later.fy_prior_paise == 0, "August is outside the quarter"


def test_a_bill_written_before_months_existed_is_for_its_own_month():
    db, vendor = _landlord({"bill_date": "2025-06-05", "taxable_amount_paise": 40_000_00, "tds_paise": 0})
    got = resolve_resident_tds(vendor, RENT, 20_000_00, "2025-06-28", FIRM, db, None, client_id=CLIENT)
    assert got.tds_paise == 6_000_00


def test_the_typed_register_adds_up_the_month_for_rent_and_the_year_for_the_rest():
    db = FakeDB()
    for i, (day, section) in enumerate([("2025-05-10", RENT), ("2025-06-02", RENT), ("2025-05-10", "194C")]):
        db.seed("tds_deductions", {"id": f"t{i}", "firm_id": FIRM, "client_id": CLIENT, "deductee_pan": PAN, "section": section,
                                   "transaction_date": day, "payment_amount_paise": 30_000_00, "tds_paise": 0,
                                   "purchase_bill_id": None, "purchase_payment_id": None, "vendor_id": None})
    rent = manual_register.prior_manual_aggregate(db, firm_id=FIRM, client_id=CLIENT, section=RENT, deductee_pan=PAN,
                                                  on=date(2025, 6, 20))
    assert rent == (30_000_00, 0), "only June's typed rent counts toward June"
    contract = manual_register.prior_manual_aggregate(db, firm_id=FIRM, client_id=CLIENT, section="194C", deductee_pan=PAN,
                                                      on=date(2025, 6, 20))
    assert contract == (30_000_00, 0), "s.194C still adds up the year"


def test_the_same_name_sentence_names_the_month_for_rent():
    assert manual_register.same_name_sentence(2, 60_000_00, 0, period="month").startswith("This month already holds")
    assert manual_register.same_name_sentence(2, 60_000_00, 0).startswith("This financial year already holds")


def _bill(**extra):
    from models.invoices import PurchaseBillIn
    return PurchaseBillIn(client_id=CLIENT, vendor_id=VENDOR, bill_date="2025-06-05",
                          lines=[{"description": "Rent", "rate_paise": 100, "service_catalogue_id": "s1"}], **extra)


def test_a_bill_names_both_months_or_neither_a_first_day_and_one_to_twelve():
    assert _bill().rent_month_from is None
    assert _bill(rent_month_from="2025-04-01", rent_month_count=3).rent_month_count == 3
    for bad, words in [({"rent_month_from": "2025-04-01"}, "both"), ({"rent_month_count": 2}, "both"),
                       ({"rent_month_from": "2025-04-15", "rent_month_count": 1}, "first day"),
                       ({"rent_month_from": "2025-04-01", "rent_month_count": 13}, "twelve"),
                       ({"rent_month_from": "2025-04-01", "rent_month_count": 0}, "twelve")]:
        with pytest.raises(ValidationError, match=words):
            _bill(**bad)


def test_the_bill_path_refuses_months_for_a_supplier_whose_section_is_not_rent():
    from services.purchase_bills.bill_tds import _refuse_rent_months_where_the_section_is_not_rent as refuse
    refuse(None, None, "year", "194C")
    refuse("2025-04-01", 3, "month", RENT)
    with pytest.raises(HTTPException) as e:
        refuse("2025-04-01", 3, "year", "194C")
    assert e.value.status_code == 422 and "s.194C" in e.value.detail
