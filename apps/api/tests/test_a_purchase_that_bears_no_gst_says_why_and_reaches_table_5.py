"""POST-A-059, POST-A-064: GSTR-3B Table 5 and row 4(D)(2) are filled from what the books and the GSTR-2B say, and what is missing is named.

Both rows were nil on every return. A purchase bill's line at 0% said nothing about why, and the credit a 2B marks as not available was
stored and read by nothing on the return.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.gst import inward_untaxed as rule

API = Path(__file__).resolve().parents[1]
FORM = API.parents[1] / "docs" / "compliance" / "sources" / "gst-notifications" / "FORM-GSTR-3B-cbic-forms-page-copy.txt"
FIRM, CLIENT, GSTIN = "FIRM-U", "CLI", "27AAAAA0000A1Z2"
CALLER = {"firm_id": FIRM, "id": "u", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}


# ── the rule ─────────────────────────────────────────────────────────────────

def test_the_two_rows_are_the_forms_own():
    form = " ".join(FORM.read_text().split())
    assert "From a supplier under composition scheme, Exempt and Nil" in form and "Non-GST supply" in form


def test_each_kind_lands_in_its_row_and_its_side():
    t = rule.table_5([rule.UntaxedLine(100, "exempt", False, "A"), rule.UntaxedLine(20, "nil_rated", True, "A"),
                      rule.UntaxedLine(3, "composition", False, "B"), rule.UntaxedLine(7, "non_gst", True, "C"),
                      rule.UntaxedLine(9, "non_gst", False, "C")])
    assert (t.gst_intra_paise, t.gst_inter_paise, t.non_gst_inter_paise, t.non_gst_intra_paise) == (103, 20, 7, 9)
    assert t.total_paise == 139 and t.unsaid_paise == 0 and t.unsaid_documents == []


def test_a_line_that_says_nothing_is_in_no_row_and_its_bill_is_named_once():
    t = rule.table_5([rule.UntaxedLine(100, None, False, "A"), rule.UntaxedLine(50, None, True, "A"), rule.UntaxedLine(1, "other", True, "B")])
    assert t.total_paise == 0 and t.unsaid_paise == 151 and t.unsaid_documents == ["A", "B"]


@pytest.mark.parametrize("kinds, taken", [([], None), (["exempt"], "exempt"), (["exempt", "exempt"], "exempt"), (["exempt", "non_gst"], None),
                                          (["exempt", None], None), ([None], None)])
def test_a_note_takes_its_bills_kind_only_where_the_bill_has_one(kinds, taken):
    assert rule.kind_of_a_note(kinds) == taken


def test_a_line_that_charges_gst_cannot_say_it_bears_none():
    from pydantic import ValidationError
    from models.invoices import PurchaseBillLineIn
    from routers.recurring_purchase_bills import RecurringBillLineIn
    line = {"description": "x", "quantity": 1, "rate_paise": 100, "service_catalogue_id": "s"}
    for model in (PurchaseBillLineIn, RecurringBillLineIn):
        assert model(**line, gst_rate_percent=0, untaxed_kind="exempt").untaxed_kind == "exempt"
        assert model(**line, gst_rate_percent=0, untaxed_kind="").untaxed_kind is None
        for rate, kind in ((18, "exempt"), (0, "free")):
            with pytest.raises(ValidationError):
                model(**line, gst_rate_percent=rate, untaxed_kind=kind)


def test_the_screens_list_is_the_servers():
    web = (API.parent / "web" / "lib" / "purchases" / "untaxedKinds.ts").read_text()
    assert dict(re.findall(r'\{ code: "(\w+)", label: "([^"]+)" \}', web)) == rule.LABELS
    sql = next(p for p in (API / "migrations").glob("859_*.sql") if not p.name.endswith("_rollback.sql")).read_text()
    assert set(re.findall(r"'(\w+)'", re.search(r"untaxed_kind IN \(([^)]*)\)", sql).group(1))) == rule.KINDS


# ── the return, from the books ───────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    import routers.purchase_bills as pb
    import services.draft_document_lines as ddl
    import services.gst_return_service as grs
    from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e
    d = FakeDB()
    wire_e2e(monkeypatch, d, [pb, grs, ddl])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "financial_year_start": "2025-04-01", "state_code": "27"})
    d.seed("vendors", {"id": "HERE", "firm_id": FIRM, "client_id": CLIENT, "vendor_name": "Farm", "state_code": "27"})
    d.seed("vendors", {"id": "ABROAD", "firm_id": FIRM, "client_id": CLIENT, "vendor_name": "GmbH", "residential_status": "non_resident"})
    seed_standard_coa(d, FIRM, CLIENT)
    return d


def _bill(db, no, lines, *, vendor="HERE", inter=False, rcm=False, on="2026-03-05", status="received"):
    taxable = sum(v for v, *_ in lines)
    db.seed("purchase_bills", {
        "id": no, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": vendor, "bill_no": no, "bill_date": on, "status": status,
        "taxable_amount_paise": taxable, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0, "total_paise": taxable,
        "is_interstate": inter, "is_reverse_charge": rcm, "deleted_at": None})
    for i, (value, kind, rate) in enumerate(lines):
        db.seed("purchase_bill_lines", {"id": f"{no}-{i}", "bill_id": no, "hsn_sac": "1006", "gst_rate_bps": rate, "cess_paise": 0,
                                        "taxable_amount_paise": value, "untaxed_kind": kind})


def _note(db, table, no, value, *, bill=None, vendor="HERE"):
    number, day, lines, fk = (("debit_note_no", "debit_note_date", "debit_note_lines", "debit_note_id") if table == "debit_notes" else
                              ("credit_note_no", "credit_note_date", "purchase_credit_note_lines", "credit_note_id"))
    db.seed(table, {"id": no, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": vendor, "purchase_bill_id": bill, number: no,
                    day: "2026-03-20", "status": "issued", "taxable_amount_paise": value, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0,
                    "cess_paise": 0, "total_paise": value, "is_interstate": False, "is_reverse_charge": False, "deleted_at": None})
    db.seed(lines, {"id": f"{no}-0", fk: no, "gst_rate_bps": 0, "taxable_amount_paise": value})


def _built(db):
    import services.gst_return_service as grs
    return grs.gstr3b_from_books(db, FIRM, CLIENT, "032026", GSTIN)


def _table_5(built):
    return {r["ty"]: (r["inter"], r["intra"]) for r in built["payload"]["inward_sup"]["isup_details"]}


def _named(built, row):
    return [g["reason"] for g in built["undeclarable_rows"] if g["row"] == row]


def test_the_return_declares_what_the_bills_say_and_no_other_figure_moves(db):
    before = _built(db)
    _bill(db, "B-1", [(100_000, "exempt", 0), (50_000, "nil_rated", 0), (900_000, None, 1800)])
    _bill(db, "B-2", [(30_000, "composition", 0)], inter=True)
    _bill(db, "B-3", [(70_000, "non_gst", 0)])
    after = _built(db)
    assert _table_5(after) == {"GST": (300, 1500), "NONGST": (0, 700)}
    assert _named(after, "5") == []
    assert after["inward_untaxed"]["composition_exempt_nil_intra_paise"] == 150_000
    for key in ("tax_liability_paise", "itc_claimed_paise", "cash_payable_paise"):
        assert after[key] == before[key]


def test_a_bill_that_does_not_say_is_named_with_its_value_and_not_declared(db):
    _bill(db, "B-1", [(1_25_000_00, None, 0)])
    built = _built(db)
    assert _table_5(built) == {"GST": (0, 0), "NONGST": (0, 0)}
    (reason,) = _named(built, "5")
    assert "₹1,25,000.00" in reason and "B-1" in reason and "0% line" in reason


def test_reverse_charge_a_supplier_abroad_another_month_and_a_draft_are_not_untaxed_purchases(db):
    _bill(db, "RCM", [(10_000, "exempt", 0)], rcm=True)
    _bill(db, "IMPORT", [(10_000, None, 0)], vendor="ABROAD")
    _bill(db, "APRIL", [(10_000, "exempt", 0)], on="2026-04-02")
    _bill(db, "DRAFT", [(10_000, "exempt", 0)], status="draft")
    built = _built(db)
    assert _table_5(built) == {"GST": (0, 0), "NONGST": (0, 0)} and _named(built, "5") == []


def test_a_purchase_return_takes_back_what_its_bill_put_in_and_a_price_increase_adds(db):
    _bill(db, "B-1", [(100_000, "exempt", 0)])
    _note(db, "debit_notes", "DN-1", 40_000, bill="B-1")
    _note(db, "purchase_credit_notes", "CN-1", 5_000, bill="B-1")
    assert _table_5(_built(db))["GST"] == (0, 650)


def test_a_note_against_no_bill_or_a_bill_of_two_kinds_is_named(db):
    _bill(db, "B-1", [(100_000, "exempt", 0), (100_000, "non_gst", 0)])
    _note(db, "debit_notes", "DN-1", 40_000, bill="B-1")
    _note(db, "debit_notes", "DN-2", 10_000)
    built = _built(db)
    assert _table_5(built) == {"GST": (0, 1000), "NONGST": (0, 1000)}
    (reason,) = _named(built, "5")
    assert "DN-1, DN-2" in reason and "minus ₹500.00" in reason


def test_more_returned_than_bought_leaves_the_cell_nil_and_says_so(db):
    _bill(db, "OLD", [(100_000, "exempt", 0)], on="2026-02-05")
    _note(db, "debit_notes", "DN-1", 40_000, bill="OLD")
    built = _built(db)
    assert _table_5(built)["GST"] == (0, 0)
    (reason,) = _named(built, "5")
    assert "left nil" in reason


# ── a received bill can be answered, and a filed month cannot ────────────────

def test_a_received_bill_takes_the_answer_and_keeps_what_it_said_before(db):
    import routers.purchase_bills as pb
    from models.invoices import PurchaseBillUpdateIn
    _bill(db, "B-1", [(100_000, None, 0), (100_000, None, 1800)])
    pb.update_purchase_bill("B-1", PurchaseBillUpdateIn(line_untaxed_kinds={"B-1-0": "exempt"}), current_user=CALLER)
    line = next(r for r in db.rows("purchase_bill_lines") if r["id"] == "B-1-0")
    assert line["untaxed_kind"] == "exempt" and line["taxable_amount_paise"] == 100_000
    pb.update_purchase_bill("B-1", PurchaseBillUpdateIn(line_untaxed_kinds={"B-1-0": None}), current_user=CALLER)
    assert line["untaxed_kind"] is None
    logged = [r for r in db.rows("audit_log") if "line_untaxed_kinds" in str(r.get("new_data") or r.get("new_value") or r)]
    assert len(logged) == 2, "each change is recorded with what it replaced"
    for line_id, kind, code in (("B-1-1", "exempt", 422), ("B-1-0", "free", 422), ("SOMEBODY-ELSES", "exempt", 404)):
        with pytest.raises(HTTPException) as refused:
            pb.update_purchase_bill("B-1", PurchaseBillUpdateIn(line_untaxed_kinds={line_id: kind}), current_user=CALLER)
        assert refused.value.status_code == code


# ── row 4(D)(2) ──────────────────────────────────────────────────────────────

def _two_b(db, no, *, avail="N", kind="invoice", cgst=900, amended=False, period="032026"):
    db.seed("gstr2a_records", {
        "id": no, "firm_id": FIRM, "client_id": CLIENT, "return_period": period, "section": "b2b", "document_type": kind, "invoice_number": no,
        "taxable_value_paise": 10_000, "igst_paise": 0, "cgst_paise": cgst, "sgst_paise": cgst, "cess_paise": 0, "itc_available": avail,
        "itc_unavailable_reason_code": "C" if avail == "N" else "", "is_amendment": amended, "registration_gstin": GSTIN,
        "purchase_bill_id": None, "match_status": "missing_in_books"})


def _reconciled(db, period="032026"):
    db.seed("gstr2b_reconciliations", {"id": f"H-{period}", "firm_id": FIRM, "client_id": CLIENT, "return_period": period, "gstin": GSTIN,
                                       "reconciled_at": "2026-04-15T06:00:00+00:00"})


def _barred(built):
    return next(r for r in built["payload"]["itc_elg"]["itc_inelg"] if r["ty"] == "OTH")


def test_the_credit_a_2b_bars_is_declared_in_4d2_and_in_no_other_row(db):
    _reconciled(db)
    without = _built(db)
    _two_b(db, "LATE", cgst=90_000)
    _two_b(db, "DN", kind="debit_note", cgst=10_000)
    _two_b(db, "CN", kind="credit_note", cgst=-50_000)
    _two_b(db, "FINE", avail="Y", cgst=70_000)
    built = _built(db)
    assert (_barred(built)["camt"], _barred(built)["samt"], _barred(built)["iamt"]) == (1000, 1000, 0)
    assert built["itc_barred"] == {"igst_paise": 0, "cgst_paise": 100_000, "sgst_paise": 100_000, "cess_paise": 0}
    assert _named(built, "4(D)(2)") == []
    for table in ("itc_avl", "itc_rev", "itc_net"):
        assert built["payload"]["itc_elg"][table] == without["payload"]["itc_elg"][table]


def test_a_month_with_no_2b_reconciled_is_named_and_an_amended_document_is_left_out_and_said(db):
    (reason,) = _named(_built(db), "4(D)(2)")
    assert "03/2026" in reason and "GSTR-2B" in reason
    _reconciled(db)
    _two_b(db, "AMENDED", cgst=90_000, amended=True)
    built = _built(db)
    assert _barred(built)["camt"] == 0
    (reason,) = _named(built, "4(D)(2)")
    assert "1 amended document" in reason
