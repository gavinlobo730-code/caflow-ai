"""What of a gratuity, leave encashment, commuted pension, voluntary-retirement or retrenchment sum is exempt (POST-B-127).

WHAT WAS MISSING
    Schedule S took the EXEMPT amount the CA keyed and applied no limit, so a figure above the section's own ceiling went through. Here the facts are taken
    instead (what was received, from whom, the average salary, the years) and the exempt part is worked out, with the limb that bit named.

THE RULES, EACH READ 28-12-2026 IN THE STORED ACT
    §10(10)     Gratuity. From the Government (i): all of it. Under the gratuity law (ii): up to its own formula. Any other (iii): up to half a month's
                average salary of the last ten months for each completed year, within the notified limit. The formula and the limit are payroll's
                (`domain/payroll/gratuity`), so an employer's settlement and the employee's return cannot disagree.
    §10(10AA)   Leave encashed on retirement: `domain/payroll/leave_encashment`, for the same reason.
    §10(10A)    Commuted pension. From the Government, a local authority or a statutory corporation (i), or from a fund under §10(23AAB) (iii): all of it.
                From any other employer (ii): the commuted value of one-third of the pension where a gratuity is also received, and of one-half where not.
    §10(10B)    Retrenchment: the least of what was received, the sum of section 25F(b) of the Industrial Disputes Act, and the notified Rs 5,00,000
                (Notification 10969 of 25-06-1999, as CBDT Circular 24/2022 para 5.3.5 states it); all of it under a scheme the Central Government approved.
    §10(10C)    Voluntary retirement: up to Rs 5,00,000, once in a lifetime, not where relief under §89 is taken on it, under a scheme that meets Rule 2BA.
    From tax year 2026-27 the same rules are deductions from salary, section 19(1) of the Income-tax Act 2025, Table Sl. Nos. 3 to 14.

    None is withdrawn by the new regime: §115BAC(2)(i) names clauses (5), (13A), (14), (17) and (32) of §10, and section 202(2)(a)(iv) of the 2025 Act
    names Sl. No. 1 of that Table alone.

WHAT IS NOT KNOWN IS ASKED (POST-A-998)
    A fact that decides the limit and is not given is a question, and while one stands there is no exempt figure and the salary that holds the sum is not
    worked out. Until then nothing was exempted for it, or the lower of two limits was taken, and the income was given too high.

All amounts are integer paise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from domain.money_sentence import rupee_whole_text
from domain.payroll import gratuity, leave_encashment

VERIFIED = True

GRATUITY, LEAVE, PENSION, VRS, RETRENCHMENT = "gratuity", "leave_encashment", "commuted_pension", "voluntary_retirement", "retrenchment"
KINDS: dict[str, str] = {
    GRATUITY: "Gratuity — §10(10)", LEAVE: "Leave encashed on retirement — §10(10AA)", PENSION: "Commuted pension — §10(10A)",
    VRS: "Voluntary retirement — §10(10C)", RETRENCHMENT: "Retrenchment compensation — §10(10B)",
}
#: Who paid it, where the section turns on that.
PAID_BY: dict[str, dict[str, str]] = {
    GRATUITY: {"government": "The Government or a local authority", "gratuity_law": "An employer under the gratuity law", "other": "Any other employer"},
    LEAVE: {"government": "The Central or a State Government", "other": "Any other employer"},
    PENSION: {"government": "The Government, a local authority or a statutory corporation", "fund": "A pension fund of an insurer (§10(23AAB))", "other": "Any other employer"},
    VRS: {}, RETRENCHMENT: {"approved_scheme": "Under a scheme the Central Government approved", "other": "Any other retrenchment"},
}
#: The typed exempt amount each kind would double.
TYPED_KIND = {GRATUITY: "gratuity_10_10", LEAVE: "leave_encashment_10_10aa", PENSION: "commuted_pension_10_10a", VRS: "vrs_10_10c",
              RETRENCHMENT: "retrenchment_10_10b"}

#: §10(10C) and Sl. No. 12.
VRS_LIMIT_PAISE = 5_00_000_00
#: §10(10B), proviso (ii).
RETRENCHMENT_LIMIT_PAISE = 5_00_000_00
#: §10(10A)(ii): the part of the pension whose commuted value is exempt, with and without a gratuity.
PENSION_PART_WITH_GRATUITY, PENSION_PART_WITHOUT = 3, 2


@dataclass(frozen=True)
class Benefit:
    kind: str
    received_paise: int
    paid_by: str = ""
    average_monthly_salary_paise: int = 0
    years: int = 0
    leave_days: int = 0
    retired_on: Optional[date] = None
    #: §10(10A)(ii): the commuted value of the WHOLE pension.
    full_commuted_value_paise: int = 0
    gratuity_also_received: Optional[bool] = None
    #: §10(10B): the sum section 25F(b) gives.
    section_25f_paise: int = 0
    #: Exempted in an earlier year or by another employer. None is "nobody said".
    used_before_paise: Optional[int] = None
    #: §10(10C): never claimed before, no §89 relief on it, and the scheme meets Rule 2BA.
    vrs_conditions_met: Optional[bool] = None


@dataclass
class Worked:
    #: Nil, and not the answer, while `questions` holds one.
    exempt_paise: int = 0
    workings: list = field(default_factory=list)
    gaps: list = field(default_factory=list)
    questions: list = field(default_factory=list)


def problem_with(b: Benefit) -> Optional[str]:
    """The one thing wrong with a line, or None."""
    if b.kind not in KINDS:
        return f"the kind of retirement benefit {b.kind!r} is not one of {', '.join(KINDS)}."
    if b.paid_by and b.paid_by not in PAID_BY[b.kind]:
        return f"{KINDS[b.kind]}: who paid it must be one of {', '.join(PAID_BY[b.kind]) or 'none'}."
    amounts = (b.received_paise, b.average_monthly_salary_paise, b.years, b.leave_days, b.full_commuted_value_paise, b.section_25f_paise, b.used_before_paise or 0)
    return f"{KINDS[b.kind]}: a figure cannot be negative." if min(amounts) < 0 else None


def _limit(asked: dict[str, int], label: str, out: Worked) -> int:
    """The least of the figures, and which one it was."""
    least = min(asked, key=lambda k: asked[k])
    out.workings.append(f"{label}: {rupee_whole_text(asked[least])} is exempt, the least of " + ", ".join(f"{k} {rupee_whole_text(v)}" for k, v in asked.items()) + ".")
    return asked[least]


def _gratuity(b: Benefit, out: Worked, act_2025: bool) -> int:
    if b.paid_by == "government":
        out.workings.append("Gratuity from the Government or a local authority: all of it is exempt (§10(10)(i)).")
        return b.received_paise
    if not b.paid_by:
        out.questions.append("Gratuity: who paid it? The Government's is exempt in full, and one under the gratuity law has a formula of its own.")
    if not b.average_monthly_salary_paise:
        out.questions.append("Gratuity: what was the monthly salary? The limit is worked on it.")
    if not b.years:
        out.questions.append("Gratuity: how many completed years of service were there? The limit is worked on them.")
    left = gratuity.GRATUITY_CEILING_PAISE
    if b.paid_by == "gratuity_law" and act_2025:
        if b.used_before_paise:
            out.workings.append("What an earlier employer's gratuity used is not taken off a gratuity under the gratuity law from tax year 2026-27: section 19(2)(a) "
                                "of the Income-tax Act 2025 adds employers together for Sl. No. 6 alone.")
    elif b.used_before_paise is None:
        out.questions.append("Gratuity: how much was exempted before? The limit is one for a lifetime, across employers. Enter 0 if none was.")
    else:
        left = max(0, left - b.used_before_paise)
    if out.questions:
        return 0
    if b.paid_by == "gratuity_law":
        return _limit({"received": b.received_paise, "the gratuity law's own formula": gratuity.amount_under_the_law(b.average_monthly_salary_paise, b.years),
                       "the limit left": left}, "Gratuity under the gratuity law (§10(10)(ii))", out)
    half = b.average_monthly_salary_paise // 2 * b.years
    return _limit({"received": b.received_paise, "half a month's average salary for each completed year": half, "the limit left": left},
                  "Gratuity (§10(10)(iii))", out)


def _leave(b: Benefit, out: Worked) -> int:
    if not b.paid_by:
        out.questions.append("Leave encashment: who paid it? The Central or a State Government's is exempt in full.")
    if b.paid_by != "government":
        if not b.years:
            out.questions.append("Leave encashment: how many completed years of service were there? At most thirty days' leave counts for each.")
        if not b.leave_days:
            out.questions.append("Leave encashment: how many days of leave were encashed?")
    got = leave_encashment.compute(
        amount_received_paise=b.received_paise, average_monthly_salary_paise=b.average_monthly_salary_paise or None, completed_years_of_service=b.years,
        leave_days_encashed=b.leave_days, on_retirement=True, retired_on=b.retired_on, is_government_employee=b.paid_by == "government",
        exemption_already_used_paise=b.used_before_paise)
    out.workings += [f"Leave encashment: {n}" for n in got.notes]
    out.gaps += [f"Leave encashment: {g}" for g in got.gaps]
    out.questions += [f"Leave encashment: {q}" for q in got.questions]
    if out.questions:
        return 0
    if b.paid_by != "government" and got.limb_statutory_paise:
        out.workings.append(
            f"Leave encashment: {rupee_whole_text(got.exempt_paise)} is exempt, the least of received {rupee_whole_text(got.limb_actual_paise)}, the limit left "
            f"{rupee_whole_text(got.limb_statutory_paise)}, ten months' average salary {rupee_whole_text(got.limb_ten_months_paise)} and the leave at credit, thirty "
            f"days a year at most, {rupee_whole_text(got.limb_leave_credit_paise)}.")
    return got.exempt_paise


def _pension(b: Benefit, out: Worked) -> int:
    if b.paid_by in ("government", "fund"):
        out.workings.append("Commuted pension from the Government, a local authority, a statutory corporation or an insurer's pension fund: all of it is exempt "
                            "(§10(10A)(i) and §10(10A)(iii)).")
        return b.received_paise
    if not b.paid_by:
        out.questions.append("Commuted pension: who paid it? The Government's, a statutory corporation's and an insurer's pension fund's is exempt in full.")
    if not b.full_commuted_value_paise:
        out.questions.append("Commuted pension: what is the commuted value of the whole pension? The limit is one-third or one-half of it.")
    if b.gratuity_also_received is None and not (b.full_commuted_value_paise and b.received_paise <= b.full_commuted_value_paise // PENSION_PART_WITH_GRATUITY):
        out.questions.append("Commuted pension: was a gratuity also received? One-third of the pension's commuted value is exempt where it was, one-half where not.")
    if out.questions:
        return 0
    part = PENSION_PART_WITHOUT if b.gratuity_also_received is False else PENSION_PART_WITH_GRATUITY
    words = "one-half of the pension's commuted value" if part == PENSION_PART_WITHOUT else "one-third of the pension's commuted value"
    return _limit({"received": b.received_paise, words: b.full_commuted_value_paise // part}, "Commuted pension (§10(10A)(ii))", out)


def _voluntary(b: Benefit, out: Worked) -> int:
    if b.vrs_conditions_met is None:
        out.questions.append("Voluntary retirement: are the conditions of §10(10C) met? It is allowed once in a lifetime, not where relief under §89 is taken on the same "
                             "sum, and only under a scheme that meets Rule 2BA.")
        return 0
    if not b.vrs_conditions_met:
        out.gaps.append("Voluntary retirement: the conditions of §10(10C) are said not to be met, so nothing is exempted. It is allowed once in a lifetime, not where relief under §89 "
                        "is taken on the same sum, and only under a scheme that meets Rule 2BA.")
        return 0
    return _limit({"received": b.received_paise, "the limit": VRS_LIMIT_PAISE}, "Voluntary retirement (§10(10C))", out)


def _retrenchment(b: Benefit, out: Worked) -> int:
    if b.paid_by == "approved_scheme":
        out.workings.append("Retrenchment under a scheme the Central Government approved: the limits do not apply (§10(10B), second proviso).")
        if b.received_paise > RETRENCHMENT_LIMIT_PAISE:
            out.gaps.append(f"Retrenchment: the e-filing utility's own rule 184 does not take more than {rupee_whole_text(RETRENCHMENT_LIMIT_PAISE)} here, though the "
                            "section sets no limit for an approved scheme.")
        return b.received_paise
    if not b.paid_by and not (b.section_25f_paise and b.received_paise <= min(b.section_25f_paise, RETRENCHMENT_LIMIT_PAISE)):
        out.questions.append("Retrenchment: was it under a scheme the Central Government approved? The limits do not apply to one that was.")
    if not b.section_25f_paise:
        out.questions.append("Retrenchment: what sum does section 25F(b) of the Industrial Disputes Act give? It is one of the limits.")
    if out.questions:
        return 0
    return _limit({"received": b.received_paise, "section 25F(b)": b.section_25f_paise, "the notified limit": RETRENCHMENT_LIMIT_PAISE},
                  "Retrenchment (§10(10B))", out)


def work(b: Benefit, *, fy: str) -> Worked:
    """The exempt part of one benefit, never more than was received."""
    out = Worked()
    if not b.received_paise:
        return out
    if b.kind == GRATUITY:
        got = _gratuity(b, out, int(fy[:4]) >= 2026)
    else:
        got = {LEAVE: _leave, PENSION: _pension, VRS: _voluntary, RETRENCHMENT: _retrenchment}[b.kind](b, out)
    out.exempt_paise = min(b.received_paise, max(0, got))
    return out


def across(pairs: list[tuple[str, Benefit, int]]) -> list[str]:
    """What the return refuses across employers. `pairs` is (employer, benefit, exempt)."""
    said = []
    with_exempt = [(who, b.kind) for who, b, exempt in pairs if exempt]
    for kind, rule in ((GRATUITY, 175), (PENSION, 176)):
        whose = [who for who, k in with_exempt if k == kind]
        if len(set(whose)) > 1:
            said.append(f"{KINDS[kind]} is exempted against more than one employer ({', '.join(dict.fromkeys(whose))}). The section allows it within the one limit; "
                        f"the e-filing utility's rule {rule} takes it against one employer only.")
    if {VRS, RETRENCHMENT} <= {k for _who, k in with_exempt}:
        said.append("Both a voluntary-retirement and a retrenchment exemption are taken. The e-filing utility's rule 186 takes only one of them.")
    return said
