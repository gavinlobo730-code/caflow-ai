"""A credit or debit note against an invoice or bill in a foreign currency is in that currency, and any note may be worth more than its document still owes (POST-A-585).

WHAT WAS WRONG
    * no note could be raised against a document billed abroad, so a return of exported goods, or a supplier's correction, had no home;
    * a credit note on an invoice already PAID was refused, in rupees too, though CGST Act s.34(1) does not ask whether the customer paid;
    * a note against a reverse-charge bill took the tax off the supplier's account, who had never charged it.

WHAT THIS HOLDS, through the doors a screen uses
    * the note's currency and rate are its document's; its header is in rupees at that rate, which is its value for GST;
    * how the BOOKS take it is asked (AS 11 leaves it open), answered on the draft or at issue, and never assumed; profit is the same either way;
    * the document takes what it still owes and the rest is the party's credit, in the currency and in rupees;
    * the statement, the ageing report and the ledger's own account agree after each of these.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.credit_notes as cn
import routers.debit_notes as dn
import routers.purchase_credit_notes as pcn
import routers.sales_debit_notes as sdn
from models.invoices import InvoiceLineIn, PurchaseBillIn, PurchaseBillLineIn, PurchasePaymentIn, ReceiptAllocationIn, ReceiptIn, SalesInvoiceIn
from models.parties import CustomerIn, VendorIn
from services import foreign_advance_service, note_money
from services.customer_statement_service import customer_statement_service
from services.vendor_statement_service import vendor_statement_service
from tests.e2e_harness import account_balance, trial_balance
from tests.test_multi_currency_phase3 import CALLER, FIRM, _setup
from services.purchase_bills import bill_creation

RATE = "85"
ON = "2025-06-20"


class World:
    """One client that bills abroad: a customer and a supplier in USD, and the doors."""

    def __init__(self, monkeypatch):
        self.cu, self.si, self.rc, self.pb, self.pp, self.ve, self.db = _setup(monkeypatch)
        from tests.e2e_harness import wire_e2e
        wire_e2e(monkeypatch, self.db, [cn, sdn, dn, pcn])
        self.buyer = self.cu.create_customer(CustomerIn(client_id="CLI", name="US Buyer", state_code="96"), CALLER)["data"]["id"]
        self.seller = self.ve.create_vendor(VendorIn(client_id="CLI", name="Overseas Inc", state_code="96"), CALLER)["data"]["id"]
        self.n = 0

    def _no(self, what):
        self.n += 1
        return f"{what}-{self.n}"

    def invoice(self, amount=1_000_00, rate=RATE, currency="USD", gst=0.0, on="2025-06-01"):
        got = self.si.create_invoice(SalesInvoiceIn(
            client_id="CLI", customer_id=self.buyer, invoice_no=self._no("EXP"), invoice_date=on, supply_type="zero_rated", supply_state_code="96",
            **({"currency": currency, "exchange_rate": rate} if currency != "INR" else {}), lines=[self.line(amount, gst)]), CALLER)["data"]
        self.si.issue_invoice(got["id"], CALLER)
        return got["id"]

    def bill(self, amount=1_000_00, rate=RATE, currency="USD", gst=0.0, reverse=False, on="2025-06-01"):
        got = bill_creation.create_purchase_bill(PurchaseBillIn(
            client_id="CLI", vendor_id=self.seller, bill_no=self._no("B"), bill_date=on, is_reverse_charge=reverse,
            **({"currency": currency, "exchange_rate": rate} if currency != "INR" else {}),
            lines=[PurchaseBillLineIn(description="Line", hsn_sac="998313", quantity=1, rate_paise=amount, gst_rate_percent=gst, service_catalogue_id="SVC-1")]), CALLER)["data"]
        self.pb.receive_purchase_bill(got["id"], CALLER)
        return got["id"]

    @staticmethod
    def line(amount, gst=0.0):
        return InvoiceLineIn(description="Line", hsn_sac="998313", quantity=1, rate_paise=amount, gst_rate_percent=gst, service_catalogue_id="SVC-1")

    def row(self, table, row_id):
        """As the database answers it, its generated columns worked out."""
        found, = self.db.table(table).select("*").eq("id", row_id).execute().data
        return found

    def set(self, table, row_id, **columns):
        self.db.table(table).update(columns).eq("id", row_id).execute()

    def receive(self, invoice_id, amount, rate=RATE, on="2025-06-10"):
        return self.rc.create_receipt(ReceiptIn(client_id="CLI", customer_id=self.buyer, receipt_date=on, amount_paise=amount, currency="USD", exchange_rate=rate,
                                                allocations=[ReceiptAllocationIn(sales_invoice_id=invoice_id, allocated_paise=amount)]), CALLER)["data"]

    # ── the notes ──
    def note(self, kind, document_id, amount, *, basis="document_rate", rate=None, gst=0.0, on=ON, **over):
        lines, how = [self.line(amount, gst)], {"rate_basis": basis, **({"books_rate": rate} if rate else {})}
        if kind == "credit_note":
            return cn.create_credit_note(cn.CreditNoteIn(client_id="CLI", customer_id=self.buyer, credit_note_date=on, sales_invoice_id=document_id, reason="returned",
                                                         goods_returned=False, lines=lines, **how, **over), CALLER)["data"]
        if kind == "sales_debit_note":
            return sdn.create_sales_debit_note(sdn.SalesDebitNoteIn(client_id="CLI", customer_id=self.buyer, debit_note_date=on, sales_invoice_id=document_id,
                                                                    reason="undercharged", lines=lines, **how, **over), CALLER)["data"]
        if kind == "debit_note":
            return dn.create_debit_note(dn.DebitNoteIn(client_id="CLI", vendor_id=self.seller, debit_note_date=on, purchase_bill_id=document_id, reason="returned",
                                                       goods_returned=False, lines=lines, **how, **over), CALLER)["data"]
        return pcn.create_purchase_credit_note(pcn.PurchaseCreditNoteIn(client_id="CLI", vendor_id=self.seller, credit_note_date=on, purchase_bill_id=document_id,
                                                                        reason="undercharged", lines=lines, **how, **over), CALLER)["data"]

    def issue(self, kind, note_id):
        return {"credit_note": lambda: cn.issue_credit_note(note_id, CALLER), "sales_debit_note": lambda: sdn.issue_sales_debit_note(note_id, CALLER),
                "debit_note": lambda: dn.issue_debit_note(note_id, CALLER), "purchase_credit_note": lambda: pcn.issue_purchase_credit_note(note_id, CALLER)}[kind]()["data"]

    def issued(self, kind, document_id, amount, **over):
        return self.issue(kind, self.note(kind, document_id, amount, **over)["id"])

    # ── the books ──
    def ledger(self, needle):
        return next(a["id"] for a in self.db.rows("chart_of_accounts") if needle.lower() in a["account_name"].lower())

    def owed_by_the_customer(self):
        return account_balance(self.db, self.ledger("Trade Receivables"))

    def owed_to_the_supplier(self):
        return -account_balance(self.db, self.ledger("Trade Payables"))

    def exchange(self):
        """A gain above nil, a loss below it."""
        return -sum(account_balance(self.db, a["id"]) for a in self.db.rows("chart_of_accounts") if "(Realized)" in a["account_name"])

    def tied(self):
        """The ledger balances, and each party's account, statement and ageing report are one figure."""
        tb = trial_balance(self.db, FIRM, "CLI")
        assert tb["total_debit_paise"] == tb["total_credit_paise"]
        ar = customer_statement_service.ar_aging(self.db, FIRM, "CLI", "2025-12-31")
        ap = vendor_statement_service.ap_aging(self.db, FIRM, "CLI", "2025-12-31")
        their = customer_statement_service.generate(self.db, FIRM, "CLI", self.buyer, "2025-04-01", "2025-12-31")
        ours = vendor_statement_service.generate(self.db, FIRM, "CLI", self.seller, "2025-04-01", "2025-12-31")
        assert ar["net_receivable_paise"] == their["closing_balance_paise"] == self.owed_by_the_customer()
        assert ap["net_payable_paise"] == ours["closing_balance_paise"] == self.owed_to_the_supplier()
        return ar, ap, their, ours


@pytest.fixture
def w(monkeypatch):
    return World(monkeypatch)


#: kind -> (the document it corrects, its table, the note's table, what it moves on the document in rupees and in the currency, the party's account)
KINDS = {
    "credit_note": ("invoice", "client_sales_invoices", "credit_notes", "credited_paise", "credited_txn", "owed_by_the_customer", -1),
    "sales_debit_note": ("invoice", "client_sales_invoices", "sales_debit_notes", "debit_note_paise", "debit_note_txn", "owed_by_the_customer", 1),
    "debit_note": ("bill", "purchase_bills", "debit_notes", "debited_paise", "debited_txn", "owed_to_the_supplier", -1),
    "purchase_credit_note": ("bill", "purchase_bills", "purchase_credit_notes", "credit_note_paise", "credit_note_txn", "owed_to_the_supplier", 1),
}


# ── its currency, and the document's two amounts ─────────────────────────────

@pytest.mark.parametrize("kind", list(KINDS))
def test_a_note_takes_its_documents_currency_and_rate_and_moves_both_its_amounts(w, kind):
    doc, doc_table, table, paise, txn, owed, sign = KINDS[kind]
    document = getattr(w, doc)()
    note = w.note(kind, document, 200_00)
    assert (note["txn_currency"], float(note["exchange_rate"]), note["txn_taxable"], note["txn_total"]) == ("USD", 85.0, 200_00, 200_00)
    assert (note["taxable_amount_paise"], note["total_paise"]) == (17_000_00, 17_000_00), "its value in rupees is at the document's rate"
    before = getattr(w, owed)()
    w.issue(kind, note["id"])
    after = w.row(doc_table, document)
    assert (after[paise], after[txn]) == (17_000_00, 200_00)
    assert (after["outstanding_paise"], after["txn_outstanding"]) == (85_000_00 + sign * 17_000_00, 1_000_00 + sign * 200_00)
    assert getattr(w, owed)() == before + sign * 17_000_00
    assert w.exchange() == 0 and w.db.rows("fx_adjustments") == [], "at the document's own rate there is no exchange difference"
    w.tied()


#: The sale or purchase is taken at the note's day (88), the party's account at what the document carries (85) where it is lowered: Rs 3 on each of the 200.
OWN_DAY = {"credit_note": 600_00, "debit_note": -600_00, "sales_debit_note": 0, "purchase_credit_note": 0}


@pytest.mark.parametrize("kind", list(KINDS))
def test_at_the_rate_of_its_own_day_the_difference_is_an_exchange_gain_or_loss(w, kind):
    doc, doc_table, table, paise, _txn, owed, sign = KINDS[kind]
    document, before = getattr(w, doc)(), None
    before = getattr(w, owed)()
    w.issued(kind, document, 200_00, basis="own_day_rate", rate="88")
    note, = w.db.rows(table)
    assert note["total_paise"] == 17_000_00, "the value for GST does not move with the books' choice"
    raised = OWN_DAY[kind] == 0
    party = 17_600_00 if raised else 17_000_00          # a sum newly owed arose that day; one taken off is what the document carries
    assert (note["party_paise"], w.row(doc_table, document)[paise]) == (party, party)
    assert getattr(w, owed)() == before + sign * party
    assert w.exchange() == OWN_DAY[kind]
    kept = [(a["document_type"], a["base_delta_paise"], a["original_rate"], a["settlement_rate"]) for a in w.db.rows("fx_adjustments")]
    assert kept == ([] if raised else [(kind, OWN_DAY[kind], "85", "88")]), kept
    w.tied()


def test_profit_is_the_same_whichever_way_the_books_take_it(monkeypatch):
    def profit(basis, rate):
        w = World(monkeypatch)
        w.issued("credit_note", w.invoice(), 200_00, basis=basis, rate=rate)
        return -sum(account_balance(w.db, a["id"]) for a in w.db.rows("chart_of_accounts")
                    if (a.get("account_type") or "").lower() in ("revenue", "income", "expense")
                    or any(k in a["account_name"].lower() for k in ("sales", "exchange", "revenue")))
    assert profit("document_rate", None) == profit("own_day_rate", "88") == 68_000_00


def _in_print(words, printed) -> bool:
    """The words one after another as the Gazette prints them, a page's own heading let in between where the paragraph runs over to the next."""
    for start in (i for i in range(len(printed)) if printed[i:i + 5] == words[:5]):
        at, matched = start, 0
        while matched < len(words) and at < len(printed) and at - start < len(words) + 40:
            matched, at = matched + (printed[at] == words[matched]), at + 1
        if matched == len(words):
            return True
    return False


# ── the one question ─────────────────────────────────────────────────

def test_an_unanswered_note_is_asked_at_issue_and_issued_once_answered(w):
    note = w.note("credit_note", w.invoice(), 200_00, basis=None)
    entries = len(w.db.rows("journal_entries"))
    with pytest.raises(HTTPException) as e:
        w.issue("credit_note", note["id"])
    assert e.value.status_code == 422 and e.value.detail["code"] == "say_how_the_books_take_it" and e.value.detail["message"].endswith("Nothing was issued.")
    assert len(w.db.rows("journal_entries")) == entries
    cn.update_credit_note(note["id"], cn.CreditNoteUpdateIn(rate_basis="own_day_rate", books_rate="86"), CALLER)
    w.issue("credit_note", note["id"])
    assert w.exchange() == 200_00
    w.tied()


def test_the_rate_of_the_day_is_the_one_on_record_or_is_asked_for(w, monkeypatch):
    document = w.invoice()
    monkeypatch.setattr(note_money, "rate_on_record", lambda db, ccy, on: None)
    with pytest.raises(HTTPException) as e:
        w.note("credit_note", document, 200_00, basis="own_day_rate")
    assert e.value.status_code == 422 and "No exchange rate for USD is on record for 20 Jun 2025" in e.value.detail
    monkeypatch.setattr(note_money, "rate_on_record", lambda db, ccy, on: ("87.5", "rbi") if on == ON else None)
    note = w.note("credit_note", document, 200_00, basis="own_day_rate")
    assert (str(note["books_rate"]), note["books_rate_source"]) == ("87.5", "rbi")


def test_the_question_is_the_standards_own_words_and_starts_from_the_last_answer(w):
    from services.note_kinds import KINDS as KIND
    from services.note_question_service import note_question
    document = w.invoice()

    def asked(kind="credit_note", document_id=document):
        return note_question(w.db, KIND[kind], FIRM, "CLI", document_id, ON)
    found, said = asked()
    assert found and (said["currency"], said["minor_unit"], said["exchange_rate"], said["document_open_minor"], said["last_answer"]) == ("USD", 2, "85", 1_000_00, None)
    assert [c["rate_basis"] for c in said["choices"]] == ["document_rate", "own_day_rate"] and "Rs 85 to 1 USD" in said["choices"][0]["label"]
    printed = (Path(__file__).resolve().parents[3] / "docs/compliance/sources/accounting-standards/as-5-10-11-26-from-the-2021-rules.txt").read_text(encoding="utf-8").split()
    for part in said["standard"]:
        assert _in_print(part["words"].split(), printed), part["paragraph"]
    w.issued("credit_note", document, 200_00, basis="own_day_rate", rate="88")
    assert asked()[1]["last_answer"]["rate_basis"] == "own_day_rate" and asked("debit_note", w.bill())[1]["last_answer"]["note_date"] == ON
    assert asked("credit_note", w.invoice(currency="INR")) == (True, None), "a document in rupees has nothing to ask"
    assert asked("credit_note", "nobody's") == (False, None)


# ── what is left of it ────────────────────────────────────────────────

@pytest.mark.parametrize("paid, taken", [(1_000_00, 0), (900_00, 100_00), (0, 200_00)])
def test_a_credit_note_takes_what_is_still_owed_and_the_rest_is_the_customers_credit(w, paid, taken):
    document = w.invoice()
    if paid:
        w.receive(document, paid)
    got = w.issued("credit_note", document, 200_00)
    after, note = w.row("client_sales_invoices", document), w.row("credit_notes", got["id"])
    left = 200_00 - taken
    assert (after["credited_txn"], after["credited_paise"], after["txn_outstanding"]) == (taken, taken * 85, 1_000_00 - paid - taken)
    assert after["status"] == ("paid" if paid == 1_000_00 else "paid" if paid == 900_00 else "partially_paid")
    assert (note["applied_txn"], note["applied_paise"], note["left_paise"]) == (taken, taken * 85, left * 85)
    ar, _ap, _s, _v = w.tied()
    credit = [a for a in ar["advances"] if a["kind"] == "credit_note"]
    assert [(a["document_no"], a["unapplied_paise"], a["unapplied_foreign_minor"]) for a in credit] == ([(note["credit_note_no"], left * 85, left)] if left else [])
    assert w.owed_by_the_customer() == (1_000_00 - paid - 200_00) * 85


def test_two_notes_cannot_be_worth_more_than_the_invoice(w):
    document = w.invoice()
    w.issued("credit_note", document, 600_00)
    second = w.note("credit_note", document, 500_00)
    from services import note_kinds, note_question_service
    said = {kind: note_question_service.note_question(w.db, note_kinds.KINDS[kind], FIRM, "CLI", document, ON)[1]["document_left_to_take_back_minor"]
            for kind in ("credit_note", "sales_debit_note")}
    assert said == {"credit_note": 400_00, "sales_debit_note": None}
    with pytest.raises(HTTPException) as e:
        w.issue("credit_note", second["id"])
    assert e.value.status_code == 422 and "400.00 USD" in str(e.value.detail), e.value.detail
    assert w.row("client_sales_invoices", document)["credited_txn"] == 600_00
    w.tied()


def test_a_note_in_rupees_on_a_paid_invoice_is_issued_and_leaves_the_customer_in_credit(w):
    """CGST Act s.34(1): goods returned after the customer paid. It was refused before, whatever the currency."""
    document = w.invoice(currency="INR", amount=1_000_00)
    w.rc.create_receipt(ReceiptIn(client_id="CLI", customer_id=w.buyer, receipt_date="2025-06-10", amount_paise=1_000_00,
                                  allocations=[ReceiptAllocationIn(sales_invoice_id=document, allocated_paise=1_000_00)]), CALLER)
    got = w.issued("credit_note", document, 200_00, basis=None)
    assert (w.row("credit_notes", got["id"])["left_paise"], w.row("client_sales_invoices", document)["status"], w.owed_by_the_customer()) == (200_00, "paid", -200_00)
    w.tied()


def test_a_note_that_raises_a_paid_invoice_reopens_it_and_is_received_in_its_currency(w):
    document = w.invoice()
    w.receive(document, 1_000_00)
    w.issued("sales_debit_note", document, 100_00, basis="own_day_rate", rate="90")
    after = w.row("client_sales_invoices", document)
    assert (after["status"], after["txn_outstanding"], after["outstanding_paise"]) == ("partially_paid", 100_00, 9_000_00)
    w.receive(document, 100_00, rate="91", on="2025-07-05")
    after = w.row("client_sales_invoices", document)
    assert (after["status"], after["txn_outstanding"], after["outstanding_paise"], w.owed_by_the_customer()) == ("paid", 0, 0, 0)
    assert w.exchange() == 100_00, "9,100 received for what was carried at 9,000"
    w.tied()


def test_a_debit_note_on_a_part_paid_bill_and_the_payment_that_clears_the_rest(w):
    document = w.bill()
    w.issued("debit_note", document, 250_00, basis="own_day_rate", rate="84")
    w.pp.create_purchase_payment(PurchasePaymentIn(client_id="CLI", vendor_id=w.seller, payment_date="2025-07-01", amount_paise=750_00, purchase_bill_id=document,
                                                   currency="USD", exchange_rate="86"), CALLER)
    after = w.row("purchase_bills", document)
    assert (after["status"], after["txn_outstanding"], after["outstanding_paise"], w.owed_to_the_supplier()) == ("paid", 0, 0, 0)
    assert w.exchange() == 250_00 - 750_00, "the purchase given back at Rs 84 against a bill at 85, and Rs 86 paid for what stood at 85"
    w.tied()


# ── a bill whose tax the client pays itself ───────────────────────────────────

@pytest.mark.parametrize("currency", ["USD", "INR"])
def test_a_note_on_a_reverse_charge_bill_leaves_the_supplier_owed_its_value_and_no_tax(w, currency):
    """CGST Act s.9(3) and (4), IGST Act s.5(3): the supplier charged none, so none comes off what it is owed."""
    rate = 85 if currency == "USD" else 1
    document = w.bill(currency=currency, gst=18.0, reverse=True)
    before = w.owed_to_the_supplier()
    assert before == 1_000_00 * rate
    note = w.issued("debit_note", document, 200_00, gst=18.0, basis="document_rate" if currency == "USD" else None)
    held = w.row("debit_notes", note["id"])
    assert (held["total_paise"], held["total_gst_paise"]) == (200_00 * rate, 36_00 * rate)
    assert w.owed_to_the_supplier() == before - 200_00 * rate
    w.tied()


# ── a draft ──────────────────────────────────────────────────────

def test_a_draft_moved_to_a_document_in_another_currency_asks_for_its_lines_again(w):
    abroad, at_home = w.invoice(), w.invoice(currency="INR")
    note = w.note("credit_note", abroad, 200_00)
    with pytest.raises(HTTPException) as e:
        cn.update_credit_note(note["id"], cn.CreditNoteUpdateIn(sales_invoice_id=at_home), CALLER)
    assert e.value.status_code == 422 and "are in USD" in e.value.detail and "in rupees" in e.value.detail
    assert w.row("credit_notes", note["id"])["sales_invoice_id"] == abroad
    cn.update_credit_note(note["id"], cn.CreditNoteUpdateIn(sales_invoice_id=at_home, lines=[w.line(500_00)]), CALLER)
    held = w.row("credit_notes", note["id"])
    assert (held["txn_currency"], held["txn_total"], held["total_paise"], held["rate_basis"]) == ("INR", None, 500_00, None)
    w.issue("credit_note", note["id"])
    w.tied()


# ── what reads it ───────────────────────────────────────────────────

def test_the_gstr1_declares_the_note_in_rupees_on_every_row(w):
    from services import gst_return_service as grs
    document = w.invoice(gst=18.0)
    w.issued("credit_note", document, 200_00, gst=18.0, basis="own_day_rate", rate="99")
    payload = grs.gstr1_from_books(w.db, FIRM, "CLI", "062025", "27ABCDE1234F1Z5")["payload"]
    note, = payload["cdnur"]
    assert (note["val"], sum(i["itm_det"]["txval"] for i in note["itms"]), sum(i["itm_det"]["iamt"] for i in note["itms"])) == (20_060.0, 17_000.0, 3_060.0)
    hsn = payload["hsn"]
    rows = hsn.get("data") or hsn.get("hsn_b2b", []) + hsn.get("hsn_b2c", [])
    assert sum(r["txval"] for r in rows) == pytest.approx(68_000.0), "Table 12 nets the note at the invoice's rate"


def test_what_is_left_of_a_note_moves_with_the_closing_rate_and_shows_in_the_exchange_reports(w):
    from services.fx_revaluation_service import fx_revaluation_service
    from services.fx_reporting_service import fx_reporting_service
    document = w.invoice()
    w.receive(document, 1_000_00)
    w.issued("credit_note", document, 200_00)
    other = w.invoice(500_00, rate="90")
    planned = fx_revaluation_service.plan(w.db, FIRM, "CLI", "2025-06-30", {"USD": "95"})
    line, = planned["rows"]
    # 500 owed at 90 less 200 in credit at 85, against 300 at 95
    assert (line["foreign_outstanding"], line["carrying_base_paise"], line["delta_paise"]) == (300_00, 45_000_00 - 17_000_00, 28_500_00 - 28_000_00)
    seen = {d["document_type"]: (d["foreign_outstanding_minor"], d["base_outstanding_paise"]) for d in fx_reporting_service.open_foreign_balances(w.db, FIRM, "CLI", "2025-12-31")["receivables"]}
    assert seen == {"sales_invoice": (500_00, 45_000_00), "credit_note": (-200_00, -17_000_00)}
    exposure, = fx_reporting_service.currency_exposure(w.db, FIRM, "CLI", "2025-12-31")["by_currency"]
    assert (exposure["receivable_foreign_minor"], exposure["receivable_base_paise"]) == (300_00, 28_000_00)
    audited = {d["document_type"]: d["rate_type"] for d in fx_reporting_service.exchange_rate_audit(w.db, FIRM, "CLI")["documents"]}
    assert audited["credit_note"] == "document_rate"
    assert w.row("client_sales_invoices", other)["txn_outstanding"] == 500_00


@pytest.mark.parametrize("kind, books, gain", [("credit_note", "90", -1_000_00), ("debit_note", "90", 1_000_00)])
def test_what_is_left_goes_to_another_document_with_its_exchange_difference(w, kind, books, gain):
    """200 carried at 85 against a document booked at 90: Rs 1,000, a loss on a customer's invoice and a gain on a supplier's bill."""
    doc, _t, table, *_ = KINDS[kind]
    first, second = getattr(w, doc)(), getattr(w, doc)(rate=books)
    w.set(KINDS[kind][1], first, paid_paise=85_000_00, paid_txn=1_000_00, status="paid")
    note = w.issued(kind, first, 200_00)
    side = foreign_advance_service.SIDES[kind]
    held = foreign_advance_service.paid_row(w.db, FIRM, side, note["id"])
    at = foreign_advance_service.position(w.db, FIRM, side, held)
    assert (at["currency"], at["left"], at["carried_paise"], [d["document_id"] for d in at["documents"]]) == ("USD", 200_00, 17_000_00, [second])
    planned = foreign_advance_service.plan(w.db, FIRM, side, held, [{"document_id": second, "amount": 200_00}], "2025-07-01")
    said = foreign_advance_service.said(side, planned)
    assert said["difference_paise"] == gain, said
    with pytest.raises(HTTPException) as e:
        foreign_advance_service.plan(w.db, FIRM, side, held, [{"document_id": second, "amount": 300_00}], "2025-07-01")
    assert e.value.status_code == 422


def test_a_note_in_rupees_is_applied_with_no_exchange_difference(w):
    document, other = w.invoice(currency="INR"), w.invoice(currency="INR", amount=700_00)
    w.set("client_sales_invoices", document, paid_paise=1_000_00, status="paid")
    note = w.issued("credit_note", document, 200_00, basis=None)
    side = foreign_advance_service.SIDES["credit_note"]
    held = foreign_advance_service.paid_row(w.db, FIRM, side, note["id"])
    at = foreign_advance_service.position(w.db, FIRM, side, held)
    assert (at["currency"], at["left"], at["carried_paise"], [d["left"] for d in at["documents"]]) == ("INR", 200_00, 200_00, [700_00])
    planned = foreign_advance_service.plan(w.db, FIRM, side, held, [{"document_id": other, "amount": 150_00}], "2025-07-01")
    said = foreign_advance_service.said(side, planned)
    assert (said["difference_paise"], planned["left_after"]) == (0, 50_00), planned


def test_the_printed_note_is_in_rupees_and_says_what_it_is_in_its_invoices_currency(w, monkeypatch):
    import io

    import core.supabase_client as sb
    from pypdf import PdfReader

    from services import note_pdf_service
    monkeypatch.setattr(sb, "get_supabase", lambda: w.db)
    monkeypatch.setattr(note_pdf_service, "get_supabase", lambda: w.db)
    w.set("clients", "CLI", legal_name="Exporter Private Limited")
    note = w.issued("credit_note", w.invoice(), 200_00)
    body, _name = note_pdf_service.get_note_pdf("credit", note["id"], FIRM)
    said = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(body)).pages).split())
    assert "In USD, the currency of the invoice it corrects: 200.00 USD. The figures above are in rupees, at that invoice's rate of Rs. 85 to 1 USD." in said
    assert "17,000.00" in said


# ── what an independent reading of this found before it went out ──────────────────────────────────

def _paid(w, kind, currency="INR", amount=1_000_00):
    """A document of that kind, settled in full, as a payment leaves it; no entry of the payment, which nothing here asks."""
    doc, table, *_ = KINDS[kind]
    document = getattr(w, doc)(amount, currency=currency)
    abroad = {"paid_txn": amount} if currency != "INR" else {}
    w.set(table, document, paid_paise=w.row(table, document)["outstanding_paise"], status="paid", **abroad)
    return document


@pytest.mark.parametrize("kind", list(KINDS))
def test_a_draft_two_requests_read_is_issued_by_one_of_them(w, monkeypatch, kind):
    """Two clicks, or a request sent again after the answer was lost. Both read a draft; the document moves once and the second is told why nothing happened."""
    from services import note_kinds
    from services.phase2_journal_service import phase2_journal_service
    doc, table, notes, moves, _txn, account, sign = KINDS[kind]
    document = getattr(w, doc)()
    note = w.note(kind, document, 200_00)
    real, second = phase2_journal_service._journal_for_a_note, []

    def twice(k, row, *a, **more):
        if not second:
            second.append(True)
            w.issue(kind, note["id"])                                            # the other request, all of it, between this one's reading and its posting
        return real(k, row, *a, **more)
    monkeypatch.setattr(phase2_journal_service, "_journal_for_a_note", twice)
    before = getattr(w, account)()
    with pytest.raises(HTTPException) as e:
        w.issue(kind, note["id"])
    assert e.value.status_code == 409 and "not a draft any more" in e.value.detail and note_kinds.KINDS[kind].note in e.value.detail
    assert w.row(table, document)[moves] == 17_000_00 and getattr(w, account)() - before == sign * 17_000_00
    assert len([x for x in w.db.rows("journal_entries") if x.get("source_id") == note["id"]]) == 1 and w.row(notes, note["id"])["status"] == "issued"
    w.tied()


def test_a_payment_that_lands_while_a_note_is_being_issued_is_worked_out_again(w, monkeypatch):
    """The invoice owed 1,000 when the note was worked out and nothing by the time the database locked it: the note takes nothing off it and all of it is the customer's credit."""
    from services.phase2_journal_service import phase2_journal_service
    document = w.invoice()
    note = w.note("credit_note", document, 200_00)
    real, came = phase2_journal_service._journal_for_a_note, []

    def meanwhile(*a, **more):
        if not came:
            came.append(w.receive(document, 1_000_00))
        return real(*a, **more)
    monkeypatch.setattr(phase2_journal_service, "_journal_for_a_note", meanwhile)
    w.issue("credit_note", note["id"])
    stored = w.row("credit_notes", note["id"])
    assert (stored["applied_paise"], stored["left_paise"], w.row("client_sales_invoices", document)["credited_paise"]) == (0, 17_000_00, 0) and came
    w.tied()


@pytest.mark.parametrize("kind", list(KINDS))
def test_a_document_an_issued_note_names_is_not_cancelled_though_the_note_moved_nothing_on_it(w, kind):
    """A note on a paid document leaves the document's own figures alone, which is all the cancel used to ask."""
    doc, table, notes, moves, *_ = KINDS[kind]
    document = _paid(w, kind)
    note = w.issued(kind, document, 200_00, basis=None)
    w.set(table, document, paid_paise=0, status="issued" if doc == "invoice" else "received", **{moves: 0})     # the payment reversed since, and the note's move read as nil
    cancel = w.si.cancel_invoice if doc == "invoice" else w.pb.cancel_purchase_bill
    with pytest.raises(HTTPException) as e:
        cancel(document, CALLER)
    number = w.row(notes, note["id"])["credit_note_no" if "credit" in notes else "debit_note_no"]
    assert e.value.status_code == 409 and number in e.value.detail and "cannot be cancelled" in e.value.detail
    assert w.row(table, document)["status"] != "cancelled"


def test_a_draft_note_does_not_stop_a_cancellation(w):
    document = w.invoice(currency="INR")
    w.note("credit_note", document, 200_00, basis=None)
    assert w.si.cancel_invoice(document, CALLER)["success"] is True


def test_goods_sent_back_after_the_bill_was_paid_are_seen_by_the_tds_register(w):
    """The bill's own figures stay nil, and the tax withheld on it was worked out on what has now come back."""
    from services.tds_register_service import notes_against_bill
    document = _paid(w, "debit_note")
    assert notes_against_bill(w.db, FIRM, w.row("purchase_bills", document)) == (0, 0)
    w.issued("debit_note", document, 200_00, basis=None)
    bill = w.row("purchase_bills", document)
    assert bill["debited_paise"] in (0, None) and notes_against_bill(w.db, FIRM, bill) == (200_00, 0)


def test_the_check_of_the_books_counts_what_is_held_against_no_document(w):
    """Verify Books sets each party ledger beside what the documents owe. What is left of a note, and money received before its invoice, stand in the ledger against none."""
    from types import SimpleNamespace
    from services import reconciliation_service as books
    receivable, payable = _paid(w, "credit_note"), _paid(w, "debit_note")
    cash = {"entry_type": "Journal", "is_posted": True, "firm_id": FIRM, "client_id": "CLI"}
    for ref, day, dr, cr in (("CASH-1", "2025-06-10", "Bank", "Trade Receivables"), ("CASH-2", "2025-06-10", "Trade Payables", "Bank")):      # the entries of the two payments above
        entry = w.db.seed("journal_entries", {**cash, "reference_no": ref, "entry_date": day})
        for needle, side in ((dr, "debit_paise"), (cr, "credit_paise")):
            w.db.seed("journal_lines", {"journal_entry_id": entry["id"], "account_id": w.ledger(needle), "debit_paise": 0, "credit_paise": 0, side: 1_000_00})
    w.issued("credit_note", receivable, 200_00, basis=None)
    w.issued("debit_note", payable, 300_00, basis=None)
    w.rc.create_receipt(ReceiptIn(client_id="CLI", customer_id=w.buyer, receipt_date="2025-06-12", amount_paise=50_00, allocations=[]), CALLER)

    def found():
        entries: dict = {}
        for x in w.db.rows("journal_lines"):
            entries.setdefault(x["journal_entry_id"], SimpleNamespace(lines=[])).lines.append(
                SimpleNamespace(account_id=x["account_id"], debit_paise=int(x.get("debit_paise") or 0), credit_paise=int(x.get("credit_paise") or 0)))
        return books.check_ar_subledger_vs_gl(w.db, FIRM, "CLI", entries) + books.check_ap_subledger_vs_gl(w.db, FIRM, "CLI", entries)
    assert (w.owed_by_the_customer(), w.owed_to_the_supplier()) == (-250_00, -300_00) and found() == []
    w.db.seed("client_sales_invoices", {"firm_id": FIRM, "client_id": "CLI", "customer_id": w.buyer, "status": "issued", "total_paise": 7_00, "paid_paise": 0})
    odd, = found()
    assert (odd["check_name"], odd["amount_paise"]) == ("ar_subledger_vs_gl", -7_00) and "in credit" in odd["summary"]


def test_a_rate_typed_over_the_one_on_record_is_called_that_in_the_audit(w, monkeypatch):
    from services.fx_reporting_service import fx_reporting_service
    document = w.invoice()
    monkeypatch.setattr(note_money, "rate_on_record", lambda *a, **k: ("86", "RBI reference rate"))
    w.issued("credit_note", document, 100_00, basis="own_day_rate", rate="87")
    w.issued("credit_note", document, 100_00, basis="own_day_rate", rate="86")
    w.issued("credit_note", document, 100_00)
    said = [(d["exchange_rate"], d["rate_overridden"]) for d in fx_reporting_service.exchange_rate_audit(w.db, FIRM, "CLI")["documents"] if d["document_type"] == "credit_note"]
    assert sorted(said) == [("85", False), ("86", False), ("87", True)]
