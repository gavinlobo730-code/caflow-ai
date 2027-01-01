"""A saved computation of income and tax prints as the sheet a client approves (POST-A-068).

WHAT WAS MISSING
    A computation was saved, reviewed and pinned to a return, and could be read on a screen only: a CA who wanted the client's approval typed it again.

WHAT THIS HOLDS
    * the sheet is drawn from the saved answer of the REAL engine, for a person under each regime, a company at the minimum tax and an LLP with a
      refund, and every total on it is the engine's own;
    * a computation whose figures do not add up is refused in words, never printed, and so is one saved without its working;
    * a version nobody has reviewed says so on the page; a nil line is left out and a nil answer is not;
    * the section numbers and the name of the year follow the year's own Act;
    * a warning the engine writes to the CA is counted on the client's page and not repeated there;
    * the PDF and the spreadsheet are both made; and the route gives a caller only a computation of a client they may see.
"""
from __future__ import annotations

import copy
import io

import pytest

from domain.reporting import computation_sheet as sheet
from domain.reporting.export_document import EMPHASIS, ExportRefused
from models.income_tax_requests import ComputeITRRequest
from routers.income_tax import compute_itr
from services import report_pdf_service, report_xlsx_service
from tests import seams

PARTNER = {"firm_id": "f", "id": "u1", "role": "Partner"}
L = 1_00_000_00     # one lakh, in paise


def _saved(status="draft", version=2, **req):
    body = {"entity_type": "Individual", "fy": "2025-26", **req}
    answer = compute_itr(ComputeITRRequest(**body), current_user=PARTNER)["data"]
    return {"financial_year": body["fy"], "version": version, "status": status, "created_at": "2026-07-01T20:00:00+00:00", "computation_json": answer}


CASES = {
    "old regime": dict(use_new_regime=False, gross_salary_paise=18 * L, house_property_income_paise=-2 * L, other_income_paise=40_000_00,
                       s80c={"ppf_paise": 1 * L}, savings_interest_80tta_paise=9_000_00, other_deductions_paise=12_345_67, tds_deducted_paise=2 * L),
    "new regime with gains": dict(use_new_regime=True, gross_salary_paise=6 * L, capital_gains_stcg_paise=3 * L, capital_gains_ltcg_paise=5 * L),
    "above fifty lakh": dict(use_new_regime=True, gross_salary_paise=75 * L, capital_gains_ltcg_other_paise=20 * L, advance_tax_paid_paise=10 * L),
    "a business loss": dict(use_new_regime=False, business_income_paise=-3 * L, other_income_paise=9 * L),
    "company at the minimum tax": dict(entity_type="Private Limited", company_regime="normal", fy="2026-27", business_income_paise=50 * L, book_profit_paise=600 * L),
    "llp with a refund": dict(entity_type="LLP", business_income_paise=50 * L, tds_deducted_paise=20 * L),
    # Until POST-A-962 this one could not be printed: the deductions come off the Rs 50,000 alone, and the sheet took them off the gain too.
    "deductions above the income beside a gain": dict(use_new_regime=False, other_income_paise=50_000_00, capital_gains_stcg_paise=10 * L, s80c={"ppf_paise": 1 * L}),
    "a firm's gains": dict(entity_type="Partnership", business_income_paise=50 * L, capital_gains_stcg_paise=10 * L, capital_gains_ltcg_other_paise=20 * L),
    "a company registered as a charity": dict(entity_type="Private Limited", company_regime="normal", company_is_registered_charity=True, trust_income_paise=10 * L,
                                              specified_income_115bbi_paise=4 * L, other_income_paise=2 * L),
}


def _figures(doc):
    return {row.cells[0]: row.cells[1] for table in doc.tables for row in table.rows}


@pytest.mark.parametrize("name", CASES)
def test_the_sheet_carries_the_engines_own_totals(name):
    saved = _saved(**CASES[name])
    c, got = saved["computation_json"], _figures(sheet.document(saved))
    assert got["Gross total income"] == c["income"]["gross_total_paise"] and got["Total income"] == c["income"]["taxable_income_paise"]
    assert got["Tax for the year"] == c["tax"]["total_tax_paise"]
    net = c["payable"]["net_payable_paise"]
    assert got["Refund due" if net < 0 else "Left to pay, before interest and any late fee"] == abs(net)


@pytest.mark.parametrize("name", CASES)
def test_the_income_lines_add_up_to_the_totals_drawn(name):
    income = sheet.document(_saved(**CASES[name])).tables[0]
    running, checked = 0, 0
    for row in income.rows:
        if row.style == EMPHASIS:
            assert running == row.cells[1], (name, row)
            running, checked = row.cells[1], checked + 1
        else:
            running += row.cells[1]
    assert checked == 2


def test_an_unreviewed_version_says_so_and_a_nil_line_is_left_out():
    doc = sheet.document(_saved(**CASES["llp with a refund"]))
    assert ("Computation", "Version 2, a draft nobody has reviewed yet") in doc.meta and dict(doc.meta)["Saved"] == "02 Jul 2026"    # the Indian day
    assert ("Computation", "Version 2, reviewed") in sheet.document(_saved(status="reviewed", **CASES["llp with a refund"])).meta
    got = _figures(doc)
    assert "Surcharge" not in got and "Income from salary (after the standard deduction)" not in got and "Refund due" in got
    assert any("nothing is filed" in n for n in doc.notes) and doc.made_from == "Drawn from version 2 of the computation as it was saved"


def test_the_year_and_the_sections_are_named_by_the_years_own_act():
    old = sheet.document(_saved(**CASES["old regime"]))
    new = sheet.document(_saved(**{**CASES["old regime"], "fy": "2026-27"}))
    assert old.period == "Financial year 2025-26 (assessment year 2026-27)" and new.period == "Financial year 2026-27 (tax year 2026-27)"
    assert any(k.endswith("(§80C)") for k in _figures(old)) and any("Income-tax Act 2025 §123" in k for k in _figures(new))


@pytest.mark.parametrize("path, said", [(("income", "taxable_income_paise"), "total income"), (("income", "gross_total_paise"), "income"),
                                        (("tax", "cess_paise"), "tax"), (("payable", "net_payable_paise"), "tax payable")])
def test_a_computation_that_does_not_add_up_is_refused(path, said):
    saved = copy.deepcopy(_saved(**CASES["old regime"]))
    saved["computation_json"][path[0]][path[1]] += 100
    with pytest.raises(ExportRefused, match=f"{said} does not add up"):
        sheet.document(saved)


def test_what_the_engine_tells_the_ca_is_counted_and_not_repeated_to_the_client():
    saved = _saved(**CASES["old regime"])
    warnings = saved["computation_json"]["warnings"]
    notes = sheet.document(saved).notes
    assert warnings and not set(warnings) & set(notes) and any(f"has {len(warnings)} point" in n for n in notes)


def test_a_company_at_the_minimum_tax_is_told_which_tax_it_is():
    got = _figures(sheet.document(_saved(**CASES["company at the minimum tax"])))
    assert "Tax on total income" not in got and "The minimum tax, before surcharge and cess" in got


@pytest.mark.parametrize("body", [None, {}, {"income": {}}, "x"])
def test_a_computation_saved_without_its_working_is_refused_in_words(body):
    with pytest.raises(ExportRefused, match="saved without its working"):
        sheet.document({"financial_year": "2025-26", "computation_json": body})


@pytest.mark.parametrize("name", CASES)
def test_both_files_are_made(name):
    from openpyxl import load_workbook
    doc = sheet.document(_saved(**CASES[name]))
    pdf = report_pdf_service.build_report_pdf(doc, holder={"legal_name": "A Client"}, firm={"name": "Demo & Co"}, generated_on="2026-07-02")
    assert pdf.startswith(b"%PDF")
    book = load_workbook(io.BytesIO(report_xlsx_service.build_report_xlsx(doc, holder={"legal_name": "A Client"}, firm={"name": "Demo & Co"}, generated_on="2026-07-02")))
    assert any("Total income" == cell.value for ws in book for row in ws.iter_rows() for cell in row)


def test_the_route_gives_only_a_computation_of_a_client_the_caller_may_see(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from core import db_provider
    from core.auth import get_current_user
    from domain.income_tax import computation_workspace
    from routers import itr_workspace
    from services import report_export_service
    app = FastAPI()
    app.include_router(itr_workspace.router)
    app.dependency_overrides[get_current_user] = lambda: PARTNER
    saved = {**_saved(**CASES["old regime"]), "id": "s1", "client_id": "c1"}
    monkeypatch.setattr(computation_workspace, "get_snapshot", lambda firm, sid: saved if (firm, sid) == ("f", "s1") else None)
    seams.put(monkeypatch, [itr_workspace], "can_access_client", lambda user, cid: cid == "c1")
    monkeypatch.setattr(db_provider, "request_db_or_503", lambda *_a: object())
    monkeypatch.setattr(report_export_service, "export_built",
                        lambda doc, fmt, **k: report_export_service.ExportedFile(content=b"x", media_type="application/pdf", filename=f"{doc.file_stem}.{fmt}"))
    http = TestClient(app)
    got = http.get("/api/itr/snapshots/s1/sheet")
    assert got.status_code == 200 and 'filename="computation-2025-26-v2.pdf"' in got.headers["content-disposition"]
    assert http.get("/api/itr/snapshots/other/sheet").status_code == 404
    saved["client_id"] = "c2"
    assert http.get("/api/itr/snapshots/s1/sheet").status_code == 404
    saved.update(client_id="c1", computation_json=None)
    assert http.get("/api/itr/snapshots/s1/sheet").status_code == 422
