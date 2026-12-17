"""The proviso to s.112(1) and the notified zero coupon bond (POST-A-719, read 15-12-2026 from the stored s.112 and s.2(42A), s.2(48)).

* The proviso to s.112(1): for a transfer "before the 23rd day of July, 2024, being listed securities (other than a unit) or zero
  coupon bond", tax above "ten per cent of the amount of capital gains before giving effect to the provisions of the second proviso
  to section 48" is ignored. So such an asset pays the lower of 20% with indexation and 10% without; a unit does not.
* The proviso to s.2(42A) gives "a zero coupon bond" twelve months whether or not it is listed; s.2(48)(c) makes it a bond the
  Central Government notifies, so whether a bond is one is a recorded fact, never inferred.
"""
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from domain.income_tax.capital_gains_engine import compute_capital_gains

L = 100_000 * 100   # Rs 1 lakh in paise


def _ten_percent(paise: int) -> int:
    return (max(0, paise) * 10 + 50) // 100


def test_a_listed_bond_sold_before_the_fork_pays_the_lower_of_the_two():
    """Bought 10-04-2018 for Rs 10 lakh, sold 10-05-2024 for Rs 30 lakh: a Rs 20 lakh gain. 10% of it is Rs 2 lakh, below 20% of
    the indexed gain, so the proviso caps the tax at Rs 2 lakh. Unlisted, the same bond pays 20% with indexation."""
    listed = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 30 * L, is_listed_security=True)
    assert listed.is_long_term
    assert listed.tax_without_indexation_paise == _ten_percent(listed.gain_paise) == 2 * L
    assert listed.tax_with_indexation_paise > 2 * L
    assert listed.tax_liability_paise == 2 * L
    assert "proviso to Section 112(1)" in listed.note
    unlisted = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 30 * L, is_listed_security=False,
                                     is_zero_coupon_bond=False)
    assert unlisted.tax_liability_paise == listed.tax_with_indexation_paise


def test_where_indexation_is_cheaper_the_indexed_figure_stands():
    """Rs 10 lakh to Rs 15 lakh over the same years: 20% of the indexed gain is below 10% of the plain gain."""
    r = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 15 * L, is_listed_security=True)
    assert r.tax_with_indexation_paise < r.tax_without_indexation_paise
    assert r.tax_liability_paise == r.tax_with_indexation_paise


def test_a_listed_unit_is_outside_the_cap():
    """The proviso says "(other than a unit)". A debt-fund unit bought before 1-4-2023 and sold before the fork stays on 20% with
    indexation, listed or not."""
    r = compute_capital_gains("debt_mf", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 30 * L, is_listed_security=True)
    assert r.tax_with_indexation_paise is None
    assert r.tax_liability_paise > 2 * L


def test_the_cap_ends_with_the_fork():
    r = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 8, 10), 10 * L, 30 * L, is_listed_security=True)
    assert r.tax_rate_percent == 12.5 and r.tax_with_indexation_paise is None


def test_a_notified_zero_coupon_bond_is_long_term_after_twelve_months_listed_or_not():
    """Bought 01-06-2023, sold 01-09-2024: fifteen months. Unlisted and not recorded as a zero coupon bond it is short-term; recorded
    as one it is long-term."""
    as_zcb = compute_capital_gains("bonds", date(2023, 6, 1), date(2024, 9, 1), 10 * L, 12 * L,
                                   is_listed_security=False, is_zero_coupon_bond=True)
    assert as_zcb.is_long_term is True
    not_zcb = compute_capital_gains("bonds", date(2023, 6, 1), date(2024, 9, 1), 10 * L, 12 * L,
                                    is_listed_security=False, is_zero_coupon_bond=False)
    assert not_zcb.is_long_term is False and not not_zcb.gaps


def test_an_unrecorded_zero_coupon_bond_is_named_only_where_it_changes_the_answer():
    unrecorded = compute_capital_gains("bonds", date(2023, 6, 1), date(2024, 9, 1), 10 * L, 12 * L, is_listed_security=False)
    assert unrecorded.is_long_term is False
    assert len(unrecorded.gaps) == 1 and "zero coupon bond" in unrecorded.gaps[0]
    long_held = compute_capital_gains("bonds", date(2015, 6, 1), date(2025, 9, 1), 10 * L, 12 * L, is_listed_security=False)
    assert long_held.gaps == (), "after the fork a held-ten-years bond pays 12.5% either way"


def test_a_zero_coupon_bond_sold_before_the_fork_takes_the_cap():
    r = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 30 * L,
                              is_listed_security=False, is_zero_coupon_bond=True)
    assert r.tax_liability_paise == 2 * L


def test_the_register_refuses_the_fact_it_cannot_store_yet():
    from routers.income_tax import CreateCapitalGainsRequest
    base = dict(asset_type="bonds", purchase_date="2018-04-10", sale_date="2024-05-10", purchase_cost_paise=10 * L,
                sale_value_paise=30 * L, client_id="c1", asset_description="Bond")
    CreateCapitalGainsRequest(**base)
    with pytest.raises(ValidationError, match="does not store whether a bond is a notified zero coupon bond"):
        CreateCapitalGainsRequest(**base, is_zero_coupon_bond=True)
