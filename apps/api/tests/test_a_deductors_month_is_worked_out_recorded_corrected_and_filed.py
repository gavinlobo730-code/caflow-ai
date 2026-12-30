"""A client that must deduct GST from its suppliers, month by month (POST-B-102, CGST Act section 51): what it is asked about, what a deduction does to the books, the return, and putting one
right after it was filed. The rule alone is `test_gst_deducted_from_suppliers_follows_section_51.py`; the database's own half is `test_1004_..._pg.py`."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.gst_tds_service as service
from domain.gst import gst_tds as rule
from services.gst_tds_books_service import standing_against
from tests._gst_tds_books import (AUGUST, CLIENT, DEDUCTOR, FIRM, KA, OCTOBER, SEPTEMBER, a_bill, a_client_that_deducts, deduct, filed, month, said_again)
from tests.e2e_harness import trial_balance

LAKH = 1_00_000_00


@pytest.fixture
def db(monkeypatch):
    return a_client_that_deducts(monkeypatch)


def refused(call, *args, status=None, **kw) -> str:
    with pytest.raises(HTTPException) as no:
        call(*args, **kw)
    assert status is None or no.value.status_code == status, (no.value.status_code, no.value.detail)
    return str(no.value.detail)


def owed_to(db, vendor="V-1") -> int:
    """What this supplier's account was moved by: down is owed less."""
    return sum(int(ln.get("credit_paise") or 0) - int(ln.get("debit_paise") or 0) for ln in db.rows("journal_lines") if ln.get("vendor_id") == vendor)


def owed_to_the_government(db) -> int:
    account = next(a["id"] for a in db.rows("chart_of_accounts") if a["system_account_key"] == "gst_deducted_payable")
    return sum(int(ln.get("credit_paise") or 0) - int(ln.get("debit_paise") or 0) for ln in db.rows("journal_lines") if ln["account_id"] == account)


def balanced(db) -> bool:
    t = trial_balance(db, FIRM, CLIENT)
    return t["total_debit_paise"] == t["total_credit_paise"]


# ── What it is asked about ───────────────────────────────────────────────────

def test_a_buyer_of_scrap_is_asked_about_the_scrap_it_bought_from_a_registered_dealer_and_nothing_else(db):
    a_bill(db, "SCRAP")
    a_bill(db, "SHEETS", hsn="7208")
    a_bill(db, "FAR", vendor="V-2", inter=True, rupees=50_000)
    a_bill(db, "SAYS-NOTHING", hsn=None)
    a_bill(db, "DRAFT", status="draft")
    a_bill(db, "OLD-BOOKS", is_opening=True)
    m = month(db)
    assert [b["id"] for b in m["bills"]] == ["FAR", "SCRAP"] and m["bills_in_all"] == 2
    assert [b["id"] for b in m["no_code"]] == ["SAYS-NOTHING"], "a bill whose lines carry no code is a question of its own"
    scrap, far = m["bills"][1], m["bills"][0]
    assert scrap["tax"] == {"igst_paise": 0, "cgst_paise": 4_000_00, "sgst_paise": 4_000_00} and scrap["over_the_limit"]
    assert far["tax"] == {"igst_paise": 1_000_00, "cgst_paise": 0, "sgst_paise": 0} and not far["over_the_limit"], "whether the contract is over the limit is a person's to say"


def test_a_government_body_is_asked_about_every_taxable_supply(monkeypatch):
    db = a_client_that_deducts(monkeypatch, deducts_on="every_supply")
    a_bill(db, "WORKS", hsn="9954")
    a_bill(db, "SCRAP")
    a_bill(db, "PULSES", hsn="0713", rate=0)
    a_bill(db, "NO-GSTIN", hsn="9954", vendor="V-3")
    m = month(db)
    assert [b["id"] for b in m["bills"]] == ["SCRAP", "WORKS"]
    assert m["no_gstin"] == 1, "the form is a list by GSTIN, so a supplier with none is counted and named as a gap"


def test_a_bill_in_another_currency_is_measured_in_rupees(db):
    """Its lines are in dollars: scrap of USD 5,000 at Rs. 85 is Rs. 4,25,000, which is over the limit and bears two per cent. of that."""
    a_bill(db, "USD", rupees=4_25_000, txn_currency="USD", txn_taxable=5_000_00)
    db.rows("purchase_bill_lines")[-1].update(taxable_amount_paise=5_000_00)
    bill, = month(db)["bills"]
    assert (bill["liable_paise"], bill["over_the_limit"], sum(bill["tax"].values())) == (4_25_000_00, True, 8_500_00)


def test_a_bill_another_state_s_registration_received_is_that_state_s_to_deduct_from(db):
    a_bill(db, "HERE")
    a_bill(db, "THERE", under=KA)
    assert [b["id"] for b in month(db)["bills"]] == ["HERE"]


def test_a_local_purchase_made_in_another_state_is_not_asked_about(db):
    """The proviso to section 51(1): supplier and place of supply in Karnataka, this registration in Maharashtra."""
    a_bill(db, "BOUGHT-THERE", vendor="V-2", inter=False)
    assert month(db)["bills"] == []
    assert "proviso" in refused(deduct, db, "BOUGHT-THERE", status=422)


def test_nobody_having_said_what_it_deducts_from_is_asked_before_anything_else(monkeypatch):
    db = a_client_that_deducts(monkeypatch, deducts_on=None)
    a_bill(db, "B1")
    m = month(db)
    assert m["deducts_on"] is None and m["bills"] == [] and [c["value"] for c in m["choices"]] == ["every_supply", "metal_scrap"]
    assert "Say first" in refused(deduct, db, "B1", status=409)
    assert service.say_what_it_deducts_from(db, FIRM, CLIENT, DEDUCTOR, "metal_scrap") == {"gstin": DEDUCTOR, "deducts_on": "metal_scrap"}
    assert [b["id"] for b in month(db)["bills"]] == ["B1"]


def test_a_registration_that_does_not_deduct_has_no_such_return(db):
    assert "is not registered to deduct tax" in refused(service.month_answer, db, FIRM, CLIENT, KA, SEPTEMBER)


# ── A deduction ──────────────────────────────────────────────────────────────

def test_the_supplier_is_owed_less_and_the_government_is_owed_it(db):
    a_bill(db, "B1")
    made = deduct(db, "B1")
    assert (made["voucher_no"], made["tax_paise"]) == ("GTD/26-27/0001", 8_000_00)
    assert (owed_to(db), owed_to_the_government(db)) == (-8_000_00, 8_000_00) and balanced(db)
    entry = next(e for e in db.rows("journal_entries"))
    assert (entry["source_type"], entry["entry_date"], entry["reference_no"]) == ("gst_tds", "2026-09-12", "GTD/26-27/0001")
    assert [ln.get("settles_bill_id") for ln in db.rows("journal_lines") if ln.get("vendor_id")] == ["B1"], "the bill is paid by this much"
    m = month(db)
    assert m["bills"] == [] and m["return"]["tax_paise"] == 8_000_00 and m["deductions"][0]["voucher_no"] == "GTD/26-27/0001"


def test_a_bill_is_deducted_from_as_it_is_paid_and_never_past_its_value(db):
    a_bill(db, "B1")
    deduct(db, "B1", liable=1 * LAKH)
    [left] = month(db)["bills"]
    assert (left["left_paise"], left["in_part"]) == (3 * LAKH, True)
    assert "up to ₹3,00,000" in refused(deduct, db, "B1", liable=3 * LAKH + 1, status=422)
    deduct(db, "B1", on="2026-09-20")
    assert "already deducted from all" in refused(deduct, db, "B1", on="2026-09-21", status=409)
    [row] = month(db)["return"]["table_3"]
    assert (row["liable_paise"], row["tax_paise"], len(row["ids"])) == (4 * LAKH, 8_000_00, 2), "one invoice is one row of the form"


def test_what_is_past_what_the_bill_still_owes_is_on_the_supplier_s_account(db):
    """Tax can be deducted after the supplier was paid in full: the bill takes as much as is still open on it and the supplier owes the rest back."""
    a_bill(db, "B1", net_payable_paise=4_72_000_00, paid_paise=4_69_000_00)
    deduct(db, "B1")
    mine = [(ln["debit_paise"], ln.get("settles_bill_id")) for ln in db.rows("journal_lines") if ln.get("vendor_id")]
    assert mine == [(3_000_00, "B1"), (5_000_00, None)] and balanced(db)


@pytest.mark.parametrize("on, words", [("2026-10-09", "has not come yet"), ("2024-10-09", "10 Oct 2024"), ("2026-09-09", "is dated 10 Sep 2026")])
def test_the_day_is_one_the_section_and_the_bill_allow(db, on, words):
    a_bill(db, "B1")
    assert words in refused(deduct, db, "B1", on=on, status=422)


def test_nothing_is_deducted_inside_a_year_somebody_closed(db):
    db.seed("client_year_locks", {"firm_id": FIRM, "client_id": CLIENT, "financial_year": "2026-27"})
    a_bill(db, "B1")
    assert refused(deduct, db, "B1") and not db.rows("gst_tds_deductions") and not db.rows("journal_entries")


def test_a_deduction_whose_entry_is_refused_leaves_nothing(db, monkeypatch):
    a_bill(db, "B1")

    def no(*_a, **_k):
        raise HTTPException(status_code=409, detail="the kernel said no")
    monkeypatch.setattr(service.phase2_journal_service, "journal_for_gst_tds", no)
    assert refused(deduct, db, "B1") == "the kernel said no"
    assert all(r["cancelled_at"] for r in db.rows("gst_tds_deductions")) and [b["id"] for b in month(db)["bills"]] == ["B1"]


def test_an_advance_is_deducted_from_by_its_own_document(db):
    """Section 51 deducts "from the payment made or credited", which may come before the bill."""
    said = dict(vendor_id="V-1", number="ADV/1", dated="2026-09-02", value_paise=2_36_000_00, inter_state=False, on="2026-09-02", liable_paise=2 * LAKH, by="U-1")
    made = service.deduct_from_a_typed_document(db, FIRM, CLIENT, DEDUCTOR, **said)
    assert made["tax_paise"] == 4_000_00 and owed_to(db) == -4_000_00 and balanced(db)
    assert month(db)["return"]["table_3"][0]["number"] == "ADV/1"
    assert "no GSTIN" in refused(service.deduct_from_a_typed_document, db, FIRM, CLIENT, DEDUCTOR, **{**said, "vendor_id": "V-3"})
    assert "up to the end of September 2026" in refused(service.deduct_from_a_typed_document, db, FIRM, CLIENT, DEDUCTOR, **{**said, "dated": "2026-10-01"})


def test_a_bill_in_the_books_is_not_typed_in_again(db):
    a_bill(db, "B1")
    assert "Deduct from the bill" in refused(service.deduct_from_a_typed_document, db, FIRM, CLIENT, DEDUCTOR, vendor_id="V-1", number="SC/B1", dated="2026-09-10", value_paise=4_72_000_00,
                                             inter_state=False, on="2026-09-12", liable_paise=4 * LAKH, by="U-1", status=409)


def test_a_deduction_taken_back_is_gone_from_the_books_and_its_number_is_not_used_again(db):
    a_bill(db, "B1")
    made = deduct(db, "B1")
    service.take_back_a_deduction(db, FIRM, CLIENT, made["id"], "U-1")
    assert (owed_to(db), owed_to_the_government(db)) == (0, 0) and balanced(db)
    assert month(db)["return"]["table_3"] == [] and [b["id"] for b in month(db)["bills"]] == ["B1"]
    assert refused(service.take_back_a_deduction, db, FIRM, CLIENT, made["id"], "U-1", status=404) == "Deduction not found."
    assert deduct(db, "B1")["voucher_no"] == "GTD/26-27/0002"


def test_a_take_back_whose_reversal_is_refused_puts_the_deduction_back(db, monkeypatch):
    a_bill(db, "B1")
    made = deduct(db, "B1")

    def no(*_a, **_k):
        raise HTTPException(status_code=409, detail="the year is closed")
    monkeypatch.setattr(service.phase2_journal_service, "reverse_entry", no)
    assert refused(service.take_back_a_deduction, db, FIRM, CLIENT, made["id"], "U-1") == "the year is closed"
    assert month(db)["return"]["tax_paise"] == 8_000_00


# ── A bill nothing is due on ─────────────────────────────────────────────────

def not_due(db, *bills, reason="contract_within_the_limit", note=None):
    return service.say_nothing_is_due(db, FIRM, CLIENT, DEDUCTOR, list(bills), reason=reason, note=note, by="U-1")


def test_a_bill_somebody_answered_for_is_not_asked_about_again_until_they_ask(db):
    a_bill(db, "SMALL", rupees=40_000)
    a_bill(db, "SMALL-TOO", rupees=60_000)
    not_due(db, "SMALL", "SMALL-TOO")
    m = month(db)
    assert m["bills"] == [] and [(r["number"], r["words"]) for r in m["not_due"]] == [(f"SC/{n}", rule.NOT_DUE["contract_within_the_limit"]) for n in ("SMALL", "SMALL-TOO")]
    service.ask_about_a_bill_again(db, FIRM, CLIENT, "SMALL")
    assert [b["id"] for b in month(db)["bills"]] == ["SMALL"]


def test_an_answer_says_a_reason_that_can_be_true(db):
    a_bill(db, "B1")
    assert "bodies of the Government" in refused(not_due, db, "B1", reason="between_public_bodies"), "the third proviso leaves a buyer of scrap out"
    assert "between_public_bodies" not in [r["value"] for r in month(db)["reasons"]]
    assert "Say why" in refused(not_due, db, "B1", reason="other", note="  ")
    assert refused(not_due, db, "B1", "NOBODYS", status=404) == "Purchase bill not found"
    deduct(db, "B1", liable=1 * LAKH)
    assert "Take that back first" in refused(not_due, db, "B1", status=409)


# ── The return ───────────────────────────────────────────────────────────────

def test_a_month_is_filed_once_it_is_over_and_nothing_is_added_to_it_after(db):
    a_bill(db, "B1")
    a_bill(db, "B2", day="2026-09-15")
    made = deduct(db, "B1")
    assert "after the month ends" in refused(filed, db, on="2026-09-30") and "has not come yet" in refused(filed, db, on="2026-10-09")
    filed(db)
    assert month(db)["filed"] == {"filed_on": "2026-10-08", "arn": "AA270926000001A"}
    assert "recorded as filed on 08 Oct 2026" in refused(deduct, db, "B2", on="2026-09-16", status=409)
    assert "recorded as filed" in refused(service.take_back_a_deduction, db, FIRM, CLIENT, made["id"], "U-1", status=409)
    deduct(db, "B2", on="2026-10-03")
    assert month(db, OCTOBER)["return"]["tax_paise"] == 8_000_00, "tax left out of a filed month is deducted in a later one"


def test_a_month_with_nothing_deducted_is_still_owed_from_november_2024(db):
    assert month(db)["owed_though_nil"] and not month(db, "102024")["owed_though_nil"] and month(db, "112024")["owed_though_nil"]
    assert month(db)["return"]["table_3"] == [] and month(db)["due_on"] == "2026-10-10"


def test_a_row_of_a_filed_month_is_said_again_whole_and_the_books_move_by_the_difference(db):
    a_bill(db, "B1")
    first = deduct(db, "B1")
    filed(db)
    [can] = month(db, OCTOBER)["correctable"]
    assert (can["ids"], can["month_named"], can["bill_id"], can["inter_state"]) == ([first["id"]], "September 2026", "B1", False)
    said_again(db, can["ids"])
    m = month(db, OCTOBER)
    [row] = m["return"]["table_4"]
    assert (row["tax_paise"], row["was"]["tax_paise"], m["return"]["lowered_paise"], m["return"]["added_paise"]) == (6_000_00, 8_000_00, 2_000_00, 0)
    assert (owed_to(db), owed_to_the_government(db)) == (-6_000_00, 6_000_00) and balanced(db)
    assert month(db)["return"]["tax_paise"] == 8_000_00, "the filed month still says what it said"
    assert m["return"]["tax_paise"] == 0, "Table 3 of October is its own"


def test_what_a_correction_adds_bears_interest_from_the_month_it_was_left_out_of(db):
    """Section 50(1) runs from the day the tax was due, which is the first return's: August's was due on 10 September, 28 days before today. A second correction still counts from there:
    Rs 4,000 at 18 per cent. for 28 days is Rs 55.232, which the interest rule of the other returns takes up to the next paisa."""
    a_bill(db, "AUG", day="2026-08-10")
    first = deduct(db, "AUG", on="2026-08-12", liable=1 * LAKH)
    filed(db, AUGUST, on="2026-09-08")
    second = said_again(db, [first["id"]], on="2026-09-20", number="SC/AUG", dated="2026-08-10", liable=2 * LAKH)
    m = month(db)
    assert (m["return"]["added_paise"], m["return"]["late"]["days"]) == (2_000_00, 0), "September's own return is not late yet"
    assert m["return"]["late"]["interest_paise"] == round(2_000_00 * 0.18 * 28 / 365)
    filed(db, SEPTEMBER)
    said_again(db, [second["id"]], number="SC/AUG", dated="2026-08-10", liable=4 * LAKH)
    late = month(db, OCTOBER)["return"]["late"]
    assert (late["days"], late["interest_paise"]) == (0, 55_24)


def test_a_row_can_be_brought_to_nothing_and_said_again_once_more(db):
    a_bill(db, "B1")
    first = deduct(db, "B1")
    filed(db)
    nil = said_again(db, [first["id"]], liable=0)
    assert nil["tax_paise"] == 0 and (owed_to(db), owed_to_the_government(db)) == (0, 0) and balanced(db)
    assert "corrected or taken back since" in refused(said_again, db, [first["id"]], status=409)
    service.take_back_a_deduction(db, FIRM, CLIENT, nil["id"], "U-1")
    assert owed_to(db) == -8_000_00 and balanced(db), "the row it replaced stands again"
    assert said_again(db, [first["id"]])["tax_paise"] == 6_000_00


def test_a_row_put_on_the_wrong_supplier_moves_from_one_to_the_other(db):
    a_bill(db, "B1")
    first = deduct(db, "B1")
    filed(db)
    said_again(db, [first["id"]], vendor="V-2", number="KM/7", inter=True, liable=4 * LAKH)
    assert (owed_to(db, "V-1"), owed_to(db, "V-2"), owed_to_the_government(db)) == (0, -8_000_00, 8_000_00) and balanced(db)
    [row] = month(db, OCTOBER)["return"]["table_4"]
    assert (row["gstin"], row["igst_paise"], row["was"]["gstin"]) == ("29DDDDD3333D1ZP", 8_000_00, "27CCCCC2222C1Z8")


def test_only_a_filed_row_is_said_again_and_only_in_a_later_month(db):
    a_bill(db, "B1")
    first = deduct(db, "B1")
    assert month(db, OCTOBER)["correctable"] == [], "an open month is put right by taking the deduction back"
    assert "not recorded as filed" in refused(said_again, db, [first["id"]], status=409)
    assert owed_to(db) == -8_000_00 and len([r for r in db.rows("gst_tds_deductions") if not r["cancelled_at"]]) == 1


def test_a_filing_recorded_by_mistake_is_taken_off_unless_a_later_month_corrects_it(db):
    a_bill(db, "B1")
    first = deduct(db, "B1")
    filed(db)
    again = said_again(db, [first["id"]])
    assert "October 2026 already corrects a row" in refused(service.take_back_the_filing, db, FIRM, CLIENT, DEDUCTOR, SEPTEMBER, status=409)
    service.take_back_a_deduction(db, FIRM, CLIENT, again["id"], "U-1")
    service.take_back_the_filing(db, FIRM, CLIENT, DEDUCTOR, SEPTEMBER)
    assert month(db)["filed"] is None and refused(service.take_back_the_filing, db, FIRM, CLIENT, DEDUCTOR, SEPTEMBER, status=409)


def test_a_late_return_says_what_it_costs_and_one_in_time_says_nothing(db):
    a_bill(db, "AUG", day="2026-08-10")
    deduct(db, "AUG", on="2026-08-12")
    late = month(db, AUGUST)["return"]["late"]
    assert (late["days"], late["on"]) == (28, "2026-10-08")
    assert late["interest_paise"] == round(8_000_00 * 0.18 * 28 / 365) and late["fee_paise"] == 28 * 50_00
    assert month(db)["return"]["late"] is None, "September's is due on 10 October"


def test_an_earlier_month_that_was_never_recorded_as_filed_is_named(db):
    """The portal takes these returns in the order of their months. A month before the portal began to ask for its order is not named, nor is one with nothing in it."""
    a_bill(db, "AUG", day="2026-08-10")
    deduct(db, "AUG", on="2026-08-12")
    assert month(db)["not_filed_before"] == ["August 2026"] and month(db, AUGUST)["not_filed_before"] == []
    db.seed("gst_tds_deductions", {**db.rows("gst_tds_deductions")[0], "id": "D-OLD", "voucher_no": "X", "deducted_on": "2024-09-12", "journal_entry_id": None})
    assert month(db)["not_filed_before"] == ["August 2026"]
    filed(db, AUGUST)
    assert month(db)["not_filed_before"] == []
    a_bill(db, "SEP")
    deduct(db, "SEP")
    filed(db)
    assert month(db)["not_filed_before"] == [], "nothing is asked about a month that is filed itself"


# ── The rest of the books ────────────────────────────────────────────────────

def test_the_tax_counts_as_paid_to_a_small_supplier_on_the_day_it_was_deducted(db):
    """Section 43B(h) of the Income-tax Act asks what was paid and when. Without this the bill would read as part unpaid for ever, by the tax."""
    from services.bill_payments import paid_by_bill, paid_or_deducted_by_bill
    a_bill(db, "B1")
    deduct(db, "B1")
    assert paid_by_bill(db, FIRM, ["B1"]) == {}
    [paid] = paid_or_deducted_by_bill(db, FIRM, CLIENT, ["B1"])["B1"]
    assert (paid.paid_on.isoformat(), paid.amount_paise) == ("2026-09-12", 8_000_00)


def test_a_bill_tax_was_deducted_from_is_not_cancelled_and_the_refusal_says_what_to_do(db):
    a_bill(db, "B1")
    first = deduct(db, "B1")
    said = refused(service.refuse_if_gst_was_deducted, db, FIRM, CLIENT, "B1", status=409)
    assert "GTD/26-27/0001" in said and "Take the deduction back first" in said
    filed(db)
    assert "correct that row to nothing in a later month" in refused(service.refuse_if_gst_was_deducted, db, FIRM, CLIENT, "B1", status=409)
    said_again(db, [first["id"]], liable=0)
    service.refuse_if_gst_was_deducted(db, FIRM, CLIENT, "B1")
    assert standing_against(db, FIRM, CLIENT, "B1") == []


def test_a_supplier_tax_was_deducted_from_is_not_deleted(db):
    from services.party_dependencies import imported_parties_with_records
    a_bill(db, "B1")
    deduct(db, "B1")
    assert "GST deducted at source" in imported_parties_with_records(db, FIRM, "vendors", ["V-1", "V-2"])["V-1"]


def test_a_ledger_row_opens_the_month_it_is_in(db):
    a_bill(db, "B1")
    made = deduct(db, "B1")
    assert service.where_it_belongs(db, FIRM, CLIENT, made["id"]) == {"kind": "deduction", "gstin": DEDUCTOR, "period": SEPTEMBER}
    assert refused(service.where_it_belongs, db, FIRM, "CLI-OTHER", made["id"], status=404)


def test_a_registration_tax_was_deducted_under_is_not_removed(db):
    from services import client_gst_registration_service as registrations
    deductor = next(r for r in db.rows("client_gst_registrations") if r["gstin"] == DEDUCTOR)
    a_bill(db, "B1")
    first = deduct(db, "B1")
    assert "GST deducted at source" in refused(registrations.withdraw, db, FIRM, deductor["id"], client_id=CLIENT, status=409)
    service.take_back_a_deduction(db, FIRM, CLIENT, first["id"], "U-1")
    assert "GST deducted at source" in refused(registrations.withdraw, db, FIRM, deductor["id"], client_id=CLIENT, status=409), "its number and its reversed entry stay in the books"
