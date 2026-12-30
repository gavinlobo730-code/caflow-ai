"""POST-A-970: a bank line passed against ONE invoice or bill is recorded as the receipt or the payment it is, as a line that settles several always was.

Before it, the line posted an entry of its own and raised the invoice's paid figure, and no receipt existed: the customer's statement of account still asked for an
invoice the ledger said was paid, the Receipts list did not have the money, and what was over the invoice was on no ageing report.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from services import bank_line_document_service as lines
from services.bank_posting_service import bank_posting_service as bank
from tests.e2e_harness import account_balance
from tests.test_a_note_is_in_the_currency_of_the_document_it_corrects import World
from tests.test_multi_currency_phase3 import FIRM

WHO = {"actor_id": "U1", "actor_auth_id": "AUTH-1"}
RS = 100


class Bank(World):
    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        from services import audit_service, bank_posting_service, bank_reconciliation_service
        self.log = []
        for module in (lines, audit_service):
            monkeypatch.setattr(module, "log_event", lambda *a, **k: self.log.append((a, k)))
        for module in (lines, bank_posting_service):
            monkeypatch.setattr(module.timeline_service, "log", lambda *a, **k: None)
        monkeypatch.setattr(bank_reconciliation_service.bank_reconciliation_service, "assert_line_is_not_certified", lambda *a, **k: None)
        self.ledger_of_the_bank = self.ledger("Bank")
        self.db.seed("bank_accounts", {"id": "BA", "firm_id": FIRM, "client_id": "CLI", "bank_name": "HDFC", "coa_account_id": self.ledger_of_the_bank, "currency": "INR"})
        self.db.seed("bank_statements", {"id": "ST", "firm_id": FIRM, "client_id": "CLI", "bank_account_id": "BA"})
        self.count = 0

    def line_in(self, rupees, invoice_id=None, **over):
        return self._line(credit_paise=rupees * RS, debit_paise=0, category="Customer Payment", matched_entity_type="sales_invoice" if invoice_id else None,
                          matched_entity_id=invoice_id, **over)

    def line_out(self, rupees, bill_id=None, **over):
        return self._line(credit_paise=0, debit_paise=rupees * RS, category="Vendor Payment", matched_entity_type="purchase_bill" if bill_id else None,
                          matched_entity_id=bill_id, **over)

    def _line(self, **columns):
        self.count += 1
        txn = {"id": f"T{self.count}", "firm_id": FIRM, "client_id": "CLI", "statement_id": "ST", "transaction_date": "2025-06-12", "description": "NEFT AXISCN0123456789 US BUYER",
               "match_status": "matched" if columns.get("matched_entity_id") else "unmatched", "posted_journal_id": None, "currency": "INR", **columns}
        self.db.seed("bank_transactions", txn)
        return txn["id"]

    def passed(self, txn_id, **over):
        return bank.post(self.db, FIRM, txn_id, **{**WHO, **over})

    def undo(self, txn_id):
        return bank.undo(self.db, FIRM, txn_id, **WHO)

    def in_rupees(self, amount, **over):
        return self.invoice(amount * RS, currency="INR", **over)

    def the_line(self, txn_id):
        return self.row("bank_transactions", txn_id)


@pytest.fixture
def b(monkeypatch):
    return Bank(monkeypatch)


# ── one way, whichever way it was matched ───────────────────────────────────

def test_a_line_matched_to_an_invoice_becomes_its_receipt_and_the_customers_statement_says_paid(b):
    invoice = b.in_rupees(1_000)
    done = b.passed(b.line_in(1_000, invoice))
    receipt, = b.db.rows("receipts")
    assert (receipt["customer_id"], receipt["amount_paise"], receipt["unallocated_paise"], receipt["receipt_date"]) == (b.buyer, 1_000 * RS, 0, "2025-06-12")
    assert receipt["bank_account_id"] == "BA" and receipt["reference_no"] == "AXISCN0123456789"
    assert (b.row("client_sales_invoices", invoice)["status"], b.row("client_sales_invoices", invoice)["paid_paise"]) == ("paid", 1_000 * RS)
    line = b.the_line("T1")
    assert (line["match_status"], line["matched_entity_type"], line["matched_entity_id"]) == ("posted", "receipt", receipt["id"])
    assert line["posted_journal_id"] == receipt["journal_entry_id"] == done["posted_journal_id"]
    assert done["settled"] == {"entity": "sales_invoice", "label": "EXP-1", "allocated_paise": 1_000 * RS, "advance_paise": 0, "recorded_as": receipt["receipt_no"]}
    _ar, _ap, their, _ours = b.tied()
    assert [t["type"] for t in their["transactions"]] == ["invoice", "receipt"] and their["closing_balance_paise"] == 0
    assert account_balance(b.db, b.ledger_of_the_bank) == 1_000 * RS


def test_a_line_matched_to_a_bill_becomes_its_payment_and_the_suppliers_statement_says_paid(b):
    bill = b.bill(1_000 * RS, currency="INR")
    b.passed(b.line_out(1_000, bill))
    payment, = b.db.rows("purchase_payments")
    assert (payment["vendor_id"], payment["amount_paise"], payment["unallocated_paise"]) == (b.seller, 1_000 * RS, 0)
    assert b.row("purchase_bills", bill)["status"] == "paid"
    assert (b.the_line("T1")["matched_entity_type"], b.the_line("T1")["posted_journal_id"]) == ("purchase_payment", payment["journal_entry_id"])
    _ar, _ap, _their, ours = b.tied()
    assert ours["closing_balance_paise"] == 0


def test_a_part_payment_leaves_the_rest_open_and_what_is_over_is_the_receipts_own_advance(b):
    invoice = b.in_rupees(1_000)
    b.passed(b.line_in(600, invoice))
    assert (b.row("client_sales_invoices", invoice)["status"], b.row("client_sales_invoices", invoice)["paid_paise"]) == ("partially_paid", 600 * RS)
    done = b.passed(b.line_in(900, invoice))
    assert (done["settled"]["allocated_paise"], done["settled"]["advance_paise"]) == (400 * RS, 500 * RS)
    second = b.row("receipts", b.the_line("T2")["matched_entity_id"])
    assert second["unallocated_paise"] == 500 * RS
    ar, _ap, _their, _ours = b.tied()
    assert ar["total_advances_paise"] == 500 * RS, "the ageing report has what is over; it had nothing of it before"


def test_what_the_invoice_has_open_counts_its_notes(b):
    invoice = b.in_rupees(1_000)
    b.issued("credit_note", invoice, 300 * RS)
    b.issued("sales_debit_note", invoice, 100 * RS)
    done = b.passed(b.line_in(1_000, invoice))
    assert (done["settled"]["allocated_paise"], done["settled"]["advance_paise"]) == (800 * RS, 200 * RS)
    b.tied()


def test_an_invoice_that_was_paid_meanwhile_gets_a_receipt_that_is_all_an_advance(b):
    invoice = b.in_rupees(1_000)
    b.passed(b.line_in(1_000, invoice))
    done = b.passed(b.line_in(1_000, invoice))
    assert (done["settled"]["allocated_paise"], done["settled"]["advance_paise"]) == (0, 1_000 * RS)
    ar, *_ = b.tied()
    assert ar["total_advances_paise"] == 1_000 * RS


# ── what it refuses, with nothing written ───────────────────────────────────

def _nothing(b, txn_id, status, words):
    before = {t: [dict(r) for r in b.db.rows(t)] for t in ("receipts", "purchase_payments", "journal_entries", "client_sales_invoices", "purchase_bills")}
    with pytest.raises(HTTPException) as said:
        b.passed(txn_id)
    assert said.value.status_code == status and words in str(said.value.detail), said.value.detail
    assert before == {t: [dict(r) for r in b.db.rows(t)] for t in before}
    assert b.the_line(txn_id)["match_status"] == "matched" and not b.the_line(txn_id)["posted_journal_id"], "the line is as it was, to be corrected and passed again"


def test_money_going_the_wrong_way_is_refused(b):
    invoice, bill = b.in_rupees(1_000), b.bill(1_000 * RS, currency="INR")
    out = b._line(credit_paise=0, debit_paise=1_000 * RS, category="Customer Payment", matched_entity_type="sales_invoice", matched_entity_id=invoice)
    into = b._line(credit_paise=1_000 * RS, debit_paise=0, category="Vendor Payment", matched_entity_type="purchase_bill", matched_entity_id=bill)
    _nothing(b, out, 422, "does not settle a sales invoice")
    _nothing(b, into, 422, "does not settle a purchase bill")


def test_a_document_of_another_client_and_a_cancelled_one_are_refused(b):
    elsewhere, cancelled = b.in_rupees(1_000), b.in_rupees(1_000)
    b.set("client_sales_invoices", elsewhere, client_id="ANOTHER")
    b.set("client_sales_invoices", cancelled, status="cancelled")
    _nothing(b, b.line_in(1_000, elsewhere), 404, "Invoice not found")
    _nothing(b, b.line_in(1_000, cancelled), 422, "is cancelled and cannot receive a payment")


def test_a_bank_ledger_chosen_by_hand_must_be_one_of_the_clients_bank_accounts(b):
    invoice = b.in_rupees(1_000)
    txn = b.line_in(1_000, invoice)
    with pytest.raises(HTTPException) as said:
        b.passed(txn, bank_account_id=b.ledger("Sales"))
    assert said.value.status_code == 422 and "not one of this client's bank accounts" in said.value.detail
    b.passed(txn, bank_account_id=b.ledger_of_the_bank)
    assert b.db.rows("receipts")[0]["bank_account_id"] == "BA"


def test_an_advance_to_a_supplier_tax_is_withheld_from_is_not_recorded_at_a_sum_the_bank_did_not_pay(b, monkeypatch):
    """The bank shows what left it. Were the advance's tax worked out and taken off here, the bank ledger would move by less than the statement."""
    from services import purchase_payment_service
    monkeypatch.setattr(purchase_payment_service.vendor_tds, "columns_for_advance",
                        lambda _v, advance, *_a, **_k: {"tds_paise": advance // 10, "tds_section": "194J"} if advance else {})
    bill = b.bill(1_000 * RS, currency="INR")
    _nothing(b, b.line_out(1_500, bill), 422, "₹50.00 here and ₹0.00 was withheld")
    b.passed(b.line_out(1_000, bill))
    assert account_balance(b.db, b.ledger_of_the_bank) == -1_000 * RS


# ── once, and undone whole ──────────────────────────────────────────────────

def test_a_line_makes_one_receipt_however_often_it_is_asked(b):
    txn = b.line_in(1_000, b.in_rupees(1_000))
    b.passed(txn)
    with pytest.raises(HTTPException) as said:
        b.passed(txn)
    assert said.value.status_code == 409 and len(b.db.rows("receipts")) == 1


def test_a_request_that_died_after_its_receipt_is_finished_and_not_repeated(b, monkeypatch):
    txn = b.line_in(1_000, b.in_rupees(1_000))
    tie = lines._tie
    monkeypatch.setattr(lines, "_tie", lambda *_a: (_ for _ in ()).throw(ConnectionError("the server stopped")))
    with pytest.raises(ConnectionError):
        b.passed(txn)
    assert len(b.db.rows("receipts")) == 1 and not b.the_line(txn)["posted_journal_id"]
    monkeypatch.setattr(lines, "_tie", tie)
    b.passed(txn)
    receipt, = b.db.rows("receipts")
    assert b.the_line(txn)["posted_journal_id"] == receipt["journal_entry_id"]
    b.tied()


def test_two_requests_at_once_make_one_receipt_and_the_slower_is_told(b, monkeypatch):
    """The second asks what the line has made, finds nothing, and the first records it before the second does: the primary key refuses the second."""
    txn = b.line_in(1_000, b.in_rupees(1_000))
    create, raced = lines._create, []

    def slower(*a, **k):
        if not raced:
            raced.append(True)
            b.passed(txn)
            raise Exception('duplicate key value violates unique constraint "receipts_pkey"')
        return create(*a, **k)
    monkeypatch.setattr(lines, "_create", slower)
    with pytest.raises(HTTPException) as said:
        b.passed(txn)
    assert (said.value.status_code, said.value.detail) == (409, lines.ALREADY)
    assert len(b.db.rows("receipts")) == 1 and b.the_line(txn)["match_status"] == "posted"


def test_undoing_the_line_reverses_its_receipt_and_the_line_is_still_matched_to_the_invoice(b):
    invoice = b.in_rupees(1_000)
    txn = b.line_in(1_200, invoice)
    b.passed(txn)
    undone = b.undo(txn)
    receipt, = b.db.rows("receipts")
    assert receipt["is_reversed"] and undone["reversed"] == receipt["receipt_no"] and undone["reversal_date"] == "2025-06-12"
    assert (b.row("client_sales_invoices", invoice)["paid_paise"], b.row("client_sales_invoices", invoice)["status"]) == (0, "issued")
    line = b.the_line(txn)
    assert (line["match_status"], line["matched_entity_type"], line["matched_entity_id"], line["posted_journal_id"]) == ("matched", "sales_invoice", invoice, None)
    ar, *_ = b.tied()
    assert ar["total_advances_paise"] == 0 and account_balance(b.db, b.ledger_of_the_bank) == 0


def test_a_line_undone_and_passed_again_makes_a_second_receipt_and_the_first_stays_reversed(b):
    txn = b.line_in(1_000, b.in_rupees(1_000))
    for _again in range(3):
        b.passed(txn)
        b.undo(txn)
    b.passed(txn)
    assert [bool(r.get("is_reversed")) for r in b.db.rows("receipts")] == [True, True, True, False]
    assert len({r["id"] for r in b.db.rows("receipts")}) == 4
    b.tied()


def test_a_bills_payment_is_undone_the_same_way(b):
    bill = b.bill(1_000 * RS, currency="INR")
    txn = b.line_out(1_000, bill)
    b.passed(txn)
    b.undo(txn)
    assert (b.row("purchase_bills", bill)["paid_paise"], b.row("purchase_bills", bill)["status"]) == (0, "received")
    assert (b.the_line(txn)["match_status"], b.the_line(txn)["matched_entity_id"]) == ("matched", bill)
    b.tied()


def test_a_line_that_settled_several_is_undone_whole_and_goes_back_unmatched(b):
    """It was refused until now, with the words to go and cancel the receipt, which only a Partner may do."""
    first, second = b.in_rupees(400), b.in_rupees(600)
    txn = b.line_in(1_000)
    bank.match_and_settle_multi(b.db, FIRM, txn, "sales_invoice", [{"entity_id": first, "allocated_paise": 400 * RS}, {"entity_id": second, "allocated_paise": 600 * RS}],
                                actor={"id": "U1", "auth_user_id": "AUTH-1"})
    b.tied()
    b.undo(txn)
    assert [b.row("client_sales_invoices", i)["paid_paise"] for i in (first, second)] == [0, 0]
    assert (b.the_line(txn)["match_status"], b.the_line(txn)["matched_entity_id"]) == ("unmatched", None)
    b.tied()


def test_a_receipt_somebody_recorded_themselves_is_not_undone_from_the_bank(b):
    invoice = b.in_rupees(1_000)
    b.passed(b.line_in(1_000, invoice))
    theirs = b.db.rows("receipts")[0]
    theirs["id"] = "11111111-1111-4111-8111-111111111111"
    b.db.rows("bank_transactions")[0]["matched_entity_id"] = theirs["id"]
    with pytest.raises(HTTPException) as said:
        b.undo("T1")
    assert said.value.status_code == 422 and "recorded on its own" in said.value.detail and not theirs.get("is_reversed")


def test_who_passed_the_line_is_on_the_audit_log_by_the_id_the_log_holds(b):
    b.passed(b.line_in(1_000, b.in_rupees(1_000)))
    lined = [k for a, k in b.log if a[1] == "bank_transaction"]
    assert [k["actor_id"] for k in lined] == ["AUTH-1"] and lined[0]["new_data"]["receipt_no"]
    assert b.the_line("T1")["posted_by"] == "U1"


def test_a_posting_no_person_made_names_nobody(b):
    b.passed(b.line_in(1_000, b.in_rupees(1_000)), actor_id=None, actor_auth_id=None)
    assert [k["actor_id"] for a, k in b.log if a[1] == "bank_transaction"] == [None]


def test_the_ids_a_lines_documents_take_never_change():
    """They are how a line's documents are found again: a change here would let a line be passed twice."""
    assert lines._ids("9b2f6c1e-0000-4000-8000-000000000001")[:2] == ["ec9d4788-5fee-5d8e-92f3-5696b5f87e6d", "623e968b-b1f2-5037-aa32-a3e73d60c716"]
