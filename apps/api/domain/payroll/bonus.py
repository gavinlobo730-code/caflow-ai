"""
Statutory bonus: the Code on Wages 2019, Chapter IV (sections 26 to 41), which repealed the Payment of Bonus Act 1965 (Code s. 69(1), in
force from 21-11-2025 by S.O. 5322(E)). Both texts' figures and the Code's sections 26 to 29 and 39 are stored in
docs/compliance/sources/labour-codes/.

A debt, not a discretion: the minimum is payable "whether or not the employer has any allocable surplus", within eight months of the year's
close. Only what is above it depends on the surplus.

WHICH LAW (POST-A-666). The accounting year is the year from 1 April (Code s. 2(a)). A year up to 2024-25 is the 1965 Act's; 2026-27 on is the
Code's. The Code commenced INSIDE 2025-26 and nothing held says which law governs that year's bonus, so both are worked out
(`governing_laws`), the employer records which one is followed, and until then the higher is used and both are shown.

WHAT DIFFERS BETWEEN THEM
                    the 1965 Act                          the Code
  wages             s. 2(21): basic plus dearness         s. 2(y): all remuneration less the listed exclusions, with the
                    allowance                             one-half proviso (`wage_base.code_wages`)
  minimum rate      s. 10: 8.33 per cent.                 s. 26(1): eight and one-third per cent., which is one-twelfth
  the floor         Rs 100, or Rs 60 under fifteen        Rs 100 for everybody
  disqualification  s. 9: three grounds                   s. 29: those, and dismissal for conviction for sexual harassment

WHAT THEY SHARE: Rs 21,000 a month to be owed bonus (Act s. 2(13); Code s. 26(1) with S.O. 4711(E)); thirty days' work in the year (Act s. 8;
Code s. 26(1)); a wage above Rs 7,000, or the minimum wage if higher, is taken AS that figure (Act s. 12; Code s. 26(2) with S.O. 4710(E)); and
the twenty per cent. maximum (Act s. 11; Code s. 26(3)).

THE YEAR IS ADDED UP MONTH BY MONTH ("the wages earned by the employee"), from what each month paid. It was today's basic and dearness
allowance times the number of months, so a rise in March re-priced the whole year and a month with unpaid leave counted in full.

THE MINIMUM WAGE IS AN INPUT AND NOT A TABLE. It varies by state, employment and skill and is revised twice a year in most states. Absent, this
module computes on Rs 7,000 and SAYS it did.

BONUS IS NOT TAX-EXEMPT: it is salary under s. 17(1), taxed in the year of receipt, which is why the accounting year is returned beside it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from domain.money_sentence import rupee_text

ACT_1965 = "payment_of_bonus_act_1965"
CODE_2019 = "code_on_wages_2019"
#: The accounting year the Code on Wages commenced inside (21-11-2025).
STRADDLING_YEAR = "2025-26"

LAWS: dict[str, str] = {
    CODE_2019: "The Code on Wages, 2019",
    ACT_1965: "The Payment of Bonus Act 1965, the law before 21-11-2025",
}

# The eligibility ceiling: above it no statutory bonus is owed.
ELIGIBILITY_CEILING_PAISE: int = 21_000 * 100

# The floor on the calculation ceiling. The actual ceiling is the HIGHER of this and the minimum wage.
CALCULATION_FLOOR_PAISE: int = 7_000 * 100

# The band an employer's rate is recorded in, in basis points. 833 is the 1965 Act's own figure; under the Code a year at 833 pays the
# minimum, which is one-twelfth and a little more.
MINIMUM_RATE_BPS: int = 833          # 8.33%
MAXIMUM_RATE_BPS: int = 2000         # 20%

MINIMUM_BONUS_PAISE: int = 100 * 100
MINIMUM_BONUS_UNDER_15_PAISE: int = 60 * 100

# Thirty days' WORK in the accounting year, not thirty calendar days.
QUALIFYING_WORKING_DAYS: int = 30

#: The Code's fourth ground, which the 1965 Act did not have.
CODE_ONLY_GROUND = "conviction_for_sexual_harassment"


def governing_laws(accounting_year: str) -> tuple[str, ...]:
    """The law of an accounting year, or both for the one the Code commenced inside (module docstring)."""
    start = int(str(accounting_year)[:4])
    if start == int(STRADDLING_YEAR[:4]):
        return (CODE_2019, ACT_1965)
    return (ACT_1965,) if start < int(STRADDLING_YEAR[:4]) else (CODE_2019,)


@dataclass(frozen=True)
class MonthWage:
    """One paid month: what its payslip says was earned, and the days that is for."""
    month: str
    #: The month's wages as this law defines them, for the days paid, one-off pay that is wages included.
    earned_paise: int
    #: The same without one-off pay, for the days paid: what the month's RATE is read from.
    recurring_paise: int
    paid_days: int = 26
    working_days: int = 26

    @property
    def rate_paise(self) -> int:
        """The wage for a full month. Read back from what was earned, so it can sit a few paise off the true rate; `above` allows for it."""
        return self.recurring_paise * self.working_days // self.paid_days if self.paid_days > 0 else 0

    def above(self, limit_paise: int) -> bool:
        # Each rounded paisa earned is worth working/paid days when read back as a rate.
        slack = 2 * (self.working_days // self.paid_days + 1) if 0 < self.paid_days < self.working_days else 0
        return self.rate_paise > limit_paise + slack


@dataclass
class BonusResult:
    accounting_year: str = ""
    law: str = ACT_1965
    payable_paise: int = 0
    minimum_paise: int = 0
    maximum_paise: int = 0
    calculation_base_monthly_paise: int = 0
    #: What the rate is applied to: the year's wages, each month taken as no more than the calculation ceiling.
    wages_counted_paise: int = 0
    months_counted: int = 0
    eligible: bool = False
    reasons: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)


def _month_names(months: Iterable[MonthWage]) -> str:
    return ", ".join(m.month for m in months)


def compute_year(
    *,
    accounting_year: str,
    law: str,
    months: Sequence[MonthWage],
    working_days_in_year: int,
    rate_bps: int = MINIMUM_RATE_BPS,
    minimum_wage_monthly_paise: Optional[int] = None,
    under_fifteen: bool = False,
    disqualified_ground: Optional[str] = None,
) -> BonusResult:
    """One employee's bonus for one accounting year under one law.

    `rate_bps` is where the employer's allocable surplus lands them between the minimum and the maximum: their determination from their own
    accounts, not something payroll can derive, so it defaults to the minimum."""
    out = BonusResult(accounting_year=accounting_year, law=law)
    code = law == CODE_2019
    paid = [m for m in months if m.recurring_paise > 0 or m.earned_paise > 0]

    if not paid:
        out.reasons.append("No wages are recorded for this year, so there is nothing to compute bonus on.")
        return out

    # The ceiling is on the wage "per mensem", so it is asked of each month.
    over = [m for m in paid if m.above(ELIGIBILITY_CEILING_PAISE)]
    counted = [m for m in paid if m not in over]
    if not counted:
        out.reasons.append(
            f"A wage of {rupee_text(over[-1].rate_paise)} a month exceeds the "
            f"₹21,000 a month up to which section 26(1) of the Code on Wages "
            f"owes bonus (S.O. 4711(E); section 2(13) of the Payment of Bonus "
            f"Act 1965 before 21-11-2025), so no statutory bonus is owed. An "
            f"employer may still pay an ex gratia, but it is not statutory "
            f"bonus and is not computed here."
        )
        return out

    if disqualified_ground and (code or disqualified_ground != CODE_ONLY_GROUND):
        out.reasons.append(
            "Disqualified under section 29 of the Code on Wages (section 9 of "
            "the Payment of Bonus Act 1965 before 21-11-2025). Dismissal on "
            "one of its grounds forfeits the whole bonus, not a part of it."
        )
        return out

    if working_days_in_year < QUALIFYING_WORKING_DAYS:
        out.reasons.append(
            f"{working_days_in_year} working days in the year. Section 26(1) of "
            f"the Code on Wages requires thirty days' work in the accounting "
            f"year (section 8 of the 1965 Act before 21-11-2025) before any bonus "
            f"is payable."
        )
        return out

    out.eligible = True
    if over:
        out.gaps.append(
            f"The wage was above ₹21,000 a month in {_month_names(over)}, and no text says how a year in which an employee crosses that "
            f"limit is treated. Bonus is worked out on the other {len(counted)} month{'s' if len(counted) != 1 else ''}; check it before paying.")

    if minimum_wage_monthly_paise is None:
        ceiling = CALCULATION_FLOOR_PAISE
        out.gaps.append(
            "Section 26(2) of the Code on Wages computes bonus on ₹7,000 a "
            "month (S.O. 4710(E)) OR the minimum wage fixed by the appropriate "
            "Government, WHICHEVER IS HIGHER (section 12 of the 1965 Act before "
            "21-11-2025). No minimum wage is supplied, so ₹7,000 was used. Where the state's minimum wage for "
            "this employment is higher — and in most states for most scheduled "
            "employments it is — this figure is too low."
        )
    else:
        ceiling = max(CALCULATION_FLOOR_PAISE, max(0, minimum_wage_monthly_paise))

    total = 0
    for m in counted:
        if m.above(ceiling):
            # "As if his wage were such amount", for the days the month was paid for. Rounded up: a statutory minimum is never a paisa short.
            total += -(-ceiling * m.paid_days // m.working_days)
        else:
            total += min(m.earned_paise, ceiling)
    out.wages_counted_paise = total
    out.months_counted = len(counted)
    out.calculation_base_monthly_paise = min(counted[-1].rate_paise, ceiling)

    # Eight and one-third per cent. is one-twelfth exactly, taken up to the next paisa; the 1965 Act's figure is 8.33 per cent.
    share = -(-total // 12) if code else total * MINIMUM_RATE_BPS // 10000
    floor = MINIMUM_BONUS_UNDER_15_PAISE if under_fifteen and not code else MINIMUM_BONUS_PAISE
    out.minimum_paise = max(share, floor)
    out.maximum_paise = max(total * MAXIMUM_RATE_BPS // 10000, out.minimum_paise)
    if floor > share and any(m.paid_days < m.working_days for m in counted):
        out.gaps.append(
            f"The minimum of {rupee_text(floor)} is more than the percentage gives, and section 27 of the Code on Wages (section 13 of the 1965 Act "
            f"before 21-11-2025) reduces it in proportion where the employee did not work every working day. That reduction is not worked out here.")

    rate = max(MINIMUM_RATE_BPS, min(MAXIMUM_RATE_BPS, int(rate_bps)))
    if rate != rate_bps:
        lowest = "eight and one-third per cent." if code else "8.33%"
        out.gaps.append(
            f"A rate of {rate_bps / 100:.2f}% was asked for; section 26(1) and "
            f"(3) of the Code on Wages (sections 10 and 11 of the 1965 Act before "
            f"21-11-2025) confine bonus to between {lowest} and 20%, so "
            f"{rate / 100:.2f}% was used."
        )
    out.payable_paise = min(max(total * rate // 10000, out.minimum_paise), out.maximum_paise)
    return out


@dataclass
class YearBonus:
    """An employee's bonus for a year: the figure used, and the other law's where the year has two."""
    used: BonusResult
    other: Optional[BonusResult] = None
    #: Whether the two laws give a different answer and nobody has recorded which one is followed.
    undecided: bool = False


def settle(results: Sequence[BonusResult], recorded: Optional[str]) -> YearBonus:
    """Which result is used. One law: that one. Two: the recorded one, and until one is recorded the higher, because the lower may be a debt
    under-stated. Where both give the same answer nothing is undecided."""
    if len(results) == 1:
        return YearBonus(used=results[0])
    if recorded:
        used = next(r for r in results if r.law == recorded)
        return YearBonus(used=used, other=next(r for r in results if r is not used))
    first, second = results
    same = (first.eligible, first.payable_paise) == (second.eligible, second.payable_paise)
    used = second if second.payable_paise > first.payable_paise else first
    return YearBonus(used=used, other=second if used is first else first, undecided=not same)


def undecided_sentence(answer: YearBonus) -> str:
    """The two figures, for the line of an employee whose bonus turns on which law governs the year."""
    assert answer.other is not None
    names = {CODE_2019: "the Code on Wages", ACT_1965: "the Payment of Bonus Act 1965 (the law before 21-11-2025)"}
    return (f"{rupee_text(answer.used.payable_paise)} under {names[answer.used.law]}, {rupee_text(answer.other.payable_paise)} under "
            f"{names[answer.other.law]}. The Code took the Act's place inside this year and no text says which governs it, so the higher is used "
            f"until the employer's answer is recorded.")


def compute(
    *,
    accounting_year: str,
    monthly_salary_paise: int,
    months_worked: int,
    working_days_in_year: int,
    rate_bps: int = MINIMUM_RATE_BPS,
    minimum_wage_monthly_paise: int | None = None,
    under_fifteen: bool = False,
    disqualified_ground: str | None = None,
    law: str,
) -> BonusResult:
    """`compute_year` for a number of equal full months at one wage: a leaver's settlement, whose last months have no payslip yet."""
    months = max(0, min(12, int(months_worked)))
    wage = max(0, int(monthly_salary_paise))
    return compute_year(
        accounting_year=accounting_year, law=law,
        months=[MonthWage(month=str(i + 1), earned_paise=wage, recurring_paise=wage) for i in range(months)],
        working_days_in_year=working_days_in_year, rate_bps=rate_bps, minimum_wage_monthly_paise=minimum_wage_monthly_paise,
        under_fifteen=under_fifteen, disqualified_ground=disqualified_ground)
