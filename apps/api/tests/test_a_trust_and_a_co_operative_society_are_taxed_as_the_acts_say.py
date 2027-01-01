"""A charitable trust's income and a co-operative society's, worked by hand from the Acts and held to the engine (POST-C-104).

Every figure asserted here was worked on paper from the stored section named beside it, never read back from the code. The amounts are round so the working can be
followed: L is a lakh of rupees in paise.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.income_tax import act_2025_places, section_80p, trust_basis, trust_income
from domain.income_tax.form_eligibility import EXEMPT_RETURN, facts_from_computation
from domain.income_tax.itr_engine import ITRComputeRequest, itr_engine
from domain.income_tax.keying_sheet import chapter_vi_a_from_computation, tax_figures_from_computation
from domain.income_tax.itr_json import build_itr_payload, itr_field_placements
from domain.income_tax.section_80p import SocietyYear
from domain.income_tax.trust_income import TrustYear, WorksheetRefused
from domain.reporting import computation_sheet
from routers import income_tax as it
from models import income_tax_requests
from routers import income_tax_worksheets as wsr
from services import income_tax_worksheet_service as svc

L = 100_000 * 100
SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"
CALLER = {"firm_id": "F-c104", "id": "u-c104", "auth_user_id": "a-c104", "email": "ca@f.test", "role": "Partner"}
#: A registered trust that met every condition.
MET = {"registered": True, "books_kept": True, "audited_in_time": True, "return_in_time": True, "commercial_over_limit": False}


def _stored(pattern: str) -> str:
    return re.sub(r"\s+", " ", " ".join(p.read_text(encoding="utf-8") for p in sorted(SOURCES.glob(pattern))))


def _figures(answer: dict) -> tuple:
    f = answer["figures"]
    return f["trust_income_paise"], f["specified_income_115bbi_paise"], f["anonymous_donations_115bbc_paise"]


def _asks(answer: dict) -> list[str]:
    return [q["key"] for q in answer["questions"]]


# ── the words the modules quote ─────────────────────────────────────────────

def test_the_words_quoted_to_a_ca_are_the_acts_own():
    old, new = _stored("ita-1961-pages-0*.txt"), _stored("income-tax-act-2025.txt")
    assert ("income accumulated or set apart in excess of fifteen per cent of the income where such accumulation is not allowed under any specific provision"
            in old)
    assert "voluntary contributions received by a trust created wholly or partly for charitable or religious purposes" in old
    assert "only to the extent of eighty-five per cent" in old
    assert "voluntary contributions received by–– (i) a registered non-profit organisation" in new
    for section in ("80AC", "115BAD", "115BAE"):
        assert f"{section}." in old, section


# ── what a registered trust is taxed on ───────────────────────────────────────

def test_a_trust_that_applied_eighty_five_per_cent_is_taxed_on_nothing():
    for fy in ("2025-26", "2026-27"):
        answer = trust_income.compute(TrustYear(**MET, contributions_paise=60 * L, activities_paise=40 * L, applied_paise=85 * L), fy=fy)
        assert _figures(answer) == (0, 0, 0) and not answer["questions"]


def test_a_shortfall_is_thirty_per_cent_where_it_is_kept_and_ordinary_where_it_was_spent_in_the_1961_act():
    """Income 100 lakh; 15% free; 70 applied; so 15 lakh short. s.115BBI, Explanation (a), takes what is accumulated and s.164(2) the rest."""
    year = {**MET, "contributions_paise": 60 * L, "activities_paise": 40 * L, "applied_paise": 70 * L}
    unanswered = trust_income.compute(TrustYear(**year), fy="2025-26")
    assert unanswered["figures"] is None and _asks(unanswered) == ["shortfall_kept_paise"] and unanswered["shortfall_paise"] == 15 * L
    assert _figures(trust_income.compute(TrustYear(**year, shortfall_kept_paise=9 * L), fy="2025-26")) == (6 * L, 9 * L, 0)
    with pytest.raises(WorksheetRefused, match="cannot still hold more"):
        trust_income.compute(TrustYear(**year, shortfall_kept_paise=16 * L), fy="2025-26")


def test_the_same_shortfall_is_ordinary_income_from_tax_year_2026_27_with_nothing_asked():
    """s.336(b): 85% of the regular income less what was applied and accumulated, at ordinary rates by s.334(1)(b)."""
    answer = trust_income.compute(TrustYear(**MET, contributions_paise=60 * L, activities_paise=40 * L, applied_paise=70 * L), fy="2026-27")
    assert _figures(answer) == (15 * L, 0, 0) and not answer["questions"]


def test_the_option_and_the_accumulation_cover_a_shortfall_only_when_given_in_time():
    """50 lakh income, 20 applied: 22.5 lakh short. 10 treated as applied and 12.5 set apart cover it exactly."""
    year = {**MET, "contributions_paise": 50 * L, "applied_paise": 20 * L, "deemed_not_received_paise": 10 * L, "accumulated_paise": 125 * L // 10}
    assert _figures(trust_income.compute(TrustYear(**year, option_in_time=True, accumulation_in_time=True), fy="2025-26")) == (0, 0, 0)
    late = trust_income.compute(TrustYear(**year, option_in_time=False, accumulation_in_time=True, shortfall_kept_paise=0), fy="2025-26")
    assert late["shortfall_paise"] == 10 * L and _figures(late) == (10 * L, 0, 0)
    neither = trust_income.compute(TrustYear(**year, option_in_time=False, accumulation_in_time=False), fy="2026-27")
    assert _figures(neither) == (225 * L // 10, 0, 0)
    with pytest.raises(WorksheetRefused, match="in time"):
        trust_income.compute(TrustYear(**year), fy="2025-26")


def test_what_counts_as_applied_is_less_than_what_was_paid():
    """Paid 50: 10 of it with no TDS loses 30% (3), 2 in cash loses all of it. A 20 lakh donation to another trust counts 17. 50 - 3 - 2 + 17 = 62.
    Of 80 lakh, 12 is free, so 6 lakh is short."""
    answer = trust_income.compute(TrustYear(**MET, contributions_paise=80 * L, applied_paise=50 * L, applied_without_tds_paise=10 * L, applied_in_cash_paise=2 * L,
                                            donated_to_trusts_paise=20 * L), fy="2026-27")
    assert _figures(answer) == (6 * L, 0, 0)


@pytest.mark.parametrize("reinvested,applied_gain", [(100, 40), (80, 20), (50, 0)])
def test_a_gain_is_applied_as_far_as_it_is_put_into_another_asset(reinvested, applied_gain):
    """Sold for 100, cost 60, so the gain is 40. s.11(1A)(a): the whole gain where all 100 is put into another asset, otherwise what was put in less the cost of 60."""
    answer = trust_income.compute(TrustYear(**MET, asset_sale_net_paise=100 * L, asset_cost_paise=60 * L, asset_reinvested_paise=reinvested * L,
                                            shortfall_kept_paise=0), fy="2025-26")
    line = [ln["amount_paise"] for ln in answer["lines"] if ln["label"].startswith("Gain put into")]
    assert sum(line) == applied_gain * L
    assert answer["figures"]["trust_income_paise"] == max(0, 40 * L - 6 * L - applied_gain * L)


@pytest.mark.parametrize("purpose,for_institution,taxed", [("charitable", 0, 6), ("religious", 0, 0), ("both", 0, 0), ("both", 7, 3)])
def test_anonymous_donations_are_taxed_over_the_higher_of_five_per_cent_and_a_lakh(purpose, for_institution, taxed):
    """Donations 60 + 10 for the corpus + 10 anonymous = 80 lakh, so 4 lakh is left alone. s.115BBC(1) and (2)."""
    answer = trust_income.compute(TrustYear(**MET, purpose=purpose, contributions_paise=60 * L, corpus_paise=10 * L, anonymous_paise=10 * L,
                                            anonymous_for_institution_paise=for_institution * L, applied_paise=70 * L), fy="2025-26")
    assert _figures(answer) == (0, 0, taxed * L)


def test_a_small_trust_is_left_a_lakh_of_anonymous_donations():
    """5% of 11 lakh is Rs 55,000, so the lakh is the higher."""
    answer = trust_income.compute(TrustYear(**MET, contributions_paise=8 * L, anonymous_paise=3 * L, applied_paise=9 * L), fy="2025-26")
    assert answer["figures"]["anonymous_donations_115bbc_paise"] == 2 * L


def test_what_is_taxed_whatever_was_applied_goes_where_each_act_puts_it():
    """s.12(2) and s.11(4) are ordinary income in one Act; s.337 names both among the specified income of the other."""
    year = {**MET, "contributions_paise": 100 * L, "applied_paise": 85 * L, "lapsed_accumulation_paise": 4 * L, "benefit_paise": 3 * L, "services_paise": 2 * L,
            "undertaking_excess_paise": 1 * L}
    assert _figures(trust_income.compute(TrustYear(**year), fy="2025-26")) == (3 * L, 7 * L, 0)
    assert _figures(trust_income.compute(TrustYear(**year), fy="2026-27")) == (0, 10 * L, 0)


def test_a_condition_not_met_charges_the_income_less_what_was_spent():
    """s.13(10): 100 lakh less 65 spent is 35 lakh. Nothing is free and nothing is set apart."""
    late = {**MET, "return_in_time": False}
    answer = trust_income.compute(TrustYear(**late, contributions_paise=60 * L, activities_paise=40 * L, applied_paise=95 * L, expenditure_paise=65 * L), fy="2025-26")
    assert answer["basis"] == "conditions_failed" and _figures(answer) == (35 * L, 0, 0)
    assert any("not given within the time" in n for n in answer["notes"])
    with_corpus = trust_income.compute(TrustYear(**late, contributions_paise=60 * L, corpus_paise=5 * L, expenditure_paise=65 * L), fy="2025-26")
    assert with_corpus["figures"] is None and _asks(with_corpus) == ["corpus_is_income"]


def test_the_conditions_are_asked_only_of_a_trust_above_the_exemption_limit():
    """FY 2025-26: the first slab of the old regime ends at 2.5 lakh and of the new one at 4 lakh. s.12A(1)(b) and s.139(4A) start above it."""
    small = trust_income.compute(TrustYear(registered=True, contributions_paise=2 * L, applied_paise=2 * L), fy="2025-26")
    assert not small["questions"] and small["figures"]
    large = trust_income.compute(TrustYear(registered=True, contributions_paise=20 * L, applied_paise=20 * L), fy="2025-26")
    assert _asks(large) == ["books_kept", "audited_in_time", "return_in_time", "commercial_over_limit"] and large["figures"] is None
    between = trust_income.compute(TrustYear(registered=True, contributions_paise=3 * L, applied_paise=3 * L), fy="2025-26")
    assert between["questions"] and trust_income.exemption_limits_paise("2025-26") == (4 * L, 25 * L // 10)


def test_an_unregistered_trusts_donations_are_income_in_one_act_and_a_question_in_the_other():
    """s.2(24)(iia) reaches any charitable trust's contributions. s.2(49)(c) reaches a registered organisation's alone."""
    year = {"registered": False, "contributions_paise": 5 * L, "activities_paise": 2 * L}
    assert _figures(trust_income.compute(TrustYear(**year), fy="2025-26")) == (7 * L, 0, 0)
    asked = trust_income.compute(TrustYear(**year), fy="2026-27")
    assert asked["figures"] is None and _asks(asked) == ["contributions_are_income"]
    assert _figures(trust_income.compute(TrustYear(**year, contributions_are_income=False), fy="2026-27")) == (2 * L, 0, 0)
    assert _asks(trust_income.compute(TrustYear(), fy="2025-26")) == ["registered"]


@pytest.mark.parametrize("wrong", [{"applied_paise": 1, "applied_in_cash_paise": 2}, {"anonymous_for_institution_paise": 1}, {"asset_cost_paise": 1}, {"purpose": "sport"}])
def test_figures_that_cannot_be_so_are_refused_in_words(wrong):
    with pytest.raises(WorksheetRefused):
        trust_income.compute(TrustYear(**{**MET, **wrong}), fy="2025-26")


# ── the tax on it ───────────────────────────────────────────────────────

def _tax(**inputs):
    result = itr_engine.compute(ITRComputeRequest(**{"fy": "2025-26", **inputs}))
    assert not result.validation_errors, result.validation_errors
    return result


def _refused(**inputs) -> str:
    return " ".join(itr_engine.compute(ITRComputeRequest(**{"fy": "2025-26", **inputs})).validation_errors)


def test_a_trusts_ordinary_income_is_on_the_slabs_and_the_rest_at_thirty_per_cent():
    """New regime, FY 2025-26: 15 lakh is 20,000 + 40,000 + 45,000 = 1,05,000. 2 lakh at 30% is 60,000. Cess 4% of 1,65,000 is 6,600."""
    r = _tax(assessee_kind="trust", trust_nature="charitable", trust_income_paise=15 * L, anonymous_donations_115bbc_paise=2 * L)
    assert (r.taxable_income_paise, r.tax_at_30_paise, r.total_tax_paise) == (17 * L, 60_000_00, 1_71_600_00)
    assert r.rebate_87a_paise == 0 and not r.rebate_87a_applies


def test_income_at_thirty_per_cent_uses_none_of_the_exemption_limit():
    """1 lakh of specified income alone: 30,000 and cess of 1,200, though the first 4 lakh of ordinary income bears no tax."""
    assert _tax(assessee_kind="trust", trust_nature="charitable", specified_income_115bbi_paise=1 * L).total_tax_paise == 31_200_00


def test_the_surcharge_on_it_is_the_brackets_with_no_cap():
    """6 crore at 30% is 1.8 crore. Above 5 crore the new regime's surcharge is 25%: 45 lakh. The 15% cap is for gains and dividend."""
    r = _tax(assessee_kind="trust", trust_nature="charitable", specified_income_115bbi_paise=600 * L)
    assert (r.tax_before_cess_paise, r.surcharge_paise) == (180 * L, 45 * L)


@pytest.mark.parametrize("answers,says", [
    ({}, "charitable or religious trust, or a private one"),
    ({"trust_nature": "private"}, "declared in writing"),
    ({"trust_nature": "private", "trust_in_writing": True}, "names the beneficiaries"),
    ({"trust_nature": "private", "trust_in_writing": True, "trust_shares_known": False}, "one of the exceptions"),
    ({"trust_nature": "private", "trust_in_writing": True, "trust_shares_known": True}, "each beneficiary would pay"),
    ({"trust_nature": "charitable", "other_deductions_paise": L}, "ITR-7"),
    ({"trust_nature": "private", "trust_in_writing": False, "trust_income_paise": L}, "trust worksheet"),
    ({"trust_nature": "private", "trust_in_writing": False, "capital_gains_stcg_paise": L}, "111A"),
])
def test_an_unanswered_deed_is_a_question_and_never_a_rate(answers, says):
    assert says in _refused(assessee_kind="trust", other_income_paise=5 * L, **answers)


@pytest.mark.parametrize("answers,tax", [
    ({"trust_in_writing": False}, 3_00_000),                                                                    # s.164A: 30% of 10 lakh
    ({"trust_in_writing": True, "trust_shares_known": False, "trust_exception": "none"}, 3_00_000),           # s.164(1)
    ({"trust_in_writing": True, "trust_shares_known": False, "trust_exception": "by_will"}, 40_000),          # its proviso: 20,000 + 20,000 on the slabs
])
def test_a_private_trust_is_at_the_maximum_marginal_rate_or_an_associations(answers, tax):
    assert _tax(assessee_kind="trust", trust_nature="private", other_income_paise=10 * L, **answers).tax_before_cess_paise == tax * 100


def test_a_private_trusts_business_profits_leave_only_the_will_for_a_dependent_its_rates():
    """s.161(1A), and the second proviso to s.164(1)."""
    ask = {"nature": "private", "in_writing": True, "shares_known": False, "has_business": True, "fy": "2025-26"}
    assert trust_basis.resolve(**ask, exception="by_will")[0].basis == "maximum_marginal_rate"
    assert trust_basis.resolve(**ask, exception="will_for_dependent")[0].basis == "slab"
    assert "s.307(3)" in trust_basis.resolve(**{**ask, "fy": "2026-27"}, exception="none")[0].section


# ── a co-operative society ────────────────────────────────────────────────

def test_a_society_is_taxed_at_ten_twenty_and_thirty_per_cent():
    """1,000 + 2,000 + 30% of 9.8 lakh = 2,97,000; cess 11,880."""
    r = _tax(assessee_kind="cooperative_society", business_income_paise=10 * L)
    assert (r.tax_before_cess_paise, r.total_tax_paise, r.regime) == (2_97_000_00, 3_08_880_00, "")


def test_the_same_society_pays_the_same_in_each_of_the_four_years_held():
    assert {_tax(fy=fy, assessee_kind="cooperative_society", business_income_paise=10 * L).total_tax_paise
            for fy in ("2023-24", "2024-25", "2025-26", "2026-27")} == {3_08_880_00}


@pytest.mark.parametrize("lakhs,surcharge", [(100, 0), (101, 70_000), (200, 4_19_790), (1000, 20_99_790), (1100, 39_59_640)])
def test_a_societys_surcharge_is_seven_and_twelve_per_cent_with_marginal_relief(lakhs, surcharge):
    """Tax on 1.01 crore is 30,27,000 and 7% of it 2,11,890; the relief leaves 70,000, since tax on a crore is 29,97,000 and the income over it is a lakh.
    On 2 crore the tax is 59,97,000 and 7% is 4,19,790. On 10 crore exactly 2,99,97,000 and 7%. On 11 crore 3,29,97,000 and 12%."""
    assert _tax(assessee_kind="cooperative_society", business_income_paise=lakhs * L).surcharge_paise == surcharge * 100


def test_a_society_that_chose_twenty_two_per_cent_gives_its_deduction_up():
    """22% of 10 lakh is 2,20,000; surcharge a flat 10%, 22,000; cess 4% of 2,42,000, 9,680."""
    r = _tax(assessee_kind="cooperative_society", society_regime="115BAD", business_income_paise=10 * L, deduction_80p_paise=2 * L)
    assert (r.total_tax_paise, r.deduction_80p_paise, r.regime) == (2_51_680_00, 0, "115BAD")
    assert any("gets no §80P deduction" in w for w in r.warnings)
    kept = _tax(fy="2026-27", assessee_kind="cooperative_society", society_regime="115BAD", business_income_paise=10 * L, deduction_80p_paise=2 * L)
    assert kept.deduction_80p_paise == 2 * L and any("passed on to its own members" in w for w in kept.warnings)


def test_a_new_manufacturing_society_pays_fifteen_per_cent_and_twenty_two_on_the_rest():
    """8 lakh at 15% is 1,20,000 and 2 lakh at 22% is 44,000: 1,64,000 and 10% on it."""
    r = _tax(assessee_kind="cooperative_society", society_regime="115BAE", business_income_paise=10 * L, society_other_income_paise=2 * L)
    assert (r.tax_before_cess_paise, r.surcharge_paise) == (1_64_000_00, 16_400_00)
    assert any("no income was stated" in w.lower() for w in _tax(assessee_kind="cooperative_society", society_regime="115BAE", business_income_paise=L).entity_workings)


def test_a_societys_alternate_minimum_tax_is_fifteen_per_cent_and_not_for_one_on_a_chosen_rate():
    """s.115JC(4)(ii). Adjusted income of 10 lakh, all but 1 lakh of it deducted: 15% is 1,50,000 against 27,000 (1,000 + 2,000 + 24,000) of ordinary tax."""
    inputs = {"assessee_kind": "cooperative_society", "business_income_paise": 1 * L, "book_profit_paise": 10 * L, "claimed_specified_deduction": True}
    r = _tax(**inputs)
    assert r.minimum_tax_applied and r.tax_before_cess_paise == 1_50_000_00
    assert not _tax(**inputs, society_regime="115BAD").minimum_tax_applies


def test_a_societys_gains_are_charged_at_their_own_rate_as_a_firms_are():
    """No exemption limit is set against one: the proviso to §111A(1) is an individual's and a HUF's (POST-A-962)."""
    assert _tax(assessee_kind="cooperative_society", capital_gains_stcg_paise=L).tax_before_cess_paise == L * 20 // 100


# ── section 80P ─────────────────────────────────────────────────────────

KNOWN = {"is_cooperative_bank": False, "return_in_time": True}


def _deducted(income: dict, fy: str = "2025-26", **answers) -> int:
    return section_80p.compute(SocietyYear(income={k: v * L for k, v in income.items()}, **{**KNOWN, **answers}), fy=fy)["figures"]["deduction_80p_paise"]


def test_the_activities_are_deducted_whole_and_other_business_to_its_limit():
    """(2)(a)(i) and (iii), (b), (d) and (e) whole: 5 + 4 + 3 + 2 + 1 = 15 lakh. (2)(c): Rs 1,00,000 for a consumers' society and Rs 50,000 for another."""
    rows = {"banking_or_credit": 5, "marketing": 4, "primary_supply": 3, "from_societies": 2, "letting_of_godowns": 1, "other_business": 9}
    assert _deducted(rows, is_consumers_society=True) == 16 * L
    assert _deducted(rows, is_consumers_society=False) == 155 * L // 10


def test_the_voting_condition_the_small_society_and_the_bank():
    assert _deducted({"labour": 3}, voting_restricted=True) == 3 * L and _deducted({"fishing": 3}, voting_restricted=False) == 0
    small = {"gross_total_income_paise": 20_000_00, "outside_clause_f": False}
    assert section_80p.compute(SocietyYear(income={"small_society": 15_000_00}, **KNOWN, **small), fy="2025-26")["figures"]["deduction_80p_paise"] == 15_000_00
    assert _deducted({"small_society": 1}, gross_total_income_paise=1 * L) == 0
    assert _deducted({"banking_or_credit": 5}, is_cooperative_bank=True) == 0
    assert _deducted({"marketing": 5}, return_in_time=False) == 0                                              # s.80AC(ii)


def test_a_fact_the_deduction_turns_on_is_asked_and_only_where_it_turns_on_it():
    asked = section_80p.compute(SocietyYear(income={"labour": L, "other_business": L}), fy="2025-26")
    assert asked["figures"] is None
    assert _asks(asked) == ["is_cooperative_bank", "voting_restricted", "is_consumers_society", "return_in_time"]
    assert _asks(section_80p.compute(SocietyYear(income={"marketing": L}, **KNOWN), fy="2025-26")) == []
    assert section_80p.compute(SocietyYear(), fy="2025-26")["figures"] == {"deduction_80p_paise": 0, "deduction_80p_at_22_paise": 0}


def test_the_dividend_passed_on_is_what_a_society_on_twenty_two_per_cent_keeps_from_tax_year_2026_27():
    year = SocietyYear(income={"from_societies": 6 * L}, dividend_paise=5 * L, dividend_passed_on_paise=3 * L, **KNOWN)
    assert section_80p.compute(year, fy="2026-27")["figures"] == {"deduction_80p_paise": 6 * L, "deduction_80p_at_22_paise": 3 * L}
    assert section_80p.compute(year, fy="2025-26")["figures"]["deduction_80p_at_22_paise"] == 0
    for wrong in ({"dividend_paise": 7 * L}, {"dividend_paise": 5 * L, "dividend_passed_on_paise": 6 * L}):
        with pytest.raises(section_80p.WorksheetRefused):
            section_80p.compute(SocietyYear(income={"from_societies": 6 * L}, **wrong), fy="2026-27")


# ── through the doors ─────────────────────────────────────────────────────

def _post(**body) -> dict:
    return it.compute_itr(income_tax_requests.ComputeITRRequest(**{"fy": "2025-26", **body}), CALLER)["data"]


def test_a_society_is_asked_which_of_two_it_is_before_anything_is_computed():
    with pytest.raises(HTTPException) as refused:
        _post(entity_type="Society", business_income_paise=10 * L)
    assert refused.value.status_code == 422 and "Say which this one is" in refused.value.detail
    assert _post(entity_type="Society", society_kind="cooperative", society_regime="normal", business_income_paise=10 * L)["assessee"]["kind"] == "cooperative_society"
    charity = _post(entity_type="Society", society_kind="charitable", trust_nature="charitable", trust_income_paise=5 * L)
    assert charity["assessee"]["kind"] == "trust" and charity["trust"]["trust_income_paise"] == 5 * L


@pytest.mark.parametrize("typed", [{"trust_income_paise": L}, {"anonymous_donations_115bbc_paise": L}, {"deduction_80p_paise": L}])
def test_a_figure_of_theirs_on_another_client_is_refused_and_never_dropped(typed):
    with pytest.raises(HTTPException) as refused:
        _post(entity_type="Individual", other_income_paise=5 * L, **typed)
    assert refused.value.status_code == 422 and "Clear" in refused.value.detail
    assert itr_engine.compute(ITRComputeRequest(fy="2025-26", assessee_kind="huf", other_income_paise=L, trust_income_paise=L)).gross_total_income_paise == L


def test_the_screen_is_told_what_to_ask():
    trust, society = it.resolve_assessee_kind("Trust", CALLER)["data"], it.resolve_assessee_kind("Society", CALLER, "cooperative")["data"]
    assert {c["key"] for c in trust["asks_about_trust"]["natures"]} == set(trust_basis.NATURES) and trust["default_itr_form"] == "ITR-7"
    assert society["kind"] == "cooperative_society" and society["is_entity"] and society["default_itr_form"] == "ITR-5"
    assert it.resolve_assessee_kind("Company", CALLER)["data"]["asks_about_trust"] is None


@pytest.mark.parametrize("fy", ["2025-26", "2026-27"])
@pytest.mark.parametrize("kind", ["trust_income", "section_80p"])
def test_every_box_the_screen_draws_is_one_the_worksheet_takes(fy, kind):
    fields = set(svc.PAYLOADS[kind].model_fields)
    drawn = [b["key"] for g in svc.choices(kind, fy)["groups"] for b in g["boxes"]]
    assert len(drawn) == len(set(drawn)) and {k.split(".")[0] for k in drawn} <= fields
    left_out = fields - {k.split(".")[0] for k in drawn}
    assert left_out == ({"2025-26": {"trust_income": {"other_purposes_paise"}, "section_80p": {"dividend_paise", "dividend_passed_on_paise"}}}.get(fy, {}).get(kind, set()))


def test_the_worksheets_are_kept_and_read_back_through_their_door(monkeypatch):
    monkeypatch.setattr(wsr, "assert_client_access", lambda *a, **k: None)
    body = {"registered": True, "contributions_paise": 100 * L, "applied_paise": 70 * L, "books_kept": True, "audited_in_time": True, "return_in_time": True,
            "commercial_over_limit": False}
    saved = wsr.save_worksheet("trust_income", wsr.SaveWorksheetRequest(client_id="C-c104", financial_year="2026-27", payload=body), CALLER)["data"]
    assert saved["result"]["figures"]["trust_income_paise"] == 15 * L
    again = wsr.read_worksheet("trust_income", "C-c104", "2026-27", True, CALLER)["data"]
    assert again["saved"] and again["payload"]["contributions_paise"] == 100 * L and again["choices"]["groups"]
    with pytest.raises(HTTPException) as refused:
        wsr.save_worksheet("section_80p", wsr.SaveWorksheetRequest(client_id="C-c104", financial_year="2025-26", payload={"income": {"fishing_rights": 5}}), CALLER)
    assert refused.value.status_code == 422 and "no row called" in refused.value.detail


@pytest.mark.parametrize("kind,payload", [
    ("trust_income", {"registered": True, "contributions_paise": 100 * L, "corpus_paise": L, "anonymous_paise": 9 * L, "applied_paise": 50 * L, "applied_in_cash_paise": L,
                      "return_in_time": False, "books_kept": True, "audited_in_time": True, "commercial_over_limit": False, "benefit_paise": L}),
    ("trust_income", {"registered": False, "contributions_paise": 100 * L, "corpus_paise": L}),
    ("section_80p", {"income": {"labour": L, "other_business": L, "small_society": L}}),
])
def test_a_later_years_answer_is_already_in_its_own_acts_words(kind, payload):
    answer = svc.work_out(kind, payload, fy="2026-27", use_new_regime=True)
    assert act_2025_places.say(answer, "2026-27") == answer
    assert "§" not in str({k: v for k, v in answer.items() if k != "titles"})


# ── the return and the page the client approves ────────────────────────────────

def _boxes(form: str, data: dict) -> dict:
    via, _unplaced = chapter_vi_a_from_computation(data)
    payload = build_itr_payload(form=form, assessment_year="2026-27", chapter_vi_a_paise=via, **tax_figures_from_computation(data, {}))
    return {p["key"]: p for p in itr_field_placements(payload)}


def test_the_figures_have_their_boxes_on_the_return():
    trust = _boxes("ITR-7", _post(entity_type="Trust", trust_nature="charitable", trust_income_paise=5 * L, specified_income_115bbi_paise=3 * L,
                                  anonymous_donations_115bbc_paise=2 * L))
    assert trust["income_115bbi"]["json_path"].endswith("PartB_TI.IncChargUs115BBIIncld13") and trust["donations_115bbc"]["json_path"].endswith("DonationsUs115BBC")
    society = _boxes("ITR-5", _post(entity_type="Society", society_kind="cooperative", society_regime="normal", business_income_paise=10 * L, deduction_80p_paise=4 * L))
    assert society["deduction_80p"]["json_path"].endswith("ScheduleVIA.UsrDeductUndChapVIA.Section80P")
    assert "income_115bbi" not in society


@pytest.mark.parametrize("inputs,words", [
    ({"entity_type": "Trust", "trust_nature": "charitable", "trust_income_paise": 5 * L, "specified_income_115bbi_paise": 3 * L, "other_income_paise": 1 * L},
     "Specified income of the trust, taxed at 30%"),
    ({"entity_type": "Society", "society_kind": "cooperative", "society_regime": "normal", "business_income_paise": 10 * L, "deduction_80p_paise": 4 * L}, "A co-operative society's own activities"),
])
def test_the_page_for_the_client_adds_up(inputs, words):
    data = _post(**inputs)
    page = computation_sheet.document({"computation_json": data, "financial_year": "2025-26", "version": 1, "status": "draft", "created_at": "2026-07-01T06:00:00Z"})
    said = " ".join(str(row.cells[0]) for table in page.tables for row in table.rows)
    assert words in said


def test_a_society_with_a_saved_computation_is_told_its_form():
    assert facts_from_computation({"assessee": {"kind": "cooperative_society"}})[EXEMPT_RETURN] is False
    assert EXEMPT_RETURN not in facts_from_computation({"assessee": {"kind": "trust"}})
