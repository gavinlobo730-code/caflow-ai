"""Every route that says what it answers is asked here once, over one small set of books, and what it says is what it answers (POST-A-033).

`tests/_answers_checked.py` holds a declared route to its model in any test that reaches it, and says nothing of one no test reaches: the trial balance, the balance
sheet and the cash flow statement were declared on 29-12-2026 and had not been asked by a single test until this one. So each declared route has a line in `ASKS` that
asks it as a screen does, a route without one fails, and its answer has to have been read by the check.
"""
from __future__ import annotations

import importlib
import pkgutil
from typing import Callable

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from models.invoices import PurchasePaymentIn, ReceiptAllocationIn, ReceiptIn
from tests import _answers_checked as checked, _gstr5_books as gstr5_books, test_gst_return_reconciliation as rec

BOOKS = {"client_id": "CLI"}
MONTH = {**BOOKS, "period": "092026", "gstin": "27AAACA1234A1ZK"}
YEAR = {**BOOKS, "start_date": "2026-04-01", "end_date": "2027-03-31"}


def _on_account(rupees: int = 1000) -> str:
    """Money of the books' customer against no invoice: something they hold in credit."""
    from routers import receipts
    return receipts.create_receipt(ReceiptIn(client_id="CLI", customer_id="CUST1", receipt_date="2026-09-22", amount_paise=rupees * 100, allocations=[]), rec.CALLER)["data"]["id"]


def _paid_back(c: TestClient, door: str = "") -> object:
    body = {**BOOKS, "credits": [{"kind": "receipt", "credit_id": _on_account(), "amount": 40000}], "refund_date": "2026-09-25"}
    return c.post(f"/api/credits-held/customer/CUST1/refund{door}", json=body)


def _undone(c: TestClient) -> object:
    return c.post(f"/api/credits-held/refunds/{_paid_back(c).json()['data']['id']}/undo")


def _taken_back(c: TestClient, at: dict) -> object:
    held = c.get("/api/credits-held/customer/CUST1", params=BOOKS).json()["data"]["applications"]
    return c.post(f"/api/credits-held/applications/receipt/{next(a['allocation_id'] for a in held if a['document_id'] == at['invoice'])}/take-back")


#: handler -> how a screen asks it. `at` holds the ids of the books' own invoice, bill, receipt, payment, journal and bank line.
ASKS: dict[str, Callable[[TestClient, dict], object]] = {
    "routers.sales_invoices.list_invoices": lambda c, at: c.get("/api/sales-invoices/", params=BOOKS),
    "routers.sales_invoices.get_invoice": lambda c, at: c.get(f"/api/sales-invoices/{at['invoice']}"),
    "routers.purchase_bills.list_purchase_bills": lambda c, at: c.get("/api/purchase-bills/", params=BOOKS),
    "routers.purchase_bills.get_purchase_bill": lambda c, at: c.get(f"/api/purchase-bills/{at['bill']}"),
    "routers.receipts.list_receipts": lambda c, at: c.get("/api/receipts/", params=BOOKS),
    "routers.purchase_payments.list_purchase_payments": lambda c, at: c.get("/api/purchase-payments", params=BOOKS),
    "routers.accounting.list_journals_queue": lambda c, at: c.get("/api/accounting/journals", params={**BOOKS, "status": "all"}),
    "routers.accounting.get_journal_entry": lambda c, at: c.get(f"/api/accounting/journal/{at['journal']}"),
    "routers.note_currency.read_note_currency": lambda c, at: c.get("/api/note-currency/credit_note", params={**BOOKS, "document_id": at["invoice"]}),
    "routers.credits_held.read_credits_held": lambda c, at: c.get("/api/credits-held/customer/CUST1", params=BOOKS),
    "routers.credits_held.preview_a_refund": lambda c, at: _paid_back(c, "/preview"),
    "routers.credits_held.record_a_refund": lambda c, at: _paid_back(c),
    "routers.credits_held.undo_a_refund": lambda c, at: _undone(c),
    "routers.credits_held.take_an_application_back": _taken_back,
    "routers.gst.gstr1_from_books_endpoint": lambda c, at: c.post("/api/gst/gstr1/from-books", json=MONTH),
    "routers.gst.gstr1_with_amendments_endpoint": lambda c, at: c.post("/api/gst/gstr1/with-amendments", json=MONTH),
    "routers.gst.gstr3b_from_books_endpoint": lambda c, at: c.post("/api/gst/gstr3b/from-books", json=MONTH),
    "routers.gst_workspace.build_and_keep_gstr1": lambda c, at: c.post("/api/gst-workspace/gstr1/build", json=MONTH),
    "routers.gst_workspace.build_and_keep_gstr3b": lambda c, at: c.post("/api/gst-workspace/gstr3b/build", json=MONTH),
    "routers.banking.set_bank_transaction_cost_centre": lambda c, at: c.put(f"/api/banking/transactions/{at['bank_line']}/cost-centre", json={"cost_centre_id": None}),
}
#: The statements are read off an in-memory ledger: their database half is a set of SQL functions, which the double does not run and
#: `tests/test_cash_flow_sql_parity_pg.py` and its neighbours hold to it.
OF_THE_LEDGER: dict[str, Callable[[TestClient], object]] = {
    "routers.accounting.get_trial_balance": lambda c: c.get("/api/accounting/trial-balance", params={"as_of_date": "2026-03-31"}),
    "routers.accounting.get_profit_loss": lambda c: c.get("/api/accounting/profit-loss", params={"start_date": "2025-04-01", "end_date": "2026-03-31"}),
    "routers.accounting.get_balance_sheet": lambda c: c.get("/api/accounting/balance-sheet", params={"as_of_date": "2026-03-31"}),
    "routers.accounting.get_cash_flow": lambda c: c.get("/api/accounting/cash-flow", params={"start_date": "2025-04-01", "end_date": "2026-03-31"}),
    "routers.accounting.get_ledger": lambda c: c.get("/api/accounting/ledger", params={"account_id": _an_account(c), "limit": 5, "start_date": "2025-04-01", "end_date": "2026-03-31"}),
}


def _an_account(client: TestClient) -> str:
    """The first ledger of the trial balance with something in it."""
    return client.get("/api/accounting/trial-balance", params={"as_of_date": "2026-03-31"}).json()["data"]["lines"][0]["account_id"]


def _declared() -> set[str]:
    import routers
    found = set()
    for item in pkgutil.iter_modules(routers.__path__):
        module = importlib.import_module(f"routers.{item.name}")
        for route in getattr(getattr(module, "router", None), "routes", []):
            if isinstance(route, APIRoute) and "model" in (route.responses or {}).get(200, {}):
                found.add(f"{route.endpoint.__module__}.{route.endpoint.__name__}")
    return found


def _signed_in(firm_id: str):
    import main
    from core.auth import get_current_user
    main.app.dependency_overrides[get_current_user] = lambda: {**rec.CALLER, "id": "U1", "role": "Partner", "firm_id": firm_id}
    yield TestClient(main.app)
    main.app.dependency_overrides.pop(get_current_user, None)


#: The return of a non-resident taxable person is asked of one, over the month of `tests/_gstr5_books.py`.
_THEIRS = {"client_id": gstr5_books.CLIENT, "gstin": gstr5_books.NRTP, "period": gstr5_books.SEPTEMBER}


def _filed(c: TestClient) -> object:
    return c.post("/api/gstr5/filed", json={**_THEIRS, "filed_on": "2026-10-10", "arn": "AA270926000001A"})


def _off_the_books_again(c: TestClient) -> object:
    assert _filed(c).status_code == 200
    return c.post("/api/gstr5/filed/take-back", json=_THEIRS)


OF_A_NON_RESIDENT: dict[str, Callable[[TestClient], object]] = {
    "routers.gstr5.month": lambda c: c.get("/api/gstr5", params=_THEIRS),
    "routers.gstr5.record_filed": _filed,
    "routers.gstr5.take_back": _off_the_books_again,
}


@pytest.fixture
def for_a_non_resident(monkeypatch):
    from routers import gstr5
    db = gstr5_books.a_non_resident(monkeypatch)
    gstr5_books.a_busy_september(db)
    monkeypatch.setattr(gstr5, "_db", lambda: db)
    monkeypatch.setattr(gstr5, "log_event", lambda *a, **k: None)
    yield from _signed_in(gstr5_books.FIRM)


@pytest.fixture
def client():
    yield from _signed_in(rec.FIRM)


@pytest.fixture
def over_a_ledger(monkeypatch):
    """Capital brought in, a sale, its receipt and an expense, in the year the statements are asked for."""
    from domain.reporting import Account, InMemoryLedgerSource, JournalEntry, JournalLine, ReportingService
    from routers import accounting
    ledgers = [Account("bank", "1000", "Bank", "Asset", "Bank", system_key="bank"), Account("ar", "1100", "Trade Receivables", "Asset", "Receivable", system_key="ar"),
               Account("cap", "3000", "Capital", "Equity", "Capital"), Account("rev", "4000", "Sales", "Revenue"), Account("rent", "5000", "Rent", "Expense")]
    entries = [JournalEntry(id=f"e{n}", entry_date=day, client_id="CLI", firm_id=rec.FIRM, entry_type="Journal", created_at=f"{day}T00:00:00", reference_no=f"V/{n}", narration="n",
                            lines=(JournalLine(into, paise, 0), JournalLine(out_of, 0, paise)))
               for n, (day, into, out_of, paise) in enumerate([("2025-04-02", "bank", "cap", 5_000_000), ("2025-06-10", "ar", "rev", 1_180_000),
                                                               ("2025-07-01", "bank", "ar", 1_180_000), ("2025-08-01", "rent", "bank", 100_000)])]
    monkeypatch.setattr(accounting, "_reporting_service", lambda user=None: ReportingService(InMemoryLedgerSource(accounts=ledgers, entries=entries)))
    yield from _signed_in(rec.FIRM)


@pytest.fixture
def books(monkeypatch) -> dict:
    """One invoice part received, one bill part paid, and the entries they made."""
    from routers import accounting, banking, credits_held, gst_workspace, purchase_payments, receipts
    monkeypatch.setattr(rec, "GSTIN", MONTH["gstin"])
    db = rec._setup(monkeypatch)
    rec.wire_e2e(monkeypatch, db, [receipts, purchase_payments, gst_workspace, accounting, banking, credits_held])
    invoice = rec._issue_invoice(db, "INV-0001", 1000000, 90000, 90000, date="2026-09-10")
    bill = rec._receive_bill(db, "GS/2026/114", 500000, date="2026-09-12")["id"]
    receipt = receipts.create_receipt(ReceiptIn(client_id="CLI", customer_id="CUST1", receipt_date="2026-09-20", amount_paise=500000,
                                                allocations=[ReceiptAllocationIn(sales_invoice_id=invoice, allocated_paise=500000)]), rec.CALLER)["data"]["id"]
    payment = purchase_payments.create_purchase_payment(PurchasePaymentIn(client_id="CLI", vendor_id="VEND1", payment_date="2026-09-25", amount_paise=200000,
                                                                         purchase_bill_id=bill), rec.CALLER)["data"]["id"]
    # As money in dollars put against the invoice after it came in stands: that is what can be taken back here (a rupee receipt is allocated again from its own row).
    db.rows("receipts")[0].update(txn_currency="USD")
    db.rows("receipt_allocations")[0].update(applied_on="2026-09-20", advance_paise=500000, allocated_txn=6000)
    entry = db.rows("journal_entries")[0]
    ledgers = {a["id"]: {"account_name": a["account_name"], "account_code": a.get("account_code")} for a in db.rows("chart_of_accounts")}
    # PostgREST hands an entry's lines over inside the entry; the double keeps the two tables apart.
    entry["lines"] = [{**line, "account": ledgers[line["account_id"]]} for line in db.rows("journal_lines") if line["journal_entry_id"] == entry["id"]]
    bank_line = db.seed("bank_transactions", {"firm_id": rec.FIRM, "client_id": "CLI", "transaction_date": "2026-09-28", "description": "Rent", "debit_paise": 100000})["id"]
    return {"invoice": invoice, "bill": bill, "receipt": receipt, "payment": payment, "journal": entry["id"], "bank_line": bank_line}


#: A route whose answer for these books is that there is nothing to ask: a note against an invoice in rupees has no question of currency.
MAY_BE_NOTHING = {"routers.note_currency.read_note_currency"}


def _lists(value: object) -> list[list]:
    """Every list in an answer, however deep."""
    inside = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return ([value] if isinstance(value, list) else []) + [found for part in inside for found in _lists(part)]


def _read(name: str, ask: Callable[[], object]) -> None:
    before = checked.READ.get(name, 0)
    answer = ask()
    assert answer.status_code == 200, f"{name}: {answer.status_code} {answer.text[:400]}"
    assert checked.READ.get(name, 0) > before, f"{name} answered and the check did not read it"
    assert answer.json()["data"] is not None or name in MAY_BE_NOTHING, f"{name} answered with nothing, so nothing was held to what it says"
    lists = _lists(answer.json()["data"])
    assert not lists or any(lists), f"{name} answered with nothing in any of its lists, so nothing in them was held to what it says"


@pytest.mark.parametrize("name", sorted(ASKS))
def test_a_declared_route_answers_what_it_says(name, client, books):
    _read(name, lambda: ASKS[name](client, books))


@pytest.mark.parametrize("name", sorted(OF_THE_LEDGER))
def test_a_statement_answers_what_it_says(name, over_a_ledger):
    _read(name, lambda: OF_THE_LEDGER[name](over_a_ledger))


@pytest.mark.parametrize("name", sorted(OF_A_NON_RESIDENT))
def test_the_return_of_a_non_resident_answers_what_it_says(name, for_a_non_resident):
    _read(name, lambda: OF_A_NON_RESIDENT[name](for_a_non_resident))


def test_every_declared_route_is_asked():
    asked = set(ASKS) | set(OF_THE_LEDGER) | set(OF_A_NON_RESIDENT)
    declared = _declared()
    assert len(declared) >= 20
    assert declared == asked, f"say how a screen asks: {sorted(declared - asked)}; says nothing of its answer any more: {sorted(asked - declared)}"
