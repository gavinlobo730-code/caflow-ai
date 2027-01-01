"""What being late with a GST return costs — §50 interest and the §47 late fee.

GST-21. For any late GSTR-3B the product prepares, Table 5.1 came out as zeros
(`gstr3b_computer` hardcoded `intr_ltfee`) and `services/filing_demo/gstr3b.py`
said plainly in its own text that "PracticeSync does not compute §50 interest
or §47 late fee". The CA worked both out by hand. ClearTax, IRIS and Tally all
show them before filing.

WHAT IS COMPUTED HERE AND WHAT IS REFUSED

The INTEREST is computed. The Act sets a ceiling and Notification 13/2017-
Central Tax the rate: 18% under §50(1) ("not exceeding eighteen per cent"), and
18% under §50(3) too ("not exceeding twenty-four per cent"), because section 116
of the Finance Act 2022 rewrote the notification's 24 as 18 from 1 July 2017 —
and the rule that decides the BASE is textual rather than numeric.

The LATE FEE is computed where its notified figures are held and REFUSED, with
a NAMED GAP, where they are not. §47(1) sets a statutory ₹100 per day per Act
capped at ₹5,000, but no registered person has paid that since 2018. GSTR-1 and
GSTR-3B are held for every financial year in `LATE_FEE_RATES` (FY 2017-18 to
2026-27): Notifications 4/2018 and 76/2018 reduced the per-day figure and set
no cap, and 19/2021 and 20/2021 capped it by turnover band from the June 2021
tax period. GSTR-9's §47(2) fee is `_annual_late_fee`, from FY 2022-23
(Notification 7/2023, with its 2023 amnesty window for the years before). Every
held rate is `verified=True`, which is a claim about PROVENANCE: the
notifications were read on 18-09-2026 (`docs/compliance/sources/
gst-notifications/README.md`), and each figure is pinned exactly by a test. What
still returns the named gap is any other return (GSTR-6 and GSTR-9C have no fee
entered here), CMP-08 (no fee found: `CMP08_LATE_FEE_NOTE`), a GSTR-1
or GSTR-3B year the table does not hold, and a GSTR-9 year before FY 2022-23
outside the amnesty window;
its sentence is built from the table's own range, so it cannot go on naming one
the table no longer has. A late fee written from memory is a number a CA would
pay, which is why the statutory ₹100 and ₹5,000 are never a fallback. The same
shape as the state professional-tax slabs and the ESIC reason codes: a person
adds a year once, having read what was notified for it.

RULE 88B IS THE PART THAT IS EASY TO GET WRONG, AND IT IS THE EXPENSIVE ONE

Interest under §50(1) is NOT charged on the gross output tax. Rule 88B(1) — the
proviso inserted by the Finance Act 2021 and made retrospective to 01-07-2017
by the Finance Act 2022 — charges it only on "that portion of the tax which is
paid by debiting the electronic cash ledger", where the supplies are declared
in a return furnished AFTER the due date and before any §73/§74 proceeding
begins. A taxpayer with enough credit in the ledger to cover the whole
liability owes NO interest on it however late the return is. Charging on the
gross would routinely demand several times what is due.

Rule 88B(2) is the other case — tax NOT declared in that return, found later —
and there the charge is on the whole tax from the date it fell due.

§50(3) with Rule 88B(3) is narrower still: 18% on input tax credit "wrongly
availed AND UTILISED", from the date of utilisation. Credit availed and never
utilised carries nothing, and this module refuses to guess the utilised portion
rather than charging the availed one.

TWO CONVENTIONS, BOTH STATED RATHER THAN ASSUMED

  • DAYS, not months. §50 charges "for the period for which the tax remains
    unpaid", and the portal counts days: due 20 July, paid 21 July is one day.
    That is `(paid - due).days`, and it is NOT the §201(1A) "month or part of a
    month" arithmetic — see domain/tds/interest.py, where getting it in months
    would be thirty times wrong in the other direction.
  • ROUNDED UP to the paise. Interest is a sum the taxpayer OWES, so
    understating it leaves them short and a residual demand follows; the ESI
    contribution rounds up for the same reason (see CLAUDE.md), while the GST
    discount floors because there understating the DISCOUNT cannot
    under-declare tax. Each takes the direction that is safe for whoever
    carries the liability.

⚠️ TWO THINGS ARE NOT CONFIRMED BY A TEXT AND BOTH FAIL GENEROUS

  • The divisor is 365 even in a leap year, which is what the portal's own
    formula uses; if a leap year should divide by 366 this OVER-states by
    0.27%, which is the safe direction.
  • For the months of February 2020 to May 2021 the due date used is the rule's
    own. Whether another notification moved the GSTR-3B date of one of those
    months is not read here, and a later date would lower the charge.

THE WAIVERS, CAPS AND CONCESSIONAL RATES OF 2017 TO 2022 ARE APPLIED (POST-A-763)
    `domain/gst/late_relief` holds each one from its notification. Where one
    turns on a turnover or a State nobody recorded, the figure is worked for
    every class the client can be in and the LARGEST is shown, with the missing
    fact named.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Optional

from domain.compliance_engine import gst_state_category
from domain.day_text import day_text
from domain.gst import late_relief
from domain.money_sentence import rupee_whole_text

# §50(1), notified at 18% per annum by Notification 13/2017-Central Tax.
SECTION_50_1_RATE_BPS = 1800
# §50(3) as substituted by the Finance Act 2022 charges interest on input tax
# credit "wrongly availed and utilised" at "such rate not exceeding twenty-four
# per cent as may be notified". The CEILING is in the Act and is held here.
SECTION_50_3_CEILING_BPS = 2400
#
# THE NOTIFIED RATE IS 18% FROM 1 JULY 2017, AND THE ACT ITSELF SET IT. This is
# the fourth statement of the rate in this module, and the documents behind it
# are stored (docs/compliance/sources/gst-notifications/):
#
#   * **Notification 13/2017-Central Tax** (G.S.R. 661(E), 28-06-2017), made
#     under "sub-sections (1) and (3) of section 50", fixed 24 against serial
#     number 2, the §50(3) row.
#   * **Finance Act 2022 s.111** substituted §50(3) from 01-07-2017 and
#     delegates the rate with a ceiling: "not exceeding twenty-four per cent.
#     as may be notified". Notification 9/2022-Central Tax commenced it.
#   * **Finance Act 2022 s.116(1) with the Sixth Schedule** then amended the
#     NOTIFICATION: G.S.R. 661(E) "shall stand amended and shall be deemed to
#     have been amended retrospectively", "against serial number 2, in column
#     (3), for the figures "24", the figures "18" shall be substituted", with
#     effect from 1st July, 2017. Section 1(2) leaves only "sections 100 to
#     114" to a notified date, so s.116 was in force on assent, 30-03-2022, and
#     needed no notification.
#   * **CBIC's own text of 13/2017** "as amended up to 30.03.2022" prints [18]
#     against sub-section (3) of section 50.
#
# WHY IT WAS WRONG BEFORE, because the reading that failed was a careful one.
# On 18-09-2026 the module moved from 18% to 24% after s.111, 9/2022-CT and
# 13/2017-CT were read. s.116 was then struck out as a false link because
# 9/2022-CT does not commence it. That is true and beside the point: a section
# outside 100 to 114 never waited for a notification. And CBIC's amendment
# history for 13/2017 lists amending NOTIFICATIONS, so an amendment made by the
# Act itself is not on it. An amendment history that shows nothing is not proof
# that nothing changed. (No screen or return used the 24: nothing calls
# `interest_on_wrongly_availed_credit` yet outside the tests.)
#
# The constant stays `Optional` so a later notification can move it or a later
# reader can withdraw it to a refusal, and a test exercises the refusal branch.
SECTION_50_3_NOTIFIED_RATE_BPS: Optional[int] = 1800
#: Where the 18% comes from, carried on every answer that uses it.
SECTION_50_3_RATE_SOURCE = (
    "Section 50(3), as substituted by s.111 of the Finance Act 2022 from "
    "01-07-2017, delegates the rate: 'at such rate not exceeding twenty-four "
    "per cent. as may be notified'. Notification 13/2017-Central Tax "
    "(28-06-2017) fixed 24 per cent, and s.116 of the Finance Act 2022 with "
    "its Sixth Schedule replaced that 24 with 18 with effect from 1 July 2017, "
    "so 18 per cent applies to every period."
)
#: Read off the Gazette text of the Finance Act 2022 (ss.1(2), 111 and 116 and
#: the Sixth Schedule), Notification 13/2017-CT and CBIC's amended text of it.
#: True means PROVENANCE: the primary documents were read.
SECTION_50_3_RATE_VERIFIED = True
GAP_SECTION_50_3_RATE_NOT_HELD = "gst_section_50_3_rate_not_held"
# The portal's own divisor. See the leap-year caveat in the module docstring.
DAYS_IN_YEAR = 365

GAP_NO_LATE_FEE_FOUND_FOR_CMP08 = "no_late_fee_found_for_cmp08"
#: POST-A-765. s.47(1) charges "the details of outward ... supplies required under section 37" and "returns required under section 39
#: or section 45 or section 52"; Rule 62(1)(i) makes CMP-08 a STATEMENT of the payment of self-assessed tax and (ii) makes GSTR-4 the
#: return. CBIC's search of notification titles found none naming CMP-08 (the owner, 19-12-2026). Interest under s.50(1) is separate.
CMP08_LATE_FEE_NOTE = (
    "No late fee is shown for FORM GST CMP-08. It is the quarterly statement of tax paid (Rule 62(1)(i)); section 47(1) charges a "
    "late fee on returns, and the composition return is GSTR-4. A search of CBIC's notification titles on 19 December 2026 found "
    "none that names CMP-08. Interest on tax paid late is a separate charge under section 50(1)."
)
GAP_LATE_FEE_RATES_NOT_HELD = "gst_late_fee_rates_not_held"


def _rupees(paise: int) -> str:
    return rupee_whole_text(paise)


def _ceil_div(numerator: int, denominator: int) -> int:
    """Integer division rounding UP — see the module docstring on direction."""
    if denominator == 0:
        return 0
    return -(-numerator // denominator)


def days_late(due: date, paid: date) -> int:
    """Whole days of delay, never negative.

    `(paid - due).days`, which is what the portal counts: due 20 July and paid
    21 July is one day. Both are `date` objects, so there is no instant to be
    read back in the wrong zone — the trap the frontend's own day-count guard
    exists for.
    """
    return max(0, (paid - due).days)


@dataclass(frozen=True)
class InterestCharge:
    """One §50 charge, with the working a CA can check."""
    section: str
    base_paise: int
    rate_bps: int
    days: int
    #: None where it is one of several figures by a fact nobody recorded; `gap` then says which fact (POST-A-998).
    interest_paise: Optional[int]
    basis: str
    caveats: list[str] = field(default_factory=list)
    #: The days split by the rate each was charged at, where a notification charged less for part of the delay (POST-A-763);
    #: empty where one rate ran throughout. `rate_bps` stays the ordinary rate.
    steps: tuple[dict, ...] = ()
    gap: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "section": self.section,
            "base_paise": self.base_paise,
            "rate_bps": self.rate_bps,
            "days": self.days,
            "interest_paise": self.interest_paise,
            "basis": self.basis,
            "caveats": self.caveats,
            "steps": list(self.steps),
            "gap": self.gap,
        }


def _charge(*, section: str, base_paise: int, rate_bps: int, days: int,
            basis: str, caveats: list[str]) -> InterestCharge:
    base = max(0, int(base_paise or 0))
    interest = _ceil_div(base * rate_bps * days, 10_000 * DAYS_IN_YEAR)
    return InterestCharge(section=section, base_paise=base, rate_bps=rate_bps,
                          days=days, interest_paise=interest, basis=basis,
                          caveats=caveats)


#: Rule 88B(1)'s proviso was inserted by Notification 12/2024-Central Tax, rule 15, in force from its publication on 10-07-2024. The rule
#: turns on what happens "while filing the said return", so it is asked of the filing date.
CASH_LEDGER_PROVISO_FROM = date(2024, 7, 10)


def _facts_it_turns_on(figures: "dict[tuple, int]", turnover_paise: Optional[int], state_code: Optional[str]) -> str:
    """The unrecorded facts that change the answer, in words. `figures` is keyed (turnover class, State category): a fact is named only
    where the figure moves with it, so a CA is not sent to record something the answer does not turn on."""
    sizes, states = {k[0] for k in figures}, {k[1] for k in figures}
    by_size = turnover_paise is None and any(len({figures[z, c] for z in sizes}) > 1 for c in states)
    by_state = gst_state_category(state_code) is None and any(len({figures[z, c] for c in states}) > 1 for z in sizes)
    return " and ".join(w for w, turns in ((PRECEDING_TURNOVER, by_size), (THE_STATE, by_state)) if turns)


INTEREST_NOTIFICATION = late_relief.INTEREST
PRECEDING_TURNOVER = "the client's aggregate turnover of the year before, which is not recorded on its GST settings"
THE_STATE = "the registration's State, which is not recorded"


def _stepped(base_paise: int, due: date, paid: date, steps: "list[late_relief.RateStep]") -> tuple[int, tuple[dict, ...]]:
    """(interest rounded up, the days at each rate): the concessional steps from the due date, then 18% for what is left."""
    owed, out, day = 0, [], due
    for step in [*steps, late_relief.RateStep(paid, SECTION_50_1_RATE_BPS)]:
        end = min(step.until, paid)
        days = (end - day).days
        if days <= 0:
            continue
        owed += base_paise * step.rate_bps * days
        out.append({"from": (day + timedelta(days=1)).isoformat(), "to": end.isoformat(), "days": days, "rate_bps": step.rate_bps})
        day = end
    return _ceil_div(owed, 10_000 * DAYS_IN_YEAR), tuple(out)


def interest_on_late_return(
    *,
    due_date: date,
    filed_on: date,
    cash_payable_paise: int,
    period_start: Optional[date] = None,
    quarterly: bool = False,
    preceding_turnover_paise: Optional[int] = None,
    state_code: Optional[str] = None,
    lying_in_cash_ledger_paise: int = 0,
) -> InterestCharge:
    """§50(1) with Rule 88B(1) — on the CASH portion only.

    `cash_payable_paise` is what `gstr3b_computer` already computes as the
    challan figure: output tax less the credit the ledger can lawfully spend on
    it, plus reverse-charge tax, which §2(82) excludes from "output tax" so
    §49(4) can never pay it from credit. Passing the GROSS output tax here
    would charge interest a taxpayer with sufficient credit does not owe at
    all, which is the whole point of the proviso.

    `period_start` (the first month of the return's period) is what finds a
    concessional rate; without it 18% runs throughout, as it does for every
    period no notification covers. `preceding_turnover_paise` and `state_code`
    choose the class; see `late_relief.possible_classes` for one that is None.

    `lying_in_cash_ledger_paise` is what this head's tax was paid FROM that was already in the electronic cash ledger on the due date and
    stayed there until the return was filed: Rule 88B(1)'s proviso (Notification 12/2024-CT) leaves it out of the charge. It is a fact of
    the portal's ledger, which nothing here reads, so it is the CA's figure or nothing (POST-A-599).
    """
    days = days_late(due_date, filed_on)
    base = max(0, int(cash_payable_paise or 0))
    left_out = min(base, max(0, int(lying_in_cash_ledger_paise or 0))) if filed_on >= CASH_LEDGER_PROVISO_FROM else 0
    base -= left_out
    caveats: list[str] = []
    basis = (
        "Section 50(1) with Rule 88B(1): where the supplies are declared in "
        "a return furnished after the due date, interest runs only on the "
        "portion of tax paid by debiting the electronic CASH ledger — not "
        "on the gross output tax. 18% per annum, notified by Notification "
        "13/2017-Central Tax."
    )
    if left_out:
        basis += (f" {rupee_whole_text(left_out)} is left out: it was in the electronic cash ledger from the due date until the return was "
                  "filed (the proviso to Rule 88B(1), Notification 12/2024-Central Tax).")
    if days and period_start is not None:
        worked = {}
        for payer in late_relief.possible_classes(preceding_turnover_paise, state_code):
            steps, source = late_relief.interest_steps(period_start=period_start, quarterly=quarterly, due_date=due_date, payer=payer)
            worked[payer.small, payer.category] = (*_stepped(base, due_date, filed_on, steps), source)
        figures = {k: w[0] for k, w in worked.items()}
        if len(set(figures.values())) > 1:
            # One of several figures is not a figure (POST-A-998). The largest was shown until then.
            return InterestCharge(
                section="50(1)", base_paise=base, rate_bps=SECTION_50_1_RATE_BPS, days=days, interest_paise=None, basis=basis,
                gap=(f"The interest is between {_rupees(min(figures.values()))} and {_rupees(max(figures.values()))}: {INTEREST_NOTIFICATION} charged a lower rate "
                     f"for part of this delay by {_facts_it_turns_on(figures, preceding_turnover_paise, state_code)}. Record it and work the return again."))
        if any(source for *_x, source in worked.values()):
            interest, split, source = max(worked.values(), key=lambda w: bool(w[2]))
            if source:
                basis += f" {source} charged less for part of this delay, and the days are split by the rate each bears."
            caveats.append(
                "The due date used is the rule's own. Whether another notification moved the GSTR-3B date of this month is not read here; a "
                "later date would lower the interest.")
            return InterestCharge(section="50(1)", base_paise=base, rate_bps=SECTION_50_1_RATE_BPS, days=days, interest_paise=interest,
                                  basis=basis, caveats=caveats, steps=split if len(split) > 1 or split[0]["rate_bps"] != SECTION_50_1_RATE_BPS else ())
    return _charge(section="50(1)", base_paise=base, rate_bps=SECTION_50_1_RATE_BPS, days=days, caveats=caveats, basis=basis)


def what_this_interest_does_not_read(filed_on: date, *, cash_ledger_given: bool) -> list[str]:
    """The two facts that make the portal's own Table 5.1 differ from a figure worked from the books, in words (POST-A-599)."""
    out = []
    if not cash_ledger_given and filed_on >= CASH_LEDGER_PROVISO_FROM:
        out.append("Money that was in the electronic cash ledger on the due date and stayed there until the return was filed bears no interest "
                   "(the proviso to Rule 88B(1)). That ledger is on the portal and is not read here, so none is allowed for: enter it to take it "
                   "out of the charge.")
    out.append("The interest is on this period's own supplies. The portal charges a supply of an EARLIER period declared in this return on its "
               "whole tax and not only the cash part, from the day that period's tax was due (Rule 88B(2); the portal's own FAQs on Form GSTR-3B). "
               "No such supply is in a return built from the books, because each document is in the period of its own date.")
    return out


def interest_on_undeclared_tax(
    *,
    due_date: date,
    paid_on: date,
    tax_paise: int,
) -> InterestCharge:
    """§50(1) with Rule 88B(2) — the OTHER case, and the base is the whole tax.

    Rule 88B(1)'s cash-only relief reaches tax DECLARED in a return furnished
    late. Tax that was never declared and comes out of a §73/§74 proceeding
    gets no such relief: interest runs on the total, from the date it fell due.
    A caller that used the cash figure here would understate the charge.
    """
    return _charge(
        section="50(1)", base_paise=tax_paise,
        rate_bps=SECTION_50_1_RATE_BPS, days=days_late(due_date, paid_on),
        caveats=[],
        basis=(
            "Section 50(1) with Rule 88B(2): tax not declared in the return for "
            "the period bears interest on the WHOLE amount from the date it "
            "was due, with none of the cash-ledger relief a late-but-declared "
            "liability gets. 18% per annum."
        ),
    )


#: Notification 19/2022-Central Tax substituted the whole of Rule 37 with
#: effect from 01-10-2022, and sub-rule (3) — which stated the interest clock —
#: did not survive the substitution.
RULE_37_SUBSTITUTED_FROM = date(2022, 10, 1)

RULE_37_CLOCK_NOT_STATED = (
    "⚠️ No source settles when Rule 37 interest starts, so two figures are shown and neither is chosen. Until Notification "
    "19/2022-Central Tax substituted the rule from 01-10-2022, sub-rule (3) ran it \"from the date of availing credit\"; the "
    "rule now says only \"along with interest payable thereon under section 50\", attached to a reversal made in the GSTR-3B "
    "for the period after the 180 days. The Delhi High Court sent the question back undecided (Om Shankar Metal v. Assistant "
    "Commissioner, 09-10-2026), and officers have charged it from the invoice date. Three readings are argued: from the date "
    "the credit was taken in a GSTR-3B (not recorded here, so not worked out); from the day after the due date of the return "
    "the reversal belongs in (worked out for a monthly filer); and, if section 50(3) applies, from the date the credit was "
    "utilised (the GST Council's 47th-meeting agenda; not worked out). The figure from the invoice date is shown because it "
    "is what an officer has demanded. The RATE is 18% under section 50(1) on the first two readings."
)

#: The clock text of each figure Rule 37's report gives (POST-A-726 (8), POST-A-728 (3)).
RULE_37_FROM_INVOICE_DATE = ("from the invoice date, which is how officers have charged it; no text anchors it, and the date "
                             "the credit was taken in a GSTR-3B is not recorded here")
RULE_37_FROM_REVERSAL_DUE_DATE = "from the day after the due date of the return Rule 37(1) puts the reversal in"


def interest_on_rule_37_reversal(
    *,
    reversal_paise: int,
    from_date: date,
    to_date: date,
    clock: str,
) -> InterestCharge:
    """§50(1) on a Rule 37 reversal, over a window the CALLER states.

    CGST Rule 37(1) with the second proviso to §16(2): where the recipient
    fails to pay the supplier within 180 days, they "shall pay an amount equal
    to the input tax credit availed in respect of such supply along with
    interest payable thereon under section 50".

    The rate is §50(1)'s 18% and that part is settled: §50(3) charges credit
    "wrongly availed AND UTILISED", and Rule 37 credit was validly availed —
    what changed is that the consideration went unpaid. The PERIOD is the open
    question, which is why this function takes it rather than deciding it; the
    caller shows both readings and names the substitution.
    """
    return _charge(
        section="50(1)", base_paise=reversal_paise,
        rate_bps=SECTION_50_1_RATE_BPS,
        days=days_late(from_date, to_date), caveats=[],
        basis=(
            f"Section 50(1) at 18% per annum (Notification 13/2017-Central "
            f"Tax), on the credit CGST Rule 37(1) requires to be paid back, "
            f"run {clock}."
        ),
    )


def interest_on_rule_37a_unreversed(*, credit_paise: int, deadline: date, to_date: date) -> InterestCharge:
    """Section 50(1) on a Rule 37A credit not reversed by its deadline (30 November after the year of availment), from the day after
    the deadline to `to_date` (POST-A-726 (10)).

    The proviso to Rule 37A(1) makes the unreversed amount "payable by the said person along with interest thereon under section 50"
    and states no start; the GST Council's Law Committee recorded that "the interest liability arises only if reversal is done after"
    30 November (48th meeting agenda, para 3.2(iv); minutes para 8.6.6), persuasive and named by the caller
    (`domain/gst/rule_37a.INTEREST_FROM_1_DECEMBER`). The rate is section 50(1)'s 18%, for the reason given for Rule 37 above."""
    return _charge(
        section="50(1)", base_paise=credit_paise, rate_bps=SECTION_50_1_RATE_BPS,
        days=days_late(deadline, to_date), caveats=[],
        basis=("Section 50(1) at 18% per annum (Notification 13/2017-Central Tax), on the credit CGST Rule 37A requires to be paid "
               "back, from the day after the 30 November deadline."),
    )


def interest_on_rule_42_true_up(*, further_reversal_paise: int, financial_year_end: date, paid_on: date) -> InterestCharge:
    """Section 50(1) on the further reversal Rule 42(2)(a) asks for after the year (POST-B-093).

    The rule states the period itself, unlike Rule 37 after its substitution: interest at the rate in section 50(1) "for the period
    starting from the first day of April of the succeeding financial year till the date of payment". So the days are counted from the day
    after `financial_year_end` (31 March) to `paid_on`, the same count `days_late` makes from a due date. Read from the CGST Rules as
    consolidated to 26-12-2022 (`docs/compliance/sources/gst-notifications/`); the 18% is Notification 13/2017-Central Tax, as for every
    other section 50(1) charge in this module.
    """
    return _charge(
        section="50(1)", base_paise=further_reversal_paise, rate_bps=SECTION_50_1_RATE_BPS,
        days=days_late(financial_year_end, paid_on), caveats=[],
        basis=("Section 50(1) at 18% per annum (Notification 13/2017-Central Tax), on the further reversal CGST Rule 42(2)(a) requires, "
               "from 1 April of the next financial year to the date of payment."),
    )


def interest_on_wrongly_availed_credit(
    *,
    utilised_on: Optional[date],
    reversed_on: Optional[date],
    utilised_paise: Optional[int],
    availed_paise: int = 0,
) -> InterestCharge | dict:
    """§50(3) with Rule 88B(3) — on the credit UTILISED, never the availed.

    THE RATE IS 18%, READ OFF THE PRIMARY DOCUMENTS — see
    SECTION_50_3_NOTIFIED_RATE_BPS above for the four of them and for why this
    module said 24% for a while. Every charge carries the source as a caveat,
    because a reader who knows the sub-section's own ceiling, or the
    notification as first issued, expects 24%.

    ONE REFUSAL REMAINS, and it is about the FACTS rather than the rate. Credit
    wrongly availed and NEVER UTILISED bears no interest at all — Rule
    88B(3)'s explanation is about the balance in the electronic credit ledger
    falling below the wrongly availed amount — so substituting the availed
    figure would charge a taxpayer who owes nothing. That one is not lifted by
    any notification; it is what the sub-section charges.
    """
    if SECTION_50_3_NOTIFIED_RATE_BPS is None:
        # Unreachable today and deliberately kept: the constant is typed
        # Optional so a later reader who finds this rate superseded can set it
        # back to None and get a refusal rather than a wrong figure, which is
        # the behaviour this module had for good reason. A test exercises this
        # branch so it cannot rot.
        return {
            "refused": True,
            "section": "50(3)",
            "gap": GAP_SECTION_50_3_RATE_NOT_HELD,
            "ceiling_bps": SECTION_50_3_CEILING_BPS,
            "reason": (
                "The rate notified for §50(3) is not held in this product. "
                "The sub-section as substituted by the Finance Act 2022 s.111 "
                "delegates it — \"at such rate not exceeding twenty-four per "
                "cent. as may be notified\" — so the Act fixes a ceiling of "
                "24% and no rate. This is a sum paid over on the client's "
                "behalf, so no figure is guessed. Read the notification in "
                "force for the period and record it in "
                "SECTION_50_3_NOTIFIED_RATE_BPS."
            ),
        }
    missing = []
    if utilised_paise is None:
        missing.append("how much of the credit was actually utilised")
    if utilised_on is None:
        missing.append("the date it was utilised")
    if reversed_on is None:
        missing.append("the date it was reversed or paid back")
    if utilised_on is None or reversed_on is None or missing:
        return {
            "refused": True,
            "section": "50(3)",
            "reason": (
                "Section 50(3) charges interest on input tax credit wrongly availed "
                "AND UTILISED, from the date of utilisation to the date of "
                "reversal (Rule 88B(3)). Credit availed and never utilised "
                "bears no interest, so this is not computed from the availed "
                f"amount of {_rupees(availed_paise)}. Record " + ", ".join(missing) + "."
            ),
        }
    return _charge(
        section="50(3)", base_paise=int(utilised_paise or 0),
        rate_bps=SECTION_50_3_NOTIFIED_RATE_BPS,
        days=days_late(utilised_on, reversed_on),
        # The caveat travels ON the charge rather than living in a comment: a
        # CA is about to pay this over, and a bare percentage says nothing
        # about which of the two figures in play produced it.
        caveats=[
            f"The §50(3) rate of "
            f"{SECTION_50_3_NOTIFIED_RATE_BPS / 100:g}% is read off the "
            f"notification and the Gazette text of the Act. "
            f"{SECTION_50_3_RATE_SOURCE} The "
            f"{SECTION_50_3_CEILING_BPS / 100:g}% still printed in the "
            f"sub-section is its ceiling, not the rate."
        ],
        basis=(
            f"Section 50(3) with Rule 88B(3): "
            f"{SECTION_50_3_NOTIFIED_RATE_BPS / 100:g}% per annum on input tax "
            f"credit wrongly availed AND utilised, running from the date of "
            f"utilisation to the date of reversal or payment."
        ),
    )


# ── The late fee ─────────────────────────────────────────────────────────────
#
# HOW THIS TABLE CAME TO BE HELD, KEPT BECAUSE IT EXPLAINS ITS SHAPE. It was
# EMPTY and `late_fee` refused for every year, on a ground that was MEMORY: "a
# late fee written from memory is a number a CA would pay over". §47(1) is ₹100
# a day per Act capped at ₹5,000 and no registered person has paid that since
# 2018, so the statutory figure is four times what is notified.
#
# What changed is the evidence, not the caution. The 2021 figures were first
# stated on independent secondary sources that agreed with each other, with
# `verified=False` on every rate. The notifications themselves — 4/2018 and
# 76/2018, 19/2021 and 20/2021 (on the 43rd Council's recommendation) and 7/2023
# — were then read on 18-09-2026 (`docs/compliance/sources/gst-notifications/
# README.md` records what each settled), and every held rate is `verified=True`
# as a claim about PROVENANCE. Each number is still pinned exactly by a test,
# which is what makes a later silent edit visible, and every answer carries the
# source.
#
# WHY STATE THEM AT ALL, HAVING REFUSED. A CA who gets nothing computes the fee
# by hand from the same sources, with no caveat attached and no test pinning
# it. And the PORTAL is authoritative here in a way it is not for §50(3)
# interest — the fee is computed by GSTN at filing, so this figure is a
# planning estimate the CA checks against the portal, not a sum they pay over
# on this product's say-so.
#
# THE YEARS HELD. Notifications 4/2018 and 76/2018 govern FY 2017-18 to 2020-21
# with a per-day rate and no turnover bands; 19/2021 and 20/2021 govern FY
# 2021-22 onward with the banded ladder (April and May 2021 excepted, see
# `LATE_FEE_2021_LADDER_FIRST_MONTH`). A year outside the table still REFUSES
# rather than being charged at a rate that was not in force. The fork shape this
# codebase applies to the TDS vocabulary and the capital-gains rates.
@dataclass(frozen=True)
class TurnoverCap:
    """One band of Notification 19/2021's cap ladder.

    `upto_paise` is the band's upper bound, INCLUSIVE, and `None` means the
    band has no upper bound. Written as a ladder rather than as three named
    constants because the bands are the notification's own structure and a
    later one that moves a boundary should move a number here, not add a branch.
    """
    upto_paise: Optional[int]
    cap_paise: int


@dataclass(frozen=True)
class LateFeeRate:
    """What one day of delay costs, and where the ceiling is.

    Every figure is the COMBINED one (CGST + SGST), the way a portal shows it —
    §47 sets ₹100 a day capped at ₹5,000 under EACH Act, and every notification
    since has reduced both halves together.

    THE CAP DEPENDS ON THE TAXPAYER, THE PER-DAY RATE DOES NOT. That asymmetry
    is the whole reason this is not one number: ₹50 a day is charged to
    everyone, and the ceiling is ₹2,000, ₹5,000 or ₹10,000 by aggregate
    turnover. A nil return is its own rate AND its own cap, and is not banded.
    """
    per_day_paise: int
    nil_return_per_day_paise: int
    nil_cap_paise: int
    turnover_caps: tuple[TurnoverCap, ...]
    source: str
    #: A claim about PROVENANCE: True only for a rate whose notification was
    #: read (the held rates below, on 18-09-2026), False for one stated from
    #: anywhere else. Not a field anyone should set True without having read
    #: the notification itself.
    verified: bool = False

    def cap_for(self, aggregate_turnover_paise: int) -> int:
        """The ceiling for a taxpayer of this turnover."""
        for band in self.turnover_caps:
            if band.upto_paise is None or aggregate_turnover_paise <= band.upto_paise:
                return band.cap_paise
        return self.turnover_caps[-1].cap_paise

    def turnovers_to_try(self) -> tuple[int, ...]:
        """One turnover for every class a taxpayer whose own is not recorded can be in: each bound here and the Rs 5 crore the waivers of 2020
        and 2021 turn on, and one past the last. `late_fee` works the fee at each and gives it only where they agree."""
        bounds = sorted({b.upto_paise for b in self.turnover_caps if b.upto_paise is not None} | {late_relief.CRORE_5})
        return (*bounds, bounds[-1] + 1)


_CRORE = 1_00_00_000_00  # one crore rupees, in paise

#: Notifications 4/2018-CT (GSTR-1, 23-01-2018) and 76/2018-CT (GSTR-3B,
#: 31-12-2018). Both waive the fee above **₹25 a day** central tax, and above
#: **₹10 a day** for a nil return — the SAME per-day figures the 2021 ladder
#: kept. What 2021 ADDED was the turnover-banded ceiling and the ₹500 nil cap;
#: neither notification here sets any cap at all, so §47(1)'s own ₹5,000 under
#: each Act is the ceiling and applies to a nil return too.
#:
#: SO THE PER-DAY RATE HAS NEVER MOVED and only the CAP forked. Written as a
#: separate entry rather than as "the 2021 rate with a different cap" because
#: they are two notifications, and a later reader changing one must not move
#: the other.
_NOTIFIED_2018: dict[str, Any] = dict(
    per_day_paise=50_00,             # ₹25 CGST + ₹25 SGST
    nil_return_per_day_paise=20_00,  # ₹10 + ₹10
    nil_cap_paise=10_000_00,         # no nil cap was notified; §47(1)'s own
    turnover_caps=(
        TurnoverCap(upto_paise=None, cap_paise=10_000_00),
    ),
)

#: Notification 19/2021-CT (GSTR-3B) and 20/2021-CT (GSTR-1), from the June 2021
#: tax period. Identical ladders; both are held so neither is inferred from the
#: other.
_NOTIFIED_2021: dict[str, Any] = dict(
    per_day_paise=50_00,             # ₹25 CGST + ₹25 SGST
    nil_return_per_day_paise=20_00,  # ₹10 + ₹10
    nil_cap_paise=500_00,
    turnover_caps=(
        TurnoverCap(upto_paise=int(1.5 * _CRORE), cap_paise=2_000_00),
        TurnoverCap(upto_paise=5 * _CRORE,        cap_paise=5_000_00),
        TurnoverCap(upto_paise=None,              cap_paise=10_000_00),
    ),
)

_SOURCE_2018 = {
    "gstr1": (
        "Notification 4/2018-Central Tax (23-01-2018), read off the "
        "notification. It waives the §47 fee for GSTR-1 above ₹25 a day "
        "central tax, and above ₹10 a day where there are no outward supplies "
        "in the month or quarter. It notifies no cap, so §47(1)'s own applies."
    ),
    "gstr3b": (
        "Notification 76/2018-Central Tax (31-12-2018), read off the "
        "notification. It waives the §47 fee for GSTR-3B above ₹25 a day "
        "central tax, and above ₹10 a day where the central tax payable in the "
        "return is nil. It notifies no cap, so §47(1)'s own applies."
    ),
}

_SOURCE_2021 = {
    rt: (
        f"Notification {'19' if rt == 'gstr3b' else '20'}/2021-Central Tax "
        f"(01-06-2021), 43rd GST Council, read off the notification. It amends "
        f"Notification {'76/2018' if rt == 'gstr3b' else '4/2018'} and applies "
        f"from the tax period June 2021 or the quarter ending June 2021."
    )
    for rt in ("gstr3b", "gstr1")
}

#: The years each ladder governs. FY 2021-22 takes the 2021 ladder although
#: APRIL AND MAY 2021 BELONG TO THE EARLIER ONE — see `_ladder_for` and the
#: caveat it attaches; the notifications run from a TAX PERIOD and this table
#: is keyed on a financial year.
_FY_2018 = ("2017-18", "2018-19", "2019-20", "2020-21")
_FY_2021 = ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27")

LATE_FEE_RATES: dict[tuple[str, str], LateFeeRate] = {
    **{
        (rt, fy): LateFeeRate(**_NOTIFIED_2018, source=_SOURCE_2018[rt], verified=True)
        for rt in ("gstr3b", "gstr1") for fy in _FY_2018
    },
    **{
        (rt, fy): LateFeeRate(**_NOTIFIED_2021, source=_SOURCE_2021[rt], verified=True)
        for rt in ("gstr3b", "gstr1") for fy in _FY_2021
    },
}

# ── GSTR-4, GSTR-7 and GSTR-8 (POST-A-603), read 06-12-2026 off the notifications ──
#
# Fetched from the GST Council's site and kept in docs/compliance/sources/gst-notifications/.
# Figures doubled for the State mirror, as everywhere else in this module.
#
#   GSTR-4 (the composition dealer's annual return, furnished under s.39(2), so s.47(1)'s fee): Notification
#     73/2017-Central Tax waives the fee above Rs 25 a day, and above Rs 10 a day "where the total amount payable in
#     lieu of central tax in the said return is nil"; Notification 21/2021-Central Tax adds, "for financial year
#     2021-22 onwards", a waiver of the total above Rs 250 where the central tax payable is nil and above Rs 1,000
#     otherwise. The years before FY 2021-22 also fall under COVID-period provisos not read here, so they are not held.
#   GSTR-7 (tax deducted at source under s.51): Notification 23/2024-Central Tax (in force 01-11-2024, superseding
#     22/2021) waives, "for the month of June, 2021 onwards", the fee above Rs 25 a day, the total above Rs 1,000,
#     and the whole fee for a month in which the central tax deducted is nil. April and May 2021 are not covered.
#   GSTR-8 (tax collected at source under s.52): no waiver was found, so s.47(1)'s own Rs 100 a day under each Act
#     capped at Rs 5,000 under each Act applies (read on India Code on 30-11-2026). Collection began on 01-10-2018.
#     BUT s.47(1) NAMED SECTION 52 ONLY FROM 01-10-2022 (POST-A-732, read 24-12-2026): the Finance Act 2022 s.108(c)
#     inserted "or section 52" after "section 39 or section 45", and CBIC's consolidated Act dates it "w.e.f. 1st
#     October, 2022 vide Notification No. 18/2022 - CT" (docs/compliance/sources/gst-acts/ and
#     gst-notifications/finance-act-2022-gazette.txt). Until then the sub-section charged a fee on the details under
#     s.37 and the returns under ss.39 and 45, and on no statement under s.52. This table held the Rs 200 a day for
#     FY 2018-19 onwards, so a statement due before that day was charged a fee the Act did not then levy. It is held
#     from FY 2022-23 now and `late_fee` refuses a statement whose due date is before `SECTION_47_NAMES_SECTION_52_FROM`.
_SOURCE_GSTR4 = (
    "Notifications 73/2017-Central Tax (Rs 25 a day central tax, Rs 10 where the central tax payable is nil) and "
    "21/2021-Central Tax (from FY 2021-22, the total capped at Rs 1,000 central tax, Rs 250 where nil), read off the "
    "notifications."
)
_SOURCE_GSTR7 = (
    "Notification 23/2024-Central Tax (in force 01-11-2024, for the months from June 2021): Rs 25 a day central tax "
    "capped at Rs 1,000, and no fee for a month in which the central tax deducted is nil, read off the notification."
)
_SOURCE_GSTR8 = (
    "CGST Act s.47(1), which names the statement under section 52 from 1 October 2022 (Finance Act 2022 s.108): "
    "Rs 100 a day under each Act capped at Rs 5,000 under each Act. No notification reducing it "
    "for GSTR-8 was found; one issued later would lower this."
)
#: The day s.47(1) began to name section 52 (Finance Act 2022 s.108(c), in force by Notification 18/2022-Central Tax).
SECTION_47_NAMES_SECTION_52_FROM = date(2022, 10, 1)
GAP_SECTION_47_DID_NOT_NAME_SECTION_52 = "gst_section_47_did_not_name_section_52"
GSTR8_DUE_BEFORE_SECTION_47_NAMED_IT = (
    "No late fee is worked out for this GSTR-8. Section 47(1) of the CGST Act charges a late fee on the statement under "
    "section 52 only from 1 October 2022, when the Finance Act 2022 (s.108) added it to the sub-section, and this statement "
    "was due before that day. Whether a fee runs from 1 October 2022 on a statement that was already late then is not settled "
    "by any text held here, so none is assumed."
)
#   GSTR-5 (a non-resident taxable person's return, furnished under s.39(5), so s.47(1)'s fee): Notification 5/2018-Central Tax
#     (23-01-2018, POST-A-966) waives the fee above Rs 25 a day, and above Rs 10 a day "where the total amount of central tax payable in
#     the said return is nil". It notifies no cap, so s.47(1)'s own applies, and no notification changing it was found on 31-12-2026.
_SOURCE_GSTR5 = (
    "Notification 5/2018-Central Tax (23-01-2018), read off the notification: Rs 25 a day central tax, Rs 10 where the central tax payable in "
    "the return is nil. It notifies no cap, so section 47(1)'s own Rs 5,000 under each Act applies."
)
_FY_GSTR4 = ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27")
_FY_GSTR7 = _FY_2021
_FY_GSTR8 = _FY_2021[1:]  # from FY 2022-23: the first year holding a statement due on or after 1 October 2022
LATE_FEE_RATES.update({
    **{("gstr4", fy): LateFeeRate(per_day_paise=50_00, nil_return_per_day_paise=20_00, nil_cap_paise=500_00,
                                  turnover_caps=(TurnoverCap(upto_paise=None, cap_paise=2_000_00),),
                                  source=_SOURCE_GSTR4, verified=True) for fy in _FY_GSTR4},
    **{("gstr5", fy): LateFeeRate(per_day_paise=50_00, nil_return_per_day_paise=20_00, nil_cap_paise=10_000_00,
                                  turnover_caps=(TurnoverCap(upto_paise=None, cap_paise=10_000_00),),
                                  source=_SOURCE_GSTR5, verified=True) for fy in (*_FY_2018, *_FY_2021)},
    **{("gstr7", fy): LateFeeRate(per_day_paise=50_00, nil_return_per_day_paise=0, nil_cap_paise=0,
                                  turnover_caps=(TurnoverCap(upto_paise=None, cap_paise=2_000_00),),
                                  source=_SOURCE_GSTR7, verified=True) for fy in _FY_GSTR7},
    **{("gstr8", fy): LateFeeRate(per_day_paise=200_00, nil_return_per_day_paise=200_00, nil_cap_paise=10_000_00,
                                  turnover_caps=(TurnoverCap(upto_paise=None, cap_paise=10_000_00),),
                                  source=_SOURCE_GSTR8, verified=True) for fy in _FY_GSTR8},
})

#: The returns whose held figures start in the month of June 2021 within FY 2021-22, and what the two months before
#: it fall back to: GSTR-1 and GSTR-3B to the 2018 notifications, GSTR-7 to nothing held.
_JUNE_2021_RETURNS = ("gstr1", "gstr3b", "gstr7")

#: The first year ANY ladder is held for. Everything from here is computed;
#: GSTR-1 did not exist before July 2017 and neither did the fee.
LATE_FEE_FIRST_HELD_FY = "2017-18"

#: The first year the TURNOVER-BANDED ladder applies. Kept as its own constant
#: because it is the fork, and because April and May 2021 fall inside this FY
#: and outside the notification.
LATE_FEE_BANDED_FROM_FY = "2021-22"

#: The two months of FY 2021-22 the banded caps do NOT reach. 19/2021 and
#: 20/2021 run from the tax period JUNE 2021, and this table is keyed on a
#: financial year, so a caller who does not say which month gets no figure for
#: that year (POST-A-998); until then the banded cap was applied with a caveat.
LATE_FEE_2021_LADDER_FIRST_MONTH = (2021, 6)

# ── §47(2), the ANNUAL return, and why it is not the same shape ─────────────
#
# THE MONTHLY FEE IS CAPPED IN RUPEES AND THE ANNUAL ONE IS CAPPED IN PER CENT.
# That is the whole reason this is a second type rather than four more rows in
# LATE_FEE_RATES: Notification 7/2023-Central Tax caps the §44 fee at a
# PERCENTAGE OF TURNOVER, so the ceiling cannot be written down at all without
# a figure about the taxpayer, and a `cap_paise` field would have to hold a
# number that does not exist.
#
# AND IT NEEDS A DIFFERENT TURNOVER FROM THE ONE THAT PICKS THE BAND. The
# notification bands on "aggregate turnover ... in the relevant financial
# year" — CGST §2(6), PAN-level and all-India, which `client_gst_turnover`
# (migration 401) holds — and caps at a percentage of "turnover in the STATE
# or Union territory", which nothing here holds and which is a different figure
# for every registration a client has. So the band is resolved and the cap is
# NAMED as unappliable rather than computed off the wrong turnover, which would
# be a ceiling nobody owes.
GSTR9_FEE_FIRST_HELD_FY = "2022-23"


@dataclass(frozen=True)
class AnnualFeeBand:
    """One row of Notification 7/2023's table.

    `upto_aggregate_paise` is INCLUSIVE and `None` means unbounded.
    `cap_bps_of_state_turnover` is basis points of turnover in the State or
    Union territory — 4 bps is the notification's 0.02 per cent under each Act,
    doubled the way every other figure in this module is.
    """
    upto_aggregate_paise: Optional[int]
    per_day_paise: int
    cap_bps_of_state_turnover: int


#: Notification 7/2023-Central Tax (31-03-2023), FY 2022-23 onwards, read off
#: the notification. Central-tax figures doubled for the State mirror, as
#: everywhere else here.
#:
#: THE THIRD BAND IS NOT IN THE NOTIFICATION AND IS §47(2) ITSELF. The table
#: reaches ₹20 crore and stops, so a taxpayer above it was never given a
#: reduction and pays the statutory ₹100 a day under each Act capped at a
#: quarter per cent of State turnover. Writing it as a band rather than as a
#: fallback keeps the ladder total: a rate resolved by walking a table cannot
#: silently find nothing.
GSTR9_FEE_BANDS: tuple[AnnualFeeBand, ...] = (
    AnnualFeeBand(upto_aggregate_paise=5 * _CRORE,
                  per_day_paise=50_00, cap_bps_of_state_turnover=4),
    AnnualFeeBand(upto_aggregate_paise=20 * _CRORE,
                  per_day_paise=100_00, cap_bps_of_state_turnover=4),
    AnnualFeeBand(upto_aggregate_paise=None,
                  per_day_paise=200_00, cap_bps_of_state_turnover=50),
)

GSTR9_FEE_SOURCE = (
    "Notification 7/2023-Central Tax (31-03-2023), read off the notification: "
    "for the return under section 44 for FY 2022-23 onwards, ₹25 a day central "
    "tax up to ₹5 crore of aggregate turnover and ₹50 a day from ₹5 crore to "
    "₹20 crore, each capped at 0.02 per cent of turnover in the State or Union "
    "territory. Above ₹20 crore the notification gives no reduction and §47(2)'s "
    "own ₹100 a day capped at 0.25 per cent applies. Figures doubled for the "
    "State mirror."
)

#: The one-off amnesty in 7/2023's proviso. A §44 return for any of FY 2017-18
#: to 2021-22 FURNISHED between these dates is capped at ₹10,000 central tax.
#: It is a WINDOW THAT HAS CLOSED, kept because a belated return filed inside
#: it is still on the record and a CA reconciling one needs the figure.
GSTR9_AMNESTY_YEARS = ("2017-18", "2018-19", "2019-20", "2020-21", "2021-22")
GSTR9_AMNESTY_FROM = date(2023, 4, 1)
GSTR9_AMNESTY_TO = date(2023, 6, 30)
GSTR9_AMNESTY_CAP_PAISE = 20_000_00

# THE ANNUAL RETURN IS COMPLETE WHEN BOTH PARTS ARE IN (POST-A-600). CBIC Circular 246/03/2025-GST (30-01-2025), para 3.3: the
# s.47(2) fee "is leviable for the delay in furnishing of complete annual return under section 44 ..., i.e. both FORM GSTR-9 and
# FORM GSTR-9C (where FORM GSTR-9C is also required to be furnished)", "not separately leviable" for each, and runs to the date of
# GSTR-9 where 9C is not required or is furnished along with it, and to "the date of furnishing of FORM GSTR-9C, if FORM GSTR-9C
# is furnished subsequent to furnishing of FORM GSTR-9". Notification 08/2025-Central Tax (23-01-2025) waives, for FY 2017-18 to
# 2022-23, the fee "in excess of the late fee payable ... upto the date of furnishing of FORM GSTR-9" for a person who was
# required to furnish 9C with the return, did not, and furnished it "on or before the 31st March, 2025", with no refund of a fee
# already paid. Both read from their official copies on 8-12-2026 and stored in docs/compliance/sources/gst-notifications.
GSTR9C_WAIVER_YEARS = ("2017-18", "2018-19", "2019-20", "2020-21", "2021-22", "2022-23")
GSTR9C_WAIVER_FILED_BY = date(2025, 3, 31)
GSTR9C_RULE_SOURCE = "CBIC Circular 246/03/2025-GST, para 3.3"


def annual_return_complete_on(*, financial_year: str, gstr9_filed_on: date, gstr9c_required: Optional[bool],
                              gstr9c_filed_on: Optional[date]) -> tuple[Optional[date], list[str]]:
    """The day the annual return counts as furnished for the s.47(2) fee, None where that is not known, and what the answer had to say about it."""
    notes: list[str] = []
    if gstr9c_required is None:
        notes.append("Whether a GSTR-9C is due for this year is not stated. Where it is due and was furnished after the GSTR-9, "
                     f"the fee runs to the GSTR-9C's date ({GSTR9C_RULE_SOURCE}), so no fee is worked out until it is stated.")
        return None, notes
    if not gstr9c_required:
        return gstr9_filed_on, notes
    if gstr9c_filed_on is None:
        notes.append("A GSTR-9C is due and is not recorded as furnished: the annual return is not complete until it is, and the "
                     f"fee keeps running ({GSTR9C_RULE_SOURCE}). It is worked out once the day the GSTR-9C was furnished is entered.")
        return None, notes
    if gstr9c_filed_on <= gstr9_filed_on:
        return gstr9_filed_on, notes
    if financial_year in GSTR9C_WAIVER_YEARS and gstr9c_filed_on <= GSTR9C_WAIVER_FILED_BY:
        notes.append("Notification 08/2025-Central Tax waives the fee beyond the GSTR-9's date for this year, because the "
                     "GSTR-9C was furnished by 31 March 2025; no fee already paid on it is refunded.")
        return gstr9_filed_on, notes
    notes.append(f"The GSTR-9C was furnished after the GSTR-9, so the annual return was complete on {day_text(gstr9c_filed_on)}"
                 f" and the fee runs to that day ({GSTR9C_RULE_SOURCE}).")
    return gstr9c_filed_on, notes

GAP_STATE_TURNOVER_NOT_HELD = "gst_state_turnover_not_held"
#: The fee is one of several by a fact nobody recorded, so none of them is given (POST-A-998).
GAP_LATE_FEE_WAITS_FOR_A_FACT = "gst_late_fee_waits_for_a_fact"


def _waits(code: str, *, return_type: str, financial_year: str, days: int, reason: str) -> dict:
    """A late fee that is not given because something it turns on is not recorded: the days are known and the figure is not."""
    return {"refused": True, "code": code, "return_type": return_type, "financial_year": financial_year, "days": days,
            "reason": f"This return is {days} day(s) late. {reason}"}

SECTION_47_1_STATUTORY_PER_DAY_PAISE = 200_00
SECTION_47_1_STATUTORY_CAP_PAISE = 10_000_00
#: §47(2)'s own figures for the ANNUAL return. ₹100 a day under each Act, capped
#: at a quarter per cent of turnover in the State. Unlike §47(1)'s, these ARE
#: used — as the third band of GSTR9_FEE_BANDS — because 7/2023's table stops at
#: ₹20 crore and a taxpayer above it was never given a reduction to fall back
#: from. Using the statutory figure where the statute is what applies is not the
#: same thing as using it as a fallback where a notification exists.
SECTION_47_2_STATUTORY_PER_DAY_PAISE = 200_00
SECTION_47_2_STATUTORY_CAP_BPS = 50


@dataclass(frozen=True)
class LateFee:
    return_type: str
    financial_year: str
    days: int
    is_nil_return: bool
    fee_paise: int
    capped: bool
    source: str
    #: The ceiling actually applied, so a reader can see WHICH band was used
    #: rather than inferring it from a capped figure.
    cap_paise: int = 0
    #: Never empty. Every figure here is corroborated rather than read off the
    #: notification, and that travels with the number.
    caveats: tuple[str, ...] = ()
    #: The notifications that gave up part or all of the fee for this period and filing date, in words (POST-A-763); empty where none.
    reliefs: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "return_type": self.return_type,
            "financial_year": self.financial_year,
            "days": self.days,
            "is_nil_return": self.is_nil_return,
            "fee_paise": self.fee_paise,
            "capped": self.capped,
            "cap_paise": self.cap_paise,
            "caveats": list(self.caveats),
            "source": self.source,
            "reliefs": list(self.reliefs),
        }


def _annual_late_fee(
    *,
    financial_year: str,
    days: int,
    filed_on: date,
    aggregate_turnover_paise: Optional[int],
    state_turnover_paise: Optional[int],
) -> LateFee | dict:
    """§47(2) — the GSTR-9 fee, whose ceiling is a PERCENTAGE and not a figure.

    Kept apart from the monthly path because the two differ in kind rather than
    in amount: `cap_for` returns rupees off a ladder, and this cannot, because
    the notification caps at 0.02 per cent of turnover in the State. A caller
    who has that figure gets an answer; one who does not gets a refusal that
    gives the accrual and says what limits it (POST-A-998).

    THE AMNESTY IS ASKED FIRST AND ONLY ON THE FILING DATE. 7/2023's proviso
    caps a §44 return for FY 2017-18 to 2021-22 at ₹10,000 central tax if it was
    FURNISHED between 1 April and 30 June 2023 — a window that has closed, so it
    can only ever apply to a return already on the record. It is asked before
    the bands because it REPLACES them, and it is a rupee figure, so it is the
    one branch here that needs no turnover at all.
    """
    if (financial_year in GSTR9_AMNESTY_YEARS
            and GSTR9_AMNESTY_FROM <= filed_on <= GSTR9_AMNESTY_TO):
        fee = min(SECTION_47_2_STATUTORY_PER_DAY_PAISE * days,
                  GSTR9_AMNESTY_CAP_PAISE)
        return LateFee(
            return_type="gstr9", financial_year=financial_year, days=days,
            is_nil_return=False, fee_paise=fee,
            capped=fee < SECTION_47_2_STATUTORY_PER_DAY_PAISE * days,
            cap_paise=GSTR9_AMNESTY_CAP_PAISE, source=GSTR9_FEE_SOURCE,
            caveats=(
                "The proviso to Notification 7/2023-Central Tax applies: this "
                "return is for a year between FY 2017-18 and FY 2021-22 and was "
                "furnished between 1 April and 30 June 2023, so the fee is "
                "capped at ₹10,000 under each Act. That window has closed and "
                "this branch can only describe a return already filed.",
            ),
        )

    if financial_year < GSTR9_FEE_FIRST_HELD_FY:
        return {
            "refused": True,
            "code": GAP_LATE_FEE_RATES_NOT_HELD,
            "return_type": "gstr9",
            "financial_year": financial_year,
            "days": days,
            "reason": (
                f"This annual return is {days} day(s) late and the section "
                f"47(2) fee for FY {financial_year} is not recorded. "
                f"Notification 7/2023-Central Tax reduces it from FY "
                f"{GSTR9_FEE_FIRST_HELD_FY} onwards and says nothing about an "
                f"earlier year, whose fee is §47(2)'s own ₹100 a day under each "
                f"Act capped at a quarter per cent of turnover in the State — "
                f"unless the return was furnished inside the 1 April to 30 June "
                f"2023 window, which caps it at ₹10,000 under each Act. Neither "
                f"is charged here without the filing date settling which."
            ),
        }

    caveats = (f"Figures from {GSTR9_FEE_SOURCE}",)
    if not days:
        return LateFee(return_type="gstr9", financial_year=financial_year, days=0, is_nil_return=False, fee_paise=0, capped=False,
                       caveats=caveats, source=GSTR9_FEE_SOURCE)

    def worked(band: AnnualFeeBand) -> tuple[int, Optional[int]]:
        """(the days at this band's rate, its ceiling), the ceiling None where the turnover in the State is not given. bps of the State's
        turnover, rounded UP: section 47 is a sum the taxpayer owes."""
        return (band.per_day_paise * days,
                None if state_turnover_paise is None else _ceil_div(state_turnover_paise * band.cap_bps_of_state_turnover, 10_000))

    def waits(code: str, reason: str) -> dict:
        return _waits(code, return_type="gstr9", financial_year=financial_year, days=days, reason=reason)

    if aggregate_turnover_paise is None:
        # The rate itself goes by the turnover of the return's own year, so with none recorded there are three answers and no figure
        # (POST-A-998). The lowest band was taken until then.
        fees = [raw if cap is None else min(raw, cap) for raw, cap in map(worked, GSTR9_FEE_BANDS)]
        if len(set(fees)) > 1:
            return waits(GAP_LATE_FEE_WAITS_FOR_A_FACT, (
                f"The section 47(2) fee is {', '.join(rupee_whole_text(b.per_day_paise) for b in GSTR9_FEE_BANDS[:-1])} or "
                f"{rupee_whole_text(GSTR9_FEE_BANDS[-1].per_day_paise)} a day by this client's aggregate turnover of "
                f"FY {financial_year}, which is not recorded: between {_rupees(min(fees))} and {_rupees(max(fees))} for these days"
                + (", and less where the limit by turnover in the State is lower" if state_turnover_paise is None else "")
                + ". Record the turnover on the client's GST settings and work the return again."))
    band = next(b for b in GSTR9_FEE_BANDS
                if aggregate_turnover_paise is None or b.upto_aggregate_paise is None or aggregate_turnover_paise <= b.upto_aggregate_paise)
    raw, cap = worked(band)
    if cap is None:
        return waits(GAP_STATE_TURNOVER_NOT_HELD, (
            f"The section 47(2) fee for these days is {_rupees(raw)}, or {band.cap_bps_of_state_turnover / 200:.2f} per cent of this client's turnover in this State "
            "or Union territory under each Act if that is less. That turnover is not recorded, and it is not the aggregate turnover, which is "
            "of the whole PAN. Enter it in Table 17 of the annual reconciliation (GSTR-9C)."))
    fee = min(raw, cap)
    return LateFee(
        return_type="gstr9", financial_year=financial_year, days=days,
        is_nil_return=False, fee_paise=fee, capped=fee < raw, cap_paise=cap, caveats=caveats,
        source=GSTR9_FEE_SOURCE,
    )


def _by_class(rate: LateFeeRate, *, kind: str, days: int, filed_on: date, is_nil_return: bool, tax_period_start: Optional[date], quarterly: bool,
              turnover: Optional[int], state_code: Optional[str]) -> "dict[tuple, tuple[int, int, tuple[str, ...]]]":
    """(fee, ceiling, the notifications applied) for every class the client can be in: one where the turnover and the State are both recorded.

    Keyed (turnover, State category). A nil return has its own ceiling and is not banded by turnover. A waiver of 2017 to 2021 only ever
    lowers the fee, so the smallest of a class's own stands (POST-A-763)."""
    per_day = rate.nil_return_per_day_paise if is_nil_return else rate.per_day_paise
    out = {}
    for size in (turnover,) if turnover is not None else rate.turnovers_to_try():
        cap = rate.nil_cap_paise if is_nil_return else rate.cap_for(size)
        for payer in late_relief.possible_classes(size, state_code):
            found: list = []
            if days and tax_period_start is not None and kind == "gstr3b":
                found = late_relief.gstr3b_fee_reliefs(period_start=tax_period_start, quarterly=quarterly, filed_on=filed_on,
                                                       is_nil_return=is_nil_return, payer=payer)
            elif days and tax_period_start is not None and kind == "gstr1":
                found = late_relief.gstr1_fee_reliefs(period_start=tax_period_start, quarterly=quarterly, filed_on=filed_on)
            charged = max(0, days - max((r.days_waived for r in found), default=0))
            ceiling = min([cap, *(r.cap_paise for r in found if r.cap_paise is not None)])
            out[size, payer.category] = (min(per_day * charged, ceiling), ceiling, tuple(r.source for r in found))
    return out


def late_fee(
    *,
    return_type: str,
    financial_year: str,
    due_date: date,
    filed_on: date,
    is_nil_return: bool = False,
    aggregate_turnover_paise: Optional[int] = None,
    state_turnover_paise: Optional[int] = None,
    tax_period_start: Optional[date] = None,
    gstr9c_required: Optional[bool] = None,
    gstr9c_filed_on: Optional[date] = None,
    quarterly: bool = False,
    state_code: Optional[str] = None,
) -> LateFee | dict:
    """§47 — the notified fee where it is held, a named refusal where it is not.

    `aggregate_turnover_paise` is CGST §2(6) aggregate turnover, which decides
    the CAP and not the per-day rate. It is optional, and `None` is a real third
    state rather than "nil": the fee is worked at every turnover the client can
    have, and given only where they all come to one figure; otherwise the answer
    is a refusal that says between what and what it lies and which fact settles
    it (POST-A-998, the lowest band until then). `client_gst_turnover`
    (migration 401) is where a caller gets it — the same store the HSN-digit
    requirement reads.

    A YEAR THE TABLE DOES NOT HOLD REFUSES. GSTR-1 and GSTR-3B are held for the
    years in `LATE_FEE_RATES` (the 2018 ladder before FY 2021-22, the 2021
    ladder from it) and GSTR-9 from `GSTR9_FEE_FIRST_HELD_FY`; any other return,
    or a year outside those, answers `GAP_LATE_FEE_RATES_NOT_HELD` with a
    sentence built from the table's own range. Charging it at a ladder that did
    not reach it, or at the statutory figure, would be a rate that was not in
    force.
    """
    days = days_late(due_date, filed_on)
    kind = return_type.strip().lower()
    fy = financial_year.strip()
    # §47(2) is a different sub-section with a different ceiling SHAPE, so it
    # is a different function rather than a fourth row in the table — see the
    # comment above GSTR9_FEE_BANDS.
    if kind == "gstr9":
        complete_on, notes = annual_return_complete_on(
            financial_year=fy, gstr9_filed_on=filed_on, gstr9c_required=gstr9c_required, gstr9c_filed_on=gstr9c_filed_on)
        if complete_on is None:
            to_the_gstr9 = _annual_late_fee(financial_year=fy, days=days, filed_on=filed_on, aggregate_turnover_paise=aggregate_turnover_paise,
                                            state_turnover_paise=state_turnover_paise)
            if isinstance(to_the_gstr9, dict) and to_the_gstr9["code"] == GAP_LATE_FEE_RATES_NOT_HELD:
                return {**to_the_gstr9, "notes": notes}  # no fee is held for the year, whichever day it runs to
            return {"refused": True, "code": GAP_LATE_FEE_WAITS_FOR_A_FACT, "return_type": "gstr9", "financial_year": fy, "days": days,
                    "reason": " ".join(notes)}
        out = _annual_late_fee(
            financial_year=fy, days=days_late(due_date, complete_on), filed_on=complete_on,
            aggregate_turnover_paise=aggregate_turnover_paise,
            state_turnover_paise=state_turnover_paise)
        if notes and isinstance(out, LateFee):
            from dataclasses import replace
            out = replace(out, caveats=tuple(out.caveats) + tuple(notes))
        elif notes and isinstance(out, dict):
            out = {**out, "notes": notes}
        return out
    if kind == "gstr8" and due_date < SECTION_47_NAMES_SECTION_52_FROM:
        return {
            "refused": True,
            "code": GAP_SECTION_47_DID_NOT_NAME_SECTION_52,
            "return_type": return_type,
            "financial_year": financial_year,
            "days": days,
            "reason": GSTR8_DUE_BEFORE_SECTION_47_NAMED_IT,
        }
    key = (kind, fy)
    rate = LATE_FEE_RATES.get(key)
    # APRIL AND MAY 2021 ARE IN FY 2021-22 AND OUTSIDE 19/2021 AND 20/2021.
    # Both run from the tax period JUNE 2021, and this table is keyed on a
    # financial year, so the two months are the one place the key is coarser
    # than the notification. A caller who says which month gets the right
    # ladder, and the waivers of 2017 to 2021 go by the month too; one who does
    # not gets no figure for a year in which the answer depends on it.
    if days and rate is not None and tax_period_start is None and (
            (fy == LATE_FEE_BANDED_FROM_FY and kind in _JUNE_2021_RETURNS) or (kind in ("gstr1", "gstr3b") and fy in late_relief.YEARS_WITH_A_RELIEF)):
        return _waits(GAP_LATE_FEE_WAITS_FOR_A_FACT, return_type=return_type, financial_year=financial_year, days=days, reason=(
            f"The notifications lowered the section 47 fee for some months of FY {fy} and not for others, and which month or quarter this return is for "
            "was not given. Give the tax period."))
    if rate is not None and fy == LATE_FEE_BANDED_FROM_FY and kind in _JUNE_2021_RETURNS:
        if tax_period_start is not None:
            if ((tax_period_start.year, tax_period_start.month)
                    < LATE_FEE_2021_LADDER_FIRST_MONTH):
                rate = (LateFeeRate(**_NOTIFIED_2018, source=_SOURCE_2018[kind], verified=True)
                        if kind in _SOURCE_2018 else None)
    if rate is None:
        # The range quoted is the table's OWN, read at the moment of refusal: a
        # sentence that restated a year would go on naming it after the table
        # moved (it said the figures were "held from FY 2017-18 (Notifications
        # 19/2021 and 20/2021); an earlier period is governed by 4/2018", which
        # was wrong for a year AFTER the table and for the 2018 notifications).
        held_years = sorted({held_fy for (_rt, held_fy) in LATE_FEE_RATES})
        if return_type.lower() in ("cmp08", "cmp-08"):
            return {
                "refused": True,
                "code": GAP_NO_LATE_FEE_FOUND_FOR_CMP08,
                "return_type": return_type,
                "financial_year": financial_year,
                "days": days,
                "reason": CMP08_LATE_FEE_NOTE,
            }
        return {
            "refused": True,
            "code": GAP_LATE_FEE_RATES_NOT_HELD,
            "return_type": return_type,
            "financial_year": financial_year,
            "days": days,
            "reason": (
                f"This return is {days} day(s) late and the section 47 late fee "
                f"for {return_type.upper()} in FY {financial_year} is not "
                f"recorded. This product holds the GSTR-1 and GSTR-3B fee for "
                f"FY {held_years[0]} to FY {held_years[-1]} and GSTR-5 for the same years, GSTR-4 from FY "
                f"{_FY_GSTR4[0]}, GSTR-7 from June 2021, GSTR-8 where it was due on or after "
                f"1 October 2022 and the GSTR-9 fee from FY {GSTR9_FEE_FIRST_HELD_FY}; "
                f"any other return, or a period outside those, has not been "
                f"entered, and its own notification has to be read. "
                f"The statutory figure is ₹100 a day under each Act capped at "
                f"₹5,000 (₹200 and ₹10,000 combined) and is deliberately NOT "
                f"used as a fallback, because charging four times the notified "
                f"fee is a number somebody would pay."
            ),
        }

    worked = _by_class(rate, kind=kind, days=days, filed_on=filed_on, is_nil_return=is_nil_return, tax_period_start=tax_period_start,
                       quarterly=quarterly, turnover=aggregate_turnover_paise, state_code=state_code)
    fees = {k: w[0] for k, w in worked.items()}
    if len(set(fees.values())) > 1:
        return _waits(GAP_LATE_FEE_WAITS_FOR_A_FACT, return_type=return_type, financial_year=financial_year, days=days, reason=(
            f"Its section 47 fee is between {_rupees(min(fees.values()))} and {_rupees(max(fees.values()))} by "
            f"{_facts_it_turns_on(fees, aggregate_turnover_paise, state_code)}. Record it and work the return again."))
    # Every class the client can be in comes to one fee; the smallest ceiling that reached it is the one that applied.
    fee, cap, reliefs = min(worked.values(), key=lambda w: w[1])
    per_day = rate.nil_return_per_day_paise if is_nil_return else rate.per_day_paise
    caveats = [
        f"Figures from {rate.source} The portal computes the fee itself at "
        f"filing — check this against it before paying."
    ]
    return LateFee(return_type=return_type, financial_year=financial_year,
                   days=days, is_nil_return=is_nil_return, fee_paise=fee,
                   capped=fee < per_day * days, cap_paise=cap, caveats=tuple(caveats),
                   source=rate.source, reliefs=reliefs)
