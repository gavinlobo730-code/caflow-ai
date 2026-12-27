"""A person who declares profits on the presumptive basis is outside the tax audit section (POST-A-720).

The Finance Act 2023's s.15 substituted the first proviso to s.44AB with effect from 1-4-2024, so from FY 2023-24: "this section
shall not apply to a person, who declares profits and gains for the previous year in accordance with the provisions of sub-section
(1) of section 44AD or sub-section (1) of section 44ADA". The Income-tax Act 2025's s.63(2) says the same from FY 2026-27 of a
declaration as per s.58(2) or s.61(2). The tracker used to test only clauses (a) and (b), so a professional declaring under
s.44ADA(1) on ₹60 lakh of receipts was told an audit was mandatory.

What is held here: the proviso is applied only where the fact is stated, only where the declaration is one the law allows (no
company; within the presumptive receipts limit, the higher limit only where cash receipts are stated and within 5%), and where the
fact is not stated a "required" answer says what it would change. Before FY 2023-24 the proviso was the Finance Act 2017's (s.44AD(1)
alone, up to two crore rupees), and no later text names the section, so it is applied as it was written (POST-A-866).
"""
from __future__ import annotations

from pathlib import Path

from domain.income_tax import tax_audit as ta

CRORE = ta.CRORE_PAISE
LAKH = ta.LAKH_PAISE
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def test_the_two_texts_say_what_the_module_applies():
    fa23 = " ".join((SOURCES / "finance-act-2023.txt").read_text(encoding="utf-8").split())
    assert ("this section shall not apply to a person, who declares profits and gains for the previous year in accordance with "
            "the provisions of sub-section (1) of section 44AD or sub-section (1) of section 44ADA") in fa23
    s15 = fa23[fa23.index("15. In section 44AB"):][:200]
    assert "for the first proviso" in s15 and "with effect from the 1st day of April, 2024" in s15
    act = " ".join((SOURCES / "income-tax-act-2025.txt").read_text(encoding="utf-8").split())
    assert "58(2) or 61(2)" in act
    assert ta.PRESUMPTIVE_PROVISO_FROM_FY == "2023-24"
    assert ta.ACT_2025_FROM_FY == "2026-27"


def test_a_professional_declaring_under_44ada_is_not_told_an_audit_is_mandatory():
    a = ta.answer(nature="profession", turnover_paise=60 * LAKH, financial_year="2025-26", declares_presumptive=True,
                  cash_receipts_paise=0)
    assert a.required is False
    assert a.clause == "44AB first proviso"
    assert "44ADA(1)" in a.basis and "does not apply" in a.basis
    assert a.form_type is None
    assert a.limbs_not_tested == ()


def test_a_business_declaring_under_44ad_within_two_crore_is_outside_the_section():
    a = ta.answer(nature="business", turnover_paise=180 * LAKH, financial_year="2024-25", declares_presumptive=True)
    assert a.required is False and "44AD(1)" in a.basis


def test_the_higher_presumptive_limit_needs_the_cash_receipts_stated_and_within_five_per_cent():
    within = ta.answer(nature="business", turnover_paise=250 * LAKH, financial_year="2025-26", declares_presumptive=True,
                       cash_receipts_paise=10 * LAKH)
    assert within.required is False
    over = ta.answer(nature="business", turnover_paise=250 * LAKH, financial_year="2025-26", declares_presumptive=True,
                     cash_receipts_paise=20 * LAKH)
    assert over.required is True and over.clause == "44AB(a)"
    assert any("not apply" in c for c in over.caveats)
    # Not stated is the safe direction: the proviso is not applied, and the answer says what stating them would change.
    unstated = ta.answer(nature="business", turnover_paise=250 * LAKH, financial_year="2025-26", declares_presumptive=True)
    assert unstated.required is True
    assert any("cash receipts are not stated" in c for c in unstated.caveats)


def test_a_declaration_above_the_presumptive_ceiling_cannot_be_made_and_the_clauses_are_tested():
    a = ta.answer(nature="profession", turnover_paise=80 * LAKH, financial_year="2025-26", declares_presumptive=True,
                  cash_receipts_paise=0)
    assert a.required is True and a.clause == "44AB(b)"
    assert any("cannot be made" in c for c in a.caveats)


def test_a_company_cannot_declare_presumptively():
    a = ta.answer(nature="business", turnover_paise=150 * LAKH, financial_year="2025-26", declares_presumptive=True,
                  is_company=True)
    assert a.required is True
    assert any("do not reach a company" in c for c in a.caveats)


def test_from_fy_2026_27_the_exclusion_is_section_63_2_of_the_2025_act():
    a = ta.answer(nature="profession", turnover_paise=60 * LAKH, financial_year="2026-27", declares_presumptive=True)
    assert a.required is False and a.clause == "63(2)"
    assert "s.58(2) or s.61(2)" in a.basis
    assert any("s.58(2) reaches a business only up to" in c for c in a.caveats)


def test_a_fact_not_stated_is_asked_beside_a_required_answer_and_only_there():
    required = ta.answer(nature="profession", turnover_paise=60 * LAKH, financial_year="2025-26")
    assert required.required is True
    assert "is not stated" in required.caveats[0] and "first proviso to §44AB" in required.caveats[0]
    act = ta.answer(nature="profession", turnover_paise=60 * LAKH, financial_year="2026-27")
    assert "s.63(2) of the Income-tax Act 2025" in act.caveats[0]
    not_required = ta.answer(nature="profession", turnover_paise=40 * LAKH, financial_year="2025-26")
    assert not any("is not stated" in c for c in not_required.caveats)
    said_no = ta.answer(nature="profession", turnover_paise=60 * LAKH, financial_year="2025-26", declares_presumptive=False)
    assert said_no.required is True
    assert not any("presumptive" in c.lower() and "not stated" in c for c in said_no.caveats)


def test_before_fy_2023_24_the_proviso_is_applied_as_the_2017_act_wrote_it():
    fa17 = " ".join((SOURCES / "finance-act-2017-s20-section-44AB.txt").read_text(encoding="utf-8").split())
    assert ("this section shall not apply to the person, who declares profits and gains for the previous year in accordance with "
            "the provisions of sub-section (1) of section 44AD and his total sales, turnover or gross receipts, as the case may be, "
            "in business does not exceed two crore rupees in such previous year") in fa17
    # the margin note sits inside the sentence in the Gazette's layout
    assert "sections 2 to 88 shall come into force on the" in fa17 and "1st day of April, 2017." in fa17
    assert "44ADA" not in fa17.split("20. In section")[1]
    for fy in ("2019-20", "2020-21", "2021-22", "2022-23"):
        a = ta.answer(nature="business", turnover_paise=200 * LAKH, financial_year=fy, declares_presumptive=True)
        assert a.required is False and a.clause == "44AB first proviso" and "§44AD(1)" in a.basis and fy in a.basis
        # above two crore the proviso stops, and a declaration under s.44ADA(1) was not named until FY 2023-24
        over = ta.answer(nature="business", turnover_paise=200 * LAKH + 1, financial_year=fy, declares_presumptive=True)
        assert over.required is True and any("stopped at turnover of ₹2,00,00,000" in c for c in over.caveats)
        prof = ta.answer(nature="profession", turnover_paise=60 * LAKH, financial_year=fy, declares_presumptive=True)
        assert prof.required is True and any("not §44ADA" in c for c in prof.caveats)
        firm = ta.answer(nature="business", turnover_paise=150 * LAKH, financial_year=fy, declares_presumptive=True, is_company=True)
        assert firm.required is True and any("do not reach a company" in c for c in firm.caveats)


def test_none_of_the_texts_of_those_years_names_the_section():
    for name in ("finance-bill-2019-interim", "taxation-laws-amendment-act-46-of-2019", "taxation-and-other-laws-act-38-of-2020",
                 "taxation-laws-amendment-act-34-of-2021"):
        header, text = (SOURCES / f"{name}.txt").read_text(encoding="utf-8").split("=====\n", 1)
        assert "44AB" in header and "44AB" not in text and len(text) > 10_000, name
    for name in ("finance-act-2020-s23-section-44AB", "finance-act-2021-s13-section-44AB"):
        assert "44AD" not in (SOURCES / f"{name}.txt").read_text(encoding="utf-8"), name


def test_before_fy_2023_24_the_question_is_asked_only_where_the_answer_turns_on_it():
    asked = ta.answer(nature="business", turnover_paise=150 * LAKH, financial_year="2021-22")
    assert asked.required is True and "under §44AD(1) is not stated" in asked.caveats[0]
    for nature, turnover in (("profession", 60 * LAKH), ("business", 1200 * LAKH)):
        quiet = ta.answer(nature=nature, turnover_paise=turnover, financial_year="2021-22")
        assert quiet.required is True and not any("is not stated. If it does" in c for c in quiet.caveats)


def test_the_endpoint_takes_the_fact_and_carries_no_dates_when_the_section_does_not_apply():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    import routers.income_tax as income_tax_mod

    app = FastAPI()
    app.include_router(income_tax_mod.router)
    app.dependency_overrides[get_current_user] = lambda: {
        "id": "u1", "firm_id": "F1", "role": "Partner", "email": "p1@f1.test"}
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/api/income-tax/tax-audit/applicability",
                   params={"nature": "profession", "turnover_paise": 60 * LAKH, "financial_year": "2025-26",
                           "declares_presumptive": "true", "cash_receipts_paise": 0})
    d = r.json()["data"]
    assert d["required"] is False
    assert d["report_due_date"] is None and d["return_due_date"] is None and d["due_dates_extension_note"] is None
    r = client.get("/api/income-tax/tax-audit/applicability",
                   params={"nature": "profession", "turnover_paise": 60 * LAKH, "financial_year": "2025-26"})
    d = r.json()["data"]
    assert d["required"] is True and "is not stated" in d["caveats"][0]
