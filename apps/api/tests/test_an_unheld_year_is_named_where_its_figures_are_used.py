"""An answer built on another year's figures says so, in the answer itself (the no-assumption sweep, POST-A-732, code.md Part 2).

Every registry here answers a year it does not hold with the latest held year's figures. The first batch of the sweep made the
presumptive calculators, the TDS calculator and the s.195 resolution say so; three places still did not:

- P2-3, minimum tax. FY 2026-27's MAT is 14 per cent with no credit under the 2025 Act, and an earlier year's book profit was
  charged at it while the minimum-tax reasons said nothing (the income-tax engine passed the year it had SUBSTITUTED, so even a
  check inside the module could not have seen the year asked).
- P2-10, payroll. The PF, pension, EDLI, administration-charge and ESI rates of an unheld year were FY 2026-27's, with no word in
  the run's gaps (the income-tax half was already named).
- P2-5, the tax audit's presumptive exclusion. The tax-audit module holds years the presumptive one does not (FY 2019-20 to
  2020-21 today; FY 2021-22 to 2024-25 too until POST-A-721 and 959 added them), so the exclusion read FY 2026-27's limits for them
  without a word.

What is NOT asserted: any rate or credit rule of an unheld year. Those are that year's Finance Act's, which is not held, and the
sentence says exactly that rather than stating them.
"""
from __future__ import annotations

import pytest

from domain.income_tax import minimum_tax as mt
from domain.income_tax import presumptive
from domain.income_tax import tax_audit as ta
from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
from domain.payroll import statutory
from tests import seams

UNHELD = "2027-28"   # the year that awaits its Finance Act; any other year not held is refused (POST-A-998)
HELD = "2026-27"
LAKH = ta.LAKH_PAISE
CRORE = ta.CRORE_PAISE


def _note_count(reasons) -> int:
    return sum(1 for r in reasons if r.startswith(f"No minimum-tax figures are held for FY {UNHELD}"))


# ── P2-3: minimum tax ────────────────────────────────────────────────────────

def test_the_years_held_are_the_ones_the_note_is_silent_for():
    assert UNHELD not in mt.RATES_BY_FY and HELD in mt.RATES_BY_FY
    assert mt.year_not_held(HELD) is None
    note = mt.year_not_held(UNHELD)
    assert note and f"FY {UNHELD}" in note and f"FY {mt.LATEST_VERIFIED_FY}'s are used" in note
    assert "not held" in note


def test_mat_for_an_unheld_year_says_whose_rate_it_used():
    r = mt.compute_mat(book_profit_paise=10 * CRORE, fy=UNHELD)
    assert _note_count(r.reasons) == 1 and r.reasons[0].startswith("No minimum-tax figures")
    held = mt.compute_mat(book_profit_paise=10 * CRORE, fy=HELD)
    assert not any(x.startswith("No minimum-tax figures") for x in held.reasons)
    # The figure itself is unchanged: the note says what was used, it does not move a rupee.
    assert r.minimum_tax_paise == held.minimum_tax_paise


def test_an_answer_that_is_not_applicable_still_says_so():
    r = mt.compute_mat(book_profit_paise=10 * CRORE, company_regime="115BAA", fy=UNHELD)
    assert r.applies is False and _note_count(r.reasons) == 1


def test_amt_for_an_unheld_year_says_so_too():
    r = mt.compute_amt(adjusted_total_income_paise=50 * LAKH, assessee="firm", claimed_specified_deduction=True, fy=UNHELD)
    assert _note_count(r.reasons) == 1


def test_the_outcome_carries_the_note_once_though_the_minimum_carries_it_too():
    minimum = mt.compute_mat(book_profit_paise=10 * CRORE, fy=UNHELD)
    out = mt.apply_minimum_tax(regular_tax_paise=0, minimum=minimum, fy=UNHELD)
    assert _note_count(out.reasons) == 1


def test_an_earlier_year_has_no_minimum_tax_and_no_computation():
    for work in (lambda: mt.compute_mat(book_profit_paise=10 * CRORE, fy="2020-21"),
                 lambda: ITREngine().compute(ITRComputeRequest(assessee_kind="domestic_company", business_income_paise=1 * CRORE, fy="2020-21"))):
        with pytest.raises(ValueError, match="are held for FY 2020-21, so nothing is worked out for it"):
            work()


def test_the_income_tax_engine_passes_the_year_asked_so_a_company_sees_it():
    r = ITREngine().compute(ITRComputeRequest(assessee_kind="domestic_company", business_income_paise=1 * CRORE,
                                              book_profit_paise=20 * CRORE, fy=UNHELD))
    assert _note_count(r.minimum_tax_reasons) == 1
    held = ITREngine().compute(ITRComputeRequest(assessee_kind="domestic_company", business_income_paise=1 * CRORE,
                                                 book_profit_paise=20 * CRORE, fy=HELD))
    assert not any(x.startswith("No minimum-tax figures") for x in held.minimum_tax_reasons)


# ── P2-10: payroll's contribution rates ──────────────────────────────────────

def test_payroll_names_an_unheld_year_of_contribution_rates():
    assert UNHELD not in statutory.RATES_BY_FY
    gap = statutory.contribution_rate_gap(UNHELD)
    assert gap and f"FY {UNHELD}" in gap and f"FY {statutory.LATEST_VERIFIED_FY}'s are used" in gap
    assert "wage ceilings are read for the month" in gap
    assert statutory.contribution_rate_gap(HELD) is None


def test_the_payroll_run_lists_it_with_its_other_gaps():
    from services.payroll import slip_gaps
    assert slip_gaps._contribution_rate_gap(UNHELD) == [statutory.contribution_rate_gap(UNHELD)]
    assert slip_gaps._contribution_rate_gap(HELD) == []
    source = seams.source("payroll")
    # Both places a run's gaps are gathered (the run itself and the release re-check) ask it.
    assert source.count("_contribution_rate_gap(") == 3   # the definition and its two callers


# ── P2-5: the tax audit's presumptive exclusion ──────────────────────────────

def test_the_presumptive_exclusion_names_a_year_the_presumptive_module_does_not_hold(monkeypatch):
    """The exclusion reads the presumptive limits for FY 2023-24 to 2025-26 only (before that the proviso had other words, and
    from FY 2026-27 it is the 2025 Act's). All three are held since POST-A-721, so the year is taken out again to hold the rule:
    a year the presumptive module lacks is refused, and the one that awaits its Finance Act is named in the answer (POST-A-998)."""
    assert {"2023-24", "2024-25", "2025-26"} <= set(presumptive.LIMITS_BY_FY)
    for fy in ("2023-24", "2024-25"):
        now_held = ta.answer(nature="business", turnover_paise=180 * LAKH, financial_year=fy, declares_presumptive=True)
        assert now_held.required is False
        assert not any(c.startswith("No section 44AD, 44ADA or 44AE figures") for c in now_held.caveats)
    monkeypatch.delitem(presumptive.LIMITS_BY_FY, "2024-25")
    with pytest.raises(ValueError, match="No presumptive limits are held for FY 2024-25"):
        ta.answer(nature="business", turnover_paise=180 * LAKH, financial_year="2024-25", declares_presumptive=True)
    a = ta.answer(nature="business", turnover_paise=180 * LAKH, financial_year=UNHELD, declares_presumptive=True)
    assert a.required is False and any(f"are held for FY {UNHELD}; FY 2026-27's were used" in c for c in a.caveats)
    held = ta.answer(nature="business", turnover_paise=180 * LAKH, financial_year="2025-26", declares_presumptive=True)
    assert not any(c.startswith("No section 44AD, 44ADA or 44AE figures") for c in held.caveats)
