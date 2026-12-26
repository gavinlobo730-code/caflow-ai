"""
Which challan a deduction was actually deposited under.

WHY THIS EXISTS (TDS-06)

    Form 26Q's deductee annexure is physically NESTED under its challan. In the
    NSDL RPU a statement has a challan sheet and an Annexure I, and every
    deductee row carries the serial of the challan row it sits below; the FVU
    cross-checks the two, and Rule 31A(1) reports the deduction and its deposit
    as one record. So each deduction has to name the challan that paid it.

    services/tds_return_service.py named it like this:

        matching_challan = next(
            (c for c in challans if parent_of(c["section"]) == parent_of(section)),
            None)

    — the FIRST challan for the section, in an `.order("id")` order arbitrary
    with respect to time. Rule 30(2) gives a quarter THREE monthly deposits, all
    under the same section, so every June deductee was stamped with April's BSR
    code and serial. That is either a rejected statement or, worse, an accepted
    one whose deductees all show 'U' (unmatched) in their 26AS and who then
    chase the client about it. The salary mirror was blunter still —
    `challans[0]`.

    The deposited COLUMN was wrong in a second way. It apportioned the section's
    whole quarterly deposit across the section's deductions by largest-remainder
    weight, so a deduction fully deposited on 7 May was shown as partly
    deposited whenever the QUARTER as a whole was short. A proportion is not an
    answer to "has this vendor's tax been paid".

FIFO, AND WHY THAT IS THE RIGHT SHAPE RATHER THAN A MONTH

    A first draft of this module gave every challan a deduction MONTH — Rule
    30(2) makes one, and a challan does deposit "tax deducted during the month
    of ___". It was wrong about the artefact. The RPU's challan row has no
    deduction-month field at all: the mapping is deductee-row → challan-row, and
    one challan may legitimately carry a catch-up covering more than one month.
    Forcing a month on it made a single challan paying two months' deductions
    read as leaving the earlier month unpaid, which is a wrong return.

    So the fill is FIFO, and it needs no new column: earliest deduction first,
    earliest challan first, each deduction taking what the challan has left. In
    the ordinary case — three monthly deposits, each matching its month's
    deductions — chronological order aligns them exactly, with no month
    recorded anywhere. In the short case the shortfall lands on the LAST
    deductions of the quarter instead of being smeared across all of them,
    which is both the §201 arrears convention and the answer a CA is actually
    asking for.

    Grouped by PARENT section: a challan records what somebody typed, and a CA
    types "194J" whichever limb the bill was under. Same rule CLAUDE.md states
    for the 2025-Act fork ("challan matching accepts BOTH labels in every
    period"), applied to a clause key. Matching on the exact string would leave
    every §194J(A) deduction with a blank CIN, invisible until FVU validation.

WHY NOT A challan_id ON EVERY DEDUCTION

    Migration 037's own comment says "Add challan_id FK to existing
    tds_deductions table" and the ALTER beneath it adds three other columns.
    It is worth adding when a CA needs to OVERRIDE this mapping — a genuine
    split by choice rather than by amount. Until a screen exists to record that
    choice it would be a column nothing writes, and a column nothing writes is
    one the next reader has to reverse-engineer the meaning of.

Integer paise throughout.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from domain.tds.provisions import both
from domain.tds.section_rates import parent_of

#: Deductions exist under a section beyond what the quarter's challans deposit —
#: which is to say the tax has not been paid, or the challan has not been
#: recorded here. §201(1A)(ii) charges 1.5% for every month or part month from
#: the date of DEDUCTION, not from the due date.
GAP_DEDUCTIONS_NOT_DEPOSITED = "deductions_not_deposited"
#: A challan deposits more under a section than the books deducted under it.
#: Either a deduction is missing from the books, or the challan carries interest
#: or penalty booked as tax, or it belongs to another section or period.
GAP_CHALLAN_EXCEEDS_DEDUCTIONS = "challan_exceeds_deductions"
#: The challans carry less than a rupee each more than the deductions they
#: cover. A challan is whole rupees and must be at least the exact paise sum of
#: its deductions (the statement format, POST-A-726 (6)), so this is the
#: rounding the format requires and not tax missing from the books.
GAP_CHALLAN_ROUNDED_UP = "challan_rounded_up"

GAP_MESSAGES: dict[str, str] = {
    GAP_DEDUCTIONS_NOT_DEPOSITED:
        "More tax was deducted under this section this quarter than the "
        "recorded challans deposit. Either the deposit has not been made — "
        f"{both('late_deposit')} charges 1.5% for every month or part month from the date "
        "of deduction — or the challan has not been recorded here. The "
        "deductees left without a challan are the last of the quarter.",
    GAP_CHALLAN_EXCEEDS_DEDUCTIONS:
        "The challans recorded under this section deposit more than the books "
        "deducted under it. Either a deduction is missing from the books, or "
        "interest or penalty has been booked as tax on the challan, or the "
        "challan belongs to another section or period.",
    GAP_CHALLAN_ROUNDED_UP:
        "The challans recorded under this section carry less than a rupee each "
        "more than the deductions they cover. A challan is paid in whole rupees "
        "and must be at least the exact sum of its deductions (the Department's "
        "statement format), so this is that rounding, and nothing is missing.",
}


@dataclass(frozen=True)
class Assignment:
    """One deduction's challan, and how much of it that challan actually paid.

    `challan` is the FIRST challan the deduction drew on. A deduction that
    straddles two challans is reported under the first, which is what the RPU
    allows — the alternative is splitting one bill into two deductee rows, and
    26Q's annexure asks for the amount paid or credited on a date, not for a
    payment instalment.
    """
    challan: Optional[dict] = None
    deposited_paise: int = 0
    #: EVERY challan the deduction drew on and how much it took from each, in the order it drew, as (challan, paise). The
    #: statement names one challan per deductee row and reads `challan`; a reader that needs WHEN each part was paid (the
    #: deposit worksheet's interest) reads this. Empty when nothing was drawn.
    parts: tuple = ()


@dataclass
class Mapping:
    by_deduction_id: dict[str, Assignment] = field(default_factory=dict)
    gaps: list[dict] = field(default_factory=list)

    def for_deduction(self, deduction_id) -> Assignment:
        return self.by_deduction_id.get(str(deduction_id), Assignment())


def as_date(value) -> Optional[date]:
    """A date out of whatever a row carries (a date, an ISO date or timestamp text), or None when there is none."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def dated_parts(assignment: Assignment, deducted_on: date) -> tuple[list[tuple[int, date]], bool]:
    """([(paise, date paid)] for the parts of one deduction that count as paid over, whether a challan was refused as dated
    before the deduction).

    A part whose challan carries no date is not counted: there is nothing to say WHEN the tax went. A part whose challan is
    dated before the deduction is not counted either: the match is by order and not by date, and tax cannot have been paid
    over before it was deducted, so counting it would show a deduction as deposited on a day it did not exist. It is
    reported as refused so the reader can say so. The deposit worksheet's interest and the purchase-return note both ask
    this, so the rule is written once."""
    parts: list[tuple[int, date]] = []
    refused = False
    for challan, paise in assignment.parts:
        paid_on = as_date((challan or {}).get("payment_date"))
        if paid_on is None:
            continue
        if paid_on < deducted_on:
            refused = True
            continue
        parts.append((paise, paid_on))
    return parts, refused


def source_id_of(d: dict) -> str:
    """The id of the document a deduction came from: the bill or the advance payment, which is what the quarterly statement's
    events carry as their own `id`, or, for a register row, `source_id` (`deposit_due.mapping_from_register` sets it to the row's
    `purchase_bill_id` or `purchase_payment_id`, and to the row's own id for a hand-entered one). A deduction is therefore named
    by the same string on both sides, which is what lets them put two deductions of one day in one order."""
    return str(d.get("source_id") or d.get("id") or "")


def _deduction_key(d: dict) -> tuple:
    """FIFO's order: by the day of the deduction, and WITHIN a day by the source document's id.

    The tie-break used to be the document NUMBER, and the two readers of this module did not agree on what that was: the
    quarterly statement sorted by the bill number (or the payment number) and then the id, while the register's readers (the
    deposit worksheet, Form 3CD clause 34 and the TDS screen) sorted by the register row's own id, which is a different
    string for the same deduction. With two deductions on one day and a challan that covered one, the row the screen called
    Not deposited could be a different deductee from the one the statement left without a challan (POST-A-277). The number
    was no better a key than the id in any case (two vendors can send a bill numbered 1), and FIFO needs only an order that
    is the same everywhere, not a meaningful one."""
    return (str(d.get("on_date") or ""), source_id_of(d))


def _challan_key(c: dict) -> tuple:
    return (str(c.get("payment_date") or ""), str(c.get("challan_no") or ""),
            str(c.get("id") or ""))


def assign(deductions: list[dict], challans: list[dict], *,
           fy: Optional[str] = None) -> Mapping:
    """Match each deduction to the challan that deposited it.

    `deductions` are `{id, section, on_date, tds_paise}`, with `source_id` where the row is not itself the document (a register
    row names its bill or payment) — a purchase bill, an advance payment or a payslip, whichever the return is built from.
    Two of one day are ordered by `source_id_of`, so every caller puts them in the same order.
    `challans` are `tds_challans` rows; a challan's capacity is its `tds_paise`
    and NOT its `total_paise`, because interest and penalty are the deductor's
    own liability and never appear against a deductee.
    """
    out = Mapping()

    ded_groups: dict[str, list[dict]] = {}
    for d in deductions:
        ded_groups.setdefault(parent_of(d.get("section") or "", fy), []).append(d)

    chl_groups: dict[str, list[dict]] = {}
    for c in challans:
        chl_groups.setdefault(parent_of(c.get("section") or "", fy), []).append(c)

    for section in sorted(set(ded_groups) | set(chl_groups)):
        group = sorted(ded_groups.get(section, []), key=_deduction_key)
        pool = sorted(chl_groups.get(section, []), key=_challan_key)
        remaining = [max(0, int(c.get("tds_paise") or 0)) for c in pool]
        idx = 0
        undeposited = 0
        for d in group:
            need = max(0, int(d.get("tds_paise") or 0))
            covered = 0
            first_challan = None
            drawn: list = []
            while need > 0 and idx < len(pool):
                if remaining[idx] <= 0:
                    idx += 1
                    continue
                take = min(need, remaining[idx])
                if first_challan is None:
                    first_challan = pool[idx]
                drawn.append((pool[idx], take))
                remaining[idx] -= take
                covered += take
                need -= take
            undeposited += need
            out.by_deduction_id[str(d.get("id"))] = Assignment(
                challan=first_challan, deposited_paise=covered, parts=tuple(drawn))
        if undeposited > 0:
            out.gaps.append({
                "code": GAP_DEDUCTIONS_NOT_DEPOSITED,
                "message": GAP_MESSAGES[GAP_DEDUCTIONS_NOT_DEPOSITED],
                "section": section,
                "shortfall_paise": undeposited,
            })
        surplus = sum(remaining)
        # A challan is whole rupees and must be at least the exact paise sum of
        # the deductions it covers (the statement format, POST-A-726 (6)), so a
        # challan rounded up leaves less than a rupee over. That is reported
        # under its own code, so every paisa is still accounted for and nothing
        # reads it as tax the books are missing.
        if surplus > 0:
            code = (GAP_CHALLAN_ROUNDED_UP if surplus < 100 * len(pool)
                    else GAP_CHALLAN_EXCEEDS_DEDUCTIONS)
            out.gaps.append({
                "code": code,
                "message": GAP_MESSAGES[code],
                "section": section,
                "surplus_paise": surplus,
                "challan_nos": [c.get("challan_no") for c in pool],
            })

    return out
