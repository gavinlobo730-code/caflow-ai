"""
IT-09 ≡ FA-06: §32 block-of-assets depreciation, which existed nowhere.

WHAT WAS MISSING

`domain/income_tax/book_to_tax_bridge.py` says in its own docstring that
depreciation is charged twice on two different systems, that the difference is
usually the largest single line in the bridge, and that "NOTHING IN THIS
CODEBASE IMPLEMENTS THE SECOND ONE". A grep for 'block of assets' returned that
docstring and nothing else. `build_bridge` therefore took the §32 figure as an
Optional input and marked itself INCOMPLETE whenever it was absent — which was
always, because no router imported it either.

This is the second system.

WHAT §32 IS, AS AGAINST SCHEDULE II

    Schedule II  per ASSET, over its useful LIFE. Each asset has its own
                 written-down value and its own remaining life.
    §32          per BLOCK, at the block's RATE, on the block's written-down
                 value. Assets lose their identity inside the block entirely.

They are not two rates for one calculation. An asset sold out of a §32 block
does not produce a gain or loss on that asset — it reduces the block by the
moneys payable, and only if that empties or overdraws the block does §50 make a
short-term capital gain of the difference.

WHAT THIS FILE PINS

The four things that are easy to get wrong and expensive to get wrong:

  * the SECOND PROVISO's 180 days, which turns on PUT TO USE and not on
    purchase, and whose boundary moves in a leap previous year;
  * §43(6)(c)'s order — the moneys payable reduce the full-rate part of the
    block before they reach the half-rate additions, because the other order
    allows the full rate on money the block no longer has;
  * §50's two limbs, which are different questions: an overdrawn block is a
    gain, an EMPTIED one is a loss, and a positive written-down value does not
    settle whether any asset remains;
  * every fact the engine refuses to invent — the rate, whether the block still
    exists, §32(1)(iia) eligibility, and an addition with no put-to-use date.
"""
from datetime import date

import pytest


from domain.income_tax.section_32 import (
    Addition, Block, Deletion, Section32Result, compute, compute_block,
    half_rate_cutoff,
)

FY_END = date(2026, 3, 31)          # FY 2025-26
L = 1_00_000_00                     # one lakh in paise


def _block(**kw) -> Block:
    base = {"key": "P&M 15%", "rate_percent": 15, "opening_wdv_paise": 10 * L, "assets_remain": True, "transfer_expense_paise": 0}
    base.update(kw)
    return Block(**base)


# ══════════════════════════════════════════════════════════════════════════════
# The 180-day proviso
# ══════════════════════════════════════════════════════════════════════════════

def test_the_cutoff_is_3_october_in_an_ordinary_year():
    assert half_rate_cutoff(date(2026, 3, 31)) == date(2025, 10, 3)


def test_the_cutoff_moves_in_a_leap_previous_year():
    """1 April 2023 – 31 March 2024 contains 29 February. A hardcoded
    "3 October" would be a day wrong in one year out of four, and the wrong way:
    it would allow the full rate on an asset entitled to half."""
    assert half_rate_cutoff(date(2024, 3, 31)) == date(2023, 10, 4)


def test_an_asset_put_to_use_on_the_cutoff_gets_the_full_rate():
    got = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("Lathe", 10 * L, date(2025, 10, 3)),)), fy_end=FY_END)
    assert got.additions_full_rate_paise == 10 * L
    assert got.depreciation_paise == int(0.15 * 10 * L)


def test_an_asset_put_to_use_a_day_later_gets_half():
    got = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("Lathe", 10 * L, date(2025, 10, 4)),)), fy_end=FY_END)
    assert got.additions_half_rate_paise == 10 * L
    assert got.depreciation_paise == int(0.075 * 10 * L)


def test_it_is_PUT_TO_USE_that_counts_not_the_purchase():
    """The proviso reads "acquired ... AND is put to use ... for a period of
    less than one hundred and eighty days". An asset bought in February and put
    to use in June belongs to the NEXT previous year and gets nothing now — not
    half."""
    got = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("Press", 10 * L, date(2026, 6, 1)),)), fy_end=FY_END)
    assert got.additions_full_rate_paise == 0
    assert got.additions_half_rate_paise == 0
    assert got.additions_not_put_to_use_paise == 10 * L
    assert got.depreciation_paise == 0


def test_an_addition_with_no_put_to_use_date_is_refused_not_guessed():
    """Half would under-allow and full would over-allow, and both look like an
    answer."""
    got = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("Press", 10 * L),)), fy_end=FY_END)
    assert got.depreciation_paise == 0
    assert got.additions_not_put_to_use_paise == 10 * L
    assert any("no put-to-use date" in g for g in got.gaps)


# ══════════════════════════════════════════════════════════════════════════════
# §43(6)(c) — the block's written-down value
# ══════════════════════════════════════════════════════════════════════════════

def test_the_worked_example():
    """Opening ₹10,00,000; a ₹2,00,000 addition in June and ₹1,00,000 in
    December; ₹50,000 of moneys payable on a sale.

        full-rate base  10,00,000 + 2,00,000 − 50,000 = 11,50,000 @ 15%  1,72,500
        half-rate base                        1,00,000 @ 7.5%               7,500
                                                                        ─────────
                                                                        1,80,000
    """
    got = compute_block(_block(
        additions=(Addition("Lathe", 2 * L, date(2025, 6, 1)),
                   Addition("Press", 1 * L, date(2025, 12, 1))),
        deletions=(Deletion("Old drill", 50_000_00),)), fy_end=FY_END)
    assert got.wdv_before_depreciation_paise == 1_250_000_00
    assert got.depreciation_paise == 1_80_000_00
    assert got.closing_wdv_paise == 10_70_000_00
    assert got.short_term_capital_gain_paise == 0


def test_the_moneys_payable_bite_the_FULL_rate_part_first():
    """The order §43(6)(c) implies, and the one that matters. Reducing the
    half-rate additions first would leave the full rate applying to money the
    block no longer has — a larger allowance than the section gives."""
    got = compute_block(_block(
        opening_wdv_paise=1 * L,
        additions=(Addition("New press", 10 * L, date(2025, 12, 1)),),
        deletions=(Deletion("Sold", 1 * L),)), fy_end=FY_END)
    # Full-rate base 1,00,000 absorbed entirely; half-rate base untouched.
    assert got.depreciation_paise == int(0.075 * 10 * L)


def test_a_sale_reduces_the_block_by_the_MONEYS_PAYABLE_not_by_cost():
    """§43(6)(c)(i)(B). An asset scrapped for nothing reduces the block by
    nothing — and still leaves it."""
    got = compute_block(_block(deletions=(Deletion("Scrapped", 0),)), fy_end=FY_END)
    assert got.deletions_paise == 0
    assert got.wdv_before_depreciation_paise == 10 * L


def test_an_asset_is_never_depreciated_individually():
    """The property that separates §32 from Schedule II: two blocks with the
    same total money in them, split differently between assets, depreciate
    identically, because the block is the unit."""
    one = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("A", 10 * L, date(2025, 5, 1)),)), fy_end=FY_END)
    many = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("A", 3 * L, date(2025, 5, 1)),
        Addition("B", 3 * L, date(2025, 6, 1)),
        Addition("C", 4 * L, date(2025, 7, 1)))), fy_end=FY_END)
    assert one.depreciation_paise == many.depreciation_paise


# ══════════════════════════════════════════════════════════════════════════════
# §50 — the block's collapse
# ══════════════════════════════════════════════════════════════════════════════

def test_moneys_payable_over_the_block_is_a_SHORT_TERM_GAIN():
    got = compute_block(_block(
        opening_wdv_paise=5 * L,
        deletions=(Deletion("Sold high", 8 * L),)), fy_end=FY_END)
    assert got.short_term_capital_gain_paise == 3 * L
    assert got.depreciation_paise == 0, "an overdrawn block is not depreciated"
    assert got.closing_wdv_paise == 0


def test_an_EMPTIED_block_is_a_short_term_LOSS_even_with_money_left():
    """§50's second limb, and a different question from the first. A block can
    have a positive written-down value and no assets left — every one sold at a
    loss — and then the balance is a capital loss, not a depreciable base."""
    got = compute_block(_block(
        opening_wdv_paise=5 * L,
        deletions=(Deletion("Sold cheap", 1 * L),),
        assets_remain=False), fy_end=FY_END)
    assert got.wdv_before_depreciation_paise == 4 * L
    assert got.short_term_capital_gain_paise == -4 * L
    assert got.depreciation_paise == 0
    assert got.closing_wdv_paise == 0


@pytest.mark.parametrize("remain, opening, sold, spent, gain", [
    (True, 5 * L, 8 * L, 25_000_00, 3 * L - 25_000_00),     # sub-section (1): the excess, less what the sale cost
    (True, 5 * L, 8 * L, 4 * L, 0),                         # an excess the cost of selling takes up is no gain, and no loss either
    (False, 5 * L, 1 * L, 25_000_00, -(4 * L + 25_000_00)), # sub-section (2) is worked by s.48, which deducts it from a loss too
    (False, 5 * L, 8 * L, 4 * L, -1 * L),
])
def test_what_the_sales_cost_comes_off_what_section_50_makes(remain, opening, sold, spent, gain):
    """§50(1)(i): "expenditure incurred wholly and exclusively in connection with such transfer or transfers". It was not asked, so every
    figure was worked as if selling cost nothing."""
    facts = {"opening_wdv_paise": opening, "deletions": (Deletion("Sold", sold),), "assets_remain": remain}
    got = compute_block(_block(transfer_expense_paise=spent, **facts), fy_end=FY_END)
    assert got.short_term_capital_gain_paise == gain and got.transfer_expense_paise == spent and got.gaps == ()
    asked = compute_block(_block(transfer_expense_paise=None, **facts), fy_end=FY_END)
    assert asked.short_term_capital_gain_paise is None and asked.gaps == (asked.selling_cost_question,)
    assert not asked.waits and asked.total_allowance_paise == got.total_allowance_paise == 0 and asked.closing_wdv_paise == 0
    assert compute([asked_block := _block(transfer_expense_paise=None, **facts)], fy_end=FY_END).short_term_capital_gain_paise is None, asked_block


def test_what_the_sales_cost_is_not_asked_of_a_block_that_goes_on():
    """§43(6)(c) takes the moneys payable off the block and not what the sale cost, so the depreciation is the same whatever it was."""
    sold = {"opening_wdv_paise": 10 * L, "deletions": (Deletion("Sold", 4 * L),)}
    got = compute_block(_block(transfer_expense_paise=None, **sold), fy_end=FY_END)
    assert got.gaps == () and got.short_term_capital_gain_paise == 0 and got.transfer_expense_paise is None
    assert got.total_allowance_paise == compute_block(_block(transfer_expense_paise=1 * L, **sold), fy_end=FY_END).total_allowance_paise
    assert compute_block(_block(transfer_expense_paise=None), fy_end=FY_END).transfer_expense_paise == 0


def test_one_question_at_a_time_where_neither_is_answered():
    """Whether any asset remains decides whether the block closed at all, so it comes first and says what is still to be taken off."""
    sold = {"opening_wdv_paise": 10 * L, "deletions": (Deletion("Sold", 4 * L),), "assets_remain": None}
    (question,) = compute_block(_block(transfer_expense_paise=None, **sold), fy_end=FY_END).gaps
    assert "Does any asset of the block remain" in question and "₹6,00,000.00 left, and what the sales cost besides, a short-term capital loss" in question
    (question,) = compute_block(_block(transfer_expense_paise=1 * L, **sold), fy_end=FY_END).gaps
    assert "₹7,00,000.00 left a short-term capital loss" in question


#: Every figure §50's second limb changes.
_TURNS = ("depreciation_paise", "additional_depreciation_paise", "closing_wdv_paise", "short_term_capital_gain_paise",
          "additional_brought_forward_paise", "additional_carried_forward_paise", "total_allowance_paise")


def test_a_block_something_left_waits_for_whether_any_asset_remains():
    """§50 reaches a block that "ceases to exist ... for the reason that all the assets in that block are transferred during the previous
    year". Money does not answer it, so neither figure is given and the question carries both (POST-A-998). The block was taken to
    survive until then."""
    sold = {"opening_wdv_paise": 10 * L, "deletions": (Deletion("Sold", 4 * L),)}
    kept, gone = (compute_block(_block(assets_remain=v, **sold), fy_end=FY_END) for v in (True, False))
    got = compute_block(_block(assets_remain=None, **sold), fy_end=FY_END)
    assert got.waits and [getattr(got, f) for f in _TURNS] == [None] * len(_TURNS)
    assert got.wdv_before_depreciation_paise == 6 * L and got.deletions_paise == 4 * L
    (question,) = got.gaps
    assert "Does any asset of the block remain at the year end?" in question
    from domain.money_sentence import rupee_text
    assert rupee_text(kept.total_allowance_paise) in question and rupee_text(-gone.short_term_capital_gain_paise) in question
    assert not kept.waits and not gone.waits
    whole = compute([_block(key="A"), _block(key="B", assets_remain=None, **sold)], fy_end=FY_END)
    assert whole.total_allowance_paise is None and whole.short_term_capital_gain_paise is None
    assert whole.blocks[0].depreciation_paise, "a block that is settled keeps its own figure"


def test_the_question_is_not_asked_where_it_changes_nothing():
    """No asset left the block this year, so none of it was transferred; or the sale took the whole value, and nothing is left either way."""
    for facts in ({}, {"additions": (Addition("New", 1 * L, put_to_use_date=date(2025, 5, 1)),)},
                  {"deletions": (Deletion("Sold", 10 * L),), "opening_wdv_paise": 10 * L},
                  {"deletions": (Deletion("Sold", 12 * L),), "opening_wdv_paise": 10 * L}):
        got = compute_block(_block(assets_remain=None, **facts), fy_end=FY_END)
        assert not got.waits and got.gaps == () and got == compute_block(_block(assets_remain=True, **facts), fy_end=FY_END), facts


def test_a_block_is_never_depreciated_below_nil():
    got = compute_block(_block(
        opening_wdv_paise=100, rate_percent=40), fy_end=FY_END)
    assert got.depreciation_paise == 40
    assert got.closing_wdv_paise == 60
    empty = compute_block(_block(opening_wdv_paise=0), fy_end=FY_END)
    assert empty.depreciation_paise == 0 and empty.closing_wdv_paise == 0


# ══════════════════════════════════════════════════════════════════════════════
# §32(1)(iia) additional depreciation
# ══════════════════════════════════════════════════════════════════════════════

def test_additional_depreciation_is_claimed_only_when_it_is_asserted():
    """20% of actual cost, and it reaches only an assessee engaged in
    manufacture or production (or the generation of power) who has not opted
    into §115BAA/§115BAB. None of those facts is held anywhere in this product,
    so it is never inferred from an asset being new plant."""
    silent = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("New press", 10 * L, date(2025, 5, 1)),)), fy_end=FY_END)
    assert silent.additional_depreciation_paise == 0

    claimed = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("New press", 10 * L, date(2025, 5, 1),
                 additional_depreciation_eligible=True),)), fy_end=FY_END)
    assert claimed.additional_depreciation_paise == 2 * L
    assert claimed.total_allowance_paise == int(0.15 * 10 * L) + 2 * L


def test_half_of_it_falls_into_the_following_year_and_the_engine_carries_it():
    """The third proviso. Ten per cent now, ten per cent next year, carried out of the block (POST-A-114)."""
    got = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("New press", 10 * L, date(2025, 12, 1),
                 additional_depreciation_eligible=True),)), fy_end=FY_END)
    assert got.additional_depreciation_paise == 1 * L
    assert got.additional_carried_forward_paise == 1 * L


def test_no_additional_depreciation_on_a_collapsed_block():
    got = compute_block(_block(
        opening_wdv_paise=0,
        additions=(Addition("New press", 1 * L, date(2025, 5, 1),
                            additional_depreciation_eligible=True),),
        deletions=(Deletion("Sold", 5 * L),)), fy_end=FY_END)
    assert got.short_term_capital_gain_paise == 4 * L
    assert got.additional_depreciation_paise == 0


# ══════════════════════════════════════════════════════════════════════════════
# Across blocks
# ══════════════════════════════════════════════════════════════════════════════

def test_blocks_do_not_mix():
    """A gain on one block is not relieved by written-down value in another.
    Each block is its own computation under §2(11)."""
    got = compute([
        _block(key="P&M 15%", rate_percent=15, opening_wdv_paise=10 * L),
        _block(key="Computers 40%", rate_percent=40, opening_wdv_paise=2 * L,
               deletions=(Deletion("Sold", 5 * L),)),
    ], fy_end=FY_END)
    assert got.depreciation_paise == int(0.15 * 10 * L)
    assert got.short_term_capital_gain_paise == 3 * L
    assert [b.key for b in got.blocks] == ["P&M 15%", "Computers 40%"]


def test_the_capital_gain_is_NOT_netted_into_the_allowance():
    """It is a capital gain and belongs in the capital-gains schedule. Folding
    it into the depreciation line would hide it in a number nobody reads as a
    gain — and §74 does not let a capital loss relieve business income anyway."""
    got = compute([_block(opening_wdv_paise=1 * L,
                          deletions=(Deletion("Sold", 4 * L),))], fy_end=FY_END)
    assert got.total_allowance_paise == 0
    assert got.short_term_capital_gain_paise == 3 * L


def test_the_result_carries_every_blocks_gaps():
    got = compute([
        _block(key="A", additions=(Addition("No date", 1 * L),)),
        _block(key="B", assets_remain=None, deletions=(Deletion("Sold", 1),)),
    ], fy_end=FY_END)
    assert len(got.gaps) == 2
    assert isinstance(got, Section32Result)


# ══════════════════════════════════════════════════════════════════════════════
# The rate is supplied, never held
# ══════════════════════════════════════════════════════════════════════════════

def test_the_engine_holds_no_rate_table():
    """Appendix I is a long statutory table and this repository's rule is that
    such data is entered by a human rather than written from memory (CLAUDE.md).
    A block IS a rate under §2(11), so the CA who decides the block has decided
    the rate — and there is nothing here to be silently wrong."""
    import domain.income_tax.section_32 as s32
    numeric = {n: v for n, v in vars(s32).items()
               if n.isupper() and isinstance(v, (dict, list, tuple))}
    assert numeric == {}, f"a rate table crept in: {numeric}"
    assert s32.HALF_RATE_DAYS == 180, "the one statutory number, and it is a period"


def test_every_rate_is_the_block_s_own():
    for rate in (5, 10, 15, 25, 30, 40, 45):
        got = compute_block(_block(rate_percent=rate, opening_wdv_paise=100 * L),
                            fy_end=FY_END)
        assert got.depreciation_paise == rate * L
        assert got.rate_percent == rate


def test_a_collapsed_block_carries_NOTHING_into_next_year():
    """The bug this file caught. Leaving the balance in the block would let the
    same money be relieved twice — once as a §50 capital loss, then again as
    depreciation in every year that followed."""
    emptied = compute_block(_block(
        opening_wdv_paise=5 * L, deletions=(Deletion("Sold cheap", 1 * L),),
        assets_remain=False), fy_end=FY_END)
    overdrawn = compute_block(_block(
        opening_wdv_paise=1 * L, deletions=(Deletion("Sold high", 4 * L),)),
        fy_end=FY_END)
    assert emptied.closing_wdv_paise == 0
    assert overdrawn.closing_wdv_paise == 0
