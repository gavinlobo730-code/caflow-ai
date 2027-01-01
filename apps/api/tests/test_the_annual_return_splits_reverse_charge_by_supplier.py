"""GSTR-9 rows 6C and 6D: reverse charge from unregistered and from registered suppliers (POST-B-103).

The filed GSTR-3B holds one figure for both, in Table 4(A)(3). The working kept with each month's return says how much of it was from
unregistered suppliers, read from the supplier's GSTIN or what the CA recorded (`rcm_documents.registration_of`), so the annual return adds
the months up. A month that does not say, or a supplier nobody recorded, is named, and the CA may state the parts of both rows instead.
"""
from __future__ import annotations

import pytest

from domain.gst import gstr3b_computer as G
from domain.gst import gstr9_builder as g9
from tests._an_empty_credit_ledger import compute_gstr3b

PERIODS = [f"{m:02d}2025" for m in range(4, 13)] + [f"{m:02d}2026" for m in range(1, 4)]
NONE = {"igst": 0, "cgst": 0, "sgst": 0, "cess": 0}


def _heads(cgst: int = 0, igst: int = 0) -> dict:
    return {"igst": igst, "cgst": cgst, "sgst": cgst, "cess": 0}


def _month(period: str, rupees: int, kept: dict | None) -> g9.MonthlyReturn:
    """A filed month whose Table 4(A)(3) is `rupees` of central and of State tax, and what its working kept of whose it was (paise)."""
    summary = {} if kept is None else {"reverse_charge_by_supplier": kept}
    return g9.MonthlyReturn(
        period=period, gstr1_status="submitted", gstr3b_status="submitted", gstr1_payload=None,
        gstr3b_row={"summary_json": summary, "payload_json": {"itc_elg": {"itc_avl": [
            {"ty": "ISRC", "iamt": 0, "camt": rupees, "samt": rupees, "csamt": 0}]}}})


def _year(*first: g9.MonthlyReturn) -> list:
    return [*first, *(_month(p, 0, {}) for p in PERIODS[len(first):])]


def _build(months, **inputs):
    return g9.build_gstr9(financial_year="2025-26", gstin="27AAPFU0939F1ZV", months=months, inputs=g9.AnnualInputs(**inputs))


def _row(out, code):
    return next((r for r in out.tables["6"] if r.code == code), None)


def _stated(cgst: int) -> dict:
    return {"igst_paise": 0, "cgst_paise": cgst, "sgst_paise": cgst, "cess_paise": 0}


def test_the_two_rows_are_the_months_added_up_and_make_the_filed_figure():
    out = _build(_year(_month("042025", 1000, {"unregistered": _heads(400_00), "registered": _heads(600_00)}),
                       _month("052025", 500, {"unregistered": _heads(500_00)})))
    c, d, whole = (_row(out, code) for code in ("6C", "6D", "6C+6D"))
    assert (c.camt, c.samt, d.camt, whole.camt) == (900_00, 900_00, 600_00, 1500_00)
    assert not c.note and not d.note
    assert not any("kept without that split" in g for g in out.gaps)
    # The parts by use are the CA's, asked for and named until stated.
    assert _row(out, "6C(1)").note and any("inputs, capital goods and input services apart" in g for g in out.gaps)


def test_the_paise_the_return_rounded_away_stay_inside_the_rows_total():
    """GSTR-3B is in whole rupees (s.170), so 6C is rounded as the return rounds and 6D is the rest: the two always make the filed row."""
    out = _build(_year(_month("042025", 1001, {"unregistered": _heads(333_50), "registered": _heads(667_40)})))
    assert (_row(out, "6C").camt, _row(out, "6D").camt) == (334_00, 667_00)


@pytest.mark.parametrize("kept, why", [
    (None, "a return kept before it said"),
    ({"unregistered": _heads(400_00), "registered": _heads(500_00), "unrecorded": _heads(100_00)}, "a supplier nobody recorded"),
    ({"unregistered": _heads(400_00), "registered": _heads(500_00)}, "parts that are not the row's figure"),
])
def test_a_month_that_cannot_say_leaves_both_rows_without_a_figure_and_is_named(kept, why):
    out = _build(_year(_month("042025", 1000, kept), _month("052025", 500, {"registered": _heads(500_00)})))
    for code in ("6C", "6D"):
        assert _row(out, code).note and _row(out, code).camt == 0, why
    said = next(g for g in out.gaps if "kept without that split" in g)
    assert "042025" in said and "052025" not in said


def test_the_parts_the_ca_states_give_both_rows_where_the_months_cannot():
    parts = dict(rcm_unregistered_inputs=_stated(100_00), rcm_unregistered_capital_goods=_stated(0), rcm_unregistered_input_services=_stated(300_00),
                 rcm_registered_inputs=_stated(600_00), rcm_registered_capital_goods=_stated(0), rcm_registered_input_services=_stated(0))
    out = _build(_year(_month("042025", 1000, None)), **parts)
    assert (_row(out, "6C").camt, _row(out, "6D").camt, _row(out, "6C(3)").camt) == (400_00, 600_00, 300_00)
    assert not any("do not add up" in g for g in out.gaps)
    short = _build(_year(_month("042025", 1000, None)), **{**parts, "rcm_registered_inputs": _stated(500_00)})
    assert any("6C and 6D do not add up" in g for g in short.gaps)


def test_parts_that_do_not_make_a_row_the_returns_give_are_named():
    out = _build(_year(_month("042025", 1000, {"unregistered": _heads(1000_00)})),
                 rcm_unregistered_inputs=_stated(900_00), rcm_unregistered_capital_goods=_stated(0), rcm_unregistered_input_services=_stated(0))
    assert _row(out, "6C").camt == 1000_00, "the return's own figure stands"
    assert any("three parts of Table 6C do not add up" in g for g in out.gaps)


def test_a_year_with_no_reverse_charge_is_asked_nothing_about_it():
    out = _build(_year(_month("042025", 0, None)))
    assert _row(out, "6C") is None and not any("6C and 6D" in g for g in out.gaps)


def _bill(**over) -> G.PurchaseTransaction:
    return G.PurchaseTransaction(**{**dict(taxable_amount_paise=1000_00, cgst_paise=90_00, sgst_paise=90_00, igst_paise=0, cess_paise=0,
                                           is_reverse_charge=True), **over})


def test_the_months_split_is_every_reverse_charge_bill_and_leaves_out_an_import_of_services():
    result = compute_gstr3b(sales=[], purchases=[
        _bill(supplier_registration="unregistered"), _bill(supplier_registration="registered"), _bill(),
        _bill(supplier_registration="unregistered", cgst_paise=-40_00, sgst_paise=-40_00),       # a purchase return against the first
        _bill(supplier_registration="unregistered", is_import_of_services=True, cgst_paise=0, sgst_paise=0, igst_paise=180_00),
        _bill(is_reverse_charge=False, supplier_registration="registered")], gstr2a_records=[])
    assert result.rcm_by_supplier == {"unregistered": _heads(50_00), "registered": _heads(90_00), "unrecorded": _heads(90_00)}
    isrc = next(r for r in result.itc_avl_rows() if r[0] == "ISRC")
    assert sum(v["cgst"] for v in result.rcm_by_supplier.values()) == isrc[2], "the split is of Table 4(A)(3) and of nothing else"


def test_the_books_say_who_each_supplier_is_and_the_return_keeps_it():
    from services import gst_return_service as grs
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    for vendor in (
        {"id": "V1", "firm_id": "F", "client_id": "C", "name": "Unregistered lawyer", "gstin": None, "gst_registration_status": "unregistered"},
        {"id": "V2", "firm_id": "F", "client_id": "C", "name": "Transporter", "gstin": "27AAPFU0939F1ZV"},
        {"id": "V3", "firm_id": "F", "client_id": "C", "name": "Nobody said", "gstin": None},
        {"id": "V5", "firm_id": "F", "client_id": "ANOTHER", "name": "Another client's", "gstin": "27AAPFU0939F1ZV"},
        {"id": "V4", "firm_id": "OTHER", "client_id": "C", "name": "Another firm's", "gstin": "27AAPFU0939F1ZV"}):
        db.seed("vendors", vendor)
    rows = [{"id": f"B{v}", "vendor_id": v, "bill_date": "2026-06-10", "is_reverse_charge": True} for v in ("V1", "V2", "V3", "V4", "V5")]
    rows.append({"id": "B9", "vendor_id": "V9", "bill_date": "2026-06-10", "is_reverse_charge": False})
    assert grs._reverse_charge_registrations(db, "F", "C", rows) == {"BV1": "unregistered", "BV2": "registered", "BV3": "unrecorded"}
    working = grs.gstr3b_from_books(FakeDB(), "F", "C", "062026", "27AAPFU0939F1ZV")["working"]
    assert working["reverse_charge_by_supplier"] == {}, "kept with the return, empty where nothing was reverse charged"


def test_table_19_is_the_fee_for_the_day_and_stops_at_the_day_it_was_furnished(monkeypatch):
    """POST-B-110: the same section 47(2) working as GSTR-9C's Table 17, on the GSTR-9's own day and never on the 9C's."""
    from datetime import date
    from services import gstr9_service as svc
    asked = {}

    def fee(db, firm_id, client_id, gstin, fy, on, **kw):
        asked.update(on=on, **kw)
        return {"reason": "not asked here"}, ["A note."]
    monkeypatch.setattr(svc, "ist_today", lambda: date(2027, 1, 10))
    monkeypatch.setattr(svc.gstr9c_service, "annual_fee", fee)
    monkeypatch.setattr(svc.gstr9c_service, "get_reconciliation", lambda *a: {"turnover_in_state_paise": 5, "gstr9c_required": True})
    monkeypatch.setattr(svc.gstr9c_service, "gstr9_furnished_on", lambda *a: None)
    day = svc._fee_on_the_day(None, "F", "C", "27AAPFU0939F1ZV", "2025-26")
    assert (day.on, day.furnished, day.said) == (date(2027, 1, 10), False, ("A note.",))
    assert asked == {"on": date(2027, 1, 10), "turnover_in_state_paise": 5, "gstr9c_required": False}
    monkeypatch.setattr(svc.gstr9c_service, "gstr9_furnished_on", lambda *a: date(2027, 1, 4))
    assert svc._fee_on_the_day(None, "F", "C", "27AAPFU0939F1ZV", "2025-26").on == date(2027, 1, 4)
