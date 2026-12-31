"""The surcharge just above a step, and the two steps that leave capital gains out (POST-A-732, income tax).

Finance Act 2026, First Schedule Part I-A Paragraph F (assessment year 2026-27): the total payable may not exceed "Uo + Vo",
where Uo is "the total amount payable as income-tax and surcharge, if applicable, on an amount as specified in column C" and Vo
the income above that amount. The Finance Act 2025's Part I says the same for the year before ("income-tax and surcharge on a
total income of one crore rupees"). The engine took Uo as the tax alone, so above every step but the first it forgave the
surcharge already due at the step.

Table 1 Sl. No. 1 of the same Paragraph charges 25% and 37% where the total income "(excluding dividend income or capital gains
under the provisions of sections 111A, 112 and 112A of the said Act)" exceeds Rs 2 crore and Rs 5 crore, and 15% where the total
income including them exceeds Rs 2 crore "but is not covered". The engine tested the whole total income.
"""
import re
from pathlib import Path

import pytest

from domain.income_tax.entity_rates import compute_entity_tax
from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
from domain.income_tax.minimum_tax import compute_mat
from domain.income_tax.statutory_rates import (
    RATES_BY_FY, apply_surcharge_with_marginal_relief, resolve_surcharge_bracket, slab_tax_paise, surcharge_where_gains_are_capped,
)

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
RUPEE = 100
LAKH = 1_00_000 * RUPEE
CRORE = 100 * LAKH
YEARS = ["2025-26", "2026-27"]


def text(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def compute(fy="2025-26", new=True, **k):
    return ITREngine().compute(ITRComputeRequest(fy=fy, use_new_regime=new, **k))


def test_the_stored_acts_say_income_tax_and_surcharge_at_the_step():
    fa26 = text("finance-act-2026-part-2.txt")
    assert "Uo= the total amount payable as income-tax and surcharge, if applicable, on an amount as specified in column C" in fa26
    fa25 = text("finance-act-2025.txt")
    assert ("income-tax and surcharge on a total income of one crore rupees by more than the amount of income that exceeds one "
            "crore rupees") in fa25
    assert ("income-tax and surcharge on a total income of ten crore rupees by more than the amount of income that exceeds ten "
            "crore rupees") in fa25


@pytest.mark.parametrize("fy", YEARS)
def test_a_company_just_above_ten_crore_pays_no_less_than_at_ten_crore(fy):
    """30% of Rs 10 crore is Rs 3 crore, and 7% on it Rs 21 lakh: Rs 3.21 crore. At Rs 10.10 crore the most is Rs 3.31 crore, so the
    surcharge is Rs 3.31 crore less Rs 3.03 crore, which is Rs 28 lakh. The engine said Rs 7 lakh."""
    at = compute_entity_tax(total_income_paise=10 * CRORE, entity="domestic_company", fy=fy, turnover_in_reference_year_paise=500 * CRORE)
    above = compute_entity_tax(total_income_paise=10 * CRORE + 10 * LAKH, entity="domestic_company", fy=fy,
                               turnover_in_reference_year_paise=500 * CRORE)
    assert at.surcharge_paise == 21 * LAKH
    assert above.surcharge_paise == 28 * LAKH
    assert above.total_tax_paise > at.total_tax_paise


@pytest.mark.parametrize("fy", YEARS)
@pytest.mark.parametrize("new", [True, False])
@pytest.mark.parametrize("step", [50 * LAKH, CRORE, 2 * CRORE, 5 * CRORE])
def test_more_income_never_means_less_tax_and_never_costs_more_than_the_income(fy, new, step):
    previous = compute(fy, new, business_income_paise=step)
    for extra in (1_000 * RUPEE, 50_000 * RUPEE, LAKH, 3 * LAKH, 10 * LAKH, 40 * LAKH):
        r = compute(fy, new, business_income_paise=step + extra)
        paid = r.tax_before_cess_paise + r.surcharge_paise
        before = previous.tax_before_cess_paise + previous.surcharge_paise
        assert before < paid <= before + extra


def test_the_figure_just_above_one_crore_worked_by_hand():
    """FY 2025-26, new regime. Tax on Rs 1 crore is Rs 25,80,000 and 10% on it Rs 2,58,000: Rs 28,38,000. On Rs 1,01,00,000 the tax is
    Rs 26,10,000 and 15% on it would make Rs 30,01,500; the limit is Rs 28,38,000 + Rs 1,00,000 = Rs 29,38,000, so the
    surcharge is Rs 3,28,000. The engine said Rs 70,000."""
    r = compute(business_income_paise=CRORE + LAKH)
    assert r.tax_before_cess_paise == 26_10_000 * RUPEE
    assert r.surcharge_paise == 3_28_000 * RUPEE


def test_the_new_regime_has_no_step_at_five_crore_so_nothing_is_relieved_there():
    r = compute(business_income_paise=5 * CRORE + 10 * LAKH)
    assert r.surcharge_paise == r.tax_before_cess_paise * 25 // 100


def test_the_minimum_tax_on_book_profit_takes_the_same_limit():
    fy = "2025-26"
    at, above = (compute_mat(book_profit_paise=b, fy=fy) for b in (10 * CRORE, 10 * CRORE + LAKH))
    paid = lambda r: r.minimum_tax_before_surcharge_paise + r.surcharge_paise  # noqa: E731
    assert paid(at) < paid(above) <= paid(at) + LAKH


def test_the_salary_withholding_uses_the_same_limit():
    from services.payroll.slip_engine import _compute_tds_192
    at, above = (_compute_tds_192(i, "2025-26") for i in (CRORE, CRORE + LAKH))
    assert at < above
    assert above == (26_10_000 + 3_28_000) * RUPEE * 104 // 100 // 12


# ── The 25% and 37% steps leave capital gains out ────────────────────────────

def test_the_stored_table_leaves_dividend_and_the_three_gains_out_of_the_two_upper_steps():
    fa26 = text("finance-act-2026-part-2.txt")
    assert "not covered in clauses (iii) and (iv), at the rate of 15 per cent." in fa26
    fa25 = text("finance-act-2025.txt")
    assert ("having a total income (excluding the income by way of dividend or income under the provisions of sections 111A, 112 and "
            "112A of the Income-tax Act) exceeding two crore rupees but not exceeding five crore rupees, at the rate of twenty-five") in fa25
    for fy in YEARS:
        flags = [(b.above_paise, b.leaves_out_capped_income) for b in RATES_BY_FY[fy].surcharge_brackets]
        assert flags == [(50 * LAKH, False), (CRORE, False), (2 * CRORE, True), (5 * CRORE, True)]


@pytest.mark.parametrize("fy", YEARS)
@pytest.mark.parametrize("new", [True, False])
def test_a_large_gain_does_not_lift_the_surcharge_on_other_income_to_25_percent(fy, new):
    """Rs 1.5 crore of business income and a Rs 1.5 crore gain: Rs 3 crore in all, Rs 1.5 crore without the gain. 15% on everything."""
    r = compute(fy, new, business_income_paise=150 * LAKH, capital_gains_ltcg_other_paise=150 * LAKH)
    assert r.surcharge_paise == r.tax_before_cess_paise * 15 // 100


def test_income_of_its_own_above_two_crore_is_still_charged_25_percent_and_the_gain_15():
    r = compute(business_income_paise=3 * CRORE, capital_gains_ltcg_other_paise=CRORE)
    ordinary = r.tax_before_cess_paise - r.capital_gains_tax_paise
    assert r.surcharge_paise == ordinary * 25 // 100 + r.capital_gains_tax_paise * 15 // 100


def test_the_resolver_reads_the_flag_and_not_a_section():
    b = RATES_BY_FY["2025-26"].surcharge_brackets
    assert resolve_surcharge_bracket(3 * CRORE, b, None) == (25, 2 * CRORE)
    assert resolve_surcharge_bracket(3 * CRORE, b, None, capped_income_paise=150 * LAKH) == (15, CRORE)
    assert resolve_surcharge_bracket(6 * CRORE, b, None, capped_income_paise=2 * CRORE) == (25, 2 * CRORE)


# ── The limit where part of the income is a gain ─────────────────────────────

def test_the_part_of_the_limit_every_reading_gives_is_applied_and_the_rest_is_named():
    """Rs 45 lakh of business income and a Rs 5,10,000 gain: Rs 10,000 above Rs 50 lakh. Whichever income makes up the Rs 50 lakh, the tax on
    it is no more than the tax on the whole, so the surcharge is no more than Rs 10,000."""
    r = compute(business_income_paise=45 * LAKH, capital_gains_ltcg_other_paise=5_10_000 * RUPEE)
    assert r.surcharge_paise == 10_000 * RUPEE
    note = [w for w in r.warnings if "which of the income" in w]
    assert len(note) == 1 and "₹3,000" in note[0] and "₹50,00,000" in note[0]


def test_well_above_the_step_nothing_is_limited_and_nothing_is_said():
    r = compute(business_income_paise=70 * LAKH, capital_gains_ltcg_other_paise=10 * LAKH)
    assert r.surcharge_paise == r.tax_before_cess_paise * 10 // 100
    assert not any("which of the income" in w for w in r.warnings)


def test_without_a_gain_the_two_functions_agree():
    rates = RATES_BY_FY["2025-26"]
    tax_on = lambda i: slab_tax_paise(i, rates.new_regime_slabs)  # noqa: E731
    for income in (60 * LAKH, 3 * CRORE):
        plain = apply_surcharge_with_marginal_relief(income, tax_on(income), rates.surcharge_brackets, 25, tax_on)
        mixed, left = surcharge_where_gains_are_capped(income, 0, tax_on(income), 0, rates.surcharge_brackets, 25, 15, 30)
        assert (mixed, left) == (plain, 0)


# ── Dividend, inside other income (POST-A-860) ───────────────────────────────
#
# The Act limits the surcharge on "the amount of income-tax computed in respect of that part of income" and does not say how the
# part is found where dividend is taxed on the slabs. The Department's own ITR-2 utility for AY 2026-27 (V1.5, read 26-12-2026,
# sheet "Tax Calculated", cells V295 to V300 and E332/E353) takes it in proportion: the tax at normal rates times the dividend
# over the aggregate income, the dividend never being more than Other Sources kept after losses.

def test_the_limit_is_on_the_tax_on_that_part_of_the_income():
    fa25 = text("finance-act-2025.txt")
    assert "Provided that in case where the total income includes any income by way of dividend or" in fa25
    assert "the rate of surcharge on the amount of income-tax computed in respect of that part of income shall not exceed fifteen" in fa25


def test_dividend_inside_other_income_is_named_only_where_nobody_said_how_much():
    r = compute(other_income_paise=3 * CRORE)
    assert any("dividend" in w and "15%" in w for w in r.warnings)
    for told in (0, CRORE):
        assert not any("dividend" in w for w in compute(other_income_paise=3 * CRORE, dividend_income_paise=told).warnings)
    assert not any("dividend" in w for w in compute(other_income_paise=90 * LAKH).warnings)
    assert not any("dividend" in w for w in compute(business_income_paise=3 * CRORE).warnings)


def test_a_dividends_share_of_the_slab_tax_bears_15_percent_worked_by_hand():
    """FY 2025-26, new regime: Rs 3 crore of business income and Rs 1 crore of dividend. Tax on Rs 4 crore is Rs 1,15,80,000, a
    quarter of it (Rs 28,95,000) on the dividend. 15% of that is Rs 4,34,250 and 25% of the other Rs 86,85,000 is Rs 21,71,250."""
    r = compute(business_income_paise=3 * CRORE, other_income_paise=CRORE, dividend_income_paise=CRORE)
    assert r.tax_before_cess_paise == 1_15_80_000 * RUPEE
    assert r.surcharge_paise == 26_05_500 * RUPEE
    assert "₹28,95,000 of the slab tax is on the dividend of ₹1,00,00,000" in r.surcharge_basis
    untold = compute(business_income_paise=3 * CRORE, other_income_paise=CRORE)
    assert untold.surcharge_paise == 28_95_000 * RUPEE and untold.surcharge_basis == ""


def test_dividend_does_not_count_towards_the_two_crore():
    """Rs 1.5 crore of business income and Rs 1.5 crore of dividend: Rs 3 crore in all, but only Rs 1.5 crore towards the Rs 2 crore
    step, so 15% on the whole tax of Rs 85,80,000."""
    r = compute(business_income_paise=150 * LAKH, other_income_paise=150 * LAKH, dividend_income_paise=150 * LAKH)
    assert r.surcharge_paise == 12_87_000 * RUPEE
    assert r.surcharge_basis


@pytest.mark.parametrize("fy", YEARS)
@pytest.mark.parametrize("new", [True, False])
def test_no_dividend_changes_nothing_and_more_of_it_never_adds_surcharge(fy, new):
    for total in (60 * LAKH, CRORE + LAKH, 2 * CRORE + LAKH, 3 * CRORE, 5 * CRORE + 2 * LAKH, 9 * CRORE):
        unsaid = compute(fy, new, other_income_paise=total).surcharge_paise
        previous = unsaid
        for tenth in range(0, 11):
            now = compute(fy, new, other_income_paise=total, dividend_income_paise=total * tenth // 10).surcharge_paise
            if tenth == 0:
                assert now == unsaid
            assert 0 <= now <= previous
            previous = now


def test_just_above_five_crore_the_open_reading_is_named_with_its_size():
    """FY 2025-26, old regime: Rs 5,01,00,000 of business income and Rs 1,00,000 of dividend. Tax at Rs 5 crore is Rs 1,48,12,500 and
    25% on it Rs 37,03,125. With the Rs 2,00,000 above, the most payable is Rs 1,87,15,625, so the surcharge is Rs 38,43,125. If the
    dividend is inside the Rs 5 crore, 10% of its Rs 29,625 of the tax there comes off as well: Rs 2,962."""
    r = compute(new=False, business_income_paise=5 * CRORE + LAKH, other_income_paise=LAKH, dividend_income_paise=LAKH)
    assert r.tax_before_cess_paise == 1_48_72_500 * RUPEE
    assert r.surcharge_paise == 38_43_125 * RUPEE
    named = [w for w in r.warnings if "just above ₹5,00,00,000" in w]
    assert len(named) == 1 and "it includes dividend" in named[0] and "₹2,962" in named[0]


def test_dividend_beside_a_gain_leaves_both_out_of_the_steps():
    """Rs 1.5 crore of business income, Rs 1 crore of dividend and Rs 1 crore of s.112A gain: neither counts, so 15% on everything."""
    r = compute(business_income_paise=150 * LAKH, other_income_paise=CRORE, dividend_income_paise=CRORE, capital_gains_ltcg_paise=CRORE)
    assert r.surcharge_paise == r.tax_before_cess_paise * 15 // 100


def test_a_loss_set_off_against_other_sources_takes_the_dividend_down_with_it():
    """The dividend counted is never more than Other Sources kept after the year's losses."""
    whole = compute(new=False, business_income_paise=-CRORE, other_income_paise=4 * CRORE, dividend_income_paise=4 * CRORE)
    assert whole.taxable_income_paise == 3 * CRORE
    assert whole.surcharge_paise == whole.tax_before_cess_paise * 15 // 100


def test_the_computation_refuses_more_dividend_than_the_other_income_it_is_part_of():
    from fastapi import HTTPException
    from models.income_tax_requests import ComputeITRRequest
    from routers.income_tax import compute_itr
    user = {"id": "u", "firm_id": "f", "role": "Partner"}
    with pytest.raises(HTTPException) as refused:
        compute_itr(ComputeITRRequest(fy="2025-26", other_income_paise=LAKH, dividend_income_paise=2 * LAKH), user)
    assert refused.value.status_code == 422 and "more than the other income" in refused.value.detail
    answer = compute_itr(ComputeITRRequest(fy="2025-26", business_income_paise=3 * CRORE, other_income_paise=CRORE,
                                           dividend_income_paise=CRORE), user)
    assert answer["data"]["tax"]["surcharge_paise"] == 26_05_500 * RUPEE
    assert "stops at 15%" in answer["data"]["tax"]["surcharge_basis"]
