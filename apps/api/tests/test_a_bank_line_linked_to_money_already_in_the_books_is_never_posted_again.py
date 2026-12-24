"""A bank line linked to a receipt, a payment or a journal that is already in the books is tied to that entry and posts nothing.

WHAT WAS WRONG. Recording a receipt on its own screen posts Dr Bank / Cr Trade Receivables. When the bank statement brought the same money,
the line was offered that receipt ("exact amount"), linking it gave the line the category Customer Payment, and passing it posted the
category: a SECOND Dr Bank / Cr Trade Receivables for one receipt of money. The same for a supplier payment. The balance sheet still
balanced, so nothing said so; the bank ledger, the customer's balance and the reconciliation were each out by the whole amount. Found on
24-12-2026 while driving the bank screen over a seeded company; production held no such line (every linked line there points at its
document's own entry), because until then nobody had recorded a receipt first and linked it from the bank afterwards.

WHAT IS HELD HERE
  * passing such a line writes no journal, leaves the bank's ledger where the document put it and marks the line in the books against the
    document's own entry, through the row's Pass and through the direct post alike;
  * a link the tie would refuse is refused at the click, in the tie's words, and a document with no entry says so;
  * the offers: only entries that moved THIS bank by exactly this amount are money already in the books. An invoice's or a bill's own
    booking entry is not, so one open bill of the amount is one document and not two;
  * the bank prints the invoice's number: among several of one amount that one is the answer, unless the money may already be in the books.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.banking import entry as E
from domain.banking.matcher import Candidate, rank_suggestions
from domain.banking.narration import prints_number
from services import bank_tie_service
from services.bank_entry_service import bank_entry_service
from services.bank_matching_service import bank_matching_service as matching
from services.bank_posting_service import bank_posting_service as posting
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "firm-1", "client-1"
AMOUNT = 50_000_00


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr("services.audit_service.log_event", lambda *a, **k: None, raising=False)
    import services.bank_matching_service as bms
    import services.bank_posting_service as bps
    monkeypatch.setattr(bps.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(bms.timeline_service, "log", lambda *a, **k: None)


def _db(*, money_in=True, day="2025-11-01", narration="NEFT CR ACME") -> FakeDB:
    db = FakeDB()
    db.seed("bank_accounts", {"id": "ba-1", "firm_id": FIRM, "client_id": CLIENT, "coa_account_id": "acc-bank", "currency": "INR"})
    db.seed("bank_statements", {"id": "st-1", "firm_id": FIRM, "client_id": CLIENT, "bank_account_id": "ba-1"})
    db.seed("bank_transactions", {
        "id": "t1", "firm_id": FIRM, "client_id": CLIENT, "statement_id": "st-1", "transaction_date": day, "description": narration,
        "debit_paise": 0 if money_in else AMOUNT, "credit_paise": AMOUNT if money_in else 0, "match_status": "unmatched",
        "posted_journal_id": None, "matched_entity_type": None, "matched_entity_id": None, "category": None, "account_id": None})
    for aid, name, key in (("acc-bank", "Demo Bank", None), ("acc-ar", "Trade Receivables", "ar"), ("acc-ap", "Trade Payables", "ap")):
        db.seed("chart_of_accounts", {"id": aid, "firm_id": FIRM, "client_id": CLIENT, "account_name": name, "system_account_key": key,
                                      "account_type": "Asset", "is_active": True})
    return db


DOCUMENTS = {"receipt": ("receipts", "receipt", "receipt_no", True), "purchase_payment": ("purchase_payments", "purchase_payment", "payment_no", False),
             "journal_entry": (None, "payroll_disbursement", None, False)}


def _booked(db, kind, *, doc="d1", entry="je-1", amount=AMOUNT, day="2025-11-01", **state):
    """The document as its own screen records it: its row, and the entry that moved the bank."""
    table, source, number, money_in = DOCUMENTS[kind]
    if table:
        db.seed(table, {"id": doc, "firm_id": FIRM, "client_id": CLIENT, number: f"NO-{doc}", "amount_paise": amount,
                        "journal_entry_id": entry, "is_reversed": bool(state.get("is_reversed"))})
    db.seed("journal_entries", {"id": entry, "firm_id": FIRM, "client_id": CLIENT, "entry_date": day, "reference_no": f"NO-{doc}",
                                "voucher_no": None, "narration": "Recorded on its own screen", "source_type": source, "source_id": doc,
                                "deleted_at": None, "is_posted": True, "is_reversed": False, "reversal_of": None, **state})
    bank = {"debit_paise": amount, "credit_paise": 0} if money_in else {"debit_paise": 0, "credit_paise": amount}
    other = {"debit_paise": bank["credit_paise"], "credit_paise": bank["debit_paise"]}
    db.seed("journal_lines", {"id": f"{entry}-b", "journal_entry_id": entry, "account_id": "acc-bank", **bank})
    db.seed("journal_lines", {"id": f"{entry}-o", "journal_entry_id": entry, "account_id": "acc-ar" if money_in else "acc-ap", **other})
    return doc if table else entry


def _bank_balance(db) -> int:
    return sum(r["debit_paise"] - r["credit_paise"] for r in db.rows("journal_lines") if r["account_id"] == "acc-bank")


@pytest.mark.parametrize("kind", ["receipt", "purchase_payment", "journal_entry"])
def test_passing_a_line_linked_to_money_in_the_books_moves_the_bank_once(kind):
    money_in = DOCUMENTS[kind][3]
    db = _db(money_in=money_in)
    linked = _booked(db, kind)
    before = _bank_balance(db)
    assert before == (AMOUNT if money_in else -AMOUNT)
    matching.match(db, FIRM, "t1", kind, linked)
    out = posting.post(db, FIRM, "t1", actor_id="user-1", actor_auth_id="auth-1")
    assert _bank_balance(db) == before, "the line was posted on top of the entry that had already moved the bank"
    assert len(db.rows("journal_entries")) == 1
    assert out["status"] == "posted" and out["posted_journal_id"] == "je-1" and out["tied"] is True
    line = db.rows("bank_transactions")[0]
    assert (line["match_status"], line["posted_journal_id"], line["posted_by"]) == ("posted", "je-1", "user-1")


@pytest.mark.parametrize("kind", ["receipt", "purchase_payment"])
def test_the_rows_own_pass_ties_it_too(kind):
    db = _db(money_in=DOCUMENTS[kind][3])
    matching.match(db, FIRM, "t1", kind, _booked(db, kind))
    before = _bank_balance(db)
    out = bank_entry_service.pass_entry(db, FIRM, "t1", actor_id="user-1", actor_auth_id="auth-1")
    assert out["status"] == "passed" and out["posted_journal_id"] == "je-1"
    assert _bank_balance(db) == before and len(db.rows("journal_entries")) == 1


def test_a_line_whose_link_was_made_before_this_with_a_category_is_tied_and_the_category_does_not_outlive_it():
    """The link used to write Customer Payment on the line. Untied, a line still carrying it reads as answered, and Pass would post it."""
    db = _db()
    _booked(db, "receipt")
    db.rows("bank_transactions")[0].update(matched_entity_type="receipt", matched_entity_id="d1", match_status="matched",
                                           category="Customer Payment")
    posting.post(db, FIRM, "t1", actor_id="user-1")
    assert _bank_balance(db) == AMOUNT
    posting.undo(db, FIRM, "t1", actor_id="user-1")
    line = db.rows("bank_transactions")[0]
    assert line["match_status"] == "unmatched" and line["category"] is None
    assert E.entry_state(line) == E.NEEDS_YOU, "an untied line would have been passed again by a bulk pass"
    assert _bank_balance(db) == AMOUNT, "untying reversed the receipt's own entry"


def test_the_link_itself_writes_no_category():
    db = _db()
    assert matching.match(db, FIRM, "t1", "receipt", _booked(db, "receipt"))["category"] is None


@pytest.mark.parametrize("change, words", [
    (dict(amount=40_000_00), "not the same money"),
    (dict(is_reversed=True), "was reversed"),
    (dict(day="2025-11-20"), "19 days after the bank line"),
    (dict(day="2025-03-01"), "days before the bank line"),
])
def test_a_link_the_tie_would_refuse_is_refused_at_the_click_that_makes_it(change, words):
    db = _db()
    _booked(db, "receipt", **change)
    with pytest.raises(HTTPException) as e:
        matching.match(db, FIRM, "t1", "receipt", "d1")
    assert words in e.value.detail
    assert db.rows("bank_transactions")[0]["match_status"] == "unmatched"


def test_a_receipt_another_line_already_banked_is_refused():
    db = _db()
    _booked(db, "receipt")
    db.seed("bank_transactions", {"id": "t0", "firm_id": FIRM, "client_id": CLIENT, "statement_id": "st-1", "transaction_date": "2025-11-01",
                                  "debit_paise": 0, "credit_paise": AMOUNT, "match_status": "posted", "posted_journal_id": "je-1"})
    with pytest.raises(HTTPException) as e:
        matching.match(db, FIRM, "t1", "receipt", "d1")
    assert e.value.status_code == 409 and "another bank line" in e.value.detail


def test_a_document_with_no_entry_says_so_and_does_not_fall_back_to_posting():
    db = _db()
    db.seed("receipts", {"id": "d9", "firm_id": FIRM, "client_id": CLIENT, "receipt_no": "R9", "amount_paise": AMOUNT, "journal_entry_id": None})
    db.rows("bank_transactions")[0].update(matched_entity_type="receipt", matched_entity_id="d9", match_status="matched",
                                           category="Customer Payment")
    with pytest.raises(HTTPException) as e:
        posting.post(db, FIRM, "t1")
    assert "no entry in the books" in e.value.detail and db.rows("journal_entries") == []


def test_no_gst_rate_is_stated_on_money_already_in_the_books_and_the_preview_shows_no_posting():
    db = _db()
    matching.match(db, FIRM, "t1", "receipt", _booked(db, "receipt"))
    with pytest.raises(HTTPException) as e:
        posting.post(db, FIRM, "t1", gst_rate_bps=1800)
    assert "already in the books" in e.value.detail
    seen = posting.preview(db, FIRM, "t1")
    assert seen["lines"] == [] and seen["tied_to_entry_id"] == "je-1"


def test_a_cheque_presented_weeks_after_it_was_recorded_is_the_payments():
    db = _db(money_in=False, day="2025-12-10")
    _booked(db, "purchase_payment", day="2025-11-01")
    matching.match(db, FIRM, "t1", "purchase_payment", "d1")
    assert posting.post(db, FIRM, "t1", actor_id="user-1")["posted_journal_id"] == "je-1"


# ── what is offered ──────────────────────────────────────────────────────────

def _bill(db, bid="bill-1", number="ST/251001"):
    """An open bill and its own booking entry: Dr Purchases / Cr Trade Payables. The entry has a line of the bill's amount and moves no bank."""
    if not any(v["id"] == "v1" for v in db.rows("vendors")):
        db.seed("vendors", {"id": "v1", "firm_id": FIRM, "client_id": CLIENT, "name": "Demo Steel Traders"})
    db.seed("purchase_bills", {"id": bid, "firm_id": FIRM, "client_id": CLIENT, "bill_no": number, "bill_date": "2025-10-30",
                               "total_paise": AMOUNT, "net_payable_paise": AMOUNT, "paid_paise": 0, "outstanding_paise": AMOUNT,
                               "vendor_id": "v1", "status": "unpaid", "deleted_at": None})
    db.seed("journal_entries", {"id": f"je-{bid}", "firm_id": FIRM, "client_id": CLIENT, "entry_date": "2025-10-30", "source_type": "purchase_bill",
                                "source_id": bid, "is_posted": True, "is_reversed": False, "reversal_of": None, "deleted_at": None})
    db.seed("journal_lines", {"id": f"je-{bid}-1", "journal_entry_id": f"je-{bid}", "account_id": "acc-ap", "debit_paise": 0, "credit_paise": AMOUNT})


def _offers(db):
    one = matching.suggestions(db, FIRM, "t1")["suggestions"]
    page = matching.suggestions_for_many(db, FIRM, CLIENT, db.rows("bank_transactions")[:1])["t1"]
    assert one == page, "the page and the single line answer differently"
    return one


def test_a_bills_own_booking_entry_is_not_a_second_document():
    db = _db(money_in=False, narration="NEFT DR DEMO STEEL TRADERS MUMBAI")
    _bill(db)
    offers = _offers(db)
    assert [(s["matched_entity_type"], s["matched_entity_id"]) for s in offers] == [("purchase_bill", "bill-1")]
    draft = E.from_documents(offers)
    assert draft.grade == E.GRADE_READY and "only document that fits" in draft.reason


def test_money_already_in_the_books_is_offered_as_its_document_with_the_entry_to_tie_to():
    db = _db()
    _booked(db, "receipt")
    offers = _offers(db)
    assert [(s["matched_entity_type"], s["matched_entity_id"], s["journal_entry_id"]) for s in offers] == [("receipt", "d1", "je-1")]
    assert "already in the books" in offers[0]["reasons"]


@pytest.mark.parametrize("why", ["reversed", "another line's", "another bank's", "the wrong way"])
def test_an_entry_a_tie_would_refuse_is_not_offered(why):
    db = _db()
    if why == "reversed":
        _booked(db, "receipt", is_reversed=True)
    elif why == "another line's":
        _booked(db, "receipt")
        db.seed("bank_transactions", {"id": "t0", "firm_id": FIRM, "client_id": CLIENT, "match_status": "posted", "posted_journal_id": "je-1"})
    elif why == "another bank's":
        _booked(db, "receipt")
        db.rows("journal_lines")[0]["account_id"] = "acc-other-bank"
    else:
        _booked(db, "purchase_payment")
    assert _offers(db) == []


def test_the_same_rent_every_month_offers_this_months_payment():
    db = _db(money_in=False, day="2025-11-05")
    for month in (9, 10, 11):
        _booked(db, "purchase_payment", doc=f"rent-{month}", entry=f"je-{month}", day=f"2025-{month:02d}-05")
    assert [s["matched_entity_id"] for s in _offers(db)] == ["rent-11"]
    assert len(bank_tie_service.candidates(db, FIRM, "t1")["entries"]) == 3, "the search behind Find a match still lists every one"


# ── the number the bank printed ──────────────────────────────────────────────

@pytest.mark.parametrize("narration, number, found", [
    ("NEFT CR DEMO INFRA PROJECTS PUNE DFW/25-26/0003", "DFW/25-26/0003", True),
    ("NEFT CR DEMO INFRA DFW 25 26 0003 PUNE", "DFW/25-26/0003", True),
    ("UPI/DFW25260003/ACME", "DFW/25-26/0003", True),
    ("neft cr acme inv-0042", "INV-0042", True),
    ("NEFT CR DEMO DFW/25-26/00031", "DFW/25-26/0003", False),
    ("NEFT CR 100034 ACME", "0003", False),
    ("ATM 2025 PUNE", "2025", False),
    ("NEFT CR ACME 260412", "260412", True),
    ("NEFT CR ACME", "", False),
    (None, "INV-0042", False),
])
def test_when_a_narration_prints_a_documents_number(narration, number, found):
    assert prints_number(narration, number) is found


def _invoice(n, number, day="2025-10-20", party="Acme"):
    return Candidate("sales_invoice", f"i{n}", f"{number} · {party}", AMOUNT, day, party_name=party, outstanding_paise=AMOUNT, document_no=number)


def _ranked(narration, candidates):
    from services.bank_matching_service import BankMatchingService
    return [BankMatchingService._suggestion_dict(s) for s in rank_suggestions(AMOUNT, "2025-11-01", narration, candidates)]


def test_the_printed_number_decides_between_invoices_of_one_amount():
    nearer = _invoice(1, "DFW/25-26/0038", "2025-10-31", "Agro Sheds")
    named = _invoice(2, "DFW/25-26/0003", "2025-10-02", "Infra Projects")
    ranked = _ranked("NEFT CR INFRA PROJECTS DFW/25-26/0003", [nearer, named])
    draft = E.from_documents(ranked)
    assert draft.entity_id == "i2" and draft.grade == E.GRADE_READY and "printed its number" in draft.reason
    asked = E.from_documents(_ranked("NEFT CR INFRA PROJECTS", [nearer, named]))
    assert asked.grade == E.GRADE_PROPOSED and "which one?" in asked.reason, "without the number it is still a question"


def test_a_printed_number_does_not_outvote_money_already_in_the_books():
    """The receipt may be the very money the invoice was paid with, recorded on its own screen and not yet allocated."""
    booked = Candidate("receipt", "r1", "Receipt R1", AMOUNT, "2025-11-01", journal_entry_id="je-1")
    draft = E.from_documents(_ranked("NEFT CR INFRA PROJECTS DFW/25-26/0003", [_invoice(2, "DFW/25-26/0003", party="Infra Projects"), booked]))
    assert draft.grade == E.GRADE_PROPOSED and "2 documents" in draft.reason


def test_a_long_list_of_one_amount_does_not_cut_the_money_already_in_the_books():
    """Five offers are shown. With six invoices of the amount the receipt ranked last, was cut, and the named invoice looked like the answer."""
    many = [_invoice(n, f"DFW/25-26/000{n}", "2025-10-31", party="Infra Projects") for n in range(1, 7)]
    ranked = _ranked("NEFT CR INFRA PROJECTS DFW/25-26/0003", [*many, Candidate("receipt", "r1", "Receipt R1", AMOUNT, "2025-09-15", journal_entry_id="je-1")])
    assert len(ranked) == 5 and ranked[0]["matched_entity_id"] == "i3"
    assert [s["matched_entity_type"] for s in ranked].count("receipt") == 1
    assert E.from_documents(ranked).grade == E.GRADE_PROPOSED
