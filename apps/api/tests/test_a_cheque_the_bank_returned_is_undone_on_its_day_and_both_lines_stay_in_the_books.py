"""A cheque the bank returned unpaid (POST-B-234, migration 875; the owner's decision of 30-11-2026).

A returned cheque moved the bank twice, so undoing its receipt is not enough: the statement has a line in and a line out, and each has to be
in the books against an entry. Held here, through the real receipt, payment and bank posting services over the in-memory database:
  * from the receipt or the payment: undone on the day of the return, its invoices or bills owed again, the row saying the day and why;
  * from the bank line: the cheque picked, undone on the line's day, and the line tied to the entry that undid it, with nothing posted twice;
  * a cheque banked straight from a statement line, with no receipt behind it: its entry reversed, its invoice owed again, the line kept;
  * either of the two lines can be tied after the fact, for a returned cheque and for no other reversed entry;
  * every refusal writes nothing, and a line whose receipt was reversed as a mistake can be put back in the queue, which it could not be.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import services.bank_posting_service as bps
import services.bank_split_service as bss
import services.cheque_return_service as crs
import services.phase2_journal_service as pjs
import services.receipt_service as rs
import services.reversal_service as revs
from domain.banking import cheque_return as rule
from services import bank_tie_service as ties
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa

FIRM, CLIENT = "FIRM-A", "CLI"
ACTOR = {"id": "u-int", "auth_user_id": "u-auth", "firm_id": FIRM}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [bps, bss, crs, pjs, rs, revs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr("services.audit_service.log_event", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(crs, "ist_today", lambda: date(2025, 7, 31))
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": "27AAAAA0000A1Z2", "financial_year_start": "2025-04-01"})
    d.coa = seed_standard_coa(d, FIRM, CLIENT)
    d.seed("chart_of_accounts", {"id": "ACC-CHG", "firm_id": FIRM, "client_id": CLIENT, "system_account_key": None,
                                 "account_name": "Bank Charges", "account_type": "Expense", "is_active": True})
    d.seed("customers", {"id": "CU", "firm_id": FIRM, "client_id": CLIENT, "name": "Asha Stores", "is_active": True})
    d.seed("vendors", {"id": "VE", "firm_id": FIRM, "client_id": CLIENT, "name": "Ravi Traders", "is_active": True})
    d.seed("bank_accounts", {"id": "BA", "firm_id": FIRM, "client_id": CLIENT, "coa_account_id": d.coa["bank"], "currency": "INR",
                             "bank_name": "Demo Bank", "is_active": True})
    d.seed("bank_statements", {"id": "ST", "firm_id": FIRM, "client_id": CLIENT, "bank_account_id": "BA"})
    d.seed("client_sales_invoices", {"id": "INV", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "CU", "invoice_no": "S-1",
                                     "invoice_date": "2025-06-01", "total_paise": 1_00_000_00, "paid_paise": 0, "credited_paise": 0,
                                     "debit_note_paise": 0, "status": "issued", "currency": "INR", "deleted_at": None})
    d.seed("purchase_bills", {"id": "BILL", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "VE", "bill_no": "P-1",
                              "bill_date": "2025-06-01", "total_paise": 50_000_00, "net_payable_paise": 50_000_00, "paid_paise": 0,
                              "debited_paise": 0, "credit_note_paise": 0, "status": "received", "currency": "INR", "deleted_at": None})
    return d


def _receipt(db, *, mode="cheque", tds=10_000_00, amount=90_000_00, day="2025-06-10"):
    return rs.create_receipt_core(FIRM, {
        "client_id": CLIENT, "customer_id": "CU", "receipt_date": day, "amount_paise": amount, "tds_paise": tds, "payment_mode": mode,
        "reference_no": "000123", "bank_account_id": "BA", "allocations": [{"sales_invoice_id": "INV", "allocated_paise": amount + tds}]},
        ACTOR, db)


def _line(db, tid, *, out=0, into=0, day="2025-06-12", **more):
    return db.seed("bank_transactions", {"id": tid, "firm_id": FIRM, "client_id": CLIENT, "statement_id": "ST", "transaction_date": day,
                                         "description": f"CHQ {tid}", "debit_paise": out, "credit_paise": into, "match_status": "unmatched",
                                         "posted_journal_id": None, "matched_entity_type": None, "matched_entity_id": None,
                                         "category": None, "cheque_returned_on": None, **more})


def _row(db, table, rid):
    return next(r for r in db.rows(table) if r["id"] == rid)


def _moved(db, account) -> int:
    return sum(int(l.get("debit_paise") or 0) - int(l.get("credit_paise") or 0) for l in db.rows("journal_lines")
               if l.get("account_id") == account)


def test_from_the_receipt_the_invoice_is_owed_again_and_the_receipt_says_the_day_and_why(db):
    r = _receipt(db)
    assert _row(db, "client_sales_invoices", "INV")["paid_paise"] == 1_00_000_00
    out = crs.return_document(db, FIRM, crs.RECEIPT, r["id"], returned_on="2025-06-12", reason=" Funds  insufficient ", actor=ACTOR)
    inv, rec = _row(db, "client_sales_invoices", "INV"), _row(db, "receipts", r["id"])
    assert inv["paid_paise"] == 0 and inv["status"] == "issued"
    assert (rec["is_reversed"], rec["cheque_returned_on"], rec["cheque_return_reason"]) == (True, "2025-06-12", "Funds insufficient")
    undoing = _row(db, "journal_entries", out["reversal_journal_id"])
    assert undoing["entry_date"] == "2025-06-12" and undoing["reversal_of"] == out["journal_reversed"]
    assert undoing["narration"].startswith("Cheque returned unpaid: receipt") and "Funds insufficient" in undoing["narration"]
    assert _moved(db, db.coa["bank"]) == 0
    assert out["charge_journal_id"] is None


def test_the_banks_charge_is_booked_whole_to_bank_charges_when_it_is_given(db):
    r = _receipt(db)
    out = crs.return_document(db, FIRM, crs.RECEIPT, r["id"], returned_on="2025-06-12", reason=None, charge_paise=590_00, actor=ACTOR)
    assert _moved(db, "ACC-CHG") == 590_00 and _moved(db, db.coa["bank"]) == -590_00
    assert _row(db, "journal_entries", out["charge_journal_id"])["entry_type"] == "Payment"


def test_a_chart_with_no_bank_charges_ledger_is_said_before_anything_is_undone(db):
    r = _receipt(db)
    db.rows("chart_of_accounts").remove(_row(db, "chart_of_accounts", "ACC-CHG"))
    with pytest.raises(HTTPException) as e:
        crs.return_document(db, FIRM, crs.RECEIPT, r["id"], returned_on="2025-06-12", reason=None, charge_paise=590_00, actor=ACTOR)
    assert e.value.status_code == 422 and "no Bank Charges ledger" in e.value.detail
    assert not _row(db, "receipts", r["id"]).get("is_reversed")


@pytest.mark.parametrize("mode, on, says", [
    ("upi", "2025-06-12", "recorded as UPI, not as a cheque"),
    ("cash", "2025-06-12", "recorded as cash, not as a cheque"),
    ("cheque", "2025-06-09", "before the receipt of 10 Jun 2025"),
    ("cheque", "2025-08-01", "has not come yet"),
])
def test_what_cannot_be_a_returned_cheque_is_refused_and_nothing_is_undone(db, mode, on, says):
    r = _receipt(db, mode=mode)
    with pytest.raises(HTTPException) as e:
        crs.return_document(db, FIRM, crs.RECEIPT, r["id"], returned_on=on, reason=None, actor=ACTOR)
    assert e.value.status_code == 422 and says in e.value.detail
    assert _row(db, "client_sales_invoices", "INV")["paid_paise"] == 1_00_000_00


def test_a_cheque_is_returned_once_and_a_reversed_receipt_is_not_a_returned_one(db):
    r = _receipt(db)
    crs.return_document(db, FIRM, crs.RECEIPT, r["id"], returned_on="2025-06-12", reason=None, actor=ACTOR)
    with pytest.raises(HTTPException) as e:
        crs.return_document(db, FIRM, crs.RECEIPT, r["id"], returned_on="2025-06-13", reason=None, actor=ACTOR)
    assert "already recorded as a returned cheque" in e.value.detail
    r2 = _receipt(db)
    revs.reverse_receipt(db, FIRM, r2["id"], "2025-06-12", actor=ACTOR)
    assert _row(db, "receipts", r2["id"])["cheque_returned_on"] is None
    with pytest.raises(HTTPException) as e:
        crs.return_document(db, FIRM, crs.RECEIPT, r2["id"], returned_on="2025-06-13", reason=None, actor=ACTOR)
    assert "already been reversed" in e.value.detail


def test_from_the_bank_line_the_cheque_is_offered_undone_and_the_line_is_tied_to_the_entry_that_undid_it(db):
    r = _receipt(db)
    _line(db, "IN", into=90_000_00, day="2025-06-11")
    ties.tie(db, FIRM, "IN", _row(db, "receipts", r["id"])["journal_entry_id"], ACTOR)
    _line(db, "OUT", out=90_000_00)
    offered = crs.candidates(db, FIRM, "OUT")
    assert [(c["kind"], c["id"], c["party"], c["reference_no"]) for c in offered["cheques"]] == [("receipt", r["id"], "Asha Stores", "000123")]
    before = len(db.rows("journal_entries"))
    out = crs.return_from_line(db, FIRM, "OUT", kind="receipt", document_id=r["id"], reason="Refer to drawer", actor=ACTOR)
    assert len(db.rows("journal_entries")) == before + 1, "the line posted an entry of its own"
    line = _row(db, "bank_transactions", "OUT")
    assert line["match_status"] == "posted" and line["posted_journal_id"] == out["reversal_journal_id"]
    assert _row(db, "receipts", r["id"])["cheque_returned_on"] == "2025-06-12"
    assert _row(db, "bank_transactions", "IN")["match_status"] == "posted", "the money did come in, and its line stays"
    assert crs.candidates.__doc__


def test_a_cheque_issued_that_came_back_is_the_mirror(db):
    from services import purchase_payment_service as pps
    p = pps.create_payment_core(FIRM, {"client_id": CLIENT, "vendor_id": "VE", "payment_date": "2025-06-10", "amount_paise": 50_000_00,
                                       "payment_mode": "cheque", "reference_no": "77", "bank_account_id": "BA",
                                       "allocations": [{"purchase_bill_id": "BILL", "allocated_paise": 50_000_00}]}, ACTOR, db)
    _line(db, "BACK", into=50_000_00)
    assert [c["kind"] for c in crs.candidates(db, FIRM, "BACK")["cheques"]] == ["payment"]
    crs.return_from_line(db, FIRM, "BACK", kind="payment", document_id=p["id"], reason=None, actor=ACTOR)
    assert _row(db, "purchase_bills", "BILL")["paid_paise"] == 0
    assert _row(db, "purchase_payments", p["id"])["cheque_returned_on"] == "2025-06-12"
    assert _moved(db, db.coa["bank"]) == 0


def test_a_receipt_banked_in_another_account_is_not_this_lines_cheque(db):
    db.seed("chart_of_accounts", {"id": "ACC-B2", "firm_id": FIRM, "client_id": CLIENT, "system_account_key": None,
                                  "account_name": "Second Bank", "account_type": "Asset", "is_active": True})
    db.seed("bank_accounts", {"id": "BA2", "firm_id": FIRM, "client_id": CLIENT, "coa_account_id": "ACC-B2", "currency": "INR",
                              "bank_name": "Second", "is_active": True})
    db.seed("bank_statements", {"id": "ST2", "firm_id": FIRM, "client_id": CLIENT, "bank_account_id": "BA2"})
    r = _receipt(db)
    _line(db, "OUT", out=90_000_00, statement_id="ST2")
    with pytest.raises(HTTPException) as e:
        crs.return_from_line(db, FIRM, "OUT", kind="receipt", document_id=r["id"], reason=None, actor=ACTOR)
    assert e.value.status_code == 422 and "did not move this bank account" in e.value.detail
    assert not _row(db, "receipts", r["id"]).get("is_reversed")


def _bank_a_cheque_from_its_line(db):
    """A line passed before 30-12-2026: matched to one invoice, it raised that invoice's paid figure by its own entry and made no receipt (POST-A-970). Such lines stay."""
    _line(db, "IN", into=1_00_000_00, day="2025-06-10", category="Customer Payment")
    bps.bank_posting_service.post(db, FIRM, "IN", bank_account_id=db.coa["bank"], actor_id="u-int")
    _row(db, "bank_transactions", "IN").update({"matched_entity_type": "sales_invoice", "matched_entity_id": "INV"})
    _row(db, "client_sales_invoices", "INV").update({"paid_paise": 1_00_000_00, "status": "partially_paid"})
    assert _row(db, "client_sales_invoices", "INV")["paid_paise"] == 1_00_000_00


def test_a_cheque_banked_from_a_statement_line_is_returned_and_the_line_stays_in_the_books(db):
    _bank_a_cheque_from_its_line(db)
    _line(db, "OUT", out=1_00_000_00)
    offered = crs.candidates(db, FIRM, "OUT")["cheques"]
    assert [(c["kind"], c["id"]) for c in offered] == [("bank_line", "IN")]
    crs.return_from_line(db, FIRM, "OUT", kind="bank_line", document_id="IN", reason=None, actor=ACTOR)
    came_in = _row(db, "bank_transactions", "IN")
    assert (came_in["match_status"], came_in["cheque_returned_on"]) == ("posted", "2025-06-12")
    assert _row(db, "client_sales_invoices", "INV")["paid_paise"] == 0
    assert _moved(db, db.coa["bank"]) == 0
    # Undoing the first line now is refused while the second is tied; released afterwards without giving the invoice back twice.
    _row(db, "client_sales_invoices", "INV")["paid_paise"] = 30_000_00
    with pytest.raises(HTTPException) as e:
        bps.bank_posting_service.undo(db, FIRM, "IN", actor_id="u-int")
    assert e.value.status_code == 409 and "The bank returned this cheque" in e.value.detail and "12 Jun 2025" in e.value.detail
    bps.bank_posting_service.undo(db, FIRM, "OUT", actor_id="u-int")
    entries = len(db.rows("journal_entries"))
    bps.bank_posting_service.undo(db, FIRM, "IN", actor_id="u-int")
    assert len(db.rows("journal_entries")) == entries, "the entry was reversed a second time"
    assert _row(db, "client_sales_invoices", "INV")["paid_paise"] == 30_000_00, "a later receipt was given back"
    assert _row(db, "bank_transactions", "IN")["match_status"] == "unmatched"


@pytest.mark.parametrize("gst", [{"gst_rate_bps": 1800}, {"gst_by_leg": True}])
def test_a_line_passed_with_gst_in_it_is_not_undone_because_the_supply_was_not(db, gst):
    """The line is the document its GST is declared from: undoing its entry would take the tax out of the ledger and leave it on the return."""
    _bank_a_cheque_from_its_line(db)
    _row(db, "bank_transactions", "IN").update(gst)
    _line(db, "OUT", out=1_00_000_00)
    entries = len(db.rows("journal_entries"))
    with pytest.raises(HTTPException) as e:
        crs.return_from_line(db, FIRM, "OUT", kind="bank_line", document_id="IN", reason=None, actor=ACTOR)
    assert e.value.status_code == 422 and "does not undo the supply" in e.value.detail
    assert len(db.rows("journal_entries")) == entries and not _row(db, "bank_transactions", "IN").get("cheque_returned_on")
    _row(db, "bank_transactions", "IN").update({"gst_rate_bps": 0, "gst_by_leg": False})
    crs.return_from_line(db, FIRM, "OUT", kind="bank_line", document_id="IN", reason=None, actor=ACTOR)


def test_both_lines_can_be_tied_after_the_fact_and_a_receipt_reversed_as_a_mistake_offers_neither(db):
    r = _receipt(db)
    crs.return_document(db, FIRM, crs.RECEIPT, r["id"], returned_on="2025-06-12", reason=None, actor=ACTOR)
    _line(db, "IN", into=90_000_00, day="2025-06-11")
    _line(db, "OUT", out=90_000_00)
    first, second = ties.candidates(db, FIRM, "IN")["entries"], ties.candidates(db, FIRM, "OUT")["entries"]
    assert [e["cheque_returned"] for e in first] == [True] and [e["cheque_returned"] for e in second] == [True]
    ties.tie(db, FIRM, "IN", first[0]["journal_entry_id"], ACTOR)
    ties.tie(db, FIRM, "OUT", second[0]["journal_entry_id"], ACTOR)
    assert {t["match_status"] for t in db.rows("bank_transactions")} == {"posted"}


def test_the_entries_of_a_receipt_reversed_as_a_mistake_are_still_not_the_banks(db):
    r = _receipt(db)
    out = revs.reverse_receipt(db, FIRM, r["id"], "2025-06-12", actor=ACTOR)
    _line(db, "OUT", out=90_000_00)
    assert ties.candidates(db, FIRM, "OUT")["entries"] == []
    with pytest.raises(HTTPException) as e:
        ties.tie(db, FIRM, "OUT", out["reversal_journal_id"], ACTOR)
    assert "undid another entry" in e.value.detail


def test_a_line_whose_receipt_was_reversed_goes_back_to_the_queue(db):
    """The receipt was reversed on its own screen first: the line is let go, and nothing is reversed a second time."""
    _line(db, "IN", into=90_000_00, day="2025-06-10")
    bps.bank_posting_service.match_and_settle_multi(db, FIRM, "IN", entity_type="sales_invoice",
                                                    allocations=[{"entity_id": "INV", "allocated_paise": 90_000_00}], actor=ACTOR)
    receipt = _row(db, "bank_transactions", "IN")["matched_entity_id"]
    revs.reverse_receipt(db, FIRM, receipt, "2025-06-10", actor=ACTOR)
    entries = len(db.rows("journal_entries"))
    out = bps.bank_posting_service.undo(db, FIRM, "IN", actor_id="u-int")
    assert out["match_status"] == "unmatched" and len(db.rows("journal_entries")) == entries
    assert _row(db, "bank_transactions", "IN")["posted_journal_id"] is None


def test_the_rule_names_the_reason_and_keeps_it_short():
    base = dict(what="receipt", payment_mode="cheque", is_reversed=False, returned_already=None, recorded_on=date(2025, 6, 10),
                returned_on=date(2025, 6, 10), today=date(2025, 6, 10))
    assert rule.refusal(**base, reason=None) is None, "a cheque returned the same day is ordinary"
    assert rule.refusal(**base, reason="x" * 201) == "The reason is at most 200 characters."
    assert rule.narration("receipt", "RCPT-1", None) == "Cheque returned unpaid: receipt RCPT-1"
