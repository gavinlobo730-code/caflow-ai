"""A LOSS OF THE YEAR ITSELF, SET OFF AGAINST THE OTHER HEADS (IT Act 1961 s.71; ITR-3 Schedule CYLA).

Read in the stored Act (`docs/compliance/sources/income-tax/ita-1961-pages-0201-0300.txt`) and in the forms notified for AY 2026-27:

    s.71(1), (2)   the loss under a head may be set off against income under any other head, and where there are capital gains it MAY be set
                   off against them too, "whether relating to short-term capital assets or any other capital assets".
    s.71(2A)       a BUSINESS loss is not set off against salary.
    s.71(3)        a capital loss is not set off against any other head. (Each gain arrives here at nil or more: the caller sees to it.)
    s.71(3A)       a HOUSE-PROPERTY loss reaches the other heads only up to two lakh rupees, and under s.115BAC(2)(ii)(b) not at all. The
                   caller passes the cap, because it is the regime's and not this module's.

WHAT WAS WRONG (found building POST-A-074). The engine added the heads up, so a business loss of 5,00,000 beside a salary of 20,00,000 cut
the income by 5,00,000: the relief s.71(2A) denies.

THE ORDER IS NOT THE ACT'S. Nothing in s.71 says which head goes first, so the order here is the one that wastes nothing and every line says
what went where: a loss that can reach salary goes there first, which leaves house property and other sources for the business loss, which
cannot. The year's tax is the same in any order, because all of those heads are charged at the slab rates.

AGAINST CAPITAL GAINS IT IS THE CA'S WORD. s.71(2) says "may", the gains are charged at rates of their own, and which gain to spend a loss
on changes the tax. So a loss that is left over goes against a gain only as far as `allowed_against_gains` says, and what is still left is
said with both of its routes: the gains, or the years to come.

All money is integer paise. This module reads nothing and writes nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional

GAINS = ("stcg", "ltcg", "ltcg_other")
#: In the words a person reads. The codes are the ones the brought-forward working uses.
HEAD_WORDS = {
    "salary": "salary", "house_property": "house property", "business": "business income", "other_sources": "other sources",
    "stcg": "short-term capital gains", "ltcg": "long-term capital gains (s.112A)", "ltcg_other": "other long-term capital gains",
}
#: Which heads each loss reaches before any gain, in the order explained above.
_REACH = {
    "other_sources": ("salary", "house_property", "business"),
    "house_property": ("salary", "other_sources", "business"),
    "business": ("house_property", "other_sources"),
}
_SECTION = {"other_sources": "s.71(1)", "house_property": "s.71(1) with s.71(3A)", "business": "s.71(1) with s.71(2A)"}


@dataclass(frozen=True)
class CurrentYearLine:
    """One loss of the year and where it went. `against` holds the head's code and the amount."""
    head: str
    section: str
    loss_paise: int
    against: tuple[tuple[str, int], ...]
    left_paise: int


@dataclass
class CurrentYearResult:
    #: Every head after the set-off, each nil or more.
    heads: dict[str, int]
    #: What the CA's word still allows against each gain, once these losses have used their part of it.
    gains_allowance: dict[str, int]
    lines: list[CurrentYearLine] = field(default_factory=list)
    total_set_off_paise: int = 0
    warnings: list[str] = field(default_factory=list)


def take(heads: dict[str, int], amount: int, reach, limits: Optional[dict[str, int]] = None) -> list[tuple[str, int]]:
    """Take up to `amount` from the heads named, in that order, and say what came from where. With `limits`, no more from a head than its
    limit, which is used up as it goes."""
    taken: list[tuple[str, int]] = []
    for name in reach:
        room = heads.get(name, 0) if limits is None else min(heads.get(name, 0), limits.get(name, 0))
        used = min(amount, max(0, room))
        if used <= 0:
            continue
        heads[name] -= used
        amount -= used
        if limits is not None:
            limits[name] -= used
        taken.append((name, used))
    return taken


def set_off_current_year(
    *, salary_paise: int, house_property_paise: int, business_paise: int, other_sources_paise: int,
    house_property_cap_paise: Optional[int] = None, stcg_paise: int = 0, ltcg_paise: int = 0, ltcg_other_paise: int = 0,
    allowed_against_gains: Optional[Mapping[str, int]] = None,
) -> CurrentYearResult:
    from domain.money_sentence import rupee_text
    signed = {"salary": salary_paise, "house_property": house_property_paise, "business": business_paise, "other_sources": other_sources_paise}
    heads = {k: max(0, int(v)) for k, v in signed.items()}
    heads.update(stcg=max(0, stcg_paise), ltcg=max(0, ltcg_paise), ltcg_other=max(0, ltcg_other_paise))
    allowance = {g: max(0, int((allowed_against_gains or {}).get(g) or 0)) for g in GAINS}
    result = CurrentYearResult(heads=heads, gains_allowance=allowance)
    taken: dict[str, list[tuple[str, int]]] = {}
    losses = [h for h in ("other_sources", "house_property", "business") if signed[h] < 0]
    # What each may take from the other heads at all: the whole loss, or as much of a house-property loss as its regime lets out.
    reach = {h: -signed[h] for h in losses}
    if "house_property" in reach and house_property_cap_paise is not None:
        reach["house_property"] = min(reach["house_property"], max(0, house_property_cap_paise))
    for head in losses:
        taken[head] = take(heads, reach[head], _REACH[head])
        reach[head] -= sum(n for _, n in taken[head])
    # Against the gains, once every other head has been tried: the business loss first, because later years give it the narrowest home.
    for head in ("business", "house_property", "other_sources"):
        if reach.get(head):
            more = take(heads, reach[head], GAINS, allowance)
            taken[head] += more
            reach[head] -= sum(n for _, n in more)
    for head in losses:
        used = sum(n for _, n in taken[head])
        left = -signed[head] - used
        result.total_set_off_paise += used
        result.lines.append(CurrentYearLine(head=head, section=_SECTION[head], loss_paise=-signed[head], against=tuple(taken[head]), left_paise=left))
        # The part of a house-property loss its regime keeps from every other head is the engine's own warning; this names the rest.
        unplaced = reach[head] if head == "house_property" else left
        if unplaced:
            result.warnings.append(_what_is_left(head, unplaced, heads, rupee_text))
    return result


def _what_is_left(head: str, left: int, heads: Mapping[str, int], rupee_text) -> str:
    name = {"business": "business", "house_property": "house-property", "other_sources": "other-sources"}[head]
    said = f"{rupee_text(left)} of the year's {name} loss is not set off."
    if head == "business" and heads.get("salary"):
        said += " Section 71(2A) does not let it reduce the salary."
    gains = sum(heads.get(g, 0) for g in GAINS)
    if gains:
        said += (f" Section 71(2) lets it be set off against the capital gains of {rupee_text(gains)}, which are taxed at their own rates: "
                 "say how much goes against which gain, or leave it.")
    if head == "business":
        said += " What is left is carried forward under section 72 as a business loss, except the part that is depreciation, which is carried forward under section 32(2)."
    elif head == "house_property":
        said += " What is left is carried forward under section 71B."
    else:
        said += " The Act carries forward no loss from other sources, except one from owning and maintaining race horses (section 74A)."
    return said
