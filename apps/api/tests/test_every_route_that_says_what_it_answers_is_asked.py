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
from tests._an_empty_credit_ledger import record_an_empty_ledger
from tests import _answers_checked as checked, _gstr5_books as gstr5_books, _tcs_books as collects, test_a_groups_statements_come_from_the_books as group, test_gst_return_reconciliation as rec

#: The two companies of the group (`OF_A_GROUP`), which the fixture's database has to know as clients.
ITS_CLIENTS, ITS_ROWS = {group.FIRM: [group.PARENT, group.SUB], collects.FIRM: [collects.CLIENT]}, group.ITS_ROWS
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


def _gain_waiting_for_its_cost(c: TestClient) -> object:
    made = c.post("/api/income-tax/capital-gains", json={**BOOKS, "asset_description": "Ring", "asset_type": "gold", "purchase_date": "2015-06-01",
                                                         "sale_date": "2026-06-02", "purchase_cost_paise": 100_00, "sale_value_paise": 200_00, "transfer_expense_paise": 0})
    assert made.status_code == 200, made.text
    return c.put(f"/api/income-tax/capital-gains/{made.json()['data']['id']}/selling-cost", json={"transfer_expense_paise": None})     # taken back, so it waits again


def _block_fact(c: TestClient, door: str, fact: dict) -> object:
    block = {**BOOKS, "financial_year": "2026-27", "block_key": "Plant and machinery 15%"}
    made = c.put("/api/income-tax/section-32/blocks", json={**block, "rate_percent": 15, "opening_wdv_paise": 100_000_00})
    assert made.status_code == 200, made.text
    return c.put(f"/api/income-tax/section-32/blocks/{door}", json={**block, **fact})


#: handler -> how a screen asks it. `at` holds the ids of the books' own invoice, bill, receipt, payment, journal and bank line.
ASKS: dict[str, Callable[[TestClient, dict], object]] = {
    "routers.payroll.get_work_states": lambda c, at: c.get("/api/payroll/work-states"),
    "routers.income_tax.set_section_32_block_remains": lambda c, at: _block_fact(c, "remains", {"assets_remain": True}),
    "routers.income_tax.set_section_32_block_selling_cost": lambda c, at: _block_fact(c, "selling-cost", {"transfer_expense_paise": 1_500_00}),
    "routers.income_tax.record_the_cost_of_selling": lambda c, at: _gain_waiting_for_its_cost(c),
    "routers.sales_invoices.list_invoices": lambda c, at: c.get("/api/sales-invoices/", params=BOOKS),
    "routers.sales_invoices.get_invoice": lambda c, at: c.get(f"/api/sales-invoices/{at['invoice']}"),
    "routers.purchase_bills.list_purchase_bills": lambda c, at: c.get("/api/purchase-bills/", params=BOOKS),
    "routers.purchase_bills.get_purchase_bill": lambda c, at: c.get(f"/api/purchase-bills/{at['bill']}"),
    "routers.receipts.list_receipts": lambda c, at: c.get("/api/receipts/", params=BOOKS),
    "routers.purchase_payments.list_purchase_payments": lambda c, at: c.get("/api/purchase-payments", params=BOOKS),
    "routers.accounting.list_journals_queue": lambda c, at: c.get("/api/accounting/journals", params={**BOOKS, "status": "all"}),
    "routers.accounting.get_journal_entry": lambda c, at: c.get(f"/api/accounting/journal/{at['journal']}"),
    "routers.note_currency.read_note_currency": lambda c, at: c.get("/api/note-currency/credit_note", params={**BOOKS, "document_id": at["invoice"]}),
    "routers.tax_heads.read_tax_heads": lambda c, at: c.get("/api/tax-heads", params={**BOOKS, "side": "sale", "party_id": "CUST1"}),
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
    "routers.inventory.find_stock_movement": lambda c, at: c.get(f"/api/inventory/movements/{at['movement']}", params=BOOKS),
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


#: A group's statements are asked of two companies whose books are both kept here, one of them bought by the other.
_OURS = {"client_id": group.PARENT}
_THAT_YEAR = {**_OURS, "financial_year": group.YEAR}


def _in_two_steps(holding_bps: int = 8_000) -> dict:
    """The subsidiary with a second lot of shares, so an answer's list of them has one in it to hold to what the route says."""
    more = [{"changed_on": "2025-10-01", "bps": 500, "equity": 3_00_000_00, "profit_before": 20_000_00}]
    return group._sharda(holding_bps=holding_bps, holding_changes=more).model_dump(mode="json")


def _member(c: TestClient) -> object:
    return c.post("/api/consolidation/members", json=_in_two_steps())


def _their_id(c: TestClient) -> str:
    return _member(c).json()["data"]["id"]


def _adjustment(c: TestClient, door: str = "", words: str = "Rent") -> object:
    body = {**_THAT_YEAR, "kind": "transaction", "debit": "Revenue from operations", "credit": "Other expenses", "amount_paise": 25_000_00, "words": words}
    return c.put(f"/api/consolidation/adjustments/{door}", json=body) if door else c.post("/api/consolidation/adjustments", json=body)


def _asked_of_the_group(c: TestClient, door: str, **more) -> object:
    """With a member in it and something taken out between them, so no list of the answer is empty for want of one."""
    _their_id(c), _adjustment(c)
    return c.get(f"/api/consolidation/{door}", params={**_OURS, **more})


OF_A_GROUP: dict[str, Callable[[TestClient], object]] = {
    "routers.consolidation.list_group_members": lambda c: _asked_of_the_group(c, "members"),
    "routers.consolidation.add_group_member": _member,
    "routers.consolidation.change_group_member": lambda c: c.put(f"/api/consolidation/members/{_their_id(c)}", json=_in_two_steps(7_500)),
    "routers.consolidation.remove_group_member": lambda c: c.delete(f"/api/consolidation/members/{_their_id(c)}", params=_OURS),
    "routers.consolidation.state_a_members_year": lambda c: c.put(f"/api/consolidation/members/{_their_id(c)}/year", json={**_THAT_YEAR, "policy_note": "Stock at FIFO"}),
    "routers.consolidation.interest_at_control": lambda c: c.get("/api/consolidation/interest-at-control",
                                                                 params={**_OURS, "member_client_id": group.SUB, "control_from": "2025-04-01"}),
    "routers.consolidation.what_is_between_the_companies": lambda c: _asked_of_the_group(c, "between", financial_year=group.YEAR),
    "routers.consolidation.add_group_adjustment": _adjustment,
    "routers.consolidation.change_group_adjustment": lambda c: _adjustment(c, _adjustment(c).json()["data"]["id"], "Rent and power"),
    "routers.consolidation.remove_group_adjustment": lambda c: c.delete(f"/api/consolidation/adjustments/{_adjustment(c).json()['data']['id']}", params=_OURS),
    "routers.consolidation.group_statements": lambda c: _asked_of_the_group(c, "statements", financial_year=group.YEAR),
}


#: The tax a client collected from its buyers is asked of one that did (`tests/_tcs_books.py`).
_SELLS_SCRAP = {"client_id": collects.CLIENT}
OF_A_COLLECTOR: dict[str, Callable[[TestClient], object]] = {
    "routers.sales_invoices.tcs_choices": lambda c: c.get("/api/sales-invoices/tcs-choices", params={"invoice_date": "2026-10-12"}),
    "routers.sales_invoices.tcs_preview": lambda c: c.post("/api/sales-invoices/tcs-preview", json={
        **_SELLS_SCRAP, "customer_id": "NOPAN", "invoice_date": "2026-10-12", "taxable_paise": 1_00_000_00, "payable_paise": 1_18_000_00, "tcs": {"kind": "scrap"}}),
    "routers.tds.compute_27eq_from_books": lambda c: c.post("/api/tds/27eq/from-books", json={**_SELLS_SCRAP, "financial_year": "2026-27", "quarter": "Q3"}),
    "routers.tds_statement_file.record_what_the_statement_asks_of_a_customer": lambda c: c.put("/api/tds/statement-file/customer",
                                                                        json={**_SELLS_SCRAP, "customer_id": "NOPAN", "status": 2, "opts_out": False}),
}


@pytest.fixture
def for_a_collector(monkeypatch):
    from routers import tds_statement_file
    db = collects.a_client_that_collects(monkeypatch)
    monkeypatch.setattr(tds_statement_file, "log_event", lambda *a, **k: None, raising=False)
    db.seed("client_statutory_identity", {"firm_id": collects.FIRM, "client_id": collects.CLIENT, "tan": "PNES12345B"})
    next(r for r in db.rows("clients") if r["id"] == collects.CLIENT).update({"legal_name": "Shree Scrap Traders", "pan": "AAPFU0939F", "address_line1": "12 Station Road", "city": "Pune", "state": "Maharashtra", "pincode": "411001"})
    collects.issued(db, "SC-1")
    collects.challan(db, 2_360)
    yield from _signed_in(collects.FIRM)


@pytest.fixture
def for_a_group():
    db = group.two_companies()
    db.seed("customers", {"firm_id": group.FIRM, "client_id": group.PARENT, "name": "Sharda Tools", "pan": "AABCU9603R", "opening_balance_paise": 0})
    db.seed("client_sales_invoices", {"firm_id": group.FIRM, "client_id": group.PARENT, "customer_id": db.rows("customers")[-1]["id"], "invoice_no": "M-1",
                                      "invoice_date": "2025-09-01", "total_paise": 118_000_00, "taxable_amount_paise": 100_000_00, "status": "issued", "deleted_at": None})
    yield from _signed_in(group.FIRM)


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
    from routers import accounting, banking, credits_held, gst_workspace, inventory, purchase_payments, receipts
    monkeypatch.setattr(rec, "GSTIN", MONTH["gstin"])
    db = rec._setup(monkeypatch)
    rec.wire_e2e(monkeypatch, db, [receipts, purchase_payments, gst_workspace, accounting, banking, credits_held, inventory])
    record_an_empty_ledger(db, firm_id=rec.FIRM, client_id="CLI", gstin=MONTH["gstin"], window_start="2026-09-01")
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
    movement = db.seed("inventory_stock_ledger", {"firm_id": rec.FIRM, "client_id": "CLI", "service_catalogue_id": "ITEM", "movement_date": "2026-09-28"})["id"]
    return {"invoice": invoice, "bill": bill, "receipt": receipt, "payment": payment, "journal": entry["id"], "bank_line": bank_line, "movement": movement}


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


@pytest.mark.parametrize("name", sorted(OF_A_GROUP))
def test_a_groups_answers_are_what_they_say(name, for_a_group):
    _read(name, lambda: OF_A_GROUP[name](for_a_group))


@pytest.mark.parametrize("name", sorted(OF_A_COLLECTOR))
def test_the_tax_collected_from_buyers_answers_what_it_says(name, for_a_collector):
    _read(name, lambda: OF_A_COLLECTOR[name](for_a_collector))


def test_every_declared_route_is_asked():
    asked = set(ASKS) | set(OF_THE_LEDGER) | set(OF_A_NON_RESIDENT) | set(OF_A_GROUP) | set(OF_A_COLLECTOR)
    declared = _declared()
    assert len(declared) >= 20
    assert declared == asked, f"say how a screen asks: {sorted(declared - asked)}; says nothing of its answer any more: {sorted(asked - declared)}"
