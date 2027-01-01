"""POST-A-599: Rule 88B(1)'s proviso (Notification 12/2024-Central Tax, rule 15, in force from 10-07-2024) leaves out of the interest on a
late GSTR-3B an amount that was in the electronic cash ledger "from the due date till the date of its debit at the time of filing return".
The ledger is the portal's, so the figure is the CA's; what the interest does not read is said beside it.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from domain.gst import late_filing
from tests._an_empty_credit_ledger import EMPTY
from domain.gst.gstr3b_computer import GSTR3BResult, _set_off
from domain.gst.late_filing import interest_on_late_return
from models.gst_from_books import FromBooksRequest
from services.gst_return_service import late_filing_block

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
LAKH = 1_00_000_00
DUE, FILED = date(2025, 7, 20), date(2025, 7, 30)


def _interest(lying, filed=FILED, due=DUE):
    return interest_on_late_return(due_date=due, filed_on=filed, cash_payable_paise=LAKH, lying_in_cash_ledger_paise=lying)


def test_the_proviso_is_held_in_its_own_words():
    text = " ".join((SOURCES / "gst-notifications" / "12-2024-central-tax.txt").read_text(encoding="utf-8").split())
    assert "the said amount shall not be taken into consideration while calculating such interest if the said amount is lying in the said ledger from the due date till the date of its debit at the time of filing return" in text


def test_only_the_rest_of_the_cash_bears_interest():
    assert _interest(0).interest_paise == -(-LAKH * 1800 * 10 // (10_000 * 365))
    part = _interest(40_000_00)
    assert part.base_paise == 60_000_00 and part.interest_paise == -(-60_000_00 * 1800 * 10 // (10_000 * 365))
    assert "₹40,000 is left out" in part.basis and "12/2024" in part.basis


def test_more_cash_than_tax_leaves_nothing_and_never_a_negative():
    assert _interest(5 * LAKH).interest_paise == 0 and _interest(5 * LAKH).base_paise == 0
    assert _interest(-5).base_paise == LAKH


def test_a_return_filed_before_the_proviso_began_is_charged_on_all_of_it():
    assert late_filing.CASH_LEDGER_PROVISO_FROM == date(2024, 7, 10)
    assert _interest(LAKH, filed=date(2024, 7, 9), due=date(2024, 6, 20)).base_paise == LAKH
    assert _interest(LAKH, filed=date(2024, 7, 10), due=date(2024, 6, 20)).base_paise == 0


def _block(cash=None, filed=FILED):
    r = GSTR3BResult(outward_taxable_cgst=LAKH, outward_taxable_sgst=LAKH)
    _set_off(r, EMPTY)
    return late_filing_block(r, "062025", filed, frequency="monthly", state_code="27", aggregate_turnover_paise=None, cash_in_ledger=cash)


def test_each_head_takes_its_own_cash_and_the_answer_says_what_it_did_not_read():
    block = _block({"igst": 0, "cgst": LAKH, "sgst": 0, "cess": 0})
    by = {h["head"]: h["base_paise"] for h in block["interest_by_head"]}
    assert (by["cgst"], by["sgst"]) == (0, LAKH)
    assert not any("is not read here, so none is allowed for" in c for c in block["caveats"])
    without = _block()
    assert any("is not read here, so none is allowed for" in c for c in without["caveats"])
    assert any("EARLIER period" in c and "whole tax" in c for c in without["caveats"])


def test_a_return_filed_in_time_says_neither():
    assert not any("cash ledger" in c or "EARLIER period" in c for c in _block(filed=DUE)["caveats"])


def test_the_portal_charges_an_earlier_periods_supply_on_the_gross_tax_as_the_note_says():
    faqs = (SOURCES / "gstn-faqs" / "gst-portal-faqs-gstr-3b.txt").read_text(encoding="utf-8")
    assert "on the entire liability if the liability pertains to previous period(s) ( Gross liability )" in faqs


@pytest.mark.parametrize("cash,ok", [(None, True), ({"cgst": 100}, True), ({"cgst": -1}, False), ({"cgst": "many"}, False)])
def test_the_request_takes_whole_paise_and_no_negative(cash, ok):
    body = {"client_id": "c", "period": "062025", "filed_on": "2025-07-30", "cash_in_ledger": cash}
    if ok:
        assert FromBooksRequest(**body)
    else:
        with pytest.raises(ValidationError):
            FromBooksRequest(**body)
