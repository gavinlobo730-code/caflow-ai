"""The s.87A rebate is taken from the tax on total income, and four reliefs ask whether the client is resident (POST-A-719).

Read 15-12-2026 from the stored texts (docs/compliance/sources/income-tax/):

* s.87A gives the deduction "from the amount of income-tax ... on his total income". Only s.112A(6) carves its own gains out ("from
  the income-tax on the total income as reduced by tax payable on such capital gains"), so under the OLD regime the rebate may
  reduce the tax on s.111A and s.112 gains. The engine used to reduce slab tax only.
* Under the NEW regime the first proviso's clause (b) compares "the income-tax payable on such total income" with the income above
  Rs 12 lakh, and the second proviso (from AY 2026-27) caps the deduction at the tax "as per the rates provided in sub-section (1A)
  of section 115BAC", the slab tax.
* s.87A reaches "an individual resident in India"; the higher exemption at sixty and eighty is for "every individual, being a
  resident in India"; s.80DD, s.80DDB and s.80U each reach a resident only.

Every figure below is worked by hand in its docstring, on the FY 2025-26 rates the registry holds (old regime: nil to Rs 2.5 lakh,
5% to Rs 5 lakh; rebate Rs 12,500 up to Rs 5 lakh with no marginal relief. New regime: nil to Rs 4 lakh, 5% to Rs 8 lakh, 10% to
Rs 12 lakh; rebate Rs 60,000 up to Rs 12 lakh with marginal relief. s.111A 20%, s.112 and s.112A 12.5%, s.112A exemption Rs 1.25
lakh; cess 4%).
"""
from __future__ import annotations

import pytest

from domain.income_tax.chapter_vi_a import ChapterVIAClaims
from domain.income_tax.itr_engine import ITRComputeRequest, itr_engine, rebate_87a_paise
from domain.income_tax.statutory_rates import apply_rebate_87a, rates_for

R = 100
L = 1_00_000 * R
FY = "2025-26"


def compute(**kw):
    kw.setdefault("fy", FY)
    return itr_engine.compute(ITRComputeRequest(**kw))


# ── the old regime: s.111A and s.112 tax take the rebate, s.112A tax does not ──

def test_old_regime_the_rebate_reaches_the_tax_on_a_111a_gain():
    """Rs 3 lakh of other income and Rs 1.5 lakh of s.111A gain: total income Rs 4.5 lakh. Slab tax 5% of Rs 50,000 = Rs 2,500;
    s.111A tax 20% of Rs 1.5 lakh = Rs 30,000. The rebate is the lower of Rs 32,500 and Rs 12,500 = Rs 12,500, so tax before cess is
    Rs 20,000 and with cess Rs 20,800. The engine used to allow Rs 2,500 and charge Rs 31,200."""
    r = compute(use_new_regime=False, other_income_paise=3 * L, capital_gains_stcg_paise=150_000 * R)
    assert r.rebate_87a_paise == 12_500 * R
    assert r.tax_before_cess_paise == 20_000 * R
    assert r.total_tax_paise == 20_800 * R


def test_old_regime_the_rebate_reaches_the_tax_on_a_112_gain():
    """Rs 3 lakh of other income and Rs 1.5 lakh of s.112 gain: slab tax Rs 2,500, s.112 tax 12.5% = Rs 18,750. Rebate Rs 12,500,
    tax before cess Rs 8,750, with cess Rs 9,100."""
    r = compute(use_new_regime=False, other_income_paise=3 * L, capital_gains_ltcg_other_paise=150_000 * R)
    assert r.rebate_87a_paise == 12_500 * R
    assert r.total_tax_paise == 9_100 * R


def test_old_regime_the_rebate_does_not_reach_the_tax_on_a_112a_gain():
    """s.112A(6). Rs 3 lakh of other income and Rs 1.75 lakh of s.112A gain: total income Rs 4.75 lakh. Slab tax Rs 2,500; s.112A
    tax 12.5% of (Rs 1.75 lakh less Rs 1.25 lakh) = Rs 6,250. The rebate comes from the tax less the s.112A tax, so it is Rs 2,500,
    and Rs 6,250 is payable, Rs 6,500 with cess."""
    r = compute(use_new_regime=False, other_income_paise=3 * L, capital_gains_ltcg_paise=175_000 * R)
    assert r.rebate_87a_paise == 2_500 * R
    assert r.total_tax_paise == 6_500 * R


def test_old_regime_above_five_lakh_there_is_still_no_rebate():
    r = compute(use_new_regime=False, other_income_paise=3 * L, capital_gains_stcg_paise=210_000 * R)
    assert r.rebate_87a_paise == 0


# ── the new regime: the rebate is capped at the slab tax, and clause (b) counts the gains ──

def test_new_regime_the_rebate_never_exceeds_the_slab_tax():
    """Rs 5 lakh of other income and Rs 3 lakh of s.111A gain: total income Rs 8 lakh. Slab tax 5% of Rs 1 lakh = Rs 5,000. The
    second proviso caps the rebate at Rs 5,000 although the cap of Rs 60,000 and the tax on total income are both larger."""
    r = compute(use_new_regime=True, other_income_paise=5 * L, capital_gains_stcg_paise=3 * L)
    assert r.rebate_87a_paise == 5_000 * R
    assert r.tax_before_cess_paise == 60_000 * R


def test_new_regime_marginal_relief_compares_the_tax_on_total_income():
    """Clause (b). Rs 11.8 lakh of other income and Rs 40,000 of s.111A gain: total income Rs 12.2 lakh, Rs 20,000 above the
    threshold. Slab tax Rs 20,000 + 10% of Rs 3.8 lakh = Rs 58,000; s.111A tax Rs 8,000; tax on total income Rs 66,000. The
    deduction is Rs 66,000 less Rs 20,000 = Rs 46,000, within the slab tax, so Rs 20,000 is payable, the income above the
    threshold. The engine compared the slab tax alone and charged Rs 28,000."""
    r = compute(use_new_regime=True, other_income_paise=11_80_000 * R, capital_gains_stcg_paise=40_000 * R)
    assert r.rebate_87a_paise == 46_000 * R
    assert r.tax_before_cess_paise == 20_000 * R


@pytest.mark.parametrize("income_rupees", [0, 3_00_000, 5_00_000, 5_00_001, 8_00_000, 12_00_000, 12_10_000, 12_70_000, 20_00_000])
@pytest.mark.parametrize("regime", ["old", "new"])
def test_with_no_special_rate_tax_the_rebate_is_the_old_function(income_rupees, regime):
    """The new function adds the special-rate tax and the cap; with neither it must be the function it replaced."""
    rates = rates_for(FY)
    rule = rates.new_regime_rebate if regime == "new" else rates.old_regime_rebate
    income = income_rupees * R
    tax = income // 10
    assert rebate_87a_paise(income, slab_tax=tax, other_tax=0, rule=rule, cap_at_slab_tax=regime == "new") == \
        tax - apply_rebate_87a(income, tax, rule)


# ── residence ─────────────────────────────────────────────────────────────────

def test_a_non_resident_gets_no_rebate_and_is_told_why():
    """Rs 4.5 lakh of other income, old regime: Rs 10,000 slab tax, which a resident's rebate wipes out."""
    resident = compute(use_new_regime=False, other_income_paise=4_50_000 * R)
    assert resident.total_tax_paise == 0
    non_resident = compute(use_new_regime=False, other_income_paise=4_50_000 * R, is_resident=False)
    assert non_resident.rebate_87a_paise == 0 and non_resident.rebate_87a_applies is False
    assert non_resident.total_tax_paise == 10_400 * R
    assert any("individual resident in India" in w for w in non_resident.entity_workings)


def test_a_non_resident_senior_is_charged_on_the_general_slabs():
    """Rs 6 lakh, old regime. A resident senior's nil band is Rs 3 lakh: Rs 10,000 + Rs 20,000 = Rs 30,000. The general slabs give
    Rs 12,500 + Rs 20,000 = Rs 32,500, and a non-resident senior is charged on those."""
    senior = compute(use_new_regime=False, other_income_paise=6 * L, is_senior_citizen=True)
    general = compute(use_new_regime=False, other_income_paise=6 * L)
    non_resident = compute(use_new_regime=False, other_income_paise=6 * L, is_senior_citizen=True, is_resident=False)
    assert senior.tax_before_cess_paise == 30_000 * R and general.tax_before_cess_paise == 32_500 * R
    assert non_resident.tax_before_cess_paise == general.tax_before_cess_paise
    assert any("being a resident in India" in w for w in non_resident.warnings)


@pytest.mark.parametrize("claim,section", [
    (dict(has_disabled_dependant=True), "§80DD"),
    (dict(specified_disease_spend_paise=20_000 * R), "§80DDB"),
    (dict(assessee_is_disabled=True), "§80U"),
])
def test_a_relief_for_residents_only_is_refused_for_a_non_resident(claim, section):
    r = compute(use_new_regime=False, other_income_paise=8 * L, is_resident=False,
                chapter_vi_a=ChapterVIAClaims(**claim))
    assert any(e.startswith(section) and "not resident" in e for e in r.validation_errors), r.validation_errors
    resident = compute(use_new_regime=False, other_income_paise=8 * L, chapter_vi_a=ChapterVIAClaims(**claim))
    assert not resident.validation_errors
