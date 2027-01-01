"""The financial year the clock says it is must be held, and verified, by every rate registry that is read against its Act each year
(POST-A-626).

WHY THIS TEST DEPENDS ON THE DATE, ON PURPOSE
    Every registry falls back to its latest verified year for a year it does not hold, so a missing year is not an error: it is last
    year's rates returned confidently, with a warning a CA may not read. Nothing surfaces that by itself, which is why CLAUDE.md keeps
    an annual checklist. This test is the checklist's alarm: from 1 April it fails until the new year's entries are added and read
    against the Finance Act, and so it stops every merge until somebody does the reading. That is the intended cost.

WHAT IT DOES NOT COVER, AND WHY
    * the Cost Inflation Index, which is notified partway through the year it applies to (usually around June), so its absence in
      April is lawful;
    * payroll's provident fund wage ceiling, which moves by notification on its own date and is a table of notifications rather than
      a year.
"""
from __future__ import annotations

import pytest

from domain.income_tax import entity_rates, minimum_tax, presumptive, statutory_rates, tax_audit
from domain.payroll import statutory as payroll
from domain.tcs import heads as tax_collected
from domain.tds import section_195_rates, section_rates

CURRENT = statutory_rates.current_fy()

REGISTRIES = {
    "income-tax slabs (statutory_rates)": statutory_rates.RATES_BY_FY,
    "firm and company rates (entity_rates)": entity_rates.RATES_BY_FY,
    "presumptive limits (presumptive)": presumptive.LIMITS_BY_FY,
    "MAT and AMT (minimum_tax)": minimum_tax.RATES_BY_FY,
    "TDS on payments to residents (section_rates)": section_rates.TDS_RATES_BY_FY,
    "TDS on payments to non-residents (section_195_rates)": section_195_rates.RATES_BY_FY,
    # FY 2026-27 is the 2025 Act's s. 63, read 17-12-2026 (POST-A-720).
    "tax audit thresholds (tax_audit)": tax_audit.THRESHOLDS_BY_FY,
}


@pytest.mark.parametrize("name", sorted(REGISTRIES))
def test_the_current_year_is_held_and_was_read_against_its_act(name):
    table = REGISTRIES[name]
    assert CURRENT in table, (
        f"{name} does not hold FY {CURRENT}, so every computation for it uses an earlier year's figures. Add the year from its "
        f"Finance Act and mark it verified (CLAUDE.md, 'What has to be updated every financial year').")
    assert table[CURRENT].verified is True, (
        f"{name} holds FY {CURRENT} carried forward and unread. Read it against the Finance Act before marking it verified.")


def test_tax_collected_at_source_holds_the_current_year():
    """Section 394's Table stands until a Finance Act changes it, so the year is added with the same rates only once its Act has been read."""
    assert CURRENT in tax_collected.RATES_BY_FY and tax_collected.LATEST_VERIFIED_FY >= CURRENT


def test_payroll_holds_the_current_year():
    assert CURRENT in payroll.RATES_BY_FY
    assert payroll.LATEST_VERIFIED_FY >= CURRENT
