"""The proviso to s.112(1) and the notified zero coupon bond (POST-A-719, read 15-12-2026 from the stored s.112 and s.2(42A), s.2(48)).

* The proviso to s.112(1): for a transfer "before the 23rd day of July, 2024, being listed securities (other than a unit) or zero
  coupon bond", tax above "ten per cent of the amount of capital gains before giving effect to the provisions of the second proviso
  to section 48" is ignored. So a listed security pays the lower of 20% with indexation and 10% without; a unit does not.
* A bond or debenture has no indexation to compare: a proviso to s.48 (read 25-12-2026) says the second proviso, which indexes,
  shall not apply to "a bond or debenture other than" two Government ones. So a listed bond pays 10%, and any other 20%, of the
  gain as it stands. Until then these tests held a bond at the lower of 10% and 20% of an INDEXED gain it does not have.
* The proviso to s.2(42A) gives "a zero coupon bond" twelve months whether or not it is listed; s.2(48)(c) makes it a bond the
  Central Government notifies, so whether a bond is one is a recorded fact, never inferred.
"""
from __future__ import annotations

from datetime import date
from functools import partial


import pytest

from domain.income_tax.capital_gains_engine import GainNotKnown, compute_capital_gains

#: Nothing was spent on selling, and it is said (POST-A-998): what these tests are about is the other facts.
compute_capital_gains = partial(compute_capital_gains, transfer_expense_paise=0)

ITS_CLIENTS = {"F1": ["c1"]}

L = 100_000 * 100   # Rs 1 lakh in paise


def _ten_percent(paise: int) -> int:
    return (max(0, paise) * 10 + 50) // 100


def test_a_listed_bond_sold_before_the_fork_pays_ten_per_cent_and_an_unlisted_one_twenty():
    """Bought 10-04-2018 for Rs 10 lakh, sold 10-05-2024 for Rs 30 lakh: a Rs 20 lakh gain, Rs 2 lakh of tax listed. Unlisted, the
    same bond pays 20% of the same gain, Rs 4 lakh: s.48 gives it no indexation."""
    listed = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 30 * L, is_listed_security=True)
    assert listed.is_long_term
    assert listed.tax_without_indexation_paise == _ten_percent(listed.gain_paise) == 2 * L
    assert listed.tax_with_indexation_paise is None
    assert listed.tax_liability_paise == 2 * L
    assert "proviso to Section 112(1)" in listed.note
    unlisted = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 30 * L, is_listed_security=False,
                                     is_zero_coupon_bond=False)
    assert unlisted.tax_liability_paise == 4 * L and unlisted.tax_with_indexation_paise is None


def test_where_indexation_is_cheaper_the_indexed_figure_stands_for_a_listed_security_that_is_not_a_bond():
    """Rs 10 lakh to Rs 15 lakh over the same years: 20% of the indexed gain is below 10% of the plain gain. A listed security
    that is neither a unit nor a bond is recorded as another asset."""
    r = compute_capital_gains("other", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 15 * L, is_listed_security=True)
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
    """Bought 01-03-2023, sold 01-06-2024: fifteen months, before the fork. Unlisted and not recorded as a zero coupon bond it is
    short-term; recorded as one it is long-term. From 23-07-2024 s.50AA(b) deems an unlisted bond short-term "Notwithstanding
    anything contained in clause (42A) of section 2", and a zero coupon bond is a bond, so only a LISTED one keeps the period."""
    as_zcb = compute_capital_gains("bonds", date(2023, 3, 1), date(2024, 6, 1), 10 * L, 12 * L,
                                   is_listed_security=False, is_zero_coupon_bond=True)
    assert as_zcb.is_long_term is True
    not_zcb = compute_capital_gains("bonds", date(2023, 3, 1), date(2024, 6, 1), 10 * L, 12 * L,
                                    is_listed_security=False, is_zero_coupon_bond=False)
    assert not_zcb.is_long_term is False and not not_zcb.gaps
    for listed, long_term in ((False, False), (True, True)):
        after = compute_capital_gains("bonds", date(2023, 6, 1), date(2024, 9, 1), 10 * L, 12 * L,
                                      is_listed_security=listed, is_zero_coupon_bond=True)
        assert after.is_long_term is long_term


def test_an_unrecorded_zero_coupon_bond_is_asked_only_where_it_changes_the_answer():
    with pytest.raises(GainNotKnown) as asked:
        compute_capital_gains("bonds", date(2023, 3, 1), date(2024, 6, 1), 10 * L, 12 * L, is_listed_security=False)
    assert len(asked.value.questions) == 1 and "zero coupon bond" in asked.value.questions[0]
    other = compute_capital_gains("other", date(2023, 3, 1), date(2024, 6, 1), 10 * L, 12 * L, is_listed_security=False)
    assert other.is_long_term is False, "a bond is its own kind on the same list, so another asset is not asked whether it is one"
    long_held = compute_capital_gains("bonds", date(2015, 6, 1), date(2025, 9, 1), 10 * L, 12 * L, is_listed_security=False)
    assert long_held.gaps == (), "after the fork s.50AA reaches every unlisted bond, zero coupon or not"


def test_a_zero_coupon_bond_sold_before_the_fork_takes_the_cap():
    r = compute_capital_gains("bonds", date(2018, 4, 10), date(2024, 5, 10), 10 * L, 30 * L,
                              is_listed_security=False, is_zero_coupon_bond=True)
    assert r.tax_liability_paise == 2 * L


def test_the_register_stores_the_fact_and_classifies_with_it():
    """POST-A-741 (migration 851): the register stores whether a bond is a notified zero coupon bond, and the entry is
    classified with it. It refused the field until 18-12-2026, because it had no column to keep it in.

    An unlisted bond bought 10-01-2023 and sold 10-03-2024 is held fourteen months: short-term as an ordinary bond
    (thirty-six months for an unlisted one before 23-07-2024), long-term as a notified zero coupon bond (the proviso to
    s.2(42A) gives it twelve months)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    from routers import income_tax as IT
    app = FastAPI()
    app.include_router(IT.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "F1", "role": "Partner", "email": "p@f1.test"}
    c = TestClient(app)
    base = dict(asset_type="bonds", purchase_date="2023-01-10", sale_date="2024-03-10", purchase_cost_paise=10 * L,
                sale_value_paise=12 * L, client_id="c1", asset_description="Bond", is_listed_security=False, transfer_expense_paise=0)
    zero = c.post("/api/income-tax/capital-gains", json={**base, "is_zero_coupon_bond": True}).json()
    plain = c.post("/api/income-tax/capital-gains", json={**base, "is_zero_coupon_bond": False}).json()
    unrecorded = c.post("/api/income-tax/capital-gains", json=base)
    assert zero["success"] and zero["data"]["is_zero_coupon_bond"] is True and zero["data"]["gain_type"] == "LTCG"
    assert plain["data"]["is_zero_coupon_bond"] is False and plain["data"]["gain_type"] == "STCG"
    assert unrecorded.status_code == 422 and "Say this first" in unrecorded.text and "zero coupon bond" in unrecorded.text
