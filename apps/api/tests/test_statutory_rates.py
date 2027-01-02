"""
domain.income_tax.statutory_rates — unit tests against hand-worked examples.

This is pure computation logic (no database involved), so exhaustive unit
tests against known-correct worked figures are the appropriate verification
method (CLAUDE.md: verify every change using the most appropriate method).
Several of these examples are the well-known illustrations used to explain
Budget 2025's ₹12L new-regime rebate and marginal relief.
"""
from datetime import date

import pytest

from domain.income_tax.statutory_rates import (
    YearNotHeld, fy_rate_gap,
    LATEST_VERIFIED_FY, RATES_BY_FY, current_fy, rates_for, slab_tax_paise,
    apply_rebate_87a, apply_surcharge_with_marginal_relief, cess_paise,
)


def _slab_tax_fn(slabs):
    return lambda income_paise: slab_tax_paise(income_paise, slabs)

FY = RATES_BY_FY["2025-26"]


def p(rupees: float) -> int:
    return round(rupees * 100)


# ── current_fy / rates_for ────────────────────────────────────────────────────

def test_current_fy_before_april():
    assert current_fy(date(2026, 3, 31)) == "2025-26"


def test_current_fy_after_april():
    assert current_fy(date(2026, 4, 1)) == "2026-27"


def test_rates_for_defaults_to_current_fy():
    assert rates_for() is not None  # smoke: no crash, resolves the real "today"


def test_only_the_year_that_awaits_its_finance_act_is_worked_at_another_years_rates():
    """Section 530 of the 2025 Act: until Parliament has provided for a tax year, the preceding year's provision or the Bill's has effect, whichever favours the
    assessee. No provision puts one year's rates in the place of any other year's, so those are refused (POST-A-998)."""
    assert rates_for("2027-28").fy == "2026-27" and "section 530" in fy_rate_gap("2027-28")
    for fy in ("2030-31", "2020-21", "2014-15"):
        with pytest.raises(YearNotHeld, match=f"FY {fy}, so nothing is worked out for it. The years held are FY 2021-22 to FY 2026-27"):
            rates_for(fy)


def test_every_route_says_it_in_words():
    """One handler for the whole API, so a route that reaches a year with no rates answers with the sentence and not with a failure."""
    import asyncio
    import json
    import main
    assert main.app.exception_handlers[YearNotHeld] is main.year_not_held_handler
    answer = asyncio.run(main.year_not_held_handler(None, YearNotHeld("No rates.")))
    assert answer.status_code == 422 and json.loads(answer.body) == {"success": False, "data": None, "error": "No rates.", "detail": "No rates."}


def test_fy_2026_27_is_verified_against_the_finance_act_2026():
    """Read on 05-12-2026 (POST-A-626): s. 202(1) and s. 156 of the Income-tax
    Act 2025 for the new regime and the rebates, s. 19(1) Sl. No. 2 for the
    standard deduction, the Finance Act 2026's First Schedule Part I-B for the
    old regime and surcharge, s. 3(4)(b) Sl. No. 10 for the 25% cap, ss. 196 to
    198 for capital gains and s. 3(15)/(16) for cess. Every figure is FY
    2025-26's, found in the text."""
    r = RATES_BY_FY["2026-27"]
    assert r.verified is True
    prior = RATES_BY_FY["2025-26"]
    for field in ("new_regime_slabs", "old_regime_slabs_general", "old_regime_slabs_senior",
                  "old_regime_slabs_very_senior", "new_regime_standard_deduction_paise",
                  "old_regime_standard_deduction_paise", "new_regime_rebate", "old_regime_rebate",
                  "surcharge_brackets", "new_regime_surcharge_cap_percent",
                  "capital_gains_surcharge_cap_percent", "stcg_111a_rate_bps", "ltcg_112a_rate_bps",
                  "ltcg_112a_exemption_paise", "ltcg_112_other_rate_bps", "cess_percent"):
        assert getattr(r, field) == getattr(prior, field), field
    assert LATEST_VERIFIED_FY == "2026-27"


def test_fy_2025_26_is_verified():
    assert RATES_BY_FY["2025-26"].verified is True


# ── Capital gains rates (R3.1 — migrated out of itr_engine.py's inline
# constants into this registry) ──────────────────────────────────────────────

def test_capital_gains_rates_match_the_pre_migration_constants():
    """Sections 111A/112A/112 — the exact values itr_engine.py used to
    hardcode inline before R3.1. Rates are in basis points (1250 = 12.5%)."""
    assert FY.stcg_111a_rate_bps == 2000          # 20%
    assert FY.ltcg_112a_rate_bps == 1250          # 12.5%
    assert FY.ltcg_112a_exemption_paise == 125_000_00  # ₹1,25,000
    assert FY.ltcg_112_other_rate_bps == 1250     # 12.5%


def test_capital_gains_rates_carried_forward_to_fy_2026_27():
    fy2627 = RATES_BY_FY["2026-27"]
    assert fy2627.stcg_111a_rate_bps == FY.stcg_111a_rate_bps
    assert fy2627.ltcg_112a_rate_bps == FY.ltcg_112a_rate_bps
    assert fy2627.ltcg_112a_exemption_paise == FY.ltcg_112a_exemption_paise
    assert fy2627.ltcg_112_other_rate_bps == FY.ltcg_112_other_rate_bps


# ── slab_tax_paise — new regime ──────────────────────────────────────────────

def test_new_regime_zero_below_4l():
    assert slab_tax_paise(p(400_000), FY.new_regime_slabs) == 0


def test_new_regime_at_12l_boundary():
    # 4-8L @5% = 20,000; 8-12L @10% = 40,000 -> 60,000
    assert slab_tax_paise(p(1_200_000), FY.new_regime_slabs) == p(60_000)


def test_new_regime_top_bracket():
    # 0-4L=0, 4-8L@5%=20k, 8-12L@10%=40k, 12-16L@15%=60k, 16-20L@20%=80k,
    # 20-24L@25%=1,00,000, >24L@30% on the remainder
    income = p(2_500_000)
    expected = p(20_000 + 40_000 + 60_000 + 80_000 + 1_00_000) + p(100_000) * 30 // 100
    assert slab_tax_paise(income, FY.new_regime_slabs) == expected


def test_old_regime_general_at_10l():
    # 2.5-5L@5%=12,500; 5-10L@20%=1,00,000
    assert slab_tax_paise(p(1_000_000), FY.old_regime_slabs_general) == p(1_12_500)


def test_old_regime_senior_has_3l_nil_band():
    # Senior: 0-3L nil (not 0-2.5L) -- ₹2,90,000 must be zero tax.
    assert slab_tax_paise(p(2_90_000), FY.old_regime_slabs_senior) == 0
    assert slab_tax_paise(p(2_90_000), FY.old_regime_slabs_general) > 0


def test_old_regime_very_senior_has_5l_nil_band():
    assert slab_tax_paise(p(4_90_000), FY.old_regime_slabs_very_senior) == 0


# ── §87A rebate + marginal relief ─────────────────────────────────────────────

def test_new_regime_87a_full_rebate_at_exactly_12l():
    tax = slab_tax_paise(p(12_00_000), FY.new_regime_slabs)
    assert tax == p(60_000)
    assert apply_rebate_87a(p(12_00_000), tax, FY.new_regime_rebate) == 0


def test_new_regime_87a_marginal_relief_famous_example():
    """Textbook Budget-2025 example: at ₹12,10,000 (₹10,000 over the rebate
    ceiling), slab tax would be ₹61,500 -- but marginal relief caps the tax at
    the ₹10,000 excess income itself, not the full slab tax."""
    income = p(12_10_000)
    tax = slab_tax_paise(income, FY.new_regime_slabs)
    assert tax == p(61_500)
    relieved = apply_rebate_87a(income, tax, FY.new_regime_rebate)
    assert relieved == p(10_000)


def test_new_regime_87a_marginal_relief_exhausts_once_excess_exceeds_slab_tax():
    """Far enough above the ceiling, marginal relief no longer helps -- the
    assessee just pays ordinary slab tax once it's below the excess-income cap."""
    income = p(20_00_000)
    tax = slab_tax_paise(income, FY.new_regime_slabs)
    relieved = apply_rebate_87a(income, tax, FY.new_regime_rebate)
    assert relieved == tax  # far above 12L, marginal relief cap (8L excess) exceeds tax, so no relief applied


def test_old_regime_87a_full_rebate_at_exactly_5l():
    tax = slab_tax_paise(p(5_00_000), FY.old_regime_slabs_general)
    assert tax == p(12_500)
    assert apply_rebate_87a(p(5_00_000), tax, FY.old_regime_rebate) == 0


def test_old_regime_87a_is_a_hard_cliff_above_5l():
    """The old regime's Section 87A has NO marginal-relief proviso — that
    proviso (Finance Act 2023/2025) is expressly conditioned on income
    chargeable under Section 115BAC(1A), i.e. the new regime. Crossing
    ₹5,00,000 by ₹10,000 forfeits the entire ₹12,500 rebate: full slab tax
    is payable. (Caught by adversarial review — an earlier draft wrongly
    generalized the new regime's relief to both regimes.)"""
    income = p(5_10_000)
    tax = slab_tax_paise(income, FY.old_regime_slabs_general)
    assert tax == p(14_500)  # 12,500 + 20% of 10,000
    after_rebate = apply_rebate_87a(income, tax, FY.old_regime_rebate)
    assert after_rebate == tax  # no rebate, no relief — the statutory cliff


def test_marginal_relief_flags_encode_the_statute():
    assert FY.new_regime_rebate.marginal_relief is True   # 115BAC(1A) proviso
    assert FY.old_regime_rebate.marginal_relief is False  # no proviso — cliff


# ── Surcharge with marginal relief ────────────────────────────────────────────

def test_no_surcharge_below_50l():
    tax = slab_tax_paise(p(40_00_000), FY.old_regime_slabs_general)
    surcharge = apply_surcharge_with_marginal_relief(
        p(40_00_000), tax, FY.surcharge_brackets, None, _slab_tax_fn(FY.old_regime_slabs_general))
    assert surcharge == 0


def test_surcharge_marginal_relief_just_above_50l():
    """Crossing ₹50L by ₹10,000 must not cost more than ₹10,000 in extra
    tax+surcharge -- the classic surcharge marginal-relief guarantee."""
    tax_at_threshold = slab_tax_paise(p(50_00_000), FY.old_regime_slabs_general)
    income = p(50_10_000)
    tax = slab_tax_paise(income, FY.old_regime_slabs_general)
    surcharge = apply_surcharge_with_marginal_relief(
        income, tax, FY.surcharge_brackets, None, _slab_tax_fn(FY.old_regime_slabs_general))
    total_at_threshold = tax_at_threshold  # no surcharge at/below 50L
    total_with_surcharge = tax + surcharge
    assert total_with_surcharge - total_at_threshold == p(10_000)


def test_surcharge_full_rate_far_above_threshold():
    """Well clear of the marginal-relief zone, surcharge is the plain bracket
    rate. Exactly ₹2,00,00,000 does not EXCEED the ₹2 Cr threshold, so the
    15% (>1 Cr) bracket applies here, not the 25% (>2 Cr) one."""
    tax = slab_tax_paise(p(2_00_00_000), FY.old_regime_slabs_general)  # 2 Cr
    surcharge = apply_surcharge_with_marginal_relief(
        p(2_00_00_000), tax, FY.surcharge_brackets, None, _slab_tax_fn(FY.old_regime_slabs_general))
    assert surcharge == tax * 15 // 100


def test_new_regime_surcharge_capped_at_25_percent_even_above_5cr():
    tax = slab_tax_paise(p(6_00_00_000), FY.new_regime_slabs)  # 6 Cr, would be 37% under old regime
    surcharge = apply_surcharge_with_marginal_relief(
        p(6_00_00_000), tax, FY.surcharge_brackets, FY.new_regime_surcharge_cap_percent,
        _slab_tax_fn(FY.new_regime_slabs))
    assert surcharge == tax * 25 // 100


def test_old_regime_surcharge_uncapped_37_percent_above_5cr():
    tax = slab_tax_paise(p(6_00_00_000), FY.old_regime_slabs_general)
    surcharge = apply_surcharge_with_marginal_relief(
        p(6_00_00_000), tax, FY.surcharge_brackets, None, _slab_tax_fn(FY.old_regime_slabs_general))
    assert surcharge == tax * 37 // 100


# ── Cess ──────────────────────────────────────────────────────────────────────

def test_cess_is_4_percent_of_tax_plus_surcharge():
    assert cess_paise(p(1_00_000), FY) == p(4_000)


def test_cess_never_negative():
    assert cess_paise(-500, FY) == 0
