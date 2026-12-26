"""POST-A-853 and POST-A-897: which row of the annual return each thing a GSTR-1 declared belongs on, and Tables 10 to 14.

Read on 26-12-2026 from the form and its instructions as stored: 74/2018 (the rows of Part II and Part V), 79/2020 (paragraph 2A: this year's values only),
12/2024 (rows 4G1 and 5C1) and 13/2025-Central Tax (Part V from FY 2024-25). The rows were read against GSTN's own offline utility, whose export
writes a value and no tax for every row of Table 5.

What was wrong until then: an amendment made during the year was on no row and was not mentioned; a supply on which the customer pays the tax was in 4B; a
note on a supply to a consumer was in 4I or 4J; a note on an export without payment was in 4I; an earlier year's invoice declared late was in this
year's figures; and a quarterly filer's year could never be complete.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.gst import gstr9_builder as g9
from domain.gst import gstr9_outward as go
from services.gst_return_service import gstr9_fy_periods

FY = "2024-25"
MONTHS = gstr9_fy_periods(FY)


def _rows(txval, igst=0.0, cgst=0.0, sgst=0.0, flat=False):
    det = {"txval": txval, "rt": 18, "iamt": igst, "camt": cgst, "samt": sgst, "csamt": 0}
    return [det] if flat else [{"num": 1, "itm_det": det}]


def _inv(number, dated, txval, *, kind="R", rcm="N", **more):
    return {"inum": number, "idt": dated, "inv_typ": kind, "rchrg": rcm, "itms": _rows(txval, igst=round(txval * 0.18, 2)), **more}


def _note(direction, number, dated, txval, *, kind="R", rcm="N", igst=None, **more):
    return {"ntty": direction, "nt_num": number, "nt_dt": dated, "inv_typ": kind, "rchrg": rcm,
            "itms": _rows(txval, igst=round(txval * 0.18, 2) if igst is None else igst), **more}


def _b2b(*invoices, section="b2b"):
    return {section: [{"ctin": "27AAPFU0939F1ZV", "inv": list(invoices)}]}


def _classify(this_year, next_year=None, links=None):
    return go.classify(FY, [(p, this_year.get(p)) for p in MONTHS], [(p, (next_year or {}).get(p)) for p in go.part_v_periods(FY)], links)


def _txval(out, row):
    return out.rows.get(row, go.blank())["txval"]


# ── Tables 4 and 5: the form's own rows ─────────────────────────────────────

def test_a_supply_on_which_the_customer_pays_the_tax_is_5C_and_not_4B():
    out = _classify({"042024": _b2b(_inv("A-1", "05-04-2024", 1000), _inv("A-2", "06-04-2024", 400, rcm="Y"))})
    assert (_txval(out, "4B"), _txval(out, "5C")) == (1000_00, 400_00)
    assert out.rows["5C"]["iamt"] == 0, "Table 5 is supplies the supplier pays no tax on; the utility writes a value and no tax"


@pytest.mark.parametrize("node, row, other", [
    ({"kind": "R"}, "4I", "4J"), ({"kind": "SEWP"}, "4I", "4J"), ({"kind": "DE"}, "4I", "4J"),
    ({"kind": "SEWOP", "igst": 0}, "5H", "5I"), ({"kind": "R", "rcm": "Y"}, "5H", "5I"),
])
def test_a_note_to_a_registered_customer_goes_with_the_supply_it_is_on(node, row, other):
    credit = _classify({"052024": {"cdnr": [{"ctin": "x", "nt": [_note("C", "CN-1", "09-05-2024", 50, **node)]}]}})
    debit = _classify({"052024": {"cdnr": [{"ctin": "x", "nt": [_note("D", "DN-1", "09-05-2024", 50, **node)]}]}})
    assert (_txval(credit, row), _txval(credit, other)) == (50_00, 0)
    assert (_txval(debit, row), _txval(debit, other)) == (0, 50_00)


def test_a_note_on_a_supply_to_a_consumer_is_inside_4A():
    """"declared as net of credit notes or debit notes issued in this regard" (4A). It was in 4I, and 4A was too high by it."""
    out = _classify({"052024": {"b2cl": [{"pos": "07", "inv": [_inv("B-1", "02-05-2024", 300000)]}],
                                "cdnur": [_note("C", "CN-7", "20-05-2024", 1000, typ="B2CL"), _note("C", "CN-8", "20-05-2024", 70, typ="EXPWOP", igst=0),
                                          _note("D", "DN-9", "20-05-2024", 30, typ="EXPWP")]}})
    assert _txval(out, "4A") == 299000_00 and out.rows["4A"]["iamt"] == 299000_00 * 18 // 100
    assert (_txval(out, "4I"), _txval(out, "4J"), _txval(out, "5H")) == (0, 30_00, 70_00)


# ── Amendments inside the year ──────────────────────────────────────────────

def _amended(number, dated, txval, new_number=None, **kw):
    return {**_inv(new_number or number, dated, txval, **kw), "oinum": number, "oidt": dated}


def test_an_amendment_counts_by_what_it_changed_and_never_in_full():
    filed = {"042024": _b2b(_inv("A-1", "05-04-2024", 1000), _inv("A-2", "06-04-2024", 500)),
             "072024": _b2b(_amended("A-1", "05-04-2024", 1200), _amended("A-2", "06-04-2024", 350), section="b2ba")}
    out = _classify(filed)
    assert _txval(out, "4B") == 1500_00, "the entries as filed stay on their own row"
    assert (_txval(out, "4K"), _txval(out, "4L")) == (200_00, 150_00)
    assert (out.rows["4K"]["iamt"], out.rows["4L"]["iamt"]) == (36_00, 27_00)


def test_a_second_amendment_is_measured_from_the_first():
    filed = {"042024": _b2b(_inv("A-1", "05-04-2024", 1000)),
             "062024": _b2b(_amended("A-1", "05-04-2024", 1200, new_number="A-1R"), section="b2ba"),
             "082024": _b2b(_amended("A-1", "05-04-2024", 1500), section="b2ba"),
             "092024": _b2b(_amended("A-1R", "05-04-2024", 1400), section="b2ba")}
    out = _classify(filed)
    assert (_txval(out, "4K"), _txval(out, "4L")) == (200_00 + 300_00, 100_00)
    assert not out.unmatched


def test_an_entry_amended_onto_reverse_charge_leaves_one_table_for_the_other():
    filed = {"042024": _b2b(_inv("A-1", "05-04-2024", 1000)),
             "072024": _b2b(_amended("A-1", "05-04-2024", 1000, rcm="Y"), section="b2ba")}
    out = _classify(filed)
    assert (_txval(out, "4L"), out.rows["4L"]["iamt"], _txval(out, "5J")) == (1000_00, 180_00, 1000_00)


def test_a_credit_note_made_bigger_takes_more_off():
    filed = {"052024": {"cdnr": [{"ctin": "x", "nt": [_note("C", "CN-1", "09-05-2024", 50)]}]},
             "062024": {"cdnra": [{"ctin": "x", "nt": [{**_note("C", "CN-1", "09-05-2024", 80), "ont_num": "CN-1", "ont_dt": "09-05-2024"}]}]}}
    out = _classify(filed)
    assert (_txval(out, "4I"), _txval(out, "4L"), _txval(out, "4K")) == (50_00, 30_00, 0)


def test_an_amended_export_without_payment_is_5J_or_5K():
    filed = {"042024": {"exp": [{"exp_typ": "WOPAY", "inv": [{"inum": "E-1", "idt": "05-04-2024", "itms": _rows(900, flat=True)}]}]},
             "052024": {"expa": [{"exp_typ": "WOPAY", "inv": [{"inum": "E-1", "idt": "05-04-2024", "oinum": "E-1", "oidt": "05-04-2024",
                                                             "itms": _rows(700, flat=True)}]}]}}
    out = _classify(filed)
    assert (_txval(out, "5A"), _txval(out, "5K"), _txval(out, "5J"), _txval(out, "4L")) == (900_00, 200_00, 0, 0)


@pytest.mark.parametrize("entry", [
    {"omon": "042024", "pos": "27", "sply_ty": "INTRA", "typ": "OE", "itms": [
        {"txval": 80, "rt": 18, "camt": 7.2, "samt": 7.2, "csamt": 0}, {"txval": 0, "rt": 5, "camt": 0, "samt": 0, "csamt": 0}]},
    # As kept before 26-12-2026: one rate, no `itms`, and only that rate replaced.
    {"omon": "042024", "pos": "27", "rt": 18, "txval": 80, "camt": 7.2, "samt": 7.2, "csamt": 0},
])
def test_table_10s_correction_of_supplies_to_consumers_is_inside_4A(entry):
    five = {"pos": "27", "sply_ty": "INTRA", "rt": 5, "txval": 40, "camt": 1, "samt": 1, "csamt": 0}
    filed = {"042024": {"b2cs": [{"pos": "27", "sply_ty": "INTRA", "rt": 18, "txval": 100, "camt": 9, "samt": 9, "csamt": 0}, five]},
             "062024": {"b2csa": [entry]}}
    out = _classify(filed)
    # The whole place is restated by the first shape (its 5% row is now nil), and one rate of it by the second.
    assert _txval(out, "4A") == (80_00 if "itms" in entry else 120_00)


def test_an_amendment_of_an_entry_nobody_holds_is_named_and_not_counted():
    out = _classify({"072024": _b2b(_amended("OLD-9", "05-04-2024", 1200), section="b2ba")})
    assert out.unmatched == ["OLD-9"] and not out.rows
    built = _build({"072024": _b2b(_amended("OLD-9", "05-04-2024", 1200), section="b2ba")})
    assert any("OLD-9" in g and "4K, 4L, 5J and 5K leave them out" in g for g in built.gaps)


# ── This year's values only ─────────────────────────────────────────────────

LINKS = go.NoteLinks(supply_year={go.note_key(True, "CN-3", "2024-05-09"): "2023-24", go.note_key(True, "CN-4", "2025-06-01"): "2024-25"},
                     unlinked=frozenset({go.note_key(True, "CN-5", "2024-05-10"), go.note_key(False, "DN-6", "2025-06-02")}))


def test_an_earlier_years_supply_declared_this_year_is_not_in_tables_4_and_5():
    """Instruction 2A: "The value pertaining to the preceding financial year shall not be reported here." """
    filed = {"052024": {**_b2b(_inv("LATE-1", "28-03-2024", 1000), _inv("A-1", "05-05-2024", 400)),
                        "cdnr": [{"ctin": "x", "nt": [_note("C", "CN-3", "09-05-2024", 50), _note("C", "CN-5", "10-05-2024", 20)]}]},
             "062024": _b2b(_amended("LATE-0", "15-02-2024", 900), section="b2ba")}
    out = _classify(filed, links=LINKS)
    assert _txval(out, "4B") == 400_00 and _txval(out, "4I") == 20_00
    assert out.earlier_year == ["LATE-1", "CN-3", "LATE-0"] and out.unlinked == ["CN-5"]
    gaps = _build(filed, links=LINKS).gaps
    assert any("LATE-1, CN-3, LATE-0" in g and "Tables 10 and 11" in g for g in gaps)
    assert any("CN-5" in g and "do not name the invoice" in g for g in gaps)


# ── Tables 10 and 11 ────────────────────────────────────────────────────────

NEXT = {
    # Declared late, amended up, and amended down.
    "052025": {**_b2b(_inv("LATE-2", "30-03-2025", 300), _inv("N-1", "05-05-2025", 7000)),
               "cdnr": [{"ctin": "x", "nt": [_note("C", "CN-4", "01-06-2025", 60), _note("D", "DN-6", "02-06-2025", 5), _note("C", "CN-9", "03-06-2025", 11)]}]},
    "072025": _b2b(_amended("A-1", "05-04-2024", 1100), _amended("A-2", "06-04-2024", 350), section="b2ba"),
}
THIS = {"042024": _b2b(_inv("A-1", "05-04-2024", 1000), _inv("A-2", "06-04-2024", 500))}


def test_the_next_years_returns_give_this_years_tables_10_and_11():
    out = _classify(THIS, NEXT, LINKS)
    assert _txval(out, "10") == (300 + 100) * 100, "the invoice declared late and what one amendment added"
    assert _txval(out, "11") == (150 + 60) * 100, "what the other amendment took off and the credit note on this year's supply"
    assert out.unlinked_later == ["DN-6"] and _txval(out, "4B") == 1500_00, "the next year's own invoice and note are not this year's"


def test_part_v_stops_at_october_and_at_september_before_2021_22():
    assert go.part_v_periods("2024-25") == [f"{m:02d}2025" for m in range(4, 11)]
    assert go.part_v_periods("2020-21")[-1] == "092021"


def _build(this_year, next_year=None, links=None, later="all filed", **kw):
    months = [g9.MonthlyReturn(period=p, gstr1_status="submitted", gstr3b_status="submitted", gstr1_payload=this_year.get(p) or {"fp": p}) for p in MONTHS]
    if later == "all filed":
        later = [g9.LaterReturn(p, "submitted", (next_year or {}).get(p) or {"fp": p}) for p in go.part_v_periods(FY)]
    return g9.build_gstr9(financial_year=FY, gstin="27AAPFU0939F1ZV", months=months, later=later, note_links=links, **kw)


def _row(out, table, code):
    return next(r for r in out.tables[table] if r.code == code)


def test_the_sub_totals_and_the_turnover_foot():
    out = _build({**THIS, "072024": {**_b2b(_amended("A-1", "05-04-2024", 1200), section="b2ba"),
                                     "exp": [{"exp_typ": "WOPAY", "inv": [{"inum": "E-1", "idt": "05-07-2024", "itms": _rows(900, flat=True)}]}],
                                     "cdnr": [{"ctin": "x", "nt": [_note("C", "CN-1", "09-07-2024", 50)]}]}})
    assert _row(out, "4", "4H").txval == 1500_00 and _row(out, "4", "4M").txval == (200 - 50) * 100
    assert _row(out, "4", "4N").txval == 1650_00 and _row(out, "5", "5M").txval == 900_00 == _row(out, "5", "5G").txval
    assert _row(out, "5", "5N").txval == 2550_00
    assert [r.code for r in out.tables["4"]] == ["4A", "4B", "4C", "4D", "4E", "4F", "4G", "4G1", "4H", "4I", "4J", "4K", "4L", "4M", "4N"]
    assert [r.code for r in out.tables["5"]] == ["5A", "5B", "5C", "5C1", "5D", "5F", "5G", "5H", "5I", "5J", "5K", "5L", "5M", "5N"]


def test_4g1_and_5c1_are_named_and_a_year_before_them_has_no_such_row():
    out = _build(THIS)
    assert "section 9(5)" in _row(out, "4", "4G1").label and "no GSTR-1 of the year carries" in _row(out, "5", "5C1").note
    before = g9.build_gstr9(financial_year="2022-23", gstin="g", months=[])
    assert not [r for t in ("4", "5") for r in before.tables[t] if r.code in ("4G1", "5C1")]


def test_table_14_is_the_tax_on_10_less_11_and_the_payment_is_the_cas():
    out = _build(THIS, NEXT, LINKS)
    owed = _row(out, "14", "14 (payable)")
    assert owed.iamt == round((400 - 210) * 18) and owed.txval == 0 and owed.note is None
    assert _row(out, "14", "14 (paid)").note == "Not stated." and any("Table 14" in g for g in out.gaps)
    paid = {"igst_paise": owed.iamt - 100, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0}
    told = _build(THIS, NEXT, LINKS, inputs=g9.AnnualInputs(differential_tax_paid=paid))
    assert _row(told, "14", "14 (difference)").iamt == 100, "the Difference column of 13/2025-Central Tax"


def test_a_month_not_filed_or_filed_after_30_november_is_said_and_a_late_one_is_left_out():
    later = [g9.LaterReturn(p, "submitted", NEXT.get(p) or {"fp": p}) for p in go.part_v_periods(FY)]
    later[-1] = g9.LaterReturn("102025")
    later[3] = g9.LaterReturn("072025", "submitted", NEXT["072025"], filed_on=date(2025, 12, 2))
    out = _build(THIS, links=LINKS, later=later)
    assert _row(out, "10", "10").txval == 300_00 and _row(out, "10", "11").txval == 60_00, "July's amendments were filed after the day"
    assert "102025" in _row(out, "10", "10").note and any("072025 was filed after 30 November 2025" in g for g in out.gaps)


def test_tables_12_and_13_are_the_cas_and_never_a_nil():
    assert "Not stated" in _row(_build(THIS), "10", "12").note
    told = _build(THIS, inputs=g9.AnnualInputs(itc_reversed_next_fy={"igst_paise": 0, "cgst_paise": 5, "sgst_paise": 5, "cess_paise": 0}))
    assert _row(told, "10", "12").camt == 5 and _row(told, "10", "12").note is None and "Not stated" in _row(told, "10", "13").note


# ── The service ─────────────────────────────────────────────────────────────

GSTIN = "27AAPFU0939F1ZV"


def _db(frequency="monthly", **over):
    from tests.test_the_annual_return_consolidates_the_years_own_returns import _FakeDB
    keys = [p for p in MONTHS if frequency == "monthly" or p[:2] in ("04", "07", "10", "01")]
    rows = [{"id": f"g1-{p}", "firm_id": "F1", "client_id": "C1", "period": p, "status": "submitted", "return_type": "gstr1", "gstin": GSTIN,
             "payload_json": THIS.get(p) or {"fp": p}, "submitted_at": "2025-05-10T06:00:00+00:00"} for p in keys]
    store = {"clients": [{"id": "C1", "firm_id": "F1", "gstin": GSTIN, "gst_filing_frequency": frequency}], "gstr1_returns": rows,
             "gstr3b_returns": [{"id": f"g3-{p}", "firm_id": "F1", "client_id": "C1", "period": p, "status": "submitted", "gstin": GSTIN,
                                 "payload_json": {}} for p in keys]}
    store.update(over)
    return _FakeDB(**store)


def _served(db):
    from services import gstr9_service
    return gstr9_service.build(db, "F1", "C1", financial_year=FY, gstin=GSTIN)


def test_a_quarterly_filers_year_is_complete_with_its_four_returns():
    """It was asked for the eight months a quarterly filer files nothing for, so its annual return could never be saved."""
    out = _served(_db("quarterly"))
    assert out["is_complete"] is True and not [g for g in out["gaps"] if "outstanding" in g]
    may = next(m for m in out["months"] if m["period"] == "052024")
    assert may["not_due"] == "in the quarter's return (042024)"
    short = _db("quarterly")
    short.store["gstr1_returns"] = [r for r in short.store["gstr1_returns"] if r["period"] != "072024"]
    assert any("GSTR-1 outstanding: 072024." in g for g in _served(short)["gaps"]), "the quarter it did not file is still asked for"


def test_a_monthly_filer_still_owes_every_month():
    db = _db()
    db.store["gstr1_returns"] = [r for r in db.store["gstr1_returns"] if r["period"] != "052024"]
    assert any("GSTR-1 outstanding: 052024." in g for g in _served(db)["gaps"])


def test_a_note_on_an_earlier_years_invoice_is_found_in_the_books():
    db = _db(credit_notes=[
        {"id": "n1", "firm_id": "F1", "client_id": "C1", "status": "issued", "credit_note_no": "CN-3", "credit_note_date": "2024-05-09",
         "sales_invoice_id": "i1", "client_sales_invoices": {"invoice_date": "2024-02-11"}},
        {"id": "n2", "firm_id": "F1", "client_id": "C1", "status": "issued", "credit_note_no": "CN-5", "credit_note_date": "2024-05-10",
         "sales_invoice_id": None}])
    row = next(r for r in db.store["gstr1_returns"] if r["period"] == "052024")
    row["payload_json"] = {"cdnr": [{"ctin": "x", "nt": [_note("C", "CN-3", "09-05-2024", 50), _note("C", "CN-5", "10-05-2024", 20)]}]}
    out = _served(db)
    assert next(r for r in out["tables"]["4"] if r["code"] == "4I")["txval_paise"] == 20_00
    assert any("CN-3" in g and "earlier year" in g for g in out["gaps"]) and any("CN-5" in g for g in out["gaps"])


def test_the_next_years_returns_are_read_and_one_recorded_late_is_asked_when_it_was_filed(monkeypatch):
    from services import gst_exception_service, gstr9_service
    db = _db()
    for p in go.part_v_periods(FY):
        db.store["gstr1_returns"].append({"id": f"n-{p}", "firm_id": "F1", "client_id": "C1", "period": p, "status": "submitted", "return_type": "gstr1",
                                          "gstin": GSTIN, "payload_json": NEXT.get(p) or {"fp": p}, "arn": f"AA-{p}",
                                          "submitted_at": "2025-12-15T06:00:00+00:00" if p == "072025" else "2025-11-11T06:00:00+00:00"})
    asked = []
    monkeypatch.setattr(gst_exception_service, "filed_on", lambda _db, _f, _c, period, arn=None: asked.append((period, arn)) or "2025-08-11")
    ten = next(r for r in gstr9_service.build(db, "F1", "C1", financial_year=FY, gstin=GSTIN)["tables"]["10"] if r["code"] == "10")
    assert asked == [("072025", "AA-072025")] and ten["txval_paise"] == 400_00
    monkeypatch.setattr(gst_exception_service, "filed_on", lambda *_a, **_k: "2025-12-14")
    out = gstr9_service.build(db, "F1", "C1", financial_year=FY, gstin=GSTIN)
    assert next(r for r in out["tables"]["10"] if r["code"] == "10")["txval_paise"] == 300_00
    monkeypatch.setattr(gst_exception_service, "filed_on", lambda *_a, **_k: None)
    assert any("072025 was recorded here after 30 November 2025 with no filing date" in g for g in
               gstr9_service.build(db, "F1", "C1", financial_year=FY, gstin=GSTIN)["gaps"])
