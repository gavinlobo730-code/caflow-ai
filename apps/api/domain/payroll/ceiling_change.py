"""What a payroll run says about the provident fund wage ceiling having changed INSIDE September 2026 (POST-A-906).

THE MONTH ITSELF IS SETTLED. EPFO's FAQs on S.O. 5109(E) (stored, labour-codes/epfo-faqs-wage-ceiling-25000-2026-09.txt, read
26-12-2026) work September 2026 in two periods in one return, each under its own ceiling, and `statutory.PFRates.ceiling_for` does so for
every member. Until they were read the month was worked on Rs 15,000 throughout and named, because no text said which ceiling applied.

WHAT IS LEFT ARE FACTS ABOUT A PERSON the product does not hold, or cases the FAQs' examples do not reach. Each is named with the person
and the figure, and none is guessed:
  * who became a provident fund member only on the day of the change (question 7, scenario A, and questions 28 to 31): only the second
    period counts for them, and nothing here records the day a membership began;
  * who is recorded as outside the pension scheme on a wage within the new ceiling: para 7(1)(iii) of the Pension Scheme, 2026 (G.S.R.
    847(E), from 17-09-2026) makes a member of the provident fund on such a wage a pension member, and EPFO's questions 7 (scenario B), 9
    and 12 work it. The record does not say WHY they are outside it, and a pension already drawn keeps somebody out, so nobody is moved:
    they are named, in September and in every month after it until the record or the CA answers. A member past the pension age is not;
  * unpaid days, or a joining day, inside the month: the examples are full months;
  * a member who contributes on the whole wage: scenario B works the insurance contribution on the whole Rs 20,000, while the Insurance
    Scheme, 2026 holds it to the ceiling (para 5(1)), which is what is done here and in every other month.

A pure module: no database, no clock. The draft and the release both ask it of the slips.
"""
from __future__ import annotations

from typing import Iterable

from domain.day_text import day_text
from domain.money_sentence import rupee_text, rupee_whole_text
from domain.payroll import pension_age
from domain.payroll.statutory import PF_WAGE_CEILINGS, pf_rates_for_month, wage_ceiling_for_month, wage_month_of

#: How many people one sentence names before it counts the rest.
NAMED_AT_MOST = 10

#: The day paragraph 7(1)(iii) of the Pension Scheme, 2026 brought members within the ceiling into it: the day of the notification it speaks of.
PENSION_JOINED_FROM = PF_WAGE_CEILINGS[-1].effective_from


def _names(people: list[tuple[str, int]]) -> str:
    shown = [who for who, _ in people[:NAMED_AT_MOST]]
    rest = len(people) - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest else "")


def _part(wages_paise: int, ceiling_paise: int, days: int, of: int) -> int:
    """The wage held to one ceiling and taken for its days, to the paisa, as EPFO prints it."""
    return (2 * min(wages_paise, ceiling_paise) * days + of) // (2 * of)


def _wages(slip: dict) -> int:
    return int(slip.get("pf_wages_paise") or 0) + int(slip.get("one_time_pf_wages_paise") or 0)


def _outside_the_pension(slip: dict, emp: dict, ceiling_paise: int, ym: tuple[int, int]) -> bool:
    """Pays provident fund on a wage within the ceiling, is recorded as outside the pension scheme, and is not past its age."""
    if emp.get("eps_eligible", True) or _wages(slip) > ceiling_paise:
        return False
    state, _ = pension_age.pension_share(emp.get("date_of_birth"), ym[0], ym[1], False)
    return state != pension_age.NOT_DUE


def _later_month(slips: list[dict], by_id: dict[str, dict], ceiling_paise: int, ym: tuple[int, int]) -> list[str]:
    """A month after the change. Unpaid days can bring a higher wage under the ceiling for one month, so such a slip decides nothing."""
    outside = [(emp.get("name") or "An employee", _wages(slip)) for slip in slips
               if int(slip.get("pf_employee_paise") or 0) and not int(slip.get("lop_days") or 0)
               and _outside_the_pension(slip, emp := by_id.get(str(slip.get("employee_id"))) or {}, ceiling_paise, ym)]
    if not outside:
        return []
    return [f"These pay provident fund on wages within {rupee_whole_text(ceiling_paise)} a month and are recorded as outside the pension scheme: "
            f"{_names(outside)}. The Pension Scheme, 2026 (paragraph 7(1)(iii)) and EPFO's FAQs make a member on such a wage a pension member "
            f"from {day_text(PENSION_JOINED_FROM)}. The run puts the employer's whole share in provident fund. Tick the pension scheme on "
            "their record and work the run again, unless something else keeps them out, such as a pension already drawn."]


def gaps(slips: Iterable[dict], by_id: dict[str, dict], fy: str | None, month: int | None) -> list[str]:
    """The sentences for a run of the financial year `fy` and calendar month number `month`; [] for every month before the change."""
    ym = wage_month_of(fy, month)
    if ym is None or ym < (PENSION_JOINED_FROM.year, PENSION_JOINED_FROM.month):
        return []
    slips = list(slips)
    change = wage_ceiling_for_month(*ym)
    if not change.straddles:
        return _later_month(slips, by_id, change.ceiling_paise, ym)
    rates = pf_rates_for_month(fy, month)
    of = sum(days for _, days in change.parts)
    old, (new, last_days) = change.parts[0][0], change.parts[-1]
    from_day = day_text(change.effective_from)
    newly: list[tuple[str, int]] = []
    outside: list[tuple[str, int]] = []
    broken: list[tuple[str, int]] = []
    whole: list[tuple[str, int]] = []
    for slip in slips:
        wages = _wages(slip)
        if not int(slip.get("pf_employee_paise") or 0):
            continue
        emp = by_id.get(str(slip.get("employee_id"))) or {}
        person = (emp.get("name") or "An employee", wages)
        if _outside_the_pension(slip, emp, new, ym):
            outside.append(person)
        if wages <= old:
            continue                                    # both periods take the whole of a wage within the earlier ceiling
        if slip.get("pf_on_actual_wages"):
            whole.append(person)
        elif wages <= new and emp.get("eps_eligible", True):
            newly.append(person)
        if int(slip.get("lop_days") or 0) > 0 or str(emp.get("joining_date") or "")[:7] == f"{ym[0]:04d}-{ym[1]:02d}":
            broken.append(person)

    out: list[str] = []
    lead = (f"The provident fund wage limit went from {rupee_whole_text(old)} to {rupee_whole_text(new)} on {from_day}, inside this month, "
            "so each wage is worked in two parts, as EPFO's FAQs show. ")
    if newly:
        who, wages = newly[0]
        out.append(lead + f"Everyone is taken as a member for the whole month. If any of these became a member only on {from_day}, because of the "
                   f"new limit, only the last {last_days} days count for them: {_names(newly)}. For {who} that is "
                   f"{rupee_text(_part(wages, new, last_days, of))} of wages and not {rupee_text(min(wages, rates.ceiling_for(wages)))}. The day "
                   "somebody became a member is not recorded here, so check them before the return is filed.")
    if outside:
        who, wages = outside[0]
        out.append(lead + f"These pay provident fund and are recorded as outside the pension scheme: {_names(outside)}. The Pension Scheme, 2026 "
                   f"(paragraph 7(1)(iii)) and the FAQs make a member on such a wage a pension member from {from_day}, so for {who} the pension "
                   f"share is due on {rupee_text(_part(wages, new, last_days, of))} of wages. The run puts the employer's whole share in "
                   "provident fund. Check each one, unless something else keeps them out of the pension, such as a pension already drawn.")
    if broken:
        out.append(lead + f"EPFO's examples are full months. These had unpaid days or joined during the month, and are worked in the same "
                   f"{of - last_days} and {last_days} days of {of}, which no text read settles: {_names(broken)}.")
    if whole:
        who, wages = whole[0]
        out.append(lead + f"These contribute on their whole wage: {_names(whole)}. EPFO's example works the insurance contribution on the whole wage "
                   f"too, while the insurance scheme holds it to the wage limit. The run follows the scheme: for {who}, on "
                   f"{rupee_text(rates.ceiling_for(wages))} of wages. Compare it with the challan.")
    return out
