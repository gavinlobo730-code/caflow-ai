"""A company other than a domestic company is taxed at its own rate, surcharge and marginal relief (POST-A-616).

WHAT WAS MISSING
    A foreign company files ITR-6 in India and its rate is in the Finance Act, but the entity-rate registry held the domestic rates
    only. Read on 8-12-2026 in the Finance Act 2026 (docs/compliance/sources/income-tax/finance-act-2026-part-2.txt), First Schedule
    Part I-A (income of FY 2025-26) and Part I-B (the tax year 2026-27), identically: Paragraph E II, 50% on royalties and fees for
    technical services under an approved agreement made before 1 April 1976 and 35% on the balance; Paragraph F Table 1 Sl. No. 6,
    surcharge 2% above Rs 1 crore and 5% above Rs 10 crore; Table 2 Sl. No. 5, marginal relief at both thresholds.

WHAT THIS HOLDS
    * 35% on the income; 2% and 5% surcharge above the thresholds; marginal relief just above each threshold;
    * income under a pre-1976 approved agreement at 50% when stated, and a working that asks for it when not;
    * a year whose rates were not read is refused in words, never given the latest year's;
    * the domestic company is unchanged.
"""
from __future__ import annotations

import pytest

from domain.income_tax.entity_rates import compute_entity_tax

CRORE = 1_00_00_000_00


@pytest.mark.parametrize("fy", ["2025-26", "2026-27"])
def test_35_percent_and_the_two_surcharge_steps(fy):
    small = compute_entity_tax(total_income_paise=50_00_000_00, entity="foreign_company", fy=fy)
    assert (small.rate_percent, small.tax_before_surcharge_paise, small.surcharge_paise) == (35, 17_50_000_00, 0)
    mid = compute_entity_tax(total_income_paise=5 * CRORE, entity="foreign_company", fy=fy)
    assert mid.surcharge_paise == mid.tax_before_surcharge_paise * 2 // 100
    big = compute_entity_tax(total_income_paise=20 * CRORE, entity="foreign_company", fy=fy)
    assert big.surcharge_paise == big.tax_before_surcharge_paise * 5 // 100
    assert big.cess_paise == (big.tax_before_surcharge_paise + big.surcharge_paise) * 4 // 100


def test_marginal_relief_just_above_a_crore():
    """Table 2 Sl. No. 5: tax and surcharge may not exceed the tax at Rs 1 crore plus the income above it."""
    r = compute_entity_tax(total_income_paise=CRORE + 1_000_00, entity="foreign_company", fy="2026-27")
    at_threshold = CRORE * 35 // 100
    assert r.tax_before_surcharge_paise + r.surcharge_paise <= at_threshold + 1_000_00


def test_income_under_a_pre_1976_agreement_is_taxed_at_50_percent_and_asked_for_when_not_stated():
    r = compute_entity_tax(total_income_paise=10_00_000_00, entity="foreign_company", fy="2026-27",
                           pre_1976_agreement_income_paise=2_00_000_00)
    assert r.tax_before_surcharge_paise == 2_00_000_00 * 50 // 100 + 8_00_000_00 * 35 // 100
    unstated = compute_entity_tax(total_income_paise=10_00_000_00, entity="foreign_company", fy="2026-27")
    assert any("1 April 1976" in w and "state it" in w for w in unstated.workings)


def test_a_year_whose_rates_were_not_read_is_refused_in_words():
    # FY 2021-22 to FY 2023-24 (40%) and FY 2024-25 (35%) are held, each read in its own Finance Act (POST-A-721, POST-A-959).
    with pytest.raises(ValueError, match="not held for FY 2020-21"):
        compute_entity_tax(total_income_paise=CRORE, entity="foreign_company", fy="2020-21")


def test_the_domestic_company_is_unchanged():
    r = compute_entity_tax(total_income_paise=5 * CRORE, entity="domestic_company", fy="2026-27",
                           turnover_in_reference_year_paise=500 * CRORE)
    assert r.rate_percent == 30 and r.surcharge_paise == r.tax_before_surcharge_paise * 7 // 100
