"""Credit carried forward under the 1961 Act's §115JAA is set off from tax year 2026-27 by s. 206(3) or (4) of the
Income-tax Act 2025, as the Finance Act 2026 (s. 59(b)) substituted them (POST-A-637).

Read on 12-12-2026 (IST) in docs/compliance/sources/income-tax/finance-act-2026-part-1.txt:
  * s. 206(3): a domestic company that has exercised the option under s. 200(5) or s. 201(2) sets the credit off up to 25%
    of the tax payable on its total income, carries the rest forward, and never beyond the fifteenth tax year after the
    credit first became allowable;
  * s. 206(4): a foreign company sets it off where its tax exceeds the minimum alternate tax under s. 206(1), to the extent
    of the difference;
  * s. 206(3)(d) and (4)(d): neither reaches a successor LLP.
What the text read does not settle is SAID, never guessed: the fifteenth year is the CA's stated last tax year, and a
domestic company that has not opted has nothing set off, with the reason.

Negative control: against the previous code there is no set-off at all, and `self_assessment` took whatever was typed.
"""
from __future__ import annotations


import pytest

from domain.income_tax.minimum_tax import (
    MAT_CREDIT_SET_OFF_FROM_FY, MatCreditBroughtForward as C, set_off_brought_forward_mat_credit as set_off)

LAKH = 1_00_000_00


def _domestic(tax=10 * LAKH, credits=(), regime="115BAA", fy="2026-27"):
    return set_off(fy=fy, assessee_kind="domestic_company", company_regime=regime, tax_on_total_income_paise=tax,
                   minimum_alternate_tax_paise=None, credits=list(credits))


def test_an_opted_domestic_company_sets_off_up_to_a_quarter_of_its_tax_and_carries_the_rest():
    r = _domestic(tax=10 * LAKH, credits=[C(4 * LAKH, "2035-36")])
    assert r.limb == "s. 206(3)"
    assert r.set_off_paise == 10 * LAKH * 25 // 100 == 250_000_00
    assert r.carried_forward_paise == 4 * LAKH - 250_000_00 and r.lapsed_paise == 0
    assert "25% of the tax on total income" in r.reasons[0]


def test_both_options_reach_the_limb_and_a_small_credit_is_set_off_in_full():
    for regime in ("115BAA", "115BAB"):
        r = _domestic(tax=10 * LAKH, credits=[C(1 * LAKH, "2030-31")], regime=regime)
        assert (r.set_off_paise, r.carried_forward_paise) == (1 * LAKH, 0), regime


def test_a_credit_past_its_last_tax_year_has_lapsed_and_the_rest_are_used_in_the_order_listed():
    r = _domestic(tax=8 * LAKH, credits=[C(1 * LAKH, "2025-26"), C(1 * LAKH, "2031-32"), C(2 * LAKH, "2029-30")])
    assert r.lapsed_paise == 1 * LAKH
    # room is 2,00,000: the second credit (listed first among the live ones) is used whole, then 1,00,000 of the third
    assert r.set_off_paise == 2 * LAKH and r.carried_forward_paise == 1 * LAKH
    assert any("has lapsed" in x and "2025-26" in x for x in r.reasons)


def test_the_quarter_never_exceeds_a_quarter_by_rounding():
    r = _domestic(tax=1_000_003, credits=[C(10 * LAKH, "2040-41")])
    assert r.set_off_paise == 250_000 and r.set_off_paise * 4 <= 1_000_003


def test_a_domestic_company_that_has_not_opted_has_nothing_set_off_and_is_told_why():
    r = _domestic(credits=[C(3 * LAKH, "2035-36")], regime="normal")
    assert r.set_off_paise == 0 and r.carried_forward_paise == 3 * LAKH and r.limb == ""
    assert r.gaps and "s. 200(5) or s. 201(2)" in r.gaps[0] and "A CA's reading is needed" in r.gaps[0]


def test_a_foreign_company_sets_off_the_excess_over_the_minimum_and_nothing_without_it():
    r = set_off(fy="2026-27", assessee_kind="foreign_company", company_regime="normal", tax_on_total_income_paise=10 * LAKH,
                minimum_alternate_tax_paise=7 * LAKH, credits=[C(5 * LAKH, "2035-36")])
    assert r.limb == "s. 206(4)" and r.set_off_paise == 3 * LAKH and r.carried_forward_paise == 2 * LAKH
    r = set_off(fy="2026-27", assessee_kind="foreign_company", company_regime="normal", tax_on_total_income_paise=10 * LAKH,
                minimum_alternate_tax_paise=None, credits=[C(5 * LAKH, "2035-36")])
    assert r.set_off_paise == 0 and r.gaps and "s. 206(4)" in r.gaps[0]


def test_a_successor_llp_carries_none_of_it():
    r = set_off(fy="2026-27", assessee_kind="llp", company_regime="normal", tax_on_total_income_paise=10 * LAKH,
                minimum_alternate_tax_paise=None, credits=[C(5 * LAKH, "2035-36")])
    assert (r.set_off_paise, r.carried_forward_paise) == (0, 0)
    assert "s. 206(3)(d) and (4)(d)" in r.reasons[0]


def test_before_tax_year_2026_27_nothing_is_set_off_and_the_gap_is_said():
    assert MAT_CREDIT_SET_OFF_FROM_FY == "2026-27"
    r = _domestic(credits=[C(3 * LAKH, "2035-36")], fy="2025-26")
    assert r.set_off_paise == 0 and r.gaps and "not computed here" in r.gaps[0]


def test_no_credit_is_no_answer_at_all():
    r = _domestic(credits=[C(0, "2035-36")])
    assert (r.set_off_paise, r.carried_forward_paise, r.lapsed_paise, r.limb, r.reasons, r.gaps) == (0, 0, 0, "", (), ())


# ── the engine ──────────────────────────────────────────────────────────────

def _engine(**over):
    from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
    base = dict(fy="2026-27", assessee_kind="domestic_company", company_regime="115BAA", business_income_paise=50 * LAKH,
                tds_deducted_paise=0, advance_tax_paid_paise=0)
    base.update(over)
    return ITREngine().compute(ITRComputeRequest(**base))


def test_the_engine_sets_off_the_credit_against_what_is_left_to_pay_and_not_the_charge():
    plain = _engine()
    got = _engine(mat_credit_brought_forward=[{"amount_paise": 100 * LAKH, "last_tax_year": "2035-36"}])
    assert got.total_tax_paise == plain.total_tax_paise, "the charge is unchanged"
    assert got.mat_credit_set_off_paise == plain.total_tax_paise * 25 // 100
    assert got.net_payable_paise == plain.net_payable_paise - got.mat_credit_set_off_paise
    assert got.mat_credit_limb == "s. 206(3)" and got.mat_credit_reasons


def test_the_engine_says_why_nothing_is_set_off_for_a_company_that_has_not_opted():
    got = _engine(company_regime="normal", mat_credit_brought_forward=[{"amount_paise": 5 * LAKH, "last_tax_year": "2035-36"}])
    assert got.mat_credit_set_off_paise == 0
    assert any("s. 200(5) or s. 201(2)" in w for w in got.warnings)


def test_an_individual_with_a_credit_entered_is_told_it_is_a_companys():
    got = _engine(assessee_kind="individual", company_regime="normal", business_income_paise=10 * LAKH,
                  mat_credit_brought_forward=[{"amount_paise": 5 * LAKH, "last_tax_year": "2035-36"}])
    assert any("§115JAA is a company's" in w for w in got.warnings)


def test_the_route_takes_each_credit_with_a_checked_tax_year_and_answers_with_the_set_off():
    from pydantic import ValidationError
    from models import income_tax_requests
    from tests import seams
    income_tax_requests.MatCreditIn(amount_paise=1, last_tax_year="2035-36")
    with pytest.raises(ValidationError):
        income_tax_requests.MatCreditIn(amount_paise=1, last_tax_year="2035-37")
    with pytest.raises(ValidationError):
        income_tax_requests.MatCreditIn(amount_paise=-1, last_tax_year="2035-36")
    src = seams.source("income_tax")
    assert "mat_credit_brought_forward=[c.model_dump() for c in req.mat_credit_brought_forward]" in src
    assert '"brought_forward_credit": {' in src
