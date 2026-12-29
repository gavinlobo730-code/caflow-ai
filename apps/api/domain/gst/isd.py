"""How an Input Service Distributor shares out its credit: CGST Act section 20 and CGST Rule 39 (POST-B-102).

THE DUTY
    An office of a supplier that receives tax invoices for input services "for or on behalf of distinct persons referred to in section 25", reverse-charge ones included, "shall
    be required to be registered as Input Service Distributor ... and shall distribute the input tax credit in respect of such invoices" (s.20(1) as the Finance Act 2024 s.12
    substituted it, in force 1 April 2025 by Notification 16/2024-Central Tax; both stored under docs/compliance/sources).

THE RULE, as Rule 39(1) stands from 1 April 2025 (Notification 12/2024-Central Tax, stored):
    (a)            the credit available in a month is distributed in the same month, in FORM GSTR-6. "Available" is the month the distributor finds it prima facie eligible, not the
                   month its invoice appears (CBIC Circular 260/06/2026-GST of 26-10-2026, Sr. 3), so a bill nobody has answered for waits, and goes in a later month's return
    (b)            never more than is available
    (c)            a service one recipient used goes to that recipient alone
    (d), (e), (f)  a service several used is shared on turnover in the State in the relevant period: C1 = (t1 / T) x C
    (g), (h)       eligible apart from ineligible, and each tax apart
    (i)            integrated tax goes as integrated tax
    (j)            central and State tax go as themselves inside the distributor's State, and added together as integrated tax to any other
    (l), (n)       less credit: an ISD credit note, in the ratio the original invoice was shared in
    (m)            more credit, on a supplier's debit note: shared like an invoice, in the month the note is in the return
The relevant period is the Explanation's (i): the preceding financial year where the recipients have turnover in it; where "some or all" have none, "the last quarter for which
details of such turnover of all the recipients are available, previous to the month during which credit is to be distributed".

THE RECIPIENTS REVERSE, NOT THE DISTRIBUTOR. The whole credit goes to the recipients it belongs to, and it is they who give back what section 17(1), (2) or (4) takes (the same
circular, Sr. 4). So nothing here is reduced for a recipient's exempt supplies.

WHAT THE RULE LEAVES UNSAID, AND WHAT IS DONE
    * Paise. Each share is cut to the paisa and what is left goes to the largest remainders, so the shares add up to the credit: (b) forbids more, and (a) leaves nothing behind.
    * Compensation cess. The rule names four taxes; FORM GSTR-6 has a CESS column beside them, and GSTN's GSTR-6 FAQ 18 says cess received and cess distributed "will always be the
      same as it is not cross utilised". It goes as cess.
    * A unit in a Special Economic Zone. GSTN's GSTR-6 manual: its credit "will be distributed as IGST only irrespective of the SEZ State code".
    * Recipients none of whom had any turnover in the relevant period. The formula has nothing to divide by, and the person is told so rather than given equal shares.

Pure: `services/isd_service` reads the rows, and `gstr6` lays the month out as the form does.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Iterable, Mapping, Optional, Sequence, Union

from core.ist_clock import fy_quarters, ist_fy_label, preceding_fy
from domain.inventory.landed_cost import split_pro_rata

HEADS = ("igst", "cgst", "sgst", "cess")

#: What a line of the distributor's month is: three that bring credit in, then three that take some away.
BILL = "bill"
TRANSFER = "transfer"
PRICE_INCREASE = "price_increase"          # the supplier's debit note
PURCHASE_RETURN = "purchase_return"        # the supplier's credit note
TRANSFER_BACK = "transfer_back"            # a Rule 54(1A) credit note
CANCELLED_BILL = "cancelled_bill"
TAKES_AWAY = frozenset({PURCHASE_RETURN, TRANSFER_BACK, CANCELLED_BILL})

INVOICE = "invoice"
CREDIT_NOTE = "credit_note"


@dataclass(frozen=True)
class Credit:
    """Credit under each head, in paise."""
    igst: int = 0
    cgst: int = 0
    sgst: int = 0
    cess: int = 0

    @classmethod
    def of(cls, row: Mapping, prefix: str = "") -> "Credit":
        return cls(*(int(row.get(f"{prefix}{h}_paise") or 0) for h in HEADS))

    def plus(self, other: "Credit") -> "Credit":
        return Credit(*(getattr(self, h) + getattr(other, h) for h in HEADS))

    def less(self, other: "Credit") -> "Credit":
        return Credit(*(getattr(self, h) - getattr(other, h) for h in HEADS))

    @property
    def total(self) -> int:
        return self.igst + self.cgst + self.sgst + self.cess

    @property
    def nil(self) -> bool:
        return not (self.igst or self.cgst or self.sgst or self.cess)

    def columns(self, prefix: str = "") -> dict[str, int]:
        return {f"{prefix}{h}_paise": getattr(self, h) for h in HEADS}


NIL = Credit()


def credit_total(parts: Iterable[Credit]) -> Credit:
    out = NIL
    for p in parts:
        out = out.plus(p)
    return out


@dataclass(frozen=True)
class YearOfTurnover:
    """A recipient's turnover in its State for one financial year, and for each of its quarters. None is nobody having said, never nil."""
    year: Optional[int] = None
    quarters: tuple[Optional[int], ...] = (None, None, None, None)


@dataclass(frozen=True)
class Recipient:
    """One "recipient of credit": a registration of the same PAN, or an establishment with none, which the form names by its State."""
    key: str                      # the GSTIN, or the two-digit State code
    name: str
    state_code: str
    in_sez: bool = False
    operating: bool = True        # "operational in the current year", which (d) and (e) ask
    years: Mapping[str, YearOfTurnover] = field(default_factory=dict)

    @property
    def registered(self) -> bool:
        return len(self.key) == 15


@dataclass(frozen=True)
class Basis:
    """The relevant period and each recipient's turnover in it."""
    of: str
    turnover: Mapping[str, int]
    because: str


def gstr2b_month(filed_on: date) -> str:
    """The month (MMYYYY) whose GSTR-2B shows a GSTR-6 filed on this day. Rule 60(7)(ii) takes what was furnished after the IFF's due date for one month up to the due date for the next, and
    that date is the 13th: a GSTR-6 of October filed by 13 November is in October's, and one filed on the 14th is in November's."""
    first = filed_on.replace(day=1)
    month = first if filed_on.day > 13 else (first - timedelta(days=1)).replace(day=1)
    return f"{month.month:02d}{month.year}"


def named_people(names: Sequence[str], most: int = 4) -> str:
    said = list(names[:most])
    if len(names) > most:
        return f"{', '.join(said)} and {len(names) - most} more"
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def quarters_before(month: date, *, at_most: int = 8) -> list[tuple[str, str, int]]:
    """The quarters that ended before `month` began, the latest first: (what it is called, its financial year, which quarter of it from 0)."""
    out: list[tuple[str, str, int]] = []
    fy = ist_fy_label(month.isoformat())
    while len(out) < at_most:
        for i, (_, start, end) in reversed(list(enumerate(fy_quarters(fy)))):
            if str(end)[:10] < month.isoformat() and len(out) < at_most:
                a, b = date.fromisoformat(str(start)[:10]), date.fromisoformat(str(end)[:10])
                out.append((f"{_MONTHS[a.month - 1]} to {_MONTHS[b.month - 1]} {b.year}", fy, i))
        fy = preceding_fy(fy)
    return out


def relevant_turnover(recipients: Sequence[Recipient], month: date) -> Union[Basis, str]:
    """The period a service these recipients shared is divided on and what each turned over in it, or the sentence that says what is missing."""
    before = preceding_fy(ist_fy_label(month.isoformat()))
    asked = {r.key: (r.years.get(before) or YearOfTurnover()).year for r in recipients}
    unsaid = [r.name for r in recipients if asked[r.key] is None]
    if unsaid:
        return f"Record what {named_people(unsaid)} turned over in {before}, nil included. The credit is shared on that."
    if all((v or 0) > 0 for v in asked.values()):
        return Basis(of=before, turnover={k: int(v or 0) for k, v in asked.items()}, because=f"Every recipient had turnover in {before}, the financial year before.")
    none_then = named_people([r.name for r in recipients if not asked[r.key]])
    latest: list[str] = []
    for called, fy, index in quarters_before(month):
        held = {r.key: (r.years.get(fy) or YearOfTurnover()).quarters[index] for r in recipients}
        without = [r.name for r in recipients if held[r.key] is None]
        latest = latest or [called, named_people(without) if without else ""]
        if without:
            continue
        if not sum(int(v or 0) for v in held.values()):
            return (f"{none_then} had no turnover in {before}, and none of the recipients had any from {called}, so Rule 39 leaves nothing to divide the credit by. "
                    f"Name the recipient that used the service instead.")
        return Basis(of=called, turnover={k: int(v or 0) for k, v in held.items()},
                     because=f"{none_then} had no turnover in {before}, so the last quarter for which every recipient's turnover is known is used.")
    return (f"{none_then} had no turnover in {before}, so the credit is shared on the last quarter for which every recipient's turnover is known. "
            f"Record it for {latest[0]}: {latest[1]}.")


def as_it_reaches(credit: Credit, recipient: Recipient, isd_state: str) -> Credit:
    """Rule 39(1)(i) and (j): what a share becomes at the recipient. Central and State tax stay themselves inside the distributor's State only."""
    if recipient.state_code == isd_state and not recipient.in_sez:
        return credit
    return Credit(igst=credit.igst + credit.cgst + credit.sgst, cess=credit.cess)


@dataclass(frozen=True)
class Share:
    """What one bill, note or transfer gives (or takes from) one recipient. The amounts are positive whichever way it goes."""
    source_kind: str
    source_id: str
    recipient: str
    eligible: Credit
    ineligible: Credit
    turnover_paise: Optional[int] = None
    turnover_total_paise: Optional[int] = None
    turnover_of: Optional[str] = None

    @property
    def total(self) -> int:
        return self.eligible.total + self.ineligible.total


@dataclass(frozen=True)
class Brought:
    """One line of the month: a service bill, a supplier's note or a Rule 54(1A) transfer, with the credit on it."""
    kind: str
    id: str
    eligible: Credit
    ineligible: Credit
    #: Who used the service: None is nobody having said, () is every recipient operating in the year, else the ones named.
    used_by: Optional[tuple[str, ...]] = None
    #: For what takes credit away: the bill it corrects.
    original: Optional[tuple[str, str]] = None


READY, WAITING, DISTRIBUTED = "ready", "waiting", "distributed"


@dataclass
class MonthLine:
    """One bill, note or transfer of the distributor, with what became of it."""
    brought: Brought
    number: str
    dated: str
    supplier: str
    supplier_gstin: str
    taxable_paise: int
    rates: list[dict] = field(default_factory=list)
    earlier: bool = False
    state: str = WAITING
    why: Optional[str] = None
    caution: Optional[str] = None
    shares: list[Share] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)
    #: for what takes credit away: recipient -> the ISD invoice its credit went out on
    answers: dict[str, str] = field(default_factory=dict)
    in_period: Optional[str] = None

    @property
    def key(self) -> tuple[str, str]:
        return self.brought.kind, self.brought.id


def _in_ratio(credit: Credit, weights: Sequence[int]) -> list[Credit]:
    by_head = {h: split_pro_rata(getattr(credit, h), weights) for h in HEADS}
    return [Credit(*(by_head[h][i] for h in HEADS)) for i in range(len(weights))]


def share_a_service(line: Brought, recipients: Sequence[Recipient], isd_state: str, month: date) -> Union[list[Share], str]:
    """Rule 39(1)(c) to (j) for one line that brings credit in, or the sentence that says why it cannot be shared yet."""
    if line.used_by is None:
        return "Say who used this service: everyone, or the ones you choose."
    by_key = {r.key: r for r in recipients}
    if line.used_by:
        gone = [k for k in line.used_by if k not in by_key]
        if gone:
            return f"{named_people(gone)} cannot receive credit this month. Choose who used the service again."
        chosen = [by_key[k] for k in line.used_by]
    else:
        chosen = [r for r in recipients if r.operating]
    if not chosen:
        return "No recipient is operating this year, so there is nobody to give this credit to."
    if len(chosen) == 1:
        only = chosen[0]
        return [Share(line.kind, line.id, only.key, as_it_reaches(line.eligible, only, isd_state), as_it_reaches(line.ineligible, only, isd_state))]
    basis = relevant_turnover(chosen, month)
    if isinstance(basis, str):
        return basis
    weights = [basis.turnover[r.key] for r in chosen]
    eligible, ineligible = _in_ratio(line.eligible, weights), _in_ratio(line.ineligible, weights)
    whole = sum(weights)
    return [Share(line.kind, line.id, r.key, as_it_reaches(eligible[i], r, isd_state), as_it_reaches(ineligible[i], r, isd_state), weights[i], whole, basis.of)
            for i, r in enumerate(chosen) if weights[i]]


def take_away_in_the_same_ratio(line: Brought, given: Sequence[Share], recipients: Mapping[str, Recipient], isd_state: str) -> Union[list[Share], str]:
    """Rule 39(1)(n): "in the same ratio in which the input tax credit contained in the original invoice was distributed"."""
    by: dict[str, int] = {}
    for s in given:
        by[s.recipient] = by.get(s.recipient, 0) + s.total
    keys = [k for k, v in by.items() if v > 0]
    if not keys:
        return "The bill this corrects has not been distributed, so there is no ratio to follow. Distribute the bill first."
    weights = [by[k] for k in keys]
    eligible, ineligible = _in_ratio(line.eligible, weights), _in_ratio(line.ineligible, weights)
    known = {k: recipients.get(k) or Recipient(key=k, name=k, state_code=k[:2]) for k in keys}
    return [s for s in (Share(line.kind, line.id, k, as_it_reaches(eligible[i], known[k], isd_state), as_it_reaches(ineligible[i], known[k], isd_state))
                        for i, k in enumerate(keys)) if s.total]


@dataclass(frozen=True)
class Paper:
    """One document to issue: Rule 54(1)'s Input Service Distributor invoice, or its credit note, for one recipient."""
    recipient: str
    kind: str
    form_table: str
    shares: tuple[Share, ...]
    against: Optional[str] = None      # for a credit note, the ISD invoice it answers

    @property
    def eligible(self) -> Credit:
        return credit_total(s.eligible for s in self.shares)

    @property
    def ineligible(self) -> Credit:
        return credit_total(s.ineligible for s in self.shares)


def table_of(kind: str) -> str:
    """The table of FORM GSTR-6 a line's distribution is in: 5 for what Table 3 brings in, 8 for the notes of Table 6."""
    return "5" if kind in (BILL, TRANSFER) else "8"


def papers_for(shares: Sequence[Share], answered_by: Mapping[tuple[str, str], str], order: Sequence[str]) -> list[Paper]:
    """The documents a month's shares make: for each recipient one invoice for each table, and one credit note for each ISD invoice whose credit is taken back.

    `answered_by`: for a (source id, recipient) that takes credit away, the ISD invoice the credit went out on. GSTN's GSTR-6 manual asks for that invoice's number and
    date on every ISD credit note. One that is not known yet is the invoice of this same run, and the caller puts it there."""
    groups: dict[tuple[str, str, str, str], list[Share]] = {}
    for s in shares:
        takes = s.source_kind in TAKES_AWAY
        key = (s.recipient, CREDIT_NOTE if takes else INVOICE, table_of(s.source_kind), answered_by.get((s.source_id, s.recipient), "") if takes else "")
        groups.setdefault(key, []).append(s)
    rank = {k: i for i, k in enumerate(order)}
    out = [Paper(recipient=r, kind=kind, form_table=table, shares=tuple(rows), against=against or None) for (r, kind, table, against), rows in groups.items()]
    out = [p for p in out if not (p.eligible.nil and p.ineligible.nil)]
    return sorted(out, key=lambda p: (p.kind != INVOICE, p.form_table, rank.get(p.recipient, len(rank)), p.recipient, p.against or ""))


def set_right(line: Brought, given: Sequence[Share], recipients: Sequence[Recipient], isd_state: str, month: date) -> Union[tuple[list[Share], list[Share]], str]:
    """Rule 39(2) and (3): a bill that went to the wrong recipients, or on the wrong turnover, shared again. What each got too much of, and what each is short of.

    `month` is the month it was first distributed in: the right shares are the ones that month should have had. An answer of two empty lists is a bill that was right."""
    ought = share_a_service(line, recipients, isd_state, month)
    if isinstance(ought, str):
        return ought
    had: dict[str, Share] = {}
    for s in given:
        was = had.get(s.recipient)
        had[s.recipient] = replace(s, eligible=was.eligible.plus(s.eligible), ineligible=was.ineligible.plus(s.ineligible)) if was else s
    now = {s.recipient: s for s in ought}
    back: list[Share] = []
    more: list[Share] = []
    for key in list(had) + [k for k in now if k not in had]:
        a, b = had.get(key), now.get(key)
        over = _over(a, b)
        if over is not None:
            back.append(over)
        under = _over(b, a)
        if under is not None:
            more.append(under)
    return back, more


def _over(a: Optional[Share], b: Optional[Share]) -> Optional[Share]:
    """What `a` has above `b`, head by head, as a share of its own; None where it is above it nowhere."""
    if a is None:
        return None
    eligible = Credit(*(max(getattr(a.eligible, h) - (getattr(b.eligible, h) if b else 0), 0) for h in HEADS))
    ineligible = Credit(*(max(getattr(a.ineligible, h) - (getattr(b.ineligible, h) if b else 0), 0) for h in HEADS))
    return None if eligible.nil and ineligible.nil else replace(a, eligible=eligible, ineligible=ineligible)


# ── What the reports that read a client's bills say of a distributor's ──

def not_compared_here(count: int) -> str:
    """For a list that compares bills with GSTR-2B. A distributor has none (its statement is GSTR-6A) and claims nothing in a GSTR-3B, so its bills are neither late nor missing there."""
    one = count == 1
    return (f"{count} {'bill' if one else 'bills'} received by an Input Service Distributor {'is' if one else 'are'} not on this list: a distributor has no GSTR-2B and shares the "
            f"credit out on its GSTR-6, under Registrations.")


def each_gives_back_its_own(count: int) -> str:
    """For Rule 37: the conditions of section 16, payment within 180 days among them, are the recipients' to meet (CBIC Circular 260/06/2026-GST, clarification 2)."""
    return (f"{count} of these bills {'was' if count == 1 else 'were'} received by an Input Service Distributor. Each registration its credit was shared with gives back its own part, in "
            "its own return (CBIC Circular 260/06/2026-GST, clarification 2).")
