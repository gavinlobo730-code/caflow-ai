"""A payment no tax was deducted from is on the residents' statement where a certificate or a declaration says why (POST-A-940).

WHAT WAS WRONG
    The statement built from the books read only the bills and advances with tax above nil. Rule 31A(4)(v) to (vii) of the 1962 Rules, and rule 211(4)
    with section 393(4), Table Sl. No. 8, for the 2025 Act, put on it the payments nothing was deducted from because of a certificate for no deduction
    (letter A), a transporter's declaration (T) and the payee's own declaration (B). None was on it, on the keying figures or in the file, and nothing
    recorded a transporter's declaration at all.

WHAT THIS HOLDS
    * the letters and the sections each may stand on are the published formats' own;
    * a reason is what was recorded: a certificate on the document, or a declaration of the payee's PAN, for the year, received by the day of the payment;
    * a payment with neither is not there, a section the declaration does not reach is named, and so is tax deducted although a declaration was held;
    * the row is on the statement, under a nil challan on the keying figures, and in the file with its letter and its number;
    * the totals of tax and the tie-out with the ledger are what they were.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.tds_workspace as TW
from core.auth import get_current_user
from domain.tds import nothing_deducted as rule
from domain.tds.statement_file import formats, writer
from services import no_deduction_declaration_service as register
from services.tds_return_service import tds_26q_from_books
from tests.e2e_harness import FakeDB
from tests import stores

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
F, C = "F1", "C1"
ITS_CLIENTS = {F: [C]}
TRANSPORTER, DEPOSITOR = "AAGPT7788R", "ABCPD1234F"


@pytest.fixture(autouse=True)
def _empty_register():
    stores.NO_DEDUCTION_DECLARATIONS.clear()
    yield
    stores.NO_DEDUCTION_DECLARATIONS.clear()


def _declare(form, pan, *, fy="2025-26", on=date(2025, 4, 5), number=None, name="A Payee"):
    return register.record(F, C, "u1", dict(declarant_name=name, declarant_pan=pan, form=form, financial_year=fy, received_on=on, manner="paper",
                                            identification_number=number))


def _vendor(db, vid, name, pan, section):
    db.seed("vendors", {"id": vid, "firm_id": F, "client_id": C, "name": name, "pan": pan, "residential_status": "resident", "tds_section": section})


def _bill(db, bid, vendor, *, day="2025-05-10", taxable=1_00_000_00, tds=0, section=None, certificate=None, **kw):
    db.seed("purchase_bills", {"id": bid, "firm_id": F, "client_id": C, "vendor_id": vendor, "bill_no": bid, "bill_date": day, "status": "received",
                               "taxable_amount_paise": taxable, "total_paise": taxable, "tds_paise": tds, "tds_rate_bps": 0, "tds_section": section,
                               "tds_certificate_no": certificate, "journal_entry_id": None, **kw})


def _build(db, fy="2025-26", quarter="Q1"):
    return tds_26q_from_books(db, F, C, fy, quarter, "MUMP12345A", "Client Pvt Ltd", "AAACC1111C", "Mumbai")


def _rows(out):
    return {d["nature_of_payment"].split("Bill ")[-1]: d for d in out["deductees"]}


# ── the letters are the formats' own ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_letters_and_the_sections_they_stand_on_are_the_published_formats():
    old = (SOURCES / "protean" / "file_format_26q_regular_q1_to_q4_version_7.8_27052025_201011.xls.txt").read_text(encoding="utf-8")
    new = (SOURCES / "protean" / "form-number-140---26q---q1-to-q4_22072026.xlsx.txt").read_text(encoding="utf-8")
    said = next(line for line in old.splitlines() if "declaration under section 197A" in line or "197A" in line and "| B |" in f"| {line} |")
    for section in ("193", "194", "194A", "194D", "194DA", "194EE", "194I", "194K", "192A"):
        assert section in rule.DECLARATION_REACHES and re.search(re.escape(section), said), (section, said)
    assert re.search(r"T \| 393\(1\) \[Table: Sl\. No\. 6\(i\)\.D\(a\)\] \| 1023 \| No deduction is on account of deductee/payee being transporter", new)
    assert "No deduction is on account of declaration under section 393(6)" in new and "certificate under section 395(1)" in new


def test_the_rules_put_these_payments_on_the_statement():
    old = " ".join((SOURCES / "income-tax" / "income-tax-rules-1962-part-4.txt").read_text(encoding="utf-8").split())
    new = " ".join((SOURCES / "income-tax" / "income-tax-rules-2026-pages-201-300.txt").read_text(encoding="utf-8").split())
    act = " ".join((SOURCES / "income-tax" / "ita-1961-pages-0701-0800.txt").read_text(encoding="utf-8").split())
    assert "tax was not deducted in view of the compliance of provisions of sub-section (6) of section 194C by the payee" in old
    assert "tax was not deducted in view of the issue of certificate of no deduction of tax under section 197" in old
    assert "regardless of the fact that no tax has been deducted in the said quarter" in new
    assert "where such contractor owns ten or less goods carriages at any time during the previous year and furnishes a declaration to that effect" in act


# ── what is carried, and what is not ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def books():
    db = FakeDB()
    _vendor(db, "v1", "Sharma Roadlines", TRANSPORTER, "194C")
    _vendor(db, "v2", "Kiran Deshpande", DEPOSITOR, "194A")
    _vendor(db, "v3", "Certified Consultants", "AAACC5555L", "194J(b)")
    _vendor(db, "v4", "Nobody Said", "AAACN4444K", "194C")
    _declare("TRANSPORTER", TRANSPORTER, name="Sharma Roadlines")
    _declare("15G", DEPOSITOR, number="G123456789", name="Kiran Deshpande")
    _bill(db, "ROAD", "v1", taxable=4_00_000_00)
    _bill(db, "INT", "v2", taxable=60_000_00, section="194A")
    _bill(db, "CERT", "v3", taxable=2_00_000_00, section="194J(b)", certificate="1234567AB8")
    _bill(db, "SMALL", "v4", taxable=9_000_00, section="194C")
    return db


def test_each_reason_has_its_letter_and_a_payment_nobody_explained_is_not_there(books):
    out = _build(books)
    rows = _rows(out)
    assert {k: (d["remark_flag"], d["section_1961"], d["tds_deducted_paise"]) for k, d in rows.items()} == {
        "ROAD": ("T", "194C", 0), "INT": ("B", "194A", 0), "CERT": ("A", "194J(b)", 0)}
    assert rows["ROAD"]["nothing_deducted_because"] == "No tax deducted: a transporter's declaration received on 05 Apr 2025."
    assert rows["INT"]["declaration_number"] == "G123456789" and rows["ROAD"]["declaration_number"] is None
    assert out["nothing_deducted"]["count"] == 3 and out["nothing_deducted"]["payment_paise"] == 6_60_000_00
    assert "₹6,60,000.00" in out["nothing_deducted"]["sentence"] and "only below its section's limit is not" in out["nothing_deducted"]["sentence"]
    assert out["total_tds_deducted_paise"] == 0 and out["reconciliation"]["books_paise"] == 0 and out["validation_errors"] == []


def test_the_keying_figures_put_them_under_a_nil_challan_and_ask_nobody_to_find_one(books):
    sheet = _build(books)["keying_sheet"]
    nil = [s for s in sheet["challan_sections"] if s.get("nil_challan")]
    assert len(nil) == 1 and len(nil[0]["deductees"]) == 3 and sheet["unmatched_deductees"] == []
    assert not [g for g in sheet["gaps"] if "matching challan" in g or "'Remarks' column" in g]


def test_a_payment_before_the_declaration_was_received_or_after_it_was_withdrawn_is_not_carried():
    db = FakeDB()
    _vendor(db, "v1", "Sharma Roadlines", TRANSPORTER, "194C")
    made = _declare("TRANSPORTER", TRANSPORTER, on=date(2025, 5, 1))
    _bill(db, "BEFORE", "v1", day="2025-04-30")
    _bill(db, "ON", "v1", day="2025-05-01")
    assert set(_rows(_build(db))) == {"ON"}
    register.withdraw(F, C, made["id"])
    assert _build(db)["deductees"] == []


def test_a_declaration_is_for_its_own_year():
    db = FakeDB()
    _vendor(db, "v1", "Sharma Roadlines", TRANSPORTER, "194C")
    _declare("TRANSPORTER", TRANSPORTER)
    _bill(db, "NEXT", "v1", day="2026-05-10")
    assert _build(db, fy="2026-27")["deductees"] == []


def test_a_section_the_declaration_does_not_reach_and_a_missing_section_are_named():
    db = FakeDB()
    _vendor(db, "v1", "Sharma Roadlines", TRANSPORTER, "194J(b)")
    _vendor(db, "v2", "Kiran Deshpande", DEPOSITOR, None)
    _declare("TRANSPORTER", TRANSPORTER)
    _declare("15G", DEPOSITOR)
    _bill(db, "FEE", "v1", taxable=70_000_00)
    _bill(db, "INT", "v2", taxable=60_000_00)
    out = _build(db)
    said = " ".join(out["statutory_gaps"])
    assert out["deductees"] == []
    assert "Sharma Roadlines gave a transporter's declaration and was paid ₹70,000.00 under section 194J(b)" in said
    assert "Kiran Deshpande gave a declaration and was paid ₹60,000.00" in said and "names no TDS section" in said


def test_tax_deducted_although_a_declaration_was_held_is_said_and_stays_on_the_statement():
    db = FakeDB()
    _vendor(db, "v1", "Sharma Roadlines", TRANSPORTER, "194C")
    _declare("TRANSPORTER", TRANSPORTER)
    _bill(db, "TAXED", "v1", taxable=1_00_000_00, tds=1_000_00, section="194C")
    out = _build(db)
    assert out["total_tds_deducted_paise"] == 1_000_00 and out["deductees"][0]["remark_flag"] is None
    assert any("₹1,000.00 of tax was deducted from Sharma Roadlines although a transporter's declaration had been received from it on 05 Apr 2025" in g
               for g in out["statutory_gaps"])


def test_an_advance_already_reported_is_not_reported_again_by_its_bill(books):
    _bill(books, "AFTER", "v1", taxable=1_00_000_00, tds_advance_adjusted_paise=40_000_00)
    assert _rows(_build(books))["AFTER"]["payment_amount_paise"] == 60_000_00


def test_a_non_residents_untaxed_payment_is_left_to_its_own_statement():
    db = FakeDB()
    db.seed("vendors", {"id": "v1", "firm_id": F, "client_id": C, "name": "Overseas Lines", "pan": TRANSPORTER, "residential_status": "non_resident",
                        "tds_section": "194C"})
    _declare("TRANSPORTER", TRANSPORTER)
    _bill(db, "OUT", "v1")
    assert _build(db)["deductees"] == []


def test_a_typed_payment_with_a_reason_is_carried_and_one_without_is_not():
    db = FakeDB()
    _declare("TRANSPORTER", TRANSPORTER)
    for rid, pan in (("t1", TRANSPORTER), ("t2", "AAACN4444K")):
        db.seed("tds_deductions", {"id": rid, "firm_id": F, "client_id": C, "deductee_name": rid, "deductee_pan": pan, "section": "194C",
                                   "transaction_date": "2025-05-10", "payment_amount_paise": 50_000_00, "tds_paise": 0, "tds_rate_pct": 0,
                                   "is_lower_deduction": False, "lower_deduction_cert": None, "nature_of_payment": None, "vendor_id": None,
                                   "return_type": "26Q", "purchase_bill_id": None, "purchase_payment_id": None})
    out = _build(db)
    assert [(d["deductee_name"], d["remark_flag"]) for d in out["deductees"]] == [("t1", "T")]
    assert out["typed_on_statement"]["count"] == 0


# ── the file ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _payee_record(fy, d):
    layout = writer.layout_for(fy)
    row = writer._rows_of(d)[0]
    return layout, writer._payee(layout, row, line=4, challan_no=1, row_no=1, reference=1)


@pytest.mark.parametrize("fy,number,at", [("2025-26", "G123456789", 34), ("2026-27", "D000000001202627MUMN12345A", 31)])
def test_the_file_carries_the_letter_and_the_declarations_number(fy, number, at):
    d = {"deductee_name": "Kiran Deshpande", "deductee_pan": DEPOSITOR, "section_1961": "194A", "payment_code": "1021", "payment_date": "2026-05-10",
         "payment_amount_paise": 60_000_00, "tds_rate_pct": 0, "tds_deducted_paise": 0, "tds_deposited_paise": 0, "deposited_by": [], "remark_flag": "B",
         "declaration_number": number}
    layout, record = _payee_record(fy, d)
    flag_at = 32 if layout is formats.ACT_2025 else 30
    assert record[flag_at - 1] == "B" and record[at - 1] == number
    _, other = _payee_record(fy, {**d, "declaration_number": "PAPER/7"})
    assert other[at - 1] == ""


def test_the_file_says_what_would_bring_one_in_only_where_it_carries_none():
    assert writer._notes(formats.ACT_1961, [{"deductee_name": "A", "deductee_pan": DEPOSITOR, "remark_flag": "T"}], []) == []
    assert "or a transporter's" in writer._notes(formats.ACT_1961, [{"deductee_name": "A", "deductee_pan": DEPOSITOR}], [])[0]


# ── the register ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(TW.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": F, "role": "Partner", "email": "p@f1.test", "auth_user_id": "a1"}
    return TestClient(app)


BODY = dict(client_id=C, declarant_name="Sharma Roadlines", declarant_pan=TRANSPORTER, form="TRANSPORTER", received_on="2025-04-05", manner="paper")


@pytest.mark.parametrize("fy,law", [("2025-26", "section 194C(6)"), ("2026-27", "section 393(4), Table Sl. No. 8")])
def test_a_transporters_declaration_has_no_number_no_copy_and_no_limit(api, fy, law):
    made = api.post("/api/tds-workspace/declarations", json={**BODY, "financial_year": fy, "received_on": f"{fy[:4]}-04-05", "declared_amount_paise": 5}).json()["data"]
    assert made["copy_due_on"] is None and made["copy_overdue"] is False and made["identification_number"] is None
    assert made["limit_applies"] is None and law in made["limit_sentence"] and "ten or fewer goods carriages" in made["limit_sentence"]
    assert made["declared_amount_paise"] is None, "a transporter declares no income, so none is kept"
    numbered = api.post("/api/tds-workspace/declarations", json={**BODY, "financial_year": fy, "received_on": f"{fy[:4]}-04-05", "identification_number": "X1"})
    assert numbered.status_code == 422 and "has no identification number" in str(numbered.json()["detail"])
