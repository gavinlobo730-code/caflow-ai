"""The fee for an income-tax return furnished late (POST-B-344, its last measure).

READ 28-12-2026, both stored in docs/compliance/sources/income-tax:

    * Income-tax Act 1961 s.234F (`ita-1961-pages-0801-0900.txt`): a person "required to furnish a return of income under section 139" who "fails to do so within
      the time prescribed in sub-section (1)" pays "a sum of five thousand rupees"; where the total income "does not exceed five lakh rupees, the fee ... shall not
      exceed one thousand rupees". That is the text after the Finance Act 2021. The Act as it stood before had two steps by date, and it was not read, so a year before
      FY 2020-21 has no figure here.
    * Income-tax Act 2025 s.428, as the Finance Act 2026 substituted it (`finance-act-2026-part-1.txt`), from tax year 2026-27: Rs 1,000 up to Rs 5,00,000 of total
      income, Rs 5,000 above; and, new, for an audit report not furnished in time, Rs 75,000 "for a delay up to one month" and Rs 1,50,000 "thereafter". Before it the
      audit report's lateness was a PENALTY an officer may levy (s.271B), not a fee, so it has no figure here either.

The fee is for a person REQUIRED to furnish. A company or a firm always is (s.139(1)(a)). Anybody else is where their income passes the limit not chargeable, or on
one of the section's other tests, which are not all known here: so a small income is answered "not known", never Rs 1,000.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

FEE_PAISE = 5_000_00
FEE_SMALL_INCOME_PAISE = 1_000_00
SMALL_INCOME_PAISE = 5_00_000_00

FIRST_FY_READ = "2020-21"
FIRST_TAX_YEAR = "2026-27"

AUDIT_FEE_UP_TO_ONE_MONTH_PAISE = 75_000_00
AUDIT_FEE_AFTER_PAISE = 1_50_000_00


def late_return_fee(financial_year: str, total_income_paise: Optional[int], *, always_files: bool, exempt_up_to_paise: Optional[int]) -> tuple[Optional[int], str]:
    """(the fee, the section it is under), or (None, why there is no figure). `always_files` is a company or a firm. `exempt_up_to_paise` is the year's own limit, None where that year
    is not held: another year's used to be measured against (POST-A-998)."""
    if financial_year < FIRST_FY_READ:
        return None, "The fee for a late return was in two steps by date for this year, which this software does not hold."
    section = "section 428 of the Income-tax Act 2025" if financial_year >= FIRST_TAX_YEAR else "section 234F"
    if total_income_paise is None:
        return None, f"The fee under {section} goes by the total income, and no computation is attached to this return."
    if not always_files:
        if exempt_up_to_paise is None:
            return None, f"The fee under {section} is only for a person who had to file, and the income limit of FY {financial_year} is not held here to say so."
        if total_income_paise <= exempt_up_to_paise:
            return None, f"The fee under {section} is only for a person who had to file, and this total income alone does not say so."
    return (FEE_SMALL_INCOME_PAISE if total_income_paise <= SMALL_INCOME_PAISE else FEE_PAISE), section


def late_audit_report_fee(financial_year: str, due: date, furnished: date) -> tuple[Optional[int], str]:
    """The fee for a tax audit report furnished late, from tax year 2026-27; before it, a penalty and so no figure."""
    if financial_year < FIRST_TAX_YEAR:
        return None, "A late audit report bore a penalty an officer may levy (section 271B), not a fee, so there is no figure."
    if furnished <= due:
        return 0, "section 428 of the Income-tax Act 2025"
    month, year = (due.month % 12) + 1, due.year + due.month // 12
    # "up to one month": to the same day of the next month, or its last day where it has none.
    last = (date(year + month // 12, month % 12 + 1, 1) - date.resolution).day
    within = furnished <= date(year, month, min(due.day, last))
    return (AUDIT_FEE_UP_TO_ONE_MONTH_PAISE if within else AUDIT_FEE_AFTER_PAISE), "section 428 of the Income-tax Act 2025"
