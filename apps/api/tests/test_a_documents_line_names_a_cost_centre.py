"""A line of a document, a bank line and an employee can name a cost centre, and their entries carry it (POST-A-965, migration 1005).

Before this a department's sales, purchases and wages reached its profit and loss only through a journal typed by hand. Held here: that each of the six documents posts
what a line sold or cost under that line's ledger AND centre, and no other leg of its entry; that a bank line does on the ledger it is passed to and never on its tax;
that a month's wages are split by the centre each payslip keeps, with what the establishment pays as one left to nobody; that another client's centre is refused at every
door; and that no figure of a document, an entry or a return moves by it. The columns, their guards and the two database functions are proven in
`test_1005_a_line_names_a_cost_centre_of_its_own_client_pg.py`.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.banking as banking
import routers.credit_notes as cn
import routers.debit_notes as dn
import routers.payroll as pay
from tests import seams
import routers.purchase_bills as pb
from services.purchase_bills import bill_creation
import routers.purchase_credit_notes as pcn
import routers.recurring_invoices as rinv
import routers.recurring_purchase_bills as rbill
import routers.sales_debit_notes as sdn
import routers.sales_invoices as si
import services.bank_cost_centre_service as bccs
import services.bank_posting_service as bps
import services.bank_split_service as bss
import services.cost_centre_service as ccs
import services.gst_return_service as grs
import services.phase2_journal_service as pjs
import services.recurring_invoice_service as recurring_invoice_service
import services.recurring_purchase_bill_service as recurring_purchase_bill_service
from domain.accounting import centre_legs
from domain.accounting.centre_legs import Leg
from models.banking import BankCostCentreIn, BankSplitLineIn
from models.invoices import PurchaseBillIn, PurchaseBillLineIn, PurchaseNoteLineIn, SalesInvoiceIn, SalesInvoiceLineIn, SalesNoteLineIn
from models.payroll import EmployeeIn, EmployeeUpdateIn
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT = "FIRM-A", "CLI"
CALLER = {"firm_id": FIRM, "id": "u-int", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}
WORKS, SHOP, THEIRS = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000a2", "00000000-0000-0000-0000-0000000000b1"
SVC = "SVC-1"


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [si, pb, cn, dn, sdn, pcn, rinv, rbill, recurring_invoice_service, recurring_purchase_bill_service, bps, bss, bccs, pjs, banking, pay, ccs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": "27AAAAA0000A1Z2", "financial_year_start": "2025-04-01"})
    d.seed("customers", {"id": "CUST1", "firm_id": FIRM, "client_id": CLIENT, "name": "Acme", "gstin": "27BBBBB1111B1ZN", "state_code": "27", "is_active": True})
    d.seed("vendors", {"id": "VEND1", "firm_id": FIRM, "client_id": CLIENT, "name": "Supplier", "state_code": "27", "gstin": "27CCCCC2222C1Z8", "tds_applicable": False})
    d.coa = seed_standard_coa(d, FIRM, CLIENT)
    for row in d.rows("chart_of_accounts"):
        row["account_type"] = {"Sales Revenue": "Revenue", "Purchases": "Expense"}.get(row["account_name"], "Liability")
    d.seed("service_catalogue", {"id": SVC, "firm_id": FIRM, "client_id": CLIENT, "name": "Materials", "kind": "service"})
    for centre, code, client in ((WORKS, "WORKS", CLIENT), (SHOP, "SHOP", CLIENT), (THEIRS, "HO", "OTHER")):
        d.seed("cost_centres", {"id": centre, "firm_id": FIRM, "client_id": client, "code": code, "name": code.title(), "is_active": True})
    d.seed("chart_of_accounts", {"id": "ACC-RENT", "firm_id": FIRM, "client_id": CLIENT, "account_name": "Rent", "account_type": "Expense", "is_active": True})
    return d


def _entry(db, source_id: str) -> dict:
    """{(ledger, centre): debits less credits} of the one live entry a document posted."""
    entries = [e for e in db.rows("journal_entries") if e.get("source_id") == source_id]
    assert len(entries) == 1, f"{len(entries)} entries for {source_id}"
    out: dict = {}
    for line in db.rows("journal_lines"):
        if line.get("journal_entry_id") == entries[0]["id"]:
            key = (line["account_id"], line.get("cost_centre_id"))
            out[key] = out.get(key, 0) + int(line.get("debit_paise") or 0) - int(line.get("credit_paise") or 0)
    return out


def _sale(rate: int, centre: str | None, model=SalesInvoiceLineIn):
    return model(service_catalogue_id=SVC, description="work", quantity=1, rate_paise=rate, gst_rate_percent=18.0, cost_centre_id=centre)


def _bought(rate: int, centre: str | None, model=PurchaseBillLineIn, **kw):
    return model(service_catalogue_id=SVC, description="parts", quantity=1, rate_paise=rate, gst_rate_percent=18.0, cost_centre_id=centre, **kw)


def _invoice(db, lines=None, no: str = "INV-1") -> str:
    res = si.create_invoice(SalesInvoiceIn(client_id=CLIENT, customer_id="CUST1", invoice_no=no, invoice_date="2025-06-10",
                                           lines=lines or [_sale(60_000_00, WORKS), _sale(25_000_00, SHOP), _sale(15_000_00, None)]), CALLER)
    si.issue_invoice(res["data"]["id"], CALLER)
    return res["data"]["id"]


def _bill(db, lines=None, no: str = "B-1") -> str:
    res = bill_creation.create_purchase_bill(PurchaseBillIn(client_id=CLIENT, vendor_id="VEND1", bill_no=no, bill_date="2025-06-12",
                                                 lines=lines or [_bought(60_000_00, WORKS), _bought(25_000_00, SHOP), _bought(15_000_00, None)]), CALLER)
    pb.receive_purchase_bill(res["data"]["id"], CALLER)
    return res["data"]["id"]


NOTES = {
    "credit note": (cn, "create_credit_note", "issue_credit_note", "CreditNoteIn", "credit_note_date", "customer_id", SalesNoteLineIn, "revenue", 1),
    "sales debit note": (sdn, "create_sales_debit_note", "issue_sales_debit_note", "SalesDebitNoteIn", "debit_note_date", "customer_id", SalesNoteLineIn, "revenue", -1),
    "debit note": (dn, "create_debit_note", "issue_debit_note", "DebitNoteIn", "debit_note_date", "vendor_id", PurchaseNoteLineIn, "Purchases", -1),
    "purchase credit note": (pcn, "create_purchase_credit_note", "issue_purchase_credit_note", "PurchaseCreditNoteIn", "credit_note_date", "vendor_id", PurchaseNoteLineIn, "Purchases", 1),
}


def _note(db, kind: str, centres: list):
    module, create, issue, model, dated, party, line, _key, _sign = NOTES[kind]
    against = {"sales_invoice_id": _invoice(db)} if party == "customer_id" else {"purchase_bill_id": _bill(db)}
    data = getattr(module, model)(client_id=CLIENT, **{party: "CUST1" if party == "customer_id" else "VEND1", dated: "2025-06-20"}, **against, reason="Correction",
                                  lines=[(_sale if party == "customer_id" else _bought)(rate, centre, line) for rate, centre in centres])
    res = getattr(module, create)(data, CALLER)
    getattr(module, issue)(res["data"]["id"], CALLER)
    return res["data"]["id"]


# ── the six documents ─────────────────────────────────────────────────────────────────────────────────────────────

def test_an_invoice_posts_what_each_line_sold_under_its_centre_and_nothing_else_does(db):
    entry = _entry(db, _invoice(db))
    sales = db.coa["revenue"]
    assert {k: v for k, v in entry.items() if k[0] == sales} == {(sales, WORKS): -60_000_00, (sales, SHOP): -25_000_00, (sales, None): -15_000_00}
    assert all(centre is None for account, centre in entry if account != sales) and sum(entry.values()) == 0


def test_a_bill_posts_what_each_line_cost_under_its_centre_with_the_tax_nobody_can_reclaim(db):
    """The credit on the second line is blocked, so its tax is a cost of the shop, and goes where the shop's cost goes."""
    entry = _entry(db, _bill(db, [_bought(60_000_00, WORKS), _bought(10_000_00, SHOP, itc_eligible=False, blocked_credit_reason="17(5)(a)")]))
    bought = db.coa["Purchases"]
    assert {k: v for k, v in entry.items() if k[0] == bought} == {(bought, WORKS): 60_000_00, (bought, SHOP): 11_800_00}
    assert all(centre is None for account, centre in entry if account != bought) and sum(entry.values()) == 0


def test_a_bills_lines_on_two_ledgers_and_two_centres_are_four_legs(db):
    rent = [_bought(rate, centre, expense_account_id=ledger) for rate, centre, ledger in
            ((1_000_00, WORKS, "ACC-RENT"), (2_000_00, SHOP, "ACC-RENT"), (4_000_00, WORKS, None), (8_000_00, SHOP, None), (16_000_00, WORKS, "ACC-RENT"))]
    entry = _entry(db, _bill(db, rent))
    bought = db.coa["Purchases"]
    assert {k: v for k, v in entry.items() if k[0] in (bought, "ACC-RENT")} == {
        ("ACC-RENT", WORKS): 17_000_00, ("ACC-RENT", SHOP): 2_000_00, (bought, WORKS): 4_000_00, (bought, SHOP): 8_000_00}


@pytest.mark.parametrize("kind", sorted(NOTES))
def test_a_note_moves_the_centre_its_lines_name(db, kind):
    entry = _entry(db, _note(db, kind, [(6_000_00, WORKS), (3_000_00, None)]))
    ledger, sign = db.coa[NOTES[kind][7]], NOTES[kind][8]
    assert {k: v for k, v in entry.items() if k[0] == ledger} == {(ledger, WORKS): sign * 6_000_00, (ledger, None): sign * 3_000_00}
    assert sum(entry.values()) == 0


def test_a_document_whose_lines_name_none_posts_the_entry_it_always_did(db):
    entry = _entry(db, _invoice(db, [_sale(60_000_00, None), _sale(40_000_00, None)]))
    assert entry[(db.coa["revenue"], None)] == -100_000_00 and {centre for _, centre in entry} == {None}


def test_a_departments_own_profit_and_loss_is_filled_by_its_documents(db):
    _invoice(db)
    _bill(db)
    by_centre = {c.name: (c.income_paise, c.expense_paise) for c in ccs.allocation(db, FIRM, CLIENT, "2025-26").centres}
    assert by_centre == {"Works": (60_000_00, 60_000_00), "Shop": (25_000_00, 25_000_00)}


def test_an_edit_of_a_draft_changes_and_takes_away_a_lines_centre(db):
    res = si.create_invoice(SalesInvoiceIn(client_id=CLIENT, customer_id="CUST1", invoice_no="INV-9", invoice_date="2025-06-10", lines=[_sale(1_000_00, WORKS), _sale(2_000_00, SHOP)]), CALLER)
    from models.invoices import SalesInvoiceUpdateIn
    si.update_invoice(res["data"]["id"], SalesInvoiceUpdateIn(lines=[_sale(1_000_00, SHOP), _sale(2_000_00, None)]), CALLER)
    held = {r["taxable_amount_paise"]: r.get("cost_centre_id") for r in db.rows("client_sales_invoice_lines") if r["sales_invoice_id"] == res["data"]["id"]}
    assert held == {1_000_00: SHOP, 2_000_00: None}


# ── goods, whose cost leaves the ledger it was bought on ──────────────────────────────────────────────────────────

GOODS = "ITEM-1"


@pytest.fixture
def stocked(db):
    for key, name, kind in (("inventory", "Inventory", "Asset"), ("cogs", "Cost of Goods Sold", "Expense")):
        db.coa[key] = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "system_account_key": key, "account_name": name, "account_type": kind, "is_active": True})["id"]
    db.seed("chart_of_accounts", {"id": "ACC-FREIGHT", "firm_id": FIRM, "client_id": CLIENT, "account_name": "Freight Inward", "account_type": "Expense", "is_active": True})
    db.seed("service_catalogue", {"id": GOODS, "firm_id": FIRM, "client_id": CLIENT, "name": "Steel rod", "kind": "good", "stock_version": 0, "unit": "NOS"})
    return db


def _goods(model, qty: int, rate: int, centre: str | None):
    return model(service_catalogue_id=GOODS, description="rod", quantity=qty, rate_paise=rate, gst_rate_percent=18.0, hsn_sac="7214", unit="NOS", cost_centre_id=centre)


def _by_centre(db, *ledgers: str) -> dict:
    """{(ledger, centre): debits less credits} over every posted entry, what comes to nothing left out."""
    out: dict = {}
    for line in db.rows("journal_lines"):
        if line["account_id"] in ledgers:
            key = (line["account_id"], line.get("cost_centre_id"))
            out[key] = out.get(key, 0) + int(line.get("debit_paise") or 0) - int(line.get("credit_paise") or 0)
    return {k: v for k, v in out.items() if v}


def test_goods_bought_for_stock_leave_the_department_they_were_booked_under(stocked):
    """Else the workshop would keep the cost of goods that are now stock, and "no cost centre" would show the same amount less than nothing."""
    _bill(stocked, [_goods(PurchaseBillLineIn, 6, 100_00, WORKS), _goods(PurchaseBillLineIn, 4, 100_00, None)])
    assert _by_centre(stocked, stocked.coa["Purchases"], stocked.coa["inventory"]) == {(stocked.coa["inventory"], None): 1_000_00}


def test_what_goods_cost_belongs_to_whoever_sold_them_and_comes_back_with_them(stocked):
    _bill(stocked, [_goods(PurchaseBillLineIn, 10, 100_00, WORKS)])
    invoice = _invoice(stocked, [_goods(SalesInvoiceLineIn, 3, 150_00, SHOP), _goods(SalesInvoiceLineIn, 1, 150_00, None)])
    assert _by_centre(stocked, stocked.coa["cogs"]) == {(stocked.coa["cogs"], SHOP): 300_00, (stocked.coa["cogs"], None): 100_00}
    note = cn.create_credit_note(cn.CreditNoteIn(client_id=CLIENT, customer_id="CUST1", credit_note_date="2025-06-20", sales_invoice_id=invoice, reason="Returned", goods_returned=True,
                                                 lines=[_goods(SalesNoteLineIn, 2, 150_00, SHOP)]), CALLER)
    cn.issue_credit_note(note["data"]["id"], CALLER)
    assert _by_centre(stocked, stocked.coa["cogs"]) == {(stocked.coa["cogs"], SHOP): 100_00, (stocked.coa["cogs"], None): 100_00}


def test_goods_sent_back_to_the_supplier_leave_nothing_with_the_department(stocked):
    bill = _bill(stocked, [_goods(PurchaseBillLineIn, 10, 100_00, WORKS)])
    note = dn.create_debit_note(dn.DebitNoteIn(client_id=CLIENT, vendor_id="VEND1", debit_note_date="2025-06-20", purchase_bill_id=bill, reason="Returned", goods_returned=True,
                                               lines=[_goods(PurchaseNoteLineIn, 4, 100_00, WORKS)]), CALLER)
    dn.issue_debit_note(note["data"]["id"], CALLER)
    assert _by_centre(stocked, stocked.coa["Purchases"], stocked.coa["inventory"]) == {(stocked.coa["inventory"], None): 600_00}


def test_freight_in_the_cost_of_stock_leaves_the_ledger_and_the_department_it_was_booked_to(stocked):
    from services import landed_cost_service
    _bill(stocked, [_bought(50_00, SHOP, expense_account_id="ACC-FREIGHT")], no="LORRY-7")
    res = bill_creation.create_purchase_bill(PurchaseBillIn(client_id=CLIENT, vendor_id="VEND1", bill_no="B-1", bill_date="2025-06-12", lines=[_goods(PurchaseBillLineIn, 10, 100_00, WORKS)]), CALLER)
    landed_cost_service.add_charge(stocked, firm_id=FIRM, client_id=CLIENT, bill_id=res["data"]["id"], description="Freight inward", amount_paise=50_00, expense_account_id="ACC-FREIGHT",
                                   notes=None, actor_id="u-int", cost_centre_id=SHOP)
    pb.receive_purchase_bill(res["data"]["id"], CALLER)
    assert _by_centre(stocked, stocked.coa["Purchases"], "ACC-FREIGHT", stocked.coa["inventory"]) == {(stocked.coa["inventory"], None): 1_050_00}
    with pytest.raises(HTTPException) as refused:
        landed_cost_service.add_charge(stocked, firm_id=FIRM, client_id=CLIENT, bill_id=res["data"]["id"], description="Insurance", amount_paise=1_00, expense_account_id=None, notes=None,
                                       actor_id="u-int", cost_centre_id=THEIRS)
    assert refused.value.status_code == 422


def test_goods_sold_before_they_were_bought_take_the_cost_out_of_the_department_that_bought_them(stocked):
    _invoice(stocked, [_goods(SalesInvoiceLineIn, 3, 150_00, SHOP)])
    _bill(stocked, [_goods(PurchaseBillLineIn, 10, 100_00, WORKS)])
    held = _by_centre(stocked, stocked.coa["Purchases"], stocked.coa["cogs"], stocked.coa["inventory"])
    assert held == {(stocked.coa["inventory"], None): 700_00, (stocked.coa["cogs"], None): 300_00}, "the bought cost stayed with the workshop"


# ── what they are refused, and what they do not move ──────────────────────────────────────────────────────────────

DOORS = {
    "invoice": lambda db: _invoice(db, [_sale(1_00, WORKS), _sale(1_00, THEIRS)]),
    "bill": lambda db: _bill(db, [_bought(1_00, WORKS), _bought(1_00, THEIRS)]),
    **{kind: (lambda db, kind=kind: _note(db, kind, [(1_00, WORKS), (1_00, THEIRS)])) for kind in NOTES},
    "recurring invoice": lambda db: rinv.create_recurring(rinv.RecurringTemplateIn(client_id=CLIENT, customer_id="CUST1", title="t", frequency="monthly", start_date="2025-07-01", lines=[
        rinv.RecurringLineIn(service_catalogue_id=SVC, description="x", is_service=True, rate_paise=100, cost_centre_id=c) for c in (WORKS, THEIRS)]), CALLER),
    "recurring bill": lambda db: rbill.create_recurring_bill(rbill.RecurringBillTemplateIn(client_id=CLIENT, vendor_id="VEND1", title="t", frequency="monthly", start_date="2025-07-01", lines=[
        rbill.RecurringBillLineIn(service_catalogue_id=SVC, description="x", is_service=True, rate_paise=100, cost_centre_id=c) for c in (WORKS, THEIRS)]), CALLER),
}


@pytest.mark.parametrize("door", sorted(DOORS))
def test_another_clients_centre_is_refused_naming_the_line(db, door):
    with pytest.raises(HTTPException) as refused:
        DOORS[door](db)
    assert refused.value.status_code == 422 and "Line 2 names a cost centre that is not one of this client's" in str(refused.value.detail)


@pytest.mark.parametrize("model,facts", [(SalesInvoiceLineIn, {}), (PurchaseBillLineIn, {}), (SalesNoteLineIn, {}), (PurchaseNoteLineIn, {})])
def test_a_line_takes_a_centre_a_blank_or_nothing(model, facts):
    line = {"description": "x", "rate_paise": 1, "service_catalogue_id": "i", **facts}
    assert model(**line, cost_centre_id=WORKS.upper()).cost_centre_id == WORKS
    assert model(**line, cost_centre_id=" ").cost_centre_id is None and model(**line).cost_centre_id is None
    with pytest.raises(ValueError, match="must be one of the client's"):
        model(**line, cost_centre_id="Works")


def test_no_figure_of_the_documents_or_the_return_moves_by_a_centre(db):
    def books(centre_a, centre_b):
        _invoice(db, [_sale(60_000_00, centre_a), _sale(40_000_00, centre_b)])
        _bill(db, [_bought(30_000_00, centre_a), _bought(20_000_00, centre_b)])
        header = db.rows("client_sales_invoices")[0]
        answer = grs.gstr3b_from_books(db, FIRM, CLIENT, "062025", "27AAAAA0000A1Z2")
        return {k: header[k] for k in ("taxable_amount_paise", "cgst_paise", "sgst_paise", "total_paise")}, answer["reconciliation"]["output_gst"], answer["reconciliation"]["itc"]
    with_centres = books(WORKS, SHOP)
    for table in ("client_sales_invoices", "client_sales_invoice_lines", "purchase_bills", "purchase_bill_lines", "journal_entries", "journal_lines", "gst_ledger_entries"):
        db._tables[table] = []
    assert books(None, None) == with_centres


def test_no_return_and_no_statement_of_tax_reads_the_column():
    api = Path(__file__).resolve().parents[1]
    readers = [*(api / "domain" / "gst").rglob("*.py"), *(api / "domain" / "tds").rglob("*.py"), *(api / "domain" / "income_tax").rglob("*.py"), *(api / "services").glob("gst*.py"), *(api / "services").glob("tds*.py")]
    assert len(readers) > 80, "the scan found too few files to mean anything"
    assert [p.name for p in readers if centre_legs.COLUMN in p.read_text(encoding="utf-8")] == []


# ── a bank line ───────────────────────────────────────────────────────────────────────────────────────────────────

def _bank_line(db, **kw):
    return db.seed("bank_transactions", {"firm_id": FIRM, "client_id": CLIENT, "transaction_date": "2025-06-14", "description": "RENT JUNE", "debit_paise": 1_18_000, "credit_paise": 0,
                                         "category": "Other", "match_status": "unmatched", "account_id": "ACC-RENT", **kw})


def _pass(db, txn, **kw):
    return bps.bank_posting_service.post(db, FIRM, txn["id"], bank_account_id=db.coa["bank"], actor_id="u-int", **kw)


def test_a_bank_line_puts_its_centre_on_the_ledger_it_is_passed_to_and_not_on_the_bank_or_the_tax(db):
    txn = _bank_line(db)
    assert banking.set_bank_transaction_cost_centre(txn["id"], BankCostCentreIn(cost_centre_id=WORKS), CALLER)["data"] == {"id": txn["id"], "cost_centre_id": WORKS}
    _pass(db, txn, gst_rate_bps=1800)
    entry = _entry(db, txn["id"])
    assert entry[("ACC-RENT", WORKS)] == 1_00_000 and [k for k in entry if k[1]] == [("ACC-RENT", WORKS)] and sum(entry.values()) == 0


def test_each_part_of_a_split_bank_line_names_its_own(db):
    txn = _bank_line(db, account_id=None)
    parts = [{"account_id": "ACC-RENT", "amount_paise": 59_000, "gst_rate_bps": 1800, "gst_is_interstate": False, "cost_centre_id": WORKS}, {"account_id": "ACC-RENT", "amount_paise": 39_000, "cost_centre_id": SHOP},
             {"account_id": db.coa["Purchases"], "amount_paise": 20_000}]
    bss.bank_split_service.replace(db, FIRM, txn["id"], [BankSplitLineIn(**p).model_dump() for p in parts], actor_id="u-int")
    _pass(db, txn)
    entry = _entry(db, txn["id"])
    assert {k: v for k, v in entry.items() if k[1]} == {("ACC-RENT", WORKS): 50_000, ("ACC-RENT", SHOP): 39_000} and sum(entry.values()) == 0
    with pytest.raises(HTTPException) as refused:
        bss.bank_split_service.replace(db, FIRM, _bank_line(db)["id"], [{**p, "cost_centre_id": THEIRS} for p in parts], actor_id="u-int")
    assert "Lines 1, 2, 3 name a cost centre that is not one of this client's" in refused.value.detail


def test_a_bank_line_in_the_books_or_of_another_clients_centre_is_refused_in_words(db):
    txn = _bank_line(db)
    with pytest.raises(HTTPException) as theirs:
        banking.set_bank_transaction_cost_centre(txn["id"], BankCostCentreIn(cost_centre_id=THEIRS), CALLER)
    assert theirs.value.status_code == 422 and "does not belong to this client" in theirs.value.detail
    _pass(db, txn)
    with pytest.raises(HTTPException) as posted:
        banking.set_bank_transaction_cost_centre(txn["id"], BankCostCentreIn(cost_centre_id=WORKS), CALLER)
    assert posted.value.status_code == 409 and "pass a journal between the two" in posted.value.detail


def test_a_bank_line_that_settles_an_invoice_puts_no_centre_on_what_the_customer_owes(db):
    invoice = _invoice(db)
    db.seed("bank_accounts", {"id": "BA-1", "firm_id": FIRM, "client_id": CLIENT, "bank_name": "HDFC", "coa_account_id": db.coa["bank"], "currency": "INR"})
    txn = _bank_line(db, debit_paise=0, credit_paise=1_18_000_00, account_id=None, category="Customer Payment", matched_entity_type="sales_invoice", matched_entity_id=invoice, cost_centre_id=WORKS)
    _pass(db, txn)
    receipt, = db.rows("receipts")                       # such a line is the invoice's receipt (POST-A-970)
    assert {centre for _, centre in _entry(db, receipt["id"])} == {None}


@pytest.mark.parametrize("category, money_in", [("Vendor Payment", False), ("Customer Payment", True), ("GST Payment", False)])
def test_a_payment_with_nothing_matched_puts_no_centre_on_what_a_party_owes_or_on_the_tax(db, category, money_in):
    """Such a line goes to the control account whatever is matched, and a department that has paid a supplier would show owing less than nothing."""
    from domain.banking import posting_map as pmap
    from services.bank_matching_service import bank_matching_service
    db.seed("chart_of_accounts", {"id": "ACC-GST", "firm_id": FIRM, "client_id": CLIENT, "account_name": "GST Output Tax Payable", "account_type": "Liability",
                                  "system_account_key": "gst_output", "is_active": True})
    debit, credit = (0, 1_00_000) if money_in else (1_00_000, 0)
    txn = _bank_line(db, debit_paise=debit, credit_paise=credit, account_id=None, category=category, cost_centre_id=WORKS)
    bank_matching_service._mark_gst_eligibility(rows := [dict(txn), {"category": None}, {"category": "Expense"}, {"category": pmap.TRANSFER}, {"category": None, "draft_category": category}])
    assert [r["centre_allowed"] for r in rows] == [False, True, True, False, False], "the screen asks for a centre the entry will not carry, or does not ask for one it will"
    _pass(db, txn)
    assert {centre for _, centre in _entry(db, txn["id"])} == {None}


# ── a foreign invoice, whose rupees are shared out ────────────────────────────────────────────────────────────────

def test_naming_centres_on_a_foreign_invoice_moves_no_paisa_between_its_ledgers():
    from services.income_ledger import revenue_legs
    lines = [(376451, "EXPORTS", None), (272661, None, WORKS), (423383, None, SHOP)]
    rows = [{"taxable_amount_paise": v, "income_account_id": a, "cost_centre_id": c} for v, a, c in lines]
    none_named = revenue_legs([{**r, "cost_centre_id": None} for r in rows], "SALES", 88402545, 1072495)
    named = revenue_legs(rows, "SALES", 88402545, 1072495)

    def ledgers(legs) -> dict:
        out: dict = {}
        for leg, value in legs.items():
            out[leg.account] = out.get(leg.account, 0) + value
        return out
    assert ledgers(named) == ledgers(none_named) == {"SALES": 57372819, "EXPORTS": 31029726}
    assert {leg.centre for leg in named} == {None, WORKS, SHOP} and sum(named.values()) == 88402545


# ── wages ─────────────────────────────────────────────────────────────────────────────────────────────────────────

ACCOUNTS = {k: k for k in ("salary_exp", "net", "pf", "esi", "pt", "tds", "employer_contribution", "loans", "lwf", "nps", "own")}
RUN = {"id": "R", "month": "2025-06", "total_gross_paise": 90_000_00, "total_net_paise": 79_200_00, "total_pf_paise": 21_600_00, "total_esi_paise": 0, "total_pt_paise": 0, "total_tds_paise": 0,
       "total_edli_paise": 450_00, "total_pf_admin_paise": 500_00}
SLIPS = [{"run_id": "R", "employee_id": "E1", "cost_centre_id": WORKS, "gross_paise": 50_000_00, "pf_employer_paise": 6_000_00, "edli_paise": 250_00},
         {"run_id": "R", "employee_id": "E2", "cost_centre_id": SHOP, "gross_paise": 25_000_00, "pf_employer_paise": 3_000_00, "edli_paise": 125_00},
         {"run_id": "R", "employee_id": "E3", "cost_centre_id": None, "gross_paise": 15_000_00, "pf_employer_paise": 1_800_00, "edli_paise": 75_00}]


def _accrual(db) -> dict:
    for slip in SLIPS:
        db.seed("payroll_slips", dict(slip))
    service = pjs.Phase2JournalService()
    lines = service._build_payroll_lines(ACCOUNTS, RUN, service._payroll_employer_contribution(db, RUN), service._payroll_by_centre(db, RUN))
    assert sum(line["debit_paise"] for line in lines) == sum(line["credit_paise"] for line in lines)
    return {(line["account_id"], line.get("cost_centre_id")): line["debit_paise"] for line in lines if line["debit_paise"]}


def test_a_months_wages_are_split_by_the_centre_each_payslip_keeps(db):
    """The administrative charge is the establishment's, with a least amount of its own (paragraph 38), so it is no department's: it stays with those who have none."""
    assert _accrual(db) == {("salary_exp", WORKS): 50_000_00, ("salary_exp", SHOP): 25_000_00, ("salary_exp", None): 15_000_00,
                            ("employer_contribution", WORKS): 6_250_00, ("employer_contribution", SHOP): 3_125_00, ("employer_contribution", None): 1_875_00 + 500_00}


def test_a_month_in_which_nobody_has_a_centre_posts_two_debits_as_before(monkeypatch, db):
    monkeypatch.setattr("tests.test_a_documents_line_names_a_cost_centre.SLIPS", [{**slip, "cost_centre_id": None} for slip in SLIPS])
    assert _accrual(db) == {("salary_exp", None): 90_000_00, ("employer_contribution", None): 11_750_00}


def test_a_leavers_settlement_is_their_departments():
    lines = pjs.Phase2JournalService._build_settlement_lines(ACCOUNTS, {"gross_paise": 10_000_00, "net_paid_paise": 9_000_00, "tds_paise": 1_000_00, "employee_name": "Asha", "cost_centre_id": WORKS})
    assert [(line["account_id"], line["cost_centre_id"]) for line in lines if line.get("cost_centre_id")] == [("salary_exp", WORKS)]


@pytest.fixture
def switched_on(monkeypatch):
    seams.put(monkeypatch, "payroll", "assert_payroll_enabled", lambda *a, **k: None)


def test_an_employee_is_given_a_centre_moved_and_taken_out_of_one(db, switched_on):
    made = pay.create_employee(EmployeeIn(client_id=CLIENT, name="Asha", basic_paise=30_000_00, cost_centre_id=WORKS), CALLER)["data"]
    assert made["cost_centre_id"] == WORKS
    assert pay.update_employee(made["id"], EmployeeUpdateIn(cost_centre_id=SHOP), CALLER)["data"]["cost_centre_id"] == SHOP
    assert pay.update_employee(made["id"], EmployeeUpdateIn(name="Asha Rao"), CALLER)["data"]["cost_centre_id"] == SHOP, "an edit that said nothing of it took it away"
    assert pay.update_employee(made["id"], EmployeeUpdateIn(cost_centre_id=None), CALLER)["data"]["cost_centre_id"] is None


def test_an_employee_is_refused_another_clients_centre_at_both_doors(db, switched_on):
    with pytest.raises(HTTPException) as made:
        pay.create_employee(EmployeeIn(client_id=CLIENT, name="Asha", cost_centre_id=THEIRS), CALLER)
    held = pay.create_employee(EmployeeIn(client_id=CLIENT, name="Ravi"), CALLER)["data"]
    with pytest.raises(HTTPException) as moved:
        pay.update_employee(held["id"], EmployeeUpdateIn(cost_centre_id=THEIRS), CALLER)
    assert (made.value.status_code, moved.value.status_code) == (422, 422) and "does not belong to this client" in made.value.detail
    assert held.get("cost_centre_id") is None


# ── the arithmetic ────────────────────────────────────────────────────────────────────────────────────────────────

def test_what_no_centre_was_given_is_the_rest_and_parts_that_come_to_more_are_not_split():
    one = centre_legs.one_figure_by_centre
    assert one("a", 100, {WORKS: 60, None: 10}) == {Leg("a", None): 40, Leg("a", WORKS): 60}
    assert one("a", 100, {WORKS: 100}) == {Leg("a", WORKS): 100}
    assert one("a", 100, {WORKS: 101}) == {Leg("a", None): 100} and one("a", 100, {}) == {Leg("a", None): 100}


def test_the_centre_goes_on_the_lines_of_one_ledger_alone():
    lines = [{"account_id": "rent", "debit_paise": 1}, {"account_id": "bank", "credit_paise": 1}]
    assert centre_legs.on_the_ledger(lines, "rent", WORKS) == [{"account_id": "rent", "debit_paise": 1, "cost_centre_id": WORKS}, lines[1]]
    assert centre_legs.on_the_ledger(lines, "rent", None) == lines

