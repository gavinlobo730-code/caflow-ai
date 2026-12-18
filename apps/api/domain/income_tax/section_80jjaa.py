"""The deduction for additional employee cost: Income-tax Act 1961 s.80JJAA, and Income-tax Act 2025 s.146 (POST-A-610).

READ FIRST, IN THE STORED TEXTS (docs/compliance/sources/income-tax/):

  * 1961 Act s.80JJAA (ita-1961-pages-0301-0400.txt). (1) An assessee to whom s.44AB applies, whose gross total income includes
    profits and gains derived from business, is allowed "thirty per cent of additional employee cost incurred in the course of
    such business in the previous year, for three assessment years including the assessment year relevant to the previous year
    in which such employment is provided". (2) Not allowed (a) if the business is formed by splitting up or reconstruction of an
    existing business (except a s.33B revival), (b) if it is acquired by transfer or a business reorganisation, (c) unless the
    accountant's report is furnished before the s.44AB specified date (Rule 19AB: Form No. 10DA).
    Explanation (i) "additional employee cost" is the total emoluments paid or payable to additional employees employed during
    the previous year; in an existing business it is NIL if (a) there is no increase in the number of employees from the total
    employed on the last day of the preceding year, or (b) emoluments are paid otherwise than by account payee cheque or draft,
    ECS through a bank account or a prescribed electronic mode (Rule 6ABBA). In the first year of a new business the emoluments
    of employees employed during that year are deemed to be the cost.
    (ii) "additional employee" is an employee employed during the previous year whose employment increases the total number on
    the preceding year's last day, but not one (a) whose total emoluments are more than Rs 25,000 per month, (b) for whom the
    Government pays the entire EPS contribution, (c) employed for less than 240 days in the year (150 for a business
    manufacturing apparel, footwear or leather products), (d) who does not participate in the recognised provident fund. One
    employed for fewer days in the year but for the full number in the immediately succeeding year is deemed employed in the
    succeeding year.
    (iii) "emoluments" are any sum paid or payable to an employee in lieu of the employment, but not the employer's contribution
    to a pension or provident fund under any law, nor a lump sum on termination, superannuation or voluntary retirement
    (gratuity, severance pay, leave encashment and the like).
  * 2025 Act s.146 (income-tax-act-2025.txt): the same rule in tax years. (1) 30% for an assessee to whom s.63 applies, (2)
    "for three consecutive tax years, beginning from the tax year in which the employment is provided", (3) the same three bars
    (the report under Rule 68 of the Income-tax Rules 2026: Form No. 34), (5)(a) to (c) the same definitions, the electronic
    modes being Rule 48's.
  * s.2(38) of the 1961 Act: a "recognised provident fund" includes a fund under a scheme framed under the EPF Act 1952.
  * 2025 Act s.536 (repeal and savings): (2)(b) leaves untouched a right accrued under the repealed Act and (3) reads a
    reference to a tax year beginning before 1 April 2026 as the previous year under the 1961 Act. No clause names this
    deduction, unlike (2)(s), which carries s.35D and its neighbours forward by name.

WHAT THE TEXT LEAVES OPEN, AND IS SHOWN, NEVER CHOSEN (the owner's rule of 14-12-2026):

  1. WHICH NEW EMPLOYEES "INCREASE" THE NUMBER when people also left. Where the eligible newcomers are no more than the rise in
     the year-end headcount, every reading gives the same answer and it is computed. Where they are more, the year's cost is
     given as the lowest and the highest sum the Act's words allow, and no figure is chosen.
  2. "MORE THAN TWENTY-FIVE THOUSAND RUPEES PER MONTH" for an employee above it in some months and not in others: the cost is
     given with and without them.
  3. PAYMENT OTHERWISE THAN BY THE PRESCRIBED MODES: whether the proviso makes the year's whole cost nil or only the emoluments
     so paid. Both figures are given.
  4. THE FIRST YEAR OF A NEW BUSINESS: the proviso deems the emoluments of "employees employed during that previous year" to be
     the cost, without the words "additional employees". Both figures are given: on the proviso's words, and with the
     additional-employee exclusions applied.
  5. THE COMPARISON DAY for "no increase in the number of employees": the text names the preceding year's last day and not the
     other end; the year's last day is used and the sentence says so.
  6. FOR TAX YEARS 2026-27 AND 2027-28, THE SHARES OF A YEAR UNDER THE 1961 ACT rest on reading s.146(2) with s.536(2)(b) and
     (3). The deduction is given with and without them.

WHAT IT DOES NOT DO: decide the business's facts. Whether s.44AB (or s.63) applies, whether the gross total income includes
business profits, whether the business was split, reconstructed or acquired, and whether the report was furnished are the
CA's answers; an unanswered one is a named gap and no deduction is given. A fraction of a paisa in 30% is dropped, never
claimed (the total income is rounded under s.288A of the 1961 Act, s.517 of the 2025 Act, after).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from domain.money_sentence import rupee_text

#: s.80JJAA(1) / s.146(1): "thirty per cent", "30%".
DEDUCTION_PERCENT = 30
#: Explanation (ii)(a) / s.146(5)(b)(i): an employee "whose total emoluments are more than twenty-five thousand rupees per month".
MONTHLY_EMOLUMENTS_LIMIT_PAISE = 25_000_00
#: Explanation (ii)(c) and its first proviso / s.146(5)(b)(iii) and (iv).
MINIMUM_DAYS = 240
MINIMUM_DAYS_APPAREL_FOOTWEAR_LEATHER = 150
#: s.80JJAA(1) "three assessment years" / s.146(2) "three consecutive tax years".
YEARS_OF_DEDUCTION = 3
#: The first year the 2025 Act governs (its s.1 and s.536(1)); earlier years are the 1961 Act's.
FIRST_YEAR_UNDER_2025_ACT = "2026-27"


def _start_year(fy: str) -> int:
    return int(str(fy)[:4])


def fy_label(start_year: int) -> str:
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def is_2025_act_year(fy: str) -> bool:
    return _start_year(fy) >= _start_year(FIRST_YEAR_UNDER_2025_ACT)


def provision(fy: str) -> str:
    """The section a year's deduction is claimed under, named by the Act that governs the year."""
    return "section 146 of the Income-tax Act 2025" if is_2025_act_year(fy) else "section 80JJAA of the Income-tax Act 1961"


def report_form(fy: str) -> str:
    """The accountant's report the bar in s.80JJAA(2)(c) / s.146(3)(c) asks for (Rule 19AB / Rule 68 of the 2026 Rules)."""
    return "Form No. 34 (rule 68 of the Income-tax Rules 2026)" if is_2025_act_year(fy) else "Form No. 10DA (rule 19AB)"


def minimum_days(apparel_footwear_leather: bool) -> int:
    return MINIMUM_DAYS_APPAREL_FOOTWEAR_LEATHER if apparel_footwear_leather else MINIMUM_DAYS


def thirty_percent(paise: int) -> int:
    """30% of a cost in paise; a fraction of a paisa is dropped, never claimed."""
    return max(0, int(paise)) * DEDUCTION_PERCENT // 100


@dataclass
class Employee:
    """One employee a year's working considers: a newcomer of the year, or one carried from the year before."""
    key: str
    name: str
    days_employed: int
    #: Each month's emoluments in the year, in the meaning of Explanation (iii): no employer's fund contribution, no lump sum.
    monthly_emoluments_paise: list[int] = field(default_factory=list)
    #: Participates in a recognised provident fund (s.2(38)); None is "not known".
    in_recognised_pf: Optional[bool] = None
    #: The Government pays the entire EPS contribution for them; None is "not answered".
    government_pays_entire_eps: Optional[bool] = None
    #: Every emolument went by account payee cheque or draft, ECS through a bank account or a prescribed electronic mode;
    #: None is "not known".
    paid_by_permitted_mode: Optional[bool] = None
    #: Joined in the year before with fewer than the minimum days there (the deeming proviso): considered in THIS year.
    carried_from_previous_year: bool = False

    @property
    def emoluments_paise(self) -> int:
        return sum(int(m) for m in self.monthly_emoluments_paise)


@dataclass
class YearFacts:
    """What one year's additional employee cost is worked from."""
    financial_year: str
    first_year_of_new_business: bool = False
    employees_on_preceding_year_end: Optional[int] = None
    employees_on_year_end: Optional[int] = None
    candidates: list[Employee] = field(default_factory=list)


@dataclass
class EmployeeLine:
    key: str
    name: str
    emoluments_paise: int
    counted: bool
    reason: str
    open_point: Optional[str] = None


@dataclass
class YearAnswer:
    """One year's additional employee cost. `cost_paise` is set only where every reading gives one figure; otherwise
    `low_paise` and `high_paise` bound what the readings in `readings` give and nothing is chosen."""
    financial_year: str
    cost_paise: Optional[int] = None
    low_paise: Optional[int] = None
    high_paise: Optional[int] = None
    lines: list[EmployeeLine] = field(default_factory=list)
    readings: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def settled(self) -> bool:
        return self.cost_paise is not None and not self.gaps


def _monthly_test(emp: Employee) -> str:
    months = [int(m) for m in emp.monthly_emoluments_paise]
    if not months:
        return "unknown"
    if max(months) <= MONTHLY_EMOLUMENTS_LIMIT_PAISE:
        return "within"
    if min(months) > MONTHLY_EMOLUMENTS_LIMIT_PAISE:
        return "over"
    return "mixed"


def _choose_sums(amounts: list[int], k: int) -> tuple[int, int]:
    """The lowest and the highest sum of any k of the amounts."""
    ordered = sorted(amounts)
    k = max(0, min(k, len(ordered)))
    return (sum(ordered[:k]), sum(ordered[len(ordered) - k:]) if k else 0)


def _why_not(out: YearAnswer, emp: Employee, days_needed: int, limit: str) -> Optional[str]:
    """Why an employee is not an additional employee (Explanation (ii) / s.146(5)(b)), or None; a missing fact is a gap."""
    if emp.days_employed < days_needed:
        return (f"Employed {emp.days_employed} days in the year, fewer than {days_needed}; if employed {days_needed} days in "
                "the next year, they are counted there.")
    if emp.in_recognised_pf is None:
        out.gaps.append(f"{emp.name}: whether they participate in the recognised provident fund is not recorded.")
        return "Not known whether they participate in the recognised provident fund."
    if emp.in_recognised_pf is False:
        return "Does not participate in the recognised provident fund."
    if emp.government_pays_entire_eps is None:
        out.gaps.append(f"{emp.name}: whether the Government pays the entire EPS contribution for them is not answered.")
        return "Not answered whether the Government pays the entire EPS contribution."
    if emp.government_pays_entire_eps:
        return "The Government pays the entire EPS contribution for them."
    test = _monthly_test(emp)
    if test == "unknown":
        out.gaps.append(f"{emp.name}: no month's emoluments are recorded for the year.")
        return "No month's emoluments are recorded."
    if test == "over":
        return f"Emoluments are more than {limit} in every month."
    return None


def _sort_candidates(out: YearAnswer, candidates: list[Employee], days_needed: int,
                     limit: str) -> tuple[list[Employee], list[Employee]]:
    """(eligible, above the limit in some months only); every candidate gets a line saying why."""
    eligible: list[Employee] = []
    mixed: list[Employee] = []
    for emp in candidates:
        why_not = _why_not(out, emp, days_needed, limit)
        line = EmployeeLine(key=emp.key, name=emp.name, emoluments_paise=emp.emoluments_paise, counted=why_not is None,
                            reason=why_not or "An additional employee.")
        if why_not is None and _monthly_test(emp) == "mixed":
            line.counted = False
            line.reason = f"Emoluments are more than {limit} in some months and not in others."
            line.open_point = "per_month"
            mixed.append(emp)
        elif why_not is None:
            eligible.append(emp)
        out.lines.append(line)
    return eligible, mixed


def additional_employee_cost(facts: YearFacts, *, apparel_footwear_leather: bool) -> YearAnswer:
    """Explanation (i) and (ii) to s.80JJAA / s.146(5)(a) and (b), for one year."""
    out = YearAnswer(financial_year=facts.financial_year)
    days_needed = minimum_days(apparel_footwear_leather)
    limit = rupee_text(MONTHLY_EMOLUMENTS_LIMIT_PAISE)

    if not facts.first_year_of_new_business:
        before, after = facts.employees_on_preceding_year_end, facts.employees_on_year_end
        if before is None or after is None:
            out.gaps.append("The number of employees on the last day of the preceding year and on the last day of this year "
                            "is needed: the cost is nil where the number did not increase.")
            return out
        if after <= before:
            out.cost_paise = 0
            out.notes.append(f"The number of employees did not increase ({before} on the preceding year's last day, {after} on "
                             "this year's last day), so the additional employee cost is nil. The Act names the preceding year's "
                             "last day and not the other end of the comparison; this year's last day is used.")
            return out

    eligible, mixed = _sort_candidates(out, facts.candidates, days_needed, limit)
    if out.gaps:
        return out

    if facts.first_year_of_new_business:
        everyone = sum(e.emoluments_paise for e in facts.candidates)
        with_exclusions = sum(e.emoluments_paise for e in eligible)
        if everyone == with_exclusions and not mixed:
            out.cost_paise = everyone
        else:
            out.low_paise, out.high_paise = with_exclusions, everyone
            out.readings.append("The first year of a new business: the proviso deems the emoluments of the employees employed "
                                f"during the year to be the cost ({rupee_text(everyone)}). Read with the additional-employee "
                                f"exclusions it is {rupee_text(with_exclusions)}. The Act does not say which; the CA decides.")
        return _payment_mode(out, facts, eligible + mixed)

    rise = (facts.employees_on_year_end or 0) - (facts.employees_on_preceding_year_end or 0)
    sure = [e.emoluments_paise for e in eligible]
    maybe = [e.emoluments_paise for e in mixed]
    if len(sure) + len(maybe) <= rise:
        low, high = sum(sure), sum(sure) + sum(maybe)
    else:
        # More newcomers than the rise: which of them "increase" the number is not said.
        low, _ = _choose_sums(sure, min(rise, len(sure)))
        _, high = _choose_sums(sure + maybe, rise)
        out.readings.append(f"{len(sure) + len(maybe)} employees qualify but the number of employees rose by {rise}. The Act "
                            "does not say which of them increase the number, so the cost lies between the lowest and the "
                            f"highest sum of {rise} of them; the CA decides which.")
    if maybe:
        out.readings.append(f"{len(maybe)} employee(s) are above {limit} in some months and not in others; the Act's \"per "
                            "month\" may be read month by month or on the year, so the cost is given without them and with "
                            "them.")
    if low == high:
        out.cost_paise = low
    else:
        out.low_paise, out.high_paise = low, high
    return _payment_mode(out, facts, eligible + mixed)


def _payment_mode(out: YearAnswer, facts: YearFacts, counted: list[Employee]) -> YearAnswer:
    """Explanation (i), proviso (b) / s.146(5)(a)(B): emoluments paid otherwise than by the prescribed modes."""
    unknown = [e for e in counted if e.paid_by_permitted_mode is None]
    if unknown:
        out.cost_paise = out.low_paise = out.high_paise = None
        out.gaps.append("Whether every emolument was paid by account payee cheque or draft, ECS through a bank account or a "
                        "prescribed electronic mode is not confirmed for: " + ", ".join(e.name for e in unknown) + ".")
        return out
    otherwise = [e for e in counted if e.paid_by_permitted_mode is False]
    if not otherwise or facts.first_year_of_new_business:
        if otherwise:
            out.notes.append("Some emoluments were paid otherwise than by the prescribed modes; the nil rule for that is "
                             "written for an existing business, and this is the first year of a new one.")
        return out
    top = out.cost_paise if out.cost_paise is not None else (out.high_paise or 0)
    dropped = sum(e.emoluments_paise for e in otherwise)
    out.cost_paise = None
    out.low_paise, out.high_paise = 0, max(0, top - dropped)
    out.readings.append("Emoluments were paid otherwise than by account payee cheque or draft, ECS through a bank account or a "
                        "prescribed electronic mode to: " + ", ".join(e.name for e in otherwise) + ". The proviso makes the "
                        "cost nil; it may be read as reaching the whole year's cost (nil) or only the emoluments so paid "
                        f"({rupee_text(out.high_paise)} at most without them). The CA decides.")
    return out


@dataclass
class BusinessFacts:
    """The CA's answers about the business (s.80JJAA(1) and (2); s.146(1), (3) and (4)). None is "not answered"."""
    audit_section_applies: Optional[bool] = None
    gross_total_income_includes_business_profits: Optional[bool] = None
    formed_by_splitting_or_reconstruction: Optional[bool] = None
    revival_saved_by_the_act: Optional[bool] = None
    acquired_by_transfer_or_reorganisation: Optional[bool] = None
    report_furnished_by_specified_date: Optional[bool] = None
    apparel_footwear_leather: bool = False


@dataclass
class Share:
    employment_year: str
    cost_paise: Optional[int]
    low_paise: Optional[int]
    high_paise: Optional[int]
    share_paise: Optional[int]
    share_low_paise: Optional[int]
    share_high_paise: Optional[int]
    source: str
    rests_on_reading: bool = False


@dataclass
class Deduction:
    financial_year: str
    provision: str
    report_form: str
    allowed: Optional[bool] = None
    deduction_paise: Optional[int] = None
    low_paise: Optional[int] = None
    high_paise: Optional[int] = None
    shares: list[Share] = field(default_factory=list)
    bars: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    readings: list[str] = field(default_factory=list)


def business_bars(fy: str, facts: BusinessFacts) -> tuple[Optional[bool], list[str], list[str]]:
    """(allowed, bars, gaps): s.80JJAA(1) and (2) / s.146(1), (3) and (4). `allowed` is None while any answer is missing."""
    audit = "section 63 of the Income-tax Act 2025" if is_2025_act_year(fy) else "section 44AB"
    bars: list[str] = []
    gaps: list[str] = []
    if facts.audit_section_applies is None:
        gaps.append(f"Say whether {audit} applies to the assessee for the year: the deduction is only for one to whom it does.")
    elif not facts.audit_section_applies:
        bars.append(f"{audit[0].upper()}{audit[1:]} does not apply to the assessee, so the deduction is not available.")
    if facts.gross_total_income_includes_business_profits is None:
        gaps.append("Say whether the gross total income includes profits and gains derived from business.")
    elif not facts.gross_total_income_includes_business_profits:
        bars.append("The gross total income includes no profits and gains derived from business, so the deduction is not "
                    "available.")
    if facts.formed_by_splitting_or_reconstruction is None:
        gaps.append("Say whether the business was formed by splitting up, or the reconstruction, of an existing business.")
    elif facts.formed_by_splitting_or_reconstruction:
        if facts.revival_saved_by_the_act is None:
            gaps.append("The business was formed by splitting up or reconstruction: say whether it is a re-establishment, "
                        "reconstruction or revival the Act saves (s.33B of the 1961 Act; s.146(4) of the 2025 Act).")
        elif not facts.revival_saved_by_the_act:
            bars.append("The business was formed by splitting up, or the reconstruction, of an existing business.")
    if facts.acquired_by_transfer_or_reorganisation is None:
        gaps.append("Say whether the business was acquired by transfer from another person or in a business reorganisation.")
    elif facts.acquired_by_transfer_or_reorganisation:
        bars.append("The business was acquired by transfer from another person or in a business reorganisation.")
    if facts.report_furnished_by_specified_date is None:
        gaps.append(f"Say whether the accountant's report in {report_form(fy)} is furnished before the specified date.")
    elif not facts.report_furnished_by_specified_date:
        bars.append(f"No deduction is allowed unless the accountant's report in {report_form(fy)} is furnished before the "
                    "specified date.")
    allowed = False if bars else (None if gaps else True)
    return allowed, bars, gaps


def deduction_for_year(fy: str, business: BusinessFacts, years: dict[str, YearAnswer | int]) -> Deduction:
    """The deduction for one year: 30% of the additional employee cost of this year and of each of the two before it.

    `years` maps an employment year to its working (a YearAnswer) or to the cost the CA states for it (an int, as reported
    in that year's accountant's report). A year neither holds is a named gap.
    """
    out = Deduction(financial_year=fy, provision=provision(fy), report_form=report_form(fy))
    out.allowed, out.bars, out.gaps = business_bars(fy, business)
    if out.allowed is False:
        out.deduction_paise = 0
        return out

    start = _start_year(fy)
    low_total = high_total = 0
    reading_low = 0  # without the shares that rest on the 2025 Act transition reading
    single = True
    for back in range(YEARS_OF_DEDUCTION):
        year = fy_label(start - back)
        reading = is_2025_act_year(fy) and not is_2025_act_year(year)
        given = years.get(year)
        if given is None:
            out.gaps.append(f"The additional employee cost of {year} is not given: open that year's working or state the cost "
                            "from that year's accountant's report (enter nil if nobody was taken on).")
            out.shares.append(Share(year, None, None, None, None, None, None, "not given", reading))
            single = False
            continue
        cost: Optional[int]
        low: Optional[int]
        high: Optional[int]
        if isinstance(given, int):
            cost, low, high, source = given, given, given, "stated by the CA from that year's report"
        else:
            if given.gaps:
                out.gaps.extend(f"{year}: {g}" for g in given.gaps)
            cost, low, high, source = given.cost_paise, given.low_paise, given.high_paise, "worked from payroll"
            out.readings.extend(f"{year}: {r}" for r in given.readings)
            if cost is not None:
                low = high = cost
        if low is None or high is None:
            out.shares.append(Share(year, cost, low, high, None, None, None, source, reading))
            single = False
            continue
        share_low, share_high = thirty_percent(low), thirty_percent(high)
        out.shares.append(Share(year, cost, low, high, share_low if share_low == share_high else None, share_low, share_high,
                                source, reading))
        low_total += share_low
        high_total += share_high
        if not reading:
            reading_low += share_low
        if share_low != share_high:
            single = False

    transition = [s for s in out.shares if s.rests_on_reading and (s.share_high_paise or 0) > 0]
    if transition:
        out.readings.append("The shares of " + ", ".join(s.employment_year for s in transition) + " come from employment under "
                            "the 1961 Act. Carrying them into a tax year of the 2025 Act rests on reading s.146(2) with "
                            "s.536(2)(b) and (3); s.536 does not name this deduction. Without them the deduction is "
                            f"{rupee_text(reading_low)}. The CA decides.")
        single = False
        low_total = min(low_total, reading_low)

    if out.gaps or out.allowed is None:
        return out
    if single:
        out.deduction_paise = low_total
    else:
        out.low_paise, out.high_paise = low_total, high_total
    return out
