"""The special-rate capital gains of a year, as the rows tax is charged on (POST-A-721).

Sections 111A, 112A and 112 each charge one rate in every year the registry holds but one. The Finance (No. 2) Act 2024 (ss.29 to
31) rewrote the three charging clauses "with effect from the 23rd day of July, 2024", each as two limbs: "(a) ... for any transfer
which takes place before the 23rd day of July, 2024; and (b) ... on or after". So FY 2024-25 has two rates for each section, and
which one a gain bears is a fact about the DAY OF TRANSFER that an amount does not carry.

    section    before 23-07-2024    from 23-07-2024
    111A             15%                 20%
    112A             10%                 12.5%        (above Rs 1,25,000 on the aggregate of both)
    112              20%                 12.5%

WHAT IS ASKED, AND WHAT IS REFUSED. In such a year the computation is told how much of each gain arose on transfers before the
day. A gain with no such statement is REFUSED: taking the whole of it at either rate is a guess, and it is wrong in opposite
directions for different sections (s.112's earlier rate is the higher one). In any other year a stated part is refused too, since
nothing in that year's law turns on it.

THREE CHOICES THE ACT LEAVES TO THE ASSESSEE, each taken against the HIGHER-RATE part first and each said on the result. They
are the choice `itr_engine._absorb_basic_exemption` already makes between the three sections, for the same reason: the Act fixes
no order, so the allocation is the assessee's, and the engine takes the one that charges least.
  * A loss set off against a gain (ss.70, 71, 74) reduces "income under the head", not a rate.
  * s.112A's exemption: "the limit of one lakh twenty-five thousand rupees shall apply on aggregate of the long-term capital gains
    under sub-clauses (a) and (b)" (the proviso to s.112A(2)(i)).
  * The unused basic exemption (the provisos to ss.111A(1), 112(1)(a) and 112A(2)): done by the caller, over these rows.

NOT HELD FOR A TRANSFER BEFORE 23-07-2024: the proviso to s.112(1) (listed securities other than units, and zero coupon bonds:
tax limited to 10% of the gain before indexation) and s.112(1)(c)(iii) (a non-resident's unlisted securities, 10%). The row is
charged s.112's 20% and `S112_TEN_PERCENT_NOTE` says so, in FY 2023-24 as well.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from domain.income_tax.statutory_rates import FYTaxRates

KEYS = ("stcg", "ltcg", "ltcg_other")

_SECTION_LABEL = {
    "stcg": "§111A (STCG on equity)",
    "ltcg": "§112A (LTCG on equity)",
    "ltcg_other": "§112 (LTCG on other assets)",
}
_PLAIN = {
    "stcg": "short-term capital gains (s.111A)",
    "ltcg": "long-term capital gains on listed equity (s.112A)",
    "ltcg_other": "other long-term capital gains (s.112)",
}

#: s.112's rate on a transfer before 23-07-2024, as a registry figure in basis points.
_S112_RATE_BEFORE_2024_BPS = 2000

S112_TEN_PERCENT_NOTE = (
    "Other long-term capital gains on a transfer before 23 July 2024 are charged at 20% (section 112). Where the asset was a listed "
    "security other than a unit, or a zero coupon bond, the proviso to section 112(1) limits the tax to 10% of the gain before "
    "indexation, and a non-resident's gain on unlisted securities is charged 10% (section 112(1)(c)(iii)). Neither is worked out "
    "here, so for such a gain the tax shown is too high: compute it separately.")


def _day(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


@dataclass(frozen=True)
class GainRow:
    """One rate's share of one section's gain."""
    key: str            # "stcg" | "ltcg" | "ltcg_other"
    label: str          # the line a person reads
    gross_paise: int    # after the year's and earlier years' losses
    exempt_paise: int   # s.112A's annual exemption taken from this row (0 on the other two sections)
    rate_bps: int

    @property
    def base_paise(self) -> int:
        return self.gross_paise - self.exempt_paise


def _rates(rates: FYTaxRates) -> dict[str, int]:
    return {"stcg": rates.stcg_111a_rate_bps, "ltcg": rates.ltcg_112a_rate_bps, "ltcg_other": rates.ltcg_112_other_rate_bps}


def _take(amount: int, parts: list[list[int]]) -> None:
    """Reduce `parts` ([amount, rate_bps] pairs, edited in place) by `amount`, the higher rate first."""
    for part in sorted(parts, key=lambda p: -p[1]):
        if amount <= 0:
            break
        cut = min(amount, part[0])
        part[0] -= cut
        amount -= cut


def rows_for(rates: FYTaxRates, *, gross: dict[str, int], net: dict[str, int],
             before_split: Optional[dict[str, int]]) -> tuple[list[GainRow], list[str], list[str]]:
    """(the rows tax is charged on, refusals, notes).

    `gross` is each gain as the request gave it and `net` what is left of it after losses; `before_split` is the part of each
    GROSS gain that arose on transfers before the year's split day, or None where nothing was stated. Refusals mean no rows.
    """
    notes: list[str] = []
    split = rates.capital_gains_before_split
    exemption = rates.ltcg_112a_exemption_paise
    rate = _rates(rates)
    stated = {k: int((before_split or {}).get(k) or 0) for k in KEYS}

    if split is None:
        if any(stated.values()):
            return [], [f"FY {rates.fy} charges each capital gain at one rate, so a part arising before a given day cannot be "
                        "stated for it. Remove it."], notes
        single = [GainRow(k, _SECTION_LABEL[k], net[k], min(net[k], exemption) if k == "ltcg" else 0, rate[k]) for k in KEYS]
        if net["ltcg_other"] > 0 and rate["ltcg_other"] == _S112_RATE_BEFORE_2024_BPS:
            notes.append(S112_TEN_PERCENT_NOTE)
        return single, [], notes

    day = _day(split.transfers_before)
    if before_split is None and any(gross[k] > 0 for k in KEYS):
        return [], [
            f"FY {rates.fy} charges capital gains at two rates, by the day of transfer: the Finance (No. 2) Act 2024 changed "
            f"sections 111A, 112 and 112A from {day}. State how much of each gain arose on transfers before that day (nil if "
            "none). Nothing is assumed, because the earlier rate is the lower one for two of the sections and the higher one "
            "for the third."], notes
    refusals = [
        f"The part of the {_PLAIN[k]} said to arise before {day} is more than the gain itself." if stated[k] > gross[k]
        else f"The part of the {_PLAIN[k]} arising before {day} cannot be negative."
        for k in KEYS if stated[k] > gross[k] or stated[k] < 0]
    if refusals:
        return [], refusals, notes

    before_rate = {"stcg": split.stcg_111a_rate_bps, "ltcg": split.ltcg_112a_rate_bps,
                   "ltcg_other": split.ltcg_112_other_rate_bps}
    rows: list[GainRow] = []
    chose = False
    for k in KEYS:
        parts = [[stated[k], before_rate[k]], [gross[k] - stated[k], rate[k]]]
        both = parts[0][0] > 0 and parts[1][0] > 0
        lost = gross[k] - net[k]
        _take(lost, parts)                       # a loss set off against this gain
        chose = chose or (both and lost > 0)
        exempt = [0, 0]
        if k == "ltcg":
            left = [[parts[0][0], before_rate[k]], [parts[1][0], rate[k]]]
            _take(exemption, left)
            exempt = [parts[0][0] - left[0][0], parts[1][0] - left[1][0]]
            chose = chose or (parts[0][0] > 0 and parts[1][0] > 0 and sum(exempt) > 0)
        rows.append(GainRow(k, f"{_SECTION_LABEL[k]}, transfers before {day}", parts[0][0], exempt[0], before_rate[k]))
        rows.append(GainRow(k, f"{_SECTION_LABEL[k]}, transfers from {day}", parts[1][0], exempt[1], rate[k]))
    if chose:
        notes.append(
            f"Where a gain arose on both sides of {day}, a loss set off against it and the section 112A exemption were taken from "
            "the part charged at the higher rate first. The Act fixes no order between the two parts, so this is the allocation "
            "that charges least; the return's own schedule is where the choice is made.")
    if any(r.key == "ltcg_other" and r.gross_paise > 0 and r.rate_bps == _S112_RATE_BEFORE_2024_BPS for r in rows):
        notes.append(S112_TEN_PERCENT_NOTE)
    return rows, [], notes
