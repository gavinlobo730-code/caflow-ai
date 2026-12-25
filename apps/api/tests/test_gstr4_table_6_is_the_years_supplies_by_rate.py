"""FORM GSTR-4's Table 6, built (POST-C-049), and a composition statement built from its own registration's documents.

Table 6 is "Tax rate wise details of outward supplies / inward supplies attracting reverse charge during the year" (Notification
31/2019-Central Tax, para 23). It was named as a gap because the offline utility's code did not say what it was; the form does.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import services.client_gst_registration_service as registrations_service
import services.gst_return_service as grs
import services.gstr4_annual_service as annual
from domain.gst import gstr4_annual as g4
from domain.gst import registrations as reg

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"
FIRM, CLIENT = "firm-1", "client-1"
A, B = "27AAAAA0000A1Z5", "29AAAAA0000A1Z1"


def _quarter(*, value, rate_bps=100, cgst=0, sgst=0, not_charged=0, rcm=0, rcm_igst=0):
    return {"rate_bps": rate_bps, "outward_not_charged_paise": not_charged,
            "outward_supplies": {"taxable_value_paise": value, "igst_paise": 0, "cgst_paise": cgst, "sgst_paise": sgst, "cess_paise": 0},
            "inward_rcm_supplies": {"taxable_value_paise": rcm, "tax_paise": rcm_igst},
            "tax_paid": {"igst_paise": rcm_igst, "cgst_paise": cgst, "sgst_paise": sgst, "cess_paise": 0}}


def _year(**over):
    return g4.compute_gstr4_annual(financial_year="2025-26", **{
        "b2b_supplies": [], "b2b_rc_supplies": [], "urp_supplies": [], "import_of_services": [], **over})


def _rows(table):
    return [(r.supply, r.rate_bps, r.taxable_value_paise, r.tax_paise) for r in table.rows]


def test_the_form_says_what_table_6_is_and_that_table_8_starts_from_it():
    text = " ".join((SOURCES / "31-2019-central-tax.txt").read_text(encoding="utf-8").split())
    assert "Tax rate wise details of outward supplies / inward supplies attracting reverse charge during the year" in text
    assert "8. Tax, interest, late fee payable and paid" in text and "table 6)" in text.split("8. Tax, interest, late fee payable and paid")[1][:400]


def test_the_outward_row_is_the_years_turnover_at_the_composition_rate():
    table = g4.build_table_6(_year(), [_quarter(value=10_00_000_00, cgst=5_000_00, sgst=5_000_00) for _ in range(4)])
    assert _rows(table) == [("Outward", 100, 40_00_000_00, 40_000_00)]
    assert set(table.balance.values()) == {0}


def test_a_traders_exempt_sales_are_a_row_of_their_own_at_nil():
    table = g4.build_table_6(_year(), [_quarter(value=10_00_000_00, not_charged=2_00_000_00, cgst=4_000_00, sgst=4_000_00)])
    assert _rows(table) == [("Outward", 100, 8_00_000_00, 8_000_00), ("Outward", 0, 2_00_000_00, 0)]
    assert g4.TABLE_6_EXEMPT_ROW in table.gaps


def test_the_inward_rows_are_the_reverse_charge_supplies_of_table_4_by_rate_and_never_4a():
    ordinary = g4.SupplyRow("27AAAAA0000A1Z5", "27", 1800, 9_00_000, 0, 81_000, 81_000, 0)
    table = g4.build_table_6(_year(
        b2b_supplies=[ordinary], b2b_rc_supplies=[g4.SupplyRow("27AAAAA0000A1Z5", "27", 500, 1_00_000, 0, 2_500, 2_500, 0)],
        urp_supplies=[g4.UnregisteredSupplyRow(None, True, "27", "Intra-State", 500, 2_00_000, 0, 5_000, 5_000, 0),
                      g4.UnregisteredSupplyRow(None, False, "27", None, None, 7_00_000, 0, 0, 0, 0)],
        import_of_services=[g4.ImportOfServiceRow("27", 1800, 1_00_000, 18_000, 0)]),
        [_quarter(value=0, rcm=4_00_000)])
    assert _rows(table) == [("Inward", 1800, 1_00_000, 18_000), ("Inward", 500, 3_00_000, 15_000)]
    assert not [g for g in table.gaps if "Settle the difference" in g]


def test_a_difference_from_the_statements_is_named_by_head_and_in_words():
    """Table 8: tax payable as per Table 6, less the tax already paid through CMP-08."""
    table = g4.build_table_6(_year(import_of_services=[g4.ImportOfServiceRow("27", 1800, 1_00_000, 18_000, 0)]),
                             [_quarter(value=10_00_000, cgst=5_000, sgst=5_000)])
    assert table.balance == {"igst_paise": 18_000, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0}
    said = next(g for g in table.gaps if "Settle the difference" in g)
    assert "₹1,000.00 of inward supplies under reverse charge" in said and "carry ₹0.00" in said
    assert g4.TABLE_6_PAID_IS_THE_STATEMENTS in table.gaps


def test_turnover_with_no_rate_is_in_no_row_and_is_said():
    table = g4.build_table_6(_year(), [_quarter(value=5_00_000, rate_bps=None)])
    assert table.rows == [] and any("no composition category" in g for g in table.gaps)


# ── the statement, from the books, for the registration it is for ─────────────────────────────────────────────────────────

def _registration(gstin, primary):
    return reg.Registration(gstin=gstin, state_code=gstin[:2], registration_type=reg.COMPOSITION, filing_frequency=reg.MONTHLY,
                            is_primary=primary, composition_category="other_supplier")


@pytest.fixture
def two_registrations(monkeypatch):
    held = [_registration(A, True), _registration(B, False)]
    monkeypatch.setattr(registrations_service, "held", lambda *a, **k: held)
    monkeypatch.setattr(registrations_service, "resolve", lambda db, f, c, gstin=None: next(r for r in held if gstin in (None, r.gstin)))

    def sale(i, value, under, day, supply="taxable"):
        return {"id": i, "customer_id": None, "registration_gstin": under, "invoice_date": day, "taxable_amount_paise": value,
                "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0, "supply_type": supply, "is_reverse_charge": False,
                "is_interstate": False, "supply_state_code": "27"}
    sales = [sale("i1", 10_00_000_00, None, "2026-05-10"), sale("i2", 3_00_000_00, B, "2026-05-11"),
             sale("i3", 1_00_000_00, None, "2026-08-02", "exempt")]
    monkeypatch.setattr(grs, "_posted_sales_unscoped", lambda db, f, c, start, end: [s for s in sales if start <= s["invoice_date"] <= end])
    for name in ("_bank_lines_declaring_gst_unscoped", "_disposals_declaring_gst_unscoped", "_issued_credit_notes_unscoped",
                 "_issued_sales_debit_notes_unscoped", "_posted_bills_unscoped"):
        monkeypatch.setattr(grs, name, lambda *a: [])
    monkeypatch.setattr(grs, "_customers_for_3b", lambda *a: {})
    monkeypatch.setattr(grs, "_classification_by_parent_invoice", lambda *a: {})
    monkeypatch.setattr(grs, "_cmp08_lines", lambda *a: [])
    for name in ("list_b2b_supplies", "list_b2b_rc_supplies", "list_urp_supplies", "list_import_of_services"):
        monkeypatch.setattr(annual, name, lambda *a: [])


def test_each_composition_registrations_statement_carries_its_own_documents(two_registrations):
    main, other = (grs.cmp08_statement(None, FIRM, CLIENT, "042026", g) for g in (A, B))
    assert main["outward_supplies"]["taxable_value_paise"] == 10_00_000_00, "it carried the other registration's sale as well"
    assert other["outward_supplies"]["taxable_value_paise"] == 3_00_000_00
    assert grs.CMP08_NOT_THE_MAIN_REGISTRATION in other["gaps"] and grs.CMP08_NOT_THE_MAIN_REGISTRATION not in main["gaps"]


def test_the_annual_return_carries_table_6_and_the_goods_and_services_rows_of_the_new_form(two_registrations):
    out = annual.gstr4_annual_statement(None, FIRM, CLIENT, "2026-27", A)
    assert [(r["supply"], r["rate_bps"], r["taxable_value_paise"], r["tax_paise"]) for r in out["table_6"]["rows"]] == [
        ("Outward", 100, 10_00_000_00, 10_000_00), ("Outward", 0, 1_00_000_00, 0)]
    assert set(out["table_6"]["balance"].values()) == {0}
    assert out["table_5"]["outward_rows"]["unclassified_paise"] == 11_00_000_00, "no line says goods or services"
    assert annual.gstr4_annual_statement(None, FIRM, CLIENT, "2025-26", A)["table_5"]["outward_rows"] is None
