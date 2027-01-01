"""A sale made through an e-commerce operator is declared on the rows the returns have for it (POST-B-094, 27-12-2026).

THE RULE, from stored texts. CGST Act s.9(5): on the services a notification names, the operator pays the tax "as if he is the supplier". GSTR-3B has
Table 3.1.1 for them (Notification 14/2022-Central Tax) and GSTR-1 Tables 14 and 15 (26/2022-Central Tax); such a supply is in no row of 3.1 and in
none of GSTR-1's Tables 4 to 10. The operator's tax is paid in cash (Circulars 167/23/2021 and 240/34/2024). Table 14(a) is for the supplies on which
the operator only collects tax at source (s.52), which stay in their own tables as well.

WHAT WAS WRONG. Nothing recorded it. Both rows of 3.1.1 and both GSTR-1 tables were empty for every client, and a restaurant's sale through a
delivery app was declared as an ordinary one.
"""
from __future__ import annotations

from pathlib import Path
from typing import get_args

import pytest
from fastapi import HTTPException

import routers.credit_notes as cn
import routers.sales_invoices as si
from services.sales_invoices import invoice_creation
import services.gst_return_service as grs
from domain.gst import ecommerce_operator as eco, exception_report, gstr1_3b_tie_out as tie, gstr1_operator_tables as tables, gstr9_builder as g9, iff
from domain.gst.amendment_proposal import propose
from domain.gst.gstin import checksum_char
from models.invoices import EcommerceSupply, InvoiceLineIn, SalesInvoiceIn, SalesInvoiceUpdateIn
from services import invoice_pdf_service, operator_supply_service
from tests._an_empty_credit_ledger import compute_gstr3b, record_an_empty_ledger
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e
from tests import seams

FIRM, CLIENT, PERIOD, GSTIN = "FIRM-7", "CLI-7", "062025", "27AAAAA0000A1Z2"
CALLER = {"firm_id": FIRM, "auth_user_id": "u1", "id": "u1", "email": "ca@firma.test", "role": "Partner"}
NOTICES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"


def _number(first_14: str) -> str:
    return first_14 + checksum_char(first_14)


APP = _number("27AAPFU0939F1Z")            # an operator's ordinary registration
APP_TCS = _number("27AAPFU0939F1C")        # its separate one for tax collected at source
KITCHEN = _number("27AABCU9603R1Z")        # a registered supplier, where the client is the operator
BUYER = _number("27AAECA1234F1Z")


def _invoice(no, taxable, kind=None, number=None, *, rate=5, customer="WALKIN", day="2025-06-10", **over):
    tax = 0 if kind == eco.PAYS_TAX else taxable * rate // 100
    row = {"id": no, "firm_id": FIRM, "client_id": CLIENT, "customer_id": customer, "invoice_no": no, "invoice_date": day, "status": "issued",
           "supply_type": "taxable", "invoice_type": "Regular", "is_reverse_charge": False, "deleted_at": None, "is_interstate": False,
           "supply_state_code": "27", "taxable_amount_paise": taxable, "igst_paise": 0, "cgst_paise": tax // 2, "sgst_paise": tax // 2,
           "total_paise": taxable + tax, "ecommerce_supply": kind, "ecommerce_gstin": number}
    return {**row, **over}


def _note(no, taxable, against, *, rate=5, table="credit_note"):
    tax = taxable * rate // 100
    return {"id": no, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "WALKIN", f"{table}_no": no, f"{table}_date": "2025-06-20", "status": "issued",
            "sales_invoice_id": against, "taxable_amount_paise": taxable, "igst_paise": 0, "cgst_paise": tax // 2, "sgst_paise": tax // 2,
            "total_paise": taxable + tax, "is_interstate": False, "supply_state_code": "27"}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [grs, si, cn])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "state_code": "27", "financial_year_start": "2025-04-01"})
    d.seed("customers", {"id": "WALKIN", "firm_id": FIRM, "client_id": CLIENT, "name": "Walk-in", "gstin": None, "state_code": "27", "is_active": True})
    d.seed("customers", {"id": "OFFICE", "firm_id": FIRM, "client_id": CLIENT, "name": "Office", "gstin": BUYER, "state_code": "27", "is_active": True})
    seed_standard_coa(d, FIRM, CLIENT)
    d.seed("service_catalogue", {"id": "SVC-1", "firm_id": FIRM, "client_id": CLIENT, "name": "Meals", "kind": "service"})
    record_an_empty_ledger(d, firm_id=FIRM, client_id=CLIENT, gstin=GSTIN, window_start=f"{PERIOD[2:]}-{PERIOD[:2]}-01")
    return d


def _one(db, period=PERIOD):
    return grs.gstr1_from_books(db, FIRM, CLIENT, period, GSTIN)


def _three(db, period=PERIOD):
    return grs.gstr3b_from_books(db, FIRM, CLIENT, period, GSTIN)


# ── the supplier whose operator pays the tax ────────────────────────────────

def test_the_suppliers_sale_is_in_table_14b_and_3_1_1_and_nowhere_else(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    db.seed("client_sales_invoices", _invoice("S-2", 4_000_00))
    one, three = _one(db)["payload"], _three(db)
    assert one["supeco"] == {"paytx": [{"etin": APP, "suppval": 10000.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}]}
    assert [r["txval"] for r in one["b2cs"]] == [4000.0] and "ecom" not in one and "b2b" not in one
    assert three["payload"]["eco_dtls"] == {"eco_sup": {"txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, "eco_reg_sup": {"txval": 10000}}
    sup = three["payload"]["sup_details"]
    assert (sup["osup_det"]["txval"], sup["osup_nil_exmp"]["txval"]) == (4000, 0), "in no row of Table 3.1"


def test_a_note_comes_off_the_operators_row(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    db.seed("credit_notes", _note("CN-1", 1_500_00, "S-1", rate=0))
    assert _one(db)["payload"]["supeco"]["paytx"][0]["suppval"] == 8500.0
    assert _three(db)["payload"]["eco_dtls"]["eco_reg_sup"] == {"txval": 8500}


def test_the_tax_columns_the_operator_fills_are_said(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    said = [g for g in _one(db)["payload_gaps"] if g["kind"] == tables.GAP_OPERATOR_TAX_NOT_HELD]
    assert len(said) == 1 and "₹10,000.00" in said[0]["reason"] and said[0]["withheld"] is False


def test_before_the_rows_existed_the_suppliers_sale_is_an_exempt_one(db):
    """Circular 167/23/2021-GST, entry 11: "in Table 8 of GSTR-1 and Table 3.1 (c) of GSTR-3B, for the time being"."""
    db.seed("client_sales_invoices", _invoice("S-0", 10_000_00, eco.PAYS_TAX, APP, day="2022-03-10"))
    one, three = _one(db, "032022")["payload"], _three(db, "032022")["payload"]
    assert "supeco" not in one and sum(r["expt_amt"] for r in one["nil"]["inv"]) == 10000.0
    assert "eco_dtls" not in three and three["sup_details"]["osup_nil_exmp"]["txval"] == 10000


def test_it_counts_in_the_suppliers_turnover(db):
    """Circular 167, entry 4: the supplier counts it "for threshold consideration or any other purpose in the Act"."""
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    db.seed("client_sales_invoices", _invoice("S-2", 4_000_00))
    out = grs.outward_turnover(db, FIRM, CLIENT, PERIOD)
    assert (out["total_paise"], out["exempt_paise"], out["breakdown"]["through_an_operator_paise"]) == (14_000_00, 0, 10_000_00)


# ── the supplier from whom the operator collects tax at source ──────────────

def test_a_tcs_sale_is_in_its_own_table_and_summed_by_operator_in_14a(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.COLLECTS_TCS, APP_TCS))
    db.seed("client_sales_invoices", _invoice("S-2", 2_000_00, eco.COLLECTS_TCS, APP_TCS, customer="OFFICE"))
    db.seed("credit_notes", _note("CN-1", 1_000_00, "S-1"))
    one, three = _one(db)["payload"], _three(db)["payload"]
    assert one["supeco"] == {"clttx": [{"etin": APP_TCS, "suppval": 11000.0, "igst": 0.0, "cgst": 275.0, "sgst": 275.0, "cess": 0.0}]}
    assert [r["txval"] for r in one["b2cs"]] == [9000.0] and [g["ctin"] for g in one["b2b"]] == [BUYER]
    assert three["sup_details"]["osup_det"]["txval"] == 11000 and three["eco_dtls"]["eco_reg_sup"] == {"txval": 0}


# ── the client as the operator ──────────────────────────────────────────────

def test_the_operators_supplies_are_in_table_15_by_who_supplied_and_who_bought(db):
    db.seed("client_sales_invoices", _invoice("O-1", 10_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN))
    db.seed("client_sales_invoices", _invoice("O-2", 6_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN, customer="OFFICE"))
    db.seed("client_sales_invoices", _invoice("O-3", 3_000_00, eco.CLIENT_IS_OPERATOR, None))
    db.seed("client_sales_invoices", _invoice("O-4", 1_000_00, eco.CLIENT_IS_OPERATOR, None, customer="OFFICE"))
    out = _one(db)
    one = out["payload"]
    flat = {"pos": "27", "sply_ty": "INTRA", "rt": 5.0, "flag": "N"}
    assert one["ecom"]["b2c"] == [{"stin": KITCHEN, **flat, "txval": 10000.0, "camt": 250.0, "samt": 250.0, "csamt": 0.0}]
    assert one["ecom"]["urp2c"] == [{**flat, "txval": 3000.0, "camt": 75.0, "samt": 75.0, "csamt": 0.0}]
    assert [(g["stin"], g["rtin"], g["inv"][0]["inum"], g["inv"][0]["val"]) for g in one["ecom"]["b2b"]] == [(KITCHEN, BUYER, "O-2", 6300.0)]
    assert [(g["rtin"], g["inv"][0]["inum"]) for g in one["ecom"]["urp2b"]] == [(BUYER, "O-4")] and "stin" not in one["ecom"]["urp2b"][0]
    assert not {"b2b", "b2cs", "supeco"} & set(one)
    assert out["invoice_count"] == 4 and out["taxable_total_paise"] == 20_000_00
    ranges = [d for t in one["doc_issue"]["doc_det"] for d in t["docs"]]
    assert sum(d["totnum"] for d in ranges) == 4, "Table 13 is of the documents issued, whatever table they are in"


def test_the_operators_tax_is_on_its_row_and_in_the_months_challan(db):
    db.seed("client_sales_invoices", _invoice("O-1", 10_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN))
    db.seed("client_sales_invoices", _invoice("S-1", 2_000_00))
    out = _three(db)
    assert out["payload"]["eco_dtls"]["eco_sup"] == {"txval": 10000, "iamt": 0, "camt": 250, "samt": 250, "csamt": 0}
    assert out["payload"]["sup_details"]["osup_det"]["txval"] == 2000
    assert (out["net_tax_paise"], out["operator_cash_paise"], out["cash_payable_paise"]) == (100_00, 500_00, 600_00)
    assert out["tax_liability_paise"] == 600_00
    assert out["working"]["operator_3_1_1"]["as_operator"]["cgst_paise"] == 250_00
    head = out["working"]["payment_by_head"]
    assert (head["payable"]["cgst"], head["cash"]["cgst"]) == (300_00, 300_00)


def test_no_credit_pays_the_operators_tax():
    """Circular 240/34/2024-GST, para 6: "only through electronic cash ledger". The credit pays the client's own Rs 100 and is left over; the rest is cash."""
    sale = lambda taxable, half, kind=None: grs.SalesTransaction(   # noqa: E731
        transaction_type="sales_invoice", supply_type="taxable", taxable_amount_paise=taxable, cgst_paise=half, sgst_paise=half, igst_paise=0,
        cess_paise=0, is_reverse_charge=False, ecommerce_supply=kind)
    out = compute_gstr3b([sale(10_000_00, 250_00, eco.CLIENT_IS_OPERATOR), sale(2_000_00, 50_00)], [], [],
                             opening_credit=grs.credit_ledger.CreditBalance(0, 1_000_00, 1_000_00, 0))
    assert (out.net_cgst, out.operator_cash_cgst, out.cash_payable_cgst, out.cash_payable_paise) == (0, 250_00, 250_00, 500_00)
    assert out.itc_carried_forward_paise == 2_000_00 - 100_00 and out.itc_consumed_paise == 100_00


def test_a_month_whose_notes_exceed_the_sales_pays_nothing_and_shows_the_minus():
    """GSTN's GSTR-3B FAQs take a negative in 3.1.1 from September 2024."""
    out = compute_gstr3b([grs.SalesTransaction(
        transaction_type="credit_note", supply_type="taxable", taxable_amount_paise=1_000_00, cgst_paise=25_00, sgst_paise=25_00, igst_paise=0,
        cess_paise=0, is_reverse_charge=False, ecommerce_supply=eco.CLIENT_IS_OPERATOR)], [], [])
    assert (out.operator_value, out.operator_cgst, out.operator_cash_paise, out.cash_payable_paise) == (-1_000_00, -25_00, 0, 0)


def test_a_note_on_the_operators_invoice_is_netted_in_the_3b_and_named_on_the_gstr1(db):
    db.seed("client_sales_invoices", _invoice("O-1", 10_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN))
    db.seed("credit_notes", _note("CN-1", 2_000_00, "O-1"))
    out = _one(db)
    assert out["payload"]["ecom"]["b2c"][0]["txval"] == 10000.0 and not {"cdnr", "cdnur", "b2cs"} & set(out["payload"])
    assert [(g["reference_no"], g["withheld"]) for g in out["payload_gaps"] if g["kind"] == tables.GAP_OPERATOR_NOTE] == [("CN-1", True)]
    assert _three(db)["payload"]["eco_dtls"]["eco_sup"]["txval"] == 8000


def test_an_operators_sale_to_a_special_economic_zone_is_3_1_b_and_not_3_1_1(db):
    """GSTN's GSTR-3B FAQs: "supplies to SEZ through e-commerce operator" are 3.1(b)."""
    db.seed("client_sales_invoices", _invoice("O-Z", 10_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN, customer="OFFICE", supply_type="zero_rated",
                                              invoice_type="SEZ_without_payment", cgst_paise=0, sgst_paise=0, total_paise=10_000_00, is_interstate=True))
    one, three = _one(db)["payload"], _three(db)["payload"]
    assert three["eco_dtls"]["eco_sup"]["txval"] == 0 and three["sup_details"]["osup_zero"]["txval"] == 10000
    assert one["ecom"]["b2b"][0]["inv"][0]["inv_typ"] == "SEWOP"
    assert tie.read_gstr1_outward(one).taxable_and_zero_rated["taxable_value_paise"] == 10_000_00


# ── the two returns agree, and a filed one is compared ──────────────────────

def test_the_gstr1_and_the_gstr3b_agree_on_the_two_rows(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    db.seed("client_sales_invoices", _invoice("O-1", 6_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN))
    filed = tie.read_gstr1_outward(_one(db)["payload"])
    assert filed.through_operator_paise == 10_000_00
    assert (filed.as_operator["taxable_value_paise"], filed.as_operator["cgst_paise"]) == (6_000_00, 150_00)

    class _Books:
        outward_taxable_value = outward_reverse_charge_value = outward_zero_rated = outward_taxable_igst = outward_zero_rated_igst = 0
        outward_taxable_cgst = outward_taxable_sgst = outward_taxable_cess = outward_nil_exempt = outward_non_gst = 0
        operator_value, operator_igst, operator_cgst, operator_sgst, operator_cess, through_operator_value = 6_000_00, 0, 150_00, 150_00, 0, 9_000_00
    out = tie.compare(filed, tie.read_gstr3b_outward(_Books()))
    assert {r["code"]: r["state"] for r in out["rows"]}["3.1.1(i)"] == "matched" and out["tied"] is False
    assert out["rows"][-1]["code"] == "3.1.1(ii)" and out["rows"][-1]["figures"]["value_paise"]["difference"] == -1_000_00


def test_a_change_after_filing_is_found_and_corrected_in_table_14a(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    filed = _one(db)["payload"]
    db.seed("client_sales_invoices", _invoice("S-9", 500_00, eco.PAYS_TAX, APP))
    report = exception_report.compare_payloads(filed, _one(db)["payload"])
    assert report["operator_tables"] == [{"table": "14(b)", "party": APP, "filed_paise": 10_000_00, "books_paise": 10_500_00}]
    assert (report["clean"], report["finding_count"]) == (False, 1)
    asked = propose(report, original_period=PERIOD)
    assert asked["needs_decision"] == [] and [(e["table"], e["node"]["suppval"]) for e in asked["entries"]] == [("14A", 10_500.0)]


def test_the_early_monthly_file_leaves_them_out(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP, customer="OFFICE"))
    db.seed("client_sales_invoices", _invoice("O-2", 6_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN, customer="OFFICE"))
    db.seed("client_sales_invoices", _invoice("S-3", 1_000_00, customer="OFFICE"))
    invoices = grs._classified_sales_documents(db, FIRM, CLIENT, "2025-06-01", "2025-06-30").invoices
    out = iff.build_iff(invoices, GSTIN, PERIOD, month_in_quarter=2)
    assert [i["inum"] for g in out.payload["b2b"] for i in g["inv"]] == ["S-3"]
    assert {"supeco", "ecom"} <= {n["section"] for n in out.not_carried}


def test_the_annual_return_puts_them_on_4g1_and_5c1_and_takes_4g1_off_5n(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    db.seed("client_sales_invoices", _invoice("O-1", 6_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN))
    db.seed("client_sales_invoices", _invoice("S-2", 4_000_00))
    month = g9.MonthlyReturn(PERIOD, gstr1_status="submitted", gstr1_payload=_one(db)["payload"])
    out = g9.build_gstr9(financial_year="2025-26", gstin=GSTIN, months=[month])
    row = {r.code: r for t in ("4", "5") for r in out.tables[t]}
    assert (row["4G1"].txval, row["4G1"].camt) == (6_000_00, 150_00) and "no credit or debit note" in row["4G1"].note
    assert (row["5C1"].txval, row["5C1"].camt) == (10_000_00, 0)
    assert row["4N"].txval == 10_000_00, "4N holds 4G1 as the form's H does"
    assert row["5N"].txval == 4_000_00 + 10_000_00, "4N + 5M - 4G - 4G1: what the client itself supplied (12/2024-Central Tax)"


# ── what an invoice may say of itself ───────────────────────────────────────

@pytest.mark.parametrize("over,words", [
    (dict(kind=eco.PAYS_TAX, gstin=None), "Enter the e-commerce operator's GSTIN"),
    (dict(kind=eco.COLLECTS_TCS, gstin=APP), "fourteenth character is C"),
    (dict(kind=eco.PAYS_TAX, gstin=APP, tax_paise=500_00), "Set the line rates to 0%"),
    (dict(kind=eco.PAYS_TAX, gstin=APP, is_reverse_charge=True), "Only one of them can"),
    (dict(kind=eco.PAYS_TAX, gstin=APP, supply_type="exempt"), "must be Taxable"),
    (dict(kind=eco.CLIENT_IS_OPERATOR, gstin=None, supply_type="nil_rated"), "about a taxable service"),
    (dict(kind=eco.CLIENT_IS_OPERATOR, gstin="27AABCU9603R1ZZ"), "GSTIN"),
])
def test_a_contradiction_is_refused_in_words(over, words):
    assert words in (eco.problem(**over) or "")


@pytest.mark.parametrize("over", [
    dict(kind=None, gstin=None), dict(kind=eco.PAYS_TAX, gstin=APP), dict(kind=eco.COLLECTS_TCS, gstin=APP_TCS, tax_paise=1),
    dict(kind=eco.CLIENT_IS_OPERATOR, gstin=None, tax_paise=1), dict(kind=eco.CLIENT_IS_OPERATOR, gstin=KITCHEN, tax_paise=1)])
def test_what_agrees_with_itself_is_taken(over):
    assert eco.problem(**over) is None


def _new(no, kind=None, number=None, rate=5):
    return SalesInvoiceIn(client_id=CLIENT, customer_id="WALKIN", invoice_date="2025-06-10", invoice_no=no, ecommerce_supply=kind, ecommerce_gstin=number,
                          lines=[InvoiceLineIn(service_catalogue_id="SVC-1", description="Meals", quantity=1, rate_paise=1_000_00, gst_rate_percent=rate)])


def test_an_invoice_is_marked_changed_and_unmarked_while_it_is_a_draft(db):
    made = invoice_creation._create_invoice_core(_new("INV-1", "operator_pays_tax", APP.lower(), rate=0).model_dump(), CALLER)
    stored = lambda: next(r for r in db.rows("client_sales_invoices") if r["id"] == made["id"])   # noqa: E731
    assert (stored()["ecommerce_supply"], stored()["ecommerce_gstin"]) == (eco.PAYS_TAX, APP)
    with pytest.raises(HTTPException) as refused:
        si.update_invoice(made["id"], SalesInvoiceUpdateIn(ecommerce_supply="operator_collects_tcs"), CALLER)
    assert refused.value.status_code == 422 and "fourteenth" in refused.value.detail, "the stored GSTIN is judged against the new answer"
    si.update_invoice(made["id"], SalesInvoiceUpdateIn(ecommerce_supply="", ecommerce_gstin=""), CALLER)
    assert (stored()["ecommerce_supply"], stored()["ecommerce_gstin"]) == (None, None)


def test_creating_one_that_contradicts_itself_is_a_422(db):
    with pytest.raises(HTTPException) as refused:
        invoice_creation._create_invoice_core(_new("INV-2", "operator_pays_tax", APP, rate=5).model_dump(), CALLER)
    assert refused.value.status_code == 422 and "₹50.00 of GST" in refused.value.detail
    assert not db.rows("client_sales_invoices")


def test_the_types_at_the_door_are_the_modules_kinds():
    assert set(get_args(EcommerceSupply)) == set(eco.KINDS)


def test_a_note_with_tax_on_a_sale_the_operator_pays_the_tax_on_is_not_issued(db):
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    db.seed("client_sales_invoices", _invoice("S-2", 10_000_00))
    with pytest.raises(HTTPException) as refused:
        operator_supply_service.refuse_tax_the_operator_pays(db, _note("CN-1", 1_000_00, "S-1"))
    assert refused.value.status_code == 422 and "₹50.00" in refused.value.detail and "S-1" in refused.value.detail
    operator_supply_service.refuse_tax_the_operator_pays(db, _note("CN-2", 1_000_00, "S-1", rate=0))
    operator_supply_service.refuse_tax_the_operator_pays(db, _note("CN-3", 1_000_00, "S-2"))


@pytest.mark.parametrize("module", ["credit_notes", "sales_debit_notes"])
def test_both_note_doors_ask_before_they_post(module):
    text = seams.text(Path(__file__).resolve().parents[1] / "routers" / f"{module}.py")
    asked, posted = text.index("refuse_tax_the_operator_pays(db"), text.index("note_settlement_service.issue(")
    assert asked < posted


# ── what a person is told, and the other documents ──────────────────────────

def test_the_services_are_those_of_the_day():
    assert not eco.services_on("2017-06-30")
    assert any("restaurant" in s for s in eco.services_on("2022-01-01")) and not any("restaurant" in s for s in eco.services_on("2021-12-31"))
    assert any(s.startswith("local delivery") for s in eco.services_on("2026-10-31"))
    assert any("postal and courier" in s for s in eco.services_on("2026-11-01")) and not any(s.startswith("local delivery") for s in eco.services_on("2026-11-01"))


def test_the_editor_is_told_what_the_choice_means(db):
    ask = lambda **k: si.classification_notice(**{**dict(supply_type="taxable", invoice_type="Regular", place_of_supply="27", has_central_or_state_tax=False,   # noqa: E731
                                                        has_cess=False, ecommerce_supply=None, invoice_date="2025-06-10", has_tax=False, current_user=CALLER), **k})["data"]
    assert ask()["operator_notice"] is None
    assert "Table 14(b)" in ask(ecommerce_supply=eco.PAYS_TAX)["operator_notice"]
    assert "in cash" in ask(ecommerce_supply=eco.CLIENT_IS_OPERATOR, has_tax=True)["operator_notice"]
    assert "has to charge it" in ask(ecommerce_supply=eco.CLIENT_IS_OPERATOR)["operator_notice"]


def test_the_printed_invoice_says_who_pays_the_tax(monkeypatch):
    said: list = []
    real = invoice_pdf_service.Paragraph
    monkeypatch.setattr(invoice_pdf_service, "Paragraph", lambda text, *a, **k: said.append(text) or real(text, *a, **k))
    invoice = {"invoice_no": "S-1", "invoice_date": "2025-06-10", "lines": [], "taxable_amount_paise": 10_000_00, "total_paise": 10_000_00,
               "ecommerce_supply": eco.PAYS_TAX, "ecommerce_gstin": APP}
    invoice_pdf_service.build_sales_invoice_pdf(invoice, {"legal_name": "Kitchen", "gstin": KITCHEN}, {"name": "Walk-in"})
    assert f"Tax on this supply is payable by the e-commerce operator, GSTIN {APP}, under section 9(5) of the CGST Act." in said
    assert eco.printed_statement(None, None) is None and "not registered" in (eco.printed_statement(eco.CLIENT_IS_OPERATOR, None) or "")


def test_the_e_invoice_file_carries_a_tcs_operator_and_leaves_the_other_two_out():
    from domain.gst import irp_upload_file as rule
    from tests.test_the_portals_upload_file_is_its_own_shape_and_says_what_it_left_out import _sale
    taken = _sale(ecommerce_supply=eco.COLLECTS_TCS, ecommerce_gstin=APP_TCS)
    assert rule.entry(taken, taken.date)["TranDtls"]["EcmGstin"] == APP_TCS
    assert rule.entry(_sale(), taken.date)["TranDtls"]["EcmGstin"] is None
    left = _sale(ecommerce_supply=eco.PAYS_TAX, ecommerce_gstin=APP)
    assert any("section 9(5)" in p for p in rule.problems(left, left.date))


# ── the texts ───────────────────────────────────────────────────────────────

def test_the_words_are_the_circulars_and_the_forms():
    read = lambda name: " ".join((NOTICES / name).read_text(encoding="utf-8").split())   # noqa: E731
    assert "will report such supplies of restaurant services made through ECOs in Table 8 of GSTR-1 and Table 3.1 (c) of GSTR-3B" in read("circular-167-23-2021-gst.txt")
    assert "shall account such services in his aggregate turnover" in read("circular-167-23-2021-gst.txt")
    assert "only through electronic cash ledger" in read("circular-240-34-2024-gst.txt")
    assert "4N + 5M" in read("12-2024-central-tax.txt") and "4G1" in read("12-2024-central-tax.txt")


# ── the walk-through of GSTR-3B ───────────────────────────────────────────────

def test_the_gstr3b_walk_through_shows_table_3_1_1_and_its_cash_and_neither_where_there_is_none():
    from tests import test_filing_demo_gstr3b as demo

    working = demo._working_with_cash(0)
    plain = demo._build(demo._db(summary_json=working))
    assert not [s for s in plain["stages"] if str(s.get("title") or "").startswith("Table 3.1.1")]

    through = {**working, "operator_3_1_1": {
        "as_operator": {"taxable_value_paise": 2_00_000_00, "igst_paise": 0, "cgst_paise": 5_000_00, "sgst_paise": 5_000_00, "cess_paise": 0},
        "through_operator_paise": 75_000_00}}
    through["net_payable"] = {**through["net_payable"], "operator_cash_paise": 10_000_00}
    shown = demo._build(demo._db(summary_json=through))
    rows = [demo._cells(r) for r in demo._stage(shown, "Table 3.1.1")["rows"]]
    assert [r[1:] for r in rows] == [[2_00_000_00, 0, 5_000_00, 5_000_00], [75_000_00, "—", "—", "—"]]
    pay = demo._stage(shown, "Table 6.1")
    row = next(demo._cells(r) for r in pay["rows"] if "e-commerce operator" in str(r[0].get("text")))
    assert row[1:] == [10_000_00, "—", "—", 10_000_00]
    before = demo._cells(demo._stage(plain, "Table 6.1")["footer"])[4]
    assert demo._cells(pay["footer"])[4] == before + 10_000_00
