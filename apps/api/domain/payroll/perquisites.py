"""
Perquisites — valued under Rule 3 of the Income-tax Rules 1962 (IT Act 1961 §17(2)) up to FY 2025-26, and under Rule 15 of the
Income-tax Rules 2026 (IT Act 2025 s.17(1)) from FY 2026-27.

THE TWO RULES ARE THE SAME RULE WITH DIFFERENT FIGURES, AND THE FIGURES MOVED A LONG WAY (POST-A-761, read 22-12-2026 in both stored
texts). `figures_for(fy)` is the one place that knows which year takes which:

                                                    1962 Rules (to 2025-26)     2026 Rules (from 2026-27)
        car up to 1.6 litres, employer runs it          1,800 a month               5,000 (an electric car too)
        car over 1.6 litres, employer runs it           2,400                       7,000
        car up to 1.6 litres, employee runs it            600                       2,000 (an electric car too)
        car over 1.6 litres, employee runs it             900                       3,000
        a chauffeur                                      +900                      +3,000
        loans not exceeding, in aggregate              20,000                    2,00,000
        food, a meal                                       50                         200
        gifts below, in aggregate for the year          5,000                      15,000

    The accommodation percentages did not move. Until this was read every year took the 1962 column, so a car or a chauffeur was
    under-valued by more than half from April 2026 and a small loan or a gift was charged that the 2026 Rules leave out.

WHY THIS IS THE LAST ANNEXURE II GAP

24Q Annexure II — the input TRACES generates Form 16 Part B from — has a column
for §17(2) perquisites. Payroll could fill in every other column from the
payslips and this one from nothing, so it reported it as a gap. Perquisites are
the employer's to value: the employer provides the car, the flat, the
interest-free loan, and Rule 3 tells the employer what each is worth. No
employee declaration can supply it.

WHAT IS MODELLED, AND WHAT EACH RULE ACTUALLY SAYS (the rule numbers below are the 1962 Rules')

  Rule 3(1) — ACCOMMODATION. Substantially rewritten by Notification 65/2023 of
    18-08-2023, with effect from 01-09-2023. For accommodation OWNED by a
    non-government employer the value is a percentage of salary, by the city's
    population at the 2011 census:

        over 40 lakh                  10%
        over 15 lakh, up to 40 lakh    7.5%
        up to 15 lakh                  5%

    Before that amendment the rates were 15% / 10% / 7.5% on 25-lakh and
    10-lakh thresholds taken from the 2001 census. A payroll still using those
    over-values the perquisite by half, so the rates are FY-versioned here
    rather than written as constants.

    Where the employer TAKES THE ACCOMMODATION ON LEASE the value is the lower
    of the actual rent and 10% of salary. Either way it is reduced by rent the
    employee actually pays.

  Rule 3(2) — MOTOR CAR. A table, not a formula, and the figures are monthly:

        employer's car, employer bears running costs, part-personal use
            engine up to 1.6 litre      1,800 a month
            engine over 1.6 litre       2,400 a month
        employer's car, EMPLOYEE bears running costs, part-personal use
            engine up to 1.6 litre        600 a month
            engine over 1.6 litre         900 a month
        a driver, in either case         +900 a month

    Wholly official use is nil, subject to the records the rule requires.
    Wholly personal use (Sl. No. 1(b)) is the employer's actual running and
    maintenance expenditure for the year, the chauffeur's pay included, plus 10%
    a year of the car's actual cost, less what the employee is charged. Both are
    the employer's own figures, so they are inputs and the case is reported
    where either is missing (POST-B-169).

    ONLY Sl. No. 1(b) IS REDUCED BY WHAT THE EMPLOYEE PAYS. The part-use figures
    are fixed amounts and the table says "as reduced by any amount charged from
    the employee" beside 1(b) alone, in the 1962 Rules and the 2026 Rules alike.
    A charge was taken off the part-use figure until 23-12-2026, which
    under-valued it.

  Rule 3(7)(i) — INTEREST-FREE OR CONCESSIONAL LOAN. Interest at the State Bank
    of India's rate for the same kind of loan AS ON THE FIRST DAY of the
    previous year, less interest actually charged, on the maximum outstanding
    monthly balance. Nothing is chargeable where the aggregate of such loans
    does not exceed ₹20,000, or for medical treatment of a specified disease.

    SBI publishes that rate for 1 April of each year by kind of loan (`sbi_loan_rates`, which also says why the MCLR is not
    it). It is an input: most kinds have a range that depends on the borrower, so where it is absent this module refuses the
    valuation and lists SBI's figures for the year rather than choosing one.

  Rule 3(7)(iii) — FREE OR CONCESSIONAL FOOD: exempt to ₹50 per meal.
  Rule 3(7)(iv) — GIFTS. The value is "the sum equal to the amount of such gift", and it is nil where the year's gifts are
    BELOW ₹5,000 in aggregate. The words give a threshold and not a deduction: once the year reaches the limit the whole
    amount is the value. This module said the opposite until POST-A-761 (₹6,000 taxed as to ₹1,000) with no text behind it.
    Charging only the excess is nevertheless common, so the CA may choose it, and the answer always states the other figure.

WHAT "SALARY" MEANS HERE

Not gross, and not §17(1). The Explanation to Rule 3 defines it for this rule as
basic, dearness allowance where the terms of employment so provide, bonus,
commission, fees and all taxable allowances — but EXCLUDING dearness allowance
that does not enter retirement benefits, the employer's provident fund
contribution, allowances exempt under §10, and the value of the perquisites
themselves. Passing gross inflates every percentage-based valuation, so the
caller supplies this figure explicitly and it is named for what it is.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from domain.money_sentence import rupee_text, rupee_whole_text
from domain.money_text import percent_text

# ── Rule 3(1), as substituted by Notification 65/2023 w.e.f. 01-09-2023 ──────
# (population threshold in lakh, percentage of salary in basis points)
ACCOMMODATION_RATES_FROM_2023_24: tuple[tuple[int, int], ...] = (
    (40, 1000),    # over 40 lakh -> 10%
    (15, 750),     # over 15 lakh, up to 40 -> 7.5%
    (0, 500),      # up to 15 lakh -> 5%
)
# The pre-amendment table, kept so a year before FY 2023-24 is valued at the
# rates that applied to it rather than at today's.
ACCOMMODATION_RATES_BEFORE_2023_24: tuple[tuple[int, int], ...] = (
    (25, 1500),    # over 25 lakh -> 15%
    (10, 1000),    # over 10 lakh, up to 25 -> 10%
    (0, 750),      # up to 10 lakh -> 7.5%
)
# The first financial year in which the substituted rates apply throughout.
# (The notification took effect 01-09-2023, part way through FY 2023-24; a
# valuation spanning that date needs apportioning, which is flagged rather than
# silently done one way or the other.)
ACCOMMODATION_NEW_RATES_FROM_FY: str = "2024-25"
ACCOMMODATION_TRANSITION_FY: str = "2023-24"

# Rule 3(1) — employer-leased accommodation: lower of actual rent and this. The rule before 01-09-2023 took 15 per cent. of salary for every
# leased house; it was valued at 10 until POST-C-012 held this module to CBDT's own worked example (Circular 17/2014, Annexure I, Example 5).
LEASED_ACCOMMODATION_CAP_BPS: int = 1000                 # 10% of salary, from 01-09-2023
LEASED_ACCOMMODATION_CAP_BEFORE_2023_24_BPS: int = 1500  # 15% of salary, before it

CAR_ENGINE_LITRES_THRESHOLD: float = 1.6


@dataclass(frozen=True)
class RuleFigures:
    """The rupee figures and the rule references of one set of Rules. Amounts in paise; the car table is per calendar month."""
    car_small_employer_bears: int
    car_large_employer_bears: int
    car_small_employee_bears: int
    car_large_employee_bears: int
    car_driver: int
    electric_car_is_small: bool      # the 2026 table's first column reads "or the motor car is an electric vehicle"
    loan_limit: int                  # nil where the aggregate does not EXCEED this
    meal_limit: int
    gift_limit: int                  # nil where the aggregate is BELOW this
    accommodation_rule: str
    car_rule: str
    car_private_rule: str
    loan_rule: str
    meal_rule: str
    gift_rule: str
    disease_rule: str


# Income-tax Rules 1962, rule 3 (docs/compliance/sources/income-tax/income-tax-rules-1962-part-1.txt).
FIGURES_1962 = RuleFigures(
    car_small_employer_bears=1_800_00, car_large_employer_bears=2_400_00,
    car_small_employee_bears=600_00, car_large_employee_bears=900_00, car_driver=900_00, electric_car_is_small=False,
    loan_limit=20_000_00, meal_limit=50_00, gift_limit=5_000_00,
    accommodation_rule="Rule 3(1)", car_rule="Rule 3(2)", car_private_rule="Rule 3(2) Sl. No. 1(b)",
    loan_rule="Rule 3(7)(i)", meal_rule="Rule 3(7)(iii)", gift_rule="Rule 3(7)(iv)", disease_rule="rule 3A")
# Income-tax Rules 2026, rule 15 (income-tax-rules-2026-pages-001-100.txt): Table II for the car, Table IV for the rest.
FIGURES_2026 = RuleFigures(
    car_small_employer_bears=5_000_00, car_large_employer_bears=7_000_00,
    car_small_employee_bears=2_000_00, car_large_employee_bears=3_000_00, car_driver=3_000_00, electric_car_is_small=True,
    loan_limit=2_00_000_00, meal_limit=200_00, gift_limit=15_000_00,
    accommodation_rule="Rule 15(2)", car_rule="Rule 15(3)", car_private_rule="Rule 15(3) Table II Sl. No. 1(b)",
    loan_rule="Rule 15(5) Table IV Sl. No. 1", meal_rule="Rule 15(5) Table IV Sl. No. 3",
    gift_rule="Rule 15(5) Table IV Sl. No. 4", disease_rule="rule 18")


def figures_for(fy: str) -> RuleFigures:
    """The Rules a financial year's perquisites are valued under: the Act of the year decides (IT Act 2025 from 1 April 2026)."""
    from domain.tds import vocabulary
    return FIGURES_1962 if vocabulary.act_for_fy(fy) == "1961" else FIGURES_2026


@dataclass
class Perquisite:
    label: str
    value_paise: int = 0
    rule: str = ""
    note: str = ""


@dataclass
class PerquisiteResult:
    items: list[Perquisite] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    @property
    def total_paise(self) -> int:
        return sum(i.value_paise for i in self.items)


def accommodation_rate_bps(fy: str, population_lakh: int) -> tuple[int, str]:
    """(rate in basis points, the note explaining which table was used)."""
    table = (ACCOMMODATION_RATES_FROM_2023_24
             if fy >= ACCOMMODATION_NEW_RATES_FROM_FY
             else ACCOMMODATION_RATES_BEFORE_2023_24)
    which = ("the pre-2023 rates, population at the 2001 census" if table is ACCOMMODATION_RATES_BEFORE_2023_24
             else "the rates in force, population at the 2011 census")
    for threshold, bps in table:
        if population_lakh > threshold:
            return bps, which
    return table[-1][1], which


def value_accommodation(
    *,
    fy: str,
    salary_for_rule_3_paise: int,
    population_lakh: int,
    months: int = 12,
    employer_owns: bool = True,
    actual_lease_rent_paise: int = 0,
    rent_recovered_from_employee_paise: int = 0,
) -> tuple[Perquisite, list[str]]:
    """Rule 3(1) — rent-free or concessional accommodation, non-government."""
    gaps: list[str] = []
    rule = figures_for(fy).accommodation_rule
    months = max(0, min(12, int(months)))
    salary = max(0, salary_for_rule_3_paise) * months // 12

    if fy < ACCOMMODATION_NEW_RATES_FROM_FY:
        # Said, not assumed (25-12-2026; the circular read for this 27-12-2026, POST-C-012): the stored rule 3(1) is the Table substituted
        # from 01-09-2023, and the one before it is held only as CBDT's circular on salary TDS for FY 2014-15 states it.
        gaps.append(
            ("The rates used for a year before 01-09-2023 (15%, 10% and 7.5% of salary, by population at the 2001 census) are "
             if employer_owns else "The 15% of salary used for a leased house for a year before 01-09-2023 is ")
            + "as CBDT's Circular 17/2014 states the rule for FY 2014-15: the rule 3(1) held is the one substituted from that date. Check "
            "the figure against the rule as it stood for the year."
        )

    if fy == ACCOMMODATION_TRANSITION_FY:
        gaps.append(
            "The Income-tax (Eighteenth Amendment) Rules, 2023 substituted the accommodation rates with effect "
            "from 01-09-2023, part way through FY 2023-24. A full-year valuation "
            "for that year needs apportioning between the old and new rates; the "
            "pre-amendment table was used here for the whole year. Check the "
            "split before relying on it."
        )

    if employer_owns:
        bps, which = accommodation_rate_bps(fy, population_lakh)
        gross = salary * bps // 10000
        note = f"{bps / 100:g}% of salary for a city of {population_lakh} lakh ({which})."
    else:
        # Lower of the actual rent and the year's percentage of salary.
        bps = LEASED_ACCOMMODATION_CAP_BPS if fy >= ACCOMMODATION_NEW_RATES_FROM_FY else LEASED_ACCOMMODATION_CAP_BEFORE_2023_24_BPS
        cap = salary * bps // 10000
        rent = max(0, actual_lease_rent_paise)
        gross = min(rent, cap)
        note = ("Taken on lease: the lower of the rent paid "
                f"({rupee_text(rent)}) and {percent_text(bps)} of salary ({rupee_text(cap)}).")

    if fy >= ACCOMMODATION_NEW_RATES_FROM_FY:
        # The third proviso to rule 3(1) and rule 15(2)(d). Said and not worked out: the first year's own value is not held here.
        note += (" Where the same accommodation was also provided in an earlier year, the rule caps this at the first year's value "
                 "raised by the Cost Inflation Index; that cap is not worked out here.")

    value = max(0, gross - max(0, rent_recovered_from_employee_paise))
    return Perquisite(label="Accommodation", value_paise=value,
                      rule=rule, note=note), gaps


#: "the normal wear and tear of a motor-car shall be taken at 10 per cent per annum of the actual cost" (the Explanation to rule 3(2);
#: rule 15(3)(d)).
CAR_WEAR_AND_TEAR_BPS: int = 1000


def _wholly_private_car(figures: RuleFigures, *, months: int, employer_bears: bool, running_paise: int | None,
                        cost_paise: int | None, charged_paise: int) -> tuple[Perquisite | None, list[str]]:
    """Table II Sl. No. 1(b): what the employer spent on it in the year, plus wear and tear, less what the employee was charged."""
    rule = figures.car_private_rule
    if not employer_bears:
        return None, [f"{rule} values a wholly private car whose running and maintenance the employer meets or reimburses. The table has "
                      "no line for one the employee runs, so it is not valued here."]
    missing = [name for name, given in (("the employer's running and maintenance expenditure for the year, the driver's pay included", running_paise),
                                        ("the car's actual cost", cost_paise)) if given is None]
    if missing:
        return None, [f"A car used wholly for private purposes is valued at the actual running and maintenance expenditure plus 10% a year "
                      f"of the car's actual cost, less anything charged to the employee ({rule}). Enter {' and '.join(missing)}."]
    wear = int(cost_paise or 0) * CAR_WEAR_AND_TEAR_BPS * months // (10_000 * 12)
    spent, charged = int(running_paise or 0), max(0, charged_paise)
    note = (f"Wholly private. Running and maintenance {rupee_text(spent)}, plus wear and tear {rupee_text(wear)} (10% a year of "
            f"{rupee_text(int(cost_paise or 0))} for {months} months)" + (f", less {rupee_text(charged)} charged to the employee." if charged else "."))
    return Perquisite(label="Motor car", value_paise=max(0, spent + wear - charged), rule=rule, note=note), []


def value_motor_car(
    *,
    fy: str,
    months: int = 12,
    engine_litres: float = 1.4,
    employer_bears_running_costs: bool = True,
    with_driver: bool = False,
    wholly_official: bool = False,
    wholly_personal: bool = False,
    amount_recovered_paise: int = 0,
    is_electric: bool = False,
    running_expenditure_paise: int | None = None,
    actual_cost_paise: int | None = None,
) -> tuple[Perquisite | None, list[str]]:
    """Rule 3(2), or rule 15(3) from FY 2026-27: a car provided by the employer.

    `running_expenditure_paise` (the year's, chauffeur included) and `actual_cost_paise` are read for a wholly private car only."""
    gaps: list[str] = []
    figures = figures_for(fy)
    months = max(0, min(12, int(months)))

    if wholly_official:
        return Perquisite(
            label="Motor car", value_paise=0, rule=figures.car_rule,
            note="Wholly for official use — nil, provided the employer keeps the "
                 "records the rule requires: details of journeys, and a "
                 "certificate that the expenditure was wholly official."), gaps

    if wholly_personal:
        return _wholly_private_car(
            figures, months=months, employer_bears=employer_bears_running_costs, running_paise=running_expenditure_paise,
            cost_paise=actual_cost_paise, charged_paise=amount_recovered_paise)

    counts_as_small = is_electric and figures.electric_car_is_small
    large = engine_litres > CAR_ENGINE_LITRES_THRESHOLD and not counts_as_small
    if employer_bears_running_costs:
        monthly = figures.car_large_employer_bears if large else figures.car_small_employer_bears
        who = "employer bears the running costs"
    else:
        monthly = figures.car_large_employee_bears if large else figures.car_small_employee_bears
        who = "employee bears the running costs"
    if with_driver:
        monthly += figures.car_driver

    engine = "electric" if counts_as_small else f"engine {'over' if large else 'up to'} 1.6 litre"
    if is_electric and not figures.electric_car_is_small:
        gaps.append("Rule 3(2) sets the car's monthly value by engine size and says nothing about an electric car, so the size "
                    "entered was used. Rule 15(3), from FY 2026-27, puts an electric car with the smaller engines.")
    if amount_recovered_paise > 0:
        gaps.append(f"{rupee_text(amount_recovered_paise)} charged to the employee was not taken off: the table's figure for a car used "
                    f"partly for duty is a fixed amount, and only {figures.car_private_rule} (wholly private use) is reduced by it.")
    return Perquisite(
        label="Motor car", value_paise=monthly * months, rule=figures.car_rule,
        note=(f"Part official, part personal; {who}; {engine}"
              f"{'; with driver' if with_driver else ''}. "
              f"{rupee_whole_text(monthly)} a month for {months} months.")), gaps


def value_concessional_loan(
    *,
    fy: str,
    maximum_monthly_outstanding_paise: int,
    sbi_rate_bps_on_first_day: int | None,
    interest_actually_charged_paise: int = 0,
    months: int = 12,
    for_specified_disease: bool = False,
) -> tuple[Perquisite | None, list[str]]:
    """Rule 3(7)(i), or rule 15(5) Table IV Sl. No. 1 from FY 2026-27: an interest-free or concessional loan."""
    gaps: list[str] = []
    figures = figures_for(fy)
    outstanding = max(0, maximum_monthly_outstanding_paise)

    if for_specified_disease:
        return Perquisite(
            label="Concessional loan", value_paise=0, rule=figures.loan_rule,
            note="Nil — a loan for the medical treatment of a disease specified "
                 f"in {figures.disease_rule} is outside the charge."), gaps

    if outstanding <= figures.loan_limit:
        return Perquisite(
            label="Concessional loan", value_paise=0, rule=figures.loan_rule,
            note=f"Nil — the aggregate does not exceed {rupee_whole_text(figures.loan_limit)}."), gaps

    if sbi_rate_bps_on_first_day is None:
        from domain.payroll.sbi_loan_rates import rates_sentence
        gaps.append(
            f"The loan is not valued yet: {figures.loan_rule} values it at the rate the STATE BANK OF INDIA charged on the first "
            f"day of the year for a loan for the same purpose, less the interest actually charged. {rates_sentence(fy)}"
        )
        return None, gaps

    months = max(0, min(12, int(months)))
    notional = outstanding * max(0, sbi_rate_bps_on_first_day) * months // (10000 * 12)
    value = max(0, notional - max(0, interest_actually_charged_paise))
    return Perquisite(
        label="Concessional loan", value_paise=value, rule=figures.loan_rule,
        note=(f"SBI rate {sbi_rate_bps_on_first_day / 100:g}% on a maximum "
              f"outstanding of {rupee_text(outstanding)} for {months} months, "
              f"less {rupee_text(interest_actually_charged_paise)} charged.")), gaps


def loan_notice(fy: str) -> str:
    """What recording an interest-free loan says about its value as a perquisite, by the Rules of the year it starts in."""
    figures = figures_for(fy)
    return (f"This loan is interest-free, which makes it a perquisite under {figures.loan_rule}: the State Bank of India's rate for "
            "a loan for the same purpose on the first day of the year, less any interest charged. Nothing is chargeable where the "
            f"employee's loans together do not exceed {rupee_whole_text(figures.loan_limit)}. Value it before the last quarter's "
            "salary statement, so that it reaches the employee's salary certificate.")


def value_meals(*, fy: str, meals_provided: int, cost_per_meal_paise: int) -> Perquisite:
    """Rule 3(7)(iii), or rule 15(5) Table IV Sl. No. 3 from FY 2026-27: free food, exempt to a sum a meal."""
    figures = figures_for(fy)
    excess = max(0, cost_per_meal_paise - figures.meal_limit)
    note = f"{rupee_text(cost_per_meal_paise)} a meal, of which {rupee_whole_text(figures.meal_limit)} is exempt."
    if figures is FIGURES_1962:
        # The second proviso to rule 3(7)(iii), which rule 15 does not repeat.
        note += " The exemption for meals given by paid voucher does not reach an employee on the new tax regime."
    return Perquisite(
        label="Free or concessional meals", value_paise=excess * max(0, meals_provided),
        rule=figures.meal_rule, note=note)


def value_gifts(*, fy: str, total_gifts_paise: int, only_the_excess: bool = False) -> Perquisite:
    """Rule 3(7)(iv), or rule 15(5) Table IV Sl. No. 4 from FY 2026-27: gifts and vouchers for the year.

    Nil where the year's aggregate is BELOW the limit, otherwise "the sum equal to the amount of such gift": the whole of it.
    `only_the_excess` is the CA's own choice to charge just what is over the limit, which the rule's words do not say; whichever
    is used, the note states the other figure.
    """
    figures = figures_for(fy)
    total, limit = max(0, total_gifts_paise), figures.gift_limit
    if total < limit:
        return Perquisite(label="Gifts", value_paise=0, rule=figures.gift_rule,
                          note=f"Nil — the year's gifts are below {rupee_whole_text(limit)} in all.")
    excess = total - limit
    if only_the_excess:
        note = (f"Charged on the amount over {rupee_whole_text(limit)}, as chosen. The rule's own words make the whole "
                f"{rupee_text(total)} the value once the year's gifts reach the limit.")
    else:
        note = (f"The year's gifts reach {rupee_whole_text(limit)}, so the rule makes the whole amount the value. If you charge only "
                f"the amount over the limit, it is {rupee_text(excess)}.")
    return Perquisite(label="Gifts", value_paise=excess if only_the_excess else total, rule=figures.gift_rule, note=note)


# ── The statement of perquisites the employee is given (POST-A-629) ─────────────────────────────────────────────────────
#
# READ in the stored texts: rule 26A(2) of the Income-tax Rules 1962 ("a statement giving correct and complete particulars of
# perquisites or profits in lieu of salary and the value thereof in,— (a) relevant columns provided in Form No. 16, if the amount
# of salary paid or payable to the employee is not more than one lakh and fifty thousand rupees; or (b) Form No. 12BA, if ... more
# than one lakh and fifty thousand rupees", salary as rule 3 defines it) and rule 204(2) of the Income-tax Rules 2026, the same
# rule in Form No. 130 and Form No. 123 (salary as rule 15 defines it). The rule's "salary" is its own defined term and not
# payroll's gross, so the sentence names both forms with the condition and chooses neither.
STATEMENT_SALARY_LIMIT_PAISE = 1_50_000_00


def statement_note(fy: str) -> str:
    """Where a year's recorded perquisites reach, and which statement of them the employee is given, by the Act of the year."""
    from domain.tds import vocabulary
    certificate = vocabulary.certificate_form("salary_certificate", fy_label=fy)
    statement = vocabulary.statement_form("salary", fy_label=fy)
    limit = rupee_whole_text(STATEMENT_SALARY_LIMIT_PAISE)
    if vocabulary.act_for_fy(fy) == "1961":
        return (f"These reach the employee's Form {certificate} through {statement} Annexure II. Rule 26A(2) has the employer "
                f"give the employee the particulars of perquisites in the columns of Form {certificate} where the year's salary "
                f"(as rule 3 defines it) is not more than {limit}, and in Form No. 12BA where it is more.")
    return (f"These reach the employee's Form {certificate} through the year's salary statement, Form {statement}. Rule 204(2) "
            f"of the Income-tax Rules 2026 has the employer give the employee the particulars of perquisites in the columns of "
            f"Form {certificate} where the year's salary (as rule 15 defines it) is not more than {limit}, and in Form No. 123 "
            "where it is more.")
