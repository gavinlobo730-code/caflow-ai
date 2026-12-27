"""An employee's §192 declaration names the statement of its own year: Form 12BB under Rule 26C up to FY 2025-26, and
Form 124 under rule 205 of the Income-tax Rules 2026 from tax year 2026-27 (POST-A-629 (e)).

Form 124's heading, read on 12-12-2026 in docs/compliance/sources/income-tax/income-tax-rules-2026-form-124.txt:
"Statement showing particulars of claims by an employee for deduction of tax under section 392(5)(b)" [See rule 205], with
note 3 keeping the landlord's PAN for a year's rent above one lakh rupees. A 2025-26 declaration keeps Form 12BB.
Negative control: against the previous code every sentence named Form 12BB, whatever the year.
"""
from __future__ import annotations

from pathlib import Path

from domain.payroll import declarations as d

SOURCE = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax" / "income-tax-rules-2026-form-124.txt"


def test_the_form_is_the_years_own():
    text = " ".join(SOURCE.read_text(encoding="utf-8").split())
    assert "FORM NO. 124" in text and "[See rule 205]" in text and "section 392(5)(b)" in text
    assert "exceeds one Lakh rupees" in text
    assert d.declaration_form("2025-26") == ("Form 12BB", "Rule 26C")
    assert d.declaration_form("2026-27") == ("Form 124", "rule 205 of the Income-tax Rules 2026")
    assert d.declaration_form(None)[0] == "Form 12BB"


def _decl(fy):
    return d.Declaration(employee_id="E1", fy=fy, rent_paid_declared_paise=2_00_000_00, landlord_name="",
                         home_loan_interest_declared_paise=50_000_00)


def test_the_sentences_name_the_form_of_the_declarations_year():
    old = " ".join(d.validate(_decl("2025-26")))
    new = " ".join(d.validate(_decl("2026-27")))
    assert "Form 12BB" in old and "Rule 26C" in old and "Form 124" not in old
    assert "Form 124" in new and "rule 205" in new and "Form 12BB" not in new


def test_the_portal_is_told_the_forms_name_with_every_answer():
    src = (Path(__file__).resolve().parents[1] / "routers" / "portal_employee.py").read_text(encoding="utf-8")
    # One dict of the names, spread into both answers (nothing filed, and a declaration), so neither can lose one.
    assert src.count('named = {"form_name": form_name, "form_rule": form_rule') == 1 and src.count("**named}") == 2
    import re
    web = (Path(__file__).resolve().parents[2] / "web" / "components" / "portal" / "TaxDeclarationTab.tsx").read_text(encoding="utf-8")
    shown = re.sub(r"/\*.*?\*/|//[^\n]*", "", web, flags=re.S)  # comments may explain the history; what is drawn may not
    assert "Form 12BB" not in shown, "the screen names the server's form, never one of its own"
