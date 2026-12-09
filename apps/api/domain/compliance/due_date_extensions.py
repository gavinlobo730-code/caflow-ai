"""Every due-date extension the product applies, read from its notification and kept here, in the repository (POST-A-653).

THE OWNER'S DECISION (the night of 6 to 7 December 2026, IST). An extension notified by CBDT or CBIC moves a statutory date for
every firm at once, so it is recorded by Claude from the notification itself, read in full and stored under
`docs/compliance/sources/`, and it is held here, where every entry is reviewed with its source and tested. The platform pages
no longer keep a form for it: a date typed into a form is a date nobody can trace to the text it came from.

HOW IT REACHES THE CALENDAR. `services.due_date_extension_service.sync_from_repository` writes this table into
`public.due_date_extensions` (migration 803) when the API starts, withdraws a row this table no longer holds, and asks
`public.apply_due_date_extensions` to move every obligation each entry covers, in every firm. So the database stays the one place
the compliance calendar reads, and this file is the one place an entry is made.

HOW TO ADD ONE. Read the notification in full; store its text under `docs/compliance/sources/` with its provenance; add an
`Extension` below naming that file in `source`, with `also_moves` saying, from the text, whether it moves the late fee or the
interest as well as the date; run the tests (each entry is checked against the calendar's rules and its source must exist and
carry the notification's own number). Nothing is entered from a news item, a portal banner or memory.

HOW IT REACHES A DATE WORKED OUT ON THE SPOT (POST-A-624). `in_force` below, through `domain/compliance/dates_in_force`: the
workspaces, the late-fee and interest working, the compliance and income-tax routers, the payroll hand-off and the filing
walk-throughs. Three readers keep the rule's date on purpose, because whether an extension of the return's date also moves them
is a question of each notification's own words: the GST record-keeping period (`domain/dpdp/retention`, CGST Act s.36 counts
from the due date of the annual return), the Form 10-IEA date (`domain/income_tax/regime_election`) and the capital-gains
deposit deadline (`services/capital_gain_exemption_service`). Read those against the text when an extension is added.

IT IS EMPTY ON PURPOSE. No extension notification has been read for a period the product holds; the table ships with none.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional


#: The clocks a figure is CHARGED from, as distinct from the date a return or deposit is shown as due. An extension moves the date
#: shown; whether it also moves the late fee or the interest is what its own notification says, and notifications differ (an
#: income-tax extension has often kept s.234A interest running from the original date), so each entry states it, read from the text.
CLOCK_DEADLINE = "deadline"
CLOCK_LATE_FEE = "late_fee"
CLOCK_INTEREST = "interest"
CHARGED_CLOCKS = frozenset({CLOCK_LATE_FEE, CLOCK_INTEREST})


@dataclass(frozen=True)
class Extension:
    """One extension: which obligation, the periods it covers (by the obligation's own period start), the states it reaches
    (None: everywhere), the new due date, the notification it was read from, and which charged clocks (`CHARGED_CLOCKS`) the
    notification's text also moves. `also_moves` has no default: an entry says it, even when the answer is none."""
    obligation_type: str
    covers_from: date
    covers_to: date
    extended_due_date: date
    notification: str              # its number and the authority that issued it, as printed
    notification_date: date
    source: str                    # the stored text under docs/compliance/sources/, repository-relative
    read_on: date                  # the day it was read
    also_moves: frozenset[str]     # of CHARGED_CLOCKS: what the notification's text says the extension also moves
    state_codes: Optional[tuple[str, ...]] = None


#: The extensions in force, oldest first. Shrinks only by withdrawal, which is a commit that says why.
EXTENSIONS: tuple[Extension, ...] = ()

#: What the database row records as who entered it, for every row this table writes.
RECORDED_BY = "repository"


def in_force(obligation_type: str, period_start: date, rule_date: date, state_code: Optional[str] = None,
             extensions: Optional[tuple[Extension, ...]] = None, clock: str = CLOCK_DEADLINE) -> date:
    """The date the law now sets for one obligation: the rule's date, or the latest extension above that covers it (POST-A-624).

    `clock` says which date is asked for. The DEADLINE (the default) is the date a return or deposit is shown as due and judged
    overdue or on time by, and every covering extension moves it, as the database moves the calendar's stored obligations. A
    late fee's or an interest's clock (`CLOCK_LATE_FEE`, `CLOCK_INTEREST`) is moved only by an extension whose notification says it
    moves that clock too (`Extension.also_moves`); otherwise the figure is still charged from the rule's date, which can only
    over-state it, never hide one that is owed.

    The rule of `public.apply_due_date_extensions` (migration 803), stated here for a date worked out on the spot rather than read
    from the calendar: an extension reaches an obligation of its own type whose period starts inside the extension's span, in a
    state it names (or anywhere where it names none; a state-limited extension does not reach an obligation whose state is not
    known), and only where it is LATER than the rule's date; of those, the latest wins.
    `tests/test_the_date_the_law_now_sets_is_one_rule_pg.py` holds the two to the same answers.

    `period_start` is the obligation's own period start, as the calendar's generator writes it: the month for a monthly return or
    deposit, the quarter's first month for a quarterly one, 1 April for an annual one, and the instalment's own date for advance
    tax. `domain/compliance/dates_in_force` works it out for each kind.
    """
    if clock != CLOCK_DEADLINE and clock not in CHARGED_CLOCKS:
        raise ValueError(f"not a clock: {clock!r}")
    best = rule_date
    for e in (EXTENSIONS if extensions is None else extensions):
        if clock != CLOCK_DEADLINE and clock not in e.also_moves:
            continue
        if e.obligation_type != obligation_type or not (e.covers_from <= period_start <= e.covers_to):
            continue
        if e.state_codes is not None and (state_code is None or state_code not in e.state_codes):
            continue
        if e.extended_due_date > best:
            best = e.extended_due_date
    return best

