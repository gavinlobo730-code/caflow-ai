"""What a fixed asset is charged: the year's figure, the month's share of it and the years that are left (Companies Act 2013, Schedule II).

The one arithmetic of depreciation. A posting (`routers/fixed_assets`), the projection of what is left, a sale's part month, a split and the working behind a
revaluation or an impairment (`domain/fixed_assets/value`) all charge by these functions, and none of them reads a database. An asset that was revalued or
impaired is charged on what it is carried at (`value.as_charged`), which every rule here asks for itself, so a caller hands in the register's row as it is.
"""
from __future__ import annotations

import calendar
import math
from datetime import datetime
from decimal import Decimal
from typing import Any, Mapping, Optional

from core.ist_clock import ist_fy_label
from domain.fixed_assets import estimate, extra_shift, schedule_ii, value
from domain.money_sentence import rupee_text


def month_label(value) -> Optional[str]:
    """The 'YYYY-MM' month of a depreciation_posted_through value.

    The column is a DATE, so what comes back is '2026-04-30' (or a date
    object), never the 'YYYY-MM' the API speaks. Everything that compares a
    posted-through against a period goes through here rather than comparing
    the two strings and happening to be right about the prefix."""
    if not value:
        return None
    return str(value)[:7]


def months_in_range(from_period: str, to_period: str) -> list[str]:
    """Every 'YYYY-MM' from one month to another, inclusive, in order.

    Order is the whole point: depreciation is charged month by month, each one
    reading the accumulated balance the previous left, and a month in a new
    financial year re-bases the annual charge. A set or a reversed list would
    produce different figures, not just a different sequence.
    """
    y, m = int(from_period[:4]), int(from_period[5:7])
    out = []
    while f"{y:04d}-{m:02d}" <= to_period:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def months_missing_before(posted_through_month: str, period: str) -> list[str]:
    """Every month strictly between the last posted month and `period`.

    Empty when the request is the very next month (the normal case), and
    empty when it is not later at all (the caller has already 409'd on that).
    """
    y, m = int(posted_through_month[:4]), int(posted_through_month[5:7])
    gap: list[str] = []
    while True:
        m += 1
        if m > 12:
            y, m = y + 1, 1
        label = f"{y:04d}-{m:02d}"
        if label >= period:
            return gap
        gap.append(label)


def next_month(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7]) + 1
    return f"{y + 1:04d}-01" if m > 12 else f"{y:04d}-{m:02d}"


def previous_month(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def month_words(period: str) -> str:
    """'2026-11' as 'Nov 2026', the spelling the screen's own month labels use (lib/dates/format.formatMonthYear)."""
    return datetime(int(period[:4]), int(period[5:7]), 1).strftime("%b %Y")


def next_unposted_month(asset: dict) -> Optional[str]:
    """The month a further posting would charge, or None if none is posted yet."""
    posted = month_label(asset.get("depreciation_posted_through"))
    return next_month(posted) if posted else None


def wdv_residual_at_end_of_life(asset: dict, rate: Decimal) -> int:
    """Where a WDV asset's own rate and life say the charge STOPS (FA-13).

    A reducing balance is geometric: it approaches its floor and never reaches
    it. So with `salvage_value_paise = 0` — which is the column's default and
    what the form pre-fills — `wdv_now <= salvage` is never true and the asset
    depreciates for ever. That is not a rounding curiosity: FA-02 replaced a
    set of Income-tax block rates with Schedule II's own derived ones, and a
    derived rate lands the asset exactly on its residual at the end of its
    life, so the overshoot now begins precisely when the asset is fully
    depreciated. A three-year ₹1,00,000 computer at the derived 63.16% reaches
    ₹5,000 after three years and was then charged ₹3,158 in year four.

    The floor is the row's OWN arithmetic run forwards: `life` years of the
    very charge this function computes, from the original cost.

    NOT a 5%-of-cost constant. Part C Note 5 caps the residual at 5% and
    `schedule_ii.wdv_rate_for_life` derives the rate from exactly that cap, so for an
    asset on a derived rate the two agree — but for an asset whose CA recorded
    a different rate, 5% would be a figure from a different asset's arithmetic.

    And NOT the closed form `cost × (1 − rate/100) ^ life` either, which is the
    obvious way to write it and is wrong by a few paise: every year's charge is
    FLOORED to the paise, so the balance the asset actually reaches is a little
    higher than the smooth curve. On the worked example above the closed form
    lands one paisa below where the yearly chain does, and the asset takes a
    ₹0.01 charge in year four — a journal entry, in a period after the asset
    was finished, for a rounding difference. Running the same chain the charges
    run is the only way the two agree exactly.

    Monthly posting rounds again on top of this, so a real register may arrive
    a few paise above the floor; `min(annual, wdv_now - floor)` then takes it
    to exactly the floor and the next year is nil. The floor is a bound, not a
    prediction.

    Returns 0 — no floor of its own — where the row has no usable life, which
    leaves the stored salvage as the only terminal and is the behaviour every
    such row has today. `register-integrity` names those rows rather than
    letting them run silently.
    """
    try:
        life = int(asset.get("useful_life_years") or 0)
    except (TypeError, ValueError):
        # No usable life: 0, no floor of its own (docstring); register-integrity names those rows.
        return 0
    if life < 1:
        return 0
    cost = int(asset.get("purchase_cost_paise") or 0)
    if cost <= 0:
        return 0
    if rate <= 0:
        # A 0.00 rate charges nothing, so the whole cost is the residual.
        return cost
    if rate >= 100:
        # Written off in the first year; no residual to protect.
        return 0
    wdv = cost
    for _ in range(life):
        wdv -= math.floor(Decimal(wdv) * rate / Decimal(100))
        if wdv <= 0:
            return 0
    return wdv


def wdv_rate(asset: dict) -> Decimal:
    """The rate a reducing-balance asset is charged at: the row's own, else its category's from Schedule II."""
    category = asset.get("asset_category") or "Other"
    rate = asset.get("wdv_rate_percent")
    if rate is None:
        rate = schedule_ii.DEFAULT_WDV_RATES.get(category, schedule_ii.DEFAULT_WDV_RATES["Other"])
    if rate is None:
        raise ValueError(schedule_ii.no_statutory_basis(category, "WDV"))
    return Decimal(str(rate))


def least_it_may_stand_at(asset: dict) -> int:
    """What the asset is never depreciated below: the CA's salvage, or (WDV) the residual the row's own rate and life imply if that is higher."""
    asset = value.as_charged(asset)
    salvage = asset.get("salvage_value_paise", 0) or 0
    if asset.get("depreciation_method", "WDV") == "SL":
        return salvage
    if estimate.revised_from(asset) and asset.get("useful_life_years"):
        # Revised part way: the rate runs from what the asset stood at then, over the life that was left (POST-A-953).
        return max(salvage, estimate.reducing_balance_ends_at(asset, int(asset["useful_life_years"]), wdv_rate(asset)))
    return max(salvage, wdv_residual_at_end_of_life(asset, wdv_rate(asset)))


def straight_line_life(asset: dict) -> int:
    """The life a straight-line asset is charged over: the row's own, else its category's from Schedule II."""
    category = asset.get("asset_category") or "Other"
    life = asset.get("useful_life_years") or schedule_ii.default_class(category)["useful_life_years"]
    if not life:
        raise ValueError(schedule_ii.no_statutory_basis(category, "SL"))
    return int(life)


def on_a_revised_straight_line(asset: dict, period: str) -> bool:
    """Whether `period` is charged on a straight-line estimate that was revised part way through the asset's life (POST-A-953)."""
    start = estimate.revised_from(asset)
    return bool(start and period >= start and asset.get("depreciation_method", "WDV") == "SL"
                and (asset.get("asset_category") or "Other") not in schedule_ii.NOT_DEPRECIABLE)


def revised_straight_line_share(asset: dict, period: str) -> int:
    """A month's charge on a revised straight-line estimate: what it has charged by the end of the month, less by the end of the month before."""
    asset = value.as_charged(asset)
    life, floor = straight_line_life(asset), least_it_may_stand_at(asset)
    return (estimate.straight_line_charged_by(asset, life, floor, period)
            - estimate.straight_line_charged_by(asset, life, floor, previous_month(period)))


def annual_charge(asset: dict) -> int:
    """
    Compute ONE YEAR's depreciation in paise from the asset's current state,
    using Decimal (never binary float — CLAUDE.md: every rupee calculation
    must use integer paise arithmetic).
    SL:  (cost - salvage) / useful_life_years
    WDV: current_wdv × rate / 100

    Callers must only pass an `asset` whose accumulated_depreciation_paise
    represents the OPENING balance of the year being computed — see
    annual_charge_for, which is what routers/fixed_assets.py's
    posting/projection endpoints actually call; this pure function has no
    per-call memory of which year it's being asked about.

    Raises ValueError where neither the row nor Schedule II supplies a basis
    for the charge (an intangible with no amortisation rate recorded, say).
    Refusing is the point: falling back to a plausible number is how the
    Income-tax rates got into a table labelled Schedule II in the first place.
    """
    asset    = value.as_charged(asset)
    cost     = asset["purchase_cost_paise"]
    salvage  = asset.get("salvage_value_paise", 0)
    method   = asset.get("depreciation_method", "WDV")
    accum    = asset.get("accumulated_depreciation_paise", 0)
    category = asset.get("asset_category") or "Other"
    wdv_now  = cost - accum

    # Schedule II spreads a cost over a useful life. Land has none, so it is
    # never depreciated — whichever method the row happens to carry.
    if category in schedule_ii.NOT_DEPRECIABLE:
        return 0

    if method == "SL":
        # `straight_line_life` reads the row with `or`, not `is None`, DELIBERATELY (FA-14). The door now refuses a
        # life below 1 (models.accounting.FixedAssetIn), so a 0 reaching here
        # is a row written before that validator or straight over PostgREST —
        # and for those `is None` would divide by zero two lines down and
        # answer a 500 instead of a charge. The honesty lives at the door,
        # where a CA can be told; here the only safe reading of a stored 0 is
        # "no life recorded".
        life = straight_line_life(asset)
        floor_paise = least_it_may_stand_at(asset)
        if wdv_now <= floor_paise:
            return 0  # fully depreciated
        annual = math.floor(Decimal(cost - salvage) / Decimal(life))
        # THE LAST YEAR OF THE LIFE TAKES WHAT IS LEFT (POST-A-437). The figure is floored, so (cost - salvage) mod life paise
        # (fewer than the years of life) are left over after the life and used to fall in a later year on their own. A year after
        # which less than one year's figure, and fewer paise than the years of life, would be left is the last year: it takes
        # what is left. In every earlier year at least one more full year's figure stays after it, so nothing else moves.
        left = wdv_now - floor_paise
        if 0 <= left - annual < min(annual, int(life)):
            return left
    else:  # WDV
        floor_paise = least_it_may_stand_at(asset)
        if wdv_now <= floor_paise:
            return 0  # fully depreciated
        annual = math.floor(Decimal(wdv_now) * wdv_rate(asset) / Decimal(100))

    # Cannot depreciate below the floor — the CA's salvage, or (WDV) the
    # residual the row's own rate and life imply, whichever is higher.
    return min(annual, wdv_now - floor_paise)


def annual_charge_for(asset: dict, period: str) -> tuple[int, str, int]:
    """Resolve the FIXED annual depreciation charge this asset's `period`
    posting (or projection) takes its month's share of (`month_share`), plus which financial year
    it belongs to and the opening-of-year accumulated_depreciation_paise it
    was computed from — the router persists both back onto the asset row
    (fixed_assets.depreciation_fy / depreciation_fy_start_accum_paise,
    migration 239) so the NEXT month's posting in the same FY reuses them.

    task #232 audit finding: WDV depreciation was previously recomputed at
    EVERY monthly posting from accumulated_depreciation_paise as it stood
    THAT MONTH — already reduced by every earlier month's charge in the same
    year — instead of a fixed annual figure computed once from the year's
    OPENING WDV. Each month's charge then used a smaller and smaller base,
    systematically under-depreciating (~6.6% understated in year one,
    compounding in later years) versus Schedule II's fixed-rate-on-opening-
    balance method.

    STRAIGHT LINE NEEDED THE SAME, AND WAS NOT GIVEN IT (found 27-10-2026 by an
    independent review of the change below). Its annual figure,
    (cost - salvage) / life, never moves, but the figure is CAPPED at what is
    left to depreciate (`wdv_now - floor` in annual_charge), and
    that cap was read from the LIVE accumulated depreciation. In every year but
    the last the cap is far above the figure and nothing shows; in the last
    year each month posted lowered the cap, so the next month's charge was
    smaller: on a cost of 1,00,000.00 over five years the fifth year posted
    12,960.05 of the 20,000.00 left and 7,039.95 stayed undepreciated at the end
    of it. An asset brought over from Tally with more than its straight-line
    share already carried is capped the same way. Both methods now work from the
    year's OPENING balance, so the year's figure is fixed once, whichever method
    the asset uses.

    The stored OPENING (the third value returned, and what the fixed-assets note
    reads the year's charge from) is resolved for every method too: see the
    comment at the resolution below.
    """
    asset = value.as_charged(asset)
    fy = ist_fy_label(f"{period}-01")
    live_accum = asset.get("accumulated_depreciation_paise", 0)

    # The opening-of-year accumulated depreciation is a fact about the YEAR, so it is
    # resolved for every method. It was resolved for WDV alone and SL returned the LIVE
    # accumulated depreciation as if it were the year's opening: the router stores
    # whatever comes back in `depreciation_fy_start_accum_paise` after every posting, so a
    # straight-line asset's "opening" slid forward a month at a time and the fixed-assets
    # note, which reads charge = accumulated - opening, showed ONE month as the year's
    # charge (found 27-10-2026 by posting twelve months on a real database).
    if asset.get("depreciation_fy") == fy and asset.get("depreciation_fy_start_accum_paise") is not None:
        fy_start_accum = int(asset["depreciation_fy_start_accum_paise"])
    else:
        # First posting (or projection) touching this FY for this asset —
        # the CURRENT accumulated depreciation correctly IS the opening
        # balance of this FY, since nothing has posted against it yet.
        fy_start_accum = live_accum

    # The charge is judged from the year's OPENING balance for every method: for WDV it is the
    # base the rate is taken on, for straight line it is what the cap on the year's figure (what
    # is left to depreciate) is measured against.
    # Where the estimate was revised inside this year, the year's figure is judged from what had accumulated by then (POST-A-953): the
    # accumulated figure only grows, so the larger of the two is the opening of whichever began later.
    revised = estimate.revised_from(asset)
    opened_at = max(fy_start_accum, int(asset["estimate_accumulated_paise"])) if revised and period >= revised else fy_start_accum
    snapshot = dict(asset, accumulated_depreciation_paise=opened_at)
    if on_a_revised_straight_line(asset, period):
        life, floor = straight_line_life(asset), least_it_may_stand_at(asset)
        this_year = (estimate.straight_line_charged_by(asset, life, floor, f"{int(fy[:4]) + 1}-03")
                     - estimate.straight_line_charged_by(asset, life, floor, f"{fy[:4]}-03"))
        return max(0, min(this_year, int(asset["purchase_cost_paise"]) - opened_at - floor)), fy, fy_start_accum
    annual = annual_charge(snapshot)
    return annual, fy, fy_start_accum


def charges_nothing_from(asset: dict, period: str) -> bool:
    """Whether the asset is charged nil from `period` on: the year's figure is nil there, and a nil year is never followed by one that is not.
    An asset whose charge cannot be worked out has not been shown to charge nothing."""
    if not asset.get("purchase_cost_paise"):
        return False
    try:
        return annual_charge_for(asset, period)[0] <= 0
    except ValueError:
        # No basis for the charge: the months stay owed, and posting them says what is missing.
        return False


def months_outstanding(asset: dict, disposal_date: str) -> list[str]:
    """Whole months held that have NOT been depreciated, up to the month before
    disposal.

    FA-08. `dispose_asset` computes the gain or loss from
    `purchase_cost_paise - accumulated_depreciation_paise`, which is whatever
    has been POSTED. An asset bought in April, depreciated to June and sold in
    November therefore books a WDV four months too high, a gain four months too
    small (or a loss too large), and a year's depreciation expense short by the
    same amount — with nothing on the screen saying so. FA-01 made this worse
    in one sense that is really a correction: accumulated depreciation used to
    be frozen at 0 for every asset, so the stale figure is now a real number
    that looks trustworthy.

    WHY THIS REFUSES RATHER THAN POSTING THE GAP. `post_depreciation` already
    refuses a skipped month and says which ones are missing, in its own words:
    "each month is its own journal needing its own CA review ... quietly posting
    three entries behind one click is exactly the unprompted acting this
    codebase does not do." A disposal that silently posted four months of
    depreciation would be that, and it would do it inside a transaction the CA
    thinks is about a sale.

    THE MONTH OF DISPOSAL IS NOT ONE OF THEM: the disposal charges it itself, up to the day of the sale (`_month_of_sale`).

    AND A MONTH THAT WOULD CHARGE NOTHING IS NOT OWED. Land, and an asset already at its residual, are charged nil for every month, and a posting
    of a nil year moves nothing. Counting those months made land and every fully depreciated asset impossible to sell: the refusal named months
    that could never be posted. What is owed starts at the first month due, so its year's figure answers for all of them.
    """
    posted = month_label(asset.get("depreciation_posted_through"))
    purchase_month = str(asset.get("purchase_date") or "")[:7]
    disposal_month = str(disposal_date)[:7]
    if not purchase_month or not disposal_month or charges_nothing_from(asset, next_month(posted) if posted else purchase_month):
        return []
    # Depreciation is due for whole months from purchase up to the month BEFORE
    # disposal. `months_missing_before(x, y)` gives the months strictly between
    # x and y, so passing the disposal month gives exactly that set.
    if posted is None:
        # Nothing posted at all: the purchase month itself is outstanding too.
        if purchase_month >= disposal_month:
            return []
        return [purchase_month] + months_missing_before(purchase_month, disposal_month)
    if posted >= disposal_month:
        return []
    return months_missing_before(posted, disposal_month)


def prorate_purchase_month(monthly_paise: int, purchase_date: str) -> int:
    """Schedule II Part C Note 2 ("from the date of such addition"): an asset isn't held for the WHOLE of
    its purchase month — pro-rate that one month's charge by the fraction of
    days actually held (inclusive of the purchase day itself). Every OTHER
    month is already correctly pro-rated by omission: the CA only calls
    /depreciate for periods the asset was actually held, so months before
    purchase simply never get posted (see post_depreciation's purchase-date
    guard). Integer floor-division throughout — never float."""
    year, month, day = int(purchase_date[:4]), int(purchase_date[5:7]), int(purchase_date[8:10])
    days_in_month = calendar.monthrange(year, month)[1]
    days_held = days_in_month - day + 1
    return (monthly_paise * days_held) // days_in_month


def month_of_the_year(period: str) -> int:
    """Where a 'YYYY-MM' month falls in its financial year: April is 1 and March is 12."""
    month = int(period[5:7])
    return month - 3 if month >= 4 else month + 9


def whole_month_share(annual: int, period: str) -> int:
    """One whole month's part of a year's figure: month k charges `annual x k // 12 - annual x (k - 1) // 12`, so the twelve months add up
    to the year's figure EXACTLY and any run of months to the same fraction of it, each month within a paisa of a twelfth
    (POST-A-436). Twelve floored twelfths, which is what this replaced, posted 19,999.92 of a year whose figure is 20,000.00 and
    left a straight-line asset 40 paise short at the end of its life, posted in a year after it."""
    k = month_of_the_year(period)
    return annual * k // 12 - annual * (k - 1) // 12


def month_share(annual: int, period: str, purchase_date) -> int:
    """`whole_month_share`, the purchase month pro-rated by the days held (Schedule II Part C Note 2)."""
    share = whole_month_share(annual, period)
    if period == str(purchase_date or "")[:7]:
        share = prorate_purchase_month(share, purchase_date)
    return share


def share_of_the_month(asset: dict, annual: int, period: str) -> int:
    """`month_share`, or on a revised straight-line estimate the month's own part of the life that was left (POST-A-953)."""
    if on_a_revised_straight_line(asset, period):
        return revised_straight_line_share(asset, period)
    return month_share(annual, period, asset.get("purchase_date"))


def full_month(asset: dict, annual: int, period: str) -> int:
    """What a whole month costs on single shift, which is what an extra shift adds to and a sale takes the days of."""
    return revised_straight_line_share(asset, period) if on_a_revised_straight_line(asset, period) else whole_month_share(annual, period)


def with_the_extra_shift(asset: dict, annual: int, period: str, base: int, shift: extra_shift.ShiftDays, floor: int) -> int:
    """`base`, what the days held in the month cost on single shift, with what its extra shift days add (Schedule II Part C Note 6), never more
    than is left to depreciate. The year's figure bounds the twelve shares and not what a shift adds, so the bound is asked here."""
    if annual <= 0:
        return 0
    extra = extra_shift.uplift(full_month(asset, annual, period), calendar.monthrange(int(period[:4]), int(period[5:7]))[1], shift)
    return max(0, min(base + extra, value.stands_at(asset) - floor))


def month_charge(asset: dict, period: str, shift: extra_shift.ShiftDays = extra_shift.SINGLE_SHIFT) -> tuple[int, int, str, int]:
    """(the month's charge, the year's annual figure, its financial year, the year's opening accumulated depreciation) for one
    asset and one 'YYYY-MM' period: the month's share of the year's fixed figure (`month_share`), the purchase month pro-rated by
    the days held, with what the month's extra shift days add. The one rule a posting charges by and the remaining-life projection runs
    (POST-A-115). Raises ValueError where the asset has no statutory basis for a charge."""
    asset = value.as_charged(asset)
    annual, fy, fy_start_accum = annual_charge_for(asset, period)
    if annual <= 0:
        return 0, annual, fy, fy_start_accum
    base = share_of_the_month(asset, annual, period)
    return with_the_extra_shift(asset, annual, period, base, shift, least_it_may_stand_at(asset)), annual, fy, fy_start_accum


#: How many financial years a projection runs before it stops and says so: a reducing balance with no residual recorded
#: approaches nil and never reaches it, so without a bound it would run for over a century of floored paise.
PROJECTION_YEARS = 100


def projection_start(asset: dict, today_period: str) -> tuple[str, Optional[str]]:
    """Where a projection starts, and the sentence that says why when it is not simply the next month due.

    After a posting, the month after it: a month may not be skipped. With nothing posted, an asset that carries no accumulated
    depreciation was acquired here and is owed every month from its purchase (the posting's own FA-04 notice calls starting later
    wrong for such an asset), so it starts at the purchase month; one brought over part-depreciated starts in the current month
    (or the purchase month, if later), because its first posting here is whatever month the CA takes over in, and the months
    before it are then foreclosed. A start before the current month is months behind, which the sentence says."""
    posted = month_label(asset.get("depreciation_posted_through"))
    purchase_month = str(asset.get("purchase_date") or "")[:7] or today_period
    if posted:
        start = next_month(posted)
    elif int(asset.get("accumulated_depreciation_paise") or 0) > 0:
        start = max(purchase_month, today_period)
        if start > purchase_month:
            return start, (f"Nothing has been posted on this asset and it was brought over with depreciation already charged, so this "
                           f"starts in {month_words(start)}: a first posting may start in any month, and the months before it can "
                           "then no longer be posted.")
        return start, None
    else:
        start = purchase_month
    if start < today_period:
        return start, (f"{month_words(start)} to {month_words(previous_month(today_period))} are not posted yet: this is the charge "
                       "once they are posted, in order, as they must be before a later month can be.")
    return start, None


def projected_month(sim: dict, period: str, year_of: str, asked: dict, shift: extra_shift.ShiftDays) -> tuple[int, int, str, int]:
    """`month_charge` for the projection, with the year's figure and the residual asked once per financial year (`asked`, keyed by the year)."""
    if year_of not in asked:
        annual, fy, fy_start_accum = annual_charge_for(sim, period)
        asked[year_of] = (annual, fy, fy_start_accum, least_it_may_stand_at(sim) if annual > 0 else 0)
    annual, fy, fy_start_accum, floor = asked[year_of]
    if annual <= 0:
        return 0, annual, fy, fy_start_accum
    return (with_the_extra_shift(sim, annual, period, share_of_the_month(sim, annual, period), shift, floor),
            annual, fy, fy_start_accum)


def project_remaining_life(asset: dict, today_period: str, *, through_fy: Optional[str] = None,
                           shift_days: Optional[dict[str, extra_shift.ShiftDays]] = None, _every_month: bool = False) -> dict:
    """What the postings will charge on this asset, financial year by financial year, until it is fully depreciated
    (POST-A-115).

    It runs `month_charge`, the rule a posting charges by, month by month on a COPY of the register row, carrying the copy
    forward exactly as `_post_one_month` carries the row (accumulated depreciation, the year and the year's opening), so the
    projection is the postings' own arithmetic and not a second implementation of it. Where it starts is `projection_start`.
    It ends where a posting would stop: the year's figure is nil, or after PROJECTION_YEARS years. A month whose share of a
    positive year's figure is nil is passed, as a posting passes it (POST-A-437), and the projection goes on to the next.
    `through_fy` stops it after that financial year (the schedule's row reads the current year's figure from it). `shift_days` is what is
    recorded for months not posted yet; every other month is taken as single shift, which the lives of Schedule II are for.

    The year's figure is fixed once per financial year (`annual_charge_for` reads the opening the copy carries), so
    it is asked once per year and each month takes its share of it (`month_share`, the same function `month_charge` ends in);
    `_every_month` asks `month_charge` every month, which the tests use as the reference the two must agree with.

    Answers `{"starts_at", "start_note", "years": [{financial_year, year_figure_paise, first_month, last_month, months,
    opening_wdv_paise, charge_paise, closing_wdv_paise}], "total_paise", "ends", "end_note"}`; `ends` is `fully_depreciated`,
    `nil_charge` (no month charges anything), `limit`, `not_depreciable` or `no_basis` (with the reason, and
    no years), or None where `through_fy` stopped it. Every ending carries a sentence naming what stays on the register.
    """
    start, start_note = projection_start(asset, today_period)
    out: dict[str, Any] = {"starts_at": start, "start_note": start_note, "years": [], "total_paise": 0, "ends": None, "end_note": None}
    if (asset.get("asset_category") or "Other") in schedule_ii.NOT_DEPRECIABLE:
        out.update(ends="not_depreciable", start_note=None,
                   end_note="Land is not depreciated: Schedule II gives it no useful life.")
        return out
    sim = dict(value.as_charged(asset))

    def stands() -> str:
        return rupee_text(sim["purchase_cost_paise"] - int(sim.get("accumulated_depreciation_paise") or 0))

    period, year_of = start, None
    years: list[dict] = []
    asked: dict[str, tuple[int, str, int, int]] = {}
    while True:
        if year_of is None or period.endswith("-04"):                 # a financial year begins in April
            year_of = ist_fy_label(f"{period}-01")
        if through_fy is not None and year_of > through_fy:
            break
        try:
            shift = (shift_days or {}).get(period, extra_shift.SINGLE_SHIFT)
            monthly, annual, fy, fy_start_accum = (month_charge(sim, period, shift) if _every_month
                                                   else projected_month(sim, period, year_of, asked, shift))
        except ValueError as e:
            out.update(ends="no_basis", end_note=str(e), years=[])
            return out
        if annual <= 0:
            if years:
                out.update(ends="fully_depreciated", end_note=(
                    f"The last charge is in {month_words(years[-1]['last_month'])}; the asset then stands at {stands()} on the "
                    "register and every later year's figure is nil."))
            elif sim["purchase_cost_paise"] - int(sim.get("accumulated_depreciation_paise") or 0) <= int(sim.get("salvage_value_paise") or 0):
                out.update(ends="fully_depreciated", end_note=(
                    f"Nothing is left to charge: the asset stands at {stands()} on the register, its salvage value."))
            else:
                out.update(ends="nil_charge", end_note=(
                    f"This asset's year's figure is nil (its rate gives no charge, or it has reached the residual its rate and "
                    f"life leave), so nothing is charged; it stands at {stands()} on the register."))
            break
        if monthly <= 0:
            # A nil share of a positive year's figure is a PASSED month (POST-A-437): a posting moves posted-through with no
            # journal, so the next month is owed as usual. The year's other months carry the figure (the twelve add up to it).
            sim.update(depreciation_fy=fy, depreciation_fy_start_accum_paise=fy_start_accum)
            period = next_month(period)
            continue
        if not years or years[-1]["financial_year"] != fy:
            if len(years) == PROJECTION_YEARS:
                out.update(ends="limit", end_note=(
                    f"The projection stops after {PROJECTION_YEARS} years with the asset at {stands()} on the register: with no "
                    "residual recorded, a reducing balance approaches nil and never reaches it."))
                break
            opening = sim["purchase_cost_paise"] - int(sim.get("accumulated_depreciation_paise") or 0)
            years.append({"financial_year": fy, "year_figure_paise": annual, "first_month": period, "last_month": period,
                          "months": 0, "opening_wdv_paise": opening, "charge_paise": 0, "closing_wdv_paise": opening})
        row = years[-1]
        sim.update(accumulated_depreciation_paise=int(sim.get("accumulated_depreciation_paise") or 0) + monthly,
                   depreciation_fy=fy, depreciation_fy_start_accum_paise=fy_start_accum)
        row.update(last_month=period, months=row["months"] + 1, charge_paise=row["charge_paise"] + monthly,
                   closing_wdv_paise=sim["purchase_cost_paise"] - sim["accumulated_depreciation_paise"])
        period = next_month(period)
    out.update(years=years, total_paise=sum(y["charge_paise"] for y in years))
    return out


def carried_through(asset: dict, first_month: str, last_month: str, shift_days: Optional[Mapping[str, extra_shift.ShiftDays]] = None) -> dict:
    """`asset`, a register row as it stood before `first_month`, as it would be once every month to `last_month` was charged on it: the months run by the rule a
    posting charges by, on a copy whose cost is what it is charged on. Raises ValueError where there is no basis for a charge."""
    sim = dict(value.as_charged(asset))
    for period in months_in_range(first_month, last_month):
        monthly, annual, fy, opening = month_charge(sim, period, (shift_days or {}).get(period, extra_shift.SINGLE_SHIFT))
        if annual <= 0:
            break
        sim.update(accumulated_depreciation_paise=int(sim.get("accumulated_depreciation_paise") or 0) + monthly,
                   depreciation_fy=fy, depreciation_fy_start_accum_paise=opening)
    return sim
