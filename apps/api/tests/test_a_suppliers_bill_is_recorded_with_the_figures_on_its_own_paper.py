"""A supplier's bill is recorded with the tax and the total the supplier's own paper carries, where they are not to the paisa ours (POST-A-948).

The product works tax out line by line and drops the part of a paisa on each; a supplier works it out once and rounds it. So a bill could be recorded
only a paisa away from GSTR-2B, which read as an amount that does not agree, and a rounded bill was owed at a figure on no paper.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.accounting import draft_integrity
from domain.currency.document_currency import DocumentCurrency, identity_currency
from domain.gst.printed_figures import NotRounding, Printed, round_off, tax_as_printed
from models.invoices import PurchaseBillIn, PurchaseBillLineIn
from services.purchase_bills import bill_edits, bill_figures

INR = identity_currency("2026-06-10")
VENDOR = {"id": "v1", "client_id": "c1", "tds_applicable": False}


def _line(rate_paise=100100, qty=1, gst=5.0, **more):
    return {"description": "Coffee", "quantity": qty, "rate_paise": rate_paise, "gst_rate_percent": gst, "service_catalogue_id": "s1", **more}


def _bill(lines, printed=None, *, interstate=False, dc=INR, **more):
    return bill_figures._compute_bill_lines_and_totals(lines, interstate, VENDOR, "2026-06-10", "f1", dc, printed=printed, **more)


# ── the tax ───────────────────────────────────────────────────────────────────

def test_the_tax_on_the_bill_is_the_tax_recorded_and_the_lines_still_add_up_to_it():
    ours = _bill([_line()])
    assert (ours["cgst_paise"], ours["sgst_paise"]) == (2502, 2503), "1,001.00 at 5%: ours is a paisa under what a supplier rounds each half to"
    bill = _bill([_line()], {"cgst_paise": 2503, "sgst_paise": 2503})
    assert (bill["cgst_paise"], bill["sgst_paise"], bill["total_gst_paise"]) == (2503, 2503, 5006)
    assert bill["total_paise"] == bill["net_payable_paise"] == 100100 + 5006
    assert sum(ln["cgst_paise"] for ln in bill["computed_lines"]) == 2503
    assert sum(ln["line_total_paise"] for ln in bill["computed_lines"]) == bill["total_paise"]
    assert bill["tax_as_printed"] is True and bill["round_off_paise"] == 0


def test_the_difference_goes_on_the_line_of_the_highest_value_that_bears_the_tax():
    bill = _bill([_line(5000), _line(9000000, gst=0.0), _line(300000)], {"cgst_paise": 7626, "sgst_paise": 7625})
    small, untaxed, large = bill["computed_lines"]
    assert untaxed["cgst_paise"] == 0, "a line that bears no tax is given none"
    assert small["cgst_paise"] == 125 and large["cgst_paise"] == 7501


@pytest.mark.parametrize("printed", [{"cgst_paise": 2602}, {"igst_paise": 5005}, {"cgst_paise": 2402, "sgst_paise": 2503}])
def test_a_rupee_or_more_is_refused_with_both_figures(printed):
    with pytest.raises(HTTPException) as said:
        _bill([_line()], printed)
    assert said.value.status_code == 422 and "CGST ₹25.02 and SGST ₹25.03" in said.value.detail and "is not rounding" in said.value.detail


def test_a_tax_no_line_bears_is_refused_even_when_it_is_a_few_paise():
    with pytest.raises(NotRounding, match="No line bears IGST"):
        tax_as_printed([{"taxable_amount_paise": 100, "cgst_paise": 1}], Printed(igst_paise=40))


def test_blocked_credit_is_added_up_after_the_suppliers_figure_is_on_the_line():
    bill = _bill([_line(itc_eligible=False, blocked_credit_reason="club")], {"cgst_paise": 2503})
    assert bill["ineligible_itc_cgst_paise"] == 2503


# ── the round-off ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("total,apart", [(105100, -5), (105200, 95), (105105, 0)])
def test_what_the_total_adds_or_takes_off_is_the_round_off(total, apart):
    bill = _bill([_line()], {"total_paise": total})
    assert bill["round_off_paise"] == apart and bill["total_paise"] == bill["net_payable_paise"] == total
    assert bill["taxable_amount_paise"] == 100100, "no part of the value of supply"


def test_a_total_a_rupee_away_is_a_missing_line_and_not_a_round_off():
    with pytest.raises(HTTPException) as said:
        _bill([_line()], {"total_paise": 105205})
    assert "The lines and their tax come to ₹1,051.05" in said.value.detail and "₹1,052.05" in said.value.detail


def test_on_a_reverse_charge_bill_the_total_is_the_value_and_there_is_no_tax_to_give():
    bill = _bill([_line(100040)], {"total_paise": 100000}, is_reverse_charge=True)
    assert bill["round_off_paise"] == -40 and bill["net_payable_paise"] == 100000 and bill["cgst_paise"] > 0
    assert draft_integrity.problems(draft_integrity.PURCHASE_BILL, {**_stored(bill), "is_reverse_charge": True}, bill["computed_lines"]) == []
    with pytest.raises(HTTPException) as said:
        _bill([_line()], {"cgst_paise": 2503}, is_reverse_charge=True)
    assert "charges no tax on a reverse-charge bill" in said.value.detail


def test_a_foreign_bill_takes_none_of_it():
    dollars = DocumentCurrency(**{**INR.__dict__, "currency": "USD", "is_foreign": True}) if "is_foreign" in INR.__dict__ else None
    dollars = dollars or type("Dollars", (), {"currency": "USD"})()
    with pytest.raises(HTTPException) as said:
        bill_figures._as_the_bill_has_it([], {"total_paise": 100}, dollars, False)
    assert "for a bill in rupees" in said.value.detail


def test_a_bill_with_nothing_printed_is_what_it_always_was():
    bill = _bill([_line()], None)
    assert bill == _bill([_line()], {"cgst_paise": None, "total_paise": None})
    assert bill["round_off_paise"] == 0 and bill["tax_as_printed"] is False and round_off(105105, Printed()) == 0


# ── the value of a line ───────────────────────────────────────────────────────

def test_a_rate_finer_than_a_paisa_keeps_the_value_the_bill_prints():
    bill = _bill([_line(1235, qty=1000, printed_value_paise=1234560)])
    assert bill["taxable_amount_paise"] == 1234560 and bill["computed_lines"][0]["rate_paise"] == 1235
    with pytest.raises(HTTPException) as said:
        _bill([_line(1235, qty=1000, printed_value_paise=1200000)])
    assert "more than the rate's own rounding" in said.value.detail


# ── the doors ─────────────────────────────────────────────────────────────────

def _payload(**more):
    return {"client_id": "c1", "vendor_id": "v1", "bill_date": "2026-06-10", "lines": [_line()], **more}


def test_the_models_take_the_figures_and_refuse_a_negative_one():
    said = PurchaseBillIn(**_payload(printed={"cgst_paise": 2503, "total_paise": 105200}))
    assert said.model_dump()["printed"] == {"cgst_paise": 2503, "sgst_paise": None, "igst_paise": None, "cess_paise": None, "total_paise": 105200}
    for wrong in ({"cgst_paise": -1}, {"total_paise": 0}):
        with pytest.raises(ValidationError):
            PurchaseBillIn(**_payload(printed=wrong))
    with pytest.raises(ValidationError):
        PurchaseBillLineIn(**_line(printed_value_paise=-1))


def test_the_figures_are_not_changed_without_the_lines_they_are_checked_against():
    with pytest.raises(HTTPException) as said:
        bill_edits._reject_an_edit_the_bill_cannot_take("draft", {"printed": {"total_paise": 1}}, {})
    assert "send the lines with them" in said.value.detail


# ── what is posted, and what is checked before it ─────────────────────────────

def _stored(bill):
    return {k: bill[k] for k in ("taxable_amount_paise", "cgst_paise", "sgst_paise", "igst_paise", "cess_paise", "total_paise", "round_off_paise",
                                 "total_gst_paise", "net_payable_paise", "tds_paise", "ineligible_itc_cgst_paise", "ineligible_itc_sgst_paise",
                                 "ineligible_itc_igst_paise", "ineligible_itc_cess_paise")}


def test_a_draft_that_carries_them_adds_up_and_a_forged_round_off_does_not():
    bill = _bill([_line()], {"cgst_paise": 2503, "sgst_paise": 2503, "total_paise": 105100})
    assert draft_integrity.problems(draft_integrity.PURCHASE_BILL, _stored(bill), bill["computed_lines"]) == []
    forged = {**_stored(bill), "round_off_paise": 500000, "total_paise": 100100 + 5006 + 500000, "net_payable_paise": 100100 + 5006 + 500000}
    assert any("under a rupee" in p.text for p in draft_integrity.problems(draft_integrity.PURCHASE_BILL, forged, bill["computed_lines"]))
    foreign = {**_stored(bill), "txn_currency": "USD"}
    assert any("in rupees" in p.text for p in draft_integrity.problems(draft_integrity.PURCHASE_BILL, foreign, bill["computed_lines"], to_base=lambda p: p))


@pytest.mark.parametrize("paise,debit,credit", [(40, 40, 0), (-40, 0, 40)])
def test_the_round_off_has_its_own_leg(monkeypatch, paise, debit, credit):
    from services.phase2_journal_service import phase2_journal_service
    monkeypatch.setattr(phase2_journal_service, "_find_account", lambda *a, **k: k["system_key"])
    assert phase2_journal_service._bill_round_off(None, "f1", "c1", paise) == [
        {"account_id": "round_off", "debit_paise": debit, "credit_paise": credit, "narration": "Round-off on the supplier's bill"}]
    assert phase2_journal_service._bill_round_off(None, "f1", "c1", 0) == []
