"""Goods that have arrived and are not yet billed are owed for on the day the books are drawn up to (POST-B-210, migration 985).

WHAT WAS WRONG
    Goods that came in March and were billed in April were in neither the stock nor the payables of 31 March, and nothing said so. It could not have been worked out: no
    bill line had ever named the order line it bills, so every order said nothing was billed, and the bill's own match had no order to compare it with.

THE RULE: Companies Act section 128(1) (books "on accrual basis"), AS 1 (accrual), AS 2 paragraph 7 (the purchase price, without the tax that can be recovered). A sum credited
to any account is credited to the supplier for tax deducted at source: section 194C(2) and its fellows, section 393(11) of the 2025 Act.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

from domain.purchases import goods_accrual as G
from domain.purchases import order_cycle as oc
from models.invoices import PurchaseBillIn, PurchaseBillLineIn, PurchaseBillUpdateIn
from models.purchase_cycle import BilledOnIn, GoodsNotBilledIn, GoodsReceiptIn, GoodsReceiptUpdateIn, PurchaseOrderIn, PurchaseOrderUpdateIn
from routers import purchase_bills as bills
from services.purchase_bills import bill_creation
from routers import purchase_cycle as R
from services import goods_accrual_service as svc
from tests.e2e_harness import FakeDB, account_balance, coa_id, seed_standard_coa, trial_balance, wire_e2e

FIRM, CLIENT, SUPPLIER, OTHER = "f1", "11111111-1111-4111-8111-111111111111", "v1", "v2"
PARTNER = {"id": "u1", "auth_user_id": "a1", "email": "p@example.in", "firm_id": FIRM, "role": "Partner"}
STEEL, REPAIR = "s-steel", "s-repair"
YEAR_END = "2026-03-31"


# ── the arithmetic ───────────────────────────────────────────────────────────

def _row(**over):
    return {"order_line_id": "L1", "receipt_line_id": None, "document_no": "PO/1", "vendor_name": "Sahyadri Steels", "description": "Steel rod", "unit": "KGS",
            "service_catalogue_id": None, "expense_account_id": None, "itc_eligible": True, "currency": "INR", "is_inter_state": False, "rate_paise": 50_00,
            "gst_rate_percent": "18.00", "unbilled": "10.000", **over}


def _work(rows, answers=None, rates=None, on_hand=None, stocked=None):
    return G.work_out(rows, answers=answers or {}, rates=rates or {}, on_hand=on_hand or {}, stocked=stocked or {})


def test_what_can_be_recovered_is_left_out_and_blocked_tax_is_part_of_the_cost():
    assert _work([_row()]).total_paise == 500_00
    blocked = _work([_row(itc_eligible=False)]).rows[0].parts[0]
    assert (blocked.value_paise, blocked.blocked_tax_paise, blocked.goes_to) == (500_00, 90_00, G.COST)


def test_stock_still_here_is_stock_and_what_was_sold_before_its_bill_is_a_cost():
    held = _work([_row(service_catalogue_id=STEEL)], on_hand={STEEL: Decimal(3)}, stocked={STEEL: "KGS"}).rows[0].parts
    assert [(p.goes_to, p.quantity, p.amount_paise) for p in held] == [(G.HELD, Decimal(10), 500_00)]
    # Four more were sold than any bill has brought in: they are the first of these ten, and their cost is this period's.
    parts = _work([_row(service_catalogue_id=STEEL)], on_hand={STEEL: Decimal(-4)}, stocked={STEEL: "KGS"}).rows[0].parts
    assert [(p.goes_to, p.quantity, p.amount_paise) for p in parts] == [(G.SOLD, Decimal(4), 200_00), (G.HELD, Decimal(6), 300_00)]


def test_the_same_shortage_is_not_used_twice():
    two = _work([_row(order_line_id="L1", unbilled="3", service_catalogue_id=STEEL), _row(order_line_id="L2", unbilled="3", service_catalogue_id=STEEL)],
                on_hand={STEEL: Decimal(-4)}, stocked={STEEL: "KGS"})
    assert sum(p.quantity for r in two.rows for p in r.parts if p.goes_to == G.SOLD) == 4


def test_units_that_differ_are_not_compared_and_it_is_said():
    w = _work([_row(service_catalogue_id=STEEL, unit="BOX")], on_hand={STEEL: Decimal(-4)}, stocked={STEEL: "KGS"})
    assert [p.goes_to for p in w.rows[0].parts] == [G.HELD] and "counts it in BOX and the item in KGS" in w.notes[0]


def test_a_delivery_nobody_ordered_has_no_price_until_the_ca_types_one():
    row = _row(order_line_id=None, receipt_line_id="G1", rate_paise=None)
    without = _work([row])
    assert without.total_paise == 0 and "Type the price for one unit before GST" in without.gaps[0]
    priced = _work([row], answers={"G1": G.Answer(rate_paise=40_00, account_id="acc")})
    assert priced.total_paise == 400_00 and priced.rows[0].parts[0].account_id == "acc" and priced.gaps == ()


def test_a_foreign_order_waits_for_the_rate_of_the_day():
    row = _row(currency="USD", rate_paise=2_50)
    assert "one USD was worth in rupees that day" in _work([row]).gaps[0]
    assert _work([row], rates={"USD": Decimal("84.10")}).total_paise == 2_102_50                  # 10 x $2.50 at 84.10


def test_only_the_change_is_posted_on_a_second_run():
    first = G.by_ledger([("stock", 500), ("cost", 200)], "owed")
    assert first == {"stock": 500, "owed": -700, "cost": 200} and sum(first.values()) == 0
    assert G.change(G.by_ledger([("stock", 500)], "owed"), first) == {"owed": 200, "cost": -200}
    assert G.change({}, first) == {"stock": -500, "owed": 700, "cost": -200} and G.change(first, first) == {}


def test_a_cancelled_delivery_opens_the_order_again():
    line = oc.OpenLine("L1", "Steel", ordered_qty=Decimal(5), received_qty=Decimal(0), billed_qty=Decimal(0))
    assert oc.order_status_for([line], "received") == "approved"
    assert [oc.order_status_for([line], s) for s in ("draft", "closed", "cancelled")] == ["draft", "closed", "cancelled"]


# ── through the doors ────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [bills])
    monkeypatch.setenv("SUPABASE_URL", "https://x.example")
    monkeypatch.setattr(R, "_db", lambda: d)
    monkeypatch.setattr(R, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(svc, "log_event", lambda *a, **k: None)
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": "27ABCDE1234F1Z5", "client_name": "Asha Traders"})
    for v, name in ((SUPPLIER, "Sahyadri Steels"), (OTHER, "Deccan Works")):
        d.seed("vendors", {"id": v, "firm_id": FIRM, "client_id": CLIENT, "name": name, "state_code": "27", "is_active": True, "tds_applicable": False})
    seed_standard_coa(d, FIRM, CLIENT)
    for key, name, kind in (("goods_bill_awaited", "Goods Received, Bill Awaited", "Asset"), ("goods_not_invoiced", "Goods Received Not Invoiced", "Liability"),
                            ("inventory", "Inventory", "Asset"), ("cogs", "Cost of Goods Sold", "Expense")):
        d.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": None, "system_account_key": key, "account_name": name, "account_type": kind, "is_active": True})
    for i, name, kind in ((STEEL, "Steel rod", "good"), (REPAIR, "Repairs", "service")):
        d.seed("service_catalogue", {"id": i, "firm_id": FIRM, "client_id": CLIENT, "name": name, "kind": kind, "unit": "KGS", "is_active": True})
    return d


def _order(d, *lines, number="PO/1", vendor=SUPPLIER):
    made = R.create_order(PurchaseOrderIn(client_id=CLIENT, vendor_id=vendor, document_no=number, document_date="2026-03-01", lines=[
        {"description": "Steel rod", "quantity": 10, "rate_paise": 50_00, "gst_rate_percent": 18, "unit": "KGS", "is_service": False, "service_catalogue_id": STEEL, **ln} for ln in lines or [{}]]), PARTNER)
    order = made["data"]["id"]
    R.update_order(order, PurchaseOrderUpdateIn(status="approved"), CLIENT, PARTNER)
    return order, [r["id"] for r in sorted((r for r in d.rows("purchase_order_lines") if r["order_id"] == order), key=lambda r: r["line_order"])]


def _arrives(order=None, line=None, quantity=10, on="2026-03-28", number="GRN/1", **more):
    return R.create_receipt(GoodsReceiptIn(client_id=CLIENT, vendor_id=SUPPLIER, document_no=number, received_on=on, order_id=order, lines=[
        {"description": "Steel rod", "quantity": quantity, "unit": "KGS", "order_line_id": line, "service_catalogue_id": STEEL, **more}]), PARTNER)["data"]["id"]


def _bill(line, quantity=10, day="2026-04-05", number="S/77", rate=52_00, vendor=SUPPLIER, item=STEEL, receive=True):
    made = bill_creation.create_purchase_bill(PurchaseBillIn(client_id=CLIENT, vendor_id=vendor, bill_date=day, bill_no=number, lines=[
        PurchaseBillLineIn(description="Steel rod", hsn_sac="7214", quantity=quantity, rate_paise=rate, gst_rate_percent=18, unit="KGS", service_catalogue_id=item,
                           purchase_order_line_id=line)]), PARTNER)["data"]
    if receive:
        bills.receive_purchase_bill(made["id"], PARTNER)
    return made


def _at(day=YEAR_END, answers=(), rates=None):
    return R.received_not_billed(GoodsNotBilledIn(as_at=day, answers=list(answers), rates=rates or {}), CLIENT, PARTNER)["data"]


def _record(day=YEAR_END, answers=(), rates=None):
    return R.record_received_not_billed(GoodsNotBilledIn(as_at=day, answers=list(answers), rates=rates or {}), CLIENT, PARTNER)["data"]


LINE = "99999999-9999-4999-8999-999999999999"


def test_an_order_says_what_was_billed_against_it_and_the_match_has_an_order_to_match(db):
    order, (line,) = _order(db)
    # Ids the form sends are uuids; the harness's own are not, so the line is given one.
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    bill = _bill(LINE, quantity=8, rate=52_00)
    assert bill["purchase_order_id"] == order
    at = R.order_position(order, CLIENT, PARTNER)["data"]["lines"][0]
    assert (at["received_qty"], at["billed_qty"], at["unbilled_qty"]) == ("10.000", "8.000", "2.000")
    matched = R.match_bill(bill["id"], CLIENT, PARTNER)["data"]
    assert matched["has_order"] and matched["has_receipt"] and matched["lines"][0]["rate_difference_paise"] == 2_00
    assert matched["acceptance_date"] == "2026-03-28"


@pytest.mark.parametrize("arrange,words", [
    ("another_supplier", "was given to another supplier"), ("cancelled", "is cancelled"), ("not_theirs", "is not on one of this client's purchase orders"),
    ("another_item", "names a different product or service")])
def test_a_bill_line_names_only_an_order_line_it_may(db, arrange, words):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    more = {}
    if arrange == "another_supplier":
        more["vendor"] = OTHER
    elif arrange == "cancelled":
        R.update_order(order, PurchaseOrderUpdateIn(status="cancelled"), CLIENT, PARTNER)
    elif arrange == "not_theirs":
        db.rows("purchase_order_lines")[0]["client_id"] = "somebody-else"
    else:
        more["item"] = REPAIR
    with pytest.raises(HTTPException) as e:
        _bill(LINE, receive=False, **more)
    assert e.value.status_code == 422 and words in e.value.detail and db.rows("purchase_bills") == []


def test_a_bill_for_two_orders_names_neither_on_its_header_and_is_matched_with_both(db):
    first, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    second, _ = _order(db, number="PO/2")
    two = LINE.replace("9999-4", "8888-4")
    db.rows("purchase_order_lines")[1]["id"] = two
    made = bill_creation.create_purchase_bill(PurchaseBillIn(client_id=CLIENT, vendor_id=SUPPLIER, bill_date="2026-04-05", bill_no="S/1", lines=[
        PurchaseBillLineIn(description="Steel rod", hsn_sac="7214", quantity=1, rate_paise=50_00, gst_rate_percent=18, service_catalogue_id=STEEL, purchase_order_line_id=i)
        for i in (LINE, two)]), PARTNER)["data"]
    assert made["purchase_order_id"] is None
    assert [ln["ordered_qty"] for ln in R.match_bill(made["id"], CLIENT, PARTNER)["data"]["lines"]] == ["10.000", "10.000"]


def test_a_drafts_edit_keeps_or_drops_the_order_its_lines_name(db):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    bill = _bill(LINE, receive=False)
    said = {"description": "Steel rod", "hsn_sac": "7214", "quantity": 4, "rate_paise": 52_00, "gst_rate_percent": 18, "service_catalogue_id": STEEL}
    bills.update_purchase_bill(bill["id"], PurchaseBillUpdateIn(lines=[PurchaseBillLineIn(**said, purchase_order_line_id=LINE)]), PARTNER)
    assert (db.rows("purchase_bills")[0]["purchase_order_id"], db.rows("purchase_bill_lines")[0]["purchase_order_line_id"]) == (order, LINE)
    bills.update_purchase_bill(bill["id"], PurchaseBillUpdateIn(lines=[PurchaseBillLineIn(**said)]), PARTNER)
    assert db.rows("purchase_bills")[0]["purchase_order_id"] is None


def test_an_order_a_bill_names_keeps_its_lines(db):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _bill(LINE, receive=False)
    with pytest.raises(HTTPException, match="A supplier's bill names this order's lines"):
        R.update_order(order, PurchaseOrderUpdateIn(lines=[{"description": "Steel", "quantity": 1, "rate_paise": 1}]), CLIENT, PARTNER)


def test_a_new_bill_starts_at_what_has_arrived_and_is_not_billed(db):
    order, (line, service) = _order(db, {}, {"description": "Cutting", "quantity": 1, "rate_paise": 900_00, "is_service": True, "service_catalogue_id": REPAIR})
    nothing_yet = R.bill_seed(order, CLIENT, PARTNER)["data"]
    assert [ln["quantity"] for ln in nothing_yet["seed"]["lines"]] == ["10", "1"] and "s.16(2)(b)" in nothing_yet["notes"][0]
    _arrives(order, line, quantity=6)
    seed = R.bill_seed(order, CLIENT, PARTNER)["data"]
    assert [(ln["quantity"], ln["purchase_order_line_id"], ln["gst_rate_bps"]) for ln in seed["seed"]["lines"]] == [("6", line, 1800), ("1", service, 1800)]
    assert seed["seed"]["vendor_id"] == SUPPLIER and seed["notes"] == ["Steel rod: 4 more was ordered and has not arrived, so it is not on this bill."]


# ── the figure and its entries ───────────────────────────────────────────────

def _bal(d, key, day=None):
    """The ledger's balance, or its balance at the end of a day."""
    account = coa_id(d, FIRM, key)
    if day is None:
        return account_balance(d, account)
    on = {e["id"] for e in d.rows("journal_entries") if e["entry_date"] <= day}
    return sum(ln["debit_paise"] - ln["credit_paise"] for ln in d.rows("journal_lines") if ln["account_id"] == account and ln["journal_entry_id"] in on)


def test_march_owes_for_it_april_takes_it_back_and_the_bill_books_in_full(db):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    _bill(LINE)                                                                     # 5 April, at Rs 52 and not the order's Rs 50
    w = _at()
    assert (w["total_paise"], w["rows"][0]["unbilled"], w["rows"][0]["parts"][0]["goes_to"], w["standing"]) == (500_00, "10", "held", None)
    said = _record()
    assert said["said"].startswith("₹500.00 is recorded as owed on 31 Mar 2026")
    assert (_bal(db, "goods_bill_awaited", YEAR_END), _bal(db, "goods_not_invoiced", YEAR_END), _bal(db, "inventory", YEAR_END)) == (500_00, -500_00, 0)
    assert (_bal(db, "goods_bill_awaited", "2026-04-01"), _bal(db, "goods_not_invoiced", "2026-04-01")) == (0, 0)
    assert _bal(db, "inventory") == 520_00                                           # the bill's own price, by the path every bill takes
    tb = trial_balance(db, FIRM, CLIENT)
    assert tb["total_debit_paise"] == tb["total_credit_paise"]
    assert said["standing"]["finished"] and said["standing"]["reversal_entry_id"] and said["changed"] is None and said["days"] == [{"as_at": YEAR_END, "runs": [db.rows("goods_accruals")[0]["id"]]}]


def test_a_bill_of_the_day_itself_is_billed_and_one_dated_after_it_is_not(db):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    _bill(LINE, quantity=4, day=YEAR_END, number="S/1")
    _bill(LINE, quantity=2, day="2026-04-01", number="S/2")
    _bill(LINE, quantity=2, day="2026-03-30", number="S/3", receive=False)          # a draft bills nothing yet
    assert _at()["rows"][0]["unbilled"] == "6"


def test_a_bill_found_later_posts_only_the_change(db):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    _record()
    with pytest.raises(HTTPException, match="already hold this figure"):
        _record()
    _bill(LINE, quantity=7, day="2026-03-30")
    assert "has changed since this was recorded" in _at()["changed"]
    _record()
    assert _bal(db, "goods_not_invoiced", YEAR_END) == -150_00 and _bal(db, "goods_not_invoiced") == 0
    assert [(r["run_no"], r["total_paise"], r["finished"]) for r in db.rows("goods_accruals")] == [(1, 500_00, True), (2, 150_00, True)]
    R.take_back_received_not_billed(YEAR_END, CLIENT, PARTNER)
    assert _bal(db, "goods_not_invoiced", YEAR_END) == 0 and _at()["standing"]["total_paise"] == 0 and _at()["changed"] is None
    assert len([e for e in db.rows("journal_entries") if e["source_type"] == "goods_accrual"]) == 6      # nothing was deleted or rewritten


def test_a_run_whose_second_entry_failed_is_finished_before_anything_else(db, monkeypatch):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    real = svc.phase2_journal_service.reverse_entry
    monkeypatch.setattr(svc.phase2_journal_service, "reverse_entry", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("cut off")))
    with pytest.raises(RuntimeError):
        _record()
    assert _at()["standing"]["finished"] is False and _bal(db, "goods_not_invoiced") == -500_00
    monkeypatch.setattr(svc.phase2_journal_service, "reverse_entry", real)
    with pytest.raises(HTTPException, match="already hold this figure"):
        _record()
    assert _bal(db, "goods_not_invoiced") == 0 and _at()["standing"]["finished"] is True


def test_a_run_that_stopped_before_keeping_its_entry_is_found_by_the_entrys_own_number(db):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    _record()
    (run,), entries = db.rows("goods_accruals"), db.rows("journal_entries")
    back = run["reversal_entry_id"]
    run.update({"journal_entry_id": None, "reversal_entry_id": None, "finished": False})
    entries[:] = [e for e in entries if e["id"] != back]                            # it stopped after the first entry and before it wrote down which one
    with pytest.raises(HTTPException, match="already hold this figure"):
        _record()
    assert run["finished"] and run["journal_entry_id"] and run["reversal_entry_id"]
    assert len([e for e in db.rows("journal_entries") if e["source_type"] == "goods_accrual"]) == 2


def test_a_run_that_stopped_before_posting_anything_is_taken_out(db):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    db.seed("goods_accruals", {"id": "stopped", "firm_id": FIRM, "client_id": CLIENT, "as_at": YEAR_END, "run_no": 1, "total_paise": 999_00, "finished": False})
    _record()
    assert [(r["run_no"], r["total_paise"]) for r in db.rows("goods_accruals")] == [(1, 500_00)]


def test_a_run_whose_entry_failed_leaves_nothing(db, monkeypatch):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    monkeypatch.setattr(svc.phase2_journal_service, "_create_journal", lambda **k: (_ for _ in ()).throw(RuntimeError("cut off")))
    with pytest.raises(RuntimeError):
        _record()
    assert db.rows("goods_accruals") == []


def test_a_closed_day_and_a_day_to_come_are_refused_before_anything_is_written(db, monkeypatch):
    order, _ = _order(db)
    db.rows("purchase_order_lines")[0]["id"] = LINE
    _arrives(order, LINE)
    with pytest.raises(HTTPException, match="has not come yet"):
        _record("2099-03-31")
    monkeypatch.setattr(svc.period_lock_service, "closure_reason", lambda db, f, c, day, *a: "The year is closed." if day == "2026-04-01" else None)
    with pytest.raises(HTTPException, match="The year is closed"):
        _record()
    assert db.rows("goods_accruals") == []


def test_a_delivery_nobody_ordered_is_priced_by_the_ca_or_tied_to_its_bill(db):
    receipt = _arrives(number="GRN/9")
    key = db.rows("goods_receipt_lines")[0]["id"]
    assert _at()["total_paise"] == 0 and "came against no order" in _at()["gaps"][0]
    with pytest.raises(HTTPException, match="waiting for its bill at a known price"):
        _record()
    said = _record(answers=[{"key": key, "rate_paise": 45_00}])
    assert said["total_paise"] == 450_00 and _at()["rows"][0]["rate_paise"] == 45_00          # and it is remembered
    bill = _bill(None, day="2026-03-29")
    R.set_billed_on(receipt, BilledOnIn(bill_id=bill["id"]), CLIENT, PARTNER)
    assert _at()["rows"] == []
    R.set_billed_on(receipt, BilledOnIn(), CLIENT, PARTNER)
    assert len(_at()["rows"]) == 1
    with pytest.raises(HTTPException, match="another supplier's"):
        R.set_billed_on(receipt, BilledOnIn(bill_id=_bill(None, vendor=OTHER, number="D/1")["id"]), CLIENT, PARTNER)


def test_what_is_not_stock_goes_to_the_ledger_the_ca_names(db):
    order, (line,) = _order(db, {"description": "Repairs", "is_service": True, "service_catalogue_id": REPAIR})
    _arrives(order, line, service_catalogue_id=REPAIR)
    db.seed("chart_of_accounts", {"id": "acc-repairs", "firm_id": FIRM, "client_id": CLIENT, "account_name": "Repairs", "account_type": "Expense", "is_active": True})
    db.seed("chart_of_accounts", {"id": "acc-theirs", "firm_id": FIRM, "client_id": "somebody-else", "account_name": "Repairs", "account_type": "Expense", "is_active": True})
    with pytest.raises(HTTPException, match="not one of this client's"):
        _record(answers=[{"key": line, "account_id": "acc-theirs"}])
    _record(answers=[{"key": line, "account_id": "acc-repairs"}])
    assert account_balance(db, "acc-repairs") == 0 and _bal(db, "goods_not_invoiced", YEAR_END) == -500_00
    assert [r["account_id"] for r in db.rows("goods_accrual_lines")] == ["acc-repairs"]


@pytest.mark.parametrize("day,cited", [(YEAR_END, "194C(2)"), ("2026-09-30", "section 393(11) of the Income-tax Act 2025")])
def test_a_supplier_whose_tax_is_deducted_is_named_with_the_rule_of_that_days_act(db, day, cited):
    next(v for v in db.rows("vendors") if v["id"] == SUPPLIER)["tds_applicable"] = True
    order, (line,) = _order(db)
    _arrives(order, line)
    note = next(n for n in _at(day)["notes"] if "Tax is deducted at source" in n)
    assert "Sahyadri Steels" in note and cited in note and "Nothing is deducted here" in note


def test_the_screen_is_told_what_may_be_done_with_an_order(db):
    order, (line,) = _order(db)
    said = lambda: [(m["status"], m["label"]) for m in R.order_position(order, CLIENT, PARTNER)["data"]["moves"]]     # noqa: E731
    assert said() == [("closed", "Nothing more will come"), ("cancelled", "Cancel the order")]
    _arrives(order, line, quantity=4)
    assert said() == [("closed", "Nothing more will come")]
    R.update_order(order, PurchaseOrderUpdateIn(status="closed"), CLIENT, PARTNER)
    assert said() == [("partially_received", "Open it again")]
    draft = R.create_order(PurchaseOrderIn(client_id=CLIENT, vendor_id=SUPPLIER, document_no="PO/9", document_date="2026-03-01", lines=[
        {"description": "Bolts", "quantity": 1, "rate_paise": 1, "is_service": False}]), PARTNER)["data"]["id"]
    assert [m["status"] for m in R.order_position(draft, CLIENT, PARTNER)["data"]["moves"]] == ["approved", "cancelled"]


def test_what_arrived_while_the_order_was_a_draft_counts_once_it_is_approved(db):
    order, (line,) = _order(db)
    db.rows("purchase_orders")[0]["status"] = "draft"
    _arrives(order, line)
    assert db.rows("purchase_orders")[0]["status"] == "draft"
    R.update_order(order, PurchaseOrderUpdateIn(status="approved"), CLIENT, PARTNER)
    assert db.rows("purchase_orders")[0]["status"] == "received"


def test_the_list_of_deliveries_says_the_bill_each_was_billed_on(db):
    receipt = _arrives()
    assert R.list_receipts(CLIENT, PARTNER)["data"][0]["billed_on_bill_id"] is None
    bill = _bill(None, receive=False)
    R.set_billed_on(receipt, BilledOnIn(bill_id=bill["id"]), CLIENT, PARTNER)
    assert R.list_receipts(CLIENT, PARTNER)["data"][0]["billed_on_bill_id"] == bill["id"]


def test_cancelling_the_delivery_takes_it_out_and_opens_the_order(db):
    order, (line,) = _order(db)
    receipt = _arrives(order, line)
    assert db.rows("purchase_orders")[0]["status"] == "received"
    R.update_receipt(receipt, GoodsReceiptUpdateIn(status="cancelled"), CLIENT, PARTNER)
    assert db.rows("purchase_orders")[0]["status"] == "approved" and _at()["rows"] == []
