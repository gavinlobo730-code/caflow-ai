"""POST-B-197 and POST-B-198: a Bill of Entry holds its items, a duty paid after the goods were cleared, and a refund of duty.

The texts are in `docs/compliance/sources/customs/`: the Customs Act 1962 ss.27, 27A, 28D and 47, the Deferred Payment of Import Duty Rules 2016 with
Notification 13/2026-Customs (N.T.), who may defer (135/2016 and 12/2026), and Customs' own format of the Bill of Entry.

The journals are written by the real kernel into an in-memory ledger and read back as balances, so a leg on the wrong side or a tax counted twice shows.
"""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.bills_of_entry as door
from domain.gst import bill_of_entry as boe
from domain.gst import bill_of_entry_lines as items
from domain.gst import customs_deferral as deferral
from domain.gst import customs_refund as refund
from domain.inventory import landed_cost as landed
from domain.inventory_service import apply_purchase_to_inventory
from services import bill_of_entry_service, customs_duty_service, landed_cost_service
from tests.e2e_harness import FakeDB, account_balance, seed_standard_coa, wire_e2e

FIRM, CLIENT, OTHER = "firm-boe", "client-boe", "client-other"
USER = {"id": "u1", "auth_user_id": "a1", "email": "ca@example.in", "firm_id": FIRM, "role": "Partner"}
TODAY = date(2026, 7, 20)


@pytest.fixture
def books(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [door])
    monkeypatch.setattr(door, "_mock_enabled", lambda: False)
    import services.audit_service as audit
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: None)
    for module in (deferral, refund, customs_duty_service):
        monkeypatch.setattr(module, "ist_today", lambda: TODAY)
    for client in (CLIENT, OTHER):
        db.seed("clients", {"id": client, "firm_id": FIRM, "landed_cost_basis": None})
    db.coa = seed_standard_coa(db, FIRM, CLIENT)
    for name, kind in (("Duty Owed", "Liability"), ("Tax Waiting", "Asset"), ("Customs Duty", "Expense"), ("Interest on Duty", "Expense"), ("Interest Received", "Revenue"),
                       ("Current Account", "Asset")):
        db.coa[name] = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_name": name, "account_type": kind, "is_active": True,
                                                     "system_account_key": None})["id"]
    db.coa["inventory"] = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_name": "Inventory", "account_type": "Asset", "is_active": True,
                                                        "system_account_key": "inventory"})["id"]
    return db


def _line(**kw):
    return {"description": "Bearings", "hsn_code": "84821011", "quantity": 100, "uqc": "nos", "assessable_value_paise": 1_00_000_00, "basic_customs_duty_paise": 10_000_00,
            "igst_paise": 19_800_00, **kw}


def _entry(books, *, deferred=False, **kw):
    base = {"client_id": CLIENT, "be_number": "5551234", "be_date": "2026-06-20", "port_code": "INNSA1", "assessable_value_paise": 1_00_000_00,
            "basic_customs_duty_paise": 10_000_00, "igst_paise": 19_800_00, "duty_expense_account_id": books.coa["Customs Duty"],
            "payment_account_id": books.coa["Duty Owed" if deferred else "Current Account"]}
    if deferred:
        base.update(is_deferred=True, deferral_class="aeo_tier_two", returned_for_payment_on="2026-06-20", tax_waiting_account_id=books.coa["Tax Waiting"])
    return door.create_bill_of_entry(door.BillOfEntryIn(**{**base, **kw}), USER)["data"]


def _refused(fn, *a, **k):
    with pytest.raises(HTTPException) as e:
        fn(*a, **k)
    return e.value.status_code, e.value.detail


def _shown(books, be_id):
    return next(r for r in door.list_bills_of_entry(client_id=CLIENT, date_from=None, date_to=None, current_user=USER)["data"] if r["id"] == be_id)


# ── the items ─────────────────────────────────────────────────────────────────

def test_items_that_do_not_add_up_to_the_header_stop_the_posting_and_name_the_head(books):
    row = _entry(books, lines=[_line(), _line(description="Seals", assessable_value_paise=0, basic_customs_duty_paise=500_00, igst_paise=0)])
    shown = _shown(books, row["id"])
    assert not shown["can_post"]
    assert "basic customs duty adds up to ₹10,500.00 and the Bill of Entry says ₹10,000.00: ₹500.00 too much" in " ".join(shown["refusals"])
    status, said = _refused(door.post_bill_of_entry, row["id"], client_id=CLIENT, current_user=USER)
    assert status == 422 and "₹500.00 too much" in said
    assert books.rows("journal_entries") == []


def test_items_that_add_up_are_posted_and_kept_in_their_order(books):
    row = _entry(books, lines=[_line(basic_customs_duty_paise=4_000_00, igst_paise=9_000_00, assessable_value_paise=40_000_00),
                               _line(description="Seals", basic_customs_duty_paise=6_000_00, igst_paise=10_800_00, assessable_value_paise=60_000_00)])
    door.post_bill_of_entry(row["id"], client_id=CLIENT, current_user=USER)
    shown = _shown(books, row["id"])
    assert shown["status"] == "posted" and [x["description"] for x in shown["lines"]] == ["Bearings", "Seals"] and shown["lines"][0]["uqc"] == "NOS"


def test_a_document_with_no_items_still_posts_as_it_always_did():
    assert items.differences({"igst_paise": 5}, []) == []


@pytest.mark.parametrize("change, words", [
    ({"hsn_code": "8482"}, "eight digits"), ({"quantity": 0}, "more than nothing"), ({"ineligible_igst_paise": 19_801_00}, "cannot be more than the tax"),
    ({"assessable_value_paise": 0, "basic_customs_duty_paise": 0, "igst_paise": 0}, "has no figure")])
def test_an_item_that_cannot_be_right_is_refused_at_the_door(books, change, words):
    with pytest.raises(ValidationError, match=words):
        door.BillOfEntryIn(client_id=CLIENT, be_number="1", be_date="2026-06-20", lines=[_line(**change)])


def test_a_fourth_decimal_of_a_quantity_is_refused():
    with pytest.raises(ValidationError, match="3 decimals"):
        door.BillOfEntryLineIn(**_line(quantity=1.2345))


def test_a_unit_customs_has_and_gst_has_not_is_said_and_stops_nothing():
    said = " ".join(items.caveats([_line(uqc="XYZ"), _line(uqc=None)]))
    assert "Item 1 is in a unit that is on Customs' list and not on GST's" in said and "Item 2 is without a unit code" in said


# ── each item's duty to its own stock ─────────────────────────────────────────

def _supplier_bill(books, *, client=CLIENT, bill_id="BILL"):
    books.seed("purchase_bills", {"id": bill_id, "firm_id": FIRM, "client_id": client, "bill_no": "S-1", "bill_date": "2026-06-18", "status": "draft", "is_opening": False})
    out = []
    for n, (name, value) in enumerate((("Bearings", 90_000_00), ("Seals", 10_000_00)), start=1):
        item = books.seed("service_catalogue", {"id": str(uuid.uuid4()), "firm_id": FIRM, "client_id": client, "name": name, "kind": "good", "stock_qty_units": "0",
                                                "avg_cost_paise": 0})["id"]
        out.append(books.seed("purchase_bill_lines", {"id": f"{bill_id}-{n}", "bill_id": bill_id, "description": name, "quantity": "10", "taxable_amount_paise": value,
                                                      "expense_account_id": books.coa.get("Purchases"), "service_catalogue_id": item, "itc_eligible": True, "sort_order": n,
                                                      "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0}))
    return out


def _receive(books):
    apply_purchase_to_inventory(books, firm_id=FIRM, client_id=CLIENT, bill={"id": "BILL", "bill_no": "S-1", "bill_date": "2026-06-25", "client_id": CLIENT})
    return {r["service_catalogue_id"]: int(r["value_delta_paise"]) for r in books.rows("inventory_stock_ledger")}


def test_each_items_duty_goes_to_its_own_stock_and_the_rest_is_spread(books):
    """Customs charged the seals far more than the bearings. Spread by value, nine tenths of it would have joined the bearings."""
    bearings, seals = _supplier_bill(books)
    row = _entry(books, purchase_bill_id="BILL", basic_customs_duty_paise=10_000_00, lines=[
        _line(basic_customs_duty_paise=1_000_00, purchase_bill_line_id=bearings["id"]),
        _line(description="Seals", basic_customs_duty_paise=8_000_00, igst_paise=0, assessable_value_paise=0, purchase_bill_line_id=seals["id"]),
        _line(description="Other", basic_customs_duty_paise=1_000_00, igst_paise=0, assessable_value_paise=0)])
    assert [(c["amount_paise"], bool(c["bill_of_entry_line_id"])) for c in books.rows("purchase_bill_landed_costs")] == [(1_000_00, True), (8_000_00, True), (1_000_00, False)]
    shown = landed_cost_service.read_for_bill(books, firm_id=FIRM, client_id=CLIENT, bill_id="BILL")
    assert {x["line_id"]: x["landed_cost_paise"] for x in shown["lines"]} == {bearings["id"]: 1_900_00, seals["id"]: 8_100_00}
    value = _receive(books)
    assert value == {bearings["service_catalogue_id"]: 91_900_00, seals["service_catalogue_id"]: 18_100_00}, "the receipt does what the preview said"
    status, said = _refused(door.update_bill_of_entry, row["id"], door.BillOfEntryUpdateIn(lines=[_line()]), client_id=CLIENT, current_user=USER)
    assert status == 409 and "received with this duty in their cost" in said


def test_a_bill_line_that_is_gone_gives_its_duty_back_to_the_spread(books):
    bearings, _seals = _supplier_bill(books)
    _entry(books, purchase_bill_id="BILL", lines=[_line(purchase_bill_line_id=bearings["id"])])
    books.rows("bill_of_entry_lines")[0]["purchase_bill_line_id"] = None          # what the foreign key does when the bill's lines are rewritten
    shown = landed_cost_service.read_for_bill(books, firm_id=FIRM, client_id=CLIENT, bill_id="BILL")
    assert sorted(x["landed_cost_paise"] for x in shown["lines"]) == [1_000_00, 9_000_00]


def test_a_duty_on_a_line_that_is_not_stock_stays_an_expense_and_is_said():
    out = landed.apportion_many([landed.Line("L1", "i", 100, 1)], [("c1", 500), ("c2", 100)], basis=landed.BY_VALUE, own_line={"c1": "machine"})
    assert out.by_line == {"L1": 100} and out.unapportioned_paise == 500 and out.gaps == [landed.OWN_LINE_IS_NOT_STOCK]


def test_an_item_cannot_name_a_line_of_another_bill_or_of_no_bill(books):
    _supplier_bill(books)
    foreign = _supplier_bill(books, client=OTHER, bill_id="THEIRS")[0]
    assert _refused(_entry, books, purchase_bill_id="BILL", lines=[_line(purchase_bill_line_id=foreign["id"])]) == (404, "That line was not found on the supplier's bill.")
    assert _refused(_entry, books, lines=[_line(purchase_bill_line_id=foreign["id"])])[0] == 422
    assert books.rows("bills_of_entry") == [] and books.rows("bill_of_entry_lines") == []


def test_a_document_moved_to_another_bill_or_withdrawn_takes_its_duty_with_it(books):
    """The duty stayed on the first bill, so it reached the stock twice; and a withdrawn document's duty stayed in the cost of goods."""
    _supplier_bill(books)
    _supplier_bill(books, bill_id="SECOND")
    row = _entry(books, purchase_bill_id="BILL")
    door.update_bill_of_entry(row["id"], door.BillOfEntryUpdateIn(purchase_bill_id="SECOND"), client_id=CLIENT, current_user=USER)
    assert [(c["bill_id"], c["amount_paise"]) for c in books.rows("purchase_bill_landed_costs")] == [("SECOND", 10_000_00)]
    door.delete_bill_of_entry(row["id"], client_id=CLIENT, current_user=USER)
    assert books.rows("purchase_bill_landed_costs") == []


def test_an_edit_replaces_the_items_whole_and_clears_what_is_emptied(books):
    row = _entry(books, notes="from the agent", lines=[_line()])
    door.update_bill_of_entry(row["id"], door.BillOfEntryUpdateIn(notes=None, lines=[_line(description="New")]), client_id=CLIENT, current_user=USER)
    shown = _shown(books, row["id"])
    assert shown["notes"] is None and [x["description"] for x in shown["lines"]] == ["New"]
    door.update_bill_of_entry(row["id"], door.BillOfEntryUpdateIn(port_code="INMAA1"), client_id=CLIENT, current_user=USER)
    assert [x["description"] for x in _shown(books, row["id"])["lines"]] == ["New"], "items not sent are left alone"


def test_the_picker_offers_this_clients_bills_with_their_lines(books):
    _supplier_bill(books)
    _supplier_bill(books, client=OTHER, bill_id="THEIRS")
    got = door.supplier_bills(client_id=CLIENT, q=None, current_user=USER)["data"]
    assert [(b["id"], [x["description"] for x in b["lines"]]) for b in got["bills"]] == [("BILL", ["Bearings", "Seals"])] and got["more"] is False


# ── a duty paid after the goods were cleared ──────────────────────────────────

@pytest.mark.parametrize("returned, due", [
    (date(2026, 3, 1), date(2026, 3, 31)), (date(2026, 3, 31), date(2026, 3, 31)), (date(2026, 4, 1), date(2026, 5, 1)), (date(2026, 6, 30), date(2026, 7, 1)),
    (date(2026, 12, 5), date(2027, 1, 1)), (date(2026, 2, 28), None), (None, None)])
def test_the_due_date_is_the_rules_of_2016_as_changed_from_march_2026(returned, due):
    assert deferral.due_on(returned) == due


def test_a_deferred_document_owes_customs_and_its_tax_waits(books):
    row = _entry(books, deferred=True)
    door.post_bill_of_entry(row["id"], client_id=CLIENT, current_user=USER)
    coa = books.coa
    assert account_balance(books, coa["Duty Owed"]) == -29_800_00 and account_balance(books, coa["Tax Waiting"]) == 19_800_00
    assert account_balance(books, coa["Customs Duty"]) == 10_000_00 and account_balance(books, coa["gst_input"]) == 0
    assert bill_of_entry_service.for_period(books, FIRM, CLIENT, "2026-06-01", "2026-06-30") == []
    said = bill_of_entry_service.waiting_sentence(books, FIRM, CLIENT, "2026-06-01", "2026-06-30")
    assert said and "₹19,800.00" in said and "actually paid to the Government" in said
    shown = _shown(books, row["id"])["deferral"]
    assert (shown["due_on"], shown["is_paid"], shown["days_late"]) == ("2026-07-01", False, 19) and "s.47(2)" in shown["sentence"]


def test_paying_it_moves_the_tax_into_credit_on_that_day_and_in_that_months_return(books):
    row = _entry(books, deferred=True)
    door.post_bill_of_entry(row["id"], client_id=CLIENT, current_user=USER)
    coa = books.coa
    door.record_deferred_duty_paid(row["id"], door.DutyPaymentIn(paid_on="2026-07-03", paid_from_account_id=coa["Current Account"], interest_paise=25_00,
                                                                 interest_account_id=coa["Interest on Duty"]), client_id=CLIENT, current_user=USER)
    assert account_balance(books, coa["Duty Owed"]) == 0 and account_balance(books, coa["Tax Waiting"]) == 0
    assert account_balance(books, coa["gst_input"]) == 19_800_00 and account_balance(books, coa["Interest on Duty"]) == 25_00
    assert account_balance(books, coa["Current Account"]) == -(29_800_00 + 25_00)
    assert bill_of_entry_service.for_period(books, FIRM, CLIENT, "2026-06-01", "2026-06-30") == []
    assert [r["id"] for r in bill_of_entry_service.for_period(books, FIRM, CLIENT, "2026-07-01", "2026-07-31")] == [row["id"]]
    assert bill_of_entry_service.waiting_sentence(books, FIRM, CLIENT, "2026-07-01", "2026-07-31") is None
    assert "2 days after it was due" in _shown(books, row["id"])["deferral"]["sentence"]
    again = _refused(door.record_deferred_duty_paid, row["id"], door.DutyPaymentIn(paid_on="2026-07-04", paid_from_account_id=coa["Current Account"]), client_id=CLIENT, current_user=USER)
    assert again[0] == 422 and "already recorded as paid" in again[1] and len(books.rows("journal_entries")) == 2


def test_the_monthly_return_leaves_the_waiting_tax_out_and_says_so(books):
    from services.gst_return_service import gstr3b_from_books
    row = _entry(books, deferred=True)
    door.post_bill_of_entry(row["id"], client_id=CLIENT, current_user=USER)
    june = gstr3b_from_books(books, FIRM, CLIENT, "062026", "27AAPFU0939F1ZV")
    assert june["itc_claimed_paise"] == 0 and "₹19,800.00" in june["imports_waiting"]
    door.record_deferred_duty_paid(row["id"], door.DutyPaymentIn(paid_on="2026-07-01", paid_from_account_id=books.coa["Current Account"]), client_id=CLIENT, current_user=USER)
    july = gstr3b_from_books(books, FIRM, CLIENT, "072026", "27AAPFU0939F1ZV")
    assert july["itc_claimed_paise"] == 19_800_00 and july["imports_waiting"] is None


@pytest.mark.parametrize("change, words", [
    ({"deferral_class": None}, "which permission"), ({"returned_for_payment_on": None}, "returned for payment"),
    ({"returned_for_payment_on": "2026-06-19"}, "before its own date"), ({"tax_waiting_account_id": None}, "holds the tax until"),
    ({"be_date": "2026-02-20", "returned_for_payment_on": "2026-02-20"}, "Enter the due date"),
    ({"be_date": "2028-04-02", "returned_for_payment_on": "2028-04-02", "deferral_class": "manufacturer_importer"}, "up to 31 Mar 2028")])
def test_a_deferral_that_says_too_little_is_not_posted(books, change, words):
    row = _entry(books, deferred=True, **change)
    status, said = _refused(door.post_bill_of_entry, row["id"], client_id=CLIENT, current_user=USER)
    assert status == 422 and words in said


def test_a_due_date_typed_for_an_older_document_is_kept_and_used():
    old = {"is_deferred": True, "returned_for_payment_on": "2026-02-20", "duty_due_on": "2026-03-02"}
    assert deferral.due_date_of(old) == date(2026, 3, 2)
    assert deferral.due_date_of({**old, "returned_for_payment_on": "2026-03-20"}) == date(2026, 3, 31), "the rule decides where it is held"


def test_the_owed_account_is_a_liability_and_the_tax_never_waits_in_an_input_ledger(books):
    row = _entry(books, deferred=True, payment_account_id=books.coa["Current Account"])
    assert "must be a liability" in _refused(door.post_bill_of_entry, row["id"], client_id=CLIENT, current_user=USER)[1]
    row = _entry(books, deferred=True, be_number="2", tax_waiting_account_id=books.coa["gst_input"])
    assert "not one of the input tax credit ledgers" in _refused(door.post_bill_of_entry, row["id"], client_id=CLIENT, current_user=USER)[1]


def test_an_ordinary_document_has_no_duty_to_pay_later(books):
    row = _entry(books)
    door.post_bill_of_entry(row["id"], client_id=CLIENT, current_user=USER)
    said = _refused(door.record_deferred_duty_paid, row["id"], door.DutyPaymentIn(paid_on="2026-07-01", paid_from_account_id="x"), client_id=CLIENT, current_user=USER)
    assert said[0] == 422 and "Only a deferred duty is paid afterwards" in said[1]


def test_paying_late_twice_in_three_months_is_said():
    def late(month):
        return {"is_deferred": True, "returned_for_payment_on": f"2026-{month:02d}-10", "duty_paid_on": f"2026-{month + 1:02d}-20"}
    assert deferral.repeated_failures([late(4), late(6)], today=TODAY) and deferral.repeated_failures([late(4), late(7)], today=TODAY) is None
    assert deferral.repeated_failures([late(4)], today=TODAY) is None


# ── a refund ──────────────────────────────────────────────────────────────────

def test_the_year_runs_from_the_day_the_section_says():
    paid, stated = date(2026, 6, 20), date(2026, 9, 1)
    assert refund.apply_before("payment", paid_on=paid, stated=None) == date(2027, 6, 20)
    assert refund.apply_before("appeal", paid_on=paid, stated=stated) == date(2027, 9, 1)
    assert refund.apply_before("under_protest", paid_on=paid, stated=None) is None
    assert refund.interest_from(date(2026, 11, 30)) == date(2027, 3, 1), "three months from 30 November end on 28 February"


def _posted(books, **kw):
    row = _entry(books, **kw)
    door.post_bill_of_entry(row["id"], client_id=CLIENT, current_user=USER)
    return row["id"]


def _claim(be_id, **kw):
    return door.record_duty_refund_claim(be_id, door.DutyRefundIn(**{"applied_on": "2026-07-10", "amount_paise": 4_000_00, "basis": "payment", "reason": "Wrong rate", **kw}),
                                         client_id=CLIENT, current_user=USER)["data"]


def test_a_refund_received_is_posted_on_its_day_with_its_interest(books):
    be_id, coa = _posted(books), books.coa
    claim = _claim(be_id)
    assert len(books.rows("journal_entries")) == 1, "a claim is not income"
    door.record_duty_refund_outcome(be_id, claim["id"], door.DutyRefundOutcomeIn(
        decided_on="2026-07-15", received_on="2026-07-16", received_paise=3_500_00, interest_paise=40_00, received_in_account_id=coa["Current Account"],
        interest_account_id=coa["Interest Received"]), client_id=CLIENT, current_user=USER)
    assert account_balance(books, coa["Customs Duty"]) == 10_000_00 - 3_500_00 and account_balance(books, coa["Interest Received"]) == -40_00
    assert account_balance(books, coa["Current Account"]) == -29_800_00 + 3_540_00
    shown = _shown(books, be_id)["refund"]
    assert shown["left_to_claim_paise"] == 6_500_00 and shown["claims"][0]["outcome"] == "Received" and refund.STOCK_NOTE in shown["claims"][0]["notes"]
    assert "already recorded" in _refused(door.record_duty_refund_outcome, be_id, claim["id"], door.DutyRefundOutcomeIn(decided_on="2026-07-15"), client_id=CLIENT,
                                          current_user=USER)[1]
    assert _refused(door.withdraw_duty_refund_claim, be_id, claim["id"], client_id=CLIENT, current_user=USER)[0] == 409


@pytest.mark.parametrize("outcome, words", [({"to_the_fund_paise": 4_000_00}, "Credited to the Fund"), ({}, "Refused")])
def test_a_refund_that_brings_no_money_posts_nothing(books, outcome, words):
    be_id = _posted(books)
    claim = _claim(be_id)
    door.record_duty_refund_outcome(be_id, claim["id"], door.DutyRefundOutcomeIn(decided_on="2026-07-15", **outcome), client_id=CLIENT, current_user=USER)
    assert len(books.rows("journal_entries")) == 1 and _shown(books, be_id)["refund"]["claims"][0]["outcome"] == words


@pytest.mark.parametrize("change, words", [
    ({"amount_paise": 99_00}, "less than ₹100"), ({"amount_paise": 10_001_00}, "at most ₹10,000.00"), ({"basis": "appeal"}, "date of the judgment"),
    ({"applied_on": "2026-06-19"}, "before the duty was paid"), ({"applied_on": "2026-07-21"}, "in the future")])
def test_a_claim_that_cannot_be_right_is_refused(books, change, words):
    be_id = _posted(books)
    status, said = _refused(_claim, be_id, **change)
    assert status == 422 and words in said


def test_the_tax_taken_as_credit_is_not_part_of_what_can_be_claimed(books):
    be_id = _posted(books, basic_customs_duty_paise=0, duty_expense_account_id=None)
    assert _shown(books, be_id)["refund"]["left_to_claim_paise"] == 0


def test_a_claim_says_what_it_does_not_know_and_when_interest_begins(books):
    be_id = _posted(books, be_date="2026-04-05")
    _claim(be_id, applied_on="2026-04-10")
    said = " ".join(_shown(books, be_id)["refund"]["claims"][0]["notes"])
    assert "s.28D" in said and "No refund is recorded three months after the claim" in said


def test_a_claim_on_another_clients_document_is_not_found(books):
    be_id = _posted(books)
    claim = _claim(be_id)
    for fn, args in ((door.withdraw_duty_refund_claim, (be_id, claim["id"])), (door.record_duty_refund_claim, (be_id, door.DutyRefundIn(
            applied_on="2026-07-10", amount_paise=1_000_00, basis="payment", reason="x")))):
        assert _refused(fn, *args, client_id=OTHER, current_user=USER)[0] == 404
    door.withdraw_duty_refund_claim(be_id, claim["id"], client_id=CLIENT, current_user=USER)
    assert books.rows("customs_duty_refunds") == []


def test_what_the_screen_offers_is_served(books):
    got = door.authorities(current_user=USER)["data"]
    assert {c["value"] for c in got["deferral_classes"]} == set(deferral.CLASSES) and {b["value"] for b in got["refund_bases"]} == set(refund.BASES)
    assert got["not_modelled"] == list(boe.NOT_MODELLED)
