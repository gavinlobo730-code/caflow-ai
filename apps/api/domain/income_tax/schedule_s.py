"""Schedule S — income chargeable under the head Salaries (TDS-INCOME-TAX-15).

WHAT WAS MISSING
    Gross salary was ONE typed figure. An HRA helper (`HRADetails`) existed and
    payroll has a perquisites module, but neither fed a Schedule S view:
    allowances, §17(2) perquisites including ESOP and RSU, §10 exemptions and a
    previous employer's salary were not itemised, so the return asks for the
    parts and the product held a total. A client with two employers in a year
    was the common case and the one it could not show.

    This module is the working, and the form's own shape: ONE BLOCK PER EMPLOYER
    — salary under §17(1), perquisites under §17(2), profits in lieu under
    §17(3), the exemptions under §10 — and the §16 deductions across them.

WHERE THE FIGURES COME FROM
    The CA keys them off each employer's Form 16 (Part B). That is the reason
    perquisites arrive as the TAXABLE VALUE the employer stated rather than as
    the Rule 3 valuation: `domain/payroll/perquisites.py` values what an
    EMPLOYER provides, for a client that runs payroll, and the client of a
    salaried return is the employee, whose Form 16 already carries the
    employer's valuation. The one perquisite that is computed here is the one
    an employee can check for themselves from the share price: ESOP and RSU,
    §17(2)(vi) — the fair market value on the date of exercise less what the
    employee paid.

THE RULES
    §15/§17(1)   Salary, wages, annuity, pension, gratuity, fees, commission,
                 advance, leave encashment — the employer's own line.
    §17(2)       Perquisites. ESOP and RSU: (FMV on exercise − exercise price)
                 × shares, never negative — a grant exercised below its price
                 gives no perquisite, it does not give a negative one.
    §17(3)       Profits in lieu of salary.
    §10          Exemptions. Each kind is listed with whether §115BAC(2) leaves
                 it standing, because the new regime withdraws most §10
                 allowances while leaving the retirement benefits. An exemption
                 the regime does not allow is reported and NOT deducted.
    §10(13A)     HRA, by `HRADetails.exemption_paise` (Rule 2A) — old regime
                 only, for the same reason.
    §16(ia)      The standard deduction, ONCE across every employer, and never
                 more than the salary it is taken from. The limit is the
                 regime's, read from `statutory_rates`.
    §16(ii)      A Government employee's entertainment allowance, old regime only:
                 the least of the allowance, one-fifth of the salary without any
                 allowance or perquisite, and Rs 5,000. The section gives no such
                 limit as the allowance itself; it is a deduction "in respect of"
                 one, so no more than it is taken. The 2025 Act has no such row in
                 s.19(1), so it ends with FY 2025-26.
    §16(iii)     Professional tax, old regime only (§115BAC(2) withdraws it).
    §10(10) to   A gratuity, leave encashed, commuted pension, voluntary
    §10(10C)     retirement or retrenchment sum may be entered with its facts, and
                 `retirement_benefits` works out what is exempt. An exempt amount
                 keyed from Form 16 is still taken as keyed, but for the
                 Rs 5,00,000 of §10(10C), which needs no fact.

WHAT FEEDS THE COMPUTATION, AND THE ONE SIMPLIFICATION IT CARRIES
    `engine_inputs` is what the computation's own boxes take. The engine has ONE
    salary box and takes the standard deduction off it itself, and HRA through
    its own fields, so the box is the gross LESS the other exemptions and the
    professional tax — and the standard deduction the engine then takes is the
    same figure this module takes. The reconciliation that holds, and is
    asserted: Schedule S's income chargeable under the head equals the engine's
    salary head LESS the HRA exemption, because the engine reports salary before
    HRA and takes HRA off gross total income separately. That is the engine's
    treatment and is left alone here; it is named so the two figures are not
    compared by eye.

NOT MODELLED, AND NAMED ON EVERY ANSWER (`NOT_MODELLED`)
    The §17(2)(vii) and (viia) tax on an employer's contributions above ₹7.5 lakh
    in aggregate (Form 16 states it, and the CA keys it as a perquisite); §89
    relief for arrears; and foreign-employer salary. The shares of an eligible
    start-up are taxed here in the year of exercise, which is what the Act says;
    the tax on them is paid later, and `startup_esop` is that part.

READ 28-12-2026 (POST-B-127): §16(ii), §10(10) to §10(10C) and §191(2) with
§192(1C), and s.19(1) of the 2025 Act.

READ 15-12-2026 against the stored Act and Rules (POST-A-719): §16(ia) in both
Acts, §17(2)(vi), the four retirement exemptions that survive §115BAC(2), and
§10(14) with Rule 2BB(3), which split the official-duty allowance. `VERIFIED`
is True, and `tests/test_a_salary_worksheet_...` pins each constant exactly.

All amounts are integer paise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from core.ist_clock import normalise_fy_label
from domain.income_tax import retirement_benefits as rb
from domain.income_tax.startup_esop import last_day
from domain.income_tax.statutory_rates import rates_for
from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text

VERIFIED = True

#: The perquisite kinds as Form 16 groups them. The value is the TAXABLE value
#: the employer stated.
PERQUISITE_KINDS: dict[str, str] = {
    "accommodation": "Rent-free or concessional accommodation",
    "motor_car": "Motor car",
    "concessional_loan": "Interest-free or concessional loan",
    "meals_gifts_other": "Meals, gifts, club and similar",
    "employer_contribution_above_limit":
        "Employer's contributions above ₹7.5 lakh — §17(2)(vii)/(viia)",
    "other": "Other perquisite",
}

#: §10 exemptions: key -> (label, still allowed under §115BAC(2)).
#: Read 15-12-2026 (POST-A-719): §115BAC(2)(i) withdraws §10(5), §10(13A) and
#: §10(14) "(other than those as may be prescribed for this purpose)", and
#: Rule 2BB(3) prescribes only Rule 2BB(1)(a) to (c) (travel on tour or
#: transfer, the daily allowance on tour or transfer, conveyance in the
#: performance of duties) and serial 11 of the Rule 2BB(2) table (the transport
#: allowance of an employee with a disability). So the official-duty allowances
#: are split: (d) to (f), a helper, academic or research pursuits and uniform,
#: do not survive. The retirement benefits are not §10(14) and survive. The
#: unsplit key stays for rows saved before the split; it is not allowed under
#: the new regime until the CA says which kind it is.
EXEMPTION_KINDS: dict[str, tuple[str, bool]] = {
    "gratuity_10_10": ("Gratuity — §10(10)", True),
    "leave_encashment_10_10aa": ("Leave encashment on retirement — §10(10AA)", True),
    "commuted_pension_10_10a": ("Commuted pension — §10(10A)", True),
    "vrs_10_10c": ("Voluntary retirement — §10(10C)", True),
    "retrenchment_10_10b": ("Retrenchment compensation — §10(10B)", True),
    "travel_daily_conveyance_10_14_i":
        ("Travel on tour or transfer, daily or conveyance allowance — §10(14)(i), Rule 2BB(1)(a) to (c)", True),
    "helper_research_uniform_10_14_i":
        ("Helper, academic or research, or uniform allowance — §10(14)(i), Rule 2BB(1)(d) to (f)", False),
    "disabled_transport_10_14_ii":
        ("Transport allowance of an employee with a disability — §10(14)(ii), Rule 2BB(2) serial 11", True),
    "official_duty_allowance_10_14_i":
        ("Official-duty allowance — §10(14)(i), kind not stated", False),
    "lta_10_5": ("Leave travel concession — §10(5)", False),
    "education_hostel_10_14_ii":
        ("Children's education and hostel allowance — §10(14)(ii)", False),
    "other_10": ("Another §10 exemption (stated by the CA)", False),
}

#: §16(ii).
ENTERTAINMENT_LIMIT_PAISE = 5_000_00
ENTERTAINMENT_PART_OF_SALARY = 5
#: The first tax year of the 2025 Act, whose s.19(1) has no row for it.
ENTERTAINMENT_ENDS_FY_START = 2026

NOT_MODELLED: tuple[str, ...] = (
    "An exempt amount keyed from Form 16 is taken as keyed. Enter a gratuity, "
    "leave encashment, commuted pension, voluntary retirement or retrenchment "
    "with its facts and the limit is worked out.",
    "§89 relief on arrears and salary from a foreign employer are not modelled.",
    "The engine reports salary before the HRA exemption and takes HRA off "
    "gross total income separately, so this schedule's income equals the "
    "engine's salary head less HRA — compare them that way.",
)


class WorksheetRefused(ValueError):
    """The schedule cannot be worked on what was entered; the message says
    which employer and what to change."""


@dataclass(frozen=True)
class EsopExercise:
    description: str
    shares: int
    fmv_per_share_paise: int
    exercise_price_per_share_paise: int
    #: The employer is an eligible start-up (§80-IAC): the tax is paid later (§191(2)).
    eligible_startup: bool = False


@dataclass(frozen=True)
class PerquisiteLine:
    kind: str
    amount_paise: int
    description: str = ""


@dataclass(frozen=True)
class ExemptionLine:
    kind: str
    amount_paise: int


@dataclass(frozen=True)
class Employer:
    key: str
    name: str
    tan: Optional[str] = None
    is_previous_employer: bool = False
    salary_17_1_paise: int = 0
    perquisites: tuple = ()
    esop_exercises: tuple = ()
    profits_in_lieu_17_3_paise: int = 0
    exemptions: tuple = ()
    professional_tax_paise: int = 0
    retirement_benefits: tuple = ()
    #: §16(ii): the salary is from the Government, the allowance, and the salary without any allowance, benefit or perquisite.
    is_government: bool = False
    entertainment_allowance_paise: int = 0
    salary_without_allowances_paise: int = 0


@dataclass(frozen=True)
class Hra:
    """§10(13A), for the year as a whole — the sum over every employer's HRA
    and the basic salary it is measured against."""
    basic_salary_paise: int = 0
    hra_received_paise: int = 0
    rent_paid_paise: int = 0
    is_metro: bool = False


@dataclass
class EmployerResult:
    key: str
    name: str
    tan: Optional[str]
    is_previous_employer: bool
    salary_17_1_paise: int = 0
    perquisites_17_2_paise: int = 0
    esop_perquisite_paise: int = 0
    profits_in_lieu_17_3_paise: int = 0
    gross_salary_paise: int = 0
    exemptions_claimed_paise: int = 0
    exemptions_allowed_paise: int = 0
    professional_tax_allowed_paise: int = 0
    entertainment_allowed_paise: int = 0
    net_salary_paise: Optional[int] = 0
    startup_esop_paise: int = 0
    esop_lines: list = field(default_factory=list)
    workings: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class SalaryResult:
    fy: str
    use_new_regime: bool
    employers: list = field(default_factory=list)
    gross_salary_paise: int = 0
    exemptions_allowed_paise: int = 0
    hra_exemption_paise: int = 0
    professional_tax_paise: int = 0
    entertainment_allowance_paise: int = 0
    startup_esop_perquisite_paise: int = 0
    standard_deduction_paise: int = 0
    #: None while `questions` holds one.
    income_chargeable_paise: Optional[int] = 0
    engine_inputs: dict = field(default_factory=dict)
    gaps: list = field(default_factory=list)
    #: What the exempt part of a retirement benefit turns on and nobody has said. While one stands there is no salary income to use (POST-A-998).
    questions: list = field(default_factory=list)
    caveats: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "fy": self.fy, "use_new_regime": self.use_new_regime,
            "employers": [e.to_dict() for e in self.employers],
            "gross_salary_paise": self.gross_salary_paise,
            "exemptions_allowed_paise": self.exemptions_allowed_paise,
            "hra_exemption_paise": self.hra_exemption_paise,
            "professional_tax_paise": self.professional_tax_paise,
            "entertainment_allowance_paise": self.entertainment_allowance_paise,
            "startup_esop_perquisite_paise": self.startup_esop_perquisite_paise,
            "standard_deduction_paise": self.standard_deduction_paise,
            "income_chargeable_paise": self.income_chargeable_paise,
            "engine_inputs": dict(self.engine_inputs),
            "gaps": list(self.gaps), "questions": list(self.questions), "caveats": list(self.caveats),
            "not_modelled": list(NOT_MODELLED),
            "verified": VERIFIED,
        }


def esop_perquisite_paise(e: EsopExercise) -> int:
    """§17(2)(vi): (fair market value on the date of exercise − the amount the
    employee paid) × the shares. NEVER negative: a grant exercised at or above
    its fair market value gives no perquisite, and a negative figure here would
    be a loss the section does not recognise, which would reduce salary a
    second time."""
    return e.shares * max(0, e.fmv_per_share_paise - e.exercise_price_per_share_paise)


def _validate_benefits_and_shares(emp: Employer) -> None:
    typed = {line.kind for line in emp.exemptions}
    for benefit in emp.retirement_benefits:
        problem = rb.problem_with(benefit)
        if problem:
            raise WorksheetRefused(f"{emp.name}: {problem}")
        if rb.TYPED_KIND[benefit.kind] in typed:
            raise WorksheetRefused(f"{emp.name}: {EXEMPTION_KINDS[rb.TYPED_KIND[benefit.kind]][0]} is entered twice, as an exempt amount and with its facts. Keep one.")
    for ex in emp.esop_exercises:
        if ex.shares < 0 or ex.fmv_per_share_paise < 0 or ex.exercise_price_per_share_paise < 0:
            raise WorksheetRefused(
                f"{emp.name}: an ESOP exercise cannot carry a negative "
                "quantity or price.")


def _validate(employers: list[Employer], hra: Hra) -> None:
    seen = set()
    for emp in employers:
        if emp.key in seen:
            raise WorksheetRefused(f"Two employers carry the key {emp.key!r}.")
        seen.add(emp.key)
        for label, value in (("salary under §17(1)", emp.salary_17_1_paise),
                             ("profits in lieu of salary", emp.profits_in_lieu_17_3_paise),
                             ("professional tax", emp.professional_tax_paise),
                             ("entertainment allowance", emp.entertainment_allowance_paise),
                             ("salary without allowances", emp.salary_without_allowances_paise)):
            if value < 0:
                raise WorksheetRefused(f"{emp.name}: {label} cannot be negative.")
        for line in emp.perquisites:
            if line.kind not in PERQUISITE_KINDS:
                raise WorksheetRefused(
                    f"{emp.name}: perquisite kind {line.kind!r} is not one of "
                    f"{', '.join(PERQUISITE_KINDS)}.")
            if line.amount_paise < 0:
                raise WorksheetRefused(f"{emp.name}: a perquisite cannot be negative.")
        for line in emp.exemptions:
            if line.kind not in EXEMPTION_KINDS:
                raise WorksheetRefused(
                    f"{emp.name}: exemption kind {line.kind!r} is not one of "
                    f"{', '.join(EXEMPTION_KINDS)}.")
            if line.amount_paise < 0:
                raise WorksheetRefused(f"{emp.name}: an exemption cannot be negative.")
        _validate_benefits_and_shares(emp)
    for label, value in (("basic salary", hra.basic_salary_paise),
                         ("HRA received", hra.hra_received_paise),
                         ("rent paid", hra.rent_paid_paise)):
        if value < 0:
            raise WorksheetRefused(f"{label} cannot be negative.")


def _hra_exemption(hra: Hra) -> int:
    """§10(13A) with Rule 2A — the same function the engine uses, so the two
    cannot disagree about it."""
    from domain.income_tax.itr_engine import HRADetails
    return HRADetails(
        basic_salary_paise=hra.basic_salary_paise,
        hra_received_paise=hra.hra_received_paise,
        rent_paid_paise=hra.rent_paid_paise,
        is_metro=hra.is_metro,
    ).exemption_paise()


def _add_shares(emp: Employer, r: EmployerResult, fy: str) -> None:
    """§17(2)(vi) for each exercise, and the start-up's part of it."""
    for ex in emp.esop_exercises:
        value = esop_perquisite_paise(ex)
        r.esop_lines.append({
            "description": ex.description, "shares": ex.shares,
            "fmv_per_share_paise": ex.fmv_per_share_paise,
            "exercise_price_per_share_paise": ex.exercise_price_per_share_paise,
            "perquisite_paise": value,
        })
        r.esop_perquisite_paise += value
        if ex.eligible_startup:
            r.startup_esop_paise += value
        if ex.exercise_price_per_share_paise >= ex.fmv_per_share_paise and ex.shares:
            r.workings.append(
                f"{ex.description or 'ESOP exercise'}: exercised at or above "
                "its fair market value, so there is no perquisite.")
    if r.startup_esop_paise:
        r.workings.append(
            f"Shares of an eligible start-up: {rupee_whole_text(r.startup_esop_paise)} is income of this year, and the tax on it may be paid later, by "
            f"{day_text(last_day(fy))} at the latest and sooner if the shares are sold or the person leaves (§191(2)). The computation shows that tax.")


def _add_typed_exemptions(emp: Employer, r: EmployerResult, out: SalaryResult) -> None:
    """The exempt amounts keyed from Form 16, less those the regime withdraws."""
    for line in emp.exemptions:
        label, new_regime_ok = EXEMPTION_KINDS[line.kind]
        r.exemptions_claimed_paise += line.amount_paise
        if out.use_new_regime and not new_regime_ok:
            r.workings.append(
                f"{label} is not allowed under §115BAC(2): "
                f"{rupee_whole_text(line.amount_paise)} is not deducted.")
            if line.kind == "official_duty_allowance_10_14_i":
                out.gaps.append(
                    f"{emp.name}: an official-duty allowance is keyed without its kind. Under the new regime Rule 2BB(3) "
                    "keeps only travel on tour or transfer, the daily allowance on tour or transfer and conveyance; a "
                    "helper, academic or research, or uniform allowance is not exempt. Choose which it is.")
            continue
        allowed = line.amount_paise
        if line.kind == "vrs_10_10c" and allowed > rb.VRS_LIMIT_PAISE:
            allowed = rb.VRS_LIMIT_PAISE
            out.gaps.append(f"{emp.name}: {rupee_whole_text(line.amount_paise)} is keyed as exempt on voluntary retirement, and §10(10C) exempts no more than "
                            f"{rupee_whole_text(rb.VRS_LIMIT_PAISE)}, so that was taken.")
        r.exemptions_allowed_paise += allowed


def _add_retirement_benefits(emp: Employer, r: EmployerResult, out: SalaryResult) -> list:
    """The benefits entered with their facts. None is withdrawn by either regime. Returns (employer, benefit, exempt) for the checks across employers."""
    pairs = []
    for benefit in emp.retirement_benefits:
        worked = rb.work(benefit, fy=out.fy)
        r.exemptions_claimed_paise += benefit.received_paise
        r.exemptions_allowed_paise += worked.exempt_paise
        r.workings += worked.workings
        out.gaps += [f"{emp.name}: {g}" for g in worked.gaps]
        out.questions += [f"{emp.name}: {q}" for q in worked.questions]
        pairs.append((emp.name, benefit, worked.exempt_paise))
    got = sum(b.received_paise for b in emp.retirement_benefits)
    if got > r.gross_salary_paise:
        out.gaps.append(f"{emp.name}: the retirement benefits received ({rupee_whole_text(got)}) are more than this employer's gross salary "
                        f"({rupee_whole_text(r.gross_salary_paise)}). They are part of the salary: enter them in it first.")
    return pairs


def _add_section_16(emp: Employer, r: EmployerResult, out: SalaryResult) -> None:
    """§16(ii) and §16(iii). The standard deduction is taken once, by the caller."""
    if out.use_new_regime:
        if emp.professional_tax_paise:
            r.workings.append(
                "Professional tax is not allowed under §115BAC(2): not deducted.")
    else:
        r.professional_tax_allowed_paise = emp.professional_tax_paise
    if not emp.entertainment_allowance_paise:
        return
    why = ("the 2025 Act allows none, so it ended with FY 2025-26" if int(out.fy[:4]) >= ENTERTAINMENT_ENDS_FY_START
           else "it is not allowed under §115BAC(2)" if out.use_new_regime
           else "only a Government employee has it" if not emp.is_government else "")
    if why:
        r.workings.append(f"Entertainment allowance: nothing is deducted, because {why}.")
        return
    part = emp.salary_without_allowances_paise // ENTERTAINMENT_PART_OF_SALARY
    if not part:
        out.gaps.append(f"{emp.name}: the entertainment allowance is deducted up to one-fifth of the salary without any allowance or perquisite, and that salary is not "
                        "entered, so nothing is deducted.")
    left = ENTERTAINMENT_LIMIT_PAISE - out.entertainment_allowance_paise
    r.entertainment_allowed_paise = min(emp.entertainment_allowance_paise, part, left)
    out.entertainment_allowance_paise += r.entertainment_allowed_paise
    r.workings.append(f"Entertainment allowance: {rupee_whole_text(r.entertainment_allowed_paise)} is deducted, the least of the allowance, one-fifth of the salary and "
                      f"{rupee_whole_text(ENTERTAINMENT_LIMIT_PAISE)} (§16(ii)).")


def _one_employer(emp: Employer, out: SalaryResult) -> tuple[EmployerResult, list]:
    r = EmployerResult(key=emp.key, name=emp.name, tan=emp.tan,
                       is_previous_employer=emp.is_previous_employer)
    r.salary_17_1_paise = emp.salary_17_1_paise
    r.perquisites_17_2_paise = sum(line.amount_paise for line in emp.perquisites)
    _add_shares(emp, r, out.fy)
    r.profits_in_lieu_17_3_paise = emp.profits_in_lieu_17_3_paise
    r.gross_salary_paise = (r.salary_17_1_paise + r.perquisites_17_2_paise
                            + r.esop_perquisite_paise + r.profits_in_lieu_17_3_paise)
    _add_typed_exemptions(emp, r, out)
    pairs = _add_retirement_benefits(emp, r, out)
    # An exemption cannot exceed the salary it exempts: a larger one is an
    # error in the keying, and deducting it would create a negative salary.
    if r.exemptions_allowed_paise > r.gross_salary_paise:
        out.gaps.append(
            f"{emp.name}: the exemptions keyed ({rupee_whole_text(r.exemptions_allowed_paise)}) "
            f"exceed this employer's gross salary ({rupee_whole_text(r.gross_salary_paise)}); "
            "they were limited to the gross. Check the figures against Form 16.")
        r.exemptions_allowed_paise = r.gross_salary_paise
    _add_section_16(emp, r, out)
    r.net_salary_paise = max(
        0, r.gross_salary_paise - r.exemptions_allowed_paise
        - r.professional_tax_allowed_paise - r.entertainment_allowed_paise)
    return r, pairs


def compute(employers: list[Employer], *, fy: str, use_new_regime: bool,
            hra: Optional[Hra] = None) -> SalaryResult:
    fy = normalise_fy_label(fy)
    hra = hra or Hra()
    _validate(employers, hra)
    rates = rates_for(fy)
    out = SalaryResult(fy=fy, use_new_regime=use_new_regime,
                       caveats=list(NOT_MODELLED))

    benefits: list = []
    for emp in employers:
        r, pairs = _one_employer(emp, out)
        out.employers.append(r)
        benefits += pairs
    out.gaps += rb.across(benefits)

    out.gross_salary_paise = sum(e.gross_salary_paise for e in out.employers)
    out.exemptions_allowed_paise = sum(e.exemptions_allowed_paise for e in out.employers)
    out.professional_tax_paise = sum(e.professional_tax_allowed_paise for e in out.employers)
    out.startup_esop_perquisite_paise = sum(e.startup_esop_paise for e in out.employers)
    out.hra_exemption_paise = 0 if use_new_regime else _hra_exemption(hra)
    if use_new_regime and (hra.hra_received_paise or hra.rent_paid_paise):
        out.gaps.append(
            "House rent allowance is not exempt under §115BAC(2): no §10(13A) "
            "exemption is taken.")

    # The standard deduction is taken ONCE, against the salary after the other
    # exemptions, professional tax and the entertainment allowance and before
    # HRA — the base the engine measures it on, so the two cannot differ.
    base = max(0, out.gross_salary_paise - out.exemptions_allowed_paise
               - out.professional_tax_paise - out.entertainment_allowance_paise)
    limit = (rates.new_regime_standard_deduction_paise if use_new_regime
             else rates.old_regime_standard_deduction_paise)
    out.standard_deduction_paise = min(limit, base)
    out.income_chargeable_paise = max(
        0, base - out.hra_exemption_paise - out.standard_deduction_paise)

    if out.questions:
        out.income_chargeable_paise, out.engine_inputs = None, {}
        out.standard_deduction_paise = out.exemptions_allowed_paise = 0
        for r in out.employers:
            r.net_salary_paise = None
        return out

    out.engine_inputs = {
        # The engine's ONE salary box.
        "gross_salary_paise": base,
        # What of it is a start-up's shares, whose tax is paid later.
        "startup_esop_perquisite_paise": min(base, out.startup_esop_perquisite_paise),
        # And HRA through its own fields.
        "hra": {
            "basic_salary_paise": hra.basic_salary_paise,
            "hra_received_paise": hra.hra_received_paise,
            "rent_paid_paise": hra.rent_paid_paise,
            "is_metro": hra.is_metro,
        },
    }
    return out
