"""GSTR-9C Table 17, "Late fee payable and paid" (POST-A-600).

Notification 13/2025-Central Tax inserted Table 17 after Part V of FORM GSTR-9C: rows A Integrated Tax, B Central Tax and C State
Tax/UT Tax, each Payable and Paid, with the instruction "Late fee will be payable as per section 47(2)". The text is stored at
docs/compliance/sources/gst-notifications/13-2025-central-tax.txt and this file reads it, so the table cannot drift from the form.

What is held here:
  * the payable column is the annual-return fee from `late_filing.late_fee` (CGST Act s.47(2)), half to each Act, never a second
    rate table;
  * row A is never worked out and the reason is named, because whether a fee is charged for integrated tax is not read here;
  * a GSTR-9 not furnished, or a year whose fee is not held, leaves the payable column empty with the reason, never a nil;
  * a turnover band is used only where both years' recorded turnover agree on it;
  * the CA's payments, the 9C's due flag and its furnishing date pass through, and the date may not be a day that has not come.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.gst import gstr9c as g9c
from domain.gst import late_filing

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
NOTIFICATION = REPO / "docs/compliance/sources/gst-notifications/13-2025-central-tax.txt"


def _fee(**kw):
    base = dict(return_type="gstr9", financial_year="2024-25", due_date=date(2025, 12, 31), filed_on=date(2026, 1, 10), gstr9c_required=False,
                aggregate_turnover_paise=4 * 10**9, state_turnover_paise=4 * 10**9)
    base.update(kw)
    return late_filing.late_fee(**base)


def test_the_form_the_table_follows_is_the_stored_notification():
    text = NOTIFICATION.read_text(encoding="utf-8")
    assert "Late fee payable and paid" in text
    assert "Late fee will be payable as per section 47(2)" in text
    for head in ("ntegrated Tax", "Central Tax", "State Tax/UT Tax"):    # the source's own OCR reads "1ntegrated"
        assert head in text


def test_the_payable_fee_is_half_under_each_act_and_row_a_is_left_for_the_ca():
    fee = _fee()
    assert fee.days == 10 and fee.fee_paise == 50_000           # ₹50 a day combined up to ₹5 crore, under the State's limit
    t = g9c.table17(fee=fee, paid_igst_paise=None, paid_cgst_paise=20_000, paid_sgst_paise=None)
    a, b, c = t.rows
    assert (a.code, b.code, c.code) == ("A", "B", "C")
    assert a.payable_paise is None and g9c.GAP_TABLE17_IGST_NOT_WORKED_OUT in t.gaps
    assert b.payable_paise == 25_000 and c.payable_paise == 25_000
    assert b.payable_paise + c.payable_paise == fee.fee_paise
    assert (a.paid_paise, b.paid_paise, c.paid_paise) == (None, 20_000, None)
    assert t.days_late == 10


def test_a_fee_that_waits_for_a_turnover_shows_no_figure_and_asks_for_it():
    for missing in ("aggregate_turnover_paise", "state_turnover_paise"):
        fee = _fee(**{missing: None})
        t = g9c.table17(fee=fee, paid_igst_paise=None, paid_cgst_paise=None, paid_sgst_paise=None)
        assert all(r.payable_paise is None for r in t.rows) and t.days_late == 10 and fee["reason"] in t.gaps


def test_an_odd_combined_fee_still_adds_up():
    fee = late_filing.LateFee(return_type="gstr9", financial_year="2024-25", days=3, is_nil_return=False,
                              fee_paise=1_001, capped=True, source="x")
    t = g9c.table17(fee=fee, paid_igst_paise=None, paid_cgst_paise=None, paid_sgst_paise=None)
    assert t.rows[1].payable_paise + t.rows[2].payable_paise == 1_001


def test_a_9c_furnished_after_the_gstr9_carries_the_fee_to_its_own_day():
    fee = _fee(gstr9c_required=True, gstr9c_filed_on=date(2026, 1, 20))
    t = g9c.table17(fee=fee, paid_igst_paise=None, paid_cgst_paise=None, paid_sgst_paise=None)
    assert t.days_late == 20 and t.rows[1].payable_paise == 50_000
    assert any("Circular 246/03/2025-GST" in n for n in t.notes)


def test_a_gstr9_not_furnished_leaves_the_payable_column_empty_with_its_reason():
    t = g9c.table17(fee=None, paid_igst_paise=None, paid_cgst_paise=500, paid_sgst_paise=500)
    assert all(r.payable_paise is None for r in t.rows)
    assert g9c.GAP_TABLE17_GSTR9_NOT_FURNISHED in t.gaps
    assert t.rows[1].paid_paise == 500, "a payment the CA recorded is still shown"


def test_a_year_whose_fee_is_not_held_says_so_and_shows_no_figure():
    fee = _fee(financial_year="2021-22", due_date=date(2022, 12, 31), filed_on=date(2023, 2, 1))
    assert isinstance(fee, dict) and fee["refused"]
    t = g9c.table17(fee=fee, paid_igst_paise=None, paid_cgst_paise=None, paid_sgst_paise=None)
    assert all(r.payable_paise is None for r in t.rows)
    assert fee["reason"] in t.gaps


def test_a_return_furnished_on_time_owes_a_genuine_nil():
    fee = _fee(filed_on=date(2025, 12, 31))
    t = g9c.table17(fee=fee, paid_igst_paise=None, paid_cgst_paise=None, paid_sgst_paise=None)
    assert (t.rows[1].payable_paise, t.rows[2].payable_paise) == (0, 0)
    assert t.rows[0].payable_paise is None


@pytest.mark.parametrize("this_fy,preceding,expected", [
    (None, None, None),                          # nothing recorded: the fee's own sentence asks for it
    (6 * 10**9, 8 * 10**9, 6 * 10**9),
    (4 * 10**9, 6 * 10**9, 4 * 10**9),           # the preceding year is in a higher band and does not enter it
    (6 * 10**9, 4 * 10**9, 6 * 10**9),           # a client that grew past ₹5 crore: this used to take the lowest band
    (6 * 10**9, None, 6 * 10**9),                # the preceding year not recorded: this used to be withheld
    (None, 3 * 10**9, None),                     # the return's own year not recorded: the preceding one is no stand-in
])
def test_the_band_is_set_by_the_turnover_of_the_returns_own_year(this_fy, preceding, expected):
    """Notification 7/2023-Central Tax bands the fee by aggregate turnover "in the relevant financial year", and the only
    financial year it speaks of is the one the return is for (POST-A-732, read 24-12-2026). Until then a band was used only
    where this year and the preceding one fell in the same one."""
    import pathlib
    text = " ".join((pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"
                     / "07-2023-central-tax.txt").read_text(encoding="utf-8").split())
    assert "in respect of the return to be furnished under section 44 of the said Act for the financial year 2022-23 onwards" in text
    # The table's two columns share each line of the stored copy, so the class of person is read across them.
    assert "Registered persons having an aggregate turnover Twenty-five rupees per day" in text
    assert "of up to five crore rupees in the relevant financial maximum of an amount" in text
    got, note = g9c.annual_fee_turnover(this_fy, preceding)
    assert got == expected and note is None


def test_the_service_reads_the_registrations_own_gstr9_and_the_years_turnover(monkeypatch):
    from services import client_gst_turnover_service as turnover
    from services import gstr9c_service as svc

    seen: dict = {}

    def furnished(db, firm_id, client_id, gstin, fy):
        seen["gstin"], seen["fy"] = gstin, fy
        return date(2026, 1, 10)

    monkeypatch.setattr(svc, "gstr9_furnished_on", furnished)
    monkeypatch.setattr(turnover, "turnover_for_fy",
                        lambda db, f, c, fy: {"2024-25": 6 * 10**9, "2023-24": 7 * 10**9}.get(fy))
    t, filed = svc.table17_for(None, "f", "c", "27AABCU9603R1ZM", "2024-25",
                               {"gstr9c_required": False, "turnover_in_state_paise": 6 * 10**9, "late_fee_paid_cgst_paise": 1000})
    assert seen == {"gstin": "27AABCU9603R1ZM", "fy": "2024-25"} and filed == date(2026, 1, 10)
    # ₹6 cr in the return's own year is the second band: ₹100 a day combined for 10 days.
    assert t.rows[1].payable_paise == 50_000 and t.rows[2].payable_paise == 50_000
    assert t.rows[1].paid_paise == 1000


def test_the_service_without_a_furnished_gstr9_shows_no_payable(monkeypatch):
    from services import gstr9c_service as svc
    monkeypatch.setattr(svc, "gstr9_furnished_on", lambda *a: None)
    t, filed = svc.table17_for(None, "f", "c", "27AABCU9603R1ZM", "2024-25", None)
    assert filed is None and all(r.payable_paise is None for r in t.rows)


def test_the_request_refuses_a_future_furnishing_day_and_a_negative_fee():
    from pydantic import ValidationError

    from routers.gstr9c import ReconciliationIn

    ok = ReconciliationIn(client_id="c", financial_year="2024-25", gstr9c_required=True,
                          gstr9c_furnished_on="2026-01-20", late_fee_paid_sgst_paise=0)
    assert ok.gstr9c_furnished_on == "2026-01-20" and ok.late_fee_paid_sgst_paise == 0
    assert ReconciliationIn(client_id="c", financial_year="2024-25", gstr9c_furnished_on="").gstr9c_furnished_on is None
    with pytest.raises(ValidationError):
        ReconciliationIn(client_id="c", financial_year="2024-25", gstr9c_furnished_on="2999-01-01")
    with pytest.raises(ValidationError):
        ReconciliationIn(client_id="c", financial_year="2024-25", late_fee_paid_igst_paise=-1)
