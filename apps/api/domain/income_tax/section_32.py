"""
IT Act 1961, §32 — depreciation on a BLOCK OF ASSETS.

WHY THIS EXISTS

Depreciation is charged twice in every Indian business's books, on two systems
that are not two rates for one calculation:

    Companies Act 2013, Schedule II — per ASSET, over its useful life. This is
    what routers/fixed_assets.py computes and what the accounts carry.

    IT Act 1961, §32 — per BLOCK, at a rate fixed for the block, on the block's
    written-down value. Assets lose their identity inside the block; there is
    no per-asset life at all, and no per-asset written-down value.

The difference between them is usually the largest single line in the
book-to-tax bridge, and `domain/income_tax/book_to_tax_bridge.py` said in its
own docstring, from the day it was written until 12 September 2026, that
"NOTHING IN THIS CODEBASE IMPLEMENTS THE SECOND ONE". This is the second one,
and that docstring now says so.

WHAT §32 ACTUALLY SAYS, IN THE ORDER IT SAYS IT

  §2(11) defines a block as a group of assets of the SAME NATURE carrying the
  SAME RATE of depreciation. So "which block" and "what rate" are one fact, not
  two.

  §43(6)(c) gives the written-down value of a block at the end of the year:
  opening WDV, PLUS the actual cost of assets acquired and falling in that
  block during the year, MINUS the moneys payable in respect of any asset of
  that block sold, discarded, demolished or destroyed — the reduction being
  limited so the block cannot go below nil.

  The SECOND PROVISO to §32(1) halves the rate where an asset is acquired by
  the assessee during the previous year AND put to use for less than 180 days
  in that year. Note the conjunction: it is put-to-use that counts, and an
  asset bought in March and put to use the following June gets nothing at all
  this year, not half.

  §50 turns the block's collapse into a CAPITAL GAIN. Where the moneys payable
  exceed the block's WDV plus additions AND what the sales cost (sub-section
  (1)(i)), the excess is a SHORT-TERM capital gain; and where the block ceases to exist because every asset in it has gone,
  whatever remains is a short-term capital loss (or the excess a gain), and no
  depreciation is allowed on it that year.

WHAT THIS MODULE REFUSES TO DECIDE, AND WHY EACH ONE IS A HUMAN STEP

  * THE RATE. Appendix I to the Income-tax Rules is a long statutory table with
    a dozen plant-and-machinery classes in it, and this repository's rule is
    that such data is entered by a human rather than written from memory
    (CLAUDE.md, "The other statutory data a human has to supply"). A block IS a
    rate under §2(11), so the CA who decides which block an asset falls in has
    already decided its rate. The block carries it; this module holds no table
    and cannot silently apply a wrong one.

  * WHETHER THE BLOCK STILL EXISTS. §50's second limb turns on whether any
    asset of the block remains, which is a fact about the register and not
    about the money: a block can have a positive WDV and no assets left. It is
    told, never inferred, and the caller that cannot say gets a named gap.

  * WHAT THE SALES COST. §50(1)(i) and §48(i) take "expenditure incurred wholly
    and exclusively in connection with such transfer" off, and §43(6)(c) does
    not: so it never moves the depreciation, and is asked only where §50 makes a
    gain or a loss. The figure waits for it; the allowance does not.

  * ADDITIONAL DEPRECIATION under §32(1)(iia). It is 20% of the actual cost of
    NEW plant and machinery, and it reaches only an assessee engaged in the
    manufacture or production of an article or thing (or in the generation,
    transmission or distribution of power), and not one who has opted into
    §115BAA or §115BAB. None of those three facts is held anywhere in this
    product. It is claimed only where the caller says so, per addition, and
    otherwise reported as not claimed rather than quietly forgone.

  * THE OPENING WDV. It comes off last year's return, and in the first year
    this software covers a client there is nothing here to derive it from.

THE THIRD PROVISO, CARRIED BOTH WAYS (POST-A-114, read 19-12-2026 IST)

  "where an asset referred to in clause (iia) ... is acquired by the assessee
  during the previous year and is put to use for the purposes of business for a
  period of less than one hundred and eighty days in that previous year, and the
  deduction under this sub-section in respect of such asset is restricted to
  fifty per cent of the amount calculated at the percentage prescribed for an
  asset under clause (iia) for that previous year, then, the deduction for the
  balance fifty per cent ... shall be allowed under this sub-section in the
  immediately succeeding previous year in respect of such asset"
  (§32(1), third proviso; the 2025 Act's s.33(9)(b) in the same terms:
  "10% of the actual cost shall be allowed in the immediately succeeding tax
  year"). So a block's answer says what it CARRIES to next year (the other half
  of each such asset's 20 per cent, where this year's half was allowed) and
  takes what was CARRIED IN from last year, which the caller supplies
  (`Block.brought_forward_additional_paise`). The carried amount is the
  statutory balance, carried where the block survived the year (a block closed
  under §50 allowed no deduction, so nothing was "restricted to fifty per
  cent"); where the block's written-down value held this year's figure down,
  the full balance is still carried and that is said, because the proviso does
  not say whether the cap reaches the balance. The amount carried in is allowed
  only as far as the block's written-down value goes, and only while the block
  survives, and anything held back is said.

Integer paise throughout — never float.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Iterable, Optional, Sequence

#: The second proviso to §32(1): "acquired by the assessee during the previous
#: year and is put to use for the purposes of business or profession for a
#: period of less than one hundred and eighty days in that previous year".
#: Derived from the year's own end rather than stated as "3 October", because
#: the boundary moves in a leap previous year and a hardcoded date would be a
#: day wrong in one year out of four.
HALF_RATE_DAYS = 180


def half_rate_cutoff(fy_end: date) -> date:
    """The last put-to-use date that still earns the FULL rate.

    An asset put to use on day D is used for (fy_end − D + 1) days, so the full
    rate needs D ≤ fy_end − 179 days.
    """
    return fy_end - timedelta(days=HALF_RATE_DAYS - 1)


@dataclass(frozen=True)
class Addition:
    """One asset acquired during the year and falling into this block.

    `put_to_use_date` is NOT the purchase date, and the difference is the whole
    of the second proviso: an asset bought in February and put to use in May
    belongs to the NEXT previous year entirely. A caller that has only a
    purchase date should say so rather than passing it here as if it were the
    other thing — see `Block.gaps`.
    """
    label: str
    cost_paise: int
    put_to_use_date: Optional[date] = None
    #: §32(1)(iia). True only where the CA has determined that this is new
    #: plant or machinery AND the assessee qualifies. Never inferred.
    additional_depreciation_eligible: bool = False


@dataclass(frozen=True)
class Deletion:
    """An asset of this block sold, discarded, demolished or destroyed.

    §43(6)(c)(i)(B) reduces the block by "the moneys payable in respect of" it —
    the sale consideration, NOT the asset's book value and not its cost. An
    asset scrapped for nothing reduces the block by nothing, and still leaves
    the block.
    """
    label: str
    moneys_payable_paise: int


@dataclass(frozen=True)
class Block:
    """One block of assets: a nature and a rate, under §2(11)."""
    key: str
    #: Per cent, as Appendix I states it — 15 for plant and machinery, 40 for
    #: computers. Supplied, because a block IS its rate.
    rate_percent: int
    opening_wdv_paise: int
    additions: tuple[Addition, ...] = ()
    deletions: tuple[Deletion, ...] = ()
    #: §50's second limb. False means every asset of the block has gone, which
    #: makes the whole remaining balance a short-term capital loss and allows no
    #: depreciation. None, and the default, means nobody has said: a block an asset
    #: left this year then waits for the answer (`compute_block`).
    assets_remain: Optional[bool] = None
    #: The third proviso to §32(1) (s.33(9)(b) of the 2025 Act): the balance half
    #: of the §32(1)(iia) additional depreciation on this block's assets that were
    #: put to use for less than 180 days in the IMMEDIATELY PRECEDING year. The
    #: caller supplies it, from last year's own working; nil where there is none.
    brought_forward_additional_paise: int = 0
    #: What it cost to sell the assets that left the block this year: §50(1)(i) and, where the block has gone, §48(i). None, and the
    #: default, means nobody has said, and the §50 figure then waits for it. Nil is an answer.
    transfer_expense_paise: Optional[int] = None


@dataclass(frozen=True)
class BlockResult:
    key: str
    rate_percent: int
    opening_wdv_paise: int
    additions_full_rate_paise: int
    additions_half_rate_paise: int
    additions_not_put_to_use_paise: int
    deletions_paise: int
    wdv_before_depreciation_paise: int
    #: None, with every other figure §50 would change, while `waits`: an asset left the block and nobody has said whether any remains.
    depreciation_paise: Optional[int]
    additional_depreciation_paise: Optional[int]
    closing_wdv_paise: Optional[int]
    #: §50. Positive is a short-term capital GAIN, negative a short-term LOSS. None while `waits`, and while what the sales cost is asked.
    short_term_capital_gain_paise: Optional[int]
    gaps: tuple[str, ...] = ()
    waits: bool = False
    # THE WORKING BEHIND THE ALLOWANCE (POST-A-070). The block's schedule on the return (Schedule DPM and DOA) shows the base each
    # rate was applied to and the moneys payable taken out of each, and the engine already computed all of it on its way to
    # `depreciation_paise`; it is carried out rather than recomputed by the caller, because a second copy of the order in which
    # the moneys payable bite is how the schedule and the allowance come to disagree. Nil where no depreciation was allowed
    # (§50 closed the block), since no base was depreciated.
    realization_against_full_paise: int = 0
    realization_against_half_paise: int = 0
    depreciation_base_full_paise: Optional[int] = 0
    depreciation_base_half_paise: Optional[int] = 0
    #: None where the split cannot be stated: the allowance was held down to what the block still had (a block cannot go below
    #: nil), so the two rates' shares of it are not what the rate arithmetic gives and apportioning them would be invented.
    depreciation_at_full_rate_paise: Optional[int] = 0
    depreciation_at_half_rate_paise: Optional[int] = 0
    additional_on_full_rate_additions_paise: Optional[int] = 0
    additional_on_half_rate_additions_paise: Optional[int] = 0
    #: The third proviso: the balance half carried IN from last year and allowed this year (it is §32(1)(iia) depreciation of this
    #: year, in its own column of the return's schedule), and the balance half this year's half-year additions carry OUT to next year.
    additional_brought_forward_paise: Optional[int] = 0
    additional_carried_forward_paise: Optional[int] = 0
    #: What selling the assets that left this year cost. Nil where none left, None where nobody has said, asked or not.
    transfer_expense_paise: Optional[int] = 0
    #: The question what the sales cost, where §50 made a gain or a loss and nobody has said. Also in `gaps`; the allowance does not turn on it.
    selling_cost_question: Optional[str] = None

    @property
    def total_allowance_paise(self) -> Optional[int]:
        return None if self.waits else total((self.depreciation_paise, self.additional_depreciation_paise, self.additional_brought_forward_paise))


def total(parts: Iterable[Optional[int]]) -> Optional[int]:
    """The sum of the parts, and None where any part is not known: never the sum of the ones that are."""
    known = list(parts)
    return None if any(p is None for p in known) else sum(p for p in known if p is not None)


def third_proviso_balance(cost_paise: int) -> int:
    """The balance the third proviso to §32(1) carries for one machine: the other half of its 20 per cent (POST-A-114)."""
    return _pct(cost_paise, 20, half=True)


def _money(paise: int) -> str:
    """A rupee figure for a sentence a person reads, by the product's one sentence formatter (a sentence names rupees)."""
    from domain.money_sentence import rupee_text
    return rupee_text(paise)


def _pct(amount: int, rate_percent: int, *, half: bool = False) -> int:
    """rate% of an amount, in whole paise, rounded half up.

    Integer arithmetic throughout (CLAUDE.md). The halving is applied to the
    RATE, which is what the proviso says, rather than to the resulting
    depreciation — the two differ by a paise on odd figures and the statute is
    unambiguous about which it means.
    """
    numerator = amount * rate_percent
    denominator = 200 if half else 100
    if numerator < 0:
        return -((-numerator + denominator // 2) // denominator)
    return (numerator + denominator // 2) // denominator


def _third_proviso(block: Block, *, block_survives: bool, room: int, carried_out: int, gaps: list[str],
                   capped: bool = False) -> tuple[int, int]:
    """THE THIRD PROVISO, BOTH WAYS (POST-A-114): (the balance carried in from last year and allowed, the balance carried out).

    What was carried in is allowed while the block survives and as far as its written-down value goes (`room`, what is left after
    this year's own depreciation); what this year's half-year additions carry out is the statutory balance, but only where this
    year's half was allowed, which is the proviso's condition ("and the deduction ... is restricted to fifty per cent"). Anything
    held back is said in `gaps`.
    """
    bf_in = max(0, int(block.brought_forward_additional_paise or 0))
    bf_allowed = 0
    if bf_in:
        if not block_survives:
            gaps.append(
                f"{_money(bf_in)} of §32(1)(iia) additional depreciation carried in from last year under the third proviso is not "
                f"allowed here: the block closed under §50 this year and allowed no depreciation. The proviso allows the balance "
                f"\"in respect of such asset\" and does not say what becomes of it when the block ceases; the CA decides.")
        else:
            bf_allowed = min(bf_in, max(0, room))
            if bf_allowed < bf_in:
                gaps.append(
                    f"Only {_money(bf_allowed)} of the {_money(bf_in)} of §32(1)(iia) additional depreciation carried in from last "
                    f"year is allowed: the block's written-down value goes no further. The proviso does not say what becomes of the "
                    f"rest; the CA decides.")
    if carried_out and not block_survives:
        gaps.append(
            f"{_money(carried_out)}, the other half of this year's §32(1)(iia) additional depreciation on assets put to use for "
            f"less than 180 days, is not carried to next year: the block closed under §50 and allowed none this year, and the "
            f"third proviso carries the balance only where this year's deduction was restricted to half.")
        carried_out = 0
    if carried_out and capped:
        gaps.append(
            f"This year's §32(1)(iia) additional depreciation was held down by the block's written-down value. The full "
            f"{_money(carried_out)} balance under the third proviso is carried to next year; the proviso does not say whether "
            f"the cap reaches the balance, so the CA decides.")
    return bf_allowed, carried_out


def compute_block(block: Block, *, fy_end: date) -> BlockResult:
    """§32 depreciation for one block for one previous year.

    WHETHER ANY ASSET OF THE BLOCK REMAINS IS ASKED, NOT TAKEN (POST-A-998). §50's second limb reaches a block that "ceases to exist
    ... for the reason that all the assets in that block are transferred during the previous year", so the question arises only in a
    year something left it. Both answers are worked: where they give one figure that is the figure, and where they do not the block has
    none, and the question carries both. Until then the block was taken to survive.
    """
    if block.assets_remain is not None or not block.deletions:
        return _worked(block, fy_end=fy_end)
    kept = _worked(replace(block, assets_remain=True), fy_end=fy_end)
    gone = _worked(replace(block, assets_remain=False), fy_end=fy_end)
    if replace(kept, gaps=()) == replace(gone, gaps=()):
        return kept
    return replace(
        kept, waits=True, gaps=tuple(g for g in kept.gaps if g in gone.gaps) + (
            f"An asset of this block was sold or discarded this year. Does any asset of the block remain at the year end? If one does, the "
            f"allowance is {_money(kept.total_allowance_paise or 0)}. If none does, {_without_a_block(block, gone)}",),
        # What §50's second limb changes: none of it is given while the question is open.
        depreciation_paise=None, additional_depreciation_paise=None, closing_wdv_paise=None, short_term_capital_gain_paise=None,
        transfer_expense_paise=None, selling_cost_question=None,
        depreciation_base_full_paise=None, depreciation_base_half_paise=None, depreciation_at_full_rate_paise=None,
        depreciation_at_half_rate_paise=None, additional_on_full_rate_additions_paise=None, additional_on_half_rate_additions_paise=None,
        additional_brought_forward_paise=None, additional_carried_forward_paise=None)


def _without_a_block(block: Block, gone: BlockResult) -> str:
    """What §50's second limb makes of the block, for the question whether any asset of it remains."""
    left = -gone.wdv_before_depreciation_paise - (block.transfer_expense_paise or 0)
    cost = ", and what the sales cost besides," if block.transfer_expense_paise is None else ""
    return (f"§50 makes the {_money(abs(left))} {'left' if left <= 0 else 'above it'}{cost if left <= 0 else ''} a short-term capital "
            f"{'loss' if left <= 0 else 'gain'} and no depreciation is allowed.")


_SELLING_COST_ASKED = (
    "What did selling the assets that left this block cost: the brokerage, a lawyer's fee, taking them down for the buyer? §50 takes what "
    "was spent wholly and exclusively on the sale off the price. Enter 0 if nothing was spent. The gain or loss waits for it; the "
    "depreciation does not turn on it.")


def _under_section_50(block: Block, wdv_before: int) -> Optional[int]:
    """The §50 gain or loss of a block that closed this year, or None while nobody has said what the sales cost.

    TWO LIMBS. Sub-section (1) charges only an EXCESS, so the cost of selling can bring it to nil and no further; under sub-section (2)
    the block has gone and the result is worked by §48, which a cost of selling can turn into a loss.
    """
    if block.transfer_expense_paise is None and block.deletions:
        return None
    result = -wdv_before - (block.transfer_expense_paise or 0)
    return result if block.assets_remain is False else max(0, result)


def _worked(block: Block, *, fy_end: date) -> BlockResult:
    """One block's year once it is known whether the block survives it."""
    gaps: list[str] = []
    cutoff = half_rate_cutoff(fy_end)
    fy_start = date(fy_end.year - 1, 4, 1)

    full, half, not_yet = 0, 0, 0
    additional = 0
    carried_out = 0
    additional_full, additional_half = 0, 0
    for a in block.additions:
        if a.put_to_use_date is None:
            # Not assumed either way. Half the rate would under-allow and the
            # full rate would over-allow, and both look like an answer.
            gaps.append(
                f"{a.label}: no put-to-use date, so the second proviso to §32(1) "
                f"could not be applied. The addition is excluded from the "
                f"depreciable base — supply the date it was put to use.")
            not_yet += a.cost_paise
            continue
        if a.put_to_use_date > fy_end:
            # Bought this year, put to use in the next. §32 allows nothing on it
            # this year — not half.
            not_yet += a.cost_paise
            continue
        if a.put_to_use_date < fy_start:
            gaps.append(
                f"{a.label}: put to use before this previous year began, so it "
                f"is not an addition of this year. Check the opening written-down "
                f"value instead.")
            not_yet += a.cost_paise
            continue
        if a.put_to_use_date <= cutoff:
            full += a.cost_paise
        else:
            half += a.cost_paise
        if a.additional_depreciation_eligible:
            # §32(1)(iia): 20 per cent of actual cost, halved where the asset was
            # put to use for less than 180 days — and the other half is allowed
            # in the FOLLOWING year under the third proviso, carried out below.
            if a.put_to_use_date <= cutoff:
                additional += _pct(a.cost_paise, 20)
                additional_full += _pct(a.cost_paise, 20)
            else:
                additional += _pct(a.cost_paise, 20, half=True)
                additional_half += _pct(a.cost_paise, 20, half=True)
                # The balance fifty per cent: the same half of the same 20 per cent.
                carried_out += _pct(a.cost_paise, 20, half=True)

    deletions = sum(d.moneys_payable_paise for d in block.deletions)

    # §43(6)(c): opening + additions − moneys payable. The reduction bites the
    # full-rate part of the block first; only what it cannot absorb there
    # reaches the half-rate additions. Doing it the other way round would allow
    # depreciation at the full rate on money the block no longer has.
    base_full = block.opening_wdv_paise + full
    remaining_deduction = deletions
    take = min(base_full, remaining_deduction)
    base_full -= take
    remaining_deduction -= take
    base_half = max(0, half - remaining_deduction)
    remaining_deduction -= (half - base_half)

    wdv_before = block.opening_wdv_paise + full + half - deletions
    realization_full = take
    realization_half = half - base_half

    # §50. Two limbs, and they are different questions.
    stcg: Optional[int] = 0
    depreciation = 0
    block_survives = True
    # What the rates were applied to, and what each gave. Left at nil where §50 closed the block: nothing was depreciated.
    dep_base_full, dep_base_half = 0, 0
    dep_full: Optional[int] = 0
    dep_half: Optional[int] = 0
    addl_full: Optional[int] = 0
    addl_half: Optional[int] = 0
    if wdv_before < 0:
        # The moneys payable exceeded the block. The excess is a short-term
        # capital gain and the block closes at nil; no depreciation is allowed.
        stcg = _under_section_50(block, wdv_before)
        additional = 0
        block_survives = False
    elif block.assets_remain is False:
        # The block has ceased to exist. Whatever is left is a short-term
        # capital LOSS, and again nothing is depreciated.
        stcg = _under_section_50(block, wdv_before)
        additional = 0
        block_survives = False
    else:
        dep_base_full, dep_base_half = base_full, base_half
        dep_full = _pct(base_full, block.rate_percent)
        dep_half = _pct(base_half, block.rate_percent, half=True)
        depreciation = dep_full + dep_half
        # A block cannot be depreciated below nil.
        depreciation = min(depreciation, max(0, wdv_before))
        if depreciation != dep_full + dep_half:
            dep_full = dep_half = None
        addl_full, addl_half = additional_full, additional_half
        additional = min(additional, max(0, wdv_before - depreciation))
        if additional != addl_full + addl_half:
            addl_full = addl_half = None

    asked = _SELLING_COST_ASKED if stcg is None else None
    if asked:
        gaps.append(asked)
    bf_allowed, carried_out = _third_proviso(block, block_survives=block_survives, room=wdv_before - depreciation - additional,
                                             carried_out=carried_out, gaps=gaps,
                                             capped=block_survives and additional < additional_full + additional_half)

    # Where §50 has applied, the block is GONE — the whole balance has become a
    # short-term capital gain or loss and there is nothing left to carry into
    # next year's opening written-down value. Leaving the money in would let the
    # same amount be relieved twice: once as a capital loss, then again as
    # depreciation in every year that followed.
    closing = 0 if not block_survives else max(0, wdv_before - depreciation - additional - bf_allowed)

    return BlockResult(
        key=block.key,
        rate_percent=block.rate_percent,
        opening_wdv_paise=block.opening_wdv_paise,
        additions_full_rate_paise=full,
        additions_half_rate_paise=half,
        additions_not_put_to_use_paise=not_yet,
        deletions_paise=deletions,
        wdv_before_depreciation_paise=wdv_before,
        depreciation_paise=depreciation,
        additional_depreciation_paise=additional,
        closing_wdv_paise=closing,
        short_term_capital_gain_paise=stcg,
        gaps=tuple(gaps),
        realization_against_full_paise=realization_full,
        realization_against_half_paise=realization_half,
        depreciation_base_full_paise=dep_base_full,
        depreciation_base_half_paise=dep_base_half,
        depreciation_at_full_rate_paise=dep_full,
        depreciation_at_half_rate_paise=dep_half,
        additional_on_full_rate_additions_paise=addl_full,
        additional_on_half_rate_additions_paise=addl_half,
        additional_brought_forward_paise=bf_allowed,
        additional_carried_forward_paise=carried_out,
        transfer_expense_paise=block.transfer_expense_paise if block.deletions else 0,
        selling_cost_question=asked,
    )


@dataclass(frozen=True)
class Section32Result:
    blocks: tuple[BlockResult, ...]
    #: A total is None while any block waits for its answer (`BlockResult.waits`).
    depreciation_paise: Optional[int]
    additional_depreciation_paise: Optional[int]
    short_term_capital_gain_paise: Optional[int]
    gaps: tuple[str, ...]
    #: The third proviso: carried in from last year and allowed, and carried out to next year (POST-A-114).
    additional_brought_forward_paise: Optional[int] = 0
    additional_carried_forward_paise: Optional[int] = 0

    @property
    def total_allowance_paise(self) -> Optional[int]:
        """What the book-to-tax bridge deducts as depreciation under §32."""
        return total((self.depreciation_paise, self.additional_depreciation_paise, self.additional_brought_forward_paise))


def compute(blocks: Sequence[Block], *, fy_end: date) -> Section32Result:
    """§32 for every block of one assessee for one previous year.

    The §50 figures are NOT netted into the allowance. A short-term capital gain
    on a block is a capital gain — it belongs in the capital gains schedule and
    is taxed there, and folding it into the depreciation line would hide it in a
    number nobody reads as a gain.
    """
    results = tuple(compute_block(b, fy_end=fy_end) for b in blocks)
    return Section32Result(
        blocks=results,
        depreciation_paise=total(r.depreciation_paise for r in results),
        additional_depreciation_paise=total(r.additional_depreciation_paise for r in results),
        short_term_capital_gain_paise=total(r.short_term_capital_gain_paise for r in results),
        gaps=tuple(g for r in results for g in r.gaps),
        additional_brought_forward_paise=total(r.additional_brought_forward_paise for r in results),
        additional_carried_forward_paise=total(r.additional_carried_forward_paise for r in results),
    )

