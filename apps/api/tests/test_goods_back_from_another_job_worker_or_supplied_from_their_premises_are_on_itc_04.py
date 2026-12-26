"""POST-C-043: Tables 5B and 5C of FORM GST ITC-04, the tax on goods that did not come back in time, and the rate a job-work challan keeps.

WHAT WAS WRONG
    A lot could only say that goods came back from the job worker they were sent to, so goods that came back from another job worker and
    goods sold from a job worker's premises had no place, and the statement said Tables 5B and 5C were not derived. Goods sold from the
    premises stayed "with the job worker" for ever. Goods whose s.143 period had ended were listed with the value at stake and no tax.
    And a job-work challan's GST rate was thrown away with its tax, so Table 4 showed nil for every challan the product had made.

THE TEXTS (all stored): the form and GSTN's tool v2.15; CGST s.143(1), (3) and (4); Rule 45(4); Rule 88B(2).
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.gst import itc_04 as itc
from models.sales_cycle import ChallanReturnIn
from services import sales_cycle_service
from tests import test_itc_04_is_derived_from_the_challans_already_entered as base
from tests.test_itc_04_is_derived_from_the_challans_already_entered import (  # noqa: F401 — the fixtures
    CLIENT, FIRM, WORKER_GSTIN, _challan, _clock, _line, _record, _statement)

db = base.db        # the other file's fixture, under its own name

OTHER_GSTIN = "27AAPFU0939F1ZV"


def _lot(db, challan, line, qty, on, kind=itc.LOT_SAME_WORKER, **extra):
    return db.seed("delivery_challan_returns", {
        "firm_id": challan["firm_id"], "client_id": challan["client_id"], "challan_id": challan["id"], "challan_line_id": line["id"],
        "returned_on": on, "quantity_returned": qty, "quantity_lost_or_wasted": "0", "job_worker_challan_no": None,
        "job_worker_challan_date": None, "nature_of_job_work": "Machining", "lot_kind": kind, **extra})


def _kinds(table):
    return [g["kind"] for g in table["gaps"]]


# ── the three parts of Table 5 ───────────────────────────────────────────────

def test_each_lot_is_on_its_own_part_of_table_5_and_on_no_other(db):
    c = _challan(db, "JW/1", "2026-05-10")
    ln = _line(db, c, qty="100")
    _lot(db, c, ln, "10", "2026-05-20", job_worker_challan_no="W/1")
    _lot(db, c, ln, "20", "2026-05-21", itc.LOT_OTHER_WORKER, other_worker_name="Second Works", other_worker_gstin=OTHER_GSTIN, job_worker_challan_no="S/9")
    _lot(db, c, ln, "30", "2026-05-22", itc.LOT_SUPPLIED, supply_invoice_no="INV/7", supply_invoice_date="2026-05-22")
    db.seed("client_sales_invoices", {"firm_id": FIRM, "client_id": CLIENT, "invoice_no": "INV/7", "invoice_date": "2026-05-22", "status": "issued"})

    out = _statement(db, window="2026-27:Q1")

    (a,), (b,), (s,) = (out[t]["rows"] for t in ("table_5a", "table_5b", "table_5c"))
    assert (a["quantity"], a["job_worker"]["gstin"]) == ("10.000", WORKER_GSTIN)
    assert (b["quantity"], b["job_worker"]["gstin"], b["job_worker"]["name"], b["original_challan_no"]) == ("20.000", OTHER_GSTIN, "Second Works", "JW/1")
    assert (s["quantity"], s["job_worker"]["gstin"], s["supply_invoice_no"], s["supply_invoice_date"]) == ("30.000", WORKER_GSTIN, "INV/7", "2026-05-22")
    assert not out["table_5b"]["gaps"] and not out["table_5c"]["gaps"]
    # What is left is what is neither back nor supplied, and the two are told apart.
    ((balance,),) = [r["lines"] for r in out["outstanding"]]
    assert (balance["returned"], balance["supplied"], balance["outstanding"]) == ("30.000", "30.000", "40.000")
    q1 = next(w for r in out["readings"] if r["cadence"] == itc.QUARTERLY for w in r["windows"] if w["key"] == "2026-27:Q1")
    assert (q1["table_5a_rows"], q1["table_5b_rows"], q1["table_5c_rows"]) == (1, 1, 1)


def test_a_lot_from_before_the_three_kinds_is_goods_back_from_the_same_worker(db):
    c = _challan(db, "JW/2", "2026-05-10")
    base._came_back(db, c, _line(db, c), "10", "2026-05-20")
    out = _statement(db, window="2026-27:Q1")
    assert out["table_5a"]["count"] == 1 and out["table_5b"]["count"] == 0 and out["table_5c"]["count"] == 0


def test_a_supply_from_an_unregistered_workers_premises_names_the_condition_the_act_puts_on_it(db):
    c = _challan(db, "JW/3", "2026-05-10", gstin=None)
    _lot(db, c, _line(db, c), "5", "2026-05-22", itc.LOT_SUPPLIED, supply_invoice_no="INV/8", supply_invoice_date="2026-05-22")
    table = _statement(db, window="2026-27:Q1")["table_5c"]
    assert "supplied_from_an_unregistered_worker" in _kinds(table)
    assert table["rows"][0]["job_worker"]["state_code"] == "29"


@pytest.mark.parametrize("invoice,kind", [
    (None, "supply_invoice_not_in_the_books"),
    ({"status": "draft", "invoice_date": "2026-05-22"}, "supply_invoice_not_in_the_books"),
    ({"status": "cancelled", "invoice_date": "2026-05-22"}, "supply_invoice_not_in_the_books"),
    ({"status": "issued", "invoice_date": "2026-05-23"}, "supply_invoice_date"),
    ({"status": "issued", "invoice_date": "2026-05-22", "client_id": "CLI-OTHER"}, "supply_invoice_not_in_the_books"),
])
def test_the_invoice_a_supply_names_is_looked_for_in_this_clients_books(db, invoice, kind):
    c = _challan(db, "JW/4", "2026-05-10")
    _lot(db, c, _line(db, c), "5", "2026-05-22", itc.LOT_SUPPLIED, supply_invoice_no="INV/9", supply_invoice_date="2026-05-22")
    if invoice:
        db.seed("client_sales_invoices", {"firm_id": FIRM, "client_id": CLIENT, "invoice_no": "INV/9", **invoice})
    assert _kinds(_statement(db, window="2026-27:Q1")["table_5c"]) == [kind]


# ── recording one ────────────────────────────────────────────────────────────

def test_the_last_lot_may_be_a_supply_and_the_clock_stops(db):
    c = _challan(db, "JW/5", "2026-05-10")
    ln = _line(db, c, qty="10")
    _record(db, c, ln, quantity_returned=4.0)
    row = _record(db, c, ln, quantity_returned=6.0, lot_kind=itc.LOT_SUPPLIED, supply_invoice_no="INV/1", supply_invoice_date="2026-08-20",
                  job_worker_challan_no=None)
    assert row["challan_marked_received_back"] is True and row["lot_kind"] == itc.LOT_SUPPLIED
    assert not _statement(db)["outstanding"]


def test_the_worker_the_goods_were_sent_to_is_not_another_worker(db):
    c = _challan(db, "JW/6", "2026-05-10")
    with pytest.raises(HTTPException) as e:
        _record(db, c, _line(db, c), lot_kind=itc.LOT_OTHER_WORKER, other_worker_gstin=WORKER_GSTIN)
    assert e.value.status_code == 422 and "is the job worker the goods were sent to" in e.value.detail
    assert not db.rows("delivery_challan_returns")


def _body(**kw):
    return ChallanReturnIn(**{"client_id": CLIENT, "challan_line_id": "L", "returned_on": "2026-08-20", "quantity_returned": 4, **kw})


@pytest.mark.parametrize("kw,says", [
    ({"lot_kind": itc.LOT_OTHER_WORKER}, "Name the other job worker by GSTIN"),
    ({"lot_kind": itc.LOT_OTHER_WORKER, "other_worker_gstin": "27AAPFU0939F1ZX"}, "check"),
    ({"lot_kind": itc.LOT_OTHER_WORKER, "other_worker_state_code": "96"}, "offers no State"),
    ({"other_worker_state_code": "27"}, "say the goods came back from another job worker"),
    ({"supply_invoice_no": "INV/1", "supply_invoice_date": "2026-08-20"}, "say the goods were supplied"),
    ({"lot_kind": itc.LOT_SUPPLIED, "supply_invoice_no": "INV/1"}, "makes both mandatory"),
    ({"lot_kind": itc.LOT_SUPPLIED, "supply_invoice_no": "INV/1", "supply_invoice_date": "2026-08-20", "job_worker_challan_no": "W/1"}, "leave the job worker's challan out"),
    ({"lot_kind": "sent_on"}, "back_from_another_worker"),
])
def test_each_kind_carries_its_own_particulars_and_no_others(kw, says):
    with pytest.raises(ValidationError) as e:
        _body(**kw)
    assert says in str(e.value)


def test_a_gstin_carries_the_state_so_one_of_the_two_is_kept():
    body = _body(lot_kind=itc.LOT_OTHER_WORKER, other_worker_gstin=OTHER_GSTIN.lower(), other_worker_state_code="29")
    assert (body.other_worker_gstin, body.other_worker_state_code) == (OTHER_GSTIN, None)


# ── the tax on goods not back in time ────────────────────────────────────────

def test_goods_not_back_within_the_year_carry_tax_and_interest_from_the_day_they_left(db):
    """100 kg at Rs 10,00,000 and 18%, sent 10-05-2025; 40 back in time; today is 01-10-2026."""
    c = _challan(db, "JW/7", "2025-05-10")
    ln = _line(db, c, qty="100", taxable=10_00_000_00)
    _lot(db, c, ln, "40", "2026-05-10")                          # the last day of the year: in time
    (d,) = _statement(db)["deemed_supplies"]
    assert (d["supplied_on"], d["last_day_of_the_period"]) == ("2025-05-10", "2026-05-10")
    (row,) = d["lines"]
    assert (row["quantity"], row["taxable_value_paise"], row["gst_rate"]) == ("60.000", 6_00_000_00, "18")
    assert (d["cgst_paise"], d["sgst_paise"], d["igst_paise"], d["tax_paise"]) == (54_000_00, 54_000_00, 0, 1_08_000_00)
    # The GSTR-3B of May 2025 was due on 20 June 2025: 468 days at 18% on the whole tax, rounded up.
    days = (date(2026, 10, 1) - date(2025, 6, 20)).days
    assert d["interest_from_due_date"] == "2025-06-20" and d["interest_days"] == days == 468
    assert d["interest_paise"] == -(-1_08_000_00 * 1800 * days // (10_000 * 365))
    assert "88B(2)" in d["interest_note"] and "files monthly" in d["interest_note"]


def test_goods_that_came_back_a_day_late_were_supplied_all_the_same(db):
    """Nothing is outstanding, so before this nothing was said of them."""
    c = _challan(db, "JW/8", "2025-05-10", status="received_back", received_back_on="2026-05-11", is_inter_state=True)
    ln = _line(db, c, qty="10", taxable=1_00_000_00)
    _lot(db, c, ln, "10", "2026-05-11")
    out = _statement(db)
    assert not out["outstanding"]
    (d,) = out["deemed_supplies"]
    assert (d["lines"][0]["quantity"], d["igst_paise"], d["cgst_paise"]) == ("10.000", 18_000_00, 0)


def test_what_came_back_in_time_in_an_earlier_year_is_read_before_the_rest_is_called_late(db):
    """The year's read holds only the last lot; judging by it would call the whole challan late."""
    c = _challan(db, "JW/9", "2025-05-10", status="received_back", received_back_on="2026-05-11")
    ln = _line(db, c, qty="100", taxable=1_00_000_00)
    _lot(db, c, ln, "90", "2025-12-01")                          # FY 2025-26, in time
    _lot(db, c, ln, "10", "2026-05-11")                          # FY 2026-27, a day late
    (d,) = _statement(db)["deemed_supplies"]
    assert d["lines"][0]["quantity"] == "10.000"


@pytest.mark.parametrize("kw,lots", [
    ({"sent": "2025-05-10", "received_back_on": "2026-05-10", "status": "received_back"}, []),       # wholly back on the last day
    ({"sent": "2025-05-10"}, [("100", "2026-01-05", itc.LOT_SUPPLIED)]),                               # supplied from the premises in time
    ({"sent": "2025-10-01"}, []),                                                                      # the last day is today: still running
    ({"sent": "2020-05-10", "goods_kind": "moulds_dies_jigs_fixtures_tools"}, []),                    # no period runs on tools
    ({"sent": "2024-05-10", "goods_kind": "capital_goods"}, []),                                       # three years, not one
    ({"sent": "2020-05-10", "goods_kind": None}, []),                                                  # nobody can say which period
    ({"sent": "2025-05-10", "extended_to": "2026-12-31"}, []),                                         # the Commissioner's extension
    ({"sent": "2025-05-10", "status": "received_back"}, []),                                           # back, on a day nobody recorded
])
def test_nothing_is_called_a_supply_where_the_act_does_not_make_it_one(db, kw, lots):
    kw = dict(kw)
    c = _challan(db, "JW/10", kw.pop("sent"), **kw)
    ln = _line(db, c, qty="100")
    for qty, on, kind in lots:
        _lot(db, c, ln, qty, on, kind, supply_invoice_no="INV/1", supply_invoice_date=on)
    assert _statement(db)["deemed_supplies"] == []


def test_a_challan_with_no_rate_says_so_and_works_out_no_tax(db):
    c = _challan(db, "JW/11", "2025-05-10")
    _line(db, c, rate="0", desc="Steel bar")
    out = _statement(db, "2025-26", window="2025-26:Q1")
    (d,) = out["deemed_supplies"]
    assert d["tax_paise"] == 0 and d["interest_paise"] == 0 and d["lines"][0]["rate_not_held"] is True
    assert d["gaps"] == ["No GST rate is held for Steel bar, so no tax is worked out on it."]
    assert "tax_rate" in _kinds(out["table_4"])


# ── the rate a job-work challan keeps ────────────────────────────────────────

@pytest.mark.parametrize("reason,kept", [("job_work", 18.0), ("sale_on_approval", 0.0)])
def test_a_job_work_challan_keeps_its_rate_and_charges_nothing(db, reason, kept):
    """FORM GST ITC-04 asks for the rate. No other movement that is not a supply is on it, so no other keeps one."""
    made = sales_cycle_service.create_challan(db, FIRM, {
        "client_id": CLIENT, "document_no": "DC/1", "document_date": "2026-10-01", "reason": reason,
        "goods_kind": "inputs" if reason == "job_work" else None, "consignee_name": "Works", "is_inter_state": False,
        "lines": [{"description": "Steel bar", "hsn_sac": "7214", "quantity": 100, "unit": "KGS", "rate_paise": 10000, "gst_rate_percent": 18}]}, "u1")
    (line,) = [r for r in db.rows("delivery_challan_lines") if r["challan_id"] == made["id"]]
    assert float(line["gst_rate_percent"]) == kept
    assert (line["cgst_paise"], line["sgst_paise"], line["igst_paise"]) == (0, 0, 0)
    assert made["total_paise"] == made["taxable_paise"]


def test_the_tax_is_said_to_be_the_challans_own_value_and_no_month_is_chosen():
    assert "s.15" in itc.TAX_ON_DEEMED_SUPPLY_BASIS and "does not say which month" in itc.TAX_ON_DEEMED_SUPPLY_BASIS
    assert "GSTR-1 and GSTR-3B built here do not carry it" in itc.TAX_ON_DEEMED_SUPPLY_BASIS
