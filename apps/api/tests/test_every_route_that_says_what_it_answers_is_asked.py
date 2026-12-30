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
from tests import _answers_checked as checked, test_gst_return_reconciliation as rec

BOOKS = {"client_id": "CLI"}
MONTH = {**BOOKS, "period": "092026", "gstin": "27AAACA1234A1ZK"}
YEAR = {**BOOKS, "start_date": "2026-04-01", "end_date": "2027-03-31"}

#: handler -> how a screen asks it. `at` holds the ids of the books' own invoice, bill, receipt, payment, journal and bank line.
ASKS: dict[str, Callable[[TestClient, dict], object]] = {
    "routers.sales_invoices.list_invoices": lambda c, at: c.get("/api/sales-invoices/", params=BOOKS),
    "routers.sales_invoices.get_invoice": lambda c, at: c.get(f"/api/sales-invoices/{at['invoice']}"),
    "routers.purchase_bills.list_purchase_bills": lambda c, at: c.get("/api/purchase-bills/", params=BOOKS),
    "routers.purchase_bills.get_purchase_bill": lambda c, at: c.get(f"/api/purchase-bills/{at['bill']}"),
    "routers.receipts.list_receipts": lambda c, at: c.get("/api/receipts/", params=BOOKS),
    "routers.receipts.get_receipt": lambda c, at: c.get(f"/api/receipts/{at['receipt']}"),
    "routers.purchase_payments.list_purchase_payments": lambda c, at: c.get("/api/purchase-payments", params=BOOKS),
    "routers.purchase_payments.get_purchase_payment": lambda c, at: c.get(f"/api/purchase-payments/{at['payment']}"),
    "routers.accounting.list_journals_queue": lambda c, at: c.get("/api/accounting/journals", params={**BOOKS, "status": "all"}),
    "routers.accounting.get_journal_entry": lambda c, at: c.get(f"/api/accounting/journal/{at['journal']}"),
    "routers.note_currency.read_note_currency": lambda c, at: c.get("/api/note-currency/credit_note", params={**BOOKS, "document_id": at["invoice"]}),
    "routers.gst.gstr1_from_books_endpoint": lambda c, at: c.post("/api/gst/gstr1/from-books", json=MONTH),
    "routers.gst.gstr1_with_amendments_endpoint": lambda c, at: c.post("/api/gst/gstr1/with-amendments", json=MONTH),
    "routers.gst.gstr3b_from_books_endpoint": lambda c, at: c.post("/api/gst/gstr3b/from-books", json=MONTH),
    "routers.gst_workspace.build_and_keep_gstr1": lambda c, at: c.post("/api/gst-workspace/gstr1/build", json=MONTH),
    "routers.gst_workspace.build_and_keep_gstr3b": lambda c, at: c.post("/api/gst-workspace/gstr3b/build", json=MONTH),
    "routers.banking.set_bank_transaction_cost_centre": lambda c, at: c.put(f"/api/banking/transactions/{at['bank_line']}/cost-centre", json={"cost_centre_id": None}),
}
#: The statements are read off the product's own in-memory ledger: its database half is a set of SQL functions, which the double does not run and
#: `tests/test_cash_flow_sql_parity_pg.py` and its neighbours hold to this one.
OF_THE_SEED: dict[str, Callable[[TestClient], object]] = {
    "routers.accounting.get_trial_balance": lambda c: c.get("/api/accounting/trial-balance", params={"as_of_date": "2026-03-31"}),
    "routers.accounting.get_profit_loss": lambda c: c.get("/api/accounting/profit-loss", params={"start_date": "2025-04-01", "end_date": "2026-03-31"}),
    "routers.accounting.get_balance_sheet": lambda c: c.get("/api/accounting/balance-sheet", params={"as_of_date": "2026-03-31"}),
    "routers.accounting.get_cash_flow": lambda c: c.get("/api/accounting/cash-flow", params={"start_date": "2025-04-01", "end_date": "2026-03-31"}),
    "routers.accounting.get_ledger": lambda c: c.get("/api/accounting/ledger", params={"account_id": _an_account(c), "limit": 5, "start_date": "2025-04-01", "end_date": "2026-03-31"}),
}


def _an_account(client: TestClient) -> str:
    """The first ledger of the seed's own trial balance with something in it."""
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


@pytest.fixture
def client():
    yield from _signed_in(rec.FIRM)


@pytest.fixture
def of_the_seeds_firm():
    yield from _signed_in("firm-001")


@pytest.fixture
def books(monkeypatch) -> dict:
    """One invoice part received, one bill part paid, and the entries they made."""
    from routers import accounting, banking, gst_workspace, purchase_payments, receipts
    monkeypatch.setattr(rec, "GSTIN", MONTH["gstin"])
    db = rec._setup(monkeypatch)
    rec.wire_e2e(monkeypatch, db, [receipts, purchase_payments, gst_workspace, accounting, banking])
    invoice = rec._issue_invoice(db, "INV-0001", 1000000, 90000, 90000, date="2026-09-10")
    bill = rec._receive_bill(db, "GS/2026/114", 500000, date="2026-09-12")["id"]
    receipt = receipts.create_receipt(ReceiptIn(client_id="CLI", customer_id="CUST1", receipt_date="2026-09-20", amount_paise=500000,
                                                allocations=[ReceiptAllocationIn(sales_invoice_id=invoice, allocated_paise=500000)]), rec.CALLER)["data"]["id"]
    payment = purchase_payments.create_purchase_payment(PurchasePaymentIn(client_id="CLI", vendor_id="VEND1", payment_date="2026-09-25", amount_paise=200000,
                                                                         purchase_bill_id=bill), rec.CALLER)["data"]["id"]
    entry = db.rows("journal_entries")[0]
    ledgers = {a["id"]: {"account_name": a["account_name"], "account_code": a.get("account_code")} for a in db.rows("chart_of_accounts")}
    # PostgREST hands an entry's lines over inside the entry; the double keeps the two tables apart.
    entry["lines"] = [{**line, "account": ledgers[line["account_id"]]} for line in db.rows("journal_lines") if line["journal_entry_id"] == entry["id"]]
    bank_line = db.seed("bank_transactions", {"firm_id": rec.FIRM, "client_id": "CLI", "transaction_date": "2026-09-28", "description": "Rent", "debit_paise": 100000})["id"]
    return {"invoice": invoice, "bill": bill, "receipt": receipt, "payment": payment, "journal": entry["id"], "bank_line": bank_line}


def _lists(value: object) -> list[list]:
    """Every list in an answer, however deep."""
    inside = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return ([value] if isinstance(value, list) else []) + [found for part in inside for found in _lists(part)]


def _read(name: str, ask: Callable[[], object]) -> None:
    before = checked.READ.get(name, 0)
    answer = ask()
    assert answer.status_code == 200, f"{name}: {answer.status_code} {answer.text[:400]}"
    assert checked.READ.get(name, 0) > before, f"{name} answered and the check did not read it"
    lists = _lists(answer.json()["data"])
    assert not lists or any(lists), f"{name} answered with nothing in any of its lists, so nothing in them was held to what it says"


@pytest.mark.parametrize("name", sorted(ASKS))
def test_a_declared_route_answers_what_it_says(name, client, books):
    _read(name, lambda: ASKS[name](client, books))


@pytest.mark.parametrize("name", sorted(OF_THE_SEED))
def test_a_statement_answers_what_it_says(name, of_the_seeds_firm):
    _read(name, lambda: OF_THE_SEED[name](of_the_seeds_firm))


def test_every_declared_route_is_asked():
    asked = set(ASKS) | set(OF_THE_SEED)
    declared = _declared()
    assert len(declared) >= 20
    assert declared == asked, f"say how a screen asks: {sorted(declared - asked)}; says nothing of its answer any more: {sorted(asked - declared)}"
