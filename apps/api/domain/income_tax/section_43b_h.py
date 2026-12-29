"""IT Act §43B(h) — a sum payable to a micro or small enterprise, paid late.

WHAT THE CLAUSE DOES

    The Finance Act 2023 inserted clause (h) into §43B with effect from
    AY 2024-25 (FY 2023-24). It says a deduction for

        "any sum payable by the assessee to a micro or small enterprise beyond
         the time limit specified in section 15 of the Micro, Small and Medium
         Enterprises Development Act, 2006"

    is allowed only in the previous year in which the sum is ACTUALLY PAID.

    THE FIRST PROVISO TO §43B DOES NOT REACH CLAUSE (h). Every other clause of
    §43B is saved by paying before the §139(1) return date; (h) is expressly
    excluded from that proviso, so a sum paid on 20 June — comfortably before
    the return — is still disallowed in the year it accrued if it missed the
    MSMED §15 limit. That is the single most common mistake with this clause
    and is why it is stated first.

WHAT THE TIME LIMIT IS — MSMED §15, AND IT IS FIFTEEN DAYS BY DEFAULT

    §15 requires payment "on or before the date agreed upon between him and the
    supplier IN WRITING, or, where there is no agreement in this behalf, before
    the appointed day", with a proviso that "in no case shall the period agreed
    upon between the supplier and the buyer in writing exceed forty-five days".

    §2(b) defines the appointed day as the day immediately following the expiry
    of FIFTEEN days from the day of acceptance or the day of deemed acceptance.

    So the limit is FIFTEEN days unless a written agreement says otherwise, and
    at most forty-five even then. Forty-five is the number everybody quotes and
    it is the exception, not the rule — applying it by default would give a
    month's grace the Act does not, and understate the disallowance.

WHO IT REACHES — MICRO AND SMALL ONLY

    §15 protects a "supplier", which §2(n) defines as a micro or small
    enterprise. A MEDIUM enterprise is registered under the MSMED Act and is
    still outside this clause. `vendors.msme_status` carries all four values for
    exactly that reason (migration 303), and an UNCLASSIFIED vendor is reported
    rather than assumed either way — the same refusal Schedule III's payables
    ageing makes.

WHAT IS DISALLOWED IS WHAT IS STILL UNPAID WHEN THE YEAR ENDS (POST-A-896)

    §43B allows the deduction "only in computing the income ... of that previous
    year in which such sum is actually paid", so a sum paid late but before
    31 March is allowed in the same return and nothing comes back. Until
    26-12-2026 this module added back every late payment, whenever it was made,
    and never gave back one made inside the year. The 2025 Act says the same of
    a tax year (s.37(1) and (2)(g)), and the ICAI's Guidance Note on Tax Audit
    (Revised 2025), paragraph 42.26, reads clause (h) as reaching sums "unpaid on
    the last date of the previous year" and "paid beyond the time limit".

TWO THINGS THIS MODULE IS HONEST ABOUT RATHER THAN PRECISE ON

  * ⚠️ **The clock starts at ACCEPTANCE, and the books hold the BILL DATE.**
    §15 runs from the day of acceptance or deemed acceptance — delivery, where
    no written objection is raised within fifteen days. Nothing records that,
    so the bill date is the proxy. An acceptance later than the bill date would
    push the due date later, so this proxy gives the EARLIER due date and
    therefore the LARGER disallowance. That is the direction a working should
    err in: it puts the item in front of the CA, who has the delivery note.
  * **TDS withheld counts as paid to the supplier**, the same interpretation
    `domain/gst/itc_reversal.py` already applies to Rule 37: the tax is
    remitted to the government on the supplier's behalf and credited to them
    under §199, so the supply is settled even though less cash moved. Treating
    it as unpaid would disallow a sum that is in substance paid.

WHAT IS DISALLOWED IS THE DEDUCTION, NOT THE PAYMENT

    §15 obliges payment of the whole invoice including tax; §43B disallows a
    DEDUCTION. Creditable GST is not a deduction — it is input tax credit — so
    the amount at risk is the taxable value plus any tax §17(5) blocked (which
    is capitalised or expensed and so IS claimed). Both figures are reported:
    the gross, because that is what §15 measures the timing against, and the
    deductible part, because that is what comes back into taxable income.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Optional
from domain.day_text import day_text
from domain.money_sentence import rupee_text

#: MSMED §2(b) — the appointed day is the day immediately following the expiry
#: of fifteen days from acceptance. So payment ON day fifteen is in time.
APPOINTED_DAY_DAYS = 15

#: The proviso to MSMED §15. A written agreement for longer is ineffective
#: beyond this, so a recorded period above it is CAPPED and the capping is said
#: rather than silently applied.
MAX_AGREED_DAYS = 45

#: MSMED §2(n) with §7. A medium enterprise is registered under the Act and is
#: still not a "supplier" for §15, so §43B(h) does not reach it.
COVERED_STATUSES = ("micro", "small")

#: The Finance Act 2023 inserted clause (h) with effect from AY 2024-25.
FIRST_FY = "2023-24"

GAP_MSME_STATUS_NOT_CLASSIFIED = "msme_status_not_classified"

ACCEPTANCE_DATE_NOT_HELD = (
    "MSMED §15 runs from the day of ACCEPTANCE or deemed acceptance — delivery, "
    "where no written objection is raised within fifteen days — and nothing in "
    "the books records that date. The bill date is used instead. An acceptance "
    "later than the bill date would push the due date later, so every due date "
    "here is the earliest it could be and the disallowance is the largest it "
    "could be. Check the delivery note before relying on a marginal item."
)

FIRST_PROVISO_DOES_NOT_APPLY = (
    "The first proviso to §43B — paid before the §139(1) return due date — does "
    "NOT reach clause (h). A sum still unpaid on 31 March and paid after the MSMED "
    "§15 limit is disallowed in the year it accrued however early in the next year "
    "it is paid, and is allowed only in the year of actual payment. One paid late "
    "but before 31 March is allowed in that same year."
)


@dataclass(frozen=True)
class Payment:
    """One allocation against a bill: what was paid and WHEN."""
    paid_on: Optional[date]
    amount_paise: int


@dataclass(frozen=True)
class Bill:
    """A purchase bill of a micro or small vendor, as the clause needs it."""
    bill_id: str
    bill_no: Optional[str]
    vendor_id: Optional[str]
    vendor_name: str
    #: 'micro' | 'small' | 'medium' | 'large' | None. None is a GAP.
    msme_status: Optional[str]
    #: The day the bill is in the books: the year its expense belongs to.
    bill_date: Optional[date]
    #: What §15 requires be paid — the whole invoice.
    total_paise: int
    #: What is claimed as a deduction: taxable value plus §17(5)-blocked tax.
    deductible_paise: int
    #: Tax withheld and remitted on the supplier's behalf — counts as paid.
    tds_paise: int = 0
    #: The period agreed with this supplier IN WRITING, if any. None means no
    #: written agreement, and §15's appointed day applies.
    agreed_days: Optional[int] = None
    #: The day on the supplier's invoice, where the bill came late and is in the
    #: books on a later one (POST-A-964). The clock's proxy; never the year.
    invoice_date: Optional[date] = None
    payments: tuple = ()
    #: True where the bill was capitalised into a fixed asset, so nothing was
    #: deducted and clause (h) has nothing to disallow.
    capitalised: bool = False
    #: THE DAY MSMED §15 ACTUALLY RUNS FROM, where the books hold one (PUR-25,
    #: migration 393). §2(b)'s Explanation makes the day of acceptance the day
    #: of ACTUAL DELIVERY — the goods receipt — or, where the buyer objected in
    #: writing within fifteen days, the day the objection was removed.
    #:
    #: None means no goods receipt is recorded and the BILL DATE is used
    #: instead, which is what this module has always done and what
    #: ACCEPTANCE_DATE_NOT_HELD describes. The caveat is now emitted only for
    #: the bills it is actually true of, rather than on every answer — a
    #: caveat that appears whether or not it applies teaches a reader to skip
    #: it.
    acceptance_date: Optional[date] = None


@dataclass(frozen=True)
class BillOutcome:
    bill_id: str
    bill_no: Optional[str]
    vendor_name: str
    bill_date: Optional[str]
    #: 15, or the written agreement capped at 45.
    limit_days: Optional[int]
    limit_source: str
    due_by: Optional[str]
    total_paise: int
    deductible_paise: int
    paid_in_time_paise: int
    paid_late_paise: int
    #: The financial year each late payment fell in — the year it becomes
    #: allowable. One bill can have several.
    paid_late_in_fys: tuple
    unpaid_paise: int
    #: The part of the DEDUCTION §43B(h) disallows in the year of accrual.
    disallowed_paise: int
    reason: str
    included: bool
    #: Paid after the §15 limit and before the bill's own year ended: late, and still allowed in that year.
    paid_late_in_own_year_paise: int = 0
    #: Whether the supplier is one §15 protects and the bill is dated, whatever was deducted on it. Form 3CD clause 22(ii) counts these, a
    #: capitalised bill with them.
    section_15_applies: bool = False
    #: The deduction disallowed for the bill's own year and not released by the end of the year asked about. Nil for a bill of that year.
    still_disallowed_paise: int = 0


@dataclass(frozen=True)
class Section43BHResult:
    financial_year: str
    #: Disallowed in THIS year: sums that accrued this year and missed §15.
    disallowed_paise: int
    #: Allowed BACK this year: earlier years' disallowances actually paid now.
    allowed_on_payment_paise: int
    bills: tuple
    gaps: tuple
    caveats: tuple
    #: True where the year predates the clause entirely.
    applicable: bool = True

    def to_dict(self) -> dict:
        return {
            "financial_year": self.financial_year,
            "applicable": self.applicable,
            "disallowed_paise": self.disallowed_paise,
            "allowed_on_payment_paise": self.allowed_on_payment_paise,
            "bills": [
                {
                    "bill_id": b.bill_id, "bill_no": b.bill_no,
                    "vendor_name": b.vendor_name, "bill_date": b.bill_date,
                    "limit_days": b.limit_days, "limit_source": b.limit_source,
                    "due_by": b.due_by, "total_paise": b.total_paise,
                    "deductible_paise": b.deductible_paise,
                    "paid_in_time_paise": b.paid_in_time_paise,
                    "paid_late_paise": b.paid_late_paise,
                    "paid_late_in_fys": list(b.paid_late_in_fys),
                    "unpaid_paise": b.unpaid_paise,
                    "disallowed_paise": b.disallowed_paise,
                    "paid_late_in_own_year_paise": b.paid_late_in_own_year_paise,
                    "reason": b.reason, "included": b.included,
                }
                for b in self.bills
            ],
            "gaps": list(self.gaps),
            "caveats": list(self.caveats),
        }


def limit_days(agreed_days: Optional[int]) -> tuple:
    """The MSMED §15 period for one supplier, and where it came from.

    Returns (days, source-sentence). Fifteen where nothing is agreed in
    writing; the agreed period otherwise, capped at forty-five by the proviso
    with the capping SAID — a contract for sixty days is not void, it is
    ineffective past forty-five, and a CA reading the working needs to know
    which number was used.
    """
    if agreed_days is None:
        return APPOINTED_DAY_DAYS, (
            f"MSMED §15 with §2(b) — no written agreement recorded, so payment is "
            f"due within {APPOINTED_DAY_DAYS} days of acceptance, before the appointed day.")
    d = int(agreed_days)
    if d <= 0:
        return APPOINTED_DAY_DAYS, (
            f"A written period of {d} days is not a period; MSMED §2(b)'s "
            f"{APPOINTED_DAY_DAYS} days applied instead.")
    if d > MAX_AGREED_DAYS:
        return MAX_AGREED_DAYS, (
            f"Written agreement records {d} days, capped at {MAX_AGREED_DAYS} "
            f"by the proviso to MSMED §15 — a longer period is ineffective.")
    return d, f"Written agreement: {d} days (MSMED §15)."


def fy_of(d: date) -> str:
    """The Indian financial year a date falls in — April to March."""
    return f"{d.year}-{(d.year + 1) % 100:02d}" if d.month >= 4 \
        else f"{d.year - 1}-{d.year % 100:02d}"


def _fy_bounds(fy: str) -> tuple:
    start_year = int(fy.split("-")[0])
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def carried_over_release(*, disallowed_paise: int, owed_paise: int, bill_date: date, payments: Iterable[Payment], financial_year: str) -> dict:
    """What a bill brought over from another system gives back this year (POST-B-124).

    `disallowed_paise` is the CA's statement: the deduction a return prepared elsewhere disallowed for the year the bill is dated in, and had
    not allowed when the books moved. `owed_paise` is what was owed then. §43B allows it "in computing the income ... of that previous year in
    which such sum is actually paid", so each payment releases its own share of the sum, by the proportion `compute` uses for a bill recorded
    here. The shares are taken off a running total, so the years add up to the whole and never to a paisa more."""
    start, end = _fy_bounds(financial_year)
    if financial_year <= fy_of(bill_date) or owed_paise <= 0:
        return {"allowed_before_paise": 0, "allowed_this_year_paise": 0, "left_paise": disallowed_paise}

    def released(paid: int) -> int:
        return disallowed_paise * min(paid, owed_paise) // owed_paise
    settled = [(p.paid_on, max(0, int(p.amount_paise))) for p in payments if p.paid_on is not None]
    before = released(sum(a for d, a in settled if d < start))
    by_end = released(sum(a for d, a in settled if d <= end))
    return {"allowed_before_paise": before, "allowed_this_year_paise": by_end - before, "left_paise": disallowed_paise - by_end}


@dataclass(frozen=True)
class _Settled:
    """How one bill was settled, measured against its own §15 limit and its own year."""
    in_time: int
    late: int
    late_fys: tuple[str, ...]
    #: Of `late`: paid before the year the bill accrued in ended, and by the end of the year being worked.
    late_in_own_year: int
    late_by_year_end: int
    unpaid: int


def _settled(b: Bill, own_fy: str, due: date, fy_end: date) -> _Settled:
    # §199 credits the deductee with tax deducted at source, so the supply is settled to that extent on the bill's own date.
    in_time = min(max(0, b.tds_paise), b.total_paise)
    late = late_in_own_year = late_by_year_end = 0
    late_fys: list[str] = []
    for p in b.payments:
        amt = max(0, int(p.amount_paise))
        if not amt:
            continue
        if p.paid_on is not None and p.paid_on <= due:
            in_time += amt
            continue
        late += amt
        if p.paid_on is None:
            continue
        late_fys.append(fy_of(p.paid_on))
        if late_fys[-1] == own_fy:
            late_in_own_year += amt
        if p.paid_on <= fy_end:
            late_by_year_end += amt
    in_time = min(in_time, b.total_paise)
    return _Settled(in_time, late, tuple(late_fys), late_in_own_year, late_by_year_end, max(0, b.total_paise - in_time - late))


def _deduction_on(b: Bill, sum_paise: int) -> int:
    """The part of the bill's deduction that a part of its total carries."""
    return b.deductible_paise * max(0, sum_paise) // b.total_paise if b.total_paise > 0 else 0


def _reason(own_fy: str, due: date, paid: _Settled, not_due_yet: int) -> str:
    if paid.late + paid.unpaid == 0:
        return "Paid within the MSMED §15 limit."
    if not_due_yet:
        return f"{rupee_text(paid.unpaid)} unpaid, and the MSMED §15 limit runs to {day_text(due)}."
    if paid.unpaid:
        return f"{rupee_text(paid.unpaid)} still unpaid past {day_text(due)}."
    if paid.late == paid.late_in_own_year:
        return (f"Paid after {day_text(due)} but before the year ended, so it is allowed in FY {own_fy}, the year it was paid in "
                f"(§43B). Interest under MSMED §16 is still owed.")
    return (f"Paid after {day_text(due)} — disallowed in the year of accrual and allowed in "
            f"{', '.join(sorted(set(paid.late_fys))) or 'the year of payment'}.")


def compute(bills: Iterable[Bill], *, financial_year: str, today: Optional[date] = None) -> Section43BHResult:
    """What §43B(h) adds back for one previous year, and what it releases.

    Two figures, and they are about DIFFERENT years' bills:

      * `disallowed_paise` — bills that ACCRUED in this year, were still unpaid
        when it ended and were not paid within their own §15 limit. Added to
        taxable income now.
      * `allowed_on_payment_paise` — bills of EARLIER years that were disallowed
        then and were actually paid during this year. Deducted now.

    `today` is the Indian day the working is made on. Before a bill's limit has
    run out its sum is not yet "beyond the time limit", so it is not added back;
    None asks as if every limit had run out.
    """
    fy_start, fy_end = _fy_bounds(financial_year)
    out: list[BillOutcome] = []
    gaps: list[str] = []
    # A gap is a fact about the VENDOR (unclassified) or about a BILL missing a
    # date — and a busy vendor can have dozens of bills a year, so appending
    # one identical sentence per bill (Form 3CD clause 26, PRACTICE-SYNC-2026)
    # turned a single fact into a wall of duplicated text: 29 unclassified
    # vendors with 25-36 bills each rendered as ~755 near-identical lines. Both
    # are counted per vendor here and each vendor gets exactly ONE line, naming
    # how many of their bills it covers.
    unclassified_bill_counts: dict[str, int] = {}
    no_date_bill_counts: dict[str, int] = {}
    caveats: list[str] = [FIRST_PROVISO_DOES_NOT_APPLY]
    #: ACCEPTANCE_DATE_NOT_HELD is added only if some bill actually used the
    #: proxy. Before PUR-25 every bill did, so it was unconditional; a caveat
    #: that appears whether or not it applies is one a reader learns to skip.
    any_proxied = False

    if financial_year < FIRST_FY:
        return Section43BHResult(
            financial_year=financial_year, disallowed_paise=0,
            allowed_on_payment_paise=0, bills=(), gaps=(),
            caveats=(f"§43B(h) was inserted by the Finance Act 2023 with effect "
                     f"from AY 2024-25, so it does not reach FY "
                     f"{financial_year}.",),
            applicable=False)

    disallowed = 0
    allowed_back = 0

    for b in bills:
        if b.msme_status is None:
            unclassified_bill_counts[b.vendor_name] = (
                unclassified_bill_counts.get(b.vendor_name, 0) + 1)
            out.append(BillOutcome(
                b.bill_id, b.bill_no, b.vendor_name,
                b.bill_date.isoformat() if b.bill_date else None,
                None, "", None, b.total_paise, b.deductible_paise, 0, 0, (), 0,
                0, GAP_MSME_STATUS_NOT_CLASSIFIED, False))
            continue

        if b.msme_status not in COVERED_STATUSES:
            out.append(BillOutcome(
                b.bill_id, b.bill_no, b.vendor_name,
                b.bill_date.isoformat() if b.bill_date else None,
                None, "", None, b.total_paise, b.deductible_paise, 0, 0, (), 0, 0,
                f"{b.msme_status} — MSMED §2(n) makes a 'supplier' a micro or "
                f"small enterprise, so §15 and §43B(h) do not reach this one.",
                False))
            continue

        if b.bill_date is None:
            no_date_bill_counts[b.vendor_name] = (
                no_date_bill_counts.get(b.vendor_name, 0) + 1)
            out.append(BillOutcome(
                b.bill_id, b.bill_no, b.vendor_name, None, None, "", None,
                b.total_paise, b.deductible_paise, 0, 0, (), 0, 0,
                "No bill date.", False))
            continue

        days, source = limit_days(b.agreed_days)
        # THE CLOCK RUNS FROM ACCEPTANCE, and the bill date is only the proxy.
        # A goods receipt supplies the real date and it is almost always LATER
        # than the bill date — goods arrive after the invoice is raised as
        # often as before — so using it lengthens the period and can only
        # REMOVE a disallowance the proxy manufactured, never create one.
        proxy = b.invoice_date or b.bill_date
        from_date = b.acceptance_date or proxy
        if b.acceptance_date is None:
            acceptance_proxied = True
        else:
            acceptance_proxied = False
        due = from_date + timedelta(days=days)
        source = source + (
            f" Measured from the bill date, {day_text(proxy)} — no "
            f"goods receipt records the day of acceptance."
            if acceptance_proxied else
            f" Measured from the day of acceptance, "
            f"{day_text(b.acceptance_date)} (MSMED §2(b), Explanation).")

        if acceptance_proxied:
            any_proxied = True

        own_fy = fy_of(b.bill_date)
        paid = _settled(b, own_fy, due, fy_end)
        in_time, late, late_fys, unpaid = paid.in_time, paid.late, paid.late_fys, paid.unpaid
        late_in_own_year = paid.late_in_own_year

        if b.capitalised:
            out.append(BillOutcome(
                b.bill_id, b.bill_no, b.vendor_name, b.bill_date.isoformat(),
                days, source, due.isoformat(), b.total_paise, 0, in_time, late,
                tuple(sorted(set(late_fys))), unpaid, 0,
                "Capitalised into a fixed asset — nothing was deducted, so "
                "there is nothing for §43B(h) to disallow. The MSMED §15 "
                "obligation to pay still stands.", False,
                paid_late_in_own_year_paise=late_in_own_year, section_15_applies=True))
            continue

        # The deduction at risk is the proportion of the SUM that missed the
        # limit, applied to the DEDUCTIBLE part. Proportional because a bill
        # part-paid in time is part-allowed: §43B(h) reaches "any sum payable
        # ... beyond the time limit", which is the part still owing at the
        # limit, not the whole invoice. What was paid late but before the bill's
        # own year ended is allowed in that year, so it is not in it; nor is a
        # sum whose limit has not run out on the day this is made.
        not_due_yet = unpaid if today is not None and due >= today else 0
        missed = late + unpaid

        at_risk = _deduction_on(b, missed - late_in_own_year - not_due_yet)

        # THE YEAR IS THE BILL'S, NOT THE ACCEPTANCE'S. s.43B(h) disallows a
        # deduction claimed in the previous year the expense ACCRUED in, and
        # the expense accrues with the bill. Only the fifteen-day CLOCK moves
        # to the acceptance date; which year's return the add-back lands in
        # does not, or a March bill received in April would silently move a
        # disallowance into the next year's computation.
        accrued_here = fy_start <= b.bill_date <= fy_end
        released_here = sum(
            1 for f in late_fys if f == financial_year)

        this_years_disallowance = at_risk if accrued_here else 0
        disallowed += this_years_disallowance

        # An earlier year's bill paid (late) during THIS year comes back as a
        # deduction now — §43B allows it "in computing the income ... of that
        # previous year in which such sum is actually paid".
        if not accrued_here and released_here:
            paid_now = sum(max(0, int(p.amount_paise)) for p in b.payments
                           if p.paid_on is not None and p.paid_on > due
                           and fy_of(p.paid_on) == financial_year)
            allowed_back += _deduction_on(b, paid_now)
        # An earlier year's disallowance the end of this year finds still unpaid: Form 3CD clause 26(A)(b).
        still = _deduction_on(b, missed - paid.late_by_year_end - not_due_yet) if b.bill_date < fy_start else 0

        out.append(BillOutcome(
            b.bill_id, b.bill_no, b.vendor_name, b.bill_date.isoformat(),
            days, source, due.isoformat(), b.total_paise, b.deductible_paise,
            in_time, late, tuple(sorted(set(late_fys))), unpaid,
            this_years_disallowance, _reason(own_fy, due, paid, not_due_yet), True,
            paid_late_in_own_year_paise=late_in_own_year, section_15_applies=True, still_disallowed_paise=still))

    if any_proxied:
        caveats.append(ACCEPTANCE_DATE_NOT_HELD)
    if today is not None and today <= fy_end and disallowed:
        caveats.append(f"FY {financial_year} has not ended. A sum added back here is allowed after all if it is paid by {day_text(fy_end)}.")

    # ONE line per vendor, not one per bill — see the counters' own comment
    # above. Sorted by vendor name so the order is stable across runs (a dict
    # preserves insertion order, which is the order bills happened to arrive
    # in, not a reading order a CA would recognise).
    for vendor_name in sorted(unclassified_bill_counts):
        count = unclassified_bill_counts[vendor_name]
        bill_word = "bill" if count == 1 else "bills"
        gaps.append(
            f"{vendor_name}: MSMED classification not recorded, covering "
            f"{count} {bill_word} this year. §43B(h) reaches a MICRO or SMALL "
            f"enterprise only (MSMED §2(n)), and whether this supplier is one "
            f"is a fact about their Udyam registration that no ledger holds. "
            f"Their bills are left out until it is recorded.")
    for vendor_name in sorted(no_date_bill_counts):
        count = no_date_bill_counts[vendor_name]
        bill_word = "bill" if count == 1 else "bills"
        gaps.append(
            f"{vendor_name}: {count} {bill_word} with no date, so the §15 "
            f"period cannot be measured.")

    return Section43BHResult(
        financial_year=financial_year, disallowed_paise=disallowed,
        allowed_on_payment_paise=allowed_back, bills=tuple(out),
        gaps=tuple(gaps), caveats=tuple(caveats))


#: What Form 3CD clause 22(ii) counts, in the form's words and as the ICAI's Guidance Note on Tax Audit (Revised 2025), paragraph 42.26(a), reads them.
CLAUSE_22_TOTAL_IS = (
    "Every bill of the year from a micro or small enterprise, with its GST, whether or not it was paid, is still outstanding, is claimed as a "
    "deduction, or had fallen due by 31 March (ICAI Guidance Note on Tax Audit, Revised 2025, paragraph 42.26). A bill of an earlier year that fell "
    "due in this one is not in it.")


def clause_22_limbs(result: Section43BHResult) -> dict:
    """Form 3CD clause 22(ii) and (iii) for the year, from the bills the §43B(h) working already read (docs/compliance/sources/income-tax/form-3cd.txt).

        (ii)      the total required to be paid to micro and small enterprises in the year under MSMED §15;
        (iii)(a)  of it, what was paid within §15's time;
        (iii)(b)  of it, what was not and is inadmissible for the year: §43B(h)'s own figure, which is a DEDUCTION and not a gross sum.

    The two parts do not add up to the total, and what is left is said: late but paid inside the year, not yet due, GST that is credit, capital goods."""
    start, end = _fy_bounds(result.financial_year)
    theirs = [b for b in result.bills if b.section_15_applies and b.bill_date and start <= date.fromisoformat(b.bill_date) <= end]
    total, in_time = sum(b.total_paise for b in theirs), sum(b.paid_in_time_paise for b in theirs)
    return {
        "total_required_to_be_paid_paise": total, "paid_within_time_paise": in_time,
        "not_paid_in_time_and_inadmissible_paise": result.disallowed_paise,
        "neither_paise": total - in_time - result.disallowed_paise,
    }
