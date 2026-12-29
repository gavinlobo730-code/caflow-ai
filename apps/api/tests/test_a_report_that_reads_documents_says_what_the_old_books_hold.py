"""A client brought over from Tally part-way through a year has its earlier months as ledger entries, with no invoice, bill or TDS row behind them
(POST-C-154). Every report that reads documents is right about what is here and was silent about those months, so an empty list read as "none" and a yearly TDS
limit was tested on part of the year (POST-A-945).

THE RULE, NOT ITS PLACES: whatever leaves out a document carried over as an opening balance leaves these out as well, so each module that does is either on
`SAYS` (it asks `carried_over_voucher_service`) or on `NEED_NOT` with the reason.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from services import carried_over_voucher_service as old
from services import document_register_service, form_3cd_service, gst_2b_reconciliation_service, itc_reversal_service, tds_deposit_closes_obligation
from services import tds_deposit_worksheet_service, tds_return_service, vendor_tds, vendor_tds_carried_in_service
from tests.e2e_harness import FakeDB

API = pathlib.Path(__file__).resolve().parent.parent
FIRM, CLIENT, OTHER, VENDOR = "firm-1", "client-1", "client-2", "vendor-1"
TDS_LEDGER, BANK = "tds-1", "bank-1"

SAYS = {
    "services/gst_return_service.py", "services/gst_2b_reconciliation_service.py", "services/itc_reversal_service.py", "services/itc_time_bar_service.py", "services/isd_books_service.py",
    "services/msme_43bh_service.py", "services/form_3cd_service.py", "services/customer_statement_service.py", "services/vendor_statement_service.py",
}
NEED_NOT = {
    "services/rcm_timing_service.py": "part of the GSTR-3B, which says it for the whole return",
    "services/nightly_exception_results_service.py": "pairs of bills entered twice HERE; an entry is no bill to pair",
    "services/self_invoice_clock_service.py": "bills recorded here that need the client's own invoice; an old purchase got its paper, if it needed one, in the old books",
    "services/purchase_history_service.py": "a suggestion for the next bill, which claims nothing about the year",
    "services/irn_worklist_service.py": "an old sale got its IRN, if it needed one, where it was invoiced: the reason a carried-over invoice is left out",
    "services/tds_nothing_withheld_service.py": "names suppliers it is sure of; the TDS screen lists every supplier the old books credited",
    "routers/sales_invoices.py": "the list of this client's own invoices",
}


def _voucher(db, day, base="Purchase", lines=(), party=None, client=CLIENT, total=118_000_00):
    entry = db.seed("journal_entries", {"firm_id": FIRM, "client_id": client, "entry_date": day, "source_type": "carried_over_voucher", "deleted_at": None})
    for account, debit, credit in lines:
        db.seed("journal_lines", {"journal_entry_id": entry["id"], "account_id": account, "debit_paise": debit, "credit_paise": credit})
    voucher = db.seed("carried_over_vouchers", {"firm_id": FIRM, "client_id": client, "voucher_date": day, "base_type": base, "journal_entry_id": entry["id"],
                                               "total_paise": total})
    if party:
        db.seed("carried_over_voucher_parties", {"firm_id": FIRM, "client_id": client, "voucher_id": voucher["id"], "vendor_id": party, "customer_id": None,
                                                 "voucher_date": day, "debit_paise": 0, "credit_paise": total})
    return voucher


@pytest.fixture
def db():
    made = FakeDB()
    made.seed("chart_of_accounts", {"id": TDS_LEDGER, "firm_id": FIRM, "client_id": CLIENT, "account_name": "TDS on Contractors", "account_type": "Liability"})
    made.seed("chart_of_accounts", {"id": BANK, "firm_id": FIRM, "client_id": CLIENT, "account_name": "Bank", "account_type": "Asset"})
    made.seed("vendors", {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Bharat Builders", "tds_applicable": True})
    return made


# ── the rule ─────────────────────────────────────────────────────────────────

def test_every_reader_that_leaves_out_a_carried_over_document_says_what_the_old_books_hold_or_why_not():
    found = {str(p.relative_to(API)) for folder in ("services", "routers") for p in (API / folder).glob("*.py")
             if re.search(r"\bwithout_carried_over\(", p.read_text(encoding="utf-8"))}
    assert found == SAYS | set(NEED_NOT), "a new reader of documents: does its answer say what the client's old books hold for the same time?"
    for module in SAYS:
        source = (API / module).read_text(encoding="utf-8")
        assert "carried_over_voucher_service" in source, module


# ── tax deducted in the old books ────────────────────────────────────────────

def test_the_tax_an_old_entry_put_in_a_tds_ledger_is_added_up_for_its_days_and_client(db):
    _voucher(db, "2026-05-10", lines=[(TDS_LEDGER, 0, 2_000_00), (BANK, 0, 98_000_00)])
    _voucher(db, "2026-06-30", base="Journal", lines=[(TDS_LEDGER, 0, 500_50)])
    _voucher(db, "2026-06-07", base="Payment", lines=[(TDS_LEDGER, 2_000_00, 0)])      # the tax being paid over
    _voucher(db, "2026-07-01", lines=[(TDS_LEDGER, 0, 9_00)])
    _voucher(db, "2026-05-11", lines=[(TDS_LEDGER, 0, 7_00)], client=OTHER)
    held = old.tds_deducted(db, FIRM, CLIENT, "2026-04-01", "2026-06-30")
    assert (held.entries, held.paise) == (2, 2_500_50)
    assert held.sentence("X.") == "2 entries of the client's old books put ₹2,500.50 of tax deducted in its TDS ledgers in this time. X."
    assert old.tds_deducted(db, FIRM, CLIENT, "2025-04-01", "2025-06-30").sentence("X.") is None


def test_an_entry_made_here_is_not_the_old_books(db):
    entry = db.seed("journal_entries", {"firm_id": FIRM, "client_id": CLIENT, "entry_date": "2026-05-10", "source_type": "purchase_bill", "deleted_at": None})
    db.seed("journal_lines", {"journal_entry_id": entry["id"], "account_id": TDS_LEDGER, "debit_paise": 0, "credit_paise": 100})
    _voucher(db, "2026-05-12", lines=[(BANK, 0, 100)])
    assert old.tds_deducted(db, FIRM, CLIENT, "2026-04-01", "2026-06-30").entries == 0


@pytest.mark.parametrize("build", [tds_return_service.tds_26q_from_books, tds_return_service.tds_27q_from_books, tds_return_service.tds_24q_from_books])
def test_each_quarterly_statement_says_it(db, build):
    asked = dict(tan="MUMA00001B", deductor_name="C", deductor_pan="AAACC1234D", deductor_address="Mumbai")
    assert build(db, FIRM, CLIENT, "2026-27", "Q1", **asked)["old_books_note"] is None
    _voucher(db, "2026-05-10", lines=[(TDS_LEDGER, 0, 2_000_00)])
    said = build(db, FIRM, CLIENT, "2026-27", "Q1", **asked)["old_books_note"]
    assert said.startswith("1 entry of the client's old books put ₹2,000.00 of tax deducted") and "None of it is on this statement" in said


def test_the_months_deposit_worksheet_says_it_and_the_month_is_not_closed_on_what_is_recorded_here(db):
    window = tds_deposit_worksheet_service.month_window(2026, 5)
    assert tds_deposit_worksheet_service.old_books_note(db, FIRM, CLIENT, window) is None
    _voucher(db, "2026-05-10", lines=[(TDS_LEDGER, 0, 2_000_00)])
    assert "not in this worksheet" in tds_deposit_worksheet_service.old_books_note(db, FIRM, CLIENT, window)

    from datetime import date
    month = dict(today=date(2026, 7, 1), due=date(2026, 6, 7), month_end=date(2026, 5, 31), what="May deposit", month_name="May", tax_paise=100, outstanding_paise=0,
                 salary_rows=False, paid_dates=[date(2026, 6, 5)], challans=[{"id": "c", "payment_date": "2026-06-05", "challan_no": "1"}], touched=True)
    assert tds_deposit_closes_obligation.decide_month(**month).filed_on == date(2026, 6, 5)
    left = tds_deposit_closes_obligation.decide_month(**month, old_books=True)
    assert left.filed_on is None and "deducted in the client's old books" in left.sentence


def test_clause_34_says_it(db):
    db.seed("client_statutory_identity", {"firm_id": FIRM, "client_id": CLIENT, "tan": "MUMA00001B"})
    _voucher(db, "2026-05-10", lines=[(TDS_LEDGER, 0, 2_000_00)])
    db.seed("tds_deductions", {"firm_id": FIRM, "client_id": CLIENT, "section": "194C", "transaction_date": "2026-06-10", "payment_amount_paise": 100_000_00,
                               "tds_paise": 1_000_00, "surcharge_paise": 0, "cess_paise": 0})
    _value, source = form_3cd_service._clause_34(db, FIRM, CLIENT, "2026-27")
    assert source.startswith("1 entry of the client's old books") and "NOT in this summary" in source


# ── a supplier's year ────────────────────────────────────────────────────────

def test_a_suppliers_yearly_limit_says_what_the_old_books_credited_after_the_day_that_is_recorded(db):
    _voucher(db, "2026-05-10", party=VENDOR, total=59_000_00)
    _voucher(db, "2026-07-10", party=VENDOR, total=11_800_00)
    vendor = {"id": VENDOR}

    def said(section="194C", up_to=None, client=CLIENT):
        return vendor_tds._old_books_sentence(db, FIRM, client, vendor, section, "2026-27", "2026-08-01", vendor_tds.Aggregate(carried_in_up_to=up_to))
    assert "₹70,800.00 (any GST included) up to 10 Jul 2026, which is NOT in that total" in said()
    assert "₹11,800.00" in said(up_to="2026-06-30") and said(up_to="2026-07-10") == ""
    assert said(section="194I") == "" and said(client=None) == "", "rent is tested month by month"


def test_the_tds_screen_lists_the_suppliers_with_nothing_recorded_for_them(db):
    db.seed("vendors", {"id": "v2", "firm_id": FIRM, "client_id": CLIENT, "name": "Asha Stores", "tds_applicable": False})
    _voucher(db, "2026-05-10", party=VENDOR, total=59_000_00)
    _voucher(db, "2026-05-11", party="v2", total=90_000_00)
    _voucher(db, "2025-05-11", party="v2", total=1)
    listed = vendor_tds_carried_in_service.suppliers_of_the_old_books(db, FIRM, CLIENT, "2026-27")
    assert [(s["vendor_name"], s["credited_paise"], s["marked_for_tds"]) for s in listed] == [("Bharat Builders", 59_000_00, True), ("Asha Stores", 90_000_00, False)]
    db.seed("vendor_tds_carried_in", {"firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "financial_year": "2026-27", "up_to": "2026-06-30"})
    assert [s["vendor_name"] for s in vendor_tds_carried_in_service.suppliers_of_the_old_books(db, FIRM, CLIENT, "2026-27")] == ["Asha Stores"]


# ── purchases with no bill here ──────────────────────────────────────────────

def test_a_months_gstr2b_match_says_which_suppliers_invoices_have_no_bill_to_meet(db):
    assert gst_2b_reconciliation_service.read_reconciliation(db, firm_id=FIRM, client_id=CLIENT, period="052026")["old_books_note"] is None
    _voucher(db, "2026-05-10")
    said = gst_2b_reconciliation_service.read_reconciliation(db, firm_id=FIRM, client_id=CLIENT, period="052026")["old_books_note"]
    assert said.startswith("1 purchase voucher of this time came from the client's old books and is not a bill here.") and "missing in the books" in said


def test_the_180_day_check_says_it_of_purchases_that_old_and_of_one_client_only(db):
    _voucher(db, "2026-01-16")
    assert itc_reversal_service.rule37_report(db, FIRM, CLIENT, as_of="2026-07-15")["old_books_note"] is None, "the 180th day itself"
    assert "within 180 days is not worked out" in itc_reversal_service.rule37_report(db, FIRM, CLIENT, as_of="2026-07-16")["old_books_note"]
    assert itc_reversal_service.rule37_report(db, FIRM, None, as_of="2026-07-16")["old_books_note"] is None


@pytest.mark.parametrize("kind,base,noun", [("sales", "Sales", "sales vouchers"), ("purchases", "Purchase", "purchase vouchers")])
def test_a_register_says_what_it_does_not_list(db, kind, base, noun):
    assert document_register_service._old_books(db, FIRM, CLIENT, kind, "2026-04-01", "2027-03-31") == ""
    _voucher(db, "2026-05-10", base=base)
    _voucher(db, "2026-05-11", base=base)
    assert f"the 2 {noun} of the year that came from the client's old books" in document_register_service._old_books(db, FIRM, CLIENT, kind, "2026-04-01", "2027-03-31")
    assert document_register_service._old_books(None, FIRM, CLIENT, kind, "2026-04-01", "2027-03-31") == ""
