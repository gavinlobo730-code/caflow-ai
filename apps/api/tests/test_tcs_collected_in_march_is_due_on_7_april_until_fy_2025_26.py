"""The TCS deposit date for March forks by year (POST-A-722, read 17-12-2026).

Rule 37CA(2) of the Income-tax Rules 1962: a collector other than an office of the Government pays "within one week from the last
day of the month in which the collection is made", with no March exception, so March's collection is due on 7 April. Rule 218(2)(a)
of the Income-tax Rules 2026 gives 30 April for anything "debited or received in the month of March" from FY 2026-27. Tax DEDUCTED
in March has been due on 30 April throughout (rule 30(2)), so the TDS date is not the TCS date for an earlier March.
"""
from datetime import date

import pytest

from domain import compliance_engine as ce


@pytest.mark.parametrize("year,month,due", [
    (2026, 3, date(2026, 4, 7)),    # March of FY 2025-26: rule 37CA(2), one week
    (2025, 3, date(2025, 4, 7)),    # March of FY 2024-25
    (2027, 3, date(2027, 4, 30)),   # March of FY 2026-27: rule 218(2)(a)
    (2025, 4, date(2025, 5, 7)),    # any other month: the seventh, both years
    (2026, 4, date(2026, 5, 7)),
    (2026, 12, date(2027, 1, 7)),
])
def test_the_date_follows_the_rule_of_the_year_the_collection_falls_in(year, month, due):
    assert ce.tcs_deposit_due_date(year, month) == due


def test_tax_deducted_in_the_same_march_is_due_later_than_tax_collected():
    assert ce.tds_deposit_due_date(2026, 3) == date(2026, 4, 30)
    assert ce.tcs_deposit_due_date(2026, 3) == date(2026, 4, 7)


def test_the_first_year_of_the_2026_rule_is_named():
    assert ce.TCS_MARCH_ON_30_APRIL_FROM_FY == 2026
