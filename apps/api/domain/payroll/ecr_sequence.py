"""
Which EPFO returns a wage month still needs, and what is blocking them.

WHY THIS EXISTS

`ecr.py` builds one month's file and knows nothing about any other month. Under
the ECR as revamped on 26 September 2025 (launch circular; FAQ circular of
8 October 2025), that is no longer enough to hand a CA a file they can actually
upload:

  * RETURN AND PAYMENT ARE SEPARATE AND ORDERED. The employer submits and
    APPROVES the return first, and only then generates the challan. So a month
    has two states at the portal, and a return that has been submitted but not
    approved has not cleared that month.
  * SEQUENTIAL MONTH-WISE FILING IS ENFORCED BY BLOCKING (EPFO's FAQs of
    08-10-2025, question 25: a later month cannot be filed "unless the ECR for
    the previous month(s) ... has already been filed and processed"). Pending
    pre-September-2025 months go through the revamped system too (question 3).
  * THE FOUR-MONTH RELAXATION WAS ABOUT MEMBERS, NOT MONTHS (question 24, and
    the launch circular of 26-09-2025, para 7): for four months a Regular
    return could cover a subset of the active members, the rest added by
    Supplementary returns; after that "the Regular Return for a specific month
    will only be allowed, if returns for all active members of the month four
    months prior have already been filed". Neither text gives the day the four
    months ended.
  * THERE ARE THREE RETURN TYPES, and which one a month needs is a fact about
    what has already been filed for it, not a preference (questions 5 and 13):
        Regular        the standard monthly submission of all active members;
        Supplementary  employees who were missed in the Regular return;
        Revised        wages or contributions already submitted, corrected.

Without any of this the product hands a CA a perfectly-formed file for a month
the portal will refuse, and calls it done.

WHAT THIS MODULE DECIDES, AND WHAT IT REFUSES TO

It DERIVES the return type rather than asking. The CA already told us what
happened by recording what they filed; making them then pick "Regular" from a
dropdown invites the one answer that is always wrong — re-filing a Regular for a
month whose Regular is approved, which is what a late joiner looks like if you
are not paying attention.

It NEVER PICKS ONE where two apply. A month whose approved Regular is missing a
new joiner AND has a wrong wage for an existing member needs a Supplementary and
a Revised. `required_returns` is a tuple for exactly that case. Listing both is
the honest answer; picking the first would silently drop the other.

It STATES THE ORDER RULES THE LAUNCH CIRCULAR GIVES, AND NO OTHER (POST-A-730,
read 15-12-2026 from the circular of 26-09-2025, its paragraphs 4 and 5, and the
FAQs of 08-10-2025). Neither ranks a Supplementary against a Revised for the
same month, so either may go first and the tuple is a list of what is needed,
not a sequence. What they do say is encoded in the reason the CA reads:
  * a Revised return is accepted only when "no other return can be in process"
    for the month (5(iii)), so a return recorded as submitted and not yet
    approved holds it back, and a Revised filed after a Supplementary waits
    for that Supplementary's approval;
  * a member a Supplementary adds is on no approved return until it is
    approved, so their line cannot be revised before then (it is the
    Supplementary, not a Revised, that this module recommends for them);
  * a DOWNWARD revision is permissible "only before the employer initiates the
    payment process" for the month (5(i)). This system records no payment
    state, so a lowered figure is named and the condition is said, never
    judged;
  * 5(iii) also says no payment process may have been initialised for a
    Revised return, while 5(ii) says an upward revision "has no such
    restriction". The circular does not settle whether the first reaches an
    upward revision, so the CA is told both sentences rather than one chosen.

It DOES NOT DERIVE A RETURN TYPE FROM A MEMBER WHO HAS GONE. A UAN on the
approved Regular that is absent from the current run is reported as
`withdrawn_members` and drives nothing. The ECR format has no way to say "remove
this member" — a member wrongly included is corrected by revising their line,
which shows up as a figure change while they are still in the run. A member who
has simply vanished from the run is a question about the run, and guessing
"Revised" would file a return that says nothing about them.

s.7Q AND s.14B ARE NOT COMPUTED HERE OR ANYWHERE

EPFO computes interest under s.7Q and damages under s.14B itself, and shows them
in the Due Deposit Balance Summary at challan generation. This module carries
the sentence that says so and no arithmetic that would rival it — see
INTEREST_AND_DAMAGES_NOTE, and
tests/test_the_ecr_knows_which_months_are_outstanding.py, which fails if any
payroll module grows a computation for either.

THE LIMIT OF "OUTSTANDING", STATED HONESTLY

Outstanding months are drawn from the months this system holds a FINALISED
payroll run for, and from the months the CA DECLARES (POST-B-165): run on paper
or with another provider, or a month with no employees. A declared month is
shown as declared and never as filed here. A month nobody ran here or declared
is still invisible and will still block them at the portal; where one lies
between two months that are known it is NAMED (`unknown_between`), and
`months_known_from` says where the window starts, so an empty list is not read
as "nothing owing".

A MONTH WITH NO EMPLOYEES HAS NO RETURN (EPFO's FAQs, question 21): its
administrative charge goes through "Direct Challan Entry". Until that is paid it
is listed as outstanding; neither circular says whether it holds a later month
back, and naming an earlier unpaid month is never wrong.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

import re
from dataclasses import dataclass

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

#: The launch of the revamped ECR, by wage month. Months before this were filed
#: under the old workflow; pending ones now go through the new system anyway
#: (FAQ 3, circular 08-10-2025), so this is recorded for the note it prints and
#: is deliberately NOT used to exempt an earlier month from blocking.
REVAMP_FROM_WAGE_MONTH = "2025-09"

REGULAR = "regular"
SUPPLEMENTARY = "supplementary"
REVISED = "revised"

#: Recorded on a filing. `submitted` is not `approved`, and only `approved`
#: clears a month: the portal blocks a later month unless the earlier one is
#: filed AND validated.
SUBMITTED = "submitted"
APPROVED = "approved"
#: A declared month whose return is not filed, or whose charge is not paid, yet.
PENDING = "pending"

#: The two kinds of month a CA declares, with what each is called and what "done" means for it.
RUN_ELSEWHERE = "run_elsewhere"
NO_EMPLOYEES = "no_employees"
DECLARED_KINDS: dict[str, dict] = {
    RUN_ELSEWHERE: {"label": "Run on paper or with another provider", "done": "Return filed and approved",
                    "pending": "Return not filed yet", "takes_return_file_id": True},
    NO_EMPLOYEES: {"label": "No employees that month", "done": "Administrative charge paid (Direct Challan Entry)",
                   "pending": "Administrative charge not paid yet", "takes_return_file_id": False},
}

INTEREST_AND_DAMAGES_NOTE = (
    "Interest under s.7Q and damages under s.14B on a late remittance are "
    "computed by EPFO and shown in the Due Deposit Balance Summary when the "
    f"challan is generated. {PRODUCT_NAME} does not compute either: a second "
    "implementation of a statutory interest calculation would hand you two "
    "numbers with no way to tell which one the portal will accept. s.7Q is "
    "payable with the principal; s.14B may be paid forthwith or later."
)


#: Said whenever a Revised return is needed. The launch circular of 26-09-2025
#: gives both sentences and does not reconcile them (see the module docstring),
#: so the CA reads both rather than one this module picked.
REVISED_PAYMENT_NOTE = (
    " EPFO's launch circular says a Revised return needs that no payment "
    "process has been begun for the month (paragraph 5(iii)), and also that an "
    "upward revision has no such restriction (5(ii)); it does not say which "
    "governs an upward revision after payment has begun, so check at the "
    "portal before relying on either."
)


def is_month(value: object) -> bool:
    return isinstance(value, str) and bool(MONTH_RE.match(value))


def _months(values) -> list[str]:
    """Sort and de-duplicate month labels, dropping anything that is not one.

    YYYY-MM sorts correctly as text, which is the whole reason the column is
    that shape. Anything else is dropped rather than raising: this reads rows
    off a table that predates the format being validated, and one malformed
    month must not make the whole sequence unreadable.
    """
    return sorted({v for v in (values or []) if is_month(v)})


@dataclass(frozen=True)
class FiledMember:
    """One member's figures as they were on a return already filed.

    Frozen at the point of recording, for the same reason the GST services
    freeze a return's payload: "has this member's wage changed since we filed?"
    compares against what was FILED, and a live recomputation from the payslip
    would compare the books against themselves and always agree.

    Three figures, not eleven. These are the ones a Revised return exists to
    correct — "wages or contribution details". Name, NCP days and the refund of
    advances are not carried: a changed name is not a revision, and storing the
    whole line would put a copy of the return in a second place.

    WHAT `epf_contribution` MEANS (POST-A-517). It is column 7 of the file, EPFO's "Employee PF Contribution": the employee's
    share alone. Until 19-11-2026 the file's column 7 carried the employee's share PLUS the employer's EPF half, so a row frozen
    before that date holds the larger figure for the same member. No such row is a real filing (the product has never filed), and
    the comparison errs the safe way: a stored figure that differs from today's reads as "this member's contribution changed",
    which recommends a Revised return, never silence. The employer's PF share is not stored; it is column 7 less the pension
    share, which is how the file derives it.
    """
    uan: str
    epf_wages: int
    epf_contribution: int
    eps_contribution: int

    def as_dict(self) -> dict:
        return {"uan": self.uan, "epf_wages": self.epf_wages,
                "epf_contribution": self.epf_contribution,
                "eps_contribution": self.eps_contribution}

    @property
    def figures(self) -> tuple[int, int, int]:
        return (self.epf_wages, self.epf_contribution, self.eps_contribution)


@dataclass(frozen=True)
class RecordedFiling:
    """An EPFO return the CA has told us they filed."""
    wage_month: str
    return_type: str
    status: str
    members: tuple[FiledMember, ...] = ()
    #: The kind of declared month (`DECLARED_KINDS`), or None for a return prepared here.
    declared: str | None = None

    @property
    def is_approved(self) -> bool:
        return self.status == APPROVED

    @property
    def uans(self) -> frozenset[str]:
        return frozenset(m.uan for m in self.members)


@dataclass(frozen=True)
class ReturnDecision:
    """What this month still needs, and the evidence for saying so."""
    wage_month: str
    required_returns: tuple[str, ...]
    reason: str
    new_members: tuple[str, ...] = ()
    changed_members: tuple[str, ...] = ()
    withdrawn_members: tuple[str, ...] = ()
    #: Of `changed_members`, those with at least one figure LOWER than filed: a
    #: downward revision, permitted only before payment for the month is begun.
    lowered_members: tuple[str, ...] = ()
    #: Return types recorded for this month as submitted and not yet approved.
    in_process: tuple[str, ...] = ()
    #: Members a return still in process already carries (a joiner on a submitted
    #: Supplementary, a correction on a submitted Revised): not listed for another
    #: return, because EPFO takes no member twice and no Revised while one is in
    #: process.
    awaiting_members: tuple[str, ...] = ()

    @property
    def nothing_to_file(self) -> bool:
        """No return is listed. A return still in process does not change it: the hand-off keeps showing the month's approved
        Regular as its record while a later return is in flight (POST-A-518), and the reason says what is in process."""
        return not self.required_returns


@dataclass(frozen=True)
class Sequence:
    """Where one wage month sits in the client's EPFO filing order."""
    wage_month: str
    outstanding: tuple[str, ...]
    blocking: tuple[str, ...]
    months_known_from: str | None
    #: Months between two known ones that were neither run here nor declared.
    unknown_between: tuple[str, ...] = ()

    @property
    def is_blocked(self) -> bool:
        return bool(self.blocking)

    @property
    def note(self) -> str:
        if not self.blocking:
            return (
                "No earlier month is outstanding among the months run or declared here"
                + (f", starting {self.months_known_from}. " if self.months_known_from else ". ")
                + _unknown_sentence(self.unknown_between)
            )
        listed = ", ".join(self.blocking)
        return (
            f"EPFO enforces month-wise sequence: {self.wage_month} cannot be "
            f"filed while {listed} "
            f"{'is' if len(self.blocking) == 1 else 'are'} outstanding. File "
            f"{self.blocking[0]} first. " + _unknown_sentence(self.unknown_between)
        )


def _unknown_sentence(unknown_between) -> str:
    """What is not known: the months between two known ones by name, and the rest in words."""
    named = tuple(unknown_between or ())
    if named:
        return (f"Nothing is recorded for {', '.join(named)}: not run here and not declared. If {'it was' if len(named) == 1 else 'they were'} run "
                "elsewhere, or had no employees, declare that, because an unfiled month still blocks the upload.")
    return (f"A month run outside {PRODUCT_NAME} is counted only once it is declared, and will still block the upload until then.")


def outstanding_note(outstanding, months_known_from: str | None,
                      latest_unreleased_month: str | None = None, unknown_between=()) -> str:
    """The client-level sentence: what EPFO is still waiting for, in order.

    A sentence rather than a count, and it lives here rather than in the screen
    that renders it, because "what is outstanding, and what did we not look at"
    is a statement about EPFO's rules — the same reason no computation lives in
    the frontend. The screen prints this; it does not compose it.

    `latest_unreleased_month` is asked ONLY where `months_known_from` is None —
    apex-payroll-yearend-11. Both `finalised_months` returning nothing and a
    client with only a DRAFT run look identical from `months_known_from`
    alone, and "no month has been run here yet" is false of the second: a run
    genuinely exists and is sitting right there on the Month selector, only
    not yet finalised. It changes nothing about EPFO's sequence — a draft
    still counts for nothing until it is released — only the sentence read
    when there is, for this one reason, nothing outstanding to report.
    """
    months = tuple(outstanding or ())
    if not months:
        if months_known_from is None and latest_unreleased_month:
            return (
                f"No released wage month yet — {latest_unreleased_month} is "
                "still a draft; EPFO ordering applies once a month is "
                "finalised. " + _unknown_sentence(unknown_between)
            )
        return (
            "No wage month is outstanding"
            + (f" among those run or declared here since {months_known_from}. "
               if months_known_from else " — no month has been run here yet. ")
            + _unknown_sentence(unknown_between)
        )
    return (
        f"EPFO is waiting for {len(months)} wage month"
        f"{'' if len(months) == 1 else 's'}, and blocks them out of order: "
        + ", ".join(months)
        + f". File {months[0]} first. " + _unknown_sentence(unknown_between)
    )


def approved_regular_months(filings) -> set[str]:
    """Months whose Regular return is recorded as approved.

    A Supplementary or a Revised does not clear a month — neither of them is
    the month's return, both presuppose it — and a submitted-but-unapproved
    Regular does not either.
    """
    return {f.wage_month for f in (filings or [])
            if f.return_type == REGULAR and f.is_approved and is_month(f.wage_month)}


def known_months(*, finalised_months, filings) -> list[str]:
    """The months this system knows of: run and finalised here, or declared by the CA. Oldest first."""
    return _months([*(finalised_months or []), *(f.wage_month for f in (filings or []) if f.declared)])


def unknown_between(*, finalised_months, filings) -> tuple[str, ...]:
    """Months between the first and the last known one that are neither."""
    known = known_months(finalised_months=finalised_months, filings=filings)
    if len(known) < 2:
        return ()
    missing, (y, m) = [], (int(known[0][:4]), int(known[0][5:7]))
    held = set(known)
    while (label := f"{y:04d}-{m:02d}") < known[-1]:
        if label not in held:
            missing.append(label)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return tuple(missing)


def outstanding_months(*, finalised_months, filings) -> tuple[str, ...]:
    """Known months with no approved Regular return, oldest first. A declared month that is done is recorded as approved."""
    cleared = approved_regular_months(filings)
    return tuple(m for m in known_months(finalised_months=finalised_months, filings=filings) if m not in cleared)


def describe(filing: dict) -> str:
    """One recorded row in words: a return filed from here, or a declared month, which is never called a return filed here."""
    month, kind = str(filing.get("wage_month") or ""), DECLARED_KINDS.get(str(filing.get("declared_kind") or ""))
    if kind is None:
        return f"{month} {filing.get('return_type')} ({filing.get('status')})"
    state = kind["pending"] if filing.get("status") == PENDING else kind["done"]
    return f"{month} declared: {kind['label'][0].lower() + kind['label'][1:]}, {state[0].lower() + state[1:]}"


def sequence_for(wage_month: str, *, finalised_months, filings) -> Sequence:
    """Where `wage_month` sits, and which earlier months block it.

    EVERY earlier outstanding month is reported. Filing is sequential (EPFO's
    FAQs, question 25), so a month waits for every earlier month, and naming
    every outstanding earlier month is never wrong, only sometimes longer than
    it needs to be. (The four-month condition of question 24 is a different
    rule, about a month's Regular return covering all the active members of the
    month four months before; it is not encoded here.)
    """
    known = known_months(finalised_months=finalised_months, filings=filings)
    outstanding = outstanding_months(finalised_months=finalised_months, filings=filings)
    return Sequence(
        wage_month=wage_month,
        outstanding=outstanding,
        blocking=tuple(m for m in outstanding if is_month(wage_month) and m < wage_month),
        months_known_from=known[0] if known else None,
        unknown_between=unknown_between(finalised_months=finalised_months, filings=filings),
    )


def _reason_after_regular(*, new, changed, withdrawn, lowered, awaiting,
                          in_process) -> str:
    """The sentence the CA reads once the month's Regular return is approved."""
    if not new and not changed:
        if awaiting:
            return ("This month's Regular return is approved. "
                    f"{len(awaiting)} member(s) are on a return recorded as "
                    "submitted and not yet approved, so nothing further is "
                    "listed for them until the portal approves it. If the "
                    "portal rejected it, file them again.")
        return ("This month's Regular return is approved and every member on "
                "it still matches the books. There is nothing further to file"
                + (f", but {len(withdrawn)} member(s) on the filed return are "
                   "no longer in this run — see withdrawn_members."
                   if withdrawn else "."))
    parts = []
    if new:
        parts.append(f"{len(new)} member(s) are not on any approved return "
                     f"for this month, which is a Supplementary return")
    if changed:
        parts.append(f"{len(changed)} member(s) have figures that differ "
                     f"from what was filed, which is a Revised return")
    reason = "This month's Regular return is approved. " + "; ".join(parts) + "."
    if new and changed:
        reason += (" Both are listed because a month can need both. EPFO's "
                   "circular ranks neither, so either can go first, but a "
                   "Revised return is accepted only when no other return "
                   "for the month is in process: if the Supplementary goes "
                   "first, the Revised waits until it is approved.")
    if changed:
        reason += REVISED_PAYMENT_NOTE
        if lowered:
            reason += (f" {len(lowered)} of the changed member(s) would "
                       "have a figure lowered, which is a downward "
                       "revision: EPFO allows it only before the payment "
                       "process for the month is begun, and this system "
                       "does not record whether it has been.")
        if in_process:
            reason += (" A " + " and a ".join(in_process) + " return for "
                       "this month is recorded as submitted and not yet "
                       "approved; EPFO takes no Revised return while "
                       "another is in process, so have it approved or "
                       "rejected at the portal first.")
    return reason


def _awaiting(wage_month: str, *, live, filings, new, changed) -> tuple[str, ...]:
    """Members a return still in process already carries. A joiner on a
    submitted Supplementary is awaiting its approval, not new; a correction on a
    submitted Revised whose figures are the books' is awaiting too."""
    pending: dict[str, FiledMember] = {}
    for f in (filings or []):
        if f.wage_month == wage_month and f.status == SUBMITTED:
            for m in f.members:
                pending[m.uan] = m
    return tuple(sorted(
        u for u in live if u in pending
        and (u in new or (u in changed and pending[u].figures == live[u].figures))))


def decide_returns(wage_month: str, *, members, filings) -> ReturnDecision:
    """Which EPFO returns this month still needs, given what was filed for it.

    `members` are this run's members as FiledMember — built from the ECR the
    run produces now, so the comparison is between the file about to be
    uploaded and the file already accepted.

    Only APPROVED filings count as having covered anything. A Regular that was
    submitted and not approved has not been accepted, and treating it as
    covering its members would recommend a Supplementary for a month whose
    Regular is still in flight.
    """
    live = {m.uan: m for m in (members or [])}
    declared = next((f for f in (filings or []) if f.wage_month == wage_month and f.declared), None)
    # A declared month carries no members, so it says nothing about who a return here has covered.
    filings = [f for f in (filings or []) if not f.declared]
    approved = [f for f in (filings or [])
                if f.wage_month == wage_month and f.is_approved]
    regular = next((f for f in approved if f.return_type == REGULAR), None)
    in_process = tuple(dict.fromkeys(
        f.return_type for f in (filings or [])
        if f.wage_month == wage_month and f.status == SUBMITTED))

    if regular is None:
        reason = ("No approved Regular return is recorded for this month, so "
                  "this file is the Regular return.")
        if REGULAR in in_process:
            reason = ("A Regular return for this month is recorded as "
                      "submitted and not yet approved. Approve it at the "
                      "portal and record the approval here. If the portal "
                      "rejected it, this file is still the Regular return.")
        if declared:
            reason += (" This month is also declared as "
                       + DECLARED_KINDS[str(declared.declared)]["label"].lower()
                       + ", which cannot be so if it was run here: withdraw the declaration before recording this return.")
        return ReturnDecision(
            wage_month=wage_month,
            required_returns=(REGULAR,),
            reason=reason,
            in_process=in_process,
        )

    # Everything any approved return for the month has already said, latest
    # figure winning. A Revised supersedes the Regular for the members it
    # carries; comparing against the Regular alone would re-flag a member whose
    # correction has already been filed.
    filed: dict[str, FiledMember] = {}
    for f in approved:
        for m in f.members:
            filed[m.uan] = m

    new = tuple(sorted(u for u in live if u not in filed))
    changed = tuple(sorted(u for u in live
                           if u in filed and live[u].figures != filed[u].figures))
    withdrawn = tuple(sorted(u for u in filed if u not in live))
    awaiting = _awaiting(wage_month, live=live, filings=filings, new=new, changed=changed)
    new = tuple(u for u in new if u not in awaiting)
    changed = tuple(u for u in changed if u not in awaiting)
    lowered = tuple(u for u in changed
                    if any(now < then for now, then in
                           zip(live[u].figures, filed[u].figures, strict=True)))

    required: list[str] = []
    if new:
        required.append(SUPPLEMENTARY)
    if changed:
        required.append(REVISED)
    reason = _reason_after_regular(new=new, changed=changed, withdrawn=withdrawn,
                                   lowered=lowered, awaiting=awaiting,
                                   in_process=in_process)

    return ReturnDecision(
        wage_month=wage_month, required_returns=tuple(required), reason=reason,
        new_members=new, changed_members=changed, withdrawn_members=withdrawn,
        lowered_members=lowered, in_process=in_process, awaiting_members=awaiting,
    )
