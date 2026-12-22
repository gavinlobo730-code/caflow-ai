"""The waivers, concessional rates and one-off dates CBIC notified for GST returns filed late for 2017 to 2022 (POST-A-763).

`domain/gst/late_filing` charges the ordinary late fee and the ordinary 18%. For the periods below a notification waived the fee,
capped it, or charged a lower rate for a time, and until 22-12-2026 none of it was applied: a CA filing an old return was shown a fee
or an interest figure the law had given up. Each rule here is read from the notification and from CBIC's own consolidated text, all
stored under docs/compliance/sources/gst-notifications/:

    late fee, GSTR-1    4/2018-CT as amended by 75/2018, 74/2019, 04/2020 and 53/2020 (with its corrigendum)
    late fee, GSTR-3B   76/2018-CT as amended by 32/2020, 52/2020, 57/2020, 09/2021, 19/2021 and 33/2021
    interest, s.50(1)   13/2017-CT as amended by 31/2020, 51/2020, 08/2021 and 18/2021

WHAT EACH TURNS ON: the tax period, the day the return was filed, whether the central tax payable in it is nil (GSTR-3B), the
aggregate turnover of the PRECEDING financial year, and for the 2020 months the State. Where the turnover or the State is not recorded,
the figure is worked for every class the client can be in and the LARGEST is shown with the missing fact named (`possible_classes`).

WHERE TWO REACH ONE RETURN the smaller fee stands: each proviso says the fee "shall stand waived" to its own extent, and nothing in one
takes back what another waived.

EVERY AMOUNT IS THE COMBINED ONE (central and State tax), twice the notification's figure, as everywhere in `late_filing`; the State
notifications that mirror these are not read here, which `late_filing` has always said of its doubled figures.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from domain.compliance_engine import gst_state_category

_CRORE_5 = 5 * 1_00_00_000_00  # five crore rupees, in paise

GSTR1_FEE = "Notification 4/2018-Central Tax"
GSTR3B_FEE = "Notification 76/2018-Central Tax"
INTEREST = "Notification 13/2017-Central Tax"

#: The financial years that hold a month one of the fee waivers reaches (July 2017 to May 2021).
YEARS_WITH_A_RELIEF = ("2017-18", "2018-19", "2019-20", "2020-21", "2021-22")


@dataclass(frozen=True)
class FeeRelief:
    """What a notification gives up of the section 47 fee for one return."""
    #: The most that can be charged after it; 0 where the whole fee is waived; None where it only shortens the days.
    cap_paise: Optional[int]
    #: Days from the due date for which no fee runs.
    days_waived: int
    source: str


@dataclass(frozen=True)
class RateStep:
    """A rate for the days up to `until` (inclusive); after the last step the ordinary rate applies."""
    until: date
    rate_bps: int


def _ym(d: date) -> tuple[int, int]:
    return (d.year, d.month)


# ── GSTR-1's late fee ────────────────────────────────────────────────────────────────────────────────────────────────────────────
#: 53/2020's table (read with its corrigendum): the period's first month and whether it is a quarter -> filed on or before.
_GSTR1_2020: dict[tuple[int, int, bool], date] = {
    (2020, 3, False): date(2020, 7, 10), (2020, 4, False): date(2020, 7, 24), (2020, 5, False): date(2020, 7, 28),
    (2020, 6, False): date(2020, 8, 5), (2020, 1, True): date(2020, 7, 17), (2020, 4, True): date(2020, 8, 3),
}


def _last_month(period_start: date, quarterly: bool) -> tuple[int, int]:
    return (period_start.year, period_start.month + 2) if quarterly else _ym(period_start)


def gstr1_fee_reliefs(*, period_start: date, quarterly: bool, filed_on: date) -> list[FeeRelief]:
    out: list[FeeRelief] = []
    last = _last_month(period_start, quarterly)
    from_july_2017 = _ym(period_start) >= (2017, 7)
    if from_july_2017 and last <= (2018, 9) and date(2018, 12, 22) <= filed_on <= date(2019, 3, 31):
        out.append(FeeRelief(0, 0, f"{GSTR1_FEE} as amended by 75/2018: for July 2017 to September 2018 no late fee where filed from 22 "
                                   "December 2018 to 31 March 2019."))
    if from_july_2017 and last <= (2019, 11) and date(2019, 12, 19) <= filed_on <= date(2020, 1, 17):
        out.append(FeeRelief(0, 0, f"{GSTR1_FEE} as amended by 74/2019 and 04/2020: for July 2017 to November 2019 no late fee where filed "
                                   "from 19 December 2019 to 17 January 2020."))
    by = _GSTR1_2020.get((period_start.year, period_start.month, quarterly))
    if by and filed_on <= by:
        out.append(FeeRelief(0, 0, f"{GSTR1_FEE} as amended by 53/2020: no late fee for this period where filed on or before "
                                   f"{by.day} {by:%B %Y}."))
    return out


# ── GSTR-3B's late fee ───────────────────────────────────────────────────────────────────────────────────────────────────────────
#: 52/2020's table for a turnover of up to Rs 5 crore: the state category (its Sl. 2 and Sl. 3 are Rule 61's 22nd and 24th States)
#: -> the month -> filed on or before.
_GSTR3B_2020_SMALL: dict[str, dict[tuple[int, int], date]] = {
    "X": {(2020, 2): date(2020, 6, 30), (2020, 3): date(2020, 7, 3), (2020, 4): date(2020, 7, 6), (2020, 5): date(2020, 9, 12),
          (2020, 6): date(2020, 9, 23), (2020, 7): date(2020, 9, 27)},
    "Y": {(2020, 2): date(2020, 6, 30), (2020, 3): date(2020, 7, 5), (2020, 4): date(2020, 7, 9), (2020, 5): date(2020, 9, 15),
          (2020, 6): date(2020, 9, 25), (2020, 7): date(2020, 9, 29)},
}
_GSTR3B_2020_LARGE_MONTHS = ((2020, 2), (2020, 3), (2020, 4))
_GSTR3B_2020_LARGE_BY = date(2020, 6, 24)
_SEPT_2020 = date(2020, 9, 30)
#: 09/2021 as substituted by 19/2021: the days from the due date for which the fee is waived.
_GSTR3B_2021_SMALL_DAYS = {(2021, 3): 60, (2021, 4): 45, (2021, 5): 30}


@dataclass(frozen=True)
class PayerClass:
    """What the 2020 and 2021 reliefs turn on: turnover up to Rs 5 crore in the preceding year, and Rule 61's State category."""
    small: bool
    category: str  # "X" (the 22nd's States) or "Y" (the 24th's)


def possible_classes(turnover_paise: Optional[int], state_code: Optional[str]) -> list[PayerClass]:
    """Every class the client can be in on what is recorded: one where both facts are, more where one is not. A caller works the figure
    for each and shows the LARGEST, so a fact nobody recorded can only overstate it, and the answer says which fact it was."""
    small = (True, False) if turnover_paise is None else (turnover_paise <= _CRORE_5,)
    known = gst_state_category(state_code)
    return [PayerClass(s, c) for s in small for c in ((known,) if known else ("X", "Y"))]


def not_recorded(turnover_paise: Optional[int], state_code: Optional[str]) -> str:
    """The facts `possible_classes` had to leave open, in words."""
    missing = [w for w, absent in (("the preceding year's turnover", turnover_paise is None),
                                   ("the registration's State", gst_state_category(state_code) is None)) if absent]
    return " and ".join(missing)


def gstr3b_fee_reliefs(*, period_start: date, quarterly: bool, filed_on: date, is_nil_return: bool,
                       payer: PayerClass) -> list[FeeRelief]:
    out: list[FeeRelief] = []
    ym, last = _ym(period_start), _last_month(period_start, quarterly)
    from_july_2017 = ym >= (2017, 7)

    if from_july_2017 and last <= (2018, 9) and date(2018, 12, 22) <= filed_on <= date(2019, 3, 31):
        out.append(FeeRelief(0, 0, f"{GSTR3B_FEE}: for July 2017 to September 2018 no late fee where filed from 22 December 2018 to 31 "
                                   "March 2019."))
    if from_july_2017 and last <= (2020, 1) and date(2020, 7, 1) <= filed_on <= _SEPT_2020:
        out.append(FeeRelief(0 if is_nil_return else 500_00, 0,
                             f"{GSTR3B_FEE} as amended by 52/2020: for July 2017 to January 2020 filed from 1 July to 30 September 2020 the "
                             "central tax fee is at most ₹250, and none where no central tax is payable."))

    if not quarterly and (2020, 2) <= ym <= (2020, 7):
        by = (_GSTR3B_2020_SMALL[payer.category][ym] if payer.small
              else _GSTR3B_2020_LARGE_BY if ym in _GSTR3B_2020_LARGE_MONTHS else None)
        if by and filed_on <= by:
            out.append(FeeRelief(0, 0, f"{GSTR3B_FEE} as amended by 32/2020 and 52/2020: no late fee for this month where filed on or before "
                                       f"{by.day} {by:%B %Y}."))
        elif filed_on <= _SEPT_2020:
            # 57/2020's two provisos between them reach every class of the table, and the over-Rs-5-crore class for May to July.
            out.append(FeeRelief(0 if is_nil_return else 500_00, 0,
                                 f"{GSTR3B_FEE} as amended by 57/2020: for February to July 2020 filed by 30 September 2020 the central tax fee "
                                 "is at most ₹250, and none where no central tax is payable."))

    small_days = _GSTR3B_2021_SMALL_DAYS.get(last)
    if small_days is not None and (not quarterly or last == (2021, 3)):
        # Sl. 3 of the table is the January to March 2021 quarter: sixty days, as for March. A quarterly filer is up to Rs 5 crore by the
        # scheme's own condition, so the quarter is Sl. 3's whatever turnover is recorded.
        days = small_days if (quarterly or payer.small) else 15
        out.append(FeeRelief(None, days, f"{GSTR3B_FEE} as amended by 09/2021 and 19/2021: no late fee for the first {days} days from the due "
                                         "date."))

    if from_july_2017 and last <= (2021, 4) and date(2021, 6, 1) <= filed_on <= date(2021, 11, 30):
        out.append(FeeRelief(500_00 if is_nil_return else 1_000_00, 0,
                             f"{GSTR3B_FEE} as amended by 19/2021 and 33/2021: for July 2017 to April 2021 filed from 1 June to 30 November 2021 "
                             "the central tax fee is at most ₹500, and ₹250 where no central tax is payable."))
    return out


# ── Section 50(1) interest ───────────────────────────────────────────────────────────────────────────────────────────────────────
#: 51/2020's table for a turnover of up to Rs 5 crore: nil until this day, then 9% until 30 September 2020. The days are the very
#: ones 52/2020 gives for the late fee.
_NIL_UNTIL_2020 = _GSTR3B_2020_SMALL
_NINE = 900
#: 18/2021's Sl. 5, 6 and 7 for a turnover of up to Rs 5 crore: nil for fifteen days, then 9% for this many more.
_NINE_DAYS_2021 = {(2021, 3): 45, (2021, 4): 30, (2021, 5): 15}


def interest_steps(*, period_start: date, quarterly: bool, due_date: date, payer: PayerClass) -> tuple[list[RateStep], Optional[str]]:
    """(the concessional steps from the due date, the notification that gives them) for the cash tax of one GSTR-3B; ([], None) where
    none does. After the last step the ordinary 18% runs."""
    ym, last = _ym(period_start), _last_month(period_start, quarterly)
    fifteen = due_date + timedelta(days=15)
    if not quarterly and (2020, 2) <= ym <= (2020, 7):
        source = f"{INTEREST} as amended by 31/2020 and 51/2020"
        if payer.small:
            return [RateStep(_NIL_UNTIL_2020[payer.category][ym], 0), RateStep(_SEPT_2020, _NINE)], source
        return ([RateStep(fifteen, 0), RateStep(_GSTR3B_2020_LARGE_BY, _NINE)], source) if ym in _GSTR3B_2020_LARGE_MONTHS else ([], None)
    nine = _NINE_DAYS_2021.get(last)
    if nine is not None and (not quarterly or last == (2021, 3)):
        source = f"{INTEREST} as amended by 08/2021 and 18/2021"
        if quarterly or payer.small:
            return [RateStep(fifteen, 0), RateStep(fifteen + timedelta(days=nine), _NINE)], source
        return [RateStep(fifteen, _NINE)], source
    return [], None
