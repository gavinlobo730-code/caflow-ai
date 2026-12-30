"""What a customer or a supplier holds in credit is paid back, and an application made to the wrong document is undone (POST-A-969).

`tests/test_1007_*_pg.py` holds the three database functions; here the services run over the in-memory books of the multi-currency tests, whose doubles of them are small.
After each step the ledger, the party's account, the printed statement and the ageing report are one figure (`World.tied`).
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from models.invoices import PurchasePaymentIn, ReceiptAllocationIn, ReceiptIn
from services import party_refund_service as refunds, period_lock_service, reversal_service
from tests.e2e_harness import account_balance, wire_e2e
from tests.test_a_bank_line_matched_to_one_invoice_is_recorded_as_its_receipt import RS, Bank
from tests.test_a_note_is_in_the_currency_of_the_document_it_corrects import CALLER, FIRM

ACTOR = {**CALLER, "id": "U1", "auth_user_id": "AUTH1", "email": "ca@test.in"}


class Books(Bank):
    """The books of the bank tests, with what a party holds in credit."""

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        monkeypatch.setattr(refunds, "log_event", lambda *a, **k: self.log.append((a, k)))
        wire_e2e(monkeypatch, self.db, [])

    def advance_in(self, rupees, on="2025-06-10", **over):
        """Money from the customer against no invoice. `rupees` is dollars where a currency is named."""
        return self.rc.create_receipt(ReceiptIn(client_id="CLI", customer_id=self.buyer, receipt_date=on, amount_paise=rupees * RS, allocations=[], **over), CALLER)["data"]

    def advance_out(self, rupees, on="2025-06-10", **over):
        return self.pp.create_purchase_payment(PurchasePaymentIn(client_id="CLI", vendor_id=self.seller, payment_date=on, amount_paise=rupees * RS, allocations=[], **over), CALLER)["data"]

    def of(self, party):
        return self.buyer if party == "customer" else self.seller

    def held(self, party):
        return refunds.held(self.db, FIRM, "CLI", party, self.of(party))

    def refund(self, party, credits, *, on="2025-07-01", rupees=None, **over):
        asked = {"payment_mode": "bank", "bank_account_id": "BA", "reference_no": "UTR1", "notes": None, "actor": ACTOR, **over}
        return refunds.refund(self.db, FIRM, "CLI", party, self.of(party), [{"kind": k, "credit_id": i, "amount": a * RS} for k, i, a in credits],
                              refund_date=on, rupees_paise=None if rupees is None else rupees * RS, **asked)

    def bank_ledger(self):
        return account_balance(self.db, self.ledger_of_the_bank)


@pytest.fixture
def b(monkeypatch):
    return Books(monkeypatch)


#: whose it is -> (the kind of credit, how the books come by one of Rs 50,000, the party's account)
SIDES = {"customer": ("receipt", "advance_in", "owed_by_the_customer", -1), "supplier": ("payment", "advance_out", "owed_to_the_supplier", 1)}


@pytest.mark.parametrize("party", list(SIDES))
def test_an_advance_is_paid_back_in_two_parts_and_every_report_follows(b, party):
    kind, how, owed, bank_way = SIDES[party]
    credit, bank_before = getattr(b, how)(50_000), None
    bank_before = b.bank_ledger()
    assert getattr(b, owed)() == -50_000 * RS and [(c["kind"], c["left"], c["currency"]) for c in b.held(party)["credits"]] == [(kind, 50_000 * RS, "INR")]
    out = b.refund(party, [(kind, credit["id"], 20_000)])
    assert (out["rupees_paise"], out["difference_paise"], out["refund_no"]) == (20_000 * RS, 0, "RFND-2526-0001")
    assert out["why"] == ("₹20,000.00 goes back to the customer." if party == "customer" else "₹20,000.00 comes back from the supplier.")
    assert getattr(b, owed)() == -30_000 * RS and b.bank_ledger() - bank_before == bank_way * 20_000 * RS
    b.tied()
    held = b.held(party)
    assert held["left_paise"] == 30_000 * RS and [(r["number"], r["amount"], r["reference_no"]) for r in held["refunds"]] == [("RFND-2526-0001", 20_000 * RS, "UTR1")]
    assert b.refund(party, [(kind, credit["id"], 30_000)])["refund_no"] == "RFND-2526-0002"
    ar, ap, their, ours = b.tied()
    report = ar if party == "customer" else ap
    assert getattr(b, owed)() == 0 and b.held(party)["credits"] == [] and report["advances"] == [], "nothing is left standing on the ageing report"
    entry = next(e for e in b.db.rows("journal_entries") if e["id"] == out["journal_entry_id"])
    assert (entry["source_type"], entry["source_id"], entry["entry_type"]) == ("party_refund", out["id"], "Payment" if party == "customer" else "Receipt")


def test_a_credit_in_dollars_goes_back_for_the_rupees_the_bank_moved_and_the_gap_is_an_exchange_difference(b):
    got = b.advance_in(1_000, currency="USD", exchange_rate="85")
    with pytest.raises(HTTPException) as e:
        b.refund("customer", [("receipt", got["id"], 400)])
    assert e.value.detail == "Say how many rupees the bank moved for 400.00 USD. Nothing was changed."
    out = b.refund("customer", [("receipt", got["id"], 400)], rupees=33_600)
    assert (out["exchange_rate"], out["carried_paise"], out["difference_paise"]) == ("84.00", 34_000 * RS, 400 * RS)
    assert out["why"] == ("400.00 USD goes back to the customer, for ₹33,600.00, at 84.00. It is carried at ₹34,000.00. The ₹400.00 between them is an exchange gain on 01 Jul 2025.")
    assert b.exchange() == 400 * RS
    b.tied()


def test_undoing_a_refund_gives_the_credit_its_money_again_and_a_second_undo_is_refused(b):
    credit = b.advance_in(50_000)
    out = b.refund("customer", [("receipt", credit["id"], 20_000)])
    undone = refunds.undo_refund(b.db, FIRM, out["id"], ACTOR)
    assert undone["reversed_on"] == "2025-07-01"
    held = b.held("customer")
    assert held["left_paise"] == 50_000 * RS and held["refunds"] == [] and b.owed_by_the_customer() == -50_000 * RS
    b.tied()
    with pytest.raises(HTTPException) as e:
        refunds.undo_refund(b.db, FIRM, out["id"], ACTOR)
    assert e.value.status_code == 409
    assert [k[0][3] for k in b.log if k[0][1] == "party_refund"] == ["create", "reverse"], "who recorded it and who undid it are on the edit log"


# ── what is refused, in words ───────────────────────────────────────────────

def test_what_cannot_be_paid_back_is_said_in_words_and_changes_nothing(b):
    credit, dollars = b.advance_in(50_000), b.advance_in(1_000, currency="USD", exchange_rate="85")
    theirs = b.advance_out(10_000)
    entries = len(b.db.rows("journal_entries"))

    def refused(credits, status=422, party="customer", **over):
        with pytest.raises(HTTPException) as e:
            b.refund(party, credits, **over)
        assert e.value.status_code == status and len(b.db.rows("journal_entries")) == entries and b.db.rows("party_refunds") == []
        return e.value.detail
    assert "₹50,000.00 is left of" in refused([("receipt", credit["id"], 50_001)])
    assert "Pay them back one currency at a time" in refused([("receipt", credit["id"], 1), ("receipt", dollars["id"], 1)])
    assert "cannot be paid back on 09 Jun 2025" in refused([("receipt", credit["id"], 1)], on="2025-06-09")
    assert "has not come yet" in refused([("receipt", credit["id"], 1)], on="2099-01-01")
    assert "the bank moved ₹5.00" in refused([("receipt", credit["id"], 1)], rupees=5)
    assert "Say which credit is paid back" in refused([])
    assert "Say how much of each credit" in refused([("payment", theirs["id"], 1)]), "a payment to a supplier is not a customer's credit"
    assert refused([("receipt", "no-such-receipt", 1)], status=404) == "Receipt not found"
    assert refused([("payment", credit["id"], 1)], status=404, party="supplier") == "Payment not found"
    b.db.seed("customers", {"id": "OTHER", "firm_id": FIRM, "client_id": "CLI", "name": "Somebody else"})
    b.set("receipts", dollars["id"], customer_id="OTHER")
    assert refused([("receipt", dollars["id"], 1)], status=404, rupees=85) == "Receipt not found"


def test_an_advance_that_bore_gst_is_sent_to_its_refund_voucher(b):
    b.db.rows("clients")[0]["gst_advance_tax_applicable"] = True
    credit = b.advance_in(50_000, on="2025-06-10")
    b.set("receipts", credit["id"], gst_rate_bps=1800)
    with pytest.raises(HTTPException) as e:
        b.refund("customer", [("receipt", credit["id"], 1_000)])
    assert "refund voucher (section 31(3)(e))" in e.value.detail and "Reverse the receipt" in e.value.detail
    b.set("receipts", credit["id"], gst_rate_bps=None)
    assert b.refund("customer", [("receipt", credit["id"], 1_000)])["amount"] == 1_000 * RS


@pytest.mark.parametrize("party", list(SIDES))
def test_money_paid_back_cannot_be_allocated_and_its_receipt_or_payment_is_not_reversed(b, party):
    kind, how, _owed, _way = SIDES[party]
    credit = getattr(b, how)(50_000)
    out = b.refund(party, [(kind, credit["id"], 20_000)])
    undo = reversal_service.reverse_receipt if party == "customer" else reversal_service.reverse_payment
    with pytest.raises(HTTPException) as e:
        undo(b.db, FIRM, credit["id"], "2025-07-02")
    assert e.value.status_code == 409 and e.value.detail.startswith("₹20,000.00 of ") and "Undo the refund first" in e.value.detail
    if party == "customer":
        document = b.in_rupees(40_000)
        put = lambda rupees: b.rc.update_allocations(credit["id"], _allocated(sales_invoice_id=document, rupees=rupees), CALLER)          # noqa: E731
        table = "receipts"
    else:
        from services.purchase_payment_service import update_allocations_core
        document = b.bill(40_000 * RS, currency="INR")
        put = lambda rupees: update_allocations_core(FIRM, credit["id"], [{"purchase_bill_id": document, "allocated_paise": rupees * RS}], CALLER, b.db)          # noqa: E731
        table = "purchase_payments"
    with pytest.raises(HTTPException) as e:
        put(30_001)
    assert e.value.status_code == 422 and "₹30,000.00 of it can go to" in e.value.detail
    put(30_000)
    assert b.row(table, credit["id"])["unallocated_paise"] == 0
    b.tied()
    refunds.undo_refund(b.db, FIRM, out["id"], ACTOR)
    assert b.row(table, credit["id"])["unallocated_paise"] == 20_000 * RS
    b.tied()


def _allocated(*, sales_invoice_id, rupees):
    from models.invoices import ReceiptAllocationsUpdateIn
    return ReceiptAllocationsUpdateIn(allocations=[ReceiptAllocationIn(sales_invoice_id=sales_invoice_id, allocated_paise=rupees * RS)])


def test_a_year_that_is_closed_takes_neither(b, monkeypatch):
    credit = b.advance_in(50_000)
    monkeypatch.setattr(refunds.period_validation_service, "validate_posting_date", _closed)
    with pytest.raises(HTTPException) as e:
        b.refund("customer", [("receipt", credit["id"], 1)])
    assert "locked" in e.value.detail and b.db.rows("party_refunds") == []


def _closed(*_a, **_k):
    raise HTTPException(status_code=422, detail="That year is locked.")


# ── an application taken back ───────────────────────────────────────────────

def _applied_note(b, rupees=10_000):
    """A credit note with money left, put against a second invoice, as `apply_foreign_advance_atomic` leaves the rows."""
    first, second = b.in_rupees(20_000), b.in_rupees(30_000)
    b.rc.create_receipt(ReceiptIn(client_id="CLI", customer_id=b.buyer, receipt_date="2025-06-10", amount_paise=20_000 * RS,
                                  allocations=[ReceiptAllocationIn(sales_invoice_id=first, allocated_paise=20_000 * RS)]), CALLER)
    b.issued("credit_note", first, 15_000 * RS)
    note, = b.db.rows("credit_notes")
    b.db.seed("credit_note_allocations", {"id": "APP", "firm_id": FIRM, "credit_note_id": note["id"], "sales_invoice_id": second, "allocated_paise": rupees * RS, "allocated_txn": None,
                                          "advance_paise": rupees * RS, "applied_on": "2025-07-01", "fx_entry_id": None})
    note["applied_paise"] = int(note.get("applied_paise") or 0) + rupees * RS
    b.set("client_sales_invoices", second, paid_paise=rupees * RS, status="partially_paid")
    return note, second


def test_a_note_put_against_the_wrong_invoice_is_taken_off_it(b):
    note, second = _applied_note(b)
    b.tied()
    applied, = b.held("customer")["applications"]
    assert (applied["kind"], applied["amount"], applied["document_id"], applied["applied_on"]) == ("credit_note", 10_000 * RS, second, "2025-07-01")
    out = refunds.take_back(b.db, FIRM, "credit_note", "APP", ACTOR)
    assert (out["taken_back_on"], out["journal_entry_id"], out["document_no"]) == ("2025-07-01", None, b.row("client_sales_invoices", second)["invoice_no"])
    assert (b.row("client_sales_invoices", second)["paid_paise"], b.row("client_sales_invoices", second)["status"]) == (0, "issued")
    held = b.held("customer")
    assert held["applications"] == [] and held["left_paise"] == 15_000 * RS
    b.tied()
    with pytest.raises(HTTPException) as e:
        refunds.take_back(b.db, FIRM, "credit_note", "APP", ACTOR)
    assert e.value.status_code == 409 and "undone already" in e.value.detail


def test_what_a_note_took_off_its_own_invoice_is_not_an_application(b):
    invoice = b.in_rupees(20_000)
    b.issued("credit_note", invoice, 5_000 * RS)
    own, = b.db.rows("credit_note_allocations")
    assert b.held("customer")["applications"] == []
    with pytest.raises(HTTPException) as e:
        refunds.take_back(b.db, FIRM, "credit_note", own["id"], ACTOR)
    assert e.value.status_code == 422 and "the note itself says what it corrects" in e.value.detail
    with pytest.raises(HTTPException) as e:
        refunds.take_back(b.db, "ANOTHER-FIRM", "credit_note", own["id"], ACTOR)
    assert e.value.status_code == 404


def test_one_applied_in_a_closed_year_is_taken_back_today(b, monkeypatch):
    _applied_note(b)
    monkeypatch.setattr(refunds, "reversal_day", lambda _firm, _day: "2026-04-05")
    assert refunds.take_back(b.db, FIRM, "credit_note", "APP", ACTOR)["taken_back_on"] == "2026-04-05"


# ── the bank line it came out of ────────────────────────────────────────────

def test_the_refund_is_offered_on_the_bank_line_that_paid_it_and_untying_it_undoes_nothing(b):
    from services import bank_tie_service
    credit, txn = b.advance_in(50_000), b.line_out(20_000)
    out = b.refund("customer", [("receipt", credit["id"], 20_000)], on="2025-06-12")
    assert [e.get("journal_entry_id") or e.get("id") for e in bank_tie_service.candidates(b.db, FIRM, txn)["entries"]] == [out["journal_entry_id"]]
    b.set("bank_transactions", txn, match_status="posted", posted_journal_id=out["journal_entry_id"], matched_entity_type="journal_entry", matched_entity_id=out["journal_entry_id"])
    b.undo(txn)
    assert b.the_line(txn)["posted_journal_id"] is None and not b.db.rows("party_refunds")[0]["is_reversed"]


def test_a_finalised_year_refuses_in_the_closures_own_words(b, monkeypatch):
    credit = b.advance_in(50_000)
    closed = "Financial year FY 2025-26 is closed for this client."
    monkeypatch.setattr(period_lock_service, "closure_sentence_in", lambda failed: closed if "closed" in str(failed) else None)

    def shut(*_a, **_k):
        raise RuntimeError("closed")
    monkeypatch.setattr(refunds, "ledger_rpc", shut)
    with pytest.raises(HTTPException) as e:
        b.refund("customer", [("receipt", credit["id"], 1)])
    assert (e.value.status_code, e.value.detail) == (422, closed)


def test_the_refunds_journal_is_not_reversed_by_itself(b, monkeypatch):
    """A bare reversal would put the ledger back and leave the receipt without its credit."""
    from routers import accounting
    credit = b.advance_in(50_000)
    entry = b.refund("customer", [("receipt", credit["id"], 20_000)])["journal_entry_id"]
    monkeypatch.setenv("SUPABASE_URL", "https://x.test")
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: b.db)
    with pytest.raises(HTTPException) as e:
        accounting.reverse_journal_entry(entry, accounting.JournalReversalIn(reversal_date="2025-06-30"), CALLER)
    assert e.value.status_code == 422 and "Undo the refund on the customer's or the supplier's statement" in e.value.detail
    assert not b.db.rows("journal_entries")[-1].get("is_reversal")
