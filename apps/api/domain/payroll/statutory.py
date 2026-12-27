"""
TODO(compliance): docs/compliance/04-mca-epfo-esic.md
    (1) The administrative charge: S.O. 2011(E) of 21-05-2018 (stored,
        docs/compliance/sources/labour-codes/) fixes 0.50% of pay from
        01-06-2018 with a minimum of Rs 500 a month per establishment (Rs 75
        for a non-functional one with no contributory member), read
        15-12-2026 and confirmed to 28-06-2026. Whether it carries past the
        EPF Scheme 2026 (para 29(1): the Central Government fixes the
        percentage) is open and is NAMED beside the figure in the PF hand-off
        for every wage month from June 2026 (`admin_charge_caveat`, POST-A-726
        point 17, POST-A-523): the run keeps computing the 2018 figures, EPFO's
        portal raises its own on the challan, and the CA compares the two.

    (2) THE PF WAGE BASE MOVED ON 21-11-2025, AND IS NOW HANDLED. The Code on
        Social Security subsumed the EPF Act and adopts its own definition of wages
        (s.2(88)): exclusions capped at half of total remuneration,
        excess deemed wages. domain/payroll/wage_base.py implements it,
        migration 334 stores the working on the slip, and the RATES below are
        unaffected; it was only the BASE they apply to that moved. The wage
        CEILING moved too, later and for a different reason: it is notified, and
        became Rs 25,000 on 17-09-2026 (PF_WAGE_CEILINGS, POST-A-516).

        ESI follows the same definition from 21-11-2025 (built 18-12-2026,
        POST-A-751): before that day `_compute_esi` charges gross pay. Gratuity
        follows it too for anyone leaving from that day (POST-C-132).

Payroll statutory rates and ceilings, versioned by financial year.

WHY THIS MODULE EXISTS

routers/payroll.py carried these as bare literals — min(pf_wages_paise, 1500000)
for the EPF ceiling, gross_paise > 2100000 for ESI, and the professional tax
slabs inline. CLAUDE.md's annual-maintenance checklist records that as a known
gap: they change by EPFO / ESIC / state notification, they cannot be printed by
the coverage command every other registry answers to, and so they can only be
found by reading the code. This gives them the same shape as
domain/income_tax/statutory_rates.py and the rest.

THE FALLBACK IS THE SAME, AND SO IS ITS DANGER

rates_for() returns LATEST_VERIFIED_FY's values for a year it does not hold, so
a missing year is a confidently wrong number rather than an error. That is the
convention across every registry here; it is written down in CLAUDE.md and it
is why the annual sweep is a checklist somebody works.

WHAT THE EMPLOYER'S 12% ACTUALLY IS

Not one number. The Employees' Provident Funds Scheme, 2026 (para 18) sets the
employee's contribution at 12% of the wages and the employer matches it — but
the Employees' Pension Scheme, 2026 (para 4(1)) diverts part of the EMPLOYER's
share to the pension fund:

    EPS  = 8.33% of PF wages up to the notified wage ceiling
           (1,250 at Rs 15,000, 2,083 at Rs 25,000)
    EPF  = the employer's 12% MINUS whatever went to EPS

so at or below the ceiling the employer's share is 8.33% pension + 3.67% PF, and
above it the EPS amount stops rising while the EPF half absorbs the rest. The
employee's own 12% is never split — all of it is EPF.

Two further employer costs sit OUTSIDE the 12% and are not deducted from anyone:

    EDLI   0.5% of PF wages up to the notified ceiling (at most 75 at Rs 15,000,
           125 at Rs 25,000); the rate is S.O. 3581(E) of 01-07-2026, "one-half
           per cent of the wages", from the EDLI Scheme 2026's commencement
           (29-06-2026), read 07-12-2026 (stored)
    admin  0.5% of PF wages, subject to a MINIMUM PER ESTABLISHMENT of 500 a
           month, which is why it cannot be finally settled on one payslip;
           per-employee 0.5% is computed here and the floor is applied when the
           run is totalled. EDLI admin charges have been nil since 01-04-2017.

Getting this split wrong is not only a wrong trial balance. The EPFO's ECR file
carries EPF wages, EPS wages, the EPF contribution, the EPS contribution and the
difference between them as separate columns per member, so a flat 12% cannot
produce a valid return at all.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, replace
from datetime import date, timedelta



@dataclass(frozen=True)
class PFRates:
    """The Employees' Provident Funds, Pension and Deposit-Linked Insurance Schemes, 2026 (replacing the 1952, 1995 and 1976 schemes)."""
    wage_ceiling_paise: int          # the notified ceiling at the year's FIRST day; a month is resolved by pf_rates_for_month
    employee_rate_bps: int           # 12% = 1200 bps, all to EPF
    employer_rate_bps: int           # 12% total employer share
    eps_rate_bps: int                # 8.33% of PF wages, out of the employer's 12%
    eps_ceiling_paise: int           # the employer's EPS wages: the same notified ceiling (pension scheme 2026 para 4(1))
    edli_rate_bps: int               # 0.5%
    edli_ceiling_paise: int          # EDLI wages: the same notified ceiling (insurance scheme 2026 para 5(1))
    admin_rate_bps: int              # 0.5%
    admin_minimum_paise: int         # 500 per ESTABLISHMENT per month
    #: ((ceiling, days), ...) of a wage month a change of the ceiling falls INSIDE (September 2026), else empty. The three ceilings above
    #: are then the one in force on the month's first day, and nothing may cap a wage with them: `ceiling_for` is what caps.
    ceiling_parts: tuple[tuple[int, int], ...] = ()

    def ceiling_for(self, wages_paise: int) -> int:
        """The most of THIS month's wage the ceiling lets a contribution be worked on (provident fund, pension and insurance alike).

        An ordinary month: the notified ceiling. A month the ceiling changed inside: the wage held to each ceiling and taken for the
        days it was in force, added up (EPFO's FAQs on S.O. 5109(E), questions 7 to 9): Rs 20,000 in September 2026 is 15,000 x 16/30 +
        20,000 x 14/30 = Rs 17,333.33, to the paisa as EPFO prints it. A wage within the earlier ceiling is not cut by it, so the
        earlier ceiling is the least this answers."""
        if not self.ceiling_parts:
            return self.wage_ceiling_paise
        days = sum(d for _, d in self.ceiling_parts)
        worked = sum(min(int(wages_paise), c) * d for c, d in self.ceiling_parts)
        return max((2 * worked + days) // (2 * days), min(c for c, _ in self.ceiling_parts))


@dataclass(frozen=True)
class ESIRates:
    """ESI Act 1948 §2(9); rates from Notification of 13-06-2019."""
    wage_ceiling_paise: int          # 21,000 — gross ABOVE this is out of ESI
    disability_wage_ceiling_paise: int  # 25,000 — the same limit for an employee recorded as a person with disability (POST-B-145)
    employee_rate_bps: int           # 0.75%
    employer_rate_bps: int           # 3.25%


@dataclass(frozen=True)
class PayrollRates:
    fy: str
    pf: PFRates
    esi: ESIRates


# ── THE WAGE CEILING MOVES BY NOTIFICATION, NOT BY FINANCIAL YEAR (POST-A-516) ─────────────────────────────────────────────────
#
# Until 29-06-2026 each of the three provident fund schemes stated Rs 15,000 in its own text (EPF Scheme 1952 para 26, Pension Scheme
# 1995 para 3, Insurance Scheme 1976 para 7). The Employees' Provident Funds Scheme, 2026, the Employees' Pension Scheme, 2026 and the
# Employees' Deposit-Linked Insurance Scheme, 2026 (G.S.R. 525(E), 527(E), 526(E) of 29-06-2026, read from the Gazette on 19-11-2026)
# state NO figure: each ties its contribution to the wage ceiling the Central Government notifies (provident fund para 18(3), the
# employer's pension share para 4(1) with the first proviso to 4(2), insurance para 5(1) "subject to the wage ceiling specified in
# clause (89) of section 2 of the Code"). So the ceiling for EPF wages, the employer's EPS wages and EDLI wages is ONE figure, and it
# changes on the day a notification takes effect, which is not an April 1.
#
# The Central Government's own 1.16% pension contribution is limited to Rs 15,000 by G.S.R. 890(E) (in force 17-09-2026). It is a
# different thing, is not the employer's and is posted by nobody here.
#
# `verified` is the grade the notes use: True where the primary text was read.
@dataclass(frozen=True)
class WageCeilingNotification:
    effective_from: date
    ceiling_paise: int
    source: str
    verified: bool


PF_WAGE_CEILINGS: tuple[WageCeilingNotification, ...] = (
    WageCeilingNotification(
        effective_from=date(2014, 9, 1),
        ceiling_paise=15_000_00,
        source=("Rs 15,000: the old schemes' own text (read from EPFO's published copies on 19-11-2026), carried by S.O. 2702(E) of "
                "29-05-2026, the first notification under section 2(89) of the Code, whose figure is known from secondary reports only"),
        verified=False,
    ),
    WageCeilingNotification(
        effective_from=date(2026, 9, 17),
        ceiling_paise=25_000_00,
        source=("S.O. 5109(E) of 17-09-2026 under section 2(89) of the Code on Social Security, 2020: \"rupees twenty-five thousand "
                "(Rs 25,000) per month as the wage ceiling for the purposes of Chapter III ... with effect from the date of publication\" "
                "(the e-Gazette's own copy, No. 4918, read on 19-11-2026)"),
        verified=True,
    ),
)


@dataclass(frozen=True)
class CeilingForMonth:
    """The ceiling on a wage month's first day, and the parts of the month where a notification took effect INSIDE it.

    EPFO's FAQs on S.O. 5109(E) (questions 7, 8 and 9; stored, labour-codes/epfo-faqs-wage-ceiling-25000-2026-09.txt, read 26-12-2026)
    work such a month in two periods, each under its own ceiling, in ONE return. Until they were read the month kept the ceiling at its
    start and was named, because no text said which applied (POST-A-516, POST-A-906)."""
    ceiling_paise: int
    straddles: bool
    effective_from: date | None
    parts: tuple[tuple[int, int], ...] = ()       # ((ceiling, days in force), ...), empty for an ordinary month


def _ceiling_in_force_on(day: date) -> WageCeilingNotification:
    in_force = [n for n in PF_WAGE_CEILINGS if n.effective_from <= day]
    return in_force[-1] if in_force else PF_WAGE_CEILINGS[0]


def wage_ceiling_for_month(year: int, month: int) -> CeilingForMonth:
    """The provident fund / pension / insurance wage ceiling for the calendar month (year, month)."""
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    at_start = _ceiling_in_force_on(first)
    inside = [n for n in PF_WAGE_CEILINGS if first < n.effective_from <= last]
    if not inside:
        return CeilingForMonth(at_start.ceiling_paise, False, None)
    starts = [first] + [n.effective_from for n in inside] + [last + timedelta(days=1)]
    ceilings = [at_start.ceiling_paise] + [n.ceiling_paise for n in inside]
    parts = tuple((c, (b - a).days) for c, a, b in zip(ceilings, starts, starts[1:], strict=False))
    return CeilingForMonth(at_start.ceiling_paise, True, inside[-1].effective_from, parts)


def wage_month_of(fy: str | None, month: int | None) -> tuple[int, int] | None:
    """(calendar year, calendar month) of month number `month` (1-12) inside the financial-year label `fy`, or None when either is unknown.

    April to December belong to the label's first year, January to March to its second: "2026-27" month 10 is October 2026.
    """
    if not fy or month is None or not 1 <= int(month) <= 12:
        return None
    try:
        start = int(fy[:4])
    except (ValueError, TypeError):
        # A label that does not start with a year: unknown (docstring), never a guessed wage month.
        return None
    return (start if int(month) >= 4 else start + 1, int(month))


_FY_2025_26 = PayrollRates(
    fy="2025-26",
    pf=PFRates(
        # The three ceilings are read from the notification table at the year's FIRST day, so the table is the only authority; a
        # month inside the year is resolved by pf_rates_for_month.
        wage_ceiling_paise=_ceiling_in_force_on(date(2025, 4, 1)).ceiling_paise,
        employee_rate_bps=1200,
        employer_rate_bps=1200,
        eps_rate_bps=833,
        eps_ceiling_paise=_ceiling_in_force_on(date(2025, 4, 1)).ceiling_paise,
        edli_rate_bps=50,
        edli_ceiling_paise=_ceiling_in_force_on(date(2025, 4, 1)).ceiling_paise,
        admin_rate_bps=50,
        admin_minimum_paise=500_00,
    ),
    esi=ESIRates(
        wage_ceiling_paise=21_000_00,
        # ESIC's Coverage page, reviewed 04-04-2025 (stored): "Rs.21,000/- per month (Rs.25,000/- per month in the case of Persons with
        # Disability)", both from 01-01-2017. S.O. 6339(E) of 20-11-2026 (stored) sets the same two under s.2(89) of the Code from 21-11-2026.
        disability_wage_ceiling_paise=25_000_00,
        employee_rate_bps=75,
        employer_rate_bps=325,
    ),
)

# 2026-27 carries 2025-26's rates, and three of them are read in the texts that
# govern the year: the 12% employer's and employee's contribution, in the
# Employees' Provident Funds Scheme, 2026, para 18(2), and ESI's 3.25% employer's
# and 0.75% employee's contribution, each "rounded to the next higher rupee", in
# rule 19(1) of the Code on Social Security (Central) Rules, 2026 (both
# 06-12-2026, POST-A-626, docs/compliance/sources/labour-codes/), and the
# pension share's "eight and thirty-three hundredths per cent." in the
# Employees' Pension Scheme, 2026, para 4(1) (19-11-2026, owner list D11f). The
# wage ceiling is the notification table above. The EDLI rate is read (S.O.
# 3581(E), one-half per cent from 29-06-2026). NOT read, and so not claimed: the
# administrative charge under the EPF Scheme 2026 (para 29(1); the 2018 figures
# are confirmed to 28-06-2026: POST-A-523, POST-A-726, owner list S49) and ESI's
# Rs 21,000 and Rs 25,000 coverage limits (in neither the Code nor the Central
# Rules read; the Ministry's answers of 25-10-2026 name Rs 21,000 as notified
# under section 2(26), and `esi_disability` says what that leaves open). It is a SEPARATE
# entry rather than a fallback so that the coverage command reports the year as
# present, and so that changing one year cannot silently move another.
_FY_2026_27 = PayrollRates(
    fy="2026-27",
    pf=replace(
        _FY_2025_26.pf,
        wage_ceiling_paise=_ceiling_in_force_on(date(2026, 4, 1)).ceiling_paise,
        eps_ceiling_paise=_ceiling_in_force_on(date(2026, 4, 1)).ceiling_paise,
        edli_ceiling_paise=_ceiling_in_force_on(date(2026, 4, 1)).ceiling_paise,
    ),
    esi=_FY_2025_26.esi,
)

RATES_BY_FY: dict[str, PayrollRates] = {
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

#: Until the Social Security (Central) Rules, 2026 superseded the ESI (Central) Rules, 1950 on 08-05-2026, no employee's contribution was
#: payable for somebody whose average daily wage was at or below the prescribed figure (ESI Act s.42(1) with rule 52), Rs 176 by ESIC's
#: Contribution page as reviewed on 04-04-2025; the employer still paid its share. For a monthly-rated employee the average is what a FULL
#: month would have paid, divided by 26 (rule 2(1-B)). The new Rules hold no such exemption, so a month after it charged the share.
#: IT CAME BACK ON 21-11-2026: S.O. 6338(E) of 20-11-2026 (stored) notifies, under s.2(31) of the Code, that the exempted employee, who "is
#: not liable to pay employee's contribution", is one "whose wages shall be the same as specified in rule 52" of the 1950 Rules (POST-A-907;
#: Rs 137 in the copy of that rule held, Rs 176 on ESIC's own later page). For May to October 2026 no such notification stood, so the share
#: is charged; S.O. 6339(E) of the same day calls the 1950 Rules superseded only then for rule 50, and nothing read says it of rule 52.
ESI_EXEMPT_DAILY_WAGE_PAISE = 176_00
ESI_EXEMPTION_ENDED = date(2026, 5, 8)
ESI_EXEMPTION_RESUMED = date(2026, 11, 21)


def esi_employee_share_exempt(full_month_wage_paise: int, wage_month_end: date | None) -> bool:
    """Whether the employee's own ESI share is not payable for this wage month because the wage is too low (ESI Act s.42(1) with rule 52
    before 08-05-2026; s.2(31) of the Code with S.O. 6338(E) from 21-11-2026)."""
    return (wage_month_end is not None and (wage_month_end < ESI_EXEMPTION_ENDED or wage_month_end >= ESI_EXEMPTION_RESUMED)
            and 0 < full_month_wage_paise <= 26 * ESI_EXEMPT_DAILY_WAGE_PAISE)


# The last year a human checked these against the EPFO / ESIC notifications.
LATEST_VERIFIED_FY = "2026-27"


def esi_contribution_period(month: str) -> str:
    """The ESI contribution period a "YYYY-MM" payroll month falls in.

    ESI Rule 50 runs two six-month periods, April-September and October-March,
    and they matter for more than reporting: an employee whose wages rise above
    the ceiling PART WAY THROUGH a period does not leave the scheme then. They
    remain an employee, and contributions continue on their actual wages, until
    that period ends. Someone on 20,500 in April who is raised to 24,000 in May
    contributes until September and leaves in October.

    Returns a label like "2026-H1" (April-September 2026) or "2026-H2"
    (October 2026 - March 2027). The label carries the year the period STARTED,
    so October to March is one period rather than two.
    """
    y, m = int(month[:4]), int(month[5:7])
    if 4 <= m <= 9:
        return f"{y}-H1"
    return f"{y}-H2" if m >= 10 else f"{y - 1}-H2"


def rates_for(fy: str | None = None) -> PayrollRates:
    """Rates for an FY string ("2025-26"), falling back to the latest verified.

    Same convention — and the same hazard — as every other registry here: an
    unknown year returns last year's numbers rather than raising. See CLAUDE.md.
    """
    from domain.income_tax.statutory_rates import current_fy
    fy = fy or current_fy()
    if fy in RATES_BY_FY:
        return RATES_BY_FY[fy]
    return RATES_BY_FY[LATEST_VERIFIED_FY]


def contribution_rate_gap(fy: str | None) -> str | None:
    """The sentence a payroll run carries when its year is not in `RATES_BY_FY`, or None (the no-assumption sweep, POST-A-732,
    code.md P2-10).

    `rates_for` answers such a year with the latest held one, so the PF, pension, EDLI, administration-charge and ESI rates of
    another year were applied without a word. The wage ceilings are not part of it: they are read for the wage month itself."""
    from domain.income_tax.statutory_rates import current_fy
    asked = fy or current_fy()
    if asked in RATES_BY_FY:
        return None
    return (f"No PF or ESI contribution rates are held for FY {asked}, so FY {LATEST_VERIFIED_FY}'s are used (the provident "
            f"fund, pension, EDLI, administration-charge and ESI rates; the wage ceilings are read for the month). Check them "
            f"against the notifications in force in FY {asked}.")


def pf_rates_for_month(fy: str | None, month: int | None) -> PFRates:
    """The provident fund rates for a wage month: the year's figures with the three ceilings read at that MONTH.

    `month` is the calendar month number (1-12) inside the financial-year label `fy`. Where either is unknown the year's own figures are
    returned, which is what every caller did before the ceiling could move inside a year.
    """
    base = rates_for(fy).pf
    ym = wage_month_of(fy, month)
    if ym is None:
        return base
    m = wage_ceiling_for_month(*ym)
    c = m.ceiling_paise
    return replace(base, wage_ceiling_paise=c, eps_ceiling_paise=c, edli_ceiling_paise=c, ceiling_parts=m.parts)


#: The day the Employees' Provident Funds Scheme, 1952, under whose paragraphs 30 and 39 S.O. 2011(E) of 21-05-2018 fixed the
#: administrative charge, was superseded by the Employees' Provident Funds Scheme, 2026 (G.S.R. 525(E) of 29-06-2026, read).
ADMIN_CHARGE_SCHEME_SUPERSEDED_ON = date(2026, 6, 29)
#: The first wage month EPFO's own FAQs state the charge for after the supersession (POST-A-906; stored, read 26-12-2026): question 7
#: works September 2026 at 0.50 per cent. and question 13 gives the minimum as Rs 500 a month, Rs 75 with no contributing member.
ADMIN_CHARGE_STATED_FROM = (2026, 9)


def admin_charge_caveat(wage_month: str | None) -> str | None:
    """The sentence naming the open point about the EPF administrative charge, for the wage months June to August 2026, or None.

    POST-A-726 point 17 and POST-A-523. S.O. 2011(E) of 21-05-2018 (stored) fixed the charge "with effect from 1st June, 2018 at
    0.50 per cent ... of the pay ... subject to a minimum sum of seventy-five rupees per month for every non-functional establishment
    having no contributory member and five hundred rupees per month per establishment for other establishments", under paragraphs
    30 and 39 of the 1952 Scheme, since superseded. The 2026 Scheme superseded that Scheme on 29-06-2026 saving only "things done", and its paragraphs
    28(2) and 29(1) leave the percentage to the Central Government; no notification under paragraph 29(1) has been read (the Gazette
    of India Extraordinary No. 3447 of 01-07-2026, opened on 27-12-2026, fixes the contribution rate and not the charge). No source settles whether the 2018 figures
    still apply, so the run keeps computing them and the PF hand-off says so beside the figure, where the CA compares it with the
    challan the portal raises. June 2026 is named because the supersession falls inside it. From September 2026 EPFO's own FAQs give the
    same figures (`ADMIN_CHARGE_STATED_FROM`), so nothing is said.

    A CAVEAT AND NOT A RUN GAP, deliberately. A run gap needs the CA's typed reason to finalise, and this one would sit on every run
    of every client from June 2026 until a notification is read, while the figure it qualifies reaches no return: the portal raises
    the charge itself, and the product's figure is the accrual's estimate of it."""
    if not wage_month or len(str(wage_month)) < 7:
        return None
    try:
        y, m = int(str(wage_month)[:4]), int(str(wage_month)[5:7])
    except ValueError:
        # Not a "YYYY-MM" month: there is no month to name the point for.
        return None
    first_unsettled = (ADMIN_CHARGE_SCHEME_SUPERSEDED_ON.year, ADMIN_CHARGE_SCHEME_SUPERSEDED_ON.month)
    if not first_unsettled <= (y, m) < ADMIN_CHARGE_STATED_FROM:
        return None
    return ("The EPF administrative charge is computed at S.O. 2011(E) of 21-05-2018 (0.50% of pay, at least Rs 500 a month for the "
            "establishment). The 1952 Scheme it was made under was superseded on 29-06-2026, and no text read settles whether those "
            "figures still apply or a notification under paragraph 29(1) of the EPF Scheme 2026 has fixed others. EPFO's portal "
            "raises the charge on the challan: check its figure against this one.")


def admin_charge_for_establishment(per_member_total_paise: int,
                                   fy: str | None = None) -> int:
    """The EPF administrative charge an ESTABLISHMENT owes for a month.

    The 0.5% is computed per member, but the charge carries a statutory MINIMUM
    of ₹500 per establishment per month — not per member — so the figure that is
    actually owed can only be settled on the run total. Three members at ₹60
    each owe ₹500, not ₹180.

    That is why it lives here rather than in _compute_pf: a per-payslip function
    cannot see the establishment, and a caller that simply added up payslips
    would under-state the charge for every small client.

    A run with NO members owes nothing HERE, and that is a statement about this function, not about the law. S.O. 2011(E) of
    21-05-2018 sets "a minimum sum of seventy-five rupees per month for every non-functional establishment having no contributory
    member" (POST-A-523), paid on the portal by direct challan entry; a month with no contributory member has no run to post it
    from, so the product computes and posts nothing for it, and the PF hand-off says so. Returning Rs 500 for an empty run would
    invent a liability the notification does not set.
    """
    total = int(per_member_total_paise or 0)
    if total <= 0:
        return 0
    return max(total, rates_for(fy).pf.admin_minimum_paise)
