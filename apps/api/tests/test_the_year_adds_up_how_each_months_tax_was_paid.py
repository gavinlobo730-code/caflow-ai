"""POST-A-630: a kept GSTR-3B carries its payment table by head, and the annual return's Table 9 is those tables added up.

FORM GSTR-9's Table 9 (Notification 13/2025-Central Tax) has, for each of integrated, central, State/UT tax and cess, what was payable, what was
paid in cash and what was paid through the credit of each head. The set-off worked all of that out every month and kept four totals.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from domain.gst import gstr9_builder as g9
from domain.gst.credit_ledger import CreditBalance
from domain.gst.gstr3b_computer import GSTR3BResult, _set_off
from tests.test_the_annual_return_consolidates_the_years_own_returns import PERIODS, _build, _g1, _g3b

K = 1000_00
HEADS = ("igst", "cgst", "sgst", "cess")


def _result(out=(0, 0, 0), credit=(0, 0, 0), opening=(0, 0, 0)):
    r = GSTR3BResult(outward_taxable_igst=out[0], outward_taxable_cgst=out[1], outward_taxable_sgst=out[2])
    _set_off(r, CreditBalance(igst_paise=credit[0] + opening[0], cgst_paise=credit[1] + opening[1], sgst_paise=credit[2] + opening[2], cess_paise=0))
    return r


@pytest.mark.parametrize("out,credit", [
    ((5 * K, 5 * K, 5 * K), (20 * K, 0, 0)),            # IGST credit pays all three
    ((9 * K, 2 * K, 2 * K), (1 * K, 4 * K, 4 * K)),     # CGST and SGST credit cross to IGST after their own head
    ((0, 7 * K, 3 * K), (6 * K, 1 * K, 9 * K)),         # an uneven split of the IGST credit
    ((3 * K, 3 * K, 3 * K), (0, 0, 0)),                 # all cash
])
def test_what_each_credit_paid_and_the_cash_add_up_to_what_was_payable(out, credit):
    r = _result(out, credit)
    a = r.credit_applied
    for head, payable, cash in (("igst", out[0], r.net_igst), ("cgst", out[1], r.net_cgst), ("sgst", out[2], r.net_sgst)):
        assert sum(a[c][head] for c in HEADS) + cash == payable, head
    # s.49(5)(e) and (f): central tax credit never pays State tax, nor the reverse.
    assert a["cgst"]["sgst"] == 0 and a["sgst"]["cgst"] == 0
    # And no credit pays more than it holds.
    assert all(sum(a[c].values()) + left == held for c, held, left in (
        ("igst", credit[0], r.closing_igst), ("cgst", credit[1], r.closing_cgst), ("sgst", credit[2], r.closing_sgst)))


def _kept(payable, through, cash):
    return {"payment_by_head": {"payable": dict(zip(HEADS, payable, strict=True)), "cash": dict(zip(HEADS, cash, strict=True)),
                                "through_credit": {c: dict(zip(HEADS, v, strict=True)) for c, v in through.items()}}}


APRIL = _kept((10 * K, 4 * K, 4 * K, 0), {"igst": (6 * K, 1 * K, 0, 0), "cgst": (2 * K, 3 * K, 0, 0), "sgst": (0, 0, 4 * K, 0)}, (2 * K, 0, 0, 0))
MAY = _kept((0, 5 * K, 5 * K, 1 * K), {"cgst": (0, 5 * K, 0, 0)}, (0, 0, 5 * K, 1 * K))


def _months(*summaries):
    return [g9.MonthlyReturn(period=p, gstr1_status="submitted", gstr3b_status="submitted", gstr1_payload=_g1(),
                             gstr3b_row={**_g3b(), "summary_json": s} if s is not None else None)
            for p, s in zip(PERIODS, summaries, strict=False)]


def _row(out, code):
    return next((r for r in out.tables["9"] if r.code == code), None)


def _heads(row):
    return (row.iamt, row.camt, row.samt, row.csamt)


def test_the_years_table_9_is_each_months_payment_table_added_up():
    out = _build(financial_year="2025-26", months=_months(APRIL, MAY))
    assert _heads(_row(out, "9 (2)")) == (10 * K, 9 * K, 9 * K, 1 * K)
    assert _heads(_row(out, "9 (3)")) == (2 * K, 0, 5 * K, 1 * K)
    assert _heads(_row(out, "9 (4)")) == (2 * K, 8 * K, 0, 0)               # central tax credit, integrated tax included
    assert _heads(_row(out, "9 (5)")) == (0, 0, 4 * K, 0)
    assert _heads(_row(out, "9 (6)")) == (6 * K, 1 * K, 0, 0)
    assert _heads(_row(out, "9 (8)")) == (10 * K, 9 * K, 9 * K, 1 * K)
    assert _heads(_row(out, "9 (9)")) == (0, 0, 0, 0)
    assert not any("payment table by head" in g for g in out.gaps)
    assert "As each GSTR-3B was prepared here" in _row(out, "9 (2)").note


def test_one_month_kept_without_it_names_the_month_and_shows_no_split():
    out = _build(financial_year="2025-26", months=_months(APRIL, {}))
    assert _row(out, "9 (2)") is None
    gap = next(g for g in out.gaps if "payment table by head" in g)
    assert f"The GSTR-3B kept for {PERIODS[1]} does not carry" in gap
    assert _row(out, "9a") is not None                                     # the totals GSTR-9C reads stay


def test_a_month_with_no_return_kept_at_all_is_not_called_one_kept_without_it():
    out = _build(financial_year="2025-26", months=_months(APRIL, None))
    assert _heads(_row(out, "9 (2)")) == (10 * K, 4 * K, 4 * K, 0) and not any("payment table by head" in g for g in out.gaps)


def test_the_build_from_the_books_keeps_the_table_with_the_return(monkeypatch):
    import services.gst_return_service as grs
    from tests._an_empty_credit_ledger import record_an_empty_ledger
    from tests.e2e_harness import FakeDB

    db = FakeDB()
    record_an_empty_ledger(db, firm_id="F", client_id="C", gstin="27AAPFU0939F1ZV", window_start="2026-06-01")
    working = grs.gstr3b_from_books(db, "F", "C", "062026", "27AAPFU0939F1ZV")["working"]
    table = working["payment_by_head"]
    assert set(table) == {"payable", "through_credit", "cash"} and set(table["payable"]) == set(HEADS)
    assert set(table["through_credit"]) == set(HEADS)


def test_the_annual_read_asks_for_the_column_it_is_kept_in():
    import services.gstr9_service as svc

    seen = {}

    class Q(SimpleNamespace):
        def __getattr__(self, name):
            return lambda *a, **k: self

    class DB:
        def table(self, name):
            q = Q()
            q.select = lambda cols, *a, **k: (seen.setdefault(name, cols), q)[1]
            q.execute = lambda: SimpleNamespace(data=[])
            return q

    svc._gstr3b_rows(DB(), "F", "C", "G")
    assert "summary_json" in seen["gstr3b_returns"]
