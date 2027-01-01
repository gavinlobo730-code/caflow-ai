"""GST-25: CMP-08 is built from the same documents as GSTR-3B, never a second
pipeline.

`services.gst_return_service.cmp08_statement` reuses `outward_turnover` for
row 1 (the identical figure Rule 42/43 already read off the SAME outward
document list) and the same reverse-charge filter over `_posted_bills` that
Table 3.1(d) reads for row 2 — so a composition dealer's quarterly statement
and an ordinary registration's GSTR-3B cannot disagree about what was
supplied or what was received under reverse charge. `domain/gst/composition.py`
does the arithmetic; this only checks that the two fetches feed it correctly
and that a non-composition registration is refused.
"""
from __future__ import annotations

import pytest

import services.gst_return_service as grs
import services.client_gst_registration_service as client_gst_registration_service
from domain.gst import registrations as reg

FIRM, CLIENT, PERIOD = "firm-1", "client-1", "052026"


def _registration(**over):
    base = dict(gstin="27AAAAA0000A1Z5", state_code="27",
               registration_type=reg.COMPOSITION,
               filing_frequency=reg.MONTHLY, is_primary=True,
               composition_category="manufacturer_trader")
    base.update(over)
    return reg.Registration(**base)


def _sale(value):
    return {"id": "i1", "customer_id": None, "taxable_amount_paise": value,
           "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0,
           "supply_type": "taxable", "is_reverse_charge": False,
           "is_interstate": False, "supply_state_code": "27"}


def _bill(taxable, igst=0, cgst=0, sgst=0, cess=0, rcm=True):
    return {"id": "b1", "vendor_id": "v1", "bill_no": "B1",
           "bill_date": "2026-05-10", "status": "received",
           "taxable_amount_paise": taxable, "igst_paise": igst,
           "cgst_paise": cgst, "sgst_paise": sgst, "cess_paise": cess,
           "is_reverse_charge": rcm, "cancelled_at": None}


@pytest.fixture
def books(monkeypatch):
    rows: dict = {"sales": [], "bills": []}
    monkeypatch.setattr(grs, "_posted_sales", lambda *a: rows["sales"])
    monkeypatch.setattr(grs, "_bank_lines_declaring_gst", lambda *a: [])
    monkeypatch.setattr(grs, "_disposals_declaring_gst", lambda *a: [])
    monkeypatch.setattr(grs, "_issued_credit_notes", lambda *a: [])
    monkeypatch.setattr(grs, "_issued_sales_debit_notes", lambda *a: [])
    monkeypatch.setattr(grs, "_customers_for_3b", lambda *a: {})
    monkeypatch.setattr(grs, "_classification_by_parent_invoice",
                        lambda *_a: {})
    monkeypatch.setattr(grs, "_posted_bills", lambda *a: rows["bills"])
    return rows


def _resolve_as(monkeypatch, registration):
    monkeypatch.setattr(
        client_gst_registration_service, "resolve",
        lambda db, firm_id, client_id, gstin=None: registration)


def test_row1_is_outward_turnovers_own_total(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    books["sales"] = [_sale(10_00_000_00)]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert out["outward_supplies"]["taxable_value_paise"] == 10_00_000_00
    assert out["outward_supplies"]["cgst_paise"] == 5_000_00
    assert out["outward_supplies"]["sgst_paise"] == 5_000_00
    assert out["outward_supplies"]["igst_paise"] == 0
    assert out["rate_bps"] == 100


def test_row2_is_the_same_rcm_bills_3_1d_reads(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    books["bills"] = [_bill(50_000_00, igst=9_000_00)]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert out["inward_rcm_supplies"]["taxable_value_paise"] == 50_000_00
    assert out["inward_rcm_supplies"]["igst_paise"] == 9_000_00


def test_a_non_rcm_bill_is_not_counted(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    books["bills"] = [_bill(50_000_00, cgst=4_500_00, sgst=4_500_00, rcm=False)]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert out["inward_rcm_supplies"]["taxable_value_paise"] == 0


def test_row3_is_row1_plus_row2(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    books["sales"] = [_sale(5_00_000_00)]
    books["bills"] = [_bill(1_00_000_00, igst=18_000_00)]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert (out["tax_paid"]["taxable_value_paise"]
           == out["outward_supplies"]["taxable_value_paise"]
           + out["inward_rcm_supplies"]["taxable_value_paise"])
    assert (out["tax_paid"]["tax_paise"]
           == out["outward_supplies"]["tax_paise"]
           + out["inward_rcm_supplies"]["tax_paise"])


def test_a_regular_registration_is_refused(books, monkeypatch):
    _resolve_as(monkeypatch, _registration(registration_type=reg.REGULAR,
                                           composition_category=None))
    with pytest.raises(ValueError, match="regular"):
        grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)


def test_a_missing_category_names_a_gap_and_still_answers(books, monkeypatch):
    _resolve_as(monkeypatch, _registration(composition_category=None))
    books["sales"] = [_sale(1_00_000_00)]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert out["rate_bps"] is None
    assert any("composition category" in g.lower() for g in out["gaps"])


def test_any_month_of_the_quarter_resolves_to_the_same_period(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    out_may = grs.cmp08_statement(None, FIRM, CLIENT, "052026")
    out_jun = grs.cmp08_statement(None, FIRM, CLIENT, "062026")
    assert out_may["period"] == out_jun["period"] == "042026"
    assert out_may["quarter"] == "Q1"
    assert out_may["financial_year"] == "2026-27"


def test_interest_is_the_callers_own_figure(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD, interest_paise=500_00)
    assert out["interest_paise"] == 500_00


def test_what_is_read_of_the_rate_travels_onto_the_response_by_the_registrations_state(books, monkeypatch):
    """Both halves are read for every State (POST-A-997), and the statement says whether the State's own Rules are held besides (POST-A-882)."""
    from domain.gst import composition
    _resolve_as(monkeypatch, _registration())
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert "Maharashtra GST Rules 2017" in out["composition_rates_note"] and "composition_rates_verified" not in out
    _resolve_as(monkeypatch, _registration(gstin="29AAAAA0000A1Z1", state_code="29"))
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert out["composition_rates_note"] == composition.RATE_NOTE + composition.STATE_RULE_NOT_HELD


# ── an outward supply the recipient pays tax on (POST-A-055) ────────────────

def test_row1_counts_an_outward_reverse_charge_supply_and_says_it_is_open(books, monkeypatch):
    """Row 1 is turnover, and §2(112) counts an outward reverse-charge supply
    in turnover in the State. Whether composition tax is due on a supply the
    recipient also pays tax on is a point no text held here settles, so the
    statement names it with the amount, and the CA decides."""
    _resolve_as(monkeypatch, _registration())
    rcm = _sale(2_00_000_00)
    rcm["is_reverse_charge"] = True
    books["sales"] = [_sale(8_00_000_00), rcm]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert out["outward_supplies"]["taxable_value_paise"] == 10_00_000_00
    said = [g for g in out["gaps"] if g.startswith("Row 1 carries")]
    assert len(said) == 1
    assert "₹2,00,000.00" in said[0] and "paise" not in said[0]
    assert "take them out of row 1 by hand" in said[0]


def test_no_reverse_charge_supply_no_sentence(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    books["sales"] = [_sale(8_00_000_00)]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert not [g for g in out["gaps"] if "reverse charge" in g]
# ── any other supplier is charged on taxable supplies only (POST-A-742) ─────

def test_the_exempt_part_of_row_1_travels_from_the_books(books, monkeypatch):
    """The statement reads the same turnover working Rule 43 reads, and hands
    its exempt figure on, so a trader's exempt sales bear no composition tax."""
    _resolve_as(monkeypatch, _registration(composition_category="other_supplier"))
    exempt = _sale(4_00_000_00)
    exempt["supply_type"] = "exempt"
    books["sales"] = [_sale(6_00_000_00), exempt]
    out = grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)
    assert out["outward_supplies"]["taxable_value_paise"] == 10_00_000_00
    assert out["outward_supplies"]["cgst_paise"] == 3_000_00
    assert any(g.startswith("Row 1 carries") for g in out["gaps"])


# ── Table 3's three outward rows from 1 November 2026 (POST-A-748) ──────────

def test_the_rows_split_goods_from_services_and_say_what_is_not_read():
    from domain.gst import composition as cmp
    r = cmp.outward_rows([(False, 6_000_00), (True, 3_000_00), (True, -1_000_00), (None, 500_00)])
    assert (r.goods_paise, r.services_paise, r.unclassified_paise, r.through_operator_paise) == (6_000_00, 2_000_00, 500_00, 0)
    assert r.gaps[0] == cmp.ECO_ROW_NIL and "section 9(5)" in r.gaps[0]
    assert "₹500.00" in r.gaps[1]
    assert cmp.outward_rows([(False, 1)]).gaps == (cmp.ECO_ROW_NIL,)
    marked = cmp.outward_rows([(True, 3_000_00), (cmp.THROUGH_AN_OPERATOR, 900_00), (cmp.THROUGH_AN_OPERATOR, -100_00)])
    assert (marked.services_paise, marked.through_operator_paise, marked.gaps) == (3_000_00, 800_00, ())


def test_a_quarter_from_november_2026_files_three_rows_from_the_lines(books, monkeypatch):
    _resolve_as(monkeypatch, _registration(composition_category="manufacturer"))
    goods_inv, service_inv, bare_inv = _sale(5_000_00), _sale(3_000_00), _sale(700_00)
    goods_inv["id"], service_inv["id"], bare_inv["id"] = "inv-g", "inv-s", "inv-0"
    books["sales"] = [goods_inv, service_inv, bare_inv]
    lines = {"client_sales_invoice_lines": [
        {"sales_invoice_id": "inv-g", "hsn_sac": "84713010", "is_service": None, "taxable_amount_paise": 5_000_00},
        {"sales_invoice_id": "inv-s", "hsn_sac": "", "is_service": True, "taxable_amount_paise": 3_000_00}]}
    monkeypatch.setattr(grs, "_cmp08_lines", lambda db, table, fk, ids: [r for r in lines.get(table, []) if r[fk] in ids])
    out = grs.cmp08_statement(None, FIRM, CLIENT, "112026")
    rows = out["outward_rows"]
    assert (rows["goods_paise"], rows["services_paise"], rows["unclassified_paise"]) == (5_000_00, 3_000_00, 700_00)
    assert rows["services_through_an_operator_paise"] == 0 and "section 9(5)" in rows["notes"][0]
    assert out["outward_supplies"]["taxable_value_paise"] == 8_700_00      # row 1's tax base is the whole, as before


def test_a_quarter_before_november_2026_files_the_single_row(books, monkeypatch):
    _resolve_as(monkeypatch, _registration())
    books["sales"] = [_sale(1_000_00)]
    assert grs.cmp08_statement(None, FIRM, CLIENT, PERIOD)["outward_rows"] is None
