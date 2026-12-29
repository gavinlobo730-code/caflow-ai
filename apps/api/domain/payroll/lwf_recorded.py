"""A State's Labour Welfare Fund as a FIRM recorded it, off the notification it read (POST-B-159).

Two Acts are held in `lwf.ACTS`, each read in its own text. Fourteen more States and union territories levy the fund, each by its own notification. So the
firm records what it read once, with the notification it came from, and every client of the firm uses it: the same bargain as the professional-tax slabs
(`firm_rates`).

ONLY A FIXED SUM ON FIXED MONTHS CAN BE RECORDED. A State that charges a share of the wages, or different sums by wage, stays a named gap: recording it as one
sum would be a wrong deduction with a notification beside it.

A STATE HELD HERE IS NOT RECORDED OVER. Where a State's text has been read and a firm reads another figure, that is for us to correct for everybody.

THE COUNT IS THE LAST DAY OF EACH MONTH CHOSEN, which is what every text stored so far says in its own words, and the months and the pay-by day belong to the
State and not to one set of its amounts: two sets of one State that disagree about them are refused, because a payment could then not say what it is for.
"""
from __future__ import annotations

from collections import defaultdict
from calendar import monthrange
from datetime import date
from typing import Any, Iterable, Mapping, Optional

from domain.payroll.lwf import ACTS, APPRENTICE, LEVYING_STATES, MANAGER, OTHER_WORK, SUPERVISOR, Act, Rate

#: What each reason for leaving a person out is called where the State's own words were not read by us.
LEFT_OUT_WORDS: dict[str, str] = {
    MANAGER: "employed mainly in a managerial or administrative capacity",
    SUPERVISOR: "a supervisor the State's Act leaves out",
    APPRENTICE: "an apprentice",
    OTHER_WORK: "work the State's Act does not cover",
}
#: The most any one share may be: a slip of the keyboard is refused, and no State's fixed sum read so far is near it.
MOST_PAISE = 5_000_00

COLUMNS = ("id, state, effective_from, employee_paise, employer_paise, count_months, pay_by_months, pay_by_day, establishment, from_people, leaves_out, "
           "notification_reference, notification_date, note")


def may_be_recorded() -> dict[str, str]:
    """The States a firm may record, by code: those that levy the fund and are not worked out here already."""
    return {code: name for code, name in sorted(LEVYING_STATES.items(), key=lambda kv: kv[1]) if code not in ACTS}


def _day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _act(state: str, rows: list[Mapping[str, Any]]) -> Act:
    newest = sorted(rows, key=lambda r: _day(r["effective_from"]), reverse=True)
    last = newest[0]
    return Act(
        state, str(last["notification_reference"]), "", tuple((m, monthrange(2000, m)[1]) for m in sorted(int(x) for x in last["count_months"])),
        tuple(Rate(_day(r["effective_from"]), int(r["employee_paise"]), int(r["employer_paise"])) for r in newest),
        pay_by_words(int(last["pay_by_months"]), int(last["pay_by_day"])), tuple((_day(r["effective_from"]), str(r["establishment"])) for r in newest) + ((date.min, str(newest[-1]["establishment"])),),
        tuple((_day(r["effective_from"]), int(r["from_people"])) for r in newest) + ((date.min, int(newest[-1]["from_people"])),),
        {k: LEFT_OUT_WORDS[k] for k in LEFT_OUT_WORDS if k in (last.get("leaves_out") or [])},
        pay_by=(int(last["pay_by_months"]), int(last["pay_by_day"])), read_in=str(last["notification_reference"]))


def acts_of(rows: Iterable[Mapping[str, Any]]) -> dict[str, Act]:
    """The two Acts held here, and each State the firm recorded. A State held here is never replaced by a firm's row for it."""
    of: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        code = str(r.get("state") or "").upper()
        if code in LEVYING_STATES and code not in ACTS:
            of[code].append(r)
    return {**ACTS, **{code: _act(code, mine) for code, mine in sorted(of.items())}}


def pay_by_words(months: int, day: int) -> str:
    """The pay-by day as a person says it: "by the 14th of the month after the count"."""
    ending = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    when = {0: "of the same month", 1: "of the month after the count"}.get(months, f"of the {months}{'rd' if months == 3 else 'nd' if months == 2 else 'th'} month after "
                                                                                   "the count")
    return f"by the {day}{ending} {when}"


def problem_with(row: Mapping[str, Any], others: Iterable[Mapping[str, Any]], today: date) -> Optional[str]:
    """One sentence for what is wrong with a set somebody typed, or None. `others` are the firm's other sets for the same State."""
    code = str(row["state"]).upper()
    if code in ACTS:
        return f"{LEVYING_STATES[code]}'s fund is already worked out here from its own Act. If you read another figure, tell us and we will correct it for everybody."
    if code not in LEVYING_STATES:
        return "Choose the State from the list: no other levies a Labour Welfare Fund on this list."
    employee, employer = int(row["employee_paise"]), int(row["employer_paise"])
    if employee < 0 or employer < 0 or not employee + employer:
        return "Type what the employee pays and what the employer pays. One of them can be nil, not both."
    if max(employee, employer) > MOST_PAISE:
        return "One of the amounts is above Rs 5,000 a person. Check it against the notification."
    if employee % 100 or employer % 100:
        return "These amounts are whole rupees."
    months = [int(m) for m in row["count_months"]]
    if not months or len(set(months)) != len(months) or not all(1 <= m <= 12 for m in months):
        return "Choose the months whose last day the State counts the staff on."
    if not str(row.get("establishment") or "").strip():
        return "Type who the State's Act reaches, in its own words. It is what each client is asked."
    if not str(row.get("notification_reference") or "").strip():
        return "Say which notification or section you read this in."
    if _day(row["notification_date"]) > today:
        return "The notification cannot be dated after today."
    if any((sorted(int(m) for m in o["count_months"]), int(o["pay_by_months"]), int(o["pay_by_day"]))
           != (sorted(months), int(row["pay_by_months"]), int(row["pay_by_day"])) for o in others):
        return (f"You have other amounts for {LEVYING_STATES[code]} with different months or another pay-by day. Remove those first if this is the right reading, "
                "because a payment has to be for one set of months.")
    return None


def said(row: Mapping[str, Any]) -> dict[str, Any]:
    """A recorded set as the screen shows it."""
    return {**{k: row.get(k) for k in ("state", "effective_from", "employee_paise", "employer_paise", "count_months", "pay_by_months", "pay_by_day", "establishment",
                                       "from_people", "leaves_out", "notification_reference", "notification_date", "note")},
            "name": LEVYING_STATES.get(str(row["state"]), str(row["state"])), "paid": pay_by_words(int(row["pay_by_months"]), int(row["pay_by_day"]))}
