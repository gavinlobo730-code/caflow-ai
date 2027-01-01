"""FORM GSTR-5, the return of a non-resident taxable person (CGST Act s.39(5), POST-A-966): each table from the month's own documents, what pays the tax, what an earlier month is put right for, and
what being late costs. Every figure below is worked by hand from the month in `_gstr5_books`.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

import services.gstr5_service as service
from domain import compliance_engine as ce
from domain.gst import gstr5 as form, late_filing, registrations as reg
from domain.gst.gstr3b_computer import ImportOfGoods, SalesTransaction
from tests._an_empty_credit_ledger import compute_gstr3b
from services import period_lock_service
from tests import _gstr5_books as b
from tests._gstr5_books import CLIENT, FIRM, LAKH, NOVEMBER, OCTOBER, SEPTEMBER

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


@pytest.fixture
def db(monkeypatch):
    return b.a_non_resident(monkeypatch)


def _source(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _heads(rows):
    return form.heads_of(rows)


def _row(answer, head):
    return next(r for r in answer["table_11"] if r["head"] == head)


# ── the form, table by table ─────────────────────────────────────────────────

def test_each_sale_is_in_the_table_the_form_gives_it(db):
    b.a_busy_september(db)
    a = b.month(db)
    assert [(d["number"], d["gstin"][:2], d["place_of_supply"]) for d in a["table_5"]] == [("S-1", "29", "29 Karnataka"), ("S-2", "27", "27 Maharashtra")]
    assert [(d["number"], d["value_paise"]) for d in a["table_6"]] == [("S-3", 1_77_000_00)]     # Rs 1,77,000 with its tax, over the lakh
    assert [(r["place_of_supply"], r["rate"], r["taxable_paise"]) for r in a["table_7a"]] == [("27 Maharashtra", 18.0, 40_000_00)]
    assert [(r["place_of_supply"], r["rate"], r["taxable_paise"]) for r in a["table_7b"]] == [("29 Karnataka", 18.0, 50_000_00)]
    note = a["table_8b"][0]
    assert (note["kind"], note["number"], note["original_number"], note["original_dated"]) == ("Credit note", "CN-1", "S-1", "2026-09-15")


def test_what_the_form_has_no_table_for_is_named_and_not_put_in_another(db):
    b.a_busy_september(db)
    a = b.month(db)
    assert [(n["what"], n["number"], n["taxable_paise"]) for n in a["no_table_for"]] == [("Sale", "S-8", 60_000_00), ("Export", "S-6", 5 * LAKH), ("Nil-rated, exempt or non-GST supplies", "", 10_000_00)]
    everywhere = {d["number"] for k in ("table_5", "table_6", "table_8b") for d in a[k]}
    assert not everywhere & {"S-6", "S-7", "S-8"}


def test_table_3_is_the_bill_of_entry_with_the_rate_worked_back_from_its_tax(db):
    b.bill_of_entry(db, "7654321")
    entry = b.month(db)["table_3"][0]
    # Rs 8,00,000 assessed, Rs 80,000 and Rs 8,000 of customs duty with it: Rs 8,88,000 is what integrated tax is charged on, and 18% of it is Rs 1,59,840.
    assert entry["rows"] == [{"rate": 18.0, "taxable_paise": 8_88_000_00, "igst_paise": 1_59_840_00, "cess_paise": 0, "itc_igst_paise": 1_59_840_00, "itc_cess_paise": 0}]
    assert (entry["assessable_paise"], entry["value_paise"]) == (8 * LAKH, 10_47_840_00)


def test_a_bill_of_entry_with_items_at_two_rates_is_two_rows(db):
    b.bill_of_entry(db, "7654321", assessable=3 * LAKH, customs=0, surcharge=0, igst=41_000_00)
    for n, (value, tax) in enumerate(((2 * LAKH, 36_000_00), (1 * LAKH, 5_000_00))):
        db.seed("bill_of_entry_lines", {"firm_id": FIRM, "client_id": CLIENT, "bill_of_entry_id": "BE-7654321", "position": n, "assessable_value_paise": value, "igst_paise": tax})
    assert [(r["rate"], r["taxable_paise"], r["itc_igst_paise"]) for r in b.month(db)["table_3"][0]["rows"]] == [(5.0, 1 * LAKH, 5_000_00), (18.0, 2 * LAKH, 36_000_00)]


def test_a_blocked_part_of_an_imports_tax_is_no_credit(db):
    b.bill_of_entry(db, "7654321", blocked=9_840_00)
    a = b.month(db)
    assert a["credit_of_month"] == {"igst_paise": 1_50_000_00, "cess_paise": 0} and a["credit_left"]["igst_paise"] == 1_50_000_00


def test_a_bill_of_entry_the_portal_would_refuse_is_said(db):
    b.bill_of_entry(db, "123", port="BOM")
    assert b.month(db)["to_put_right"] == ["Bill of entry 123: the form asks for a port code of six characters and a bill of entry number of seven digits."]
    assert "six digits port code and seven digits bill of entry number" in _source("gst-notifications/form-gstr-5-as-on-2019-04-23.txt")


def test_the_tax_and_what_pays_it(db):
    b.a_busy_september(db)
    a = b.month(db)
    # Integrated: 1,80,000 + 27,000 + 9,000 less the note's 18,000. Central and State: 18,000 + 3,600 each.
    assert _heads(a["table_10"]["a"]) == {"igst_paise": 1_98_000_00, "cgst_paise": 21_600_00, "sgst_paise": 21_600_00, "cess_paise": 0}
    assert _heads(a["table_10"]["c"]) == {"igst_paise": 0, "cgst_paise": 4_500_00, "sgst_paise": 4_500_00, "cess_paise": 0}
    igst, cgst = _row(a, "igst_paise"), _row(a, "cgst_paise")
    assert (igst["payable_paise"], igst["igst_credit_paise"], igst["cash_paise"]) == (1_98_000_00, 1_59_840_00, 38_160_00)
    assert (cgst["payable_paise"], cgst["igst_credit_paise"], cgst["cash_paise"]) == (26_100_00, 0, 26_100_00)


def test_no_credit_is_taken_on_a_purchase_in_india_and_the_books_are_told(db):
    """s.17(5)(f): "goods or services or both received by a non-resident taxable person except on goods imported by him"."""
    b.bill(db, "RENT-1", 30_000_00)
    a = b.month(db)
    assert a["credit_of_month"] == {"igst_paise": 0, "cess_paise": 0} and a["table_10"] == {"a": [], "c": []}
    assert a["notes"][0].startswith("₹5,400.00 of tax on purchases in India was taken as credit in the books (RENT-1).")
    assert "(f) goods or services or both received by a non-resident taxable person except on goods imported by him;" in _source("gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt")


def test_credit_pays_no_reverse_charge_tax():
    paid = form.paid({h: 0 for h in form.HEADS}, {"igst_paise": 0, "cgst_paise": 4_500_00, "sgst_paise": 4_500_00}, {"igst_paise": 1 * LAKH, "cess_paise": 0})
    assert [r["cash_paise"] for r in paid["rows"]] == [0, 4_500_00, 4_500_00, 0] and paid["credit_left"]["igst_paise"] == 1 * LAKH


@pytest.mark.parametrize("igst,cgst,sgst,credit", [(50_000_00, 40_000_00, 40_000_00, 1 * LAKH), (0, 10_000_01, 30_000_00, 25_000_01), (80_000_00, 0, 5_000_00, 90_000_00), (10_00, 0, 0, 5_00),
                                                   (0, 40_000_00, 1_000_00, 30_000_00)])
def test_integrated_credit_is_spent_as_the_gstr3b_spends_it(igst, cgst, sgst, credit):
    """The two forms are under one section 49(5). The GSTR-3B's own set-off is given the same tax and the same import, and the answers are held equal."""
    def sold(**heads):
        return SalesTransaction(transaction_type="sales_invoice", supply_type="taxable", taxable_amount_paise=1, is_reverse_charge=False, cess_paise=0, **{**{"igst_paise": 0, "cgst_paise": 0, "sgst_paise": 0}, **heads})
    three_b = compute_gstr3b([sold(igst_paise=igst), sold(cgst_paise=cgst, sgst_paise=sgst)], [], [], imports_of_goods=[ImportOfGoods(igst_paise=credit)])
    five = form.paid({"igst_paise": igst, "cgst_paise": cgst, "sgst_paise": sgst, "cess_paise": 0}, {}, {"igst_paise": credit, "cess_paise": 0})
    assert [r["cash_paise"] for r in five["rows"][:3]] == [three_b.net_igst, three_b.net_cgst, three_b.net_sgst]
    assert five["credit_left"]["igst_paise"] == three_b.closing_igst


def test_cess_credit_pays_cess_and_nothing_else():
    paid = form.paid({"igst_paise": 1_000_00, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 700_00}, {}, {"igst_paise": 0, "cess_paise": 1_000_00})
    assert [(r["head"], r["cash_paise"], r["cess_credit_paise"]) for r in paid["rows"]][0] == ("igst_paise", 1_000_00, 0)
    assert paid["rows"][3]["cess_credit_paise"] == 700_00 and paid["credit_left"]["cess_paise"] == 300_00


def test_a_month_whose_notes_are_more_than_its_sales_owes_nothing_and_says_so(db):
    b.sale(db, "S-1", 1 * LAKH, to="KA", inter=True, day="2026-09-02")
    b.credit_note(db, "CN-1", 3 * LAKH, "S-1")
    a = b.month(db)
    assert _row(a, "igst_paise")["payable_paise"] == 0
    assert any("The month's credit notes come to more than its sales: integrated tax ₹36,000.00." in s for s in a["to_put_right"])


def test_a_note_that_names_no_invoice_is_said(db):
    b.credit_note(db, "CN-9", 10_000_00, None)
    assert "Credit note CN-9 names no invoice, and Table 8 asks for the one it corrects." in b.month(db)["to_put_right"]


def test_a_reverse_charge_bill_with_no_lines_is_in_the_table_and_its_rate_is_not_guessed(db):
    b.bill(db, "LAW-2", 50_000_00, rcm=True, lines=False)
    a = b.month(db)
    assert a["table_10"]["c"][0]["rate"] is None and a["table_10"]["c"][0]["cgst_paise"] == 4_500_00
    assert any(s.startswith("LAW-2 has no lines") for s in a["to_put_right"])


# ── whose return, and which month ────────────────────────────────────────────

def test_only_a_non_resident_has_one(monkeypatch):
    db = b.a_non_resident(monkeypatch, kind="regular")
    with pytest.raises(HTTPException) as e:
        b.month(db)
    assert "is not registered as a non-resident taxable person" in e.value.detail
    assert [t for t in reg.REGISTRATION_TYPES if reg.Registration(gstin="x", state_code="27", registration_type=t).files_gstr5] == [reg.NON_RESIDENT]


@pytest.mark.parametrize("period,said", [("082026", "This registration began on 01 Sep 2026"), ("122026", "This registration ended on 20 Nov 2026")])
def test_a_month_outside_the_registration_has_no_return(monkeypatch, period, said):
    db = b.a_non_resident(monkeypatch, ended="2026-11-20")
    with pytest.raises(HTTPException) as e:
        b.month(db, period)
    assert e.value.detail.startswith(said)


@pytest.mark.parametrize("ended,due", [(None, date(2026, 12, 13)), ("2026-12-31", date(2026, 12, 13)), ("2026-11-20", date(2026, 11, 27)), ("2026-12-04", date(2026, 12, 11))])
def test_it_is_due_on_the_thirteenth_or_a_week_after_the_registrations_last_day(monkeypatch, ended, due):
    """s.39(5): "within thirteen days after the end of a calendar month or within seven days after the last day of the period of registration ..., whichever is earlier"."""
    db = b.a_non_resident(monkeypatch, ended=ended)
    assert b.month(db, NOVEMBER)["due_on"] == due.isoformat()
    assert ce.other_gst_return_due_date("GSTR5", 2026, 11, date.fromisoformat(ended) if ended else None) == due


def test_the_week_after_the_last_day_is_a_gstr5s_alone():
    assert ce.other_gst_return_due_date("GSTR6", 2026, 11, date(2026, 11, 20)) == date(2026, 12, 13)


def test_an_additional_registrations_imports_are_said_to_be_elsewhere(monkeypatch):
    db = b.a_non_resident(monkeypatch, kind="regular")
    db.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": "29AAAAA0000A1ZY", "state_code": "29", "registration_type": "non_resident_taxable_person",
                                         "filing_frequency": "monthly", "trade_name": None, "effective_from": "2026-09-01", "effective_to": None, "deleted_at": None, "composition_category": None, "deducts_on": None})
    b.sale(db, "MAIN", 1 * LAKH, to="MH")
    b.sale(db, "OWN", 2 * LAKH, to="KA", registration_gstin="29AAAAA0000A1ZY")
    b.bill_of_entry(db, "7654321")
    a = service.month_answer(db, FIRM, CLIENT, "29AAAAA0000A1ZY", SEPTEMBER)
    assert [d["number"] for d in a["table_5"]] == ["OWN"] and a["table_3"] == []
    assert service.IMPORTS_ARE_THE_MAIN_REGISTRATIONS in a["notes"]


# ── recorded as filed ────────────────────────────────────────────────────────

def test_a_month_recorded_as_filed_keeps_what_it_said_and_closes(db):
    b.a_busy_september(db)
    before = b.month(db)
    assert b.filed(db) == {"gstin": b.NRTP, "period": SEPTEMBER, "month": "September 2026", "filed_on": "2026-10-10", "arn": "AA270926000001A"}
    db.rows("client_sales_invoices")[0]["taxable_amount_paise"] = 1
    after = b.month(db)
    assert after["filed"] == {"filed_on": "2026-10-10", "arn": "AA270926000001A"}
    assert {k: after[k] for k in before if k != "filed"} == {k: before[k] for k in before if k != "filed"}
    row = db.rows("filings")[0]
    assert (row["filing_type"], row["period_start"], row["period_end"], row["filed_date"], row["tax_payable_paise"]) == ("GSTR-5", "2026-09-01", "2026-09-30", "2026-10-10", 2_50_200_00)
    said = period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-09-20")
    assert said and said.startswith("GSTR-5 covering this date was filed on 10 Oct 2026")
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-09-20", only_in_gstr3b=True) == said     # a bill of entry feeds this return too


@pytest.mark.parametrize("on,said", [(date(2026, 9, 28), "before the period it declares ended"), (date(2099, 9, 1), "a day that has not come")])
def test_the_day_it_was_filed_is_a_day_it_could_have_been(db, on, said):
    with pytest.raises(HTTPException) as e:
        b.filed(db, on=on)
    assert e.value.status_code == 422 and said in e.value.detail and db.rows("gstr5_returns") == []


def test_the_last_return_of_a_registration_that_ended_in_the_month_can_be_filed_in_the_month(monkeypatch):
    db = b.a_non_resident(monkeypatch, ended="2026-09-20")
    b.filed(db, on=date(2026, 9, 25))
    assert db.rows("gstr5_returns")[0]["filed_on"] == "2026-09-25"


def test_a_month_is_recorded_once_and_in_its_order(db):
    b.filed(db)
    with pytest.raises(HTTPException) as e:
        b.filed(db)
    assert (e.value.status_code, e.value.detail) == (409, "The return for September 2026 is already recorded as filed.")
    b.filed(db, OCTOBER, on=date(2026, 11, 5))
    with pytest.raises(HTTPException) as e:
        service.take_back(db, FIRM, CLIENT, b.NRTP, SEPTEMBER)
    assert "The return for October 2026 is recorded, and it opened with the credit of the months before it." in e.value.detail


def test_a_month_recorded_by_mistake_is_taken_back_and_opens_again(db):
    b.filed(db)
    assert service.take_back(db, FIRM, CLIENT, b.NRTP, SEPTEMBER)["month"] == "September 2026"
    assert db.rows("gstr5_returns") == [] and b.month(db)["filed"] is None
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-09-20") is None
    with pytest.raises(HTTPException) as e:
        service.take_back(db, FIRM, CLIENT, b.NRTP, SEPTEMBER)
    assert (e.value.status_code, e.value.detail) == (409, "This month is not recorded as filed.")


def test_the_credit_a_month_leaves_opens_the_next(db):
    b.bill_of_entry(db, "7654321")
    b.sale(db, "S-1", 5 * LAKH, to="KA", inter=True)     # 90,000 of the import's 1,59,840
    b.filed(db)
    b.sale(db, "S-2", 1 * LAKH, to="KA", inter=True, day="2026-10-05")
    a = b.month(db, OCTOBER)
    assert a["opening_credit"] == {"igst_paise": 69_840_00, "cess_paise": 0, "month_name": "September 2026"}
    assert _row(a, "igst_paise") == {"head": "igst_paise", "name": "Integrated tax", "payable_paise": 18_000_00, "cash_paise": 0, "igst_credit_paise": 18_000_00, "cess_credit_paise": 0}
    assert a["credit_left"]["igst_paise"] == 51_840_00


def test_an_earlier_month_with_no_return_recorded_is_named(db):
    assert b.month(db, NOVEMBER)["not_recorded_before"] == ["September 2026", "October 2026"]
    b.filed(db)
    assert b.month(db, NOVEMBER)["not_recorded_before"] == ["October 2026"]


# ── an earlier month put right ───────────────────────────────────────────────

def _september_filed_then_changed(db):
    b.sale(db, "S-1", 2 * LAKH, to="MH")
    b.sale(db, "S-5", 40_000_00)
    b.filed(db)
    row = next(r for r in db.rows("client_sales_invoices") if r["id"] == "S-1")
    row.update(taxable_amount_paise=2_50_000_00, cgst_paise=22_500_00, sgst_paise=22_500_00, total_paise=2_95_000_00)
    db.rows("client_sales_invoices").remove(next(r for r in db.rows("client_sales_invoices") if r["id"] == "S-5"))


def test_what_the_books_now_say_differently_is_in_the_next_months_tables_8_and_9(db):
    _september_filed_then_changed(db)
    a = b.month(db, OCTOBER)
    invoice = a["table_8a"][0]
    assert (invoice["original_number"], invoice["original_gstin"], invoice["original_dated"], invoice["number"], invoice["rows"][0]["taxable_paise"]) == ("S-1", b.BUYER_MH, "2026-09-15", "S-1", 2_50_000_00)
    consumers = a["table_9"][0]
    assert (consumers["month"], consumers["inter_state"], consumers["place_of_supply"], [r["taxable_paise"] for r in consumers["rows"]]) == (SEPTEMBER, False, "27 Maharashtra", [0])
    # Rs 50,000 more on the invoice and Rs 40,000 gone from the consumers: Rs 10,000 at 18%, half to each.
    assert a["table_10"]["a"] == [{"rate": 18.0, "taxable_paise": 10_000_00, "igst_paise": 0, "cgst_paise": 900_00, "sgst_paise": 900_00, "cess_paise": 0}]


def test_a_correction_already_made_is_not_made_again(db):
    _september_filed_then_changed(db)
    b.filed(db, OCTOBER, on=date(2026, 11, 5))
    a = b.month(db, NOVEMBER)
    assert (a["table_8a"], a["table_9"], a["table_10"]["a"]) == ([], [], [])


def test_a_second_correction_is_charged_on_what_the_first_left(db):
    _september_filed_then_changed(db)
    b.filed(db, OCTOBER, on=date(2026, 11, 5))
    next(r for r in db.rows("client_sales_invoices") if r["id"] == "S-1").update(taxable_amount_paise=3 * LAKH, cgst_paise=27_000_00, sgst_paise=27_000_00, total_paise=3_54_000_00)
    a = b.month(db, NOVEMBER)
    assert a["table_10"]["a"] == [{"rate": 18.0, "taxable_paise": 50_000_00, "igst_paise": 0, "cgst_paise": 4_500_00, "sgst_paise": 4_500_00, "cess_paise": 0}]


def test_an_invoice_of_a_filed_month_that_was_never_in_its_return_is_said_and_not_added(db):
    b.filed(db)
    b.sale(db, "LATE-1", 1 * LAKH, to="KA", inter=True, day="2026-09-30")
    a = b.month(db, OCTOBER)
    assert [(c["month"], c["number"]) for c in a["carry_forward"]] == [("September 2026", "LATE-1")] and a["table_10"]["a"] == []


def test_a_correction_past_its_last_day_is_said_and_not_offered(monkeypatch):
    """s.39(9): the thirtieth of November after the year. March 2026 is of FY 2025-26, so December's return is too late for it."""
    db = b.a_non_resident(monkeypatch, began="2026-03-01")
    b.sale(db, "S-1", 1 * LAKH, to="KA", inter=True, day="2026-03-10")
    b.filed(db, "032026", on=date(2026, 4, 10))
    next(r for r in db.rows("client_sales_invoices")).update(taxable_amount_paise=2 * LAKH, igst_paise=36_000_00, total_paise=2_36_000_00)
    assert len(b.month(db, NOVEMBER)["table_8a"]) == 1
    late = b.month(db, "122026")
    assert late["table_8a"] == [] and any("the last day to put it right (section 39(9)) has passed" in s for s in late["to_put_right"])


# ── being late ───────────────────────────────────────────────────────────────

def test_what_ten_days_late_costs(monkeypatch):
    db = b.a_non_resident(monkeypatch, today=date(2026, 10, 23))
    b.a_busy_september(db)
    late = b.month(db)["late"]
    # 18% a year for ten days on Rs 38,160 and on Rs 26,100 of cash: Rs 188.19 and Rs 128.71 to the paisa above. Rs 25 a day of central tax and as much of State tax.
    assert late["days"] == 10 and [i["paise"] for i in late["interest"]] == [188_19, 128_72, 128_72, 0]
    assert late["fee_paise"] == 500_00


def test_a_return_with_no_central_tax_to_pay_is_charged_ten_rupees_a_day_under_each_act(monkeypatch):
    db = b.a_non_resident(monkeypatch, today=date(2026, 10, 23))
    b.sale(db, "S-1", 1 * LAKH, to="KA", inter=True)
    assert b.month(db)["late"]["fee_paise"] == 200_00


def test_the_fee_is_notification_5_of_2018_and_stops_at_the_acts_own_limit():
    text = _source("gst-notifications/05-2018-central-tax.txt")
    assert "in FORM GSTR- 5 by the due date under section 47 of the said Act, which is in excess of an amount of twenty- five rupees for every day" in text
    assert "where the total amount of central tax payable in the said return is nil" in text and "in excess of an amount of ten rupees for every day" in text
    def fee(days, nil=False):
        due = date(2026, 5, 13)
        return late_filing.late_fee(return_type="gstr5", financial_year="2026-27", due_date=due, filed_on=date.fromordinal(due.toordinal() + days), is_nil_return=nil).fee_paise
    assert (fee(1), fee(1, nil=True), fee(199), fee(201), fee(600, nil=True)) == (50_00, 20_00, 9_950_00, 10_000_00, 10_000_00)


def test_a_month_before_april_2025_is_not_called_late(monkeypatch):
    db = b.a_non_resident(monkeypatch, began="2024-09-01")
    a = b.month(db, "092024")
    assert a["due_on"] is None and a["late"]["fee_paise"] is None and a["late"]["said"] == [service.DUE_DATE_NOT_HELD]


# ── the texts the form was changed by ────────────────────────────────────────

def test_the_form_is_read_as_it_was_last_changed():
    changed = _source("gst-notifications/79-2020-central-tax.txt")
    assert "9. In the said rules, in FORM GSTR-5" in changed and "including reverse charge liability, if any" in " ".join(changed.split()) and "10C. On account of inward supplies liable to reverse charge" in changed
    limit = _source("gst-notifications/12-2024-central-tax.txt")
    assert "with effect from 1st day of August, 2024, in Form GSTR-5" in limit
    assert "FORM GSTR-5, under the heading “Instructions”, in serial number 3" in _source("gst-notifications/05-2026-central-tax.txt")


def test_the_limit_of_table_6_is_one_lakh_from_august_2024(monkeypatch):
    db = b.a_non_resident(monkeypatch, began="2024-07-01")
    b.sale(db, "JULY", 1_50_000_00, inter=True, day="2024-07-20")
    b.sale(db, "AUG", 1_50_000_00, inter=True, day="2024-08-20")
    assert (len(b.month(db, "072024")["table_6"]), len(b.month(db, "082024")["table_6"])) == (0, 1)
