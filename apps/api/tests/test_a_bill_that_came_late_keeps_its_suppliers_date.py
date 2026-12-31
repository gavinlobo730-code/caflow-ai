"""A bill that arrives after its month's GSTR-3B is filed is booked on a later day and keeps the date on the supplier's invoice (POST-A-964, migration 975).

WHAT WAS WRONG. A purchase bill had one date. An invoice of 28 June that came on 25 July, after June's GSTR-3B, could be entered only under a false one, and a false date is wrong in
the match against GSTR-2B, in the 180 days of rule 37 and in the 45 days of the MSMED Act. CGST Act section 16(4) gives until "the thirtieth day of November following the end of
financial year to which such invoice or debit note pertains", or the annual return if that is earlier.

THE RULES UNDER TEST
    * the refusal on a filed month says what to do, and the same bill with a later day in the books is taken;
    * the journal, the TDS year and the GSTR-3B that claims the credit are the day in the books; the match against GSTR-2B, the 180 days, the due date and the search for a second
      copy are the supplier's day, and a return that claims a late bill counts what the earlier month's GSTR-2B says of it;
    * a credit whose time had ended is refused while the bill claims it, and taken as a cost once it does not;
    * a draft found after its month was filed can be moved to an open day; a received bill cannot;
    * a rent bill that came late and names no month is for its invoice's month (section 194-I is tested on each month's rent).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.purchase_bills as pb
from services.purchase_bills import bill_creation, bill_dates, bill_likeness
from tests import seams
import services.gst_2b_reconciliation_service as recon
import services.gst_amendment_service as amendments
import services.gst_return_service as returns
import services.gstr9_service as gstr9
import services.itc_reversal_service as reversal
import services.itc_time_bar_service as radar
import services.late_credit_service as late_credit
import services.msme_43bh_service as msme
import services.period_lock_service as lock
from domain.purchases import supplier_date as rule
from models.invoices import PurchaseBillIn, PurchaseBillLineIn, PurchaseBillUpdateIn
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT = "FIRM-LATE", "CLI-LATE"
OURS, SUPPLIER = "27AAAAA0000A1Z2", "27AAACB1234B1ZM"
CA = {"id": "U1", "auth_user_id": "AUTH-1", "email": "ca@t.in", "firm_id": FIRM, "role": "Partner", "permission_overrides": None}
JUNE, JULY = "2025-06-28", "2025-07-25"
ACT = Path(__file__).resolve().parents[3] / "docs/compliance/sources/gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt"


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.test")
    wire_e2e(monkeypatch, d, [pb, lock, recon, amendments, returns, reversal, radar, msme])
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": OURS, "state_code": "27", "entity_type": "Private Limited"})
    d.seed("vendors", {"id": "V", "firm_id": FIRM, "client_id": CLIENT, "name": "Sharma Traders", "gstin": SUPPLIER, "state_code": "27", "credit_days": 30, "is_active": True,
                       "tds_applicable": False})
    d.seed("service_catalogue", {"id": "SVC", "firm_id": FIRM, "client_id": CLIENT, "name": "Steel", "kind": "service"})
    seed_standard_coa(d, FIRM, CLIENT)
    return d


def _filed(db, kind="GSTR-3B", first="2025-06-01", last="2025-06-30", on="2025-07-20"):
    db.seed("filings", {"firm_id": FIRM, "client_id": CLIENT, "filing_type": kind, "period_start": first, "period_end": last, "filed_date": on, "status": "filed", "deleted_at": None})


def _in(day, supplier_day=None, *, no="INV-77", vendor="V", itc=True, **extra):
    return PurchaseBillIn(client_id=CLIENT, vendor_id=vendor, bill_no=no, bill_date=day, supplier_invoice_date=supplier_day, **extra, lines=[PurchaseBillLineIn(
        service_catalogue_id="SVC", description="Steel", hsn_sac="7214", quantity=1, rate_paise=1_00_000_00, gst_rate_percent=18.0, itc_eligible=itc,
        blocked_credit_reason=None if itc else "other")])


def _create(*args, **kwargs):
    return bill_creation.create_purchase_bill(_in(*args, **kwargs), CA)["data"]


def _receive(bill):
    return pb.receive_purchase_bill(bill["id"], CA)["data"]


def _refusal(call, *args, **kwargs):
    with pytest.raises(HTTPException) as e:
        call(*args, **kwargs)
    assert e.value.status_code == 422, e.value.detail
    return str(e.value.detail)


# ── the rule ─────────────────────────────────────────────────────────────────────────────

def test_the_act_gives_the_time_this_rests_on():
    text = " ".join(ACT.read_text(encoding="utf-8").split())
    assert "[thirtieth day of November] following the end of financial year to which such invoice or" in text
    assert "note pertains or furnishing of the relevant annual return, whichever is earlier" in text
    assert "within a period of one hundred and eighty days from the date of issue of invoice by the supplier" in text


def test_the_second_date_is_kept_only_where_it_is_an_earlier_one():
    assert rule.settled(JUNE, JULY) == JUNE and rule.settled(JULY, JULY) is None and rule.settled(None, JULY) is None and rule.settled("", JULY) is None
    assert rule.document_day({"bill_date": JULY, "supplier_invoice_date": JUNE}) == JUNE and rule.document_day({"bill_date": JULY}) == JULY and rule.document_day({}) is None
    assert rule.problem(JUNE, JULY) is None
    assert rule.problem("2025-07-26", JULY) == ("The supplier's invoice is dated 26 Jul 2025, after the day in the books, 25 Jul 2025. A bill enters the books on or after the day of "
                                               "its invoice.")


def test_a_bill_of_another_year_is_told_that_the_cost_falls_in_the_later_one():
    window = rule.credit_window("2025-03-28", "2025-04-25", annual_returns_filed={})
    assert window["closes_on"] == "2025-11-30"
    said = rule.late_note("2025-03-28", "2025-04-25", window)
    assert "The cost falls in 2025-26, though the invoice is of 2024-25." in said
    # The month's GSTR-3B is filed after 30 November, so November is too late to book it in unless that return can still be filed in time.
    assert "The time to take this credit ends on 30 Nov 2025" in rule.late_note("2025-03-28", "2025-11-20", rule.credit_window("2025-03-28", "2025-11-20", annual_returns_filed={}))
    assert "ends on" not in rule.late_note("2025-03-28", "2025-10-20", rule.credit_window("2025-03-28", "2025-10-20", annual_returns_filed={}))


# ── the door ─────────────────────────────────────────────────────────────────────────────

def test_a_junes_bill_is_refused_with_what_to_do_and_taken_in_july(db):
    _filed(db)
    said = _refusal(_create, JUNE)
    assert said.startswith("GSTR-3B covering this date was filed on 20 Jul 2025") and "give a later day as the date in the books" in said
    bill = _create(JULY, JUNE)
    assert (bill["bill_date"], bill["supplier_invoice_date"]) == (JULY, JUNE)
    assert bill["late_note"].startswith("This bill is in the books on 25 Jul 2025 and its invoice is dated 28 Jun 2025.")
    assert bill["due_date"] == "2025-07-28", "the supplier's thirty days run from their invoice"
    _receive(bill)
    entry = next(e for e in db.rows("journal_entries") if e.get("source_id") == bill["id"])
    assert entry["entry_date"] == JULY, "the books are on the day it was booked"


def test_a_bill_on_its_own_day_stores_no_second_date_and_says_nothing(db):
    bill = _create(JULY, JULY)
    assert bill["supplier_invoice_date"] is None and "late_note" not in bill


def test_a_suppliers_date_after_the_books_is_refused(db):
    assert "after the day in the books" in _refusal(_create, JUNE, JULY)


def test_a_credit_whose_time_had_ended_is_refused_until_it_is_a_cost(db):
    said = _refusal(_create, "2026-12-05", "2025-03-28")
    assert "could be taken until 30 Nov 2025" in said and "Mark the tax on its lines as not claimable" in said
    bill = _create("2026-12-05", "2025-03-28", itc=False)
    assert bill["ineligible_itc_cgst_paise"] == bill["cgst_paise"] > 0


def test_the_annual_return_ends_the_time_early(db):
    db.seed("gstr1_returns", {"firm_id": FIRM, "client_id": CLIENT, "return_type": "gstr9", "status": "submitted", "financial_year": "2024-25", "period": "2024-25", "submitted_at": "2025-08-01T06:00:00+00:00",
                              "gstin": OURS})
    assert "could be taken until 01 Aug 2025" in _refusal(_create, "2025-09-10", "2025-03-28")


# ── an edit ──────────────────────────────────────────────────────────────────────────────

def test_a_draft_found_after_its_month_was_filed_is_moved_and_a_received_bill_is_not(db):
    draft, received = _create(JUNE), _create(JUNE, no="INV-78")
    _receive(received)
    _filed(db)
    assert "give a later day as the date in the books" in _refusal(pb.receive_purchase_bill, draft["id"], CA)
    out = pb.update_purchase_bill(draft["id"], PurchaseBillUpdateIn(bill_date=JULY, supplier_invoice_date=JUNE), CA)["data"]
    assert (out["bill_date"], out["supplier_invoice_date"]) == (JULY, JUNE)
    _receive(draft)
    with pytest.raises(HTTPException) as e:
        pb.update_purchase_bill(received["id"], PurchaseBillUpdateIn(bill_date=JULY, supplier_invoice_date=JUNE), CA)
    assert e.value.status_code == 422


def test_a_draft_taken_back_to_its_invoices_day_is_not_late_any_more(db):
    draft = _create(JULY, JUNE)
    pb.update_purchase_bill(draft["id"], PurchaseBillUpdateIn(bill_date=JUNE), CA)
    assert db.rows("purchase_bills")[0]["supplier_invoice_date"] is None
    pb.update_purchase_bill(draft["id"], PurchaseBillUpdateIn(bill_date=JULY, supplier_invoice_date=JUNE), CA)
    pb.update_purchase_bill(draft["id"], PurchaseBillUpdateIn(supplier_invoice_date=None), CA)
    row = db.rows("purchase_bills")[0]
    assert (row["bill_date"], row["supplier_invoice_date"]) == (JULY, None)


# ── what reads it ────────────────────────────────────────────────────────────────────────

def _gstr2b(period, day, no="INV-77", available="Y"):
    return {"data": {"gstin": OURS, "rtnprd": period, "gendt": "14-07-2025", "docdata": {"b2b": [{"ctin": SUPPLIER, "trdnm": "Sharma", "supfildt": "10-07-2025", "inv": [
        {"inum": no, "dt": day, "val": 118000.0, "itcavl": available, "items": [{"num": 1, "rt": 18.0, "txval": 100000.0, "cgst": 9000.0, "sgst": 9000.0, "igst": 0}]}]}]}}}


def test_the_match_is_with_the_invoices_month_and_the_credit_is_in_the_months_return_it_was_booked_in(db):
    _filed(db)
    bill = _create(JULY, JUNE)
    _receive(bill)
    db.rows("purchase_bills")[0]["created_at"] = "2025-07-25T06:00:00+00:00"
    june = recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period="062025", raw=_gstr2b("062025", "28-06-2025"))
    july = recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period="072025", raw=_gstr2b("072025", "05-07-2025", no="OTHER"))
    assert june["summary"]["matched_count"] == 1 and june["summary"]["missing_in_2b_count"] == 0
    assert july["summary"]["missing_in_2b_count"] == 0, "July's GSTR-2B never carries a June invoice, and that is not the supplier's default"

    built = returns.gstr3b_from_books(db, FIRM, CLIENT, "072025", OURS)
    assert built["itc_claimed_paise"] == 18_000_00, "claimed in July, on what June's GSTR-2B says"
    assert built["late_bills"] == [{"bill_id": bill["id"], "bill_no": "INV-77", "supplier": "Sharma Traders", "invoice_date": JUNE, "booked_on": JULY, "credit_paise": 18_000_00,
                                    "credit_time_over": False, "credit_until": "2026-11-30"}]
    assert returns.gstr3b_from_books(db, FIRM, CLIENT, "062025", OURS)["itc_claimed_paise"] == 0


def test_what_junes_gstr2b_bars_is_withheld_in_july_and_not_listed_twice(db):
    _filed(db)
    _receive(_create(JULY, JUNE))
    db.rows("purchase_bills")[0]["created_at"] = "2025-07-25T06:00:00+00:00"
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period="062025", raw=_gstr2b("062025", "28-06-2025", available="N"))
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period="072025", raw=_gstr2b("072025", "05-07-2025", no="OTHER"))
    built = returns.gstr3b_from_books(db, FIRM, CLIENT, "072025", OURS)
    assert built["itc_claimed_paise"] == 0


def test_the_180_days_run_from_the_invoice(db):
    _filed(db)
    _receive(_create(JULY, JUNE))
    # 181 days from 28 June, 154 from 25 July.
    out = reversal.rule37_report(db, FIRM, CLIENT, as_of="2025-12-26")
    assert [(r["bill_no"], r["bill_date"]) for r in out["bills"]] == [("INV-77", JUNE)]


def test_the_same_invoice_is_seen_whichever_day_it_was_booked_on(db):
    _create(JULY, JUNE)
    found = bill_likeness._near_duplicates(db, CLIENT, "V", bill_no="77", bill_date=JUNE, total_paise=1_18_000_00)
    assert len(found) == 1


def test_the_clock_of_the_msmed_act_runs_from_the_invoice_and_the_year_is_the_books(db):
    db.rows("vendors")[0].update({"msme_status": "micro"})
    _receive(_create("2025-04-10", "2025-03-20"))
    assert msme.for_financial_year(db, FIRM, CLIENT, "2024-25")["disallowed_paise"] == 0
    out = msme.for_financial_year(db, FIRM, CLIENT, "2025-26")
    assert out["disallowed_paise"] == 1_00_000_00, "the expense is the books' year's"
    assert out["bills"][0]["due_by"] == "2025-04-04", "fifteen days from the invoice"


def test_a_late_rent_bill_is_for_its_invoices_month(db):
    db.seed("vendors", {"id": "L", "firm_id": FIRM, "client_id": CLIENT, "name": "Landlord", "state_code": "27", "pan": "AAAPL1234C", "is_active": True, "tds_applicable": True,
                        "tds_section": "194I(B)", "payee_type": "individual", "residential_status": "resident", "tds_rate_bps": 1000})
    late = _create("2025-07-25", "2025-06-30", no="RENT-6", vendor="L")
    assert (late["rent_month_from"], late["rent_month_count"]) == ("2025-06-01", 1)
    on_time = _create("2025-07-25", no="RENT-7", vendor="L")
    assert on_time["rent_month_from"] is None


def test_the_annual_return_is_told_what_the_books_hold_of_the_other_year(db):
    _receive(_create("2025-04-10", "2025-03-20", no="MARCH"))
    _receive(_create("2025-07-25", "2025-06-28", no="SAME-YEAR"))
    _receive(_create("2025-04-12", no="ON-TIME"))
    said = late_credit.beside_the_figures(db, FIRM, CLIENT, "2025-26", OURS)
    assert said == {"itc_of_preceding_fy": "The books hold 1 bill of 2024-25 booked in 2025-26, with credit of CGST ₹9,000.00, SGST ₹9,000.00."}
    after = "The books hold 1 bill of 2024-25 booked in 2025-26, with credit of CGST ₹9,000.00, SGST ₹9,000.00."
    assert late_credit.beside_the_figures(db, FIRM, CLIENT, "2024-25", OURS) == {"itc_availed_next_fy": after, "itc_of_year_availed_next_fy": after}
    rows = {r["key"]: r for r in gstr9.figure_rows("2025-26", None, None, said)}
    assert rows["itc_of_preceding_fy"]["books_say"] == said["itc_of_preceding_fy"] and "books_say" not in rows["itc_inputs"]


def test_a_draft_made_from_a_document_of_a_filed_month_is_booked_today(db, monkeypatch):
    _filed(db)
    seams.put(monkeypatch, "purchase_bills", "ist_today", lambda: date(2025, 7, 25))
    assert bill_dates._dated_for_the_books(FIRM, CLIENT, JUNE) == {"bill_date": JULY, "supplier_invoice_date": JUNE}
    assert bill_dates._dated_for_the_books(FIRM, CLIENT, "2025-07-02") == {"bill_date": "2025-07-02"}
    assert bill_dates._dated_for_the_books(FIRM, CLIENT, "") == {"bill_date": ""}
