"""Relief where gratuity, compensation for ending the employment or a commuted pension pushes a year's tax up: section 89, by averaging (POST-B-166).

`arrears.py` works the relief on salary of earlier years, by comparing two totals. These three are worked another way, by RATE:

    THE RULE (read 28-12-2026): Rule 21A(1)(b) to (d) with (3) to (5) of the Income-tax Rules 1962; rule 73(1), Table Sl. Nos. 2 to 5, of the
    Income-tax Rules 2026, which writes the same thing as a formula: "Relief = C x (R1 - RAvg), if R1 exceeds RAvg".
        R1    the average rate of tax on the year's total income, the payment in it: its tax divided by the income;
        RAvg  the average of the average rates of the years just before, each worked with an equal part of the payment added to that year's income.

    WHO                                                                      YEARS LOOKED BACK    PART ADDED TO EACH
    Gratuity for past services of 5 years or more and less than 15           2                    one-half
    Gratuity for past services of 15 years or more                           3                    one-third
    Compensation for ending the employment, after 3 years or more of
      continuous service AND with 3 years or more of the term unexpired      3                    one-third
    Commuted pension                                                         3                    one-third
    Any other profit in lieu of salary                                       the Board may allow relief (Rule 21A(6); rule 73(2)); there is no formula

    Only the part of the payment that is in the total income counts ("included in the total income"), so an exempt part is left out before this is asked.

    VOLUNTARY RETIREMENT. The proviso to section 89 (section 157(2) of the 2025 Act): no relief on money received on voluntary retirement if the exemption
    of section 10(10C) was claimed on it, "in respect of such, or any other, assessment year".

    TAX is the whole tax of the year, surcharge and cess in it, as `arrears.py` has it for the same rule. The Act's definition divides "the amount of
    income-tax calculated on the total income" by that income and does not mention cess; the same measure is used on both sides of the comparison.

It computes; it writes nothing and files nothing.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

Rates are exact fractions; amounts are integer paise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Optional

from core.ist_clock import preceding_fy
from domain.income_tax.statutory_rates import surcharge_printed_otherwise
from domain.payroll import arrears
from domain.tds import vocabulary

GRATUITY, COMPENSATION, PENSION, OTHER = "gratuity", "compensation", "commuted_pension", "other"
KINDS: dict[str, str] = {
    GRATUITY: "Gratuity", COMPENSATION: "Compensation for ending the employment", PENSION: "Commuted pension", OTHER: "Any other profit in lieu of salary",
}
#: The least service and the least unexpired term compensation needs, and gratuity's two bands.
COMPENSATION_YEARS, GRATUITY_FROM, GRATUITY_THIRDS_FROM = 3, 5, 15


@dataclass(frozen=True)
class EarlierYear:
    fy: str
    total_income_paise: Optional[int] = None
    use_new_regime: Optional[bool] = None


@dataclass
class AveragedRelief:
    relief_paise: int = 0
    available: bool = False
    blocked_reason: str = ""
    receipt_year_rate_percent: str = ""
    average_rate_percent: str = ""
    years: list[str] = field(default_factory=list)
    per_year: list[dict] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _percent(rate: Fraction) -> str:
    """A rate to two decimals, for a person."""
    return f"{Decimal((rate * 10_000 + Fraction(1, 2)).__floor__()).scaleb(-2)}%"


def _years_before(fy: str, count: int) -> list[str]:
    out: list[str] = []
    for _ in range(count):
        out.append(preceding_fy(out[-1] if out else fy))
    return out


def look_back(kind: str, *, service_years: Optional[int], unexpired_years: Optional[int], act_2025: bool) -> tuple[int, str]:
    """(how many earlier years the rule averages, or 0; why it gives nothing)."""
    rule = "rule 73(1) of the Income-tax Rules 2026" if act_2025 else "Rule 21A(1)"
    if kind == PENSION:
        return 3, ""
    if kind == GRATUITY:
        if service_years is None:
            return 0, "The years of past service decide which years are averaged, and they are not entered."
        if service_years < GRATUITY_FROM:
            return 0, f"{rule} reaches gratuity for past services of at least {GRATUITY_FROM} years."
        return (3 if service_years >= GRATUITY_THIRDS_FROM else 2), ""
    if kind == COMPENSATION:
        if service_years is None or unexpired_years is None:
            return 0, "The years of continuous service and the years of the term left to run decide whether the rule reaches this, and one is not entered."
        if service_years < COMPENSATION_YEARS or unexpired_years < COMPENSATION_YEARS:
            return 0, (f"{rule} reaches compensation only after at least {COMPENSATION_YEARS} years of continuous service and with at least {COMPENSATION_YEARS} years "
                       "of the term of employment left to run.")
        return 3, ""
    board = "rule 73(2) of the Income-tax Rules 2026" if act_2025 else "Rule 21A(6)"
    return 0, f"There is no formula for this payment: {board} leaves the relief to the Board, on the circumstances of the case."


def compute(*, kind: str, amount_in_income_paise: int, receipt_fy: str, total_income_receipt_year_paise: Optional[int], use_new_regime: Optional[bool], earlier: list[EarlierYear],
            service_years: Optional[int] = None, unexpired_years: Optional[int] = None, voluntary_retirement_exemption_claimed: Optional[bool] = False,
            form_acknowledgement: Optional[str] = None) -> AveragedRelief:
    """The relief on one payment. `total_income_receipt_year_paise` includes the payment."""
    out = AveragedRelief()
    act_2025 = vocabulary.act_for_fy(receipt_fy) == vocabulary.ACT_2025
    if kind == COMPENSATION and voluntary_retirement_exemption_claimed:
        out.blocked_reason = (
            ("Section 157(2) of the Income-tax Act 2025" if act_2025 else "The proviso to section 89") + " allows no relief on money received on voluntary "
            "retirement where the exemption for it was claimed, in this year or in any other.")
        return out
    if kind == COMPENSATION and voluntary_retirement_exemption_claimed is None:
        out.blocked_reason = ("Say whether this is money received on voluntary retirement for which the exemption was claimed, in this year or in any other: no relief is allowed "
                              "on it where it was.")
        return out
    count, why_not = look_back(kind, service_years=service_years, unexpired_years=unexpired_years, act_2025=act_2025)
    if not count:
        out.blocked_reason = why_not
        return out
    out.years = _years_before(receipt_fy, count)
    receipt_regime, unsaid = arrears.regime_of(receipt_fy, use_new_regime)
    if total_income_receipt_year_paise is None:
        unsaid = f"Enter the total income of {receipt_fy}, the year of receipt, with the payment in it."
    if receipt_regime is None or total_income_receipt_year_paise is None:
        out.blocked_reason = unsaid or ""
        return out
    if amount_in_income_paise <= 0 or total_income_receipt_year_paise < amount_in_income_paise:
        out.blocked_reason = "The total income of the year of receipt has the payment in it, so it cannot be less than the payment."
        return out
    if not arrears.rates_exist_for(receipt_fy):
        out.blocked_reason = f"The product holds no tax rates for {receipt_fy}, the year of receipt. They have to be added from that year's Finance Act first."
        return out
    refused = arrears.year_refusal(receipt_fy, receipt_regime)
    if refused:
        out.blocked_reason = refused
        return out

    r1 = Fraction(arrears.tax_of_a_year(total_income_receipt_year_paise, receipt_fy, receipt_regime), total_income_receipt_year_paise)
    rates = _earlier_rates(out, {e.fy: e for e in earlier}, amount_in_income_paise, count)
    if out.gaps:
        out.blocked_reason = "The relief cannot be worked out until what is listed below is entered."
        return out
    average = sum(rates, Fraction(0)) / count
    out.receipt_year_rate_percent, out.average_rate_percent = _percent(r1), _percent(average)
    out.relief_paise = max(0, (amount_in_income_paise * (r1 - average)).__floor__())
    if not (form_acknowledgement or "").strip():
        out.blocked_reason = arrears.without_the_form(out.relief_paise, receipt_fy)
        return out
    out.available = True
    return out


def _earlier_rates(out: AveragedRelief, given: dict[str, EarlierYear], amount_paise: int, count: int) -> list[Fraction]:
    """Each earlier year's average rate with its part of the payment added; what is missing goes on `out.gaps`."""
    rates = []
    part = amount_paise // count
    for fy in out.years:
        year = given.get(fy)
        if not arrears.rates_exist_for(fy):
            out.gaps.append(f"{fy}: the product holds no tax rates for that year, and the rule averages each year at its own rates.")
            continue
        if year is None or year.total_income_paise is None:
            out.gaps.append(f"{fy}: the employee's total income for that year is not entered. It comes from their own return, not from payroll.")
            continue
        regime, unsaid = arrears.regime_of(fy, year.use_new_regime)
        if regime is None:
            out.gaps.append(unsaid or "")
            continue
        income = max(0, year.total_income_paise) + part
        refused = arrears.year_refusal(fy, regime)
        if refused:
            out.gaps.append(refused)
            continue
        printed = surcharge_printed_otherwise(fy, income)
        if printed:
            out.notes.append(printed)
        tax = arrears.tax_of_a_year(income, fy, regime)
        rate = Fraction(tax, income) if income else Fraction(0)
        rates.append(rate)
        out.per_year.append({"fy": fy, "regime": "new" if regime else "old", "income_with_its_part_paise": income, "tax_paise": tax, "rate_percent": _percent(rate)})
    return rates
