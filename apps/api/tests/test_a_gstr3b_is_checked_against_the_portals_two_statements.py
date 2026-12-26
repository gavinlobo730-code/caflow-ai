"""A GSTR-3B is checked, before it is filed, against the portal's reclaim statement and its reverse-charge statement (POST-C-031).

THE SOURCE is GSTN advisory 643 of 29-12-2025, whose own two examples are cases here. WHAT IS HELD: a return that uses more than a statement holds plus
what the return adds is named, with the tax and the amount; one within it is not; a statement below nil stops a return that does not make it good; a
balance nobody recorded, or one that cannot be carried because a return in between is missing, is said to be not recorded and nothing is checked against
it; and the balance is carried through the returns saved here, for the registration's own periods.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.gst_portal_statements as router
import services.gst_portal_statement_service as svc
import services.gst_return_service as grs
from domain.gst import portal_statements as ps
from tests.test_gst_return_reconciliation import CALLER, FIRM, GSTIN, _issue_invoice, _setup

CLI = "CLI"
APRIL, MAY, JUNE, JULY = date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1), date(2026, 7, 1)


def figures(**kw) -> dict:
    return {**ps.NIL, **kw}


def payload(period="042026", *, reversed_=0, reclaimed=0, rcm_tax=0, imps=0, isrc=0) -> dict:
    """A GSTR-3B file with one figure per box, IGST, in whole rupees as the file carries them."""
    row = lambda ty, v: {"ty": ty, "iamt": v, "camt": 0, "samt": 0, "csamt": 0}                       # noqa: E731
    return {"ret_period": period, "sup_details": {"isup_rev": {"txval": 0, "iamt": rcm_tax, "camt": 0, "samt": 0, "csamt": 0}},
            "itc_elg": {"itc_avl": [row("IMPG", 77), row("IMPS", imps), row("ISRC", isrc), row("ISD", 77), row("OTH", 77)],
                        "itc_rev": [row("RUL", 77), row("OTH", reversed_)], "itc_inelg": [row("RUL", reclaimed), row("OTH", 77)]}}


def recorded(statement, start, **kw) -> list:
    return [ps.Opening(window_start=start, figures=figures(**kw))]


def judge(statement, balance_paise, **boxes):
    b = ps.balance_at(statement, APRIL, recorded(statement, APRIL, igst=balance_paise), [])
    return ps.check(b, ps.movements(payload(**boxes))[statement])


# ── The rule ────────────────────────────────────────────────────────────────

def test_each_statement_reads_its_own_boxes_and_no_other():
    m = ps.movements(payload(reversed_=10, reclaimed=4, rcm_tax=30, imps=5, isrc=6))
    assert m[ps.CREDIT_RECLAIM] == ps.Movement(adds=figures(igst=1000), uses=figures(igst=400))
    assert m[ps.REVERSE_CHARGE] == ps.Movement(adds=figures(igst=3000), uses=figures(igst=1100))


@pytest.mark.parametrize("balance,reversed_,reclaimed,short", [
    (100_00, 0, 100, 0), (100_00, 0, 101, 1_00), (0, 50, 50, 0), (0, 50, 80, 30_00), (100_00, 50, 200, 50_00), (0, 0, 0, 0),
])
def test_credit_reclaimed_may_be_the_balance_and_this_months_reversal_and_no_more(balance, reversed_, reclaimed, short):
    f = judge(ps.CREDIT_RECLAIM, balance, reversed_=reversed_, reclaimed=reclaimed)
    assert (f.short_by["igst"] if f else 0) == short
    if f:
        assert f.box == "4(D)(1)" and "gives no date" in f.message and "GSTN advisory 643" in f.message


@pytest.mark.parametrize("balance,rcm_tax,imps,isrc,short", [
    (0, 100, 40, 60, 0), (0, 100, 41, 60, 1_00), (20_00, 100, 60, 60, 0), (20_00, 0, 21, 0, 1_00),
])
def test_reverse_charge_credit_in_both_boxes_together_is_within_the_balance_and_the_tax_paid(balance, rcm_tax, imps, isrc, short):
    f = judge(ps.REVERSE_CHARGE, balance, rcm_tax=rcm_tax, imps=imps, isrc=isrc)
    assert (f.short_by["igst"] if f else 0) == short


def test_the_advisorys_own_reclaim_example_minus_ten_thousand_is_put_right_by_reversing_ten_thousand():
    stuck = judge(ps.CREDIT_RECLAIM, -10_000_00)
    assert stuck and stuck.short_by["igst"] == 10_000_00 and "stands below nil for IGST" in stuck.message
    assert "will not accept a GSTR-3B while the balance is negative" in stuck.message
    assert judge(ps.CREDIT_RECLAIM, -10_000_00, reversed_=9_999).short_by["igst"] == 1_00
    assert judge(ps.CREDIT_RECLAIM, -10_000_00, reversed_=10_000) is None


def test_the_advisorys_own_reverse_charge_example_minus_five_thousand_is_put_right_either_way():
    assert judge(ps.REVERSE_CHARGE, -5_000_00, rcm_tax=20_000, isrc=20_000).short_by["igst"] == 5_000_00
    assert judge(ps.REVERSE_CHARGE, -5_000_00, rcm_tax=25_000, isrc=20_000) is None, "paying 5,000 more in 3.1(d)"
    assert judge(ps.REVERSE_CHARGE, -5_000_00, rcm_tax=20_000, isrc=15_000) is None, "claiming 5,000 less in 4(A)(3)"


def test_each_tax_is_tested_by_itself_and_the_finding_says_the_advisory_does_not():
    b = ps.balance_at(ps.CREDIT_RECLAIM, APRIL, recorded(ps.CREDIT_RECLAIM, APRIL, igst=500_00, cgst=0), [])
    f = ps.check(b, ps.Movement(adds=figures(), uses=figures(cgst=100_00, sgst=20_00)))
    assert f and f.short_by == figures(cgst=100_00, sgst=20_00)
    assert "₹100.00 of CGST, ₹20.00 of SGST" in f.message and "does not say whether each tax is tested by itself" in f.message


# ── The balance ─────────────────────────────────────────────────────────────

def saved(period, last=None, filed=True, **boxes):
    return ps.SavedReturn(period=period, filed=filed, payload=payload(last or period, **boxes))


def test_nothing_recorded_is_not_recorded_and_never_nil():
    b = ps.balance_at(ps.CREDIT_RECLAIM, JULY, [], [saved("062026", reversed_=5)])
    assert (b.source, b.figures) == (ps.NOT_RECORDED, None) and "It is not assumed to be nil" in b.sentence
    assert ps.check(b, ps.movements(payload(reclaimed=10_00_000))[ps.CREDIT_RECLAIM]) is None


def test_a_recorded_balance_is_carried_through_every_return_saved_since():
    b = ps.balance_at(ps.CREDIT_RECLAIM, JULY, recorded(ps.CREDIT_RECLAIM, APRIL, igst=100_00),
                      [saved("042026", reversed_=50), saved("052026", reclaimed=120), saved("062026", reversed_=7, reclaimed=3)])
    assert b.source == ps.CARRIED and b.figures["igst"] == (100 + 50 - 120 + 7 - 3) * 100 and not b.provisional


def test_a_month_that_is_not_saved_here_breaks_the_run_and_is_named():
    b = ps.balance_at(ps.CREDIT_RECLAIM, JULY, recorded(ps.CREDIT_RECLAIM, APRIL, igst=100_00), [saved("042026"), saved("062026")])
    assert b.figures is None and "the GSTR-3B for May 2026 is not saved here" in b.sentence


def test_a_later_recorded_balance_needs_nothing_from_before_it():
    both = recorded(ps.CREDIT_RECLAIM, APRIL, igst=1) + recorded(ps.CREDIT_RECLAIM, JUNE, igst=900_00)
    b = ps.balance_at(ps.CREDIT_RECLAIM, JULY, both, [saved("062026", reclaimed=100)])
    assert b.figures["igst"] == 800_00
    at_once = ps.balance_at(ps.CREDIT_RECLAIM, JUNE, both, [])
    assert at_once.source == ps.RECORDED and at_once.figures["igst"] == 900_00
    assert ps.balance_at(ps.CREDIT_RECLAIM, MAY, recorded(ps.CREDIT_RECLAIM, JUNE, igst=9), []).figures is None, "a later month says nothing of an earlier"


def test_a_quarter_carries_to_the_next_quarter_and_one_that_straddles_the_window_is_refused():
    opened = recorded(ps.REVERSE_CHARGE, APRIL, igst=10_00)
    quarter = saved("042026", "062026", rcm_tax=40, isrc=30)
    assert ps.balance_at(ps.REVERSE_CHARGE, JULY, opened, [quarter]).figures["igst"] == 20_00
    b = ps.balance_at(ps.REVERSE_CHARGE, JUNE, opened, [quarter])
    assert b.figures is None and "covers part of its period" in b.sentence


def test_a_return_that_is_not_filed_makes_the_balance_provisional_and_the_filed_one_of_two_is_read():
    opened = recorded(ps.CREDIT_RECLAIM, MAY, igst=0)
    b = ps.balance_at(ps.CREDIT_RECLAIM, JUNE, opened, [saved("052026", filed=False, reversed_=5)])
    assert b.figures["igst"] == 5_00 and b.provisional == ("May 2026",) and "Not recorded as filed: May 2026" in b.sentence
    two = [saved("052026", filed=False, reversed_=5), saved("052026", filed=True, reversed_=9)]
    for order in (two, two[::-1]):
        assert ps.balance_at(ps.CREDIT_RECLAIM, JUNE, opened, order).figures["igst"] == 9_00


# ── Through the return the CA computes, and the two doors ───────────────────

@pytest.fixture()
def books(monkeypatch):
    db = _setup(monkeypatch)
    monkeypatch.setattr(router.db_provider, "service_db_or_503", lambda *a, **k: db)
    monkeypatch.setattr(router, "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(router, "log_event", lambda *a, **k: None)
    _issue_invoice(db, "INV-JUL", taxable=10_00000, cgst=90000, sgst=90000, date="2025-07-10")
    return db


def _body(**kw):
    return router.StatementOpeningIn(**{**dict(client_id=CLI, period="072025", statement="credit_reclaim", igst_paise=-10_000_00, cgst_paise=0,
                                               sgst_paise=0, cess_paise=0, note="  portal, 1 July  "), **kw})


def _july(db):
    out = grs.gstr3b_from_books(db, FIRM, CLI, "072025", GSTIN)
    return {s["statement"]: s for s in out["portal_statements"]}, [w for w in out["validation_warnings"] if "GSTN advisory 643" in w["message"]], out


def test_the_return_says_not_recorded_until_a_balance_is_and_then_names_the_breach(books):
    before, warned, out = _july(books)
    assert set(before) == set(ps.STATEMENTS) and not any(s["known"] for s in before.values()) and warned == []
    assert router.record_opening(_body(), CALLER)["success"] is True
    after, warned, again = _july(books)
    reclaim = after["credit_reclaim"]
    assert reclaim["recorded_here"] and reclaim["note"] == "portal, 1 July" and reclaim["opening"]["igst_paise"] == -10_000_00
    assert reclaim["short_by"]["igst_paise"] == 10_000_00 and not after["reverse_charge"]["known"]
    assert [w["field"] for w in warned] == ["4(D)(1)"] and warned[0]["severity"] == "warning"
    assert again["cash_payable_paise"] == out["cash_payable_paise"], "a check, never a figure of the return"


def test_a_second_recording_replaces_the_first_and_taking_it_back_is_not_a_nil(books):
    router.record_opening(_body(), CALLER)
    router.record_opening(_body(igst_paise=500), CALLER)
    router.record_opening(_body(statement="reverse_charge", igst_paise=0), CALLER)
    rows = books.rows("gst_portal_statement_openings")
    assert sorted((r["statement"], r["igst_paise"]) for r in rows) == [("credit_reclaim", 500), ("reverse_charge", 0)]
    assert _july(books)[0]["reverse_charge"]["source"] == ps.RECORDED, "a recorded nil is a known nil"
    gone = router.forget_opening(client_id=CLI, period="072025", statement="credit_reclaim", gstin=None, current_user=CALLER)
    assert gone["data"]["removed"] is True and _july(books)[0]["credit_reclaim"]["source"] == ps.NOT_RECORDED
    assert router.forget_opening(client_id=CLI, period="072025", statement="credit_reclaim", gstin=None, current_user=CALLER)["data"]["removed"] is False


def test_the_run_of_saved_returns_is_read_for_this_registration_alone(books):
    router.record_opening(_body(period="062025", igst_paise=100_00), CALLER)
    june = {"firm_id": FIRM, "client_id": CLI, "period": "062025", "status": "submitted"}
    books.seed("gstr3b_returns", {**june, "id": "J-OTHER", "gstin": "29AAAAA0000A1Z0", "payload_json": payload("062025", reversed_=999)})
    assert _july(books)[0]["credit_reclaim"]["source"] == ps.NOT_RECORDED
    books.seed("gstr3b_returns", {**june, "id": "J", "gstin": GSTIN, "payload_json": payload("062025", reversed_=5)})
    assert _july(books)[0]["credit_reclaim"]["opening"]["igst_paise"] == 105_00


def test_a_failed_read_is_said_to_be_one_and_does_not_stop_the_return(books, monkeypatch):
    def down(*a, **k):
        raise RuntimeError("PostgREST is down")
    monkeypatch.setattr(svc, "_openings", down)
    now, warned, _ = _july(books)
    assert {s["source"] for s in now.values()} == {ps.UNREADABLE} and warned == []


def test_a_gstin_the_client_does_not_hold_is_refused_and_a_figure_that_is_not_whole_paise_is_too(books):
    with pytest.raises(HTTPException) as e:
        router.record_opening(_body(gstin="29BBBBB1111B1ZN"), CALLER)
    assert e.value.status_code == 422 and not books.rows("gst_portal_statement_openings")
    from pydantic import ValidationError
    for bad in ({"igst_paise": 1.5}, {"igst_paise": "100"}, {"statement": "credit_ledger"}, {"igst_paise": 10**15}):
        with pytest.raises(ValidationError):
            _body(**bad)
