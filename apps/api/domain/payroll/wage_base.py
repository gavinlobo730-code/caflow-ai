"""The s.2(88) wage base, and the 50% rule that can add allowances back into it.

WHAT THIS IS FOR

    Until 21 November 2025 the PF wage base was, in the code and in the world,
    `basic + DA` — EPF Act s.2(b) and s.6. The four Labour Codes commenced that
    day, the Code on Social Security 2020 subsumed the EPF Act 1952, and it
    adopts its own definition of "wages" for computing provident fund.

    That definition is s.2(88) of the Code on Social Security 2020 (the Code on Wages
    2019 has the same words at s.2(y)): all remuneration, minus a listed set of
    exclusions, with a proviso that caps the exclusions at half of total
    remuneration and DEEMS the excess to be wages.

        wages = (total remuneration - exclusions) + max(0, exclusions - 50%)

    It is best read as A CAP ON EXCLUSIONS, NOT A FLOOR UNDER BASIC. It does not
    require basic to be 50% of CTC; it adds back whatever excess there is.

    Verified 2026-09-04 (docs/compliance/04-mca-epfo-esic.md), including
    searches for a deferral or transitional relief — none. The Code on Social
    Security rules were notified 08-05-2026 and a Ministry notification of
    29-05-2026 re-declared Rs 15,000 as the Chapter III wage ceiling under the
    new Code, so the framework is operative rather than pending.

WHY THE CEILING MEANS THIS IS NARROWER THAN IT SOUNDS

    The wage ceiling was Rs 15,000 until 16-09-2026 and is Rs 25,000 from 17-09-2026 (S.O. 5109(E); statutory.PF_WAGE_CEILINGS). For
    anyone whose basic + DA already reaches the ceiling, `min(wages, ceiling)` makes the add-back irrelevant and the old
    figure was already right. The exposure is employees BELOW the ceiling on a
    low-basic / high-allowance structure — which is the ordinary Indian salary
    structure at exactly those salary levels.

    Worked: total 28,000 as 10,000 basic + 18,000 HRA. Exclusions are 64% of
    total; half is 14,000; the 4,000 excess is deemed wages; wages are 14,000
    rather than 10,000, and employee PF at 12% is 1,680 rather than 1,200 —
    480 a month understated on each side, in somebody's own provident fund.

WHICH COMPONENTS ARE EXCLUDED, AND THE ONE RULE FOR DECIDING

    s.2(88) excludes, at (a) to (k): a statutory bonus not forming part of
    contractual remuneration; the value of house accommodation, light, water,
    medical attendance or other amenity excluded BY GOVERNMENT ORDER; the
    employer's PF/pension contribution and interest on it; conveyance allowance
    or the value of a travelling concession; a sum paid to defray special
    expenses entailed by the nature of the employment; house rent allowance;
    remuneration under an award or settlement; overtime; commission; gratuity on
    termination; and retrenchment compensation, other retirement benefit or ex
    gratia on termination.

    THE 50% CAP APPLIES TO (a) TO (i). Gratuity (j) and retrenchment
    compensation (k) are ring-fenced and never add back — they are exit
    payments, and folding them into a monthly wage test would be nonsense.

    Of the components this product models, exactly TWO are named by the statute
    closely enough to classify without judgement:

        HRA  -> clause (f), "house rent allowance", verbatim
        LTA  -> clause (d), "the value of any travelling concession"

    Everything else defaults to WAGES, and that default is deliberate rather
    than lazy. Two reasons:

      * It is the direction that CANNOT UNDER-DEDUCT. Misclassifying a wage
        component as excluded under-states the base and short-credits an
        employee's provident fund; misclassifying an excluded component as a
        wage over-states it. Only one of those wrongs an employee, and only one
        of them draws s.7Q interest and s.14B damages.
      * The two obvious candidates do not survive reading the clauses. A cash
        MEDICAL ALLOWANCE is not clause (b), which is about amenities in kind
        excluded by a government order. A SPECIAL ALLOWANCE is not clause (e),
        which is about defraying expenses actually entailed by the job, not a
        residual balancing figure — and *RPFC v. Vivekananda Vidyamandir* (2019)
        held allowances paid universally to all employees to be basic wages.

    So a component this module has never heard of is treated as a wage. Adding
    a new EXCLUDED component is a deliberate act requiring a clause to cite.

WHAT IS DELIBERATELY OUT OF THE TEST

    ONE-TIME EARNINGS THAT ARE WAGES (arrears, and an incentive the CA counts as wages). They are added after this
    function and never enter its total. Counting them would raise the one-half and SHRINK the add-back, so leaving
    them out can only leave the base the same or higher.

    ONE-TIME PAYMENTS THE CLAUSE EXCLUDES ARE IN THE TEST SINCE 22-12-2026 (POST-A-524), and this docstring used to say
    the opposite: that leaving out a bonus (a) or a commission (i) was "conservative both ways". It was not. Such a
    payment B is in the excluded total AND in all remuneration, so it raises the add-back by half of B wherever there is
    one: wages of 10,000 with house rent of 8,000 add back nothing, and a commission of 6,000 in the same month makes
    the exclusions 14,000 against a half of 12,000, so 2,000 is deemed wages. The proviso says so ("payments made by
    the employer to the employee under sub-clauses (a) to (i)"), and the Ministry of Labour's FAQs say it of overtime
    and of a statutory bonus (16-03-2026, questions 1 and 8). The text names no period; the MONTH is the Ministry's
    answer ("Monthly", FAQs of 25-10-2026, question 24), which is guidance and not a notification, and the one-time
    earnings screen says that. `one_time_earnings.bundle` decides which rows these are.

    THE EMPLOYER'S OWN PF CONTRIBUTION, clause (c), HAS TWO READINGS AND THE EMPLOYER SAYS WHICH (POST-A-768). The
    proviso counts "payments made by the employer to the employee", and a contribution is paid to the fund. The
    Ministry's FAQs of 16-03-2026 (question 1) count it. `employer_pf_paise` is what the second reading adds to the
    excluded total and to all remuneration, so the wage rises by up to half of it. The contribution itself depends on the
    wage, and no text says how that circle is closed: the caller passes the contribution the wage bears with it left
    out, once, and the screen says so.

    ESI. CONFIRMED 18-12-2026 AND BUILT (POST-A-751): ESIC's circular
    P-11/12/MinistryMol&E/2024-RevII of 11-12-2025 (stored,
    labour-codes/esic-wage-definition-s2-88.txt) applies s.2(88) "for purpose
    under the Code including ESIC" from 21-11-2025, in place of ESI Act
    s.2(22), and rule 19(1) of the Social Security (Central) Rules 2026 charges
    both ESI shares on "the wages payable". So a month this module governs
    takes this same figure as its ESI wage (`services/payroll/contributions._esi_wage_base`),
    which is generally LESS than gross; until then ESI was charged on gross and
    over-stated for anyone with house rent or other excluded allowances above
    the one-half.

    GRATUITY. Worked on this same figure for anyone leaving from 21-11-2025, their
    whole service included (POST-C-132): the Ministry of Labour's published answer
    (FAQs of 25-10-2026, questions 106 and 107), which `gratuity.py` says is not law.
    It takes the rate of pay in force, never a month's payslip.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date

# The four Labour Codes commenced on this day. A payroll month ENDING before it
# is computed on the old EPF Act s.2(b) basis; a month ending on or after it
# uses s.2(88). Verified 2026-09-04.
WAGE_RULE_EFFECTIVE_FROM = date(2025, 11, 21)

# The proviso's cap, in basis points of total remuneration, so the arithmetic
# stays integral. 50% == 5000 bps. It is expressed as a constant because the
# Code lets the appropriate Government notify a different percentage.
EXCLUSION_CAP_BPS = 5000

#: The question the employer answers once for a client, and the two answers with the text each rests on (POST-A-768).
EMPLOYER_PF_QUESTION = ("Does the employer's own PF contribution count toward the one-half in the definition of wages?")
EMPLOYER_PF_READINGS: tuple[dict, ...] = (
    {"value": False, "label": "No, it is left out",
     "source": "The Code's own words: the one-half is tested on \"payments made by the employer to the employee\" (Code on Social "
               "Security, section 2(88), first proviso), and the contribution is paid to the fund."},
    {"value": True, "label": "Yes, it is counted",
     "source": "The Ministry of Labour's answer of 16-03-2026 (Additional FAQs, question 1): \"Only statutory components such as "
               "employer PF and pension contributions and statutory bonus are included\". It is guidance, not a notification. The PF "
               "and ESI wage is then the same or higher."},
)
EMPLOYER_PF_NOTE = ("The contribution depends on the wage and the wage on the contribution, and no text says how to settle that. "
                    "Where it is counted, the contribution used is the one worked out with it left out.")


@dataclass(frozen=True)
class WageBase:
    """The s.2(88) wage figure for one employee for one month, and its working.

    Every field is kept because a CA reconciling a challan needs to see WHY the
    base differs from basic + DA, not just that it does.
    """
    wages_paise: int
    total_remuneration_paise: int
    excluded_paise: int
    deemed_addback_paise: int
    rule_applied: bool

    @property
    def addback_applies(self) -> bool:
        return self.deemed_addback_paise > 0


def _last_day_of(fy_label: str, month: int) -> date:
    """The last day of calendar `month` within `fy_label`.

    The financial year runs April to March, so months 4-12 fall in the label's
    first calendar year and months 1-3 in its second. Used only to decide which
    side of 21-11-2025 a payroll month sits on.
    """
    start_year = int(str(fy_label).split("-")[0])
    year = start_year if month >= 4 else start_year + 1
    return date(year, month, calendar.monthrange(year, month)[1])


def month_end(fy_label: str | None, month: int | None) -> date | None:
    """The last day of a payroll month, or None where the period cannot be read.

    Public because a second reader asks the same question of the same pair: the
    PF election (domain/payroll/pf_wage_election.py) decides whether a month is
    on or after the date an employer's election takes effect, and a month is
    paid as ONE thing, so it is tested on its END exactly as `rule_in_force`
    tests it. Two copies of "which day does this payroll month end on" would be
    two answers about a month that straddles a boundary.

    None, never a guess, for an unknown or malformed period — the caller decides
    what an unreadable month means for its own question.
    """
    if not fy_label or not month:
        return None
    try:
        month = int(month)
        if not 1 <= month <= 12:
            return None
        return _last_day_of(fy_label, month)
    except (ValueError, TypeError, IndexError):
        # None, never a guess, for a period that cannot be read (docstring); the caller decides what that means for its question.
        return None


def rule_in_force(fy_label: str | None, month: int | None) -> bool:
    """Whether s.2(88) governs the PF base for this payroll month.

    Unknown period -> False. That is the pre-Code behaviour, and it is the
    right default for a caller that cannot say which month it is computing:
    silently applying a rule to a period it may not govern would rewrite
    historic payslips.

    The test is on the month END rather than its start, so November 2025 —
    the month the Codes commenced part-way through — is treated as governed.
    A month is paid as one thing; splitting it at the 21st would produce a
    wage base for a fortnight, which no return has a column for.
    """
    if not fy_label or not month:
        return False
    try:
        month = int(month)
        if not 1 <= month <= 12:
            return False
        return _last_day_of(fy_label, month) >= WAGE_RULE_EFFECTIVE_FROM
    except (ValueError, TypeError, IndexError):
        # Unknown period: False, the pre-Code behaviour (docstring). Applying the rule to a month it may not govern would rewrite historic payslips.
        return False


def compute(
    *,
    wage_components_paise: int,
    excluded_components_paise: int,
    pre_code_wages_paise: int | None = None,
    fy_label: str | None = None,
    month: int | None = None,
    employer_pf_paise: int = 0,
) -> WageBase:
    """The s.2(88) wage base for one month.

    `wage_components_paise` is everything that is remuneration and NOT in the
    exclusion list — basic, DA, and by the default above anything unclassified.
    `excluded_components_paise` is the clause (a)-(i) total: HRA, LTA and the month's one-time payments the clause
    excludes.

    `pre_code_wages_paise` is what the EPF Act s.6 charged BEFORE 21-11-2025:
    "basic wages, dearness allowance and retaining allowance". It is a separate
    figure because the two definitions are not the same set — s.2(88) sweeps in
    everything that is not an enumerated exclusion, and s.6 named three things.

    THIS PARAMETER EXISTS BECAUSE THE DOCSTRING USED TO BE FALSE. It said the
    pre-commencement branch "reproduces the old basic + DA exactly", and it did
    only when there were no other allowances: the branch returned
    `wage_components_paise`, into which routers/payroll.py had (correctly, for
    s.2(88)) folded medical, special and other. So an October 2025 month on
    Rs 10,000 basic + Rs 2,000 medical + Rs 3,000 special computed PF on
    Rs 15,000 and deducted Rs 1,800 where s.6 gives Rs 1,200 — a wrong figure
    on every historic month with an allowance, and one that recomputes on
    demand rather than sitting still in a stored slip.

    Left None it falls back to `wage_components_paise`, which keeps the callers
    that genuinely have no other components (and every existing test) reading
    the same. A caller that folds anything beyond basic and DA into
    `wage_components_paise` MUST pass this.
    """
    wage_components_paise = max(0, int(wage_components_paise or 0))
    excluded_components_paise = max(0, int(excluded_components_paise or 0))
    total = wage_components_paise + excluded_components_paise

    if not rule_in_force(fy_label, month):
        # EPF Act s.6 — basic wages + DA + retaining allowance, and nothing
        # else. Not s.2(88)'s "everything that is not an exclusion".
        pre = (wage_components_paise if pre_code_wages_paise is None
               else max(0, int(pre_code_wages_paise or 0)))
        return WageBase(
            wages_paise=pre,
            total_remuneration_paise=total,
            excluded_paise=excluded_components_paise,
            deemed_addback_paise=0,
            rule_applied=False,
        )

    return code_wages(wage_components_paise=wage_components_paise, excluded_components_paise=excluded_components_paise,
                      employer_pf_paise=employer_pf_paise)


def code_wages(*, wage_components_paise: int, excluded_components_paise: int, employer_pf_paise: int = 0) -> WageBase:
    """The Code's own arithmetic, whatever the month: `compute` asks it for a month the Code governs, and the statutory bonus asks it for the
    months of 2025-26 before the Code commenced, when an employer follows the Code for the whole of that year (POST-A-666)."""
    # The employer's own contribution, where the employer's recorded reading counts it: excluded by clause (c), and part of all remuneration.
    excluded_components_paise = max(0, int(excluded_components_paise or 0)) + max(0, int(employer_pf_paise or 0))
    wage_components_paise = max(0, int(wage_components_paise or 0))
    total = wage_components_paise + excluded_components_paise

    # Integer arithmetic throughout (CLAUDE.md: never floating point for money).
    # The half is floored, which resolves an odd-paise total in the direction of
    # a LARGER add-back — the direction that cannot under-deduct.
    cap = (total * EXCLUSION_CAP_BPS) // 10000
    addback = max(0, excluded_components_paise - cap)
    return WageBase(
        wages_paise=wage_components_paise + addback,
        total_remuneration_paise=total,
        excluded_paise=excluded_components_paise,
        deemed_addback_paise=addback,
        rule_applied=True,
    )
