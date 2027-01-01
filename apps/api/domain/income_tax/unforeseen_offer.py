"""The tax each capital-gains register transfer adds, offered as a candidate for §234C(1)'s proviso (POST-A-075).

The register's per-transfer figure (`compute_capital_gains`) is the statutory rate on ONE gain with the §112A exemption taken off that
one gain. Two things make that wrong for a year with more than one transfer or a large gain, and both are read here from the
FY-versioned rate registry (`statutory_rates`) and from nothing else:

* **The §112A exemption is annual.** Income-tax Act §112A exempts the first slice of the assessee's aggregate LTCG on listed equity
  for the year, not of each transfer. The transfers are taken in the order they arose, against the running total of the year's
  §112A gains and losses: each gain carries what the running total's tax reaches above the highest the earlier gains already
  reached, never above the tax on the year's net total. So the exemption is used once, by the first gains, a loss in the section
  nets in its place, a gain that only makes good an earlier loss carries nothing, and the amounts add up to the tax on the year's
  net §112A gain exactly (a running difference that is allowed to fall on a loss would offer the same tax twice). It attaches the
  tax to the EARLIEST gains, which excuses the fewest instalments under §234C(1)'s proviso. (Set-off against other heads, and
  losses brought forward, are not known to the register and are not applied.)
* **Surcharge.** For a gain taxed under §111A, §112A or §112 the surcharge is capped at the registry's
  `capital_gains_surcharge_cap_percent` whatever the assessee's bracket; the bracket is decided by the year's TOTAL income, which
  the register does not hold. It is applied only where the caller states that income, from the registry's own brackets and cap, and
  never from marginal relief (not modelled and said). The registry's brackets are the slab path's (`itr_engine` charges them to the
  four `assessee.SLAB_KINDS`), so a firm, an LLP, a company or a client whose tax basis is not known is offered NO surcharge and
  the sentence says why. A crypto asset's (§115BBH) has a surcharge that depends on the regime, which is not known, so
  none is offered for it. A gain at the assessee's own slab rate (§50AA, and any other short-term one) is offered with no tax at all.

A year the registry does not hold is NOT filled with another year's figure: the figure stays the register's own (as before) and the
sentence from `statutory_rates.fy_rate_gap` says what was not applied. A year it holds but has not verified is applied and says so.
Prepare-only: every candidate is the CA's to include, edit or reject.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.income_tax import statutory_rates as sr
from domain.income_tax.assessee import SLAB_KINDS, AssesseeKind, is_entity
from domain.money_sentence import rupee_whole_text

_S112A = "Section 112A"


def _is_capped(section_ref: str) -> bool:
    """Whether the gain is one of the three sections whose surcharge the registry caps (its own comment on
    `capital_gains_surcharge_cap_percent`). The engine words s.112 with the law of the day of sale, "Section 112 (Finance (No. 2)
    Act 2024)", so an exact match missed every s.112 gain from 23-07-2024: no surcharge was offered on one until 25-12-2026."""
    return section_ref in ("Section 111A", _S112A) or _is_s112(section_ref)


def _is_s112(section_ref: str) -> bool:
    return section_ref == "Section 112" or section_ref.startswith("Section 112 (")


@dataclass(frozen=True)
class Transfer:
    register_id: Optional[str]
    sale_date: str                    # ISO date
    section_ref: str                  # CapitalGainsResult.section_ref
    gain_paise: int                   # may be negative: a loss nets against the section's running total
    engine_tax_paise: Optional[int]   # the register's own tax on this transfer alone, before cess; None at the assessee's own slab rate


@dataclass(frozen=True)
class Offer:
    register_id: Optional[str]
    tax_before_surcharge_paise: Optional[int]
    surcharge_paise: int
    tax_paise: Optional[int]          # including cess; None where the tax is at the assessee's own slab rate (POST-A-998)
    surcharge_rate_percent: Optional[int]


def _round_half_up(numerator: int, denominator: int) -> int:
    return (numerator * 2 + denominator) // (2 * denominator)


def _percent(bps: int) -> str:
    """A rate held in basis points as a person reads it: 1250 -> "12.5%"."""
    from domain.money_text import percent_text
    return percent_text(bps)


def _s112a_tax_by_transfer(transfers: list[Transfer], held: sr.FYTaxRates, fy: str, notes: list[str]) -> dict[int, int]:
    """The tax before surcharge each s.112A transfer carries, by its place in `transfers`, with the year's exemption used once.

    A year whose rates changed on a day inside it (FY 2024-25, 23-07-2024; POST-A-721) charges each transfer the rate of its own
    date. A net loss at one rate and the annual exemption both come off the higher-rate gains first: the Act fixes no order
    between the two limbs of s.112A(2)(i), so this is the allocation that charges least, and a note says so."""
    order = sorted((i for i, t in enumerate(transfers) if t.section_ref == _S112A),
                   key=lambda i: (transfers[i].sale_date, str(transfers[i].register_id)))
    split = held.capital_gains_before_split
    split_day = split.transfers_before.isoformat() if split is not None else ""

    def rate_of(i: int) -> int:
        if split is not None and transfers[i].sale_date[:10] < split_day:
            return split.ltcg_112a_rate_bps
        return held.ltcg_112a_rate_bps

    def tax_on(sums: dict[int, int]) -> int:
        """The tax on the year's s.112A gains so far, given as rate -> net gain at that rate. With one rate it is
        max(0, total - exemption) x rate."""
        cut = held.ltcg_112a_exemption_paise - sum(v for v in sums.values() if v < 0)
        numerator = 0
        for r in sorted((r for r, v in sums.items() if v > 0), reverse=True):
            take = min(cut, sums[r])
            cut -= take
            numerator += (sums[r] - take) * r
        return _round_half_up(numerator, 10_000)

    # A high-water mark capped at the year's own figure: what a gain carries is what the running total's tax reaches above the
    # most already offered. A running DIFFERENCE fell with a loss and so offered the same tax again on the next gain.
    year_sums: dict[int, int] = {}
    for i in order:
        year_sums[rate_of(i)] = year_sums.get(rate_of(i), 0) + transfers[i].gain_paise
    year_tax = tax_on(year_sums)
    before: dict[int, int] = {}
    running: dict[int, int] = {}
    offered = 0
    for i in order:
        running[rate_of(i)] = running.get(rate_of(i), 0) + transfers[i].gain_paise
        reached = min(tax_on(running), year_tax)
        before[i] = max(0, reached - offered)
        offered = max(offered, reached)
    if order:
        notes.append(
            f"The {rupee_whole_text(held.ltcg_112a_exemption_paise)} §112A exemption is annual: it is used once, by the first "
            "listed-equity long-term gains of the year "
            "in date order, and a §112A loss nets against them in its place, so the amounts add up to the tax on the year's "
            "net §112A gain and a gain that only makes good an earlier loss carries nothing. Set-off of other losses and "
            "brought-forward losses is not known to the register and is not applied.")
    if order and split is not None:
        notes.append(
            f"FY {fy} charges a §112A gain {_percent(split.ltcg_112a_rate_bps)} on a transfer before "
            f"{split.transfers_before.day} {split.transfers_before.strftime('%B %Y')} and "
            f"{_percent(held.ltcg_112a_rate_bps)} from that day. The exemption and a §112A loss are taken against the gains "
            "at the higher rate first; the Act fixes no order between the two.")
    return before


def offer(transfers: list[Transfer], fy: str, total_income_paise: Optional[int], *,
          assessee_kind: Optional[AssesseeKind]) -> tuple[list[Offer], list[str]]:
    """(one Offer per transfer, in the order given, and the sentences saying what was and was not applied).

    `assessee_kind` is `assessee.assessee_kind_for_entity_type`'s answer for the client (None where it has no tax basis recorded),
    and has no default: the surcharge ladder held here is the slab path's, and a caller that forgot to say whose gains these are
    must not be given an individual's."""
    notes: list[str] = []
    # A trust is on the slabs or at the maximum marginal rate by its deed (`trust_basis`), which the register does not hold.
    ladder_applies = assessee_kind in SLAB_KINDS and assessee_kind != "trust"
    held = sr.RATES_BY_FY.get(fy)
    gap = sr.fy_rate_gap(fy)
    if gap:
        notes.append(gap)
    rates = held if held is not None else sr.rates_for(fy)      # cess only, for a year the registry lacks (the gap above says so)

    before: dict[int, Optional[int]] = {}
    if held is None:
        notes.append(
            f"The registry holds no rates for FY {fy}, so the annual §112A exemption and the surcharge are NOT applied and each "
            "gain is shown at the register's own per-transfer figure; the §112A exemption in it is taken once per transfer, "
            "which overstates the exemption for a year with several.")
        for i, t in enumerate(transfers):
            before[i] = t.engine_tax_paise
    else:
        before.update(_s112a_tax_by_transfer(transfers, held, fy, notes))
        for i, t in enumerate(transfers):
            before.setdefault(i, t.engine_tax_paise)

    out: list[Offer] = []
    for i, t in enumerate(transfers):
        worked = before[i]
        if worked is None:
            out.append(Offer(t.register_id, None, 0, None, None))
            continue
        tax = max(0, worked)
        rate: Optional[int] = None
        surcharge = 0
        if held is not None and ladder_applies and total_income_paise is not None and _is_capped(t.section_ref):
            # In FY 2021-22 the 15% limit named s.111A and s.112A and not s.112 (POST-A-959).
            capped = None if _is_s112(t.section_ref) and not held.s112_gains_are_capped else held.capital_gains_surcharge_cap_percent
            rate, _ = sr.resolve_surcharge_bracket(total_income_paise, held.surcharge_brackets, capped)
            surcharge = tax * rate // 100
        out.append(Offer(t.register_id, tax, surcharge, tax + surcharge + sr.cess_paise(tax + surcharge, rates), rate))

    if any(_is_capped(t.section_ref) for t in transfers) and not (assessee_kind is not None and is_entity(assessee_kind)):
        notes.append(
            "It leaves out any basic exemption the slab income did not use, so the tax shown can be higher than the computation's.")
    if held is not None:
        if not ladder_applies:
            notes.append(
                "Surcharge is NOT included: the registry's surcharge brackets are the ones the computation charges an individual, a "
                "HUF, an AOP or a BOI, and this client is a trust, a society, a firm, an LLP or a company, or has no entity type this software can tax. "
                "Take the surcharge from the computation.")
        elif total_income_paise is None:
            notes.append(
                "Surcharge is NOT included: its bracket depends on the year's total income, which the register does not hold. "
                "Give the year's total income to include it.")
        else:
            notes.append(
                "Surcharge is included at the registry's bracket for the total income given, capped for §111A"
                + (", §112A and §112 " if held.s112_gains_are_capped else " and §112A ") + "gains; marginal relief is not modelled.")
            if any(not _is_capped(t.section_ref) and t.engine_tax_paise is not None for t in transfers):
                notes.append(
                    "A crypto asset's gain under section 115BBH carries no surcharge here: it depends on the regime, which is not known.")
    return out, notes
