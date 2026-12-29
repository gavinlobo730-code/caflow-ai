"""Tax on the shares of an eligible start-up, paid later (POST-B-127).

THE RULE, READ 28-12-2026
    Shares an eligible start-up (§80-IAC) allots its own employee are a perquisite of the year of allotment (§17(2)(vi)) and are taxed in that year's income.
    What moves is the day the TAX on them is paid: within fourteen days of the earliest of forty-eight months from the end of the assessment year, the sale of
    the shares, and the day the person stops working there (§191(2); the employer's own deduction, §192(1C); a demand, §156(2)). §140A(1)(vi) takes that tax
    out of what is paid with the return, and the return has a line for it: Part B-TTI, "Tax deferred - relatable to income on perquisites referred in section
    17(2)(vi) received from employer, being an eligible start-up".
    The 2025 Act says the same in ss. 391(2), 392(3), 289(3) and 266(2)(g), and counts sixty months from the end of the tax year, which is the same day.

WHAT NO TEXT READ SETTLES
    How much of the year's tax is the tax "on such income". The Act says it is worked at the rates in force for the year of allotment and gives no method; the
    form's own words are "relatable to". Two figures are shown: what the tax falls by without the perquisite, and its share at the average rate. The CA enters
    the one they take, and nothing is put off until they do.

All amounts are integer paise.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any, Callable

from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text

#: From the end of the assessment year; the 2025 Act's sixty months from the end of the tax year is the same day.
MONTHS_FROM_THE_ASSESSMENT_YEAR = 48
DAYS_TO_PAY = 14


def last_day(fy: str) -> date:
    """The latest day the tax on shares allotted in `fy` can be paid, where they are not sold and the person has not left."""
    end_of_assessment_year = int(fy[:4]) + 2
    return date(end_of_assessment_year + MONTHS_FROM_THE_ASSESSMENT_YEAR // 12, 3, 31) + timedelta(days=DAYS_TO_PAY)


def put_off(req: Any, result: Any) -> int:
    """What the CA put off, less what an earlier year's shares make payable now, stated on `result`. Never more than the year's tax."""
    asked, due = max(0, int(req.startup_esop_tax_deferred_paise)), max(0, int(req.startup_esop_tax_due_now_paise))
    if asked and not req.startup_esop_perquisite_paise:
        result.warnings.append("Tax put off on a start-up's shares was entered and no perquisite from those shares is in the salary, so none is put off.")
        asked = 0
    if asked > result.total_tax_paise:
        result.warnings.append(f"The tax put off on a start-up's shares ({rupee_whole_text(asked)}) is more than the year's tax ({rupee_whole_text(result.total_tax_paise)}), "
                               "so it is limited to it.")
        asked = result.total_tax_paise
    result.startup_esop_tax_deferred_paise, result.startup_esop_tax_due_now_paise = asked, due
    return asked - due


def share_of_the_tax(req: Any, result: Any, compute: Callable[[Any], Any]) -> dict:
    """The two figures for the tax on the perquisite, with the last day it can be paid; {} where there is no such perquisite."""
    perquisite = max(0, min(int(req.startup_esop_perquisite_paise), int(req.gross_salary_paise)))
    if not perquisite or not result.taxable_income_paise:
        return {}
    without = compute(replace(req, gross_salary_paise=req.gross_salary_paise - perquisite, startup_esop_perquisite_paise=0, startup_esop_tax_deferred_paise=0,
                              startup_esop_tax_due_now_paise=0))
    by_difference = max(0, result.total_tax_paise - without.total_tax_paise)
    at_average = min(result.total_tax_paise, result.total_tax_paise * perquisite // result.taxable_income_paise)
    return {
        "perquisite_paise": perquisite, "tax_by_difference_paise": by_difference, "tax_at_the_average_rate_paise": at_average,
        "last_day": last_day(req.fy).isoformat(),
        "note": (f"The tax on these shares may be paid later: within fourteen days of the day they are sold, of the day the person leaves the employer, or of the end of "
                 f"forty-eight months from the end of the assessment year, whichever is first, and never after {day_text(last_day(req.fy))} (§191(2)). It is not paid with "
                 f"the return (§140A(1)(vi)). No text read says how the year's tax is shared, so both figures are shown: {rupee_whole_text(by_difference)} is what the tax "
                 f"falls by without them, and {rupee_whole_text(at_average)} is their share at the average rate. Enter the one you take."),
    }
