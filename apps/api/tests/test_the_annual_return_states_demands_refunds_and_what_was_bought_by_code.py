"""POST-B-098: FORM GSTR-9 Tables 15, 16 and 18.

The form's instructions are in `docs/compliance/sources/gst-notifications/` (74/2018, 14/2022, 13/2025 and 05/2026-Central Tax). What a year's bills come to by code is
added up in the database and proved in `test_970_..._pg.py`; what is held here is the rule: which codes the form lists, what is said of what it leaves out, and that a
figure nobody stated is never nil.
"""
from __future__ import annotations

import pathlib
from datetime import date
from decimal import Decimal

import pytest

from domain.gst import gstr9_builder as g9
from domain.gst import gstr9_inward as rule
from services import gstr9_inward_service, gstr9_service
from tests.e2e_harness import FakeDB

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


def _group(hsn, value, *, unit="NOS", rate=1800, qty=1, igst=0):
    return rule.InwardGroup(hsn=hsn, unit=unit, gst_rate_bps=rate, quantity=Decimal(qty), taxable_paise=value, igst_paise=igst)


def _table_18(groups, *, fy="2025-26", digits=4):
    gaps, notes = [], []
    return rule.table_18(groups, financial_year=fy, digits=digits, gaps=gaps, notes=notes), gaps, notes


# ── the form's words ──────────────────────────────────────────────────────────

def test_the_instructions_this_rests_on_are_in_the_stored_text():
    text = " ".join((SOURCES / "gst-notifications" / "74-2018-central-tax.txt").read_text(encoding="utf-8").split())
    assert "supplies which in value independently account for 10 % or more of the total value of inward supplies" in text
    assert "Quantity is to be reported net of returns" in text and "not returned to the principal supplier within one eighty days of such supply" in text
    assert "terms of sub-section (3) and sub-section (4) of Section 143 of the CGST Act" in text


def test_the_years_the_tables_may_be_left_out_are_in_the_stored_texts():
    """Each notification carries the list of years one further, so the first and the last are what the claim rests on."""
    def words(name):
        return " ".join((SOURCES / "gst-notifications" / name).read_text(encoding="utf-8").split())
    assert "in paragraph 8, in the Table, in second column, for the letters, figures and word “FY 2017-18 and 2018-19” wherever they occur" in words("79-2020-central-tax.txt")
    assert "For FY 2021-22, the registered person shall have an option to not fill Table 18." in words("14-2022-central-tax.txt")
    last = words("05-2026-central-tax.txt")
    assert "in paragraph 8, in second column, against table numbers “15A, 15B, 15C and 15D”, “15E, 15F and 15G”, 16A, 16B, 16C and “17 & 18”" in last and "2025-26 onwards" in last


# ── Table 18 ──────────────────────────────────────────────────────────────────

def test_a_code_is_listed_only_where_its_own_value_is_a_tenth_of_the_whole():
    rows, gaps, notes = _table_18([_group("8482", 90_00), _group("7318", 10_00), _group("3926", 9_99, unit="KGS"), _group(None, 1)])
    assert [r["hsn_sc"] for r in rows] == ["8482"], "10.00 of 110.00 is under a tenth"
    rows, _g, _n = _table_18([_group("8482", 90_00), _group("7318", 10_00)])
    assert [r["hsn_sc"] for r in rows] == ["7318", "8482"], "exactly a tenth is listed"
    assert any("10% or more" in n for n in notes) and any("may be left out" in n for n in notes)


def test_a_code_has_a_row_for_each_unit_and_rate_and_its_share_is_of_all_of_them():
    rows, _gaps, _notes = _table_18([_group("8482", 60_00, qty=3), _group("8482", 40_00, unit="KGS", rate=500, qty=7), _group("8482", 5_00, qty=1)])
    assert [(r["uqc"], r["rate"], r["qty"], r["txval_paise"]) for r in rows] == [("KGS", 5.0, 7.0, 40_00), ("NOS", 18.0, 4.0, 65_00)]


def test_a_service_code_carries_no_unit_and_no_quantity():
    rows, gaps, _n = _table_18([_group("998314", 60_00, unit="OTH", qty=12), _group("998314", 40_00, unit=None, qty=3)], digits=6)
    assert [(r["uqc"], r["qty"], r["txval_paise"]) for r in rows] == [(None, 0.0, 100_00)] and gaps == []


def test_what_could_hide_a_code_or_send_it_back_is_a_gap():
    _rows, gaps, _n = _table_18([_group("84", 60_00, unit="BOXX"), _group(None, 40_00)])
    said = " ".join(gaps)
    assert "₹40.00 of the year's inward supplies carry no HSN or SAC code" in said and "4-digit codes, and these are shorter: 84" in said and "without one: 84" in said


def test_an_imports_rate_is_said_to_be_missing_and_never_worked_back():
    rows, _gaps, notes = _table_18([_group("84821011", 100_00, rate=None, igst=18_00)])
    assert rows[0]["rate"] is None and any("Type it on the portal" in n for n in notes)


def test_before_2021_22_the_table_is_not_called_optional():
    assert not any("may be left out" in n for n in _table_18([_group("8482", 1_00)], fy="2020-21")[2])


def test_a_year_with_nothing_bought_lists_nothing():
    assert _table_18([]) [0] == []


# ── Table 15 ──────────────────────────────────────────────────────────────────

def test_a_figure_nobody_stated_is_left_out_and_never_nil():
    gaps: list[str] = []
    rows = rule.table_15({"refund_claimed": {"igst_paise": 5}}, gaps)
    assert [r["code"] for r in rows] == ["15A", "15B", "15C", "15D", "15E", "15F", "15G"]
    assert "note" not in rows[0] and rows[0]["igst_paise"] == 5 and all(r["note"] == rule.MAY_BE_LEFT_OUT for r in rows[1:]) and gaps == []
    assert "interest_paise" in rows[4] and "interest_paise" not in rows[0]


@pytest.mark.parametrize("stated, words", [
    ({"demand_confirmed": {"cgst_paise": 100, "penalty_paise": 10}, "demand_paid": {"cgst_paise": 60}, "demand_pending": {"cgst_paise": 50}}, "together they are more"),
    ({"demand_confirmed": {"penalty_paise": 10}, "demand_paid": {"penalty_paise": 11}}, "together they are more"),
    ({"refund_sanctioned": {"igst_paise": 1}}, "no refund claimed")])
def test_figures_that_cannot_stand_together_are_questioned(stated, words):
    gaps: list[str] = []
    rule.table_15(stated, gaps)
    assert len(gaps) == 1 and words in gaps[0]


def test_a_demands_interest_and_penalty_survive_the_saved_draft():
    figures = {"demand_confirmed": {"igst_paise": 1, "cgst_paise": 2, "sgst_paise": 3, "cess_paise": 0, "interest_paise": 4, "penalty_paise": 5, "late_fee_paise": 6},
               "refund_claimed": {"igst_paise": 7, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0}, "itc_inputs": {"igst_paise": 1, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0}}
    db = FakeDB()
    db.seed("gstr1_returns", {"firm_id": "F", "client_id": "C", "financial_year": "2025-26", "return_type": "gstr9", "gstin": "G", "summary_json": {"ca_figures": figures}})
    kept = gstr9_service.saved_figures(db, "F", "C", "2025-26", "G")
    assert kept == figures
    inputs = gstr9_service.inputs_from(kept)
    assert inputs.demands_and_refunds["demand_confirmed"]["penalty_paise"] == 5 and set(inputs.demands_and_refunds) == {"demand_confirmed", "refund_claimed"}


# ── Table 16 ──────────────────────────────────────────────────────────────────

FY = (date(2025, 4, 1), date(2026, 3, 31))


def _challan(**kw):
    return {"id": "c1", "document_no": "DC-1", "document_date": "2025-06-01", "reason": "sale_on_approval", "status": "issued", "received_back_on": None,
            "sales_invoice_id": None, "taxable_paise": 100_00, "igst_paise": 18_00, **kw}


@pytest.mark.parametrize("change, counted", [
    ({}, True), ({"received_back_on": "2025-11-28", "status": "received_back"}, False), ({"received_back_on": "2025-11-29", "status": "received_back"}, True),
    ({"sales_invoice_id": "i-in-time"}, False), ({"sales_invoice_id": "i-late"}, True), ({"status": "draft"}, False), ({"status": "cancelled"}, False),
    ({"reason": "job_work"}, False), ({"document_date": "2025-10-03"}, False), ({"document_date": "2024-10-02"}, False), ({"document_date": "2024-10-03"}, True)])
def test_goods_on_approval_count_in_the_year_their_180th_day_falls(change, counted):
    invoices = {"i-in-time": date(2025, 11, 28), "i-late": date(2025, 11, 29)}
    got = rule.on_approval_past_180_days([_challan(**change)], invoices, *FY, date(2026, 12, 28))
    assert bool(got) is counted, change


def test_goods_whose_180_days_are_still_running_are_not_a_deemed_supply():
    assert rule.on_approval_past_180_days([_challan()], {}, *FY, date(2025, 11, 28)) == []


def test_the_three_rows_say_what_they_hold():
    rows = rule.table_16(composition_paise=50_00, deemed=[{"challan_no": "JW-1", "taxable_value_paise": 10_00, "igst_paise": 1_80}],
                         approval=rule.on_approval_past_180_days([_challan()], {}, *FY, date(2026, 12, 28)))
    assert [(r["code"], r["txval_paise"], r["igst_paise"]) for r in rows] == [("16A", 50_00, 0), ("16B", 10_00, 1_80), ("16C", 100_00, 18_00)]
    assert "JW-1" in rows[1]["note"] and "DC-1" in rows[2]["note"]


class _Embedded:
    """The one query of this service with a filter on an embedded table, which the in-memory double does not read: applied here, and kept so it can be looked at."""
    def __init__(self, rows): self.rows, self.asked = rows, []
    def table(self, _name): return self
    def select(self, _columns): return self

    def _keep(self, column, test):
        self.asked.append(column)
        outer, _, inner = column.partition(".")
        self.rows = [r for r in self.rows if test((r.get(outer) or {}).get(inner) if inner else r.get(outer))]
        return self

    def eq(self, column, value): return self._keep(column, lambda v: v == value)
    def in_(self, column, values): return self._keep(column, lambda v: v in values)
    def gte(self, column, value): return self._keep(column, lambda v: str(v) >= value)
    def lte(self, column, value): return self._keep(column, lambda v: str(v) <= value)


def test_the_books_give_what_was_bought_from_composition_suppliers(monkeypatch):
    bill = {"id": "b1", "firm_id": "F", "client_id": "C", "status": "received", "bill_date": "2025-06-01", "registration_gstin": None, "is_opening": False}
    line = {"id": "l", "bill_id": "b1", "taxable_amount_paise": 100_00, "untaxed_kind": "composition", "purchase_bills": bill}
    lines = [line, {**line, "untaxed_kind": "exempt"}, *({**line, "bill_id": f"b{n}", "purchase_bills": {**bill, **over}} for n, over in enumerate(
        ({"status": "draft"}, {"bill_date": "2026-04-01"}, {"is_opening": True}, {"firm_id": "G"}, {"client_id": "D"}), start=2))]
    asked = _Embedded(lines)
    monkeypatch.setattr(gstr9_inward_service, "fetch_all", lambda query, **_k: query().rows)
    monkeypatch.setattr(gstr9_inward_service, "fetch_all_in", lambda _query, _column, ids, **_k: [{"id": "n1", "taxable_amount_paise": 30_00, "total_gst_paise": 0}] if ids == {"b1"} else 1 / 0)
    assert gstr9_inward_service._from_composition_suppliers(asked, "F", "C", "2025-04-01", "2026-03-31") == 70_00, "less what went back"
    assert {"purchase_bills.firm_id", "purchase_bills.client_id"} <= set(asked.asked)


# ── Table 17, beside it ───────────────────────────────────────────────────────

def test_table_17_keeps_a_codes_units_and_rates_apart():
    """Added together, tonnes and pieces of one code were a single quantity, and two rates a single row the portal cannot take."""
    def month(period, *rows):
        return g9.MonthlyReturn(period=period, gstr1_status="submitted", gstr3b_status="submitted", gstr1_payload={"hsn": {"hsn_b2b": list(rows)}})
    out = g9._table_17([month("042025", {"hsn_sc": "7214", "uqc": "TON", "rt": 18, "qty": 2, "txval": 100}, {"hsn_sc": "7214", "uqc": "PCS", "rt": 18, "qty": 5, "txval": 50}),
                        month("052025", {"hsn_sc": "7214", "uqc": "TON", "rt": 18, "qty": 1, "txval": 10}, {"hsn_sc": "7214", "uqc": "TON", "rt": 5, "qty": 1, "txval": 1})])
    assert [(r["uqc"], r["rate"], r["qty"], r["txval_paise"]) for r in out] == [("PCS", 18, 5.0, 50_00), ("TON", 5, 1.0, 1_00), ("TON", 18, 3.0, 110_00)]
