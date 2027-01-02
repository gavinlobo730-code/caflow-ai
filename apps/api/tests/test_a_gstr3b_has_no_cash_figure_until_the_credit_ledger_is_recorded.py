"""A GSTR-3B built with no opening balance of the credit ledger gives no cash figure, and is not kept (POST-A-998).

WHAT WAS WRONG
    The electronic credit ledger is a portal figure this product cannot see. Where nobody had recorded what it held when the return's period opened, and no
    earlier return carried it forward, the set-off took it as NIL, with a sentence beside the answer. CGST Act s.49(4) lets that credit pay the tax before any
    cash is due, so a client brought here part-way through the year was shown, and could save and file on, a cash figure that was too high by whatever
    the portal held. The same nil then closed the return and opened the next one.

    The owner's rule of 1 January 2027: nothing is assumed. The balance is asked for, an empty ledger being one of the answers, and until it is given nothing
    that rests on it has a figure.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.gst_workspace as gw
import services.gst_credit_ledger_service as svc
import services.gst_return_service as grs
from domain.gst import credit_ledger as cl
from domain.gst.credit_ledger import CreditBalance
from models.gst_from_books import FromBooksRequest
from services import ai_book_lookups, report_transactions_service
from services.gst_from_books import books_returns
from services.gst_workspace import gstr3b_desk, return_desk, return_state
from tests import test_gst_return_reconciliation as rec

FIRM, CLI, GSTIN = rec.FIRM, "CLI", rec.GSTIN
USER = {"id": "u-int", "auth_user_id": "u-auth", "firm_id": FIRM, "role": "Partner", "email": "ca@example.com"}


@pytest.fixture()
def july(monkeypatch):
    """A July with Rs 1,800 of tax on sales, reverse charge on nothing, and no answer about the ledger."""
    db = rec._setup(monkeypatch)
    rec._issue_invoice(db, "INV-JUL", 10_00000, 90000, 90000, date="2025-07-10")
    return db


def _record(db, start="2025-07-01", **paise):
    svc.record_opening(db, firm_id=FIRM, client_id=CLI, gstin=GSTIN, window_start=start, balance=CreditBalance(**paise), note=None, recorded_by=None)


def test_the_return_says_what_to_record_and_gives_no_figure_that_rests_on_it(july):
    built = grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN)
    assert built["net_tax_paise"] is None and built["cash_payable_paise"] is None and built["itc_carried_forward_paise"] is None
    left = built["working"]["net_payable"]
    assert [left[k] for k in ("igst_paise", "cgst_paise", "sgst_paise", "total_paise", "challan_total_paise")] == [None] * 5
    assert set(built["working"]["itc_utilisation"].values()) == {None}
    assert built["working"]["payment_by_head"]["through_credit"] is None and set(built["working"]["payment_by_head"]["cash"].values()) == {None}
    assert built["credit_ledger"]["opening"]["balance"] is None and built["credit_ledger"]["closing"] is None
    assert cl.why_there_is_no_set_off(built) == cl.NOT_RECORDED_SENTENCE
    # What does not rest on it is all there.
    assert built["tax_liability_paise"] == 180000 and left["rcm_cash_paise"] == 0


def test_recording_that_it_was_empty_gives_the_figure_and_so_does_recording_what_was_in_it(july):
    _record(july)
    assert grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN)["cash_payable_paise"] == 180000
    _record(july, cgst_paise=90000, sgst_paise=40000)
    built = grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN)
    assert built["cash_payable_paise"] == 50000 and cl.why_there_is_no_set_off(built) is None


def test_late_interest_is_not_worked_on_a_cash_figure_that_is_not_there_and_the_late_fee_still_is(july):
    built = grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN, filed_on=date(2025, 9, 20))
    late = built["late_filing"]
    assert late["available"] and late["days_late"] == 31
    assert late["interest_total_paise"] is None and late["interest_by_head"] == [] and "opening balance" in late["interest_gap"]
    assert late["late_fee"]["fee_paise"] > 0
    _record(july)
    worked = grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN, filed_on=date(2025, 9, 20))["late_filing"]
    assert worked["interest_total_paise"] > 0 and worked["interest_gap"] is None
    assert worked["late_fee"] == late["late_fee"]


def test_build_and_keep_shows_the_return_and_keeps_nothing_until_it_is_recorded(july, monkeypatch):
    kept = []
    monkeypatch.setattr(books_returns, "gstr3b_from_books_endpoint",
                        lambda req, current_user: grs.gstr3b_from_books(july, FIRM, req.client_id, req.period, GSTIN))
    monkeypatch.setattr(gstr3b_desk, "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(return_desk, "_keep_built_return", lambda *a: kept.append(a[-1]) or {"id": "R1"})
    ask = FromBooksRequest(client_id=CLI, period="072025", gstin=GSTIN)
    first = gstr3b_desk.build_and_keep_gstr3b(req=ask, current_user=USER)
    assert first["saved"] is None and first["not_kept"] == cl.NOT_RECORDED_SENTENCE and not kept
    assert first["tax_liability_paise"] == 180000, "the return is still shown"
    _record(july)
    second = gstr3b_desk.build_and_keep_gstr3b(req=ask, current_user=USER)
    assert second["saved"] == {"id": "R1"} and second["not_kept"] is None and kept[0]["cash_payable_paise"] == 180000


def test_a_return_saved_on_an_opening_nobody_had_given_does_not_open_the_next_one(july):
    """Rows kept before this rule can carry `not_recorded`: their closing was worked from a nil nobody gave, and it is asked for instead of carried."""
    row = {"id": "JUN", "firm_id": FIRM, "client_id": CLI, "gstin": GSTIN, "period": "062025", "status": "submitted", "credit_closing_as_of": "2025-06-30",
           "credit_closing_igst_paise": 7, "credit_closing_cgst_paise": 0, "credit_closing_sgst_paise": 0, "credit_closing_cess_paise": 0}
    july.seed("gstr3b_returns", {**row, "credit_opening_source": "not_recorded"})
    assert svc.previous_closing(july, FIRM, CLI, GSTIN, "2025-07-01") is None
    assert svc.opening_for(july, FIRM, CLI, GSTIN, "2025-07-01").known is False
    july.rows("gstr3b_returns")[0]["credit_opening_source"] = "previous_return"
    assert svc.previous_closing(july, FIRM, CLI, GSTIN, "2025-07-01").balance.igst_paise == 7


def test_a_saved_return_is_not_called_stale_for_a_figure_the_books_cannot_give(july, monkeypatch):
    """Taking a recorded balance away leaves the books with no tax-after-credit to compare: that is said, and is not a difference from nil."""
    saved = {"id": "R1", "status": "draft", "period": "072025", "client_id": CLI, "gstin": GSTIN,
             "tax_liability_paise": 180000, "itc_claimed_paise": 0, "net_tax_paise": 180000}
    fresh = grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN)
    state = return_state._staleness(saved, fresh)
    assert state["stale"] is False and state["books"]["net_tax_paise"] is None and state["not_comparable"] == cl.NOT_RECORDED_SENTENCE
    _record(july)
    state = return_state._staleness(saved, grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN))
    assert state["stale"] is False and state["not_comparable"] is None and state["books"]["net_tax_paise"] == 180000
    # And recompute writes nothing over the kept figures.
    monkeypatch.setattr(return_desk, "_load_return_or_none", lambda *a: saved)
    monkeypatch.setattr(return_desk, "_approval_needed_to_change", lambda *a: None)
    monkeypatch.setattr(return_state, "_books_now", lambda *a: fresh)
    monkeypatch.setattr(return_desk, "_return_writer", lambda: pytest.fail("nothing is written"))
    with pytest.raises(HTTPException) as e:
        gw.recompute_gstr3b("R1", dry_run=False, current_user=USER)
    assert e.value.status_code == 409 and e.value.detail == cl.NOT_RECORDED_SENTENCE


def test_the_month_report_and_the_assistant_say_it_too(july):
    report = report_transactions_service.gst_summary(july, FIRM, CLI, "2025-07")
    assert report["gstr3b"]["cash_payable"] is None and report["gstr3b"]["net_cgst"] is None and report["gstr3b"]["itc_carried_forward"] is None
    assert report["gstr3b"]["set_off_gap"] == cl.NOT_RECORDED_SENTENCE
    fact = ai_book_lookups.gst_for_month(FIRM, CLI, july, (2025, 7))
    cash = next(line for line in fact.lines if line["label"].endswith("cash payable"))
    assert cash["amount_paise"] is None
    assert any(line["note"] == cl.NOT_RECORDED_SENTENCE for line in fact.lines)
    _record(july)
    assert report_transactions_service.gst_summary(july, FIRM, CLI, "2025-07")["gstr3b"]["cash_payable"] == 180000


def test_a_turnover_that_could_not_be_read_is_not_called_not_recorded(july, monkeypatch):
    """A failed read came back as nothing recorded, and the late fee's sentence asks for a figure the client may have on file (POST-A-998). Both returns say the read failed."""
    def down(*_a, **_k):
        raise RuntimeError("the database did not answer")
    read = grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN, filed_on=date(2025, 9, 20))["late_filing"]
    assert grs.TURNOVER_NOT_READ not in read["caveats"]
    monkeypatch.setattr(grs.client_gst_turnover_service, "turnover_governing_period", down)
    assert grs.TURNOVER_NOT_READ in grs.gstr3b_from_books(july, FIRM, CLI, "072025", GSTIN, filed_on=date(2025, 9, 20))["late_filing"]["caveats"]
    said = [str(v) for v in grs.gstr1_from_books(july, FIRM, CLI, "072025", GSTIN)["validation_warnings"]]
    assert sum(grs.TURNOVER_NOT_READ in v for v in said) == 1
