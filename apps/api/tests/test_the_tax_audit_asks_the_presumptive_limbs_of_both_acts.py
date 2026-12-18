"""The tax audit test asks the presumptive-income limbs, not only the turnover ones (POST-A-611).

Read 18-12-2026 (IST) from the stored texts: s.44AB(c), (d) and (e) of the 1961 Act (ita-1961-pages-0101-0200.txt); ss.58(3), (7),
(8), (10), 61(2) and 63(1) of the Income-tax Act 2025 (income-tax-act-2025.txt). Each fact is the CA's statement; a fact not stated
leaves the limb untested and named, and the goods carriage row under the 2025 Act, where s.58(3) and s.58(10) disagree, is shown and
not decided.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.income_tax import tax_audit as ta

OLD, NEW = "2025-26", "2026-27"


@pytest.mark.parametrize("regime", ["44AE", "44BB", "44BBB"])
def test_1961_clause_c_reaches_a_deemed_business_that_claims_lower(regime):
    assert ta.presumptive_limb(financial_year=OLD, regime=regime, claims_lower=True).required is True
    assert ta.presumptive_limb(financial_year=OLD, regime=regime, claims_lower=False).required is False
    untested = ta.presumptive_limb(financial_year=OLD, regime=regime)
    assert untested.required is None and untested.clause == "44AB(c)" and untested.missing


def test_1961_clause_d_needs_both_lower_profits_and_income_above_the_exemption():
    p = lambda **k: ta.presumptive_limb(financial_year=OLD, regime="44ADA", **k)
    assert p(claims_lower=True, income_exceeds_exemption=True).required is True
    assert p(claims_lower=True, income_exceeds_exemption=False).required is False
    assert p(claims_lower=False).required is False
    assert p(claims_lower=True).required is None and p(claims_lower=True).clause == "44AB(d)"


def test_1961_clause_e_is_44ad_4_with_income_above_the_exemption_and_not_lower_profits_alone():
    p = lambda **k: ta.presumptive_limb(financial_year=OLD, regime="44AD", **k)
    assert p(opted_out_within_five_years=True, income_exceeds_exemption=True).required is True
    assert p(opted_out_within_five_years=False, income_exceeds_exemption=True).required is False
    assert p(claims_lower=True).required is None      # s.44AD lower profits alone is not a §44AB limb; (4) is the question
    assert p(claims_lower=True).clause == "44AB(e)"


def test_2025_act_section_58_3_for_44ad_and_44ada_and_58_8_for_the_scheme_left():
    assert ta.presumptive_limb(financial_year=NEW, regime="44ADA", claims_lower=True, income_exceeds_exemption=True).clause == "58(3)"
    assert ta.presumptive_limb(financial_year=NEW, regime="44AD", claims_lower=True, income_exceeds_exemption=True).required is True
    left = ta.presumptive_limb(financial_year=NEW, regime="44AD", opted_out_within_five_years=True, income_exceeds_exemption=True)
    assert left.required is True and left.clause == "58(8)"
    no = ta.presumptive_limb(financial_year=NEW, regime="44AD", claims_lower=False, opted_out_within_five_years=False,
                             income_exceeds_exemption=True)
    assert no.required is False


def test_2025_act_section_63_reaches_the_61_2_rows_4_and_5_with_no_income_condition():
    for regime, row in (("44BBB", "Sl. No. 4"), ("44BB", "Sl. No. 5")):
        lim = ta.presumptive_limb(financial_year=NEW, regime=regime, claims_lower=True)
        assert lim.required is True and lim.clause == "63(1) Table Sl. No. 2" and row in lim.basis


def test_2025_act_goods_carriage_is_shown_open_and_not_decided():
    lim = ta.presumptive_limb(financial_year=NEW, regime="44AE", claims_lower=True, income_exceeds_exemption=True)
    assert lim.required is None and lim.open_point == ta.GOODS_CARRIAGE_OPEN
    assert "58(3)" in ta.GOODS_CARRIAGE_OPEN and "58(10)" in ta.GOODS_CARRIAGE_OPEN and "is the CA's" in ta.GOODS_CARRIAGE_OPEN
    assert ta.presumptive_limb(financial_year=NEW, regime="44AE", claims_lower=False, income_exceeds_exemption=True).required is False


def test_the_answer_requires_an_audit_on_a_presumptive_limb_below_the_turnover_limit():
    a = ta.answer(nature="business", turnover_paise=40 * ta.LAKH_PAISE, financial_year=OLD, declares_presumptive=False,
                  presumptive_regime="44AE", claims_lower=True)
    assert a.required is True and a.clause == "44AB(c)" and a.form_type == "3CB-3CD"
    assert a.limbs_not_tested == ()


def test_the_answer_names_the_facts_not_stated_and_keeps_the_old_list_when_no_regime_is_named():
    a = ta.answer(nature="profession", turnover_paise=30 * ta.LAKH_PAISE, financial_year=OLD, presumptive_regime="44ADA",
                  claims_lower=True)
    assert a.required is False and any("maximum amount not chargeable" in m for m in a.limbs_not_tested)
    plain = ta.answer(nature="business", turnover_paise=40 * ta.LAKH_PAISE, financial_year=OLD)
    assert plain.limbs_not_tested == ta.LIMBS_NOT_TESTED


def test_the_answer_carries_the_goods_carriage_open_point_and_refuses_contradictory_facts():
    a = ta.answer(nature="business", turnover_paise=40 * ta.LAKH_PAISE, financial_year=NEW, declares_presumptive=False,
                  presumptive_regime="44AE", claims_lower=True, income_exceeds_exemption=True)
    assert a.required is False and a.caveats[0] == ta.GOODS_CARRIAGE_OPEN
    with pytest.raises(ValueError):
        ta.answer(nature="business", turnover_paise=40 * ta.LAKH_PAISE, financial_year=OLD, declares_presumptive=True,
                  presumptive_regime="44AD", claims_lower=True)


def test_the_route_takes_the_facts():
    import routers.income_tax as it
    app = FastAPI()
    app.include_router(it.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "auth_user_id": "a1"}
    r = TestClient(app).get("/api/income-tax/tax-audit/applicability", params={
        "nature": "business", "turnover_paise": 40 * ta.LAKH_PAISE, "financial_year": OLD, "declares_presumptive": "false",
        "presumptive_regime": "44BB", "claims_lower": "true"})
    d = r.json()["data"]
    assert d["required"] is True and d["clause"] == "44AB(c)" and d["report_due_date"]
