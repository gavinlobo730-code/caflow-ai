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
walk-throughs. Two readers keep the rule's date on purpose, because whether an extension of the return's date also moves them
is a question of each notification's own words: the Form 10-IEA date (`domain/income_tax/regime_election`) and the capital-gains
deposit deadline (`services/capital_gain_exemption_service`). Read those against the text when an extension is added. The GST
record-keeping period was the third until 26-12-2026 (POST-A-888): CGST Act s.36 counts "from the due date of furnishing of annual
return", and each annual-return notification below extends "the time limit for furnishing of the annual return specified under
section 44", which one of them prints as the "Due date for furnishing return under section 44". So `domain/dpdp/retention` reads them.

WHAT IS HELD (POST-A-718, read 15-12-2026 IST from the circulars the owner downloaded):
  * CBDT Circular No. 07/2026 of 28-09-2026 moves the AY 2026-27 return of the persons in Sl. No. 2 of the Table in Explanation 2
    to s.139(1) (a company, an assessee whose accounts must be audited, a partner of such a firm, where s.92E does not apply)
    "from 31.10.2026 to 21.11.2026", and with it, by clause (ii) of the Explanation to s.44AB, the audit report's specified date to
    21-10-2026. It says nothing of interest or a fee, so `also_moves` is empty and s.234A interest and the s.234F fee are still
    charged from the rule's date. Each entry names the date it extends FROM (`extends_from`), because s.139(1) gives other persons
    other dates and the circular moves only this one: without it the entry would also have moved every 31 July and 31 August return
    (migration 838). The audit report's 30-09-2026 is the date Explanation (ii) to s.44AB gives for a 31 October return (one month
    prior; `compliance_engine.tax_audit_report_due_date`).
  * CBDT Circular No. 2/2026 (March 2026) moves the s.203 TDS certificate for the quarter ending 31-12-2025 to 31-03-2026. It is NOT
    an entry: the calendar keeps no obligation for issuing a TDS certificate (EXTENDABLE_OBLIGATION_TYPES) and nothing in the
    product dates one, so there is nothing for it to move. Its stored text is a scan whose number and day are smudged.

  * Notifications 12/2021 and 17/2021-Central Tax move the monthly GSTR-1 for April and May 2021 to the 26th (POST-A-763).
  * Notification 25/2022-Central Tax moves the GSTR-1 for November 2022 to 13-12-2022 for registrations whose principal place of
    business is in one of thirteen districts of Tamil Nadu. It is NOT an entry: no district is recorded for a registration, and an
    entry for the whole State would move a date the notification left alone.

  * The annual return of FY 2017-18, 2018-19 and 2019-20 (POST-A-888): 06/2020, 80/2020 and 04/2021-Central Tax. FY 2017-18's date is
    set by State. FY 2018-19 was moved four times (15, 41, 69 and 80 of 2020) and FY 2019-20 twice (95/2020, 04/2021); the entry is the
    last of each, which is the date the law ended with.
  * Notification 26/2024-Central Tax of 18-11-2024 and Maharashtra's own 26/2024-State Tax move the GSTR-3B for October 2024 to
    21-11-2024 for a registration whose principal place of business is in Maharashtra and that files monthly (POST-A-882). The central
    one names Jharkhand too; Jharkhand's own half is not held, so no entry reaches it.

  * EPFO's circular of 13-10-2026 moves September 2026's ECR and its payment from 15-10-2026 to 31-10-2026, "confined exclusively" to that
    wage month (POST-A-906), because the wage ceiling changed inside it.

THE READERS THAT KEEP THE RULE'S DATE, READ AGAINST CIRCULAR 07/2026's WORDS. The circular extends "the due date for
furnishing Return of Income" and, "consequently", the audit report's specified date. It names nothing else. The GST record-keeping
period is a GST date and is not touched by an income-tax circular. Form 10-IEA (s.115BAC(6), Rule 21AGA) and the capital-gains
deposit (s.54(2) and its siblings) are each tied to "the due date ... under sub-section (1) of section 139"; whether a circular
under s.119 that extends the RETURN's date also moves those is a reading the circular does not settle, so the product does not
choose: both keep the rule's date, the earlier and stricter one, and say beside it that the return's date was extended and that
the circular does not say whether this date moves with it (`return_date_extended_note`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional
from domain.day_text import day_text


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
    #: The due date the notification extends FROM, where its text names one (or a date the statute defines by reference to it):
    #: the extension then reaches only an obligation whose rule date is this date. None: every obligation it covers (POST-A-718).
    extends_from: Optional[date] = None


_CIRCULAR_07_2026 = "Circular No. 07/2026, F. No. 225/128/2026/ITA-II, dated 28-09-2026, Central Board of Direct Taxes"
_CIRCULAR_07_2026_SOURCE = "docs/compliance/sources/income-tax/cbdt-circular-07-2026.txt"

#: Notification 06/2020-Central Tax's two rows of States, by the first two digits of a GSTIN (each old code beside the one that replaced it).
_GSTR9_2018_BY_5_FEBRUARY = ("01", "03", "04", "05", "06", "07", "08", "09", "24", "33", "38")
_GSTR9_2018_BY_7_FEBRUARY = ("02", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23", "25", "26", "27", "28",
                             "29", "30", "31", "32", "34", "35", "36", "37", "97")
_06_2020 = "Notification No. 06/2020-Central Tax, dated 03-02-2020, CBIC"
_06_2020_SOURCE = "docs/compliance/sources/gst-notifications/06-2020-central-tax.txt"

#: The extensions in force, oldest first. Shrinks only by withdrawal, which is a commit that says why.
EXTENSIONS: tuple[Extension, ...] = (
    # GSTR-9 of FY 2017-18, by State, from the 31-01-2020 the Explanation to s.44 then gave. s.47(2)'s fee is for failing to furnish "by the
    # due date", which is what the notification moves, so the late-fee clock moves with it; the annual return carries no interest. The same
    # holds of the two entries after these.
    Extension(obligation_type="GSTR9", covers_from=date(2017, 4, 1), covers_to=date(2017, 4, 1), extended_due_date=date(2020, 2, 5),
              notification=_06_2020, notification_date=date(2020, 2, 3), source=_06_2020_SOURCE, read_on=date(2026, 12, 25),
              also_moves=frozenset({CLOCK_LATE_FEE}), state_codes=_GSTR9_2018_BY_5_FEBRUARY, extends_from=date(2020, 1, 31)),
    Extension(obligation_type="GSTR9", covers_from=date(2017, 4, 1), covers_to=date(2017, 4, 1), extended_due_date=date(2020, 2, 7),
              notification=_06_2020, notification_date=date(2020, 2, 3), source=_06_2020_SOURCE, read_on=date(2026, 12, 25),
              also_moves=frozenset({CLOCK_LATE_FEE}), state_codes=_GSTR9_2018_BY_7_FEBRUARY, extends_from=date(2020, 1, 31)),
    Extension(obligation_type="GSTR9", covers_from=date(2018, 4, 1), covers_to=date(2018, 4, 1), extended_due_date=date(2020, 12, 31),
              notification="Notification No. 80/2020-Central Tax, dated 28-10-2020, CBIC", notification_date=date(2020, 10, 28),
              source="docs/compliance/sources/gst-notifications/80-2020-central-tax.txt", read_on=date(2026, 12, 25),
              also_moves=frozenset({CLOCK_LATE_FEE}), extends_from=date(2020, 3, 31)),
    Extension(obligation_type="GSTR9", covers_from=date(2019, 4, 1), covers_to=date(2019, 4, 1), extended_due_date=date(2021, 3, 31),
              notification="Notification No. 04/2021-Central Tax, dated 28-02-2021, CBIC", notification_date=date(2021, 2, 28),
              source="docs/compliance/sources/gst-notifications/04-2021-central-tax.txt", read_on=date(2026, 12, 25),
              also_moves=frozenset({CLOCK_LATE_FEE}), extends_from=date(2020, 12, 31)),
    # GSTR-1 for April and May 2021: "the time limit ... shall be extended till the twenty-sixth day of the month succeeding". It is the
    # time limit of s.37(1) itself that moves, and s.47's fee is for failing to furnish "by the due date", so the late-fee clock moves
    # with it; GSTR-1 carries no interest. `extends_from` is the monthly 11th, so the April to June 2021 QUARTER, whose period starts on
    # the same day and whose tax period neither notification names, keeps its own date.
    Extension(obligation_type="GSTR1", covers_from=date(2021, 4, 1), covers_to=date(2021, 4, 1),
              extended_due_date=date(2021, 5, 26), notification="Notification No. 12/2021-Central Tax, dated 01-05-2021, CBIC",
              notification_date=date(2021, 5, 1), source="docs/compliance/sources/gst-notifications/12-2021-central-tax.txt",
              read_on=date(2026, 12, 22), also_moves=frozenset({CLOCK_LATE_FEE}), extends_from=date(2021, 5, 11)),
    Extension(obligation_type="GSTR1", covers_from=date(2021, 5, 1), covers_to=date(2021, 5, 1),
              extended_due_date=date(2021, 6, 26), notification="Notification No. 17/2021-Central Tax, dated 01-06-2021, CBIC",
              notification_date=date(2021, 6, 1), source="docs/compliance/sources/gst-notifications/17-2021-central-tax.txt",
              read_on=date(2026, 12, 22), also_moves=frozenset({CLOCK_LATE_FEE}), extends_from=date(2021, 6, 11)),
    # GSTR-3B for October 2024, Maharashtra: "extends the due date for furnishing the return in FORM GSTR-3B", under s.39(6). s.47's fee
    # runs from that due date, and s.50(1)'s interest from the day the tax was payable, which s.39(7) makes the last day the return may be
    # furnished, so both clocks move with it. `extends_from` is the monthly 20th: the notification reaches a filer under rule
    # 61(1)(i), so a quarterly filer's October to December return, whose period starts the same day, keeps its own date.
    Extension(obligation_type="GSTR3B", covers_from=date(2024, 10, 1), covers_to=date(2024, 10, 1),
              extended_due_date=date(2024, 11, 21), notification="Notification No. 26/2024-Central Tax, dated 18-11-2024, CBIC",
              notification_date=date(2024, 11, 18), source="docs/compliance/sources/gst-notifications/26-2024-central-tax.txt",
              read_on=date(2026, 12, 25), also_moves=frozenset({CLOCK_LATE_FEE, CLOCK_INTEREST}), state_codes=("27",),
              extends_from=date(2024, 11, 20)),
    # AY 2026-27 (FY 2025-26, whose obligations start on 01-04-2025): the Sl. No. 2 return, 31-10-2026 -> 21-11-2026.
    Extension(obligation_type="ITR", covers_from=date(2025, 4, 1), covers_to=date(2025, 4, 1),
              extended_due_date=date(2026, 11, 21), notification=_CIRCULAR_07_2026, notification_date=date(2026, 9, 28),
              source=_CIRCULAR_07_2026_SOURCE, read_on=date(2026, 12, 15), also_moves=frozenset(),
              extends_from=date(2026, 10, 31)),
    # ...and "consequently" the s.44AB specified date, one month before it: 30-09-2026 -> 21-10-2026.
    Extension(obligation_type="TAX_AUDIT", covers_from=date(2025, 4, 1), covers_to=date(2025, 4, 1),
              extended_due_date=date(2026, 10, 21), notification=_CIRCULAR_07_2026, notification_date=date(2026, 9, 28),
              source=_CIRCULAR_07_2026_SOURCE, read_on=date(2026, 12, 15), also_moves=frozenset(),
              extends_from=date(2026, 9, 30)),
    # September 2026's provident fund return and payment. The circular says the return may be filed and the contributions remitted "on or
    # before 31.10.2026" and nothing of interest or damages, so no charged clock moves with it; nothing here charges either on a deposit.
    Extension(obligation_type="EPF_DEPOSIT", covers_from=date(2026, 9, 1), covers_to=date(2026, 9, 1),
              extended_due_date=date(2026, 10, 31),
              notification="No. Compliance/AnnAcPlan/2022-23/RationalizationofECR-Part(1)/e-704368/624, dated 13-10-2026, EPFO",
              notification_date=date(2026, 10, 13),
              source="docs/compliance/sources/labour-codes/epfo-circular-2026-10-13-september-2026-due-date.txt",
              read_on=date(2026, 12, 26), also_moves=frozenset(), extends_from=date(2026, 10, 15)),
)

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
    known), whose rule date is the date it extends from where it names one (`extends_from`, migration 838), and only where it is
    LATER than the rule's date; of those, the latest wins.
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
        if e.extends_from is not None and e.extends_from != rule_date:
            continue
        if e.extended_due_date > best:
            best = e.extended_due_date
    return best



def extended_by(obligation_type: str, period_start: date, moved: date,
                extensions: Optional[tuple[Extension, ...]] = None) -> str:
    """The number of the notification that moved an obligation to `moved` ("Circular No. 07/2026"), for a sentence that says a date
    shown is an extended one. Asked only after `in_force` returned a date later than the rule's, so an entry always matches."""
    covering = next(e for e in (EXTENSIONS if extensions is None else extensions)
                    if e.obligation_type == obligation_type and e.extended_due_date == moved
                    and e.covers_from <= period_start <= e.covers_to)
    return covering.notification.split(",")[0].strip()


def return_date_extended_note(financial_year_end: int, rule_date: date, what: str,
                              extensions: Optional[tuple[Extension, ...]] = None) -> Optional[str]:
    """The sentence a reader that is tied to the s.139(1) date but keeps the rule's date shows beside it, or None (POST-A-718).

    Form 10-IEA and the capital-gains deposit are each due by "the due date ... under sub-section (1) of section 139". Where a
    recorded extension moved the RETURN's date for this year and this rule date, whether this date moves with it is a reading the
    notification does not settle, so the reader keeps the rule's date (the earlier, stricter one) and says so in these words
    rather than choosing silently. `what` names the date, in a person's words ("the date for Form 10-IEA")."""
    moved = in_force("ITR", date(financial_year_end - 1, 4, 1), rule_date, extensions=extensions)
    if moved == rule_date:
        return None
    number = extended_by("ITR", date(financial_year_end - 1, 4, 1), moved, extensions)
    return (f"CBDT {number} extended this year's return date from {day_text(rule_date)} to "
            f"{day_text(moved)}. It does not say whether {what} moves with it, so {day_text(rule_date)} "
            f"is used here; decide whether the extension reaches it before relying on the later date.")
