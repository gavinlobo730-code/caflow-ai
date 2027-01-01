"""MSMED §16 — what a buyer owes a micro or small supplier for paying late.

SECTIONS 2, 16, 22 AND 23 WERE READ ON 8-12-2026 from the Act as India Code
holds it (the central Act's own file), and so were the RBI's notices of every
Bank Rate change since 8 February 2023 (`BANK_RATE_HISTORY`, POST-A-596). Each
constant is pinned by `tests/test_what_paying_a_small_supplier_late_costs.py`
and the table by `tests/test_the_bank_rate_is_read_from_the_rbis_own_notices.py`.

WHAT §16 CHARGES, AND WHY IT IS NOT §43B(h) AGAIN

    §43B(h) is about a DEDUCTION: it moves the expense into the year the sum is
    actually paid. `domain/income_tax/section_43b_h.py` is that rule, and it
    answers a question about the buyer's own taxable income.

    §16 is about a DEBT. It says that where a buyer fails to pay as §15
    requires, the buyer

        "shall, NOTWITHSTANDING anything contained in any agreement between the
         buyer and the supplier or in any law for the time being in force, be
         liable to pay COMPOUND INTEREST WITH MONTHLY RESTS to the supplier on
         that amount from the appointed day or, as the case may be, from the
         date immediately following the date agreed upon, at THREE TIMES OF THE
         BANK RATE notified by the Reserve Bank."

    So it is money the client owes a third party, it cannot be contracted out
    of, and it accrues whether or not anybody raises an invoice for it. A
    working that reports the disallowance and says nothing about the interest
    reports the smaller of the two numbers.

THREE THINGS THE SECTION SETTLES THAT ARE EASY TO GET WRONG

  * **MONTHLY RESTS, not simple interest.** Over a year at a 6.75% bank rate
    the charge is 20.25% nominal; compounded monthly it is about 22.2%. Simple
    interest understates it, and the understatement grows with the delay — so
    it is worst exactly where the exposure matters most.
  * **THE CLOCK STARTS AT THE APPOINTED DAY**, not at the bill date and not at
    the date payment was eventually made. That is the same date §43B(h) already
    computes, so this module TAKES it rather than restating §15 — one
    definition of when a payment became late, used by both.
  * **THREE TIMES the bank rate**, which is the RBI's own Bank Rate and NOT the
    repo rate, the MCLR or any lending rate. They differ, and tripling the
    wrong one is wrong by a multiple.

§23 MAKES THE INTEREST NON-DEDUCTIBLE, WHICH IS THE PART A CA CAN MISS

    "Notwithstanding anything contained in the Income-tax Act, the amount of
    interest payable or paid by any buyer, under or in accordance with the
    provisions of this Act, shall not, for the purposes of the computation of
    income under the Income-tax Act, be allowed as a deduction."

    So the interest is added back IN FULL and, unlike §43B(h), paying it never
    releases it. The two add-backs are therefore INDEPENDENT and are reported
    separately: §43B(h) defers a deduction, §23 denies one outright.

THE RATE IS READ, NEVER GUESSED, AND A RATE THE CA TYPES WINS

    The Act does not define "bank rate"; s.16 says "the bank rate notified by
    the Reserve Bank", and s.2(l) makes the Reserve Bank the RBI. The RBI
    notifies each change in a notice headed "Change in Bank Rate" (to banks,
    because penal interest on a CRR or SLR shortfall is tied to it), "with
    immediate effect" from the day of the policy statement. `BANK_RATE_HISTORY`
    holds every one of those since 8 February 2023, each with its reference,
    read from the RBI's site on 8-12-2026 (POST-A-596). It is the DEFAULT: a
    rate the CA records replaces it for the whole working.

    A DELAY ACROSS A RATE CHANGE IS CHARGED REST BY REST. Section 16's words do
    not say which rate governs a delay during which the RBI changed the Bank
    Rate. The Calcutta High Court held that the interest's "incidence ... would
    be at each monthly rest, meaning thereby that the rates would be
    fluctuating along with the RBI-notified rates", not "static, frozen at the
    appointed day" (V.K. Patel and Co. v. Simplex Infrastructure, 09-07-2024,
    paras 31 and 39), and the Gauhati High Court agreed (Garg Poly Industries,
    13-11-2025, para 83; POST-A-726 (15)). So each monthly rest is compounded
    at three times the Bank Rate in force on its last day, and the reason line
    lists the rates and says which day decided each. A period before the table
    starts is refused and asks for the rate. A period running past the day the table was last
    checked is charged at the last rate and SAYS it is provisional, because a
    change after that day is not in it: the table is updated after each
    Monetary Policy Committee meeting, like the CII after its notification.

    Writing a rate in from memory would be unsafe in BOTH directions and by a
    factor of three: too high tells a client they owe money they do not, too
    low hides a statutory debt that is compounding.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING
from typing import Optional
from core.ist_clock import ist_today
from domain.day_text import day_text
from domain.money_sentence import rupee_text

#: §16's multiplier. Not a rate — the rate is the RBI's and is an input.
BANK_RATE_MULTIPLE = 3

#: §16 says "with monthly rests", so the compounding period is a month.
RESTS_PER_YEAR = 12

@dataclass(frozen=True)
class BankRateChange:
    """One RBI notice of a change in the Bank Rate, in force from `effective_from`."""
    effective_from: date
    bank_rate_bps: int
    notice: str


#: Every change in the RBI Bank Rate from 8 February 2023, read on 8-12-2026 from the RBI's own notices ("Change in Bank
#: Rate", each "with immediate effect" from the day of the Monetary Policy Statement it names) at rbi.org.in, Notifications.
#: Each notice names the one before it, so the chain is unbroken. The text of each is stored in
#: docs/compliance/sources/rbi-bank-rate/.
BANK_RATE_HISTORY: tuple[BankRateChange, ...] = (
    BankRateChange(date(2023, 2, 8), 675, "RBI/2022-23/174 DOR.RET.REC.101/12.01.001/2022-23 of 8 February 2023"),
    BankRateChange(date(2025, 2, 7), 650, "RBI/2024-25/111 DoR.RET.REC.57/12.01.001/2024-25 of 7 February 2025"),
    BankRateChange(date(2025, 4, 9), 625, "RBI/2025-26/23 DoR.RET.REC.16/12.01.001/2025-26 of 9 April 2025"),
    BankRateChange(date(2025, 6, 6), 575, "RBI/2025-26/45 DoR.RET.REC.22/12.01.001/2025-26 of 6 June 2025"),
    BankRateChange(date(2025, 12, 5), 550, "RBI/2025-26/134 DoR.RET.REC.341/12.01.001/2025-26 of 5 December 2025"),
    BankRateChange(date(2026, 10, 7), 575, "RBI/2026-27/283 DoR.RET.REC.239/12.01.001/2026-27 of 7 October 2026"),
    BankRateChange(date(2026, 12, 4), 625, "RBI/2026-27/324 DoR.RET.REC.272/12.01.001/2026-27 of 4 December 2026"),
)

#: The day the table was last compared with the RBI's notices. What the rate has been since is not known here, so a monthly
#: rest ending after this day is charged at the rate the CA records for the days since, and not at all until one is
#: recorded (POST-A-998). It was charged at the last rate held, and called provisional, until then.
BANK_RATE_CHECKED_ON = date(2026, 12, 8)

#: A rate the CA typed, or the table.
RATE_RECORDED = "recorded"
RATE_FROM_RBI_NOTICES = "rbi_notices"

BANK_RATE_IS_NOT_HELD = (
    "MSMED §16 charges compound interest at THREE TIMES the Reserve Bank's Bank "
    "Rate, and no Bank Rate is recorded for this period. It is not the repo rate "
    "and not a lending rate; it moves by RBI notification partway through a year, "
    "so a delay spanning a change is governed by more than one. Record the rate in "
    "force over the delay and this working computes the charge."
)

BANK_RATE_FROM_THE_RBI = (
    "The Bank Rate is taken from the RBI's own notices of each change, held from 8 February 2023 and last checked on "
    "8 December 2026. A rate recorded here replaces it."
)

BANK_RATE_SINCE_IS_NOT_READ = (
    f"The RBI's notices of the Bank Rate were last read here on {day_text(BANK_RATE_CHECKED_ON)}, and a period below has a monthly "
    "rest ending after that day. Look up the Bank Rate in force since then, record it, and this working computes the charge."
)

BANK_RATE_SINCE_IS_RECORDED = (
    f"The Bank Rate after {day_text(BANK_RATE_CHECKED_ON)} is the one recorded here. The RBI's notices after that day have not "
    "been read."
)

SECTION_23_DISALLOWS_IT = (
    "MSMED §23 denies a deduction for this interest outright — \"shall not, for "
    "the purposes of computation of income under the Income-tax Act, 1961, be "
    "allowed as deduction\" — so it is added back in full and, unlike "
    "§43B(h), PAYING IT NEVER RELEASES IT. The two add-backs are independent: "
    "§43B(h) defers a deduction, §23 denies one."
)

SECTION_22_DISCLOSURE = (
    "MSMED §22 requires a buyer whose accounts are audited under any law to "
    "disclose the principal and the interest due, the interest paid and the "
    "interest still payable in the annual statement of accounts. This working "
    "is the source for that note; it is not the note."
)

#: §16 runs the interest "from the appointed day" and "with monthly rests", and says nothing of the days after the last
#: whole month. The working charges whole months only, so it SAYS the days it left out (POST-A-732, POST-A-865).
PART_OF_A_MONTH_IS_NOT_CHARGED = (
    "The days after the last whole month of a delay are not charged in these "
    "figures. MSMED §16 runs compound interest with monthly rests from the "
    "appointed day and does not say how the days short of a month are charged, "
    "so the interest for those days is the CA's to add and each figure is the "
    "least the charge could be."
)

NOTHING_IS_POSTED = (
    "Nothing here is posted. The charge is a liability to the supplier and the "
    "journal raising it is the CA's — this states what §16 charges, on what, "
    "and from when."
)


@dataclass(frozen=True)
class LateAmount:
    """One principal that missed MSMED §15, with the dates the section needs.

    `due_by` is the APPOINTED DAY and is taken from
    `section_43b_h`'s own working rather than recomputed here: when a payment
    became late has one definition and two copies of it would drift.
    """
    bill_id: str
    bill_no: Optional[str]
    vendor_name: str
    principal_paise: int
    #: The appointed day, or the day agreed in writing. Interest runs from the
    #: day AFTER it — §16 says "from the date immediately following".
    due_by: Optional[date]
    #: When the principal was settled. None means still outstanding, and the
    #: clock is still running.
    settled_on: Optional[date] = None


@dataclass(frozen=True)
class InterestOnOneAmount:
    bill_id: str
    bill_no: Optional[str]
    vendor_name: str
    principal_paise: int
    from_date: Optional[str]
    to_date: Optional[str]
    #: Whole months of delay. A part month is a rest that has not fallen due.
    months: int
    #: The days beyond the last whole month, reported and NOT charged.
    part_days: int
    annual_rate_bps: Optional[int]
    interest_paise: Optional[int]
    still_running: bool
    reason: str
    #: The Bank Rate the charge was computed at, and where it came from (`RATE_RECORDED`, `RATE_FROM_RBI_NOTICES`, or
    #: None where no single rate could be said).
    bank_rate_bps: Optional[int] = None
    rate_source: Optional[str] = None


@dataclass(frozen=True)
class MsmedInterestResult:
    financial_year: str
    as_at: Optional[str]
    bank_rate_bps: Optional[int]
    charged_rate_bps: Optional[int]
    interest_paise: Optional[int]
    amounts: tuple
    gaps: tuple
    caveats: tuple
    #: `RATE_RECORDED` where the CA typed the rate, `RATE_FROM_RBI_NOTICES` where any amount was charged from the table.
    bank_rate_source: Optional[str] = None
    #: The day the RBI's notices were last read, where a rest here ends after it and no one rate was typed for the whole
    #: delay: the rate since that day is asked. None where nothing turns on it.
    bank_rate_asked_since: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "financial_year": self.financial_year,
            "as_at": self.as_at,
            "bank_rate_bps": self.bank_rate_bps,
            "bank_rate_source": self.bank_rate_source,
            "bank_rate_asked_since": self.bank_rate_asked_since,
            "charged_rate_bps": self.charged_rate_bps,
            "interest_paise": self.interest_paise,
            "amounts": [
                {
                    "bill_id": a.bill_id, "bill_no": a.bill_no,
                    "vendor_name": a.vendor_name,
                    "principal_paise": a.principal_paise,
                    "from_date": a.from_date, "to_date": a.to_date,
                    "months": a.months, "part_days": a.part_days,
                    "annual_rate_bps": a.annual_rate_bps,
                    "interest_paise": a.interest_paise,
                    "still_running": a.still_running,
                    "reason": a.reason,
                    "bank_rate_bps": a.bank_rate_bps,
                    "rate_source": a.rate_source,
                }
                for a in self.amounts
            ],
            "gaps": list(self.gaps),
            "caveats": list(self.caveats),
        }


def charged_rate_bps(bank_rate_bps: Optional[int]) -> Optional[int]:
    """§16's rate: three times the Bank Rate. None in, None out."""
    if bank_rate_bps is None:
        return None
    return int(bank_rate_bps) * BANK_RATE_MULTIPLE


def interest_refusal(bank_rate_bps: Optional[int]) -> Optional[str]:
    """Whether a typed rate answers §16 by itself. With none, each amount asks `rates_in_force` instead."""
    return None if bank_rate_bps is not None else BANK_RATE_IS_NOT_HELD


def rates_in_force(start: date, end: date) -> Optional[list[BankRateChange]]:
    """The Bank Rate changes in force over the days from `start` to the day before `end`, oldest first.

    None where `start` is before the table begins: the rate then is not held, and the answer must not pretend it is.
    A period of no days asks about `start` alone.
    """
    if start < BANK_RATE_HISTORY[0].effective_from:
        return None
    last = max(start, end - timedelta(days=1))
    in_force = [c for c in BANK_RATE_HISTORY if c.effective_from <= start][-1:]
    in_force += [c for c in BANK_RATE_HISTORY if start < c.effective_from <= last]
    return in_force


def _pct(bps: int) -> str:
    return f"{bps / 100:.2f}%"


def _when(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


def whole_months_between(start: date, end: date) -> tuple:
    """Whole months from `start` to `end`, and the leftover days.

    A REST IS A MONTH THAT HAS FALLEN DUE. §16 compounds "with monthly rests",
    so a delay of 45 days is one rest and fifteen days of a second that has not
    arrived. The section runs the interest "from the appointed day" and does
    not say how those fifteen days are charged, so they are counted and
    returned and NOT charged, and the working says so on the row and in a
    caveat (`PART_OF_A_MONTH_IS_NOT_CHARGED`): a proportion of a rest and a
    whole extra rest are each a reading nobody has confirmed.

    Counted on the CALENDAR, anniversary to anniversary, so the answer cannot
    disagree with itself across a leap year — the same arithmetic
    `advance_tax_interest_engine._months_or_part` uses for §234A, and
    deliberately NOT the calendar-month count §201(1A) is administered on.
    """
    if end <= start:
        return 0, 0
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if months and _add_months(start, months) > end:
        months -= 1
    anniversary = _add_months(start, months) if months else start
    return months, (end - anniversary).days


def _add_months(d: date, months: int) -> date:
    """`d` plus `months`, clamped to the month's last day.

    31 January plus one month is 28 February. Clamped against the ORIGINAL day
    on every step, never against the previous one — `domain/recurrence.py`
    records why: clamping against the predecessor walks the whole series
    permanently back to the 28th after one February.
    """
    total = (d.year * 12 + (d.month - 1)) + months
    year, month = divmod(total, 12)
    month += 1
    last = _days_in_month(year, month)
    return date(year, month, min(d.day, last))


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    return (date(year + (month // 12), (month % 12) + 1, 1)
            - date(year, month, 1)).days


def rests_read(start: date, months: int) -> int:
    """How many of `months` monthly rests from `start` end by the day the RBI's notices were last read."""
    return sum(1 for k in range(1, months + 1) if _add_months(start, k) - timedelta(days=1) <= BANK_RATE_CHECKED_ON)


def rest_bank_rates(start: date, months: int, since_bps: Optional[int] = None) -> list[int]:
    """The Bank Rate in force on the last day of each of `months` monthly rests from `start`, oldest first (POST-A-726 (15)).
    The caller has checked that the table reaches back to `start`. A rest ending after the day the notices were last read takes
    `since_bps`, the rate the CA recorded, and the list stops at that day where none is."""
    out = []
    for k in range(1, months + 1):
        last_day = _add_months(start, k) - timedelta(days=1)
        if last_day <= BANK_RATE_CHECKED_ON:
            out.append([c for c in BANK_RATE_HISTORY if c.effective_from <= last_day][-1].bank_rate_bps)
        elif since_bps is not None:
            out.append(int(since_bps))
    return out


def compound_interest_at_rates_paise(principal_paise: int, annual_rates_bps: list[int]) -> int:
    """Compound interest with monthly rests where each rest has its own annual rate, rounded UP to the paisa, in Decimal.
    With one rate repeated it is exactly `compound_interest_paise`, which a test asserts."""
    if principal_paise <= 0 or not annual_rates_bps:
        return 0
    principal = Decimal(int(principal_paise))
    grown = principal
    for bps in annual_rates_bps:
        grown *= Decimal(1) + Decimal(int(bps)) / Decimal(10_000) / Decimal(RESTS_PER_YEAR)
    return int((grown - principal).to_integral_value(rounding=ROUND_CEILING))


def compound_interest_paise(principal_paise: int, annual_rate_bps: int,
                            months: int) -> int:
    """Compound interest with monthly rests, rounded UP to the paisa.

    Decimal throughout, never float: this is money one person owes another, and
    CLAUDE.md's first money rule is that a rupee calculation never touches
    floating point. The rate per rest is the annual rate divided by twelve —
    §16 names an annual rate and a monthly rest and gives no other conversion.

    ROUNDED UP, because the charge is a sum the BUYER owes and understating it
    leaves a residual debt to a small supplier the Act exists to protect. Same
    direction as ESI's contribution rounding and §50(1)'s interest, and the
    opposite of the GST discount, which floors because there flooring cannot
    under-declare tax.
    """
    if principal_paise <= 0 or months <= 0 or annual_rate_bps <= 0:
        return 0
    principal = Decimal(int(principal_paise))
    per_rest = Decimal(int(annual_rate_bps)) / Decimal(10_000) / Decimal(RESTS_PER_YEAR)
    grown = principal * (Decimal(1) + per_rest) ** months
    return int((grown - principal).to_integral_value(rounding=ROUND_CEILING))


def late_amounts(bill, outcome) -> list:
    """The amounts §16 charges on, read off the §43B(h) working.

    ONE `LateAmount` PER LATE PAYMENT, plus one for anything still unpaid.
    §16 charges "on that amount ... from the appointed day", so each tranche
    runs its own clock: a bill part-paid one month late and cleared six months
    late owes two different periods of interest, and treating it as one
    principal over the longer period over-charges while using the shorter
    under-charges.

    WHAT COUNTS AS LATE IS NOT RE-DECIDED HERE. `outcome.due_by` is
    `section_43b_h`'s answer, which already applies §15's fifteen days, the
    written agreement, the forty-five day cap and the goods receipt where one
    exists. Restating any of that would be a second definition of the same day.

    A bill the clause does not reach at all (`included` false — a medium or
    large vendor, an unclassified one, a capitalised bill, a year before the
    clause) yields NOTHING. §16 reaches only a "supplier", which MSMED §2(n)
    makes a micro or small enterprise, so the same population answers both.
    """
    if not getattr(outcome, "included", False):
        return []
    due = outcome.due_by
    if isinstance(due, str):
        due = date.fromisoformat(due)
    out: list[LateAmount] = []
    for p in getattr(bill, "payments", ()) or ():
        if p.paid_on is None or due is None or p.paid_on <= due:
            continue
        if int(p.amount_paise or 0) <= 0:
            continue
        out.append(LateAmount(
            bill_id=bill.bill_id, bill_no=bill.bill_no,
            vendor_name=bill.vendor_name,
            principal_paise=int(p.amount_paise),
            due_by=due, settled_on=p.paid_on))
    unpaid = int(getattr(outcome, "unpaid_paise", 0) or 0)
    if unpaid > 0:
        out.append(LateAmount(
            bill_id=bill.bill_id, bill_no=bill.bill_no,
            vendor_name=bill.vendor_name,
            principal_paise=unpaid, due_by=due, settled_on=None))
    return out


#: Which rate governs a delay during which the rate changed: section 16 does not say, and two High Courts have (POST-A-726 (15)).
EACH_REST_AT_ITS_OWN_RATE = (
    "each monthly rest is charged at three times the rate in force on its last day, as the Calcutta High Court held (V.K. Patel v. "
    "Simplex, 09-07-2024) and the Gauhati High Court agreed (Garg Poly, 13-11-2025)")


def _rate_since(start: date, charged_until: date, months: int, since_bps: Optional[int],
                principal_paise: int) -> tuple[Optional[int], Optional[str], str]:
    """`_bank_rate_for` for a period with a rest ending after the day the notices were last read: the rest-by-rest charge where the rate
    since is recorded, and otherwise no charge with what is known of it in words."""
    read = rests_read(start, months)
    day = _when(BANK_RATE_CHECKED_ON)
    if since_bps is None:
        known = compound_interest_at_rates_paise(principal_paise, [charged_rate_bps(b) or 0 for b in rest_bank_rates(start, months)])
        return None, None, (
            f" The RBI's notices were last read here on {day}, and {months - read} of these {months} monthly rest(s) ended after that "
            "day, so the charge waits for the Bank Rate since then."
            + (f" For the {read} before it the interest is {rupee_text(known)}." if read else ""))
    held = [c.bank_rate_bps for c in rates_in_force(start, charged_until) or []] if read else []
    if not [b for b in held if b != since_bps]:
        return int(since_bps), RATE_FROM_RBI_NOTICES if read else RATE_RECORDED, (
            f" Bank Rate {_pct(since_bps)}, the one recorded here for the days after {day}"
            + (" and the one the RBI's notices give before it." if read else "."))
    return None, RATE_FROM_RBI_NOTICES, (
        f" The Bank Rate is the one in the RBI's notices to {day}, and the {_pct(since_bps)} recorded here after it, and "
        f"{EACH_REST_AT_ITS_OWN_RATE}.")


def _bank_rate_for(typed_bps: Optional[int], start: date, charged_until: date,
                   months: int, since_bps: Optional[int] = None, principal_paise: int = 0) -> tuple[Optional[int], Optional[str], str]:
    """The Bank Rate one amount is charged at, where it came from, and the sentence its reason carries.

    A typed rate answers every amount. Otherwise the table answers where one rate covers the charged period (with no rest
    fallen due, any rate does, since nothing is charged), and nothing answers where the period starts before the table or the
    RBI changed the rate during it, because section 16 does not say which rate governs (POST-C-221).
    """
    if typed_bps is not None:
        return int(typed_bps), RATE_RECORDED, ""
    in_force = rates_in_force(start, charged_until)
    if months == 0:
        return (in_force[0].bank_rate_bps, RATE_FROM_RBI_NOTICES, "") if in_force else (None, None, "")
    if in_force is None:
        return None, None, (f" No Bank Rate is held for a period starting {_when(start)}: the table starts on "
                            f"{_when(BANK_RATE_HISTORY[0].effective_from)}. Record the rate to use.")
    if rests_read(start, months) < months:
        return _rate_since(start, charged_until, months, since_bps, principal_paise)
    if len(in_force) > 1:
        changes = ", ".join(f"{_pct(c.bank_rate_bps)} from {_when(max(c.effective_from, start))}" for c in in_force)
        return None, RATE_FROM_RBI_NOTICES, (
            f" The RBI changed the Bank Rate during this period ({changes}), so {EACH_REST_AT_ITS_OWN_RATE}. "
            f"A rate you record replaces it.")
    only = in_force[0]
    return only.bank_rate_bps, RATE_FROM_RBI_NOTICES, (
        f" Bank Rate {_pct(only.bank_rate_bps)}, in force from {_when(only.effective_from)} ({only.notice}).")


def _charge(principal_paise: int, start: date, months: int, bank: Optional[int],
            source: Optional[str], since_bps: Optional[int] = None) -> tuple[Optional[int], list[int]]:
    """One amount's charge and the Bank Rates it used rest by rest. No rest fallen due charges nothing, whatever the rate; a
    period across a rate change (bank None from the table) is charged rest by rest; no rate at all is None."""
    if months == 0:
        return 0, []
    if bank is None and source == RATE_FROM_RBI_NOTICES:
        per_rest = rest_bank_rates(start, months, since_bps)
        return compound_interest_at_rates_paise(principal_paise, [charged_rate_bps(b) or 0 for b in per_rest]), per_rest
    if bank is None:
        return None, []
    return compound_interest_paise(principal_paise, charged_rate_bps(bank) or 0, months), []


def _with_no_start(a, bank_rate_bps: Optional[int]) -> InterestOnOneAmount:
    """An amount whose appointed day is not known: its clock has no start, so it has no charge."""
    return InterestOnOneAmount(
        bill_id=a.bill_id, bill_no=a.bill_no, vendor_name=a.vendor_name,
        principal_paise=a.principal_paise, from_date=None, to_date=None,
        months=0, part_days=0, annual_rate_bps=charged_rate_bps(bank_rate_bps),
        interest_paise=None, still_running=False,
        reason="No appointed day recorded — MSMED §16 has no start date.",
        bank_rate_bps=bank_rate_bps, rate_source=RATE_RECORDED if bank_rate_bps is not None else None)


def _why(start: date, months: int, part_days: int, still_running: bool, rate_note: str) -> str:
    """What was charged for, in the words of the line."""
    if months == 0:
        return (f"{part_days} day(s) past the appointed day. No monthly "
                f"rest has fallen due, so nothing is charged here for these days; "
                f"§16 does not say how the days short of a month are charged.")
    return (f"{months} monthly rest(s) since {day_text(start)}"
            + (f", plus {part_days} day(s) of a rest not yet due, which are not charged here" if part_days else "")
            + ("; still accruing." if still_running else ".") + rate_note)


def compute(amounts, *, financial_year: str, bank_rate_bps: Optional[int] = None,
            as_at: Optional[date] = None, bank_rate_since_bps: Optional[int] = None) -> MsmedInterestResult:
    """What §16 charges on each late principal, or why it cannot be said.

    A RATE THE CA TYPED WINS for every amount. With none, each amount takes the RBI Bank Rate from
    `BANK_RATE_HISTORY` rest by rest. It is left uncharged, with the reason, where the period starts before the table does, or
    where a rest ends after the day the notices were last read and `bank_rate_since_bps`, the rate the CA records for the days
    since, was not given (POST-A-998).

    A REFUSED RATE STILL PRODUCES THE WORKING. Every amount comes back with its dates and its month count and a NULL
    charge, because "which bills are accruing interest and since when" is useful before anybody looks up a rate, and a
    screen that shows nothing until a figure is recorded teaches the CA the feature is broken. A total with any amount
    uncharged for want of a rate is NULL, never the sum of the others.
    """
    typed = bank_rate_bps is not None
    today = as_at or ist_today()

    rows: list[InterestOnOneAmount] = []
    gaps: list[str] = []
    total: Optional[int] = 0
    rate_unknown = False
    used_table = False
    waits_since = False
    before_the_table = False
    rates_used: set[int] = set()

    for a in amounts:
        if a.due_by is None:
            gaps.append(
                f"{a.vendor_name} — {a.bill_no or a.bill_id}: no appointed day "
                f"could be computed, so §16's clock has no start. The charge is "
                f"not stated rather than run from the bill date.")
            rows.append(_with_no_start(a, bank_rate_bps))
            continue

        # "from the date immediately following" — §16's own words, so the day
        # the payment became late is not itself a day of delay.
        start = _add_days(a.due_by, 1)
        end = a.settled_on or today
        still_running = a.settled_on is None
        months, part_days = whole_months_between(start, end)
        charged_until = _add_months(start, months) if months else start

        bank, source, rate_note = _bank_rate_for(bank_rate_bps, start, charged_until, months, bank_rate_since_bps, a.principal_paise)
        if source == RATE_FROM_RBI_NOTICES and months:
            used_table = True
        unread = not typed and rests_read(start, months) < months and rates_in_force(start, charged_until) is not None
        waits_since = waits_since or unread
        rate = charged_rate_bps(bank)
        charge, per_rest = _charge(a.principal_paise, start, months, bank, source, bank_rate_since_bps)
        rates_used.update(per_rest)
        if charge is None:
            rate_unknown = True
            before_the_table = before_the_table or not unread
            if rate_note:
                gaps.append(f"{a.vendor_name} — {a.bill_no or a.bill_id}:{rate_note}")
        elif months and bank is not None:
            rates_used.add(bank)
        if total is not None and charge is not None:
            total += charge

        reason = _why(start, months, part_days, still_running, rate_note)
        rows.append(InterestOnOneAmount(
            bill_id=a.bill_id, bill_no=a.bill_no, vendor_name=a.vendor_name,
            principal_paise=a.principal_paise,
            from_date=start.isoformat(), to_date=end.isoformat(),
            months=months, part_days=part_days, annual_rate_bps=rate,
            interest_paise=charge, still_running=still_running, reason=reason,
            bank_rate_bps=bank, rate_source=source))

    if rate_unknown:
        total = None
    caveats = [SECTION_23_DISALLOWS_IT, SECTION_22_DISCLOSURE, NOTHING_IS_POSTED]
    if any(r.part_days for r in rows):
        caveats.insert(0, PART_OF_A_MONTH_IS_NOT_CHARGED)
    if used_table:
        caveats.insert(0, BANK_RATE_FROM_THE_RBI)
    if waits_since and bank_rate_since_bps is not None:
        caveats.insert(1 if used_table else 0, BANK_RATE_SINCE_IS_RECORDED)
    if before_the_table and not typed:
        gaps.insert(0, BANK_RATE_IS_NOT_HELD)
    if waits_since and bank_rate_since_bps is None:
        gaps.insert(0, BANK_RATE_SINCE_IS_NOT_READ)

    summary_rate: Optional[int] = None
    if bank_rate_bps is not None:
        summary_rate, source = int(bank_rate_bps), RATE_RECORDED
    else:
        source = RATE_FROM_RBI_NOTICES if used_table else RATE_RECORDED if rates_used else None
    charged = charged_rate_bps(summary_rate) if typed else (
        charged_rate_bps(next(iter(rates_used))) if len(rates_used) == 1 and not rate_unknown else None)

    return MsmedInterestResult(
        financial_year=financial_year,
        as_at=today.isoformat(),
        bank_rate_bps=summary_rate,
        charged_rate_bps=charged,
        interest_paise=total,
        amounts=tuple(rows),
        gaps=tuple(gaps),
        caveats=tuple(caveats),
        bank_rate_source=source,
        bank_rate_asked_since=BANK_RATE_CHECKED_ON.isoformat() if waits_since else None,
    )


def _add_days(d: date, n: int) -> date:
    from datetime import timedelta
    return d + timedelta(days=n)
