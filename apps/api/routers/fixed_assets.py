"""
Fixed Assets router — Asset register, depreciation engine, disposal.

Depreciation methods:
- SL  (Straight Line Method): annual depreciation = (cost - salvage) / useful_life_years
- WDV (Written Down Value):   annual depreciation = WDV × wdv_rate_percent / 100

Companies Act 2013 Schedule II prescribes a useful LIFE per class of asset, not
a WDV percentage — see _SCHEDULE_II_PART_C below, which is the one table, and
the only source the create form's defaults come from.
"""
# ist_today, not datetime.now(timezone.utc): at 00:20 IST on 1 April a UTC
# "today" is still 31 March, so a defaulted depreciation period or disposal
# date lands in the PREVIOUS financial year — quite possibly one the CA has
# just locked.
from core.ist_clock import IST, ist_today, month_end_date
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Annotated, Optional
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import calendar
import math
import re

from domain.day_text import day_text
from models.common import api_response
from models.fy import FYLabel
from models.accounting import (FixedAssetIn, FixedAssetUpdateIn, DepreciationIn,
                               DepreciationRunIn, DisposalIn)
from core.db_paging import fetch_all
from domain.fixed_assets import estimate as fa_estimate
from domain.fixed_assets import integrity as fa_integrity
from domain.fixed_assets.asset_ledger import AccumulatedLedgerUnavailable, accumulated_account_pointer
from services.fixed_asset_accumulated_ledger import (
    CHECKS_NOT_RUN_SENTENCE, birth_pointer, birth_pointer_fields, checks_could_not_run, fetch_facts as fetch_accumulated_facts)
from services import (
    fixed_asset_components, fixed_asset_disposal_undo, fixed_asset_gst_uses, fixed_asset_shift_days, fixed_asset_split_service, income_tax_block_names, named_row_ownership, register_tie_out_service)
from services.fixed_asset_ledger_links import fetch_ledger_links
from domain.fixed_assets import disposal_month, extra_shift, opening_register, schedule_ii
from domain.gst import section_18_6 as s186
from domain.income_tax import appendix_i, block_names
from domain.reporting import fixed_asset_movement as fa_movement
from core.permissions import rbac
from core.authz import assert_client_access, can_access_client
from services.timeline_service import timeline_service
from services.phase2_journal_service import Phase2JournalService
from services.period_validation_service import period_validation_service, get_fy_for_date
from services import period_lock_service
from services.audit_service import log_event
from services.numbering import next_sequence
from domain.money_sentence import rupee_text, rupee_whole_text
from core import db_provider
from core.query_day import query_day
from models.iso_date import IsoDate

router = APIRouter(prefix="/api/fixed-assets", tags=["fixed_assets"])


def capitalised_cost_paise(cost_paise: int, igst_paise: int, cgst_paise: int,
                           sgst_paise: int, itc_eligible: Optional[bool]) -> int:
    """The asset's DEPRECIABLE cost, after CGST Act §17(5).

    Tax on an acquisition goes one of two ways and there is no third:

      * credit is available   -> it is an ASSET (input tax credit), claimed in
        the return, and no part of the machine's cost;
      * credit is BLOCKED     -> §17(5) bars it (a motor vehicle for personal
        carriage is the everyday case). The money was still paid and it bought
        the asset, so it is part of the cost — which means it DEPRECIATES.

    That second limb is why `itc_eligible` cannot be defaulted: leaving blocked
    tax out of the cost is not a presentational slip, it is depreciation the
    client never claims for the life of the asset.

    `None` — not stated — is treated as NOT capitalising, which matches every
    row created before migration 343 and keeps their cost unchanged.
    """
    tax = int(igst_paise or 0) + int(cgst_paise or 0) + int(sgst_paise or 0)
    return int(cost_paise) + (tax if (tax and itc_eligible is False) else 0)


_journal_svc = Phase2JournalService()

# ─── Companies Act 2013, Schedule II — the LIVES, and the rate derived ───────
#
# Schedule II prescribes a useful LIFE per class of asset (Part C). It does not
# prescribe a WDV percentage anywhere: the percentage is DERIVED from the life,
#
#     R = 1 − (residual value / original cost) ^ (1/n)
#
# which is the rate at which n years of reducing-balance charges take an asset
# from its cost down to its residual value. So the life is what is stored here
# and the rate is computed from it. That is what the statute actually says; it
# makes the SL path right for free (SL divides by the same n); and it removes
# the second number that can drift away from the first.
#
# WHAT WAS HERE BEFORE WAS NOT SCHEDULE II. It was a hand-written rate column
# in which only Building was close (5.00% against the 60-year figure of 4.87%),
# and the provenance of the rest was visible in the numbers themselves:
# Furniture 10.00% and Intangibles 25.00% are INCOME TAX ACT block rates, and
# 25.89% — the correct TEN-year figure — sat against Vehicles, which Schedule
# II gives eight years. Two statutes mixed under one statute's name, on a form
# that labelled the field "Companies Act 2013 Sch II rate". Every wrong entry
# was wrong in the same direction — Office Equipment charged 13.91% where the
# five-year life gives 45.07% — so each of them UNDER-depreciated, overstating
# both the carrying value and the profit.
#
# The category keys are the asset_category taxonomy used platform-wide — the
# create form's list (now served from here, see GET /categories) and the GL
# account mapping in domain/fixed_assets/asset_ledger.py. task #232 fixed an
# earlier mismatch in those keys; a category with no key there is refused by
# tests/test_every_asset_category_has_a_ledger_on_the_standard_chart.py, so it
# can no longer book silently to Plant & Machinery.

# ── Schedule II Part C, and the rules over it, live in the domain ───────────
#
# FA-20 moved them. `services/reconciliation_service.py` runs the same
# register-integrity checks in the nightly sweep now, and a service reaching
# into a router for a statutory table is the wrong direction and one refactor
# from an import cycle. What stays here is the re-export, because this module
# is where the endpoints are and where four tests already import them from.
SCHEDULE_II_RESIDUAL_FRACTION = schedule_ii.SCHEDULE_II_RESIDUAL_FRACTION
_SCHEDULE_II_PART_C = schedule_ii.PART_C
_NOT_DEPRECIABLE = schedule_ii.NOT_DEPRECIABLE
_wdv_rate_for_life = schedule_ii.wdv_rate_for_life
SCHEDULE_II_CATEGORIES = schedule_ii.CATEGORIES
_default_schedule_ii_class = schedule_ii.default_class
_DEFAULT_WDV_RATES = schedule_ii.DEFAULT_WDV_RATES
schedule_ii_departure = fa_integrity.schedule_ii_departure
_wdv_with_no_stopping_point = fa_integrity.wdv_with_no_stopping_point


# The sentence moved to the domain with the table it is about (accounting-18): the
# register-opening import refuses a category with no basis in the SAME words
# `create_asset` does, and it should not import a router to say them.
_no_statutory_basis = schedule_ii.no_statutory_basis


_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


# Migration 245 deliberately REVOKEd INSERT/UPDATE/DELETE on fixed_assets
# from `authenticated` — a direct PostgREST write bypasses this router's
# own depreciation-schedule and GL-journal-linkage logic, which is exactly
# what migration 166 revoked it to stop. Every write below is already
# gated by rbac() and assert_client_access(), so it is the privileged path
# get_service_supabase()'s own docstring names; get_supabase() would be
# silently downgraded to the RLS-enforced, grant-revoked `authenticated`
# client under USE_USER_JWT and every write in this router would 500.
_db = db_provider.service_db_or_none


#: The three tiers a correction to an asset falls into. They are three
#: different MECHANISMS, and conflating any two is how a register and a ledger
#: come apart:
#:
#:   A  no GL and no statutory consequence — write it and log it.
#:   B  the acquisition JOURNAL is wrong too, so the correction is a reversal
#:      and a re-post through the one kernel, never an in-place rewrite.
#:   C  a revision of an accounting ESTIMATE (AS 10 paragraphs 53 and 63 with
#:      AS 5 paragraph 23; Ind AS 16 §51): it applies to the remaining
#:      carrying amount over the remaining life, PROSPECTIVELY. Rewriting
#:      months already posted at the old basis would restate periods a return
#:      may already cover.
#: Tier A also carries the two IT Act §32 facts and the CGST Rule 43(1) use.
#: None of the three changes a Companies Act figure or posts anything — §32 is
#: a different system, per BLOCK rather than per asset, and it reads them
#: itself (domain/income_tax/section_32.py); Rule 43 is a third system again,
#: read by domain/gst/rule_43.py. A correction to any of them is a correction
#: to a CLASSIFICATION, not to an estimate.
_TIER_A_FIELDS = frozenset({"asset_name", "location", "custodian", "notes",
                            "it_block_key", "put_to_use_date",
                            "rule_43_use",
                            # IT-09, migration 406. Tier A for exactly the
                            # reason the other two §32 facts are: it changes no
                            # Companies Act figure and posts nothing.
                            # §32(1)(iia) is the IT Act's own charge, read by
                            # domain/income_tax/additional_depreciation, and
                            # answering it later is a correction to a
                            # CLASSIFICATION rather than to an estimate.
                            "additional_depreciation_eligible",
                            # POST-B-214, migration 825: which asset this row is a significant part of. The link changes no figure and
                            # posts nothing: the component already carries its own cost, life and depreciation.
                            "component_of",
                            # POST-A-597, migration 866: which class of Schedule II Part C bearing extra shift depreciation the asset is. It
                            # moves nothing posted; the months still to be charged read it.
                            "extra_shift_class"})
_TIER_B_FIELDS = frozenset({
    "purchase_cost_paise", "asset_category", "purchase_date",
    "acquisition_mode", "vendor_id", "purchase_bill_id", "bank_account_id",
    "payment_mode", "igst_paise", "cgst_paise", "sgst_paise",
    "itc_eligible", "itc_blocked_reason",
})
_TIER_C_FIELDS = frozenset({
    "useful_life_years", "salvage_value_paise", "depreciation_method",
    "wdv_rate_percent",
})


def _live_asset(db, asset_id: str, firm_id: str) -> Optional[dict]:
    """The asset row, firm-scoped, excluding a soft-deleted one (migration 351).

    `.single()` raises where PostgREST returns no row, so the filter has to be
    part of the query rather than a check afterwards — a deleted asset must
    read as absent, not as a row with a deleted_at on it.
    """
    res = (db.table("fixed_assets").select("*")
           .eq("id", asset_id).eq("firm_id", firm_id)
           .is_("deleted_at", "null").limit(1).execute())
    rows = res.data if isinstance(res.data, list) else ([res.data] if res.data else [])
    return rows[0] if rows else None


def _wdv_residual_at_end_of_life(asset: dict, rate: Decimal) -> int:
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
    `_wdv_rate_for_life` derives the rate from exactly that cap, so for an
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


def _wdv_rate(asset: dict) -> Decimal:
    """The rate a reducing-balance asset is charged at: the row's own, else its category's from Schedule II."""
    category = asset.get("asset_category") or "Other"
    rate = asset.get("wdv_rate_percent")
    if rate is None:
        rate = _DEFAULT_WDV_RATES.get(category, _DEFAULT_WDV_RATES["Other"])
    if rate is None:
        raise ValueError(_no_statutory_basis(category, "WDV"))
    return Decimal(str(rate))


def _least_it_may_stand_at(asset: dict) -> int:
    """What the asset is never depreciated below: the CA's salvage, or (WDV) the residual the row's own rate and life imply if that is higher."""
    salvage = asset.get("salvage_value_paise", 0) or 0
    if asset.get("depreciation_method", "WDV") == "SL":
        return salvage
    if fa_estimate.revised_from(asset) and asset.get("useful_life_years"):
        # Revised part way: the rate runs from what the asset stood at then, over the life that was left (POST-A-953).
        return max(salvage, fa_estimate.reducing_balance_ends_at(asset, int(asset["useful_life_years"]), _wdv_rate(asset)))
    return max(salvage, _wdv_residual_at_end_of_life(asset, _wdv_rate(asset)))


def _straight_line_life(asset: dict) -> int:
    """The life a straight-line asset is charged over: the row's own, else its category's from Schedule II."""
    category = asset.get("asset_category") or "Other"
    life = asset.get("useful_life_years") or _default_schedule_ii_class(category)["useful_life_years"]
    if not life:
        raise ValueError(_no_statutory_basis(category, "SL"))
    return int(life)


def _on_a_revised_straight_line(asset: dict, period: str) -> bool:
    """Whether `period` is charged on a straight-line estimate that was revised part way through the asset's life (POST-A-953)."""
    start = fa_estimate.revised_from(asset)
    return bool(start and period >= start and asset.get("depreciation_method", "WDV") == "SL"
                and (asset.get("asset_category") or "Other") not in _NOT_DEPRECIABLE)


def _revised_straight_line_share(asset: dict, period: str) -> int:
    """A month's charge on a revised straight-line estimate: what it has charged by the end of the month, less by the end of the month before."""
    life, floor = _straight_line_life(asset), _least_it_may_stand_at(asset)
    return (fa_estimate.straight_line_charged_by(asset, life, floor, period)
            - fa_estimate.straight_line_charged_by(asset, life, floor, _previous_month(period)))


def _compute_annual_depreciation(asset: dict) -> int:
    """
    Compute ONE YEAR's depreciation in paise from the asset's current state,
    using Decimal (never binary float — CLAUDE.md: every rupee calculation
    must use integer paise arithmetic).
    SL:  (cost - salvage) / useful_life_years
    WDV: current_wdv × rate / 100

    Callers must only pass an `asset` whose accumulated_depreciation_paise
    represents the OPENING balance of the year being computed — see
    _annual_depreciation_for_period, which is what routers/fixed_assets.py's
    posting/projection endpoints actually call; this pure function has no
    per-call memory of which year it's being asked about.

    Raises ValueError where neither the row nor Schedule II supplies a basis
    for the charge (an intangible with no amortisation rate recorded, say).
    Refusing is the point: falling back to a plausible number is how the
    Income-tax rates got into a table labelled Schedule II in the first place.
    """
    cost     = asset["purchase_cost_paise"]
    salvage  = asset.get("salvage_value_paise", 0)
    method   = asset.get("depreciation_method", "WDV")
    accum    = asset.get("accumulated_depreciation_paise", 0)
    category = asset.get("asset_category") or "Other"
    wdv_now  = cost - accum

    # Schedule II spreads a cost over a useful life. Land has none, so it is
    # never depreciated — whichever method the row happens to carry.
    if category in _NOT_DEPRECIABLE:
        return 0

    if method == "SL":
        # `_straight_line_life` reads the row with `or`, not `is None`, DELIBERATELY (FA-14). The door now refuses a
        # life below 1 (models.accounting.FixedAssetIn), so a 0 reaching here
        # is a row written before that validator or straight over PostgREST —
        # and for those `is None` would divide by zero two lines down and
        # answer a 500 instead of a charge. The honesty lives at the door,
        # where a CA can be told; here the only safe reading of a stored 0 is
        # "no life recorded".
        life = _straight_line_life(asset)
        floor_paise = _least_it_may_stand_at(asset)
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
        floor_paise = _least_it_may_stand_at(asset)
        if wdv_now <= floor_paise:
            return 0  # fully depreciated
        annual = math.floor(Decimal(wdv_now) * _wdv_rate(asset) / Decimal(100))

    # Cannot depreciate below the floor — the CA's salvage, or (WDV) the
    # residual the row's own rate and life imply, whichever is higher.
    return min(annual, wdv_now - floor_paise)


def _annual_depreciation_for_period(asset: dict, period: str) -> tuple[int, str, int]:
    """Resolve the FIXED annual depreciation charge this asset's `period`
    posting (or projection) takes its month's share of (`_month_share`), plus which financial year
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
    left to depreciate (`wdv_now - floor` in _compute_annual_depreciation), and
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
    fy = get_fy_for_date(f"{period}-01")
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
    revised = fa_estimate.revised_from(asset)
    opened_at = max(fy_start_accum, int(asset["estimate_accumulated_paise"])) if revised and period >= revised else fy_start_accum
    snapshot = dict(asset, accumulated_depreciation_paise=opened_at)
    if _on_a_revised_straight_line(asset, period):
        life, floor = _straight_line_life(asset), _least_it_may_stand_at(asset)
        this_year = (fa_estimate.straight_line_charged_by(asset, life, floor, f"{int(fy[:4]) + 1}-03")
                     - fa_estimate.straight_line_charged_by(asset, life, floor, f"{fy[:4]}-03"))
        return max(0, min(this_year, int(asset["purchase_cost_paise"]) - opened_at - floor)), fy, fy_start_accum
    annual = _compute_annual_depreciation(snapshot)
    return annual, fy, fy_start_accum


def _period_end_date(period: str) -> str:
    """Last calendar day of a 'YYYY-MM' period, as an ISO date string — the
    canonical posting date for a monthly depreciation entry (period-lock
    validation and the journal's entry_date both key off this).

    A thin wrapper over core.ist_clock.month_end_date, which is the one
    implementation. There were three of these; the payroll accrual would have
    been a fourth."""
    return month_end_date(period)


def _month_label(value) -> Optional[str]:
    """The 'YYYY-MM' month of a depreciation_posted_through value.

    The column is a DATE, so what comes back is '2026-04-30' (or a date
    object), never the 'YYYY-MM' the API speaks. Everything that compares a
    posted-through against a period goes through here rather than comparing
    the two strings and happening to be right about the prefix."""
    if not value:
        return None
    return str(value)[:7]


def _months_in_range(from_period: str, to_period: str) -> list[str]:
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


def _months_missing_before(posted_through_month: str, period: str) -> list[str]:
    """Every month strictly between the last posted month and `period`.

    Empty when the request is the very next month (the normal case), and
    empty when it is not later at all (the caller has already 409'd on that).
    """
    y, m = int(posted_through_month[:4]), int(posted_through_month[5:7])
    gap = []
    while True:
        m += 1
        if m > 12:
            y, m = y + 1, 1
        label = f"{y:04d}-{m:02d}"
        if label >= period:
            return gap
        gap.append(label)


def _charges_nothing_from(asset: dict, period: str) -> bool:
    """Whether the asset is charged nil from `period` on: the year's figure is nil there, and a nil year is never followed by one that is not.
    An asset whose charge cannot be worked out has not been shown to charge nothing."""
    if not asset.get("purchase_cost_paise"):
        return False
    try:
        return _annual_depreciation_for_period(asset, period)[0] <= 0
    except ValueError:
        # No basis for the charge: the months stay owed, and posting them says what is missing.
        return False


def _depreciation_months_outstanding(asset: dict, disposal_date: str) -> list[str]:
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
    posted = _month_label(asset.get("depreciation_posted_through"))
    purchase_month = str(asset.get("purchase_date") or "")[:7]
    disposal_month = str(disposal_date)[:7]
    if not purchase_month or not disposal_month or _charges_nothing_from(asset, _next_month(posted) if posted else purchase_month):
        return []
    # Depreciation is due for whole months from purchase up to the month BEFORE
    # disposal. `_months_missing_before(x, y)` gives the months strictly between
    # x and y, so passing the disposal month gives exactly that set.
    if posted is None:
        # Nothing posted at all: the purchase month itself is outstanding too.
        if purchase_month >= disposal_month:
            return []
        return [purchase_month] + _months_missing_before(purchase_month, disposal_month)
    if posted >= disposal_month:
        return []
    return _months_missing_before(posted, disposal_month)


def _prorate_purchase_month(monthly_paise: int, purchase_date: str) -> int:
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


# ─── Asset Register ───────────────────────────────────────────────────────────

@router.get("")
def list_assets(
    client_id: str = Query(...),
    include_disposed: bool = Query(False),
    current_user: dict = Depends(rbac("accounting", "read"))
):
    # Mount-guard-covered (required client_id query param); explicit so the
    # scope check is visible at the read.
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, [])
    def _q():
        q = (db.table("fixed_assets").select("*").eq("firm_id", current_user["firm_id"])
             .eq("client_id", client_id).is_("deleted_at", "null"))
        return q if include_disposed else q.eq("is_disposed", False)

    # FA-12. This was a bare `.execute()`, so a register past PostgREST's ~1000
    # rows returned its first thousand and looked exactly like a register of a
    # thousand. `fetch_all` keysets on `id` and imposes its own ORDER BY, so the
    # newest-first order the grid wants is applied AFTER the walk rather than in
    # the query — a cursor cannot page one order while sorting by another.
    assets = fetch_all(_q, label="fixed_assets.list")
    assets.sort(key=lambda a: (str(a.get("purchase_date") or ""), str(a.get("id") or "")),
                reverse=True)
    # Compute current WDV for display
    for a in assets:
        a["current_wdv_paise"] = a["purchase_cost_paise"] - a.get("accumulated_depreciation_paise", 0)
    return api_response(True, assets)


def _refuse_a_bill_that_went_into_stock(db, firm_id: str, bill_id: str) -> None:
    """Capitalising from a bill moves its cost out of purchases. A bill whose every line is a stocked good has also put those
    goods into stock when it was received, so capitalising it would count them twice, once in closing stock and once as an
    asset. Such a bill is refused in words; a machine is entered as a capital good, which is never stocked (migration 816,
    POST-A-662). A bill with any line that is not a stocked good passes: which line the asset is, is the CA's answer. The bill
    was proved the client's by `named_row_ownership` just before, so its lines are read by its id."""
    lines = (db.table("purchase_bill_lines").select("service_catalogue_id")
             .eq("bill_id", bill_id).execute().data) or []
    ids = sorted({str(r["service_catalogue_id"]) for r in lines if r.get("service_catalogue_id")})
    if not lines or any(not r.get("service_catalogue_id") for r in lines):
        return
    kinds = (db.table("service_catalogue").select("id, kind")
             .eq("firm_id", firm_id).in_("id", ids).execute().data) or []
    if len(kinds) == len(ids) and all(r.get("kind") == "good" for r in kinds):
        raise HTTPException(status_code=422, detail=(
            "Every line of that bill is a stock item, so receiving it put the goods into stock, and capitalising it would "
            "count them twice: in closing stock and as an asset. Enter the asset on its bill as a capital good (a catalogue "
            "item bought to keep, never stocked) and capitalise that bill."))


@router.post("")
def create_asset(
    data: FixedAssetIn,
    current_user: dict = Depends(rbac("accounting", "write"))
):
    """Add an asset and auto-post the acquisition journal."""
    # client_id rides in the JSON body, which the mount-level guard does
    # inspect on POST/PUT/PATCH; explicit so the check is visible before the
    # acquisition journal is posted.
    assert_client_access(current_user, data.client_id)

    # Resolve the Schedule II basis BEFORE anything is written. The CA may
    # send either figure explicitly (the form pre-fills the category's default
    # and lets it be overridden — Schedule II allows a different useful life,
    # which then has to be DISCLOSED in the accounts rather than being
    # forbidden); where they do not, the default
    # for the category is used, and where Schedule II prescribes nothing for
    # the category the request is REFUSED rather than given a plausible rate.
    # `is not None` and not `or`: an explicit 0.00 is a real answer.
    method       = data.depreciation_method.value
    default_cls  = _default_schedule_ii_class(data.asset_category)
    wdv_rate     = data.wdv_rate_percent if data.wdv_rate_percent is not None else default_cls["wdv_rate_percent"]
    # `or` is safe here now: FixedAssetIn refuses a life below 1, so the only
    # falsy value that reaches this line is None — "not stated" (FA-14).
    useful_life  = data.useful_life_years or default_cls["useful_life_years"]
    if data.asset_category not in _NOT_DEPRECIABLE:
        if method == "WDV" and wdv_rate is None:
            raise HTTPException(status_code=422, detail=_no_statutory_basis(data.asset_category, "WDV"))
        if method == "SL" and not useful_life:
            raise HTTPException(status_code=422, detail=_no_statutory_basis(data.asset_category, "SL"))

    db = _db()
    if not db:
        return api_response(True, {"id": "mock-id", **data.model_dump()})

    # task #232 audit finding: this router never checked the FY lock at all —
    # an asset could be created (and its acquisition journal posted) inside a
    # financial year the firm has already closed. Every other posting router
    # (inventory, sales, purchases, GST...) already enforces this.
    period_validation_service.validate_posting_date(current_user["firm_id"], data.purchase_date)

    client_id = data.client_id
    it_block = income_tax_block_names.settled(db, current_user["firm_id"], client_id, data.it_block_key)

    # AND THE CLIENT'S OWN LOCK, WHICH THIS PATH ALONE WAS NOT ASKING
    # (12 September probe pass §2.3, no finding).
    #
    # `validate_posting_date` is firm-FY only and takes no client_id, so it
    # cannot see a filed return. `correct_asset` and `delete_asset` both call
    # `period_lock_service.assert_open` on this same date and have since they
    # were written — so a CA could CREATE a June asset after June's GSTR-3B
    # was filed and then be refused when they tried to fix it. Create-but-not-
    # correct is the one asymmetry that cannot be right whichever way the rule
    # should fall.
    #
    # It falls this way, `lock_reason` and not `closure_reason`, because an
    # acquisition can carry input tax: `phase2_journal_service` debits
    # `%GST Input%` from `itc_claimable_paise`, and that figure feeds GSTR-3B
    # Table 4(A). CLAUDE.md's carve-out is for the POSTING KERNEL — a June
    # receipt or a June depreciation charge must not be stopped on the 11th of
    # July — and names the documents that FEED a return as exactly the place
    # the filed-return branch is asked. A capitalised purchase is one.
    #
    # A filed GSTR-1 does not stop it (POST-A-963): that return reports outward
    # supplies, and what is bought is claimed in the GSTR-3B nine days later.
    #
    # The check is unconditional rather than gated on `itc_claimable_paise`,
    # matching the two paths that already do it: a CA who records the ITC a
    # moment after the asset would otherwise walk through the open door, and a
    # rule that depends on the order two fields are filled in is not a rule.
    period_lock_service.assert_open(db, current_user["firm_id"], client_id,
                                    data.purchase_date, only_in_gstr3b=True)

    # ── FA-07: the facts that decide the credit leg ─────────────────────────
    # A bill may be capitalised ONCE. Migration 343's partial unique index is
    # the real guarantee; this check exists so the CA gets a sentence rather
    # than a constraint-violation message, and so the reason is stated where
    # somebody reading the router can see it.
    # THE BILL AND THE VENDOR ARE THIS CLIENT'S (POST-A-338): the foreign keys are not client-aware, so a bill of a sibling client
    # was accepted here and then looked clean to the clash check below, which is firm-wide.
    named_row_ownership.purchase_bill_is_the_clients(db, current_user["firm_id"], client_id, data.purchase_bill_id)
    named_row_ownership.vendor_is_the_clients(db, current_user["firm_id"], client_id, data.vendor_id)
    named_row_ownership.bank_account_is_the_clients(db, current_user["firm_id"], client_id, data.bank_account_id)
    if data.purchase_bill_id:
        clash = (db.table("fixed_assets").select("id, asset_code")
                 .eq("firm_id", current_user["firm_id"])
                 .eq("purchase_bill_id", data.purchase_bill_id)
                 .is_("deleted_at", "null")
                 .limit(1).execute().data) or []
        if clash:
            raise HTTPException(
                status_code=409,
                detail=(f"That purchase bill is already capitalised as "
                        f"{clash[0].get('asset_code') or 'an existing asset'}. "
                        f"Capitalising it twice would put the cost in Fixed "
                        f"Assets twice and leave the payable unchanged."))
        _refuse_a_bill_that_went_into_stock(db, current_user["firm_id"], data.purchase_bill_id)

    # BLOCKED TAX IS PART OF THE COST, not an expense and not a credit.
    # CGST Act §17(5) bars input credit on, among others, a motor vehicle for
    # personal carriage. The tax is still paid, so it is capitalised — which
    # means it DEPRECIATES, and which is why itc_eligible has to be answered
    # rather than defaulted. This is the only place the cost is adjusted; the
    # journal reads purchase_cost_paise as already-capitalised.
    capitalised_cost = capitalised_cost_paise(
        data.purchase_cost_paise, data.igst_paise, data.cgst_paise,
        data.sgst_paise, data.itc_eligible)

    # The asset code, one past the HIGHEST in the client's series. It was a
    # COUNT of the client's assets — the SALES-04 shape — and here the
    # consequence is worse than a wedge: FA-ACQ-{code} is the acquisition
    # journal's reference and the posting kernel dedupes on (client_id,
    # reference_no, entry_date), so a reused code makes a new asset's
    # acquisition land on the OLD asset's entry and its cost never reach the
    # balance sheet. Soft-deleted rows keep their codes and are deliberately
    # still counted here (no deleted_at filter).
    #
    # FA-17: a code the CA TYPED wins. The form has always had the box and the
    # value was thrown away — Pydantic dropped the unknown field and this line
    # overwrote it — so a client's own asset tag, which is what a physical
    # verification is carried out against, never reached the register.
    # `FixedAssetIn` refuses a typed code in the generated `FA-nnnn` shape, so
    # honouring one cannot jump or collide with this series.
    if data.asset_code:
        clash = (db.table("fixed_assets").select("id, asset_name")
                 .eq("firm_id", current_user["firm_id"])
                 .eq("client_id", client_id)
                 .eq("asset_code", data.asset_code)
                 .limit(1).execute().data) or []
        if clash:
            # Migration 351's unique index is the real guarantee — including
            # against a soft-deleted row, which keeps its code because the
            # FA-* journal references are built from it. This read only buys
            # the CA a sentence instead of a constraint violation.
            raise HTTPException(
                status_code=409,
                detail=(f"Asset code '{data.asset_code}' is already used by "
                        f"{clash[0].get('asset_name') or 'another asset'} for "
                        f"this client. Asset codes are the identity every "
                        f"acquisition and depreciation journal reference is "
                        f"built from, so two assets cannot share one."))
    # A SIGNIFICANT PART OF ANOTHER ASSET (Schedule II para 4(a), POST-B-214): the asset it is a part of is a live, undisposed whole
    # asset of this client, asked before anything is written.
    fixed_asset_components.assert_parent(db, current_user["firm_id"], client_id, data.component_of)

    asset_code = data.asset_code or "FA-{:04d}".format(next_sequence(
        db, "fixed_assets", "FA-",
        firm_id=current_user["firm_id"], client_id=client_id))

    row = db.table("fixed_assets").insert({
        "firm_id":                     current_user["firm_id"],
        "client_id":                   client_id,
        "asset_code":                  asset_code,
        "asset_name":                  data.asset_name,
        "component_of":                data.component_of,
        "asset_category":              data.asset_category,
        "purchase_date":               data.purchase_date,
        "purchase_cost_paise":         capitalised_cost,
        "salvage_value_paise":         data.salvage_value_paise,
        "acquisition_mode":            data.acquisition_mode,
        "vendor_id":                   data.vendor_id,
        "purchase_bill_id":            data.purchase_bill_id,
        "bank_account_id":             data.bank_account_id,
        "payment_mode":                data.payment_mode,
        "igst_paise":                  data.igst_paise,
        "cgst_paise":                  data.cgst_paise,
        "sgst_paise":                  data.sgst_paise,
        "itc_eligible":                data.itc_eligible,
        "itc_blocked_reason":          data.itc_blocked_reason,
        # The LIFE is stored too, not just the rate — it is what Schedule II
        # actually prescribes, it is what a SL asset depreciates by, and it is
        # what a reviewer needs to see to check the rate beside it.
        "useful_life_years":           useful_life,
        "depreciation_method":         method,
        # NUMERIC(5,2) — float() only at the wire, the arithmetic above is Decimal.
        "wdv_rate_percent":            float(wdv_rate) if wdv_rate is not None else None,
        "accumulated_depreciation_paise": 0,
        "location":                    data.location,
        # Who keeps it (migration 591), one line, and a blank is nobody named (the model tidies it). A later move is a movement,
        # recorded with its date.
        "custodian":                   data.custodian,
        "notes":                       data.notes,
        # IT Act §32 (migration 357). Neither affects the Companies Act charge
        # above; both are read by domain/income_tax/section_32.py, and each is
        # reported as a named gap when absent rather than defaulted — a
        # put-to-use date in particular is never taken from the purchase date.
        "it_block_key":                it_block,
        "put_to_use_date":             data.put_to_use_date,
        # CGST Rule 43(1) (migration 372). Third system, same shape as §32
        # above: it changes no Companies Act figure, posts nothing, and
        # domain/gst/rule_43.py reads it itself. NULL where the CA has not
        # said, and reported as a gap rather than assumed.
        "rule_43_use":                 data.rule_43_use,
        # IT Act §32(1)(iia) (IT-09, migration 406). NULL where the CA has not
        # said, and NAMED as a gap in the §32 working rather than read as
        # "not eligible" — the hardcoded False this replaces made a real
        # deduction invisible, because the row renders ₹0 either way.
        "additional_depreciation_eligible": data.additional_depreciation_eligible,
        **birth_pointer_fields(db, current_user["firm_id"], client_id, data.asset_category),
    }).execute()

    asset = (row.data or [{}])[0]

    # Auto-post acquisition journal — CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    journal_id = _journal_svc.journal_for_asset_acquisition(
        asset, current_user["firm_id"], client_id, created_by=current_user.get("id"))
    if journal_id:
        db.table("fixed_assets").update({"journal_entry_id": journal_id}).eq("id", asset["id"]).execute()
        asset["journal_entry_id"] = journal_id

    timeline_service.log(client_id, "accounting", "Asset Created",
        f"{asset_code}: {data.asset_name} added — {rupee_whole_text(capitalised_cost)}", "info",
        firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))

    return api_response(True, asset)


class OpeningAssetRowIn(BaseModel):
    """One spreadsheet row of an opening register, as typed (accounting-18).

    Dates, text and the two rate-like cells are TEXT: reading them is
    `domain/fixed_assets/opening_register`'s rule, and a browser that did it would
    be a second implementation. Money is paise, None where the cell was not an
    amount — the row still arrives and is refused BY NUMBER. `row` is the number
    the person saw in the preview.
    """
    row: int
    asset_code: Optional[str] = None
    asset_name: Optional[str] = None
    asset_category: Optional[str] = None
    #: a spreadsheet cell as typed, read by `domain/fixed_assets/opening_register` row by row so a bad date is that row's error (POST-A-380: bare on purpose)
    purchase_date: Optional[str] = None
    #: a spreadsheet cell as typed, as `purchase_date` above (POST-A-380: bare on purpose)
    put_to_use_date: Optional[str] = None
    cost_paise: Optional[int] = None
    accumulated_depreciation_paise: Optional[int] = None
    salvage_value_paise: Optional[int] = 0
    depreciation_method: Optional[str] = None
    useful_life_years: Optional[str] = None
    wdv_rate_percent: Optional[str] = None
    it_block_key: Optional[str] = None
    location: Optional[str] = None
    notes: Optional[str] = None
    #: What had accumulated when the position's year opened: needed where the position is inside a year (POST-B-219).
    year_opening_accumulated_paise: Optional[int] = None
    #: The tax on the purchase and whether input credit was taken on it, "Yes" or "No" as typed (POST-B-226).
    igst_paise: Optional[int] = 0
    cgst_paise: Optional[int] = 0
    sgst_paise: Optional[int] = 0
    credit_taken: Optional[str] = None


class OpeningRegisterIn(BaseModel):
    client_id: str
    #: REQUIRED, no default: the date every accumulated depreciation in the file is
    #: stated as at. A default of "last 31 March" would be a guess about a fact
    #: only the file's author holds, and it decides which month the next
    #: depreciation run starts at. Judged by `opening_register.position_problem`, which reads it as a spreadsheet cell (day first) and words
    #: its own refusals, a blank included (POST-A-380: bare on purpose).
    as_at: str
    rows: list[OpeningAssetRowIn]
    #: Judge every row and write nothing.
    dry_run: bool = False


@router.post("/opening-register")
def import_opening_register(
    data: OpeningRegisterIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Bring a migrated client's assets over WITH the depreciation each already
    carries (accounting-18).

    Every row is judged before any is written, each bad row comes back under its
    number with ALL its problems, the good rows still land, and uploading the same
    file again records nothing twice. `domain/fixed_assets/opening_register`
    carries the argument; this decides nothing.

    POSTS NO JOURNAL. The ledger's Fixed Assets and Accumulated Depreciation
    balances arrive through the opening balances or an imported trial balance; the
    asset is their breakup, and says so on every answer. It writes through the
    service client for the reason `_db` records, behind `rbac()` and
    `assert_client_access`.
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {
            "as_at": data.as_at, "dry_run": data.dry_run, "received": len(data.rows),
            "created": 0, "would_create": 0, "already_recorded": 0, "rejected": 0,
            "cost_paise": 0, "accumulated_paise": 0, "net_paise": 0,
            "by_category": [], "gaps": [], "next_depreciation_month": None,
            "ledger_note": "", "rows": []})
    from domain.fixed_assets import opening_register as reg
    from services import opening_register_service
    out = opening_register_service.import_register(
        db, current_user["firm_id"], data.client_id, as_at=data.as_at,
        rows=[reg.ImportRow(**r.model_dump()) for r in data.rows],
        dry_run=data.dry_run)

    if not data.dry_run and out["created"]:
        # The service-role write skips the table's audit triggers (migration 111),
        # so the import is its own audit line — one for the file, with the codes
        # that went in — and a failed audit write is never reported as a failed
        # import: the assets are on the register.
        try:
            log_event(
                current_user["firm_id"], "fixed_asset", data.client_id,
                "opening_register_import",
                actor_id=current_user.get("auth_user_id"),
                actor_email=current_user.get("email"),
                new_data={"as_at": out["as_at"], "received": out["received"],
                          "created": out["created"],
                          "already_recorded": out["already_recorded"],
                          "rejected": out["rejected"],
                          "cost_paise": out["cost_paise"],
                          "accumulated_paise": out["accumulated_paise"],
                          "asset_codes": [r["asset_code"] for r in out["rows"]
                                          if r["status"] == reg.NEW]})
            timeline_service.log(
                data.client_id, "accounting", "Opening Register Imported",
                f"{out['created']} assets brought over as at {day_text(out['as_at'])} — cost "
                f"{rupee_whole_text(out['cost_paise'])}, accumulated depreciation "
                f"{rupee_whole_text(out['accumulated_paise'])}. Nothing was posted to the ledger.",
                "info", firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
        except Exception as exc:  # noqa: BLE001 — never fail a completed import on its audit
            from core.observability import capture_posting_failure
            capture_posting_failure(
                exc, operation="opening_register_import.audit",
                firm_id=current_user.get("firm_id"), client_id=data.client_id)
    return api_response(True, out)


def _month_of_the_year(period: str) -> int:
    """Where a 'YYYY-MM' month falls in its financial year: April is 1 and March is 12."""
    month = int(period[5:7])
    return month - 3 if month >= 4 else month + 9


def _whole_month_share(annual: int, period: str) -> int:
    """One whole month's part of a year's figure: month k charges `annual x k // 12 - annual x (k - 1) // 12`, so the twelve months add up
    to the year's figure EXACTLY and any run of months to the same fraction of it, each month within a paisa of a twelfth
    (POST-A-436). Twelve floored twelfths, which is what this replaced, posted 19,999.92 of a year whose figure is 20,000.00 and
    left a straight-line asset 40 paise short at the end of its life, posted in a year after it."""
    k = _month_of_the_year(period)
    return annual * k // 12 - annual * (k - 1) // 12


def _month_share(annual: int, period: str, purchase_date) -> int:
    """`_whole_month_share`, the purchase month pro-rated by the days held (Schedule II Part C Note 2)."""
    share = _whole_month_share(annual, period)
    if period == str(purchase_date or "")[:7]:
        share = _prorate_purchase_month(share, purchase_date)
    return share


def _share_of_the_month(asset: dict, annual: int, period: str) -> int:
    """`_month_share`, or on a revised straight-line estimate the month's own part of the life that was left (POST-A-953)."""
    if _on_a_revised_straight_line(asset, period):
        return _revised_straight_line_share(asset, period)
    return _month_share(annual, period, asset.get("purchase_date"))


def _full_month(asset: dict, annual: int, period: str) -> int:
    """What a whole month costs on single shift, which is what an extra shift adds to and a sale takes the days of."""
    return _revised_straight_line_share(asset, period) if _on_a_revised_straight_line(asset, period) else _whole_month_share(annual, period)


def _with_the_extra_shift(asset: dict, annual: int, period: str, base: int, shift: extra_shift.ShiftDays, floor: int) -> int:
    """`base`, what the days held in the month cost on single shift, with what its extra shift days add (Schedule II Part C Note 6), never more
    than is left to depreciate. The year's figure bounds the twelve shares and not what a shift adds, so the bound is asked here."""
    if annual <= 0:
        return 0
    extra = extra_shift.uplift(_full_month(asset, annual, period), calendar.monthrange(int(period[:4]), int(period[5:7]))[1], shift)
    left = int(asset["purchase_cost_paise"]) - int(asset.get("accumulated_depreciation_paise") or 0) - floor
    return max(0, min(base + extra, left))


def _month_charge(asset: dict, period: str, shift: extra_shift.ShiftDays = extra_shift.SINGLE_SHIFT) -> tuple[int, int, str, int]:
    """(the month's charge, the year's annual figure, its financial year, the year's opening accumulated depreciation) for one
    asset and one 'YYYY-MM' period: the month's share of the year's fixed figure (`_month_share`), the purchase month pro-rated by
    the days held, with what the month's extra shift days add. The one rule a posting charges by and the remaining-life projection runs
    (POST-A-115). Raises ValueError where the asset has no statutory basis for a charge."""
    annual, fy, fy_start_accum = _annual_depreciation_for_period(asset, period)
    if annual <= 0:
        return 0, annual, fy, fy_start_accum
    base = _share_of_the_month(asset, annual, period)
    return _with_the_extra_shift(asset, annual, period, base, shift, _least_it_may_stand_at(asset)), annual, fy, fy_start_accum


#: How many financial years a projection runs before it stops and says so: a reducing balance with no residual recorded
#: approaches nil and never reaches it, so without a bound it would run for over a century of floored paise.
PROJECTION_YEARS = 100


def _next_month(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7]) + 1
    return f"{y + 1:04d}-01" if m > 12 else f"{y:04d}-{m:02d}"


def _month_words(period: str) -> str:
    """'2026-11' as 'Nov 2026', the spelling the screen's own month labels use (lib/dates/format.formatMonthYear)."""
    return datetime(int(period[:4]), int(period[5:7]), 1).strftime("%b %Y")


def _projection_start(asset: dict, today_period: str) -> tuple[str, Optional[str]]:
    """Where a projection starts, and the sentence that says why when it is not simply the next month due.

    After a posting, the month after it: a month may not be skipped. With nothing posted, an asset that carries no accumulated
    depreciation was acquired here and is owed every month from its purchase (the posting's own FA-04 notice calls starting later
    wrong for such an asset), so it starts at the purchase month; one brought over part-depreciated starts in the current month
    (or the purchase month, if later), because its first posting here is whatever month the CA takes over in, and the months
    before it are then foreclosed. A start before the current month is months behind, which the sentence says."""
    posted = _month_label(asset.get("depreciation_posted_through"))
    purchase_month = str(asset.get("purchase_date") or "")[:7] or today_period
    if posted:
        start = _next_month(posted)
    elif int(asset.get("accumulated_depreciation_paise") or 0) > 0:
        start = max(purchase_month, today_period)
        if start > purchase_month:
            return start, (f"Nothing has been posted on this asset and it was brought over with depreciation already charged, so this "
                           f"starts in {_month_words(start)}: a first posting may start in any month, and the months before it can "
                           "then no longer be posted.")
        return start, None
    else:
        start = purchase_month
    if start < today_period:
        return start, (f"{_month_words(start)} to {_month_words(_previous_month(today_period))} are not posted yet: this assumes they "
                       "are posted, in order, as they must be before a later month can be.")
    return start, None


def _projected_month(sim: dict, period: str, year_of: str, asked: dict, shift: extra_shift.ShiftDays) -> tuple[int, int, str, int]:
    """`_month_charge` for the projection, with the year's figure and the residual asked once per financial year (`asked`, keyed by the year)."""
    if year_of not in asked:
        annual, fy, fy_start_accum = _annual_depreciation_for_period(sim, period)
        asked[year_of] = (annual, fy, fy_start_accum, _least_it_may_stand_at(sim) if annual > 0 else 0)
    annual, fy, fy_start_accum, floor = asked[year_of]
    if annual <= 0:
        return 0, annual, fy, fy_start_accum
    return (_with_the_extra_shift(sim, annual, period, _share_of_the_month(sim, annual, period), shift, floor),
            annual, fy, fy_start_accum)


def project_remaining_life(asset: dict, today_period: str, *, through_fy: Optional[str] = None,
                           shift_days: Optional[dict[str, extra_shift.ShiftDays]] = None, _every_month: bool = False) -> dict:
    """What the postings will charge on this asset, financial year by financial year, until it is fully depreciated
    (POST-A-115).

    It runs `_month_charge`, the rule a posting charges by, month by month on a COPY of the register row, carrying the copy
    forward exactly as `_post_one_month` carries the row (accumulated depreciation, the year and the year's opening), so the
    projection is the postings' own arithmetic and not a second implementation of it. Where it starts is `_projection_start`.
    It ends where a posting would stop: the year's figure is nil, or after PROJECTION_YEARS years. A month whose share of a
    positive year's figure is nil is passed, as a posting passes it (POST-A-437), and the projection goes on to the next.
    `through_fy` stops it after that financial year (the schedule's row reads the current year's figure from it). `shift_days` is what is
    recorded for months not posted yet; every other month is taken as single shift, which the lives of Schedule II are for.

    The year's figure is fixed once per financial year (`_annual_depreciation_for_period` reads the opening the copy carries), so
    it is asked once per year and each month takes its share of it (`_month_share`, the same function `_month_charge` ends in);
    `_every_month` asks `_month_charge` every month, which the tests use as the reference the two must agree with.

    Answers `{"starts_at", "start_note", "years": [{financial_year, year_figure_paise, first_month, last_month, months,
    opening_wdv_paise, charge_paise, closing_wdv_paise}], "total_paise", "ends", "end_note"}`; `ends` is `fully_depreciated`,
    `nil_charge` (no month charges anything), `limit`, `not_depreciable` or `no_basis` (with the reason, and
    no years), or None where `through_fy` stopped it. Every ending carries a sentence naming what stays on the register.
    """
    start, start_note = _projection_start(asset, today_period)
    out = {"starts_at": start, "start_note": start_note, "years": [], "total_paise": 0, "ends": None, "end_note": None}
    if (asset.get("asset_category") or "Other") in _NOT_DEPRECIABLE:
        out.update(ends="not_depreciable", start_note=None,
                   end_note="Land is not depreciated: Schedule II gives it no useful life.")
        return out
    sim = dict(asset)

    def stands() -> str:
        return rupee_text(sim["purchase_cost_paise"] - int(sim.get("accumulated_depreciation_paise") or 0))

    period, years, asked, year_of = start, [], {}, None
    while True:
        if year_of is None or period.endswith("-04"):                 # a financial year begins in April
            year_of = get_fy_for_date(f"{period}-01")
        if through_fy is not None and year_of > through_fy:
            break
        try:
            shift = (shift_days or {}).get(period, extra_shift.SINGLE_SHIFT)
            monthly, annual, fy, fy_start_accum = (_month_charge(sim, period, shift) if _every_month
                                                   else _projected_month(sim, period, year_of, asked, shift))
        except ValueError as e:
            out.update(ends="no_basis", end_note=str(e), years=[])
            return out
        if annual <= 0:
            if years:
                out.update(ends="fully_depreciated", end_note=(
                    f"The last charge is in {_month_words(years[-1]['last_month'])}; the asset then stands at {stands()} on the "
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
            period = _next_month(period)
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
        period = _next_month(period)
    out.update(years=years, total_paise=sum(y["charge_paise"] for y in years))
    return out


def _post_one_month(db, asset: dict, period: str, firm_id: str, created_by: Optional[str] = None) -> dict:
    """Post ONE month's depreciation for one asset, or refuse and say why.

    Extracted from `post_depreciation` so the range runner below charges months
    through exactly the same rules rather than a second copy of them. CLAUDE.md's
    reason for the SQL/Python parity tests is the same reason here: two
    implementations of one rule drift, and this one writes to the ledger.

    Raises HTTPException for every refusal — a locked period, a gap, a period
    before the asset existed, no statutory basis. The single-asset endpoint lets
    those reach the caller; the range runner catches them per asset and reports
    them, because one asset with no rate must not stop the other ninety-nine.

    Returns the same body the endpoint returns, PLUS the asset fields that
    changed, so a caller looping over months can carry the row forward without a
    round trip per month — apps/api runs in Singapore and Postgres is in Mumbai.
    """
    if asset["is_disposed"]:
        raise HTTPException(status_code=422, detail="Cannot depreciate a disposed asset")

    _refuse_while_a_reversal_is_in_flight(asset)

    posted_month = _month_label(asset.get("depreciation_posted_through"))
    if posted_month and posted_month >= period:
        raise HTTPException(status_code=409, detail=f"Depreciation already posted through {posted_month}")

    # A month may not be SKIPPED. Posting Apr–Aug and then Oct used to charge
    # one month for October and move posted-through with it; September was then
    # permanently unreachable, because the check above only ever compares
    # against the furthest month reached. The year was short one month's
    # depreciation and nothing said so.
    #
    # REFUSE rather than post the gap: each month is its own journal needing
    # its own CA review (and the purchase month is pro-rated, and a month in a
    # new FY re-bases the annual charge), so quietly posting three entries
    # behind one click is exactly the unprompted acting this codebase does not
    # do. Naming the months makes the fix one click each, in order.
    #
    # The range runner does not get round this. It walks months IN ORDER from
    # the earliest unposted one, so it never presents this function with a gap —
    # the CA asked for a RANGE, by name, and every month in it is posted and
    # reported. That is a different act from silently filling a hole behind a
    # click that asked for one month.
    if posted_month:
        missing = _months_missing_before(posted_month, period)
        if missing:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Depreciation for {', '.join(missing)} has not been posted — post "
                    f"{missing[0]} first. Skipping a month would leave it unpostable: "
                    f"this asset is posted through {posted_month} and that only moves forward."
                ),
            )

    # task #232 audit finding: nothing stopped a CA from posting depreciation
    # for a period before the asset was even purchased.
    purchase_month = asset["purchase_date"][:7]
    if period < purchase_month:
        raise HTTPException(
            status_code=422,
            detail=f"Cannot post depreciation for {period} — asset was purchased in {purchase_month}.",
        )

    # THE FIRST POSTING FORECLOSES EVERY EARLIER MONTH, AND NOTHING SAID SO
    # (FA-04). The gap check above runs only when something has been posted, so
    # a first posting may start at ANY month — and it must: an asset brought
    # over from Tally mid-life already carries its accumulated depreciation and
    # its first posting here is whatever month the CA takes over in.
    # `test_the_first_ever_posting_may_start_at_any_month` pins that, correctly,
    # and refusing the skip would refuse every migrated asset.
    #
    # What was missing is the CONSEQUENCE. `depreciation_posted_through` only
    # moves forward, so every month between the purchase and this one becomes
    # permanently unpostable — the single-month path 409s on them, the range
    # runner skips them for the same reason, and reversal reaches the last
    # month only. An asset bought in April and first depreciated in December
    # silently loses eight months, and nobody is told at the one moment the
    # choice is being made.
    #
    # A WARNING, not a refusal — the same shape as Rule 46(b)'s invoice-number
    # sequence gap, and for the same reason: the gap has a legitimate cause and
    # refusing would be wrong about a practice that is right.
    foreclosed: list[str] = []
    if not posted_month and purchase_month < period:
        foreclosed = [purchase_month] + _months_missing_before(purchase_month, period)

    # task #232 audit finding: fixed_assets.py never checked the FY lock.
    entry_date = _period_end_date(period)
    period_validation_service.validate_posting_date(firm_id, entry_date)
    # And the CLIENT's own lock — a filed GSTR-3B or a finalised year covers
    # exactly the period-end date a depreciation entry carries. This was on the
    # acknowledged debt list; the range runner below is what makes it worth
    # paying now, because it posts twelve months in one call rather than one
    # behind a click a CA has just looked at. The refusal names the action that
    # would work, and the runner reports it per asset rather than swallowing it.
    period_lock_service.assert_open(db, firm_id, asset.get("client_id"), entry_date)

    # Fixed annual figure for THIS financial year (see
    # _annual_depreciation_for_period's docstring for why it must be fixed
    # per-FY, not recomputed every month) — each month takes its share of it, so
    # the twelve add up to it exactly (POST-A-436), the purchase month pro-rated.
    # `_month_charge` is the one rule; the remaining-life projection runs it too
    # (POST-A-115).
    shift = fixed_asset_shift_days.of_month(db, asset, period)
    try:
        monthly, annual, fy, fy_start_accum = _month_charge(asset, period, shift)
    except ValueError as e:
        # No Schedule II basis and none recorded on the row — refuse with the
        # reason rather than charging a made-up rate to the ledger.
        raise HTTPException(status_code=422, detail=str(e)) from e
    if annual <= 0:
        return {"message": "Asset fully depreciated", "depreciation_paise": 0,
                "asset_id": asset["id"], "period": period, "posted": False}

    if monthly <= 0:
        return _pass_a_nil_month(db, asset, period, firm_id, fy, fy_start_accum, entry_date, foreclosed)

    # Post journal — CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    try:
        journal_id = _journal_svc.journal_for_depreciation(
            asset, monthly, period, firm_id, asset["client_id"], created_by=created_by,
            **({"including": f"extra shift depreciation for {shift.words()}"} if shift.any else {}),
        )
    except AccumulatedLedgerUnavailable as e:
        # The ledger this asset's history is kept in cannot be used. Nothing was posted, and it is never replaced by the shared
        # ledger (POST-A-345): the sentence says what to repair.
        raise HTTPException(status_code=422, detail=str(e)) from e

    # Update accumulated depreciation
    new_accum = asset.get("accumulated_depreciation_paise", 0) + monthly
    changed = {
        "accumulated_depreciation_paise": new_accum,
        "current_wdv_paise":             asset["purchase_cost_paise"] - new_accum,
        # fixed_assets.depreciation_posted_through is a DATE (migration 054),
        # not a month label. Writing the 'YYYY-MM' period into it is what
        # Postgres rejects as 22007 invalid_input_syntax — and it rejected the
        # WHOLE update, so the journal above landed on the ledger and the
        # register never moved: accumulated depreciation stayed at 0 and the
        # WDV stayed at cost for ever, while the posting kernel's dedupe on
        # (client_id, reference_no, entry_date) made every retry look like a
        # duplicate. The month END is the right date, and the same one the
        # entry itself carries: "posted through 30-04-2026" is exactly what
        # the column claims, and _month_label reads the month back out of it.
        "depreciation_posted_through":   entry_date,
        "depreciation_fy":               fy,
        "depreciation_fy_start_accum_paise": fy_start_accum,
    }
    # The caller's copy moves with `changed` below, so a dead marker taken off here is off the copy too, and the next month of a run
    # does not write against a marker this one already cleared.
    changed = _adopting_a_dead_marker(changed, asset)
    update = _with_version_as_read(
        _with_marker_as_read(db.table("fixed_assets").update(changed).eq("id", asset["id"]).eq("firm_id", firm_id), asset), asset)
    if "accumulated_account_id" in asset:
        # POST-A-345: the journal above credited the ledger THIS COPY of the asset names. If a reclassification has moved the asset to
        # (or back from) another ledger since the row was read, a month credited to the old one would leave the asset half in each,
        # so the register moves only if the pointer is still the one the journal used.
        pointer = accumulated_account_pointer(asset)
        update = update.eq("accumulated_account_id", pointer) if pointer else update.is_("accumulated_account_id", "null")
    written = update.execute().data or []
    if not written and ("accumulated_account_id" in asset or "depreciation_reversal_month" in asset
                        or asset.get("register_version") is not None):
        _refuse_if_a_sibling_kept_the_month(db, asset, period, firm_id)
        try:
            _reverse_tolerating_already_reversed(
                db, firm_id, journal_id, entry_date,
                f"Reversal of depreciation on {asset.get('asset_code')} for {period}: the asset changed while it was being posted (a "
                "reversal was claimed or finished, or its accumulated-depreciation ledger moved)", created_by)
        except Exception as exc:
            from core.observability import capture_posting_failure
            capture_posting_failure(exc, operation="fixed_assets.post_depreciation.lost_race_reversal", firm_id=firm_id,
                                    client_id=asset.get("client_id"), asset_id=asset["id"])
            raise HTTPException(status_code=502, detail=(
                f"This asset changed while {period} was being posted (a reversal was claimed, or its accumulated-depreciation ledger "
                f"moved), and the month's journal ({journal_id}) could not be reversed ({_why_a_reversal_failed(exc)}). The register "
                "does not include it. Reverse that journal from the ledger before posting the month again.")) from exc
        raise HTTPException(status_code=409, detail=(
            f"This asset changed while {period} was being posted (a reversal claimed it, or a reclassification moved its "
            "accumulated-depreciation ledger, in between), so the month was not kept. Nothing was posted; try again."))
    # The caller's copy moves with the row, so a month-by-month loop reads the
    # opening accumulated depreciation each iteration without re-fetching.
    asset.update(changed)
    _carry_the_version(asset, written)

    timeline_service.log(asset["client_id"], "accounting", "Depreciation Posted",
        f"{asset.get('asset_code')}: {rupee_whole_text(monthly)} depreciation for {period}", "info", firm_id=firm_id)

    return {
        "asset_id":           asset["id"],
        "period":             period,
        "depreciation_paise": monthly,
        "extra_shift":        shift.words() or None,
        "journal_entry_id":   journal_id,
        "new_accumulated":    new_accum,
        "new_wdv":            asset["purchase_cost_paise"] - new_accum,
        "posted":             True,
        # Empty on every ordinary posting. See the foreclosure note above.
        "foreclosed_months":  foreclosed,
        "foreclosure_notice": (
            "" if not foreclosed else (
                f"This is the first depreciation posted on this asset and it "
                f"starts at {period}, so "
                f"{', '.join(foreclosed)} can no longer be posted — "
                f"depreciation-posted-through only moves forward. That is "
                f"right for an asset brought over part-depreciated, and wrong "
                f"if it was acquired here: in that case reverse this entry and "
                f"start at {foreclosed[0]}.")),
    }


def _pass_a_nil_month(db, asset: dict, period: str, firm_id: str, fy: str, fy_start_accum: int, entry_date: str,
                      foreclosed: list[str]) -> dict:
    """A month whose share of a positive year's figure is nil is PASSED: posted-through moves to it and no journal is made
    (POST-A-437).

    A year's figure under twelve paise has months whose share is nil (5 paise a year: 0,0,1,0,1,0,0,1,0,1,0,1), and so has a
    purchase month pro-rated to nothing. Such a month used to post nothing and leave posted-through where it was, so the next month
    was refused ("post that month first") for ever, while the single-month route could start a later month as a first posting and
    the range runner stopped at it. The month is charged what its share is, nil, so the register says it has been through it.

    The write is a compare-and-set on the figure, posted-through and the reversal marker the request read: there is no journal to
    take back, so a miss is a plain 409."""
    changed = {"depreciation_posted_through": entry_date, "depreciation_fy": fy,
               "depreciation_fy_start_accum_paise": fy_start_accum}
    changed = _adopting_a_dead_marker(changed, asset)
    update = (db.table("fixed_assets").update(changed).eq("id", asset["id"]).eq("firm_id", firm_id)
              .eq("accumulated_depreciation_paise", int(asset.get("accumulated_depreciation_paise") or 0)))
    read = asset.get("depreciation_posted_through")
    update = update.eq("depreciation_posted_through", str(read)[:10]) if read else update.is_("depreciation_posted_through", "null")
    update = _with_version_as_read(_with_marker_as_read(update, asset), asset)
    written = update.execute().data or []
    if not written:
        raise HTTPException(status_code=409, detail=(
            f"This asset changed while {period} was being passed (a month was posted or reversed in between). Nothing was "
            "posted; try again."))
    asset.update(changed)
    _carry_the_version(asset, written)
    return {"message": (f"{_month_words(period)}'s share of this year's depreciation is nil, so nothing is charged for it and the "
                        "asset is marked as depreciated through it."),
            "depreciation_paise": 0, "asset_id": asset["id"], "period": period,
            "posted": False, "passed": True, "journal_entry_id": None,
            "new_accumulated": int(asset.get("accumulated_depreciation_paise") or 0),
            "foreclosed_months": foreclosed,
            "foreclosure_notice": (
                "" if not foreclosed else (
                    f"Nothing had been posted on this asset before {period}, so {', '.join(foreclosed)} can no longer be posted. "
                    f"If the asset was acquired here, reverse {period} and start at {foreclosed[0]}."))}


@router.post("/{asset_id}/depreciate")
def post_depreciation(
    asset_id: str,
    data: DepreciationIn,
    current_user: dict = Depends(rbac("accounting", "write"))
):
    """
    Post depreciation for a given period (month YYYY-MM; defaults to the
    current month). Computes depreciation and creates journal entry.
    Idempotent: checks depreciation_posted_through before posting.
    """
    period = data.period or ist_today().strftime("%Y-%m")
    if not _PERIOD_RE.match(period):
        raise HTTPException(status_code=422, detail="period must be in YYYY-MM format.")

    db = _db()
    if not db:
        return api_response(True, {"asset_id": asset_id, "period": period, "depreciation_paise": 0})

    asset = _live_asset(db, asset_id, current_user["firm_id"])
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    # Row-addressed by asset_id with no client_id in the request, so the
    # mount-level guard never fires. Same IDOR family as the task #241 fix on
    # depreciation_schedule below, but a WRITE: this posts a depreciation
    # journal, so an unassigned caller could move another book's ledger.
    # Checked before every mutation, and reuses the 404 above so the response
    # is not an existence oracle.
    if not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")

    out = _post_one_month(db, asset, period, current_user["firm_id"], current_user.get("id"))
    out.pop("posted", None)
    return api_response(True, out)


#: How many months this endpoint will post in one call. A year of twelve months
#: across a 500-asset register is 6,000 journals, and `lib/api` aborts a request
#: at 45 seconds and deliberately never retries it. So the run is CHUNKED and
#: resumable: it stops at the cap, says how many months are left, and the screen
#: calls again — the same shape as the bank module's REDRAFT_CHUNK.
DEPRECIATION_RUN_CHUNK = 200


@router.post("/run-depreciation")
def run_depreciation(
    data: DepreciationRunIn,
    current_user: dict = Depends(rbac("accounting", "write"))
):
    """Post every unposted month in a range, for every live asset of a client.

    WHY THIS EXISTS (FA-04)

        `POST /{asset_id}/depreciate` charges exactly ONE month for ONE asset,
        and the only bulk path was a loop in the browser: one HTTP request per
        asset per month, with every error swallowed. A CA closing a year on a
        200-asset register made 2,400 requests and could not tell which of them
        had failed. There was no annual mode, no range, and no job.

    WHY IT IS NOT THE THING THE SINGLE ENDPOINT REFUSES

        That endpoint refuses to fill a GAP — post April to August, then ask for
        October, and September would be silently skipped and then unpostable.
        The refusal is right, and this does not get round it: the run walks
        months IN ORDER from each asset's earliest unposted one, so it never
        creates a gap, and it reports every month it posted. A CA who names a
        range is asking for those months; a CA who clicks "October" is not
        asking for September.

    WHAT IT REPORTS

        Per asset: the months posted, and — if it stopped — the month it stopped
        at and the reason in the words the single endpoint would have used. One
        asset with no statutory rate, or one locked period, must not stop the
        other ninety-nine, and must not vanish either. `remaining_months` is what
        a "Run again" control needs.
    """
    for label, value in (("from_period", data.from_period), ("to_period", data.to_period)):
        if not _PERIOD_RE.match(value):
            raise HTTPException(status_code=422, detail=f"{label} must be in YYYY-MM format.")
    if data.to_period < data.from_period:
        raise HTTPException(status_code=422,
                            detail="to_period must not be before from_period.")

    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"client_id": data.client_id, "assets": [],
                                   "months_posted": 0, "depreciation_paise": 0,
                                   "remaining_months": 0})

    # FA-12, and this read is the one that mattered most: above a thousand
    # assets a "run the year" silently depreciated the first thousand and
    # reported `assets_considered` as a thousand — a month-end that looks
    # finished and is two-thirds done. Sorted after the walk, and on a
    # coalesced code because `asset_code` is NULLABLE and `sorted` raises on a
    # None against a str.
    assets = fetch_all(
        lambda: (db.table("fixed_assets").select("*")
                 .eq("firm_id", current_user["firm_id"]).eq("client_id", data.client_id)
                 .eq("is_disposed", False).is_("deleted_at", "null")),
        label="fixed_assets.run_depreciation")
    assets.sort(key=lambda a: (str(a.get("asset_code") or ""), str(a.get("id") or "")))

    results, months_posted, total_paise, remaining = [], 0, 0, 0
    for asset in assets:
        posted_here, passed_here, stopped_at, reason = [], [], None, None
        for period in _months_in_range(data.from_period, data.to_period):
            if months_posted >= DEPRECIATION_RUN_CHUNK:
                remaining += 1
                continue
            posted_month = _month_label(asset.get("depreciation_posted_through"))
            if posted_month and posted_month >= period:
                continue                      # already charged; not a failure
            if period < asset["purchase_date"][:7]:
                continue                      # before the asset existed
            try:
                out = _post_one_month(db, asset, period, current_user["firm_id"], current_user.get("id"))
            except HTTPException as e:
                # Stop THIS asset at the first refusal and keep its reason. Going
                # on would either skip a month (which the next call then refuses
                # for ever) or repeat the same refusal eleven times.
                stopped_at, reason = period, str(e.detail)
                break
            if out.get("posted"):
                posted_here.append({"period": period,
                                    "depreciation_paise": out["depreciation_paise"],
                                    "journal_entry_id": out.get("journal_entry_id")})
                months_posted += 1
                total_paise += out["depreciation_paise"]
            elif out.get("passed"):
                # A nil share of a positive year's figure (POST-A-437): the month is passed, posted-through has moved, and the next
                # month is owed. Listed, so the run says what it did with every month it was asked for.
                passed_here.append(period)
            elif out.get("message"):
                # Fully depreciated, or a pro-rated purchase month that rounds to
                # nothing. Not an error, and not silence either.
                stopped_at, reason = period, out["message"]
                break
        results.append({
            "asset_id": asset["id"], "asset_code": asset.get("asset_code"),
            "asset_name": asset.get("asset_name"),
            "months_posted": len(posted_here), "months": posted_here,
            "depreciation_paise": sum(m["depreciation_paise"] for m in posted_here),
            "months_passed": passed_here,
            "stopped_at": stopped_at, "reason": reason,
        })

    return api_response(True, {
        "client_id": data.client_id,
        "from_period": data.from_period, "to_period": data.to_period,
        "assets": results,
        "assets_considered": len(assets),
        "months_posted": months_posted,
        "depreciation_paise": total_paise,
        # Non-zero only when the chunk cap was hit. The run is resumable: call
        # again with the same range and it picks up where it stopped, because
        # every asset's own posted-through says where that is.
        "remaining_months": remaining,
        "chunk_limit": DEPRECIATION_RUN_CHUNK,
    })


@router.get("/{asset_id}/remaining-life")
def remaining_life(
    asset_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What the monthly postings will charge on one asset, financial year by financial year, until it is fully depreciated
    (POST-A-115): `project_remaining_life`, the postings' own arithmetic run forward. Asked for one asset when its row is opened,
    because a whole register's lives are thousands of rows a screen shows one asset at a time. It writes nothing."""
    db = _db()
    if not db:
        raise HTTPException(status_code=503, detail="The fixed-asset register cannot be read here.")
    asset = _live_asset(db, asset_id, current_user["firm_id"])
    # Row-addressed with no client_id in the request: one sentence for a missing asset and another client's, as the disposal
    # preview answers, so the response is not an oracle for which ids exist.
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")
    shift_days = fixed_asset_shift_days.of_asset(db, asset) if asset.get("extra_shift_class") else None
    return api_response(True, project_remaining_life(asset, ist_today().strftime("%Y-%m"), shift_days=shift_days))


def _month_of_sale(db, asset: dict, disposal_date: str) -> Optional[disposal_month.MonthOfSale]:
    """Both readings of the month an asset is sold in (`domain/fixed_assets/disposal_month`), or None where the asset is not depreciated.

    Asked once every earlier month is charged. The entries for the month of the sale and any after it are read back from the ledger, so what they
    charged for days after the sale comes back with it. Raises HTTPException, in words, where the days cannot be worked out yet."""
    if (asset.get("asset_category") or "Other") in _NOT_DEPRECIABLE or not asset.get("purchase_date"):
        return None
    if asset.get("depreciation_reversal_month"):
        raise HTTPException(status_code=409, detail=unfinished_reversal(asset)["sentence"])
    fixed_asset_split_service.refuse_before_the_split(asset, disposal_date[:7], asking="the days of it up to a sale cannot be told apart")
    bought, posted_through = str(asset["purchase_date"])[:10], asset.get("depreciation_posted_through")
    problem = disposal_month.cannot_be_charged_to(disposal_date, bought, posted_through, asset.get("opening_position_date"))
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    period, posted = disposal_date[:7], _month_label(posted_through) or ""
    if _month_label(asset.get("opening_position_date")) == period:
        return None                      # brought over as at this very day (a later one was refused above): it states the depreciation up to it
    already = _charged_in(db, asset, period, posted) if posted >= period else 0
    before = dict(asset, accumulated_depreciation_paise=int(asset.get("accumulated_depreciation_paise") or 0) - already)
    try:
        annual, _fy, _opening = _annual_depreciation_for_period(before, period)
        floor = _least_it_may_stand_at(before) if annual > 0 else 0
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    shift = fixed_asset_shift_days.of_month(db, asset, period)
    revised = fa_estimate.revised_from(asset)
    if revised and period < revised and shift.any:
        raise HTTPException(status_code=422, detail=(
            f"The life, rate, method or salvage value of this asset was revised from {_month_words(revised)}, and {shift.words()} are recorded for {_month_words(period)}, "
            "so what the days up to the sale cost cannot be worked out from the register. Put the earlier estimate back, or date the sale after the revision."))
    held = int(disposal_date[8:10]) - (int(bought[8:10]) if bought[:7] == period else 1) + 1
    if shift.total > held:
        raise HTTPException(status_code=422, detail=(
            f"{shift.words().capitalize()} are recorded for {_month_words(period)}, and the asset was held for {held} days of it. Correct the shift "
            "days first."))
    # A month charged before the estimate was revised cost what its own entry charged: the row no longer holds the estimate it was charged on.
    whole = _charged_in(db, asset, period, period) if revised and period < revised else _full_month(asset, annual, period)
    return disposal_month.work_out(disposal_date, bought, already, lambda days, days_in_month: _with_the_extra_shift(
        before, annual, period, whole * days // days_in_month, shift, floor))


def _settled(month: Optional[disposal_month.MonthOfSale], day_counted: Optional[bool]) -> Optional[disposal_month.Reading]:
    """The reading the disposal charges, refused in words where the two differ and nobody has chosen."""
    try:
        return month.settle(day_counted) if month else None
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def _register_after_the_sale(asset: dict, disposal_date: str, adjustment_paise: int) -> dict:
    """The register's own figures once depreciation to the sale is charged or taken back, written with the disposal's claim; empty where it is nil."""
    if not adjustment_paise:
        return {}
    _annual, fy, opening = _annual_depreciation_for_period(asset, disposal_date[:7])
    accumulated = int(asset.get("accumulated_depreciation_paise") or 0) + adjustment_paise
    return {"accumulated_depreciation_paise": accumulated, "current_wdv_paise": int(asset["purchase_cost_paise"]) - accumulated,
            "depreciation_posted_through": disposal_date, "depreciation_fy": fy, "depreciation_fy_start_accum_paise": opening}


def _month_of_sale_payload(month: disposal_month.MonthOfSale, asset: dict, consideration_paise: int) -> dict:
    """Both readings as the screen shows them, each with what the asset would then stand at and the gain or loss."""
    stands = int(asset["purchase_cost_paise"]) - int(asset.get("accumulated_depreciation_paise") or 0)
    return {"month": month.month, "days_in_month": month.days_in_month, "already_charged_paise": month.already_charged_paise,
            "choice_needed": month.choice_needed, "note": disposal_month.NOTE_2,
            "readings": [{"day_counted": r.day_counted, "days": r.days, "depreciation_paise": r.depreciation_paise,
                          "adjustment_paise": r.adjustment_paise, "wdv_at_disposal": stands - r.adjustment_paise,
                          "gain_loss_paise": consideration_paise - (stands - r.adjustment_paise)} for r in month.readings]}


@router.get("/{asset_id}/disposal-preview")
def preview_disposal(
    asset_id: str,
    proceeds_paise: Annotated[int, Query(ge=0)] = 0,
    disposal_date: Annotated[Optional[str], Query()] = None,
    gst_rate_bps: Annotated[Optional[int], Query()] = None,
    is_interstate: Annotated[bool, Query()] = False,
    is_supply: Annotated[Optional[bool], Query()] = None,
    disposal_day_counted: Annotated[Optional[bool], Query()] = None,
    current_user: dict = Depends(rbac("accounting", "read"))
):
    """What disposing this asset on these terms would cost, before confirming.

    WHY THIS EXISTS (FA-08b). The disposal panel showed a P&L computed on the
    GROSS proceeds. The moment a disposal carries GST that figure is wrong by
    the tax — which belongs to the government, not to the seller — and CGST Act
    s.18(6) may demand MORE than that tax besides. Neither could be worked out
    in the browser without putting a statutory calculation there, so the screen
    asks.

    It WRITES NOTHING and posts no journal. Same computation the disposal
    itself runs, from the same module, so what the CA is shown is what gets
    posted — two derivations of one figure is how a preview comes to disagree
    with the thing it previews.
    """
    db = _db()
    if not db:
        return api_response(True, {"asset_id": asset_id, "section_18_6": None})

    asset = _live_asset(db, asset_id, current_user["firm_id"])
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    # Row-addressed with no client_id in the request, so the mount-level guard
    # never fires — the same IDOR family as dispose_asset. One message for both
    # branches so the response is not an oracle for which asset ids exist.
    if not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")

    if gst_rate_bps is not None and int(gst_rate_bps) not in s186.ALLOWED_RATES_BPS:
        raise HTTPException(
            status_code=422,
            detail=("gst_rate_bps must be one of "
                    + ", ".join(str(r) for r in s186.ALLOWED_RATES_BPS)))

    disposal_date = query_day(disposal_date, "disposal_date")
    when = disposal_date or ist_today().isoformat()
    result = s186.compute(
        credit_taken=s186.TaxHeads(
            cgst_paise=int(asset.get("cgst_paise") or 0),
            sgst_paise=int(asset.get("sgst_paise") or 0),
            igst_paise=int(asset.get("igst_paise") or 0)),
        itc_was_taken=asset.get("itc_eligible"),
        invoice_date=asset.get("purchase_date"),
        disposal_date=when,
        proceeds_paise=int(proceeds_paise),
        rate_bps=gst_rate_bps,
        is_interstate=is_interstate,
        is_supply=is_supply,
    )
    tax_charged = result.tax_on_transaction_value.total_paise
    # What stands in the way of posting it, and the days up to the sale: the refusals dispose_asset makes, shown before the CA commits.
    outstanding = _depreciation_months_outstanding(asset, when)
    month, blocked = None, None
    if not outstanding:
        try:
            month = _month_of_sale(db, asset, when)
        except HTTPException as e:
            blocked = str(e.detail)
    # Measured on the consideration NET of tax, exactly as the disposal measures it. The buyer's tax is not the seller's proceeds.
    consideration = int(proceeds_paise) - tax_charged
    settled = month is None or disposal_day_counted is not None or not month.choice_needed
    reading = month.settle(disposal_day_counted) if month and settled else None
    wdv = int(asset["purchase_cost_paise"]) - int(
        asset.get("accumulated_depreciation_paise") or 0) - (reading.adjustment_paise if reading else 0)
    # A figure that depends on a choice still to be made, or on a month still to be posted, is not known and is not shown as one.
    known = settled and not outstanding and not blocked
    return api_response(True, {
        "asset_id": asset_id,
        "disposal_date": when,
        "wdv_at_disposal": wdv if known else None,
        "gain_loss_paise": consideration - wdv if known else None,
        "tax_charged_paise": tax_charged,
        "depreciation_months_outstanding": outstanding,
        "blocked": blocked,
        "month_of_sale": _month_of_sale_payload(month, asset, consideration) if month else None,
        "section_18_6": _section_18_6_payload(result, tax_charged),
    })


@router.patch("/{asset_id}/dispose")
def dispose_asset(
    asset_id: str,
    data: DisposalIn,
    current_user: dict = Depends(rbac("accounting", "write"))
):
    """
    Dispose of an asset (sale, scrapped, written off).
    Creates disposal journal with gain/loss on disposal.
    CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    Atomicity (C1 fix): the asset is claimed FIRST via a conditional update
    (WHERE is_disposed = false) before any journal is posted. A second/retry
    request that loses the race — or arrives after a prior successful
    disposal — affects zero rows and 409s before ever touching the ledger,
    so a duplicate disposal journal can never be created. As of task #103,
    `journal_for_asset_disposal` re-raises unexpected errors instead of
    swallowing them into a None return (a None return can now only mean
    `_USE_MOCK`); either a raised exception or a None journal_id rolls the
    claim back so the asset is never left "disposed" with no corresponding
    journal.
    """
    db = _db()
    if not db:
        return api_response(True, {"asset_id": asset_id, "disposed": True})

    asset = _live_asset(db, asset_id, current_user["firm_id"])
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    # Same row-addressed gap as post_depreciation, and likewise a WRITE: this
    # posts a disposal journal with gain/loss. Checked before the conditional
    # claim described above, so an unassigned caller never reaches the ledger.
    if not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")
    fixed_asset_components.refuse_disposal_with_live_components(db, current_user["firm_id"], asset["client_id"], asset_id)

    disposal_type   = data.disposal_type
    sale_proceeds   = data.sale_proceeds_paise
    disposal_date   = data.disposal_date or ist_today().isoformat()
    disposal_notes  = data.notes if data.notes is not None else asset.get("notes")

    # task #232 audit finding: fixed_assets.py never checked the FY lock —
    # checked before any mutation, same as the purchase/depreciation paths.
    period_validation_service.validate_posting_date(current_user["firm_id"], disposal_date)
    # A disposal that STATES a GST rate is a supply (CGST Act s.18(6), the tax posted below): its journal credits GST Output
    # and `gst_return_service._disposals_declaring_gst` reads exactly these rows (disposal_gst_rate_bps NOT NULL) into GSTR-3B
    # Table 3.1(a). So the client's FILED-RETURN lock applies to it as it does to create_asset, correct_asset and
    # delete_asset (POST-A-089). A disposal that states no rate (a scrapping, a write-off) posts no tax leg and is declared
    # nowhere, so it is not asked: refusing it would stop routine bookkeeping that changes no return. Checked before the
    # conditional claim below, so a refused disposal never touches the asset.
    #
    # THE LOCK IS THE COMBINED ONE (any return covering the date), not "GSTR-3B filed": the sale of an asset is an outward supply,
    # which CGST Act section 37 puts in the GSTR-1 even though this product's GSTR-1 build has no document to carry it, and from
    # July 2025 the portal fills Table 3.1 of the GSTR-3B from the GSTR-1. An asset BOUGHT is in the GSTR-3B alone (POST-A-963).
    if data.gst_rate_bps is not None:
        period_lock_service.assert_open(db, current_user["firm_id"], asset.get("client_id"), disposal_date)

    # FA-08: the gain or loss is computed from what has been POSTED, so every
    # unposted month is a WDV that is too high and a gain that is too small.
    # Refused, and named, exactly as post_depreciation refuses a skipped month —
    # posting them here would be four journals behind one click, in a
    # transaction the CA thinks is about a sale.
    outstanding = _depreciation_months_outstanding(asset, disposal_date)
    if outstanding:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Depreciation for {', '.join(outstanding)} has not been posted. "
                f"The gain or loss on disposal is computed from the written-down "
                f"value, so posting it now would book a WDV {len(outstanding)} "
                f"month{'s' if len(outstanding) > 1 else ''} too high. Post "
                f"{outstanding[0]} first."
            ),
        )

    # The days of the month of the sale (Schedule II Part C Note 2, POST-A-113), worked out before the claim so a refusal touches nothing.
    month = _month_of_sale(db, asset, disposal_date)
    reading = _settled(month, data.disposal_day_counted)
    adjustment = reading.adjustment_paise if reading else 0
    register = _register_after_the_sale(asset, disposal_date, adjustment)

    # CGST Act s.18(6) — the HIGHER of the credit taken on the asset, reduced
    # for the time it was held, and the tax on the transaction value under
    # s.15 (FA-08b). Worked out BEFORE the claim so a rate the engine cannot
    # split refuses the whole disposal rather than leaving the asset marked
    # disposed with a journal that has no tax on it.
    #
    # Only the transaction-value limb is POSTED. Where the reduced credit is
    # the higher limb the excess is reported and left for the CA to raise:
    # two Rules prescribe the reduction and give different figures, and there
    # is no invoice behind the difference. See domain/gst/section_18_6.
    section_18_6 = s186.compute(
        credit_taken=s186.TaxHeads(
            cgst_paise=int(asset.get("cgst_paise") or 0),
            sgst_paise=int(asset.get("sgst_paise") or 0),
            igst_paise=int(asset.get("igst_paise") or 0)),
        itc_was_taken=asset.get("itc_eligible"),
        invoice_date=asset.get("purchase_date"),
        disposal_date=disposal_date,
        proceeds_paise=sale_proceeds,
        rate_bps=data.gst_rate_bps,
        is_interstate=data.is_interstate,
        is_supply=data.is_supply,
    )
    output_tax = {
        "cgst_paise": section_18_6.tax_on_transaction_value.cgst_paise,
        "sgst_paise": section_18_6.tax_on_transaction_value.sgst_paise,
        "igst_paise": section_18_6.tax_on_transaction_value.igst_paise,
    }

    _refuse_a_disposal_that_strands_a_reclassification(db, current_user["firm_id"], asset, asset_id, disposal_date)

    # Capture pre-disposal values for rollback before any mutation.
    prior_disposal_date  = asset.get("disposal_date")
    prior_disposal_value = asset.get("disposal_value_paise")
    prior_notes           = asset.get("notes")
    prior_register        = {k: asset.get(k) for k in register}
    sale_depreciation_id  = None

    def _rollback_claim():
        if sale_depreciation_id:
            _take_back_the_sale_depreciation(db, asset, sale_depreciation_id, disposal_date, current_user.get("id"))
        db.table("fixed_assets").update({
            **prior_register,
            "is_disposed":            False,
            "disposal_date":          prior_disposal_date,
            "disposal_value_paise":   prior_disposal_value,
            "notes":                  prior_notes,
            "disposal_is_supply":     None,
            "disposal_gst_rate_bps":  None,
            "disposal_is_interstate": False,
            "disposal_day_counted":   None,
            "before_disposal":        None,
        }).eq("id", asset_id).eq("firm_id", current_user["firm_id"]).execute()

    # Claim the disposal atomically: only succeeds if still not disposed.
    claim = db.table("fixed_assets").update({
        "is_disposed":            True,
        "disposal_date":          disposal_date,
        "disposal_value_paise":   sale_proceeds,
        "notes":                  disposal_notes,
        # Migration 383. Recorded with the claim, so a disposal and its GST
        # treatment arrive together — gst_return_service reads these columns
        # as the DOCUMENT behind the output tax, and a row carrying tax in the
        # ledger and nothing here is the books-vs-ledger difference this whole
        # change exists to close.
        "disposal_is_supply":     data.is_supply,
        "disposal_gst_rate_bps":  data.gst_rate_bps,
        "disposal_is_interstate": bool(data.is_interstate),
        # The register moves with the claim, so an asset is never sold with its last days uncharged, and the claim is conditional on the version
        # the days were worked out from: a month posted or taken back in between makes it a miss.
        **register,
        "disposal_day_counted":   reading.day_counted if month and month.choice_needed else None,
        # What stood before, so that a sale recorded by mistake can be taken back (POST-A-773, migration 870).
        "before_disposal":        fixed_asset_disposal_undo.as_it_stands(asset),
    }).eq("id", asset_id).eq("firm_id", current_user["firm_id"]).eq("is_disposed", False)
    claim = _with_version_as_read(_with_marker_as_read(claim, asset), asset)
    if "accumulated_account_id" in asset:
        # POST-A-345: the disposal debits the ledger THIS COPY names; if a reclassification moved the asset since it was read, the claim
        # misses instead of clearing the wrong ledger.
        _p = accumulated_account_pointer(asset)
        claim = claim.eq("accumulated_account_id", _p) if _p else claim.is_("accumulated_account_id", "null")
    claim = claim.execute()
    if not claim.data:
        if "accumulated_account_id" in asset:
            raise HTTPException(status_code=409, detail=(
                "Asset already disposed, or its depreciation changed since you opened it (a month posted or taken back, or a "
                "reclassification, in between). Reload the asset and try again."))
        raise HTTPException(status_code=409, detail="Asset already disposed")

    asset.update({**register, "disposal_date": disposal_date})

    try:
        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        if adjustment:
            sale_depreciation_id = _journal_svc.journal_for_depreciation_to_a_sale(
                asset, adjustment, disposal_date, f"{reading.days} days", current_user["firm_id"], asset["client_id"],
                created_by=current_user.get("id"))
        journal_id = _journal_svc.journal_for_asset_disposal(
            asset, sale_proceeds, current_user["firm_id"], asset["client_id"],
            output_tax=output_tax, created_by=current_user.get("id"))
    except AccumulatedLedgerUnavailable as e:
        # The ledger this asset's accumulated depreciation is kept in cannot be used (POST-A-345): undo the claim and say what to repair.
        _rollback_claim()
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception:
        # Compensate: the claim above must never be left standing without a
        # journal behind it — undo it so a retry can cleanly start over.
        _rollback_claim()
        raise
    if journal_id is None:
        _rollback_claim()
        raise HTTPException(status_code=502, detail="Failed to post the disposal journal. The asset has not been disposed — please retry.")

    wdv = asset["purchase_cost_paise"] - asset.get("accumulated_depreciation_paise", 0)
    # NET of the tax the buyer paid. The proceeds figure is what crossed the
    # bank; the output tax inside it belongs to the government, not to the
    # seller, so counting it as consideration would overstate the gain by
    # exactly the tax. The journal above measures the same way.
    tax_charged = sum(output_tax.values())
    gain_loss = (sale_proceeds - tax_charged) - wdv

    timeline_service.log(asset["client_id"], "accounting", "Asset Disposed",
        f"{asset.get('asset_code')}: {disposal_type} — {rupee_whole_text(sale_proceeds)} proceeds, "
        f"{'gain' if gain_loss >= 0 else 'loss'} {rupee_whole_text(abs(gain_loss))}", "warning",
        firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))

    return api_response(True, {
        "asset_id":        asset_id,
        "disposal_type":   disposal_type,
        "sale_proceeds":   sale_proceeds,
        "wdv_at_disposal": wdv,
        "gain_loss_paise": gain_loss,
        "journal_entry_id": journal_id,
        # CGST Act s.18(6), with BOTH readings of the reduction rule and the
        # working behind each. Served rather than summarised: this is a sum
        # the CA pays over on the client's behalf, and the excess over the
        # tax charged is theirs to raise.
        "section_18_6":    _section_18_6_payload(section_18_6, tax_charged),
        # What the month of the sale was charged, and what the entry dated the day of the sale did about it. None for an asset not depreciated.
        "depreciation_to_the_sale": None if reading is None else {
            "days": reading.days, "day_counted": reading.day_counted, "depreciation_paise": reading.depreciation_paise,
            "adjustment_paise": adjustment, "journal_entry_id": sale_depreciation_id},
    })


@router.post("/{asset_id}/dispose/take-back")
def take_back_disposal(asset_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Take back a disposal recorded by mistake: its entries are reversed on the day of the sale and the register stands as it did before.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    db = _db()
    if not db:
        return api_response(True, {"asset_id": asset_id, "disposed": False})
    asset = _live_asset(db, asset_id, current_user["firm_id"])
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")
    done = fixed_asset_disposal_undo.take_back(
        db, firm_id=current_user["firm_id"], asset=asset, actor_id=current_user.get("id"),
        as_read=lambda query, row: _with_version_as_read(_with_marker_as_read(query, row), row),
        reverse=_reverse_tolerating_already_reversed, why=_why_a_reversal_failed)
    log_event(current_user["firm_id"], "fixed_asset", asset_id, "disposal_taken_back", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data=dict(asset), new_data=done)
    timeline_service.log(asset["client_id"], "accounting", "Disposal Taken Back",
                         f"{asset.get('asset_code')}: the disposal recorded for {day_text(done['sold_on'])} was taken back", "warning",
                         firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return api_response(True, done)


def _take_back_the_sale_depreciation(db, asset: dict, entry_id: str, sold_on: str, actor_id: Optional[str]) -> None:
    """Reverse the depreciation posted to a sale whose own entry then failed, so the register goes back with the ledger behind it."""
    try:
        _reverse_tolerating_already_reversed(db, asset["firm_id"], entry_id, sold_on,
                                             f"Reversal: the disposal of {asset.get('asset_code')} was not recorded", actor_id)
    except Exception as exc:
        from core.observability import capture_posting_failure
        capture_posting_failure(exc, operation="fixed_assets.dispose.sale_depreciation_reversal", firm_id=asset["firm_id"],
                                client_id=asset.get("client_id"), asset_id=asset["id"])
        raise HTTPException(status_code=502, detail=(
            f"The disposal could not be recorded, and the depreciation entry it posted first ({entry_id}) could not be reversed "
            f"({_why_a_reversal_failed(exc)}). The asset still shows as disposed. Reverse that entry from the ledger and report this.")) from exc


def _section_18_6_payload(result, tax_charged_paise: int) -> dict:
    """The s.18(6) working, in the shape the screen renders (FA-08b).

    BOTH readings of the reduction rule are served and neither is chosen. Rule
    40(2) reduces the credit by five percentage points a quarter or part
    quarter; Rule 44(6), through Rule 44(1)(b), pro-rates it over the remaining
    useful life in months out of sixty. They give different figures, neither
    could be read against the Rules from this environment, and this is a sum
    the CA pays over — so the screen shows both, the same shape
    `interest_on_rule_37_reversal` takes for the two Rule 37 clocks.

    `excess_over_tax_charged_paise` is what the journal did NOT post: the tax
    on the transaction value is on the ledger, and the difference where the
    reduced credit is the higher limb is the CA's to raise.
    """
    def heads(h) -> dict:
        return {"cgst_paise": h.cgst_paise, "sgst_paise": h.sgst_paise,
                "igst_paise": h.igst_paise, "total_paise": h.total_paise}

    return {
        "applies": result.applies,
        "readings_agree": result.readings_agree,
        "credit_taken": heads(result.credit_taken),
        "tax_on_transaction_value": heads(result.tax_on_transaction_value),
        "tax_charged_paise": tax_charged_paise,
        "readings": [
            {
                "reading": r.reading,
                "elapsed": r.elapsed,
                "working": r.remaining_fraction,
                "reduced_credit": heads(r.reduced_credit),
                "amount_payable": heads(r.amount_payable),
                "basis": r.basis,
                "excess_over_tax_charged_paise":
                    max(0, r.amount_payable.total_paise - tax_charged_paise),
            }
            for r in result.readings
        ],
        "caveats": list(result.caveats),
        "gaps": list(result.gaps),
    }


# ─────────────────────── FA-10: correcting the register ──────────────────────
#
# Until this, an asset was final the moment it was saved. A CA who typed
# ₹15,00,000 for ₹1,50,000 had three options and all three were wrong: dispose
# at nil proceeds (which books a fabricated loss, and first demands every
# unposted month be depreciated); reverse the journal through the generic
# accounting endpoint (which leaves the register claiming a cost the ledger no
# longer carries, and register-integrity does not notice because
# journal_entry_id is still populated); or a database console.
#
# The shape here is the one migrations 266/275/276 established for journals:
# append-only on the ledger, a correction while the period is OPEN, and the
# audit log — not the row — is what is immutable.


def _reverse_tolerating_already_reversed(db, firm_id: str, entry_id: str,
                                         reversal_date: str, narration: str,
                                         actor_id: Optional[str]) -> Optional[str]:
    """Reverse, treating "already reversed" as work that is done.

    A correction that failed partway is completed by RETRYING it, and on the
    retry the reversal is already on the ledger. Surfacing reverse_entry's 409
    there would report a failure for the one step that had succeeded.
    """
    try:
        return _journal_svc.reverse_entry(
            db, firm_id, entry_id, reversal_date,
            narration=narration, created_by=actor_id)
    except HTTPException as exc:
        if exc.status_code == 409 and "already been reversed" in str(exc.detail):
            return None
        raise


def _next_unposted_month(asset: dict) -> Optional[str]:
    """The month a further posting would charge, or None if none is posted yet."""
    posted = _month_label(asset.get("depreciation_posted_through"))
    return _next_month(posted) if posted else None


def _previous_month(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _why_a_reversal_failed(exc: Exception) -> str:
    """A failure in words for the browser: the one speaker of the reclassification service (an HTTPException's own sentence, the kernel's
    ValueError, otherwise `core.exceptions.unhandled_failure`), so a database refusal is never shown as its error dict."""
    from services.amortisation_reclass_service import why
    return why(exc)


def _refuse_a_disposal_that_strands_a_reclassification(db, firm_id: str, asset: dict, asset_id: str, disposal_date: str) -> None:
    """POST-A-345. Two refusals, both made before the claim so a refused disposal touches nothing.

    An asset whose move into the Accumulated Amortisation ledger did not finish has part of its amortisation in each ledger: a disposal
    debits whichever the pointer names for the whole register figure and the undo then refuses a disposed asset. And an asset whose
    amortisation was moved by a reclassification dated AFTER this disposal would have the new ledger debited before it was credited, so
    every balance sheet cut in between would show a debit balance on a contra account. An asset created in its own ledger has no such
    entry."""
    from services.amortisation_reclass_service import unfinished_move_reason
    half_moved = unfinished_move_reason(db, firm_id, asset["client_id"], asset)
    if half_moved:
        raise HTTPException(status_code=422, detail=half_moved)
    if accumulated_account_pointer(asset):
        moved_on = [str(e["entry_date"])[:10] for e in live_reclass_entries(db, firm_id, asset["client_id"], asset_id)]
        if moved_on and disposal_date < max(moved_on):
            raise HTTPException(status_code=422, detail=(
                f"This asset's accumulated amortisation was moved into its own ledger by a reclassification dated {day_text(max(moved_on))}. "
                f"A disposal dated {day_text(disposal_date)} would debit that ledger before it was credited. Date the disposal on or after "
                f"{day_text(max(moved_on))}, or undo the reclassification first."))


def live_reclass_entries(db, firm_id: str, client_id: str, asset_id: str) -> list:
    """The asset's live amortisation-reclassification entries: empty for an asset created in its own ledger."""
    from services.amortisation_reclass_service import live_entries
    return live_entries(db, firm_id, client_id, [asset_id])


def _repointed_for_category(db, firm_id: str, client_id: str, asset: dict, changes: dict) -> dict:
    """`{"accumulated_account_id": <ledger id or None>}` when a correction that changes an asset's CATEGORY moves it between the shared
    Accumulated Depreciation ledger and the Accumulated Amortisation ledger, `{}` otherwise (POST-A-345).

    The new category is judged by the predicate that decided it when the asset was born. It is asked BEFORE the acquisition is reversed,
    so a refusal leaves nothing half-done. Nothing is posted by then (Tier B refuses a depreciated asset), so there is no credit to move
    and the pointer is simply re-decided. An asset that nevertheless carries accumulated depreciation is refused: a pointer that flipped
    under a credit would leave that credit in the ledger the asset no longer points at."""
    if "asset_category" not in changes:
        return {}
    new_pointer = birth_pointer(db, firm_id, client_id, changes["asset_category"])
    if new_pointer == accumulated_account_pointer(asset):
        return {}
    if int(asset.get("accumulated_depreciation_paise") or 0) != 0:
        raise HTTPException(
            status_code=422,
            detail=("This asset already carries accumulated depreciation, and the new category would keep it in a different ledger. "
                    "Reverse the depreciation first, or leave the category as it is."))
    return {"accumulated_account_id": new_pointer}


def _claim_the_new_ledger_first(db, firm_id: str, asset: dict, asset_id: str, update: dict, changes: dict, reason, current_user: dict) -> bool:
    """POST-A-349 (2). A category that moves the asset between the shared Accumulated Depreciation ledger and its own is CLAIMED BEFORE
    the acquisition entry is touched, and the pointer leaves `update` (the correction's last write carries none).

    The compare-and-set used to be that last write, after the old entry was reversed and the new one posted: if the asset's first month
    of depreciation landed in between, the write was refused with the acquisition already replaced under the new category and the
    register still on the old one. Now the claim is the first thing that changes, so a refusal means nothing has moved, and a first
    month that starts after the claim is credited to the new ledger, which is the right one (the posting's own register write is a
    compare-and-set on the pointer it read). The correction's last write is then a compare-and-set on the accumulated figure, so a month
    posted on the OLD cost since the claim is refused and not written over. Returns whether a claim was made. Nothing to claim when the
    category does not change the ledger."""
    if "accumulated_account_id" not in update:
        return False
    claim = {"accumulated_account_id": update.pop("accumulated_account_id"), "asset_category": changes["asset_category"],
             "updated_at": datetime.now(timezone.utc).isoformat()}
    log_event(
        firm_id, "fixed_asset", asset_id, "update",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={"asset_code": asset.get("asset_code"), "asset_category": asset.get("asset_category"),
                  "accumulated_account_id": asset.get("accumulated_account_id")},
        new_data=claim,
        metadata={"reason": reason or None, "action": "category_claimed_before_the_acquisition_moves"},
    )
    _write_correction_and_say_if_refused(db, firm_id, asset, asset_id, claim, current_user)
    return True


def _write_correction_and_say_if_refused(db, firm_id: str, asset: dict, asset_id: str, update: dict, current_user: dict,
                                         after_claim: bool = False) -> None:
    """The correction's final write. The edit-log row for the correction was written before the mutation, by design; when the write is
    refused this one says the mutation did not happen, so the log is not left claiming a correction the register never received."""
    try:
        _write_correction(db, firm_id, asset, asset_id, update, after_claim=after_claim)
    except HTTPException:
        log_event(firm_id, "fixed_asset", asset_id, "update",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  metadata={"action": "correction_not_applied",
                            "reason": "the asset changed while it was being corrected, so the register was not written"})
        raise


def _write_correction(db, firm_id: str, asset: dict, asset_id: str, update: dict, after_claim: bool = False) -> None:
    """A write of the register by the correction. When it carries a re-decided ledger (POST-A-345) it is a compare-and-set on the
    pointer and the figure the request read: the first month's depreciation that landed since was credited to the OLD ledger, and
    writing the new pointer now would leave it there. Since POST-A-349 that write is the CLAIM made before the acquisition entry is
    reversed, and the final write of the other fields carries no pointer.

    `after_claim` is that final write. The pointer is the new one by then, so nothing compares it, and what a month of depreciation
    posted since the claim changes is the accumulated figure: the cost and book value in `update` were worked out from the figure read
    at the start, and a month computed on the OLD cost must not be left beside a cost that changed under it."""
    final = db.table("fixed_assets").update(update).eq("id", asset_id).eq("firm_id", firm_id)
    if after_claim:
        final = final.eq("accumulated_depreciation_paise", int(asset.get("accumulated_depreciation_paise") or 0))
        if not (final.execute().data or []):
            raise HTTPException(status_code=409, detail=(
                "A month of depreciation was posted on this asset while its category was being corrected, so the cost and the book value "
                "were not written: that month was worked out on the old cost. The new category's ledger is already in place and the "
                "acquisition entry has been replaced at the corrected cost. Reverse that month, then send the correction again."))
        return
    if "accumulated_account_id" not in update:
        final.execute()
        return
    _p = accumulated_account_pointer(asset)
    final = final.eq("accumulated_account_id", _p) if _p else final.is_("accumulated_account_id", "null")
    final = final.eq("accumulated_depreciation_paise", int(asset.get("accumulated_depreciation_paise") or 0))
    if not (final.execute().data or []):
        raise HTTPException(status_code=409, detail=(
            "The asset changed while its category was being corrected (its first month of depreciation was posted, or it was moved to "
            "another ledger), so nothing was changed: the claim on the new ledger is made before the acquisition entry is touched. "
            "Reverse that month first, then send the correction again."))


def _settle_the_block_name(db, asset: dict, changes: dict) -> None:
    """Give a CHANGED Income-tax block its one spelling, or refuse it (POST-B-220). The name on file is not asked about again."""
    typed = changes.get("it_block_key")
    if typed and typed != asset.get("it_block_key"):
        changes["it_block_key"] = income_tax_block_names.settled(db, asset["firm_id"], asset["client_id"], typed)


def _settle_the_extra_shift_class(db, asset: dict, changes: dict) -> None:
    """Judge a CHANGED extra shift class, and a change of category under one (Schedule II Part C Note 6, POST-A-597). The classes are all plant and
    machinery, so no other category carries one; and a class is not taken away from under days recorded for a month still to be charged, which
    would then bear nothing without a word."""
    after = {**asset, **changes}
    key = after.get("extra_shift_class")
    if key == asset.get("extra_shift_class") and after.get("asset_category") == asset.get("asset_category"):
        return
    if key and extra_shift.shift_class(key) is None:
        raise HTTPException(status_code=422, detail="Choose the class from the list: only the classes Schedule II does not mark NESD bear extra shift depreciation.")
    if key and after.get("asset_category") != extra_shift.CATEGORY:
        raise HTTPException(status_code=422, detail=(
            f"Extra shift depreciation is for plant and machinery alone: every class of Schedule II that is not marked NESD is one. This asset is "
            f"under {after.get('asset_category') or 'no category'}, so it carries no such class."))
    if not key:
        posted = _month_label(asset.get("depreciation_posted_through")) or ""
        waiting = [m for m in fixed_asset_shift_days.of_asset(db, asset) if m > posted]
        if waiting:
            raise HTTPException(status_code=422, detail=(
                f"Extra shift days are recorded for {', '.join(_month_words(m) for m in waiting)}, not charged yet. Take them away first, or they would "
                "bear no depreciation."))


#: What an asset brought over may have recorded about the input credit on its purchase (POST-B-226).
_CREDIT_FACTS = frozenset({"igst_paise", "cgst_paise", "sgst_paise", "itc_eligible", "itc_blocked_reason"})


def _as_a_change_of_estimate(asset: dict, revised: dict, of_the_estimate: set) -> dict:
    """What the register keeps when the life, rate, method or salvage of an asset already depreciated is revised (POST-A-953): the first month the new estimate
    charges and what had accumulated by then, so what is left is spread over the life that is left (AS 10 paragraphs 52, 53 and 63 with AS 5 paragraph 24).
    Nothing for an asset never depreciated: its life still runs from the day it was bought."""
    month = _next_unposted_month(asset)
    accumulated = int(asset.get("accumulated_depreciation_paise") or 0)
    if not of_the_estimate or not month or accumulated <= 0 or (asset.get("asset_category") or "Other") in _NOT_DEPRECIABLE:
        return {}
    now = {**asset, **revised}
    try:
        life = _straight_line_life(now) if now.get("depreciation_method", "WDV") == "SL" else int(now.get("useful_life_years") or 0)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if life:
        refuse_a_life_that_is_over(asset, life, month)
    return {"estimate_from": f"{month}-01", "estimate_accumulated_paise": accumulated}


def refuse_a_life_that_is_over(asset: dict, life: int, month: str) -> None:
    """There is no life left to spread a charge over, which is a sentence for the CA and never a division by nothing."""
    if fa_estimate.months_left(asset["purchase_date"], life, month) > 0:
        return
    raise HTTPException(status_code=422, detail=(
        f"A life of {life} year{'' if life == 1 else 's'} from {day_text(asset['purchase_date'])} ended on {day_text(fa_estimate.life_ends_on(asset['purchase_date'], life).isoformat())}, "
        f"before {_month_words(month)}, the next month to be charged, so there is no life left to spread the rest over. Give a life that is still running, or dispose of the "
        "asset if it is no longer in use."))


def _estimate_after_taking_back(asset: dict, period: str, posted_through: Optional[str], accumulated: int) -> dict:
    """The revised estimate once `period` is taken back: where the month was charged before the revision, the estimate begins at that month instead, so the
    month is charged again on the life the register now holds; with nothing posted any more the life runs from the purchase. Empty where it stands."""
    revised = fa_estimate.revised_from(asset)
    if revised is None or (posted_through and period >= revised):
        return {}
    if posted_through is None:
        return {"estimate_from": None, "estimate_accumulated_paise": None}
    return {"estimate_from": f"{period}-01", "estimate_accumulated_paise": accumulated}


def _credit_of_an_opening_asset(asset: dict, changes: dict, tier_a: set, tier_b: set) -> tuple[set, set]:
    """(tier A, tier B) for a correction of an asset brought over: the credit facts are a RECORD there and not part of an acquisition.

    On an asset bought here they are Tier B, because the acquisition journal carried the tax. One brought over has no such journal and its cost
    is the one the opening balances carry whatever the answer, so recording them moves nothing in the books. Section 18(6) at a disposal and
    Rule 43 read them, and a disposal already made has been worked out from what was there, so it is refused."""
    given = tier_b & _CREDIT_FACTS
    if not given or not asset.get("opening_position_date"):
        return tier_a, tier_b
    if asset.get("is_disposed"):
        raise HTTPException(status_code=422, detail=(
            "This asset has been disposed of, and the tax on its sale was worked out from the input credit on file, so it stays as it is."))
    for head in given & {"igst_paise", "cgst_paise", "sgst_paise"}:
        changes[head] = int(changes[head] or 0)
    after = {**asset, **{k: changes[k] for k in given}}
    problem = opening_register.credit_problem(sum(int(after.get(h) or 0) for h in ("igst_paise", "cgst_paise", "sgst_paise")), after.get("itc_eligible"))
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    return tier_a | given, tier_b - given


@router.patch("/{asset_id}")
def correct_asset(
    asset_id: str,
    data: FixedAssetUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write"))
):
    """Correct an asset already in the register.

    exclude_unset, NOT exclude_none: clearing `location` to null is a real
    edit, and exclude_none would drop it silently — PAY-12's mechanism.
    """
    db = _db()
    if not db:
        return api_response(True, {"asset_id": asset_id, "corrected": []})

    asset = _live_asset(db, asset_id, current_user["firm_id"])
    # Row-addressed by asset_id with no client_id in the request, so the
    # mount-level guard never fires — the same IDOR family as post_depreciation
    # and dispose_asset, and likewise a WRITE. One message for both branches so
    # the response is not an oracle for which asset ids exist.
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")
    firm_id, client_id = current_user["firm_id"], asset["client_id"]

    changes = data.model_dump(exclude_unset=True)
    reason = (changes.pop("reason", None) or "").strip()
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to correct — no field was sent.")

    tier_a = set(changes) & _TIER_A_FIELDS
    tier_b = set(changes) & _TIER_B_FIELDS
    tier_c = set(changes) & _TIER_C_FIELDS

    # Recording the asset as a part of another, or as a whole asset again (POST-B-214): the parent is asked as the create door asks it,
    # and an asset with components of its own is not made a component.
    fixed_asset_components.assert_parent(db, firm_id, client_id, changes.get("component_of"), asset_id=asset_id)
    fixed_asset_split_service.refuse_what_the_one_entry_carries(
        db, asset, asking="its cost, category and purchase are not corrected on their own", about=bool(tier_b))
    fixed_asset_split_service.refuse_another_place_for_a_part(asset, changes)

    # THE ROWS A CORRECTION NAMES ARE THIS CLIENT'S (POST-A-338), asked before anything is reversed or reposted: the create door asks
    # the same three, and this door copies them onto the register and into the new acquisition journal.
    named_row_ownership.vendor_is_the_clients(db, firm_id, client_id, changes.get("vendor_id"))
    named_row_ownership.purchase_bill_is_the_clients(db, firm_id, client_id, changes.get("purchase_bill_id"))
    named_row_ownership.bank_account_is_the_clients(db, firm_id, client_id, changes.get("bank_account_id"))

    _settle_the_block_name(db, asset, changes)
    _settle_the_extra_shift_class(db, asset, changes)
    fixed_asset_gst_uses.refuse_a_correction(db, asset, changes)
    tier_a, tier_b = _credit_of_an_opening_asset(asset, changes, tier_a, tier_b)

    # AN ASSET BROUGHT OVER WITH ITS OWN HISTORY HAS NO ACQUISITION JOURNAL TO
    # REVERSE AND REPOST (accounting-18, migration 456), which is the whole of what a
    # Tier B correction IS. Reaching the code below would post a fresh acquisition
    # for an asset the opening balances already carry — the cost counted twice — so
    # it is refused here, with the way round, rather than falling into the
    # "reverse a month at a time" sentence below, which tells a CA to undo
    # depreciation that was never posted here.
    if tier_b and asset.get("opening_position_date"):
        raise HTTPException(
            status_code=422,
            detail=(f"This asset was brought over as an opening balance, stated as at "
                    f"{day_text(asset['opening_position_date'])}. Its cost, category and "
                    f"purchase date are what the opening balances carry, and there is no "
                    f"acquisition journal to reverse and repost. To restate it, delete it — "
                    f"allowed while nothing has been depreciated since that date — and "
                    f"upload the register again with the right figures. Its name, "
                    f"location, notes, §32 block, put-to-use date and input credit, and its life, rate, "
                    f"method and salvage value under the usual rules, can still be corrected."))

    # The period the asset SITS in has to be open before anything moves, and
    # where the date itself moves, so does the period it moves INTO. Both, the
    # way edit_posted_journal checks both (migration 266). This is
    # period_lock_service and not period_validation_service on purpose: the
    # latter is firm-FY only and takes no client_id, so it would happily
    # correct an asset inside a period whose GSTR-3B has been filed.
    if tier_b or tier_c:
        period_lock_service.assert_open(db, firm_id, client_id, asset.get("purchase_date"), only_in_gstr3b=True)
        if changes.get("purchase_date"):
            period_lock_service.assert_open(db, firm_id, client_id, changes["purchase_date"], only_in_gstr3b=True)

    if asset.get("is_disposed") and (tier_b or tier_c):
        raise HTTPException(
            status_code=422,
            detail=("This asset has been disposed, so its cost and depreciation "
                    "basis are settled — the gain or loss was computed from them. "
                    "Its name, location and notes can still be corrected."))

    posted_month = _month_label(asset.get("depreciation_posted_through"))

    # TIER B on a depreciated asset. Every posted month was computed from the
    # cost being corrected, so correcting it silently would leave the ledger
    # carrying charges no basis in the register supports. Named rather than
    # refused blankly, in the shape post_depreciation uses for a skipped month.
    if tier_b and posted_month:
        raise HTTPException(
            status_code=422,
            detail=(f"Depreciation is posted through {posted_month} on the current "
                    f"cost. Reverse it a month at a time (most recent first) before "
                    f"correcting {', '.join(sorted(tier_b))} — each posted month was "
                    f"computed from the figure being changed."))

    # TIER C on a financial year that already carries postings. Schedule II
    # charges ONE annual figure, each month its share of it (see
    # _annual_depreciation_for_period), so a revised life or rate part-way
    # through a year would give the remaining months a different monthly charge
    # from the ones already posted — the fixed-annual-charge rule broken with
    # nothing on the screen saying so. AS 10 makes the revision prospective;
    # the clean boundary this engine has is the financial year.
    if tier_c and posted_month:
        next_month = _next_unposted_month(asset)
        if asset.get("depreciation_fy") == get_fy_for_date(f"{next_month}-01"):
            raise HTTPException(
                status_code=422,
                detail=(f"{asset.get('depreciation_fy')} already carries depreciation "
                        f"posted through {posted_month} on the current basis. A revised "
                        f"life, rate, method or salvage value applies prospectively "
                        f"(AS 10 paragraphs 53 and 63 with AS 5 paragraph 23), and this engine holds one annual "
                        f"charge per financial year — so change it from the start of the "
                        f"next year, or reverse {posted_month} back to the start of "
                        f"{asset.get('depreciation_fy')} first."))

    update: dict = {k: v for k, v in changes.items() if k in tier_a | tier_c}
    if "depreciation_method" in update and update["depreciation_method"] is not None:
        update["depreciation_method"] = getattr(
            update["depreciation_method"], "value", update["depreciation_method"])
    update.update(_as_a_change_of_estimate(asset, update, tier_c))

    journal_id = asset.get("journal_entry_id")
    claimed = False
    if tier_b:
        # The stored purchase_cost_paise is the CAPITALISED figure —
        # capitalised_cost_paise() already folded §17(5)-blocked tax into it and
        # the raw cost is stored nowhere. Re-capitalising the stored value would
        # add that tax a second time and over-depreciate for the asset's life,
        # so a change to the tax facts must arrive WITH the cost they apply to.
        tax_fields = {"igst_paise", "cgst_paise", "sgst_paise", "itc_eligible"}
        if (set(changes) & tax_fields) and "purchase_cost_paise" not in changes:
            raise HTTPException(
                status_code=422,
                detail=("Send purchase_cost_paise with any change to the tax on the "
                        "acquisition. The register holds the cost AFTER blocked tax "
                        "was capitalised into it (CGST Act §17(5)) and does not keep "
                        "the figure as typed, so the two have to be given together."))

        update.update(_repointed_for_category(db, firm_id, client_id, asset, changes))

        merged = dict(asset)
        merged.update({k: v for k, v in changes.items() if k in _TIER_B_FIELDS})
        merged.update(update)
        if "purchase_cost_paise" in changes:
            merged["purchase_cost_paise"] = capitalised_cost_paise(
                int(changes["purchase_cost_paise"]),
                int(merged.get("igst_paise") or 0), int(merged.get("cgst_paise") or 0),
                int(merged.get("sgst_paise") or 0), merged.get("itc_eligible"))

        revision = int(asset.get("corrections_count") or 0) + 1

        claimed = _claim_the_new_ledger_first(db, firm_id, asset, asset_id, update, changes, reason, current_user)

        # Reverse first, then post the correction, then move the row. If the
        # post fails the acquisition is reversed and the register still shows
        # the old cost — recoverable by sending the same correction again, which is what the
        # 502 below says, because the reversal is then already done.
        if journal_id:
            _reverse_tolerating_already_reversed(
                db, firm_id, journal_id, asset["purchase_date"],
                f"Correction of asset {asset.get('asset_code')}" + (f": {reason}" if reason else ""),
                current_user.get("id"))

        try:
            new_journal = _journal_svc.journal_for_asset_acquisition(
                merged, firm_id, client_id, reference_suffix=f"-R{revision}", created_by=current_user.get("id"))
        except Exception:
            raise
        if journal_id and new_journal is None:
            raise HTTPException(
                status_code=502,
                detail=("The acquisition journal was reversed but the corrected one "
                        "could not be posted. The asset's cost and journal link are unchanged — send the same "
                        "correction again to complete it."))

        update.update({k: v for k, v in changes.items() if k in _TIER_B_FIELDS})
        update["purchase_cost_paise"] = merged["purchase_cost_paise"]
        update["current_wdv_paise"] = (
            merged["purchase_cost_paise"] - int(asset.get("accumulated_depreciation_paise") or 0))
        update["corrections_count"] = revision
        if new_journal:
            update["journal_entry_id"] = new_journal

    # Written BEFORE the mutation and unswallowed by design (audit_capture's
    # triggers skip service-role writes — migration 111).
    log_event(
        firm_id, "fixed_asset", asset_id, "update",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={k: asset.get(k) for k in sorted(set(update) | {"asset_code"})},
        new_data=update,
        metadata={"reason": reason or None,
                  "tiers": sorted({t for t, present in
                                   (("A", tier_a), ("B", tier_b), ("C", tier_c)) if present})},
    )

    update["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_correction_and_say_if_refused(db, firm_id, asset, asset_id, update, current_user, after_claim=claimed)

    timeline_service.log(client_id, "accounting", "Asset Corrected",
        f"{asset.get('asset_code')}: {', '.join(sorted(changes))}"
        + (f" — {reason}" if reason else ""), "info", firm_id=firm_id, actor_id=current_user.get("auth_user_id"))

    return api_response(True, {
        "asset_id": asset_id,
        "corrected": sorted(changes),
        "journal_entry_id": update.get("journal_entry_id", journal_id),
        "acquisition_reposted": bool(tier_b),
    })


@router.delete("/{asset_id}")
def delete_asset(
    asset_id: str,
    current_user: dict = Depends(rbac("accounting", "write"))
):
    """Remove an asset that should never have been created.

    SOFT, and narrow: only where nothing has been posted against it beyond the
    acquisition. Anything with a depreciation month or a disposal behind it is
    a history, not a mistake, and is corrected by reversing those first.

    The row stays, and so does its asset_code, because FA-ACQ-{code} is the
    acquisition journal's reference and the kernel dedupes on (client_id,
    reference_no, entry_date) — hand the code to the next asset and its
    acquisition lands on this one's entry.
    """
    db = _db()
    if not db:
        return api_response(True, {"asset_id": asset_id, "deleted": True})

    asset = _live_asset(db, asset_id, current_user["firm_id"])
    # Row-addressed by asset_id with no client_id in the request, so the
    # mount-level guard never fires — the same IDOR family as post_depreciation
    # and dispose_asset, and likewise a WRITE. One message for both branches so
    # the response is not an oracle for which asset ids exist.
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")
    firm_id, client_id = current_user["firm_id"], asset["client_id"]
    fixed_asset_split_service.refuse_what_the_one_entry_carries(db, asset, asking="it is not deleted on its own")
    fixed_asset_components.refuse_deletion_with_live_components(db, firm_id, client_id, asset_id)

    posted_month = _month_label(asset.get("depreciation_posted_through"))
    # AN OPENING ASSET'S "POSTED THROUGH" IS ITS POSITION, NOT A CHARGE (accounting-18).
    # Its depreciation_posted_through starts at the date it was stated as at, so
    # the test below would refuse every one of them for ever — and a register
    # imported with the wrong figures could never be corrected, which is the one
    # remedy the correction path points at. It is deletable exactly while nothing
    # has been depreciated SINCE: the month posted-through is still the position's.
    untouched_opening = (bool(asset.get("opening_position_date"))
                         and posted_month == _month_label(asset["opening_position_date"]))
    if posted_month and not untouched_opening:
        raise HTTPException(
            status_code=422,
            detail=(f"Depreciation is posted through {posted_month} on this asset. "
                    f"Reverse it a month at a time (most recent first) before deleting "
                    f"— a deleted asset would leave those charges in the P&L with "
                    f"nothing in the register behind them."))
    if asset.get("is_disposed"):
        raise HTTPException(
            status_code=422,
            detail="This asset has been disposed of. If the sale was recorded by mistake, take it back on the Disposal tab "
                   "first, then delete the asset.")
    if asset.get("depreciation_reversal_month"):
        # POST-A-349. A reversal that claimed the register and did not finish may have left its month's journal live, and the first
        # month's leaves no posted-through mark for the test above to see; a deleted asset can never be finished (the routes read live
        # assets only), so the charge would stay in the P&L with nothing in the register behind it.
        month = asset["depreciation_reversal_month"]
        raise HTTPException(status_code=422, detail=(
            f"A reversal of {month} of this asset's depreciation did not finish, so its journal may still be on the ledger. Finish "
            f"reversing {month} (Depreciation tab), then delete the asset."))
    # POST-A-345. An asset whose amortisation a reclassification moved into its own ledger has a live entry behind it, and a deleted
    # asset can no longer be undone (the undo works on live assets), which would strand that credit in the new ledger with nothing
    # pointed at it. Undo the reclassification first.
    from services.amortisation_reclass_service import unfinished_move_reason
    half_moved = unfinished_move_reason(db, firm_id, client_id, asset)
    if half_moved:
        raise HTTPException(status_code=422, detail=half_moved)
    if accumulated_account_pointer(asset) and live_reclass_entries(db, firm_id, client_id, asset_id):
        raise HTTPException(
            status_code=422,
            detail=("This asset's accumulated amortisation was moved into its own ledger by a reclassification. Undo that first "
                    "(Depreciation tab, \"Moved by a reclassification\"), then delete the asset: deleted now, the credit would stay in "
                    "the Accumulated Amortisation ledger with no asset behind it."))

    # Removing an untouched opening asset moves nothing in the ledger — no
    # acquisition was posted for it — so there is no period for it to move in, and
    # a purchase date years inside a closed year must not make a wrong import
    # permanent. Every other asset keeps the check: its deletion reverses a journal.
    if not untouched_opening:
        period_lock_service.assert_open(db, firm_id, client_id, asset.get("purchase_date"), only_in_gstr3b=True)

    if asset.get("journal_entry_id"):
        _reverse_tolerating_already_reversed(
            db, firm_id, asset["journal_entry_id"], asset["purchase_date"],
            f"Asset {asset.get('asset_code')} deleted — acquisition reversed",
            current_user.get("id"))

    # The WHOLE row, in the same request and unswallowed — migration 276's rule
    # for a journal deletion, and for the same reason: the log is what is
    # immutable, not the row.
    log_event(
        firm_id, "fixed_asset", asset_id, "delete",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data=dict(asset),
    )

    db.table("fixed_assets").update({
        "deleted_at": datetime.now(timezone.utc).isoformat(),
        "deleted_by": current_user.get("id"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", asset_id).eq("firm_id", firm_id).execute()

    timeline_service.log(client_id, "accounting", "Asset Deleted",
        f"{asset.get('asset_code')}: {asset.get('asset_name')} — "
        + ("removed from the register; it was an opening asset, so nothing was posted "
           "for it and nothing is reversed" if untouched_opening
           else "acquisition reversed"),
        "warning", firm_id=firm_id, actor_id=current_user.get("auth_user_id"))

    return api_response(True, {"asset_id": asset_id, "deleted": True,
                               "acquisition_reversed": bool(asset.get("journal_entry_id"))})


#: How long a depreciation reversal's claim holds the asset against a post (POST-A-349). A reversal clears its marker the moment its
#: journal is reversed or its claim is put back, so this only matters when the process died between the claim and either; it is longer
#: than any reversal takes and short enough that a month is not blocked for long. A lease, as the payroll payment claim is one, though
#: this one is judged in Python from the stamp read and not by a filter in the database.
_REVERSAL_MARKER_LEASE = timedelta(minutes=15)


def _marker_claimed_at(asset: dict) -> Optional[datetime]:
    """The instant the reversal marker was written, or None when there is no marker or its stamp cannot be read."""
    if not asset.get("depreciation_reversal_month"):
        return None
    try:
        claimed = datetime.fromisoformat(str(asset.get("depreciation_reversal_claimed_at")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        # The marker's stamp cannot be read: None (docstring), and the reader says the start time could not be read and lets the reversal be finished.
        return None
    return claimed if claimed.tzinfo else claimed.replace(tzinfo=timezone.utc)


def _reversal_in_flight(asset: dict) -> Optional[str]:
    """The month a reversal has claimed on this asset and is still within its lease, or None.

    None also for a marker older than the lease: that reversal died, and a post adopts the asset as it always has (the register is
    behind and the journal live, which is a half-done post's state too), while Finish reversing completes it. A marker whose stamp
    cannot be read is treated as live, the direction that refuses a post rather than writing over a reversal (Finish reversing still
    completes it: the person asked for exactly that)."""
    month = asset.get("depreciation_reversal_month")
    if not month:
        return None
    claimed = _marker_claimed_at(asset)
    return month if claimed is None or datetime.now(timezone.utc) - claimed < _REVERSAL_MARKER_LEASE else None


def _ist_clock(instant: datetime) -> str:
    return instant.astimezone(IST).strftime("%H:%M IST on %d %b %Y")


def unfinished_reversal(asset: dict) -> Optional[dict]:
    """What the screen is told about a reversal that has claimed this asset and not finished (POST-A-349), or None.

    `can_finish_now` is False only while a readable stamp is within the lease (the reversal may still be running). `sentence` is the
    server's own words, so the screen shows them and computes nothing."""
    month = asset.get("depreciation_reversal_month")
    if not month:
        return None
    claimed = _marker_claimed_at(asset)
    if claimed is None:
        return {"month": month, "started_at": None, "free_at": None, "can_finish_now": True,
                "sentence": (f"A reversal of {month} did not finish (its start time could not be read). Finish reversing {month} to "
                             "take its journal off the ledger.")}
    free_at = claimed + _REVERSAL_MARKER_LEASE
    if datetime.now(timezone.utc) < free_at:
        return {"month": month, "started_at": claimed.isoformat(), "free_at": free_at.isoformat(), "can_finish_now": False,
                "sentence": (f"A reversal of {month} started at {_ist_clock(claimed)} and has not finished. If it is still running it "
                             f"ends in moments; if it stopped, Finish reversing {month} is offered from {_ist_clock(free_at)}.")}
    return {"month": month, "started_at": claimed.isoformat(), "free_at": free_at.isoformat(), "can_finish_now": True,
            "sentence": (f"A reversal of {month} started at {_ist_clock(claimed)} and did not finish: the register no longer counts "
                         f"{month} and its journal may still be on the ledger. Finish reversing {month} to take it off, or post "
                         f"{month} again to keep it.")}


def _refuse_while_a_reversal_is_in_flight(asset: dict) -> None:
    """POST-A-349. A reversal writes the register back first and reverses the journal second; a post that read the row in between
    would find the journal still live, be handed it by the kernel's duplicate check, write the register up and then be reversed under
    it. The reversal's marker says it is in flight, and a post of any month of the asset waits for it."""
    if _reversal_in_flight(asset):
        raise HTTPException(status_code=409, detail="Nothing was posted. " + unfinished_reversal(asset)["sentence"])


def _refuse_if_a_sibling_kept_the_month(db, asset: dict, period: str, firm_id: str) -> None:
    """Before a post that lost its compare-and-set reverses the journal it was handed, ask whether the register now holds the month.

    Two posts of one month are handed ONE journal by the kernel's duplicate check. When the first has written the register (and, past a
    dead reversal's lease, taken the marker off), the second's compare-and-set misses on the marker it read; reversing then would take
    off the journal the register now counts (POST-A-349, found by the independent read). So a miss reverses only when the register is
    still behind this month: a reversal claimed it, or a reclassification moved its ledger before anybody wrote the month. A row that
    cannot be read is treated as behind, which is what the lost-race path did before it asked."""
    try:
        now = _live_asset(db, asset["id"], firm_id)
    except Exception:                                                          # noqa: BLE001 — the old behaviour: reverse
        return
    held = _month_label((now or {}).get("depreciation_posted_through"))
    if held and held >= period:
        raise HTTPException(status_code=409, detail=(
            f"{period} was posted on this asset by another request at the same moment. Its journal is the one the register counts, so "
            "nothing more was posted and nothing was taken off."))


def _adopting_a_dead_marker(changed: dict, asset: dict) -> dict:
    """A marker past its lease is a reversal that died with the register behind and the journal live, which is a half-done post's
    state too: the post adopts the asset as it always has, and takes the dead marker off in the same write (POST-A-349)."""
    if asset.get("depreciation_reversal_month"):
        return {**changed, "depreciation_reversal_month": None, "depreciation_reversal_claimed_at": None}
    return changed


def _with_marker_as_read(query, asset: dict):
    """Condition a register write on the reversal marker still being what this request read, so a reversal that claims the row in
    between makes the write a miss. A row read before migration 587 has no marker column and is written as before."""
    if "depreciation_reversal_month" not in asset:
        return query
    if not asset.get("depreciation_reversal_month"):
        return query.is_("depreciation_reversal_month", "null")
    return (query.eq("depreciation_reversal_month", asset.get("depreciation_reversal_month"))
            .eq("depreciation_reversal_claimed_at", asset.get("depreciation_reversal_claimed_at")))


def _with_version_as_read(query, asset: dict):
    """Condition a register write on the asset's register version still being the one this request read (POST-A-434, migration 635).
    The marker is back to NULL once a reversal has finished, so a post that read the row before a whole reversal ran found the row as
    it had read it; the version, which a trigger adds to on every change to the register, is what has moved. A row read before the
    migration has no version and is written as before."""
    if asset.get("register_version") is None:
        return query
    return query.eq("register_version", int(asset["register_version"]))


def _carry_the_version(asset: dict, written) -> None:
    """The caller's copy of the asset moves with the row, so the version a trigger set on the write is read back from the write's own
    answer; a month-by-month loop then writes its next month against the version this one left."""
    row = (written or [None])[0] if isinstance(written, list) else None
    if row and row.get("register_version") is not None:
        asset["register_version"] = row["register_version"]
    elif asset.get("register_version") is not None:
        asset.pop("register_version", None)        # unknown: the next write is not conditioned rather than wrongly refused


def _reverse_month_claiming_the_register(db, asset: dict, update: dict, new_accum: int, entry: dict, entry_date: str, period: str,
                                         actor_id) -> None:
    """Write the register's new figures by compare-and-set on the figure and the pointer the request read, THEN reverse the month's
    journal, and put the register back if the reversal fails (POST-A-345).

    Writing the register unconditionally AFTER the reversal let a reclassification that landed in between move the whole figure, this
    month included, into the new ledger and leave the register lower than it by the month: the new ledger above the register and the
    shared ledger in debit, with no 409. A miss here is a 409 before anything was posted."""
    firm_id, asset_id = asset["firm_id"], asset["id"]
    # POST-A-349: the claim carries a marker (the month and this instant), so a post of the asset that reads the row before the journal
    # is reversed refuses instead of adopting the journal this request is about to reverse; and it is a compare-and-set on the marker
    # the request read, like the figure and the pointer.
    marking = "depreciation_reversal_month" in asset
    stamp = datetime.now(timezone.utc).isoformat()
    claim_update = {**update, "depreciation_reversal_month": period, "depreciation_reversal_claimed_at": stamp} if marking else update
    claim = (db.table("fixed_assets").update(claim_update).eq("id", asset_id).eq("firm_id", firm_id)
             .eq("accumulated_depreciation_paise", int(asset.get("accumulated_depreciation_paise") or 0)))
    if "accumulated_account_id" in asset:
        _p = accumulated_account_pointer(asset)
        claim = claim.eq("accumulated_account_id", _p) if _p else claim.is_("accumulated_account_id", "null")
    claim = _with_marker_as_read(claim, asset)
    if not (claim.execute().data or []):
        raise HTTPException(status_code=409, detail=(
            f"This asset changed while {period} was being reversed (a month was posted or reversed, or its depreciation was moved to "
            "another ledger). Nothing was reversed; look at the asset again."))
    try:
        _reverse_tolerating_already_reversed(
            db, firm_id, entry["id"], entry.get("entry_date") or entry_date,
            f"Reversal of depreciation on {asset.get('asset_code')} for {period}", actor_id)
    except Exception:
        try:
            # The seven columns a month's depreciation or reversal can move, named so that the column check reads them, and the
            # reversal marker this claim wrote (POST-A-349). The row was read whole (`select("*")`), so a column this request did not
            # change is put back as itself.
            if marking:
                # The marker this claim wrote goes too, and only this claim's own: a later Finish reversing that re-stamped the marker
                # has reversed the journal and cleared it, and putting the register back over that would count a month the ledger no
                # longer has (the independent read). Both payloads are literal so the column check reads every name.
                put_back = (db.table("fixed_assets").update({
                    "accumulated_depreciation_paise": asset.get("accumulated_depreciation_paise"),
                    "current_wdv_paise": asset.get("current_wdv_paise"),
                    "depreciation_posted_through": asset.get("depreciation_posted_through"),
                    "depreciation_fy": asset.get("depreciation_fy"),
                    "depreciation_fy_start_accum_paise": asset.get("depreciation_fy_start_accum_paise"),
                    "estimate_from": asset.get("estimate_from"),
                    "estimate_accumulated_paise": asset.get("estimate_accumulated_paise"),
                    "depreciation_reversal_month": None,
                    "depreciation_reversal_claimed_at": None,
                }).eq("depreciation_reversal_claimed_at", stamp))
            else:
                put_back = db.table("fixed_assets").update({
                    "accumulated_depreciation_paise": asset.get("accumulated_depreciation_paise"),
                    "current_wdv_paise": asset.get("current_wdv_paise"),
                    "depreciation_posted_through": asset.get("depreciation_posted_through"),
                    "depreciation_fy": asset.get("depreciation_fy"),
                    "depreciation_fy_start_accum_paise": asset.get("depreciation_fy_start_accum_paise"),
                })
            put_back = put_back.eq("id", asset_id).eq("firm_id", firm_id).eq("accumulated_depreciation_paise", new_accum)
            put_back.execute()
        except Exception as restore_exc:                                   # noqa: BLE001 — reported; the original failure is re-raised
            from core.observability import capture_posting_failure
            capture_posting_failure(restore_exc, operation="fixed_assets.reverse_depreciation.restore", firm_id=firm_id,
                                    client_id=asset.get("client_id"), asset_id=asset_id)
        raise
    if marking:
        _clear_the_marker(db, asset, stamp)


def _clear_the_marker(db, asset: dict, stamp) -> None:
    """Take this reversal's marker off the asset once its journal is reversed (POST-A-349), by compare-and-set on the claim's own stamp,
    so a later claim is never cleared by an earlier request. A failure is reported and does not undo the reversal: the marker then
    lapses with its lease, and a repeated reversal of the month clears it."""
    try:
        (db.table("fixed_assets").update({"depreciation_reversal_month": None, "depreciation_reversal_claimed_at": None})
         .eq("id", asset["id"]).eq("firm_id", asset["firm_id"]).eq("depreciation_reversal_claimed_at", stamp).execute())
    except Exception as exc:                                                   # noqa: BLE001 — reported; the reversal stands
        from core.observability import capture_posting_failure
        capture_posting_failure(exc, operation="fixed_assets.reverse_depreciation.clear_marker", firm_id=asset["firm_id"],
                                client_id=asset.get("client_id"), asset_id=asset["id"])


def _complete_a_dead_reversal(db, asset: dict, period: str, current_user: dict):
    """Finish a reversal of `period` that claimed the register and died before its journal was reversed or its marker taken off
    (POST-A-349). The register already stands where the reversal left it; what remains is the month's journal, if it is still live,
    and the marker. Reversing a journal that is already reversed is tolerated, so a reversal that died after the journal and before
    the marker is completed by clearing the marker alone. A marker within its lease is another reversal still running, and a dead one
    for another month must be completed first: reversing on top of it would leave a live journal behind the register."""
    marker = asset.get("depreciation_reversal_month")
    state = unfinished_reversal(asset)
    if not state["can_finish_now"]:
        raise HTTPException(status_code=409, detail="Nothing was reversed. " + state["sentence"])
    if marker != period:
        raise HTTPException(status_code=409, detail=(
            f"A reversal of {marker} on this asset did not finish. Finish reversing {marker} first (Depreciation tab), then reverse "
            f"{period}."))
    firm_id, client_id = asset["firm_id"], asset["client_id"]
    entry_date = _period_end_date(period)
    period_lock_service.assert_open(db, firm_id, client_id, entry_date)
    # Claim the dead marker before acting on it, by compare-and-set on the stamp read: a post that adopted the asset in between has
    # taken the marker off and moved the register, and reversing the month's journal under it would leave the register above the
    # ledger. A fresh stamp also holds every post off for the lease while this completes.
    stamp = datetime.now(timezone.utc).isoformat()
    renewed = (db.table("fixed_assets").update({"depreciation_reversal_claimed_at": stamp})
               .eq("id", asset["id"]).eq("firm_id", firm_id).eq("depreciation_reversal_month", marker)
               .eq("depreciation_reversal_claimed_at", asset.get("depreciation_reversal_claimed_at")).execute().data or [])
    if not renewed:
        raise HTTPException(status_code=409, detail=(
            f"This asset changed while the reversal of {marker} was being finished (a month was posted over it, or another request "
            "finished it first). Nothing was reversed; reload the asset."))
    reference = f"FA-DEPN-{asset.get('asset_code') or asset['id'][:8]}-{period}"
    entry = ((db.table("journal_entries").select("id, entry_date")
              .eq("firm_id", firm_id).eq("client_id", client_id)
              .eq("reference_no", reference).eq("is_reversed", False)
              .limit(1).execute().data) or [None])[0]
    if entry:
        _reverse_tolerating_already_reversed(
            db, firm_id, entry["id"], entry.get("entry_date") or entry_date,
            f"Reversal of depreciation on {asset.get('asset_code')} for {period} (completing a reversal that did not finish)",
            current_user.get("id"))
    _clear_the_marker(db, asset, stamp)
    log_event(
        firm_id, "fixed_asset", asset["id"], "update",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={"period": period, "reference_no": reference, "depreciation_reversal_month": period},
        new_data={"depreciation_reversal_month": None},
        metadata={"action": "depreciation_reversal_completed", "journal_reversed_now": bool(entry)},
    )
    return api_response(True, {
        "asset_id": asset["id"],
        "period": period,
        "completed": True,
        "journal_reversed_now": bool(entry),
        "accumulated_depreciation_paise": asset.get("accumulated_depreciation_paise"),
        "depreciation_posted_through": asset.get("depreciation_posted_through"),
    })


def _was_passed(asset: dict, period: str) -> bool:
    """Whether `period` is a month the register passed with no journal because its share of a positive year's figure is nil
    (POST-A-437). Asked only inside the financial year whose figure the row carries (`depreciation_fy` with its opening), because
    that is the only year whose figure the row still holds; the year's figure is then the one the month was passed on."""
    if get_fy_for_date(f"{period}-01") != asset.get("depreciation_fy") or asset.get("depreciation_fy_start_accum_paise") is None:
        return False
    try:
        monthly, annual, _fy, _open = _month_charge(asset, period)
    except ValueError:
        # The month's charge cannot be worked out for this row: it is not shown as a month passed with no journal.
        return False
    if annual <= 0 or monthly > 0:
        return False
    # Nil because nothing was left, not because its share is nil: only an asset that can reach its residual inside a year is passed for that, one
    # charged extra shifts or brought over inside the year. For any other, a missing entry of the last month is one reversed outside the register.
    return (_share_of_the_month(asset, annual, period) <= 0
            or bool(asset.get("extra_shift_class") or asset.get("opening_position_date")))


#: How many of an asset's earlier depreciation references `_an_earlier_month_was_posted` reads, newest first. Only the asset's own
#: references match exactly; the bound is there so a read for one month never grows with the asset's life.
_EARLIER_JOURNAL_PROBE = 24
_MONTH_SUFFIX = re.compile(r"\d{4}-\d{2}")


def _an_earlier_month_was_posted(db, asset: dict, before: str) -> bool:
    """Whether this asset has a live depreciation journal for a month from its purchase month up to (not including) `before`.

    The register is one unbroken run of months from its first posting (after that, a month may not be skipped, and a reversal takes
    off the last month only), and every live journal of the asset is inside that run. So a journal before a passed month proves the
    run began before it, and the month was reached rather than foreclosed by a first posting that started after it."""
    code = asset.get("asset_code") or asset["id"][:8]
    prefix = f"FA-DEPN-{code}-"
    rows = (db.table("journal_entries").select("reference_no")
            .eq("firm_id", asset["firm_id"]).eq("client_id", asset["client_id"]).eq("is_reversed", False)
            .gte("reference_no", prefix + str(asset.get("purchase_date") or "")[:7]).lt("reference_no", prefix + before)
            .order("reference_no", desc=True).limit(_EARLIER_JOURNAL_PROBE).execute().data) or []
    # An exact match on this asset's own reference shape: another asset whose code begins with this one's sorts inside the range.
    return any(str(r.get("reference_no") or "").startswith(prefix)
               and _MONTH_SUFFIX.fullmatch(str(r["reference_no"])[len(prefix):]) for r in rows)


def _posted_through_before(db, asset: dict, period: str) -> Optional[str]:
    """Where the register stood before `period` was posted: the month before it if that month was posted (a live journal) or passed
    (POST-A-437, a nil share, no journal) inside the run of postings, else the opening position the asset was brought over at, else
    nothing.

    The previous month is only the mark if it was actually reached: the first posting may legitimately start at any month, so a
    purchase in April first charged in August goes back to nothing, not to July. A passed month has no journal, so the journal lookup
    alone sent a reversal of the month after it back to nothing, and the next posting then foreclosed every month before it. But a
    nil share alone does not say the month was passed: in a year whose figure is under twelve paise, a month a first posting
    foreclosed has a nil share too, and a mark left on it refuses every month before it that still carries a charge. So a passed
    month counts only where the run reaches behind it: an earlier live journal of the asset, or the opening position it was brought
    over at. A run of passed months with neither behind it goes back to nothing, which costs nothing: those months are nil, and
    passing them again posts nothing."""
    firm_id, client_id = asset["firm_id"], asset["client_id"]
    previous = _previous_month(period)
    if asset.get("split_through") and previous <= str(asset["split_through"])[:7]:
        # The months up to a split were charged on the asset as one, under its own code, so a part has no entry of them (POST-B-214).
        return str(asset["split_through"])[:10]
    prev_ref = f"FA-DEPN-{asset.get('asset_code') or asset['id'][:8]}-{previous}"
    prev_entry = ((db.table("journal_entries").select("id")
                   .eq("firm_id", firm_id).eq("client_id", client_id)
                   .eq("reference_no", prev_ref).eq("is_reversed", False)
                   .limit(1).execute().data) or [None])[0]
    if prev_entry:
        return _period_end_date(previous)
    if previous >= str(asset.get("purchase_date") or "")[:7] and _was_passed(asset, previous):
        opening_month = _month_label(asset.get("opening_position_date"))
        if (opening_month and opening_month < previous) or _an_earlier_month_was_posted(db, asset, previous):
            return _period_end_date(previous)
    # THE FIRST MONTH AFTER AN OPENING POSITION ROLLS BACK TO THAT POSITION, NOT TO
    # "NEVER DEPRECIATED" (accounting-18). The month before it has no journal — the
    # position was STATED, not posted — so the lookup above finds nothing and would
    # clear the mark. A cleared mark sends the next run to the PURCHASE month and
    # charges the asset's whole history again on top of the accumulated depreciation
    # it was brought over with.
    opening_position = asset.get("opening_position_date")
    if opening_position and previous <= _month_label(opening_position):
        return str(opening_position)[:10]
    return None


def _the_year_it_rolls_back_into(db, asset: dict, posted_through: Optional[str], accumulated: int) -> dict:
    """The financial year (`depreciation_fy`) and its opening accumulated depreciation the register stands on after a reversal, as the update of
    the row; empty where the year does not change.

    A year's charge is one figure off its opening. Both columns used to be cleared whenever the reversal left the year it was made in, so taking
    back April and then March and posting March again charged March off what had accumulated by February, and the year's note showed one month as
    its charge. The opening of the year rolled back into is what has accumulated less what was charged in it: this register's own entries for that
    year, or, where the position the asset was brought over at falls inside it, the figure stated with the position (migration 865), because the
    old books' months of it have no entry here. None of the year charged here and no such figure: both clear, and the next posting re-bases."""
    if posted_through is None:
        return {"depreciation_fy": None, "depreciation_fy_start_accum_paise": None}
    fy = get_fy_for_date(posted_through)
    if fy == asset.get("depreciation_fy"):
        return {}
    if asset.get("split_through") and get_fy_for_date(str(asset["split_through"])[:10]) == fy:
        # The year it was split in: its entries before the split were for the asset as one, so its opening is the share kept at the split (POST-B-214).
        opened = asset.get("split_year_opening_paise")
        return {"depreciation_fy": None if opened is None else fy, "depreciation_fy_start_accum_paise": opened}
    position = str(asset.get("opening_position_date") or "")[:10]
    if position and get_fy_for_date(position) == fy:
        stated = asset.get("opening_year_accumulated_paise")
        return {"depreciation_fy": None if stated is None else fy, "depreciation_fy_start_accum_paise": stated}
    charged = _charged_in(db, asset, f"{fy[:4]}-04", _month_label(posted_through))
    return {"depreciation_fy": fy if charged else None, "depreciation_fy_start_accum_paise": accumulated - charged if charged else None}


def _charged_in(db, asset: dict, first_month: str, last_month: str) -> int:
    """What this asset's live depreciation entries charged from one month to another."""
    prefix = f"FA-DEPN-{asset.get('asset_code') or asset['id'][:8]}-"
    entries = (db.table("journal_entries").select("id, reference_no")
               .eq("firm_id", asset["firm_id"]).eq("client_id", asset["client_id"]).eq("is_reversed", False)
               .in_("reference_no", [prefix + m for m in _months_in_range(first_month, last_month)]).execute().data) or []
    if not entries:
        return 0
    lines = (db.table("journal_lines").select("journal_entry_id, debit_paise")
             .in_("journal_entry_id", [e["id"] for e in entries]).execute().data) or []
    return sum(int(line.get("debit_paise") or 0) for line in lines)


def _reverse_a_passed_month(db, asset: dict, period: str, current_user: dict):
    """Take a passed month off the register (POST-A-437): there is no journal, so posted-through goes back to where it stood before
    the month, by compare-and-set on what the request read, and the figure does not move."""
    firm_id = asset["firm_id"]
    new_posted_through = _posted_through_before(db, asset, period)
    update = {"depreciation_posted_through": new_posted_through, "updated_at": datetime.now(timezone.utc).isoformat()}
    update.update(_the_year_it_rolls_back_into(db, asset, new_posted_through, int(asset.get("accumulated_depreciation_paise") or 0)))
    update.update(_estimate_after_taking_back(asset, period, new_posted_through, int(asset.get("accumulated_depreciation_paise") or 0)))
    q = (db.table("fixed_assets").update(update).eq("id", asset["id"]).eq("firm_id", firm_id)
         .eq("accumulated_depreciation_paise", int(asset.get("accumulated_depreciation_paise") or 0))
         .eq("depreciation_posted_through", str(asset.get("depreciation_posted_through"))[:10]))
    if not (_with_marker_as_read(q, asset).execute().data or []):
        raise HTTPException(status_code=409, detail=(
            f"This asset changed while {period} was being reversed (a month was posted or reversed in between). Nothing was "
            "reversed; look at the asset again."))
    asset.update(update)
    log_event(
        firm_id, "fixed_asset", asset["id"], "update",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={"period": period, "depreciation_posted_through": _period_end_date(period)}, new_data=update,
        metadata={"action": "depreciation_pass_reversed", "charge_paise": 0},
    )
    return api_response(True, {
        "asset_id": asset["id"], "period": period, "reversed_paise": 0, "passed": True,
        "accumulated_depreciation_paise": int(asset.get("accumulated_depreciation_paise") or 0),
        "depreciation_posted_through": new_posted_through,
    })


@router.post("/{asset_id}/depreciation/{period}/reverse")
def reverse_depreciation(
    asset_id: str,
    period: str,
    current_user: dict = Depends(rbac("accounting", "write"))
):
    """Undo the LAST posted month of depreciation.

    Last only, so the register can only unwind in the order it was built and
    can never be left with a hole: post_depreciation refuses any month at or
    below depreciation_posted_through, and that column otherwise only moves
    forward, so a hole in the middle would be permanently uncharged.

    The reversal is dated the SAME day as what it reverses. Reversing April in
    November would credit November's P&L and leave April overstated — right
    when April is closed, wrong when it is open, and this endpoint refuses
    unless it is open.
    """
    if not _PERIOD_RE.match(period or ""):
        raise HTTPException(status_code=422, detail="period must be in YYYY-MM format.")

    db = _db()
    if not db:
        return api_response(True, {"asset_id": asset_id, "period": period, "reversed": True})

    asset = _live_asset(db, asset_id, current_user["firm_id"])
    # Row-addressed by asset_id with no client_id in the request, so the
    # mount-level guard never fires — the same IDOR family as post_depreciation
    # and dispose_asset, and likewise a WRITE. One message for both branches so
    # the response is not an oracle for which asset ids exist.
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail="Asset not found")
    firm_id, client_id = current_user["firm_id"], asset["client_id"]

    # POST-A-349. A marker on the asset is a reversal that claimed it. Within its lease another is running: refuse. Past it, that
    # reversal died after writing the register back: a repeated reversal of the SAME month completes it (reverses the journal if it is
    # still live and takes the marker off); any other month is refused until it does, because reversing on top of a half-done one would
    # leave a live journal behind the register.
    if asset.get("depreciation_reversal_month"):
        return _complete_a_dead_reversal(db, asset, period, current_user)

    posted_month = _month_label(asset.get("depreciation_posted_through"))
    if not posted_month:
        raise HTTPException(status_code=422, detail="No depreciation has been posted on this asset.")
    if period != posted_month:
        raise HTTPException(
            status_code=422,
            detail=(f"{posted_month} is the last month posted — reverse that first. "
                    f"Months come off in the order they went on, because a month "
                    f"below the posted-through mark can never be posted again."))
    if asset.get("is_disposed"):
        raise HTTPException(
            status_code=422,
            detail="This asset has been disposed and the gain or loss was computed "
                   "from its written-down value, so its depreciation is settled.")
    fixed_asset_split_service.refuse_before_the_split(asset, period, asking="it is not taken back on one of them")

    entry_date = _period_end_date(period)
    period_lock_service.assert_open(db, firm_id, client_id, entry_date)

    reference = f"FA-DEPN-{asset.get('asset_code') or asset['id'][:8]}-{period}"
    entry = ((db.table("journal_entries").select("id, entry_date")
              .eq("firm_id", firm_id).eq("client_id", client_id)
              .eq("reference_no", reference).eq("is_reversed", False)
              .limit(1).execute().data) or [None])[0]
    if not entry:
        if _was_passed(asset, period):
            return _reverse_a_passed_month(db, asset, period, current_user)
        raise HTTPException(
            status_code=404,
            detail=(f"No live depreciation journal found for {period} ({reference}). "
                    f"It may already have been reversed."))

    lines = (db.table("journal_lines").select("account_id, debit_paise, credit_paise")
             .eq("journal_entry_id", entry["id"]).execute().data) or []
    charge = max([int(l.get("debit_paise") or 0) for l in lines] or [0])
    if charge <= 0:
        raise HTTPException(status_code=422,
                            detail=f"The {period} depreciation journal carries no charge to reverse.")

    # POST-A-345. A reversal mirrors the original's lines, so a month credited to the SHARED ledger before the asset was moved to its
    # own would, reversed now, debit the shared ledger a second time and leave the new one with a credit the register no longer has.
    # Refuse in words; the way back is to undo the reclassification first.
    credited = {str(l["account_id"]) for l in lines if int(l.get("credit_paise") or 0) > 0}
    try:
        ledger_now = _journal_svc._accumulated_account_id(db, asset, firm_id, client_id)
    except AccumulatedLedgerUnavailable as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if credited and str(ledger_now) not in credited:
        raise HTTPException(status_code=409, detail=(
            f"The {period} depreciation was credited to a different ledger from the one this asset's accumulated depreciation is kept "
            "in now (it was posted before the asset was reclassified). Reversing it would debit the wrong ledger. Undo the "
            "reclassification first, then reverse the month."))

    # Roll the register back to where it stood before that month. The previous
    # month is only the new mark if it was actually POSTED — the first posting
    # may legitimately start at any month, so a purchase in April first charged
    # in August must go back to nothing, not to July.
    new_posted_through = _posted_through_before(db, asset, period)
    # THE FIRST MONTH AFTER AN OPENING POSITION ROLLS BACK TO THAT POSITION, NOT TO
    # "NEVER DEPRECIATED" (accounting-18). The month before it has no journal — the
    # position was STATED, not posted — so the lookup above finds nothing and would
    # clear the mark. A cleared mark sends the next run to the PURCHASE month and
    # charges the asset's whole history again on top of the accumulated depreciation
    # it was brought over with.

    new_accum = max(0, int(asset.get("accumulated_depreciation_paise") or 0) - charge)
    update = {
        "accumulated_depreciation_paise": new_accum,
        "current_wdv_paise": int(asset["purchase_cost_paise"]) - new_accum,
        "depreciation_posted_through": new_posted_through,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    # The FY's fixed annual charge is worked out from an opening kept on the row,
    # and that opening is the year the register now stands in.
    update.update(_the_year_it_rolls_back_into(db, asset, new_posted_through, new_accum))
    update.update(_estimate_after_taking_back(asset, period, new_posted_through, new_accum))

    # The edit log is written AFTER the claim and the reversal, because the claim can refuse (a reclassification or another month landed
    # first): a row saying the register was reduced and the month reversed must not exist for a request that was answered 409.
    old_register = {"period": period, "reference_no": reference,
                    "accumulated_depreciation_paise": asset.get("accumulated_depreciation_paise"),
                    "depreciation_posted_through": asset.get("depreciation_posted_through"),
                    "depreciation_fy": asset.get("depreciation_fy")}
    _reverse_month_claiming_the_register(db, asset, update, new_accum, entry, entry_date, period, current_user.get("id"))
    log_event(
        firm_id, "fixed_asset", asset_id, "update",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data=old_register, new_data=update,
        metadata={"action": "depreciation_reversed", "charge_paise": charge},
    )

    timeline_service.log(client_id, "accounting", "Depreciation Reversed",
        f"{asset.get('asset_code')}: {rupee_whole_text(charge)} for {period} reversed", "warning",
        firm_id=firm_id, actor_id=current_user.get("auth_user_id"))

    return api_response(True, {
        "asset_id": asset_id,
        "period": period,
        "reversed_paise": charge,
        "accumulated_depreciation_paise": new_accum,
        "depreciation_posted_through": new_posted_through,
    })


@router.get("/depreciation-schedule")
def depreciation_schedule(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read"))
):
    """Return projected depreciation schedule for all active assets."""
    # task #241 closed the cross-FIRM half of this IDOR (below); this closes
    # the within-firm half — firm_id alone still let an unassigned member read
    # another staff member's client register.
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, [])

    # task #241 fix: this used to filter only by client_id, with no firm_id
    # check at all -- any authenticated user in ANY firm could read another
    # firm's fixed-asset register by supplying its client_id (IDOR). Every
    # other endpoint in this file already scopes by firm_id (list_assets,
    # create_asset, post_depreciation, dispose_asset) -- this was the one
    # gap.
    assets = fetch_all(                                             # FA-12
        lambda: (db.table("fixed_assets").select("*")
                 .eq("firm_id", current_user["firm_id"])
                 .eq("client_id", client_id)
                 .eq("is_disposed", False)
                 .is_("deleted_at", "null")),
        label="fixed_assets.depreciation_schedule")
    # Projected as of the CURRENT financial year — reuses each asset's own
    # cached depreciation_fy/depreciation_fy_start_accum_paise (task #232) so
    # the figure shown here matches what the next actual posting will charge,
    # instead of recomputing from the live (already-reduced) WDV every call.
    today_period = ist_today().strftime("%Y-%m")
    shifts = (fixed_asset_shift_days.of_client(db, current_user["firm_id"], client_id)
              if any(a.get("extra_shift_class") for a in assets) else {})
    schedule = []
    for a in assets:
        # An asset with no statutory basis for its charge reports itself as a
        # named gap instead of taking the whole schedule down with it — the
        # same shape payroll uses for an unmodelled state's professional tax.
        # A zero with a reason beside it is not the same number as a zero.
        statutory_gap = None
        # The current year's figure as the postings will reach it (POST-A-115): where months are still behind, they are posted in
        # order first and the year opens on what they leave, so the figure is read from the projection through this year and not
        # from the register as it stands, which would be a year's figure no posting can charge.
        this_year = get_fy_for_date(f"{today_period}-01")
        life = project_remaining_life(a, today_period, through_fy=this_year, shift_days=shifts.get(str(a["id"])))
        if life["ends"] == "no_basis":
            annual, statutory_gap = 0, life["end_note"]
        else:
            row_now = next((y for y in life["years"] if y["financial_year"] == this_year), None)
            if row_now is not None:
                annual = row_now["year_figure_paise"]
            elif life["ends"] is not None:
                annual = 0                                             # it stops charging before this year
            else:
                try:
                    annual, _fy, _fy_start = _annual_depreciation_for_period(a, today_period)
                except ValueError as e:
                    annual, statutory_gap = 0, str(e)
        wdv    = a["purchase_cost_paise"] - a.get("accumulated_depreciation_paise", 0)
        schedule.append({
            "asset_id":               a["id"],
            "asset_code":             a.get("asset_code"),
            "asset_name":             a["asset_name"],
            "asset_category":         a["asset_category"],
            "purchase_cost_paise":    a["purchase_cost_paise"],
            "accumulated_paise":      a.get("accumulated_depreciation_paise", 0),
            "current_wdv_paise":      wdv,
            "annual_depreciation_paise": annual,
            # The share TODAY's month takes of the year's figure (POST-A-436); the twelve shares add up to it and differ from one
            # another by a paisa at most. It is not the charge of the next month due where postings are behind, nor of a purchase
            # month (pro-rated by the days held), which the remaining-life projection shows month by month.
            "monthly_depreciation_paise": _share_of_the_month(a, annual, today_period) if annual > 0 else 0,
            "depreciation_method":    a["depreciation_method"],
            "salvage_value_paise":    a.get("salvage_value_paise", 0),
            # Both bases travel with the row so the screen can SHOW what it is
            # charging on without recomputing anything (CLAUDE.md: zero
            # business logic in the frontend).
            "wdv_rate_percent":       a.get("wdv_rate_percent"),
            "useful_life_years":      a.get("useful_life_years"),
            "depreciation_posted_through": _month_label(a.get("depreciation_posted_through")),
            "statutory_gap":          statutory_gap,
            # POST-A-349: a reversal that claimed this asset and has not finished, in the server's words, so the screen can offer
            # Finish reversing (None where there is none, or where the row was read before migration 587).
            "unfinished_reversal":    unfinished_reversal(a),
        })
    return api_response(True, schedule)


@router.get("/movement")
def fixed_asset_movement(
    client_id: str = Query(...),
    financial_year: Annotated[Optional[FYLabel], Query()] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The Schedule III movement for one financial year (FA-05, FA-15).

    WHAT WAS WRONG

        The Reports tab took a `financialYear` and did not use it. Its only
        fetch was `/api/fixed-assets/?include_disposed=true` — no year, and no
        route in this file accepted one — so "Assets by Category — FY 2025-26"
        was every asset the client has ever owned, and "No disposals this year"
        was printed over every disposal ever recorded. It then re-derived the
        gross block and accumulated depreciation IN THE BROWSER, which is
        business logic in the frontend as well as the wrong figures.

        Meanwhile `year_end_notes` computed the movement correctly, for the
        note, and rendered it nowhere (FA-05).

    WHY THIS DOES NOT COMPUTE IT ITSELF

        `domain/reporting/fixed_asset_movement.py` is the one implementation
        and both callers pass it rows. Building a second movement here — over
        the same register, for the same client, in the same year — is the
        mistake this codebase keeps recording; the note and this route would
        then differ by whichever of them was fixed last, on a disclosure whose
        whole purpose is to tie one year's closing to the next year's opening.

    WHAT IT REFUSES

        With no financial year it answers the register AS IT STANDS, closing
        figures only, and says so in `statutory_gaps` — the same sentence the
        note carries. The DEPRECIATION CHARGE comes off the ledger, and where
        it cannot be read the register's own figure is returned with the gap
        naming it rather than a zero.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    fy_end = fa_movement.fy_end_for_label(financial_year)
    if not db:
        empty = fa_movement.movement_from_rows([], fy_end)
        return api_response(True, {
            "client_id": client_id, "financial_year": empty.financial_year,
            "classes": [], "totals": empty.totals,
            "posted_depreciation_paise": None,
            "statutory_gaps": fa_movement.movement_gaps(empty, None),
        })

    firm_id = current_user["firm_id"]
    # EVERY asset, disposed included: an asset sold during the year is a
    # DEDUCTION, and filtering it out is what made last year's closing fail to
    # tie to this year's opening. Soft-deleted rows are excluded because
    # migration 351 makes those rows created by mistake, never in the register.
    rows = fetch_all(
        lambda: (db.table("fixed_assets").select("*")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("deleted_at", "null")),
        label="fixed_assets.movement")

    movement = fa_movement.movement_from_rows(rows, fy_end)

    posted = None
    if fy_end:
        fy_start, fy_last = fa_movement.fy_window(fy_end)
        posted = fa_movement.posted_depreciation_paise(db, firm_id, client_id,
                                                       fy_start, fy_last)

    return api_response(True, {
        "client_id": client_id,
        "financial_year": movement.financial_year,
        "classes": movement.classes,
        "totals": movement.totals,
        # What the LEDGER carries, beside what the register accounts for. Both,
        # never one silently chosen — see movement_gaps.
        "posted_depreciation_paise": posted,
        "assets_considered": len(rows),
        "statutory_gaps": fa_movement.movement_gaps(movement, posted),
    })


@router.get("/categories")
def asset_categories(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read"))
):
    """Companies Act 2013 Schedule II Part C, as the create form needs it.

    The form used to carry its own copy of this table, which is how the two
    drifted: the frontend's literal and the backend's were identical wrong
    numbers, and neither said where they came from. There is one table now
    (_SCHEDULE_II_PART_C) and this is how it reaches the browser.

    The Schedule itself is statutory and identical for every client — the
    client_id is here because this list is only ever asked for from inside a
    client's fixed-asset workspace, and every endpoint in this router consults
    the caller's client scope rather than firm_id alone.
    """
    assert_client_access(current_user, client_id)
    return api_response(True, [
        {
            "category":       category,
            "depreciable":    category not in _NOT_DEPRECIABLE,
            "residual_value_cap_percent": float(SCHEDULE_II_RESIDUAL_FRACTION * 100),
            "classes": [
                {
                    "label":             c["label"],
                    "useful_life_years": c["useful_life_years"],
                    # NUMERIC(5,2) on the way back in; float only at the wire.
                    "wdv_rate_percent":  None if c["wdv_rate_percent"] is None else float(c["wdv_rate_percent"]),
                }
                for c in classes
            ],
        }
        for category, classes in SCHEDULE_II_CATEGORIES.items()
    ])


@router.get("/income-tax-blocks")
def income_tax_blocks(client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The names an asset's Income-tax block may be recorded under (POST-B-220): the ten there are, with what Appendix I puts in each, and the
    names this client already uses. Nothing here places an asset in a block: that is the CA's decision (section 2(11))."""
    assert_client_access(current_user, client_id)
    in_each: dict[str, list[str]] = {}
    for item in appendix_i.APPENDIX_I_BLOCKS:
        in_each.setdefault(item["itr_schedule_row"], []).append(item["block"])
    return api_response(True, {
        "blocks": [{"key": b.key, "rate_percent": b.rate_percent, "includes": in_each.get(b.itr_schedule_row, [])} for b in block_names.blocks()],
        "in_use": income_tax_block_names.held(_db(), current_user["firm_id"], client_id)})


@router.get("/ledger-tie-out")
def ledger_tie_out(client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The register's cost and accumulated depreciation beside the ledger's (POST-B-227). It reports and posts nothing."""
    assert_client_access(current_user, client_id)
    db = _db()
    return api_response(True, register_tie_out_service.tie_out(db, current_user["firm_id"], client_id) if db else None)


_INTEGRITY_COLUMNS = fa_integrity.COLUMNS


def _register_rows(db, firm_id: str, client_id: str) -> list[dict]:
    """Every live asset in one client's register, paged."""
    return fetch_all(
        lambda: (db.table("fixed_assets").select(_INTEGRITY_COLUMNS)
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("deleted_at", "null")),
        label="fixed_assets.register_integrity")


def _live_bill_ids(db, firm_id: str, rows) -> set:
    """Which of the purchase bills these assets were capitalised from still exist.

    Resolved here rather than in the domain rule because only this side has a
    database. Batched at 200 because `in_` builds a URL and PostgREST has a
    length limit on one.
    """
    bill_ids = sorted({r["purchase_bill_id"] for r in rows if r.get("purchase_bill_id")})
    live: set = set()
    for i in range(0, len(bill_ids), 200):
        got = (db.table("purchase_bills").select("id")
               .eq("firm_id", firm_id).in_("id", bill_ids[i:i + 200])
               .execute().data) or []
        live.update(str(b["id"]) for b in got)
    return live


@router.get("/register-integrity")
def register_integrity(
    client_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Where the fixed-asset register disagrees with the ledger, or with
    Schedule II (FA-07, FA-02).

    THE NINE WAYS IT COMES APART, and each is silent today (two ask the ledger about the register, POST-A-110, and the last two ask the
    Accumulated Amortisation ledger, POST-A-345):

      * AN ASSET WITH NO ACQUISITION JOURNAL. The register says the client owns
        a machine and no entry ever put it on the balance sheet. It arises when
        journal posting failed after the row was inserted — the router updates
        `journal_entry_id` in a SECOND statement, so a failure between them
        leaves exactly this.
      * A BILL CAPITALISED TWICE. Migration 343's unique index stops it now, but
        rows created before it are unprotected, and the same bill's cost then
        sits in Fixed Assets twice while its payable is recorded once.
      * AN ASSET FROM A BILL WITH NO BILL. `acquisition_mode = 'from_bill'`
        means the entry only RECLASSIFIED cost out of purchases; if the bill has
        since been deleted, nothing supports the asset.
      * A DEPRECIATION BASIS SCHEDULE II DOES NOT PRESCRIBE (FA-02). Rows
        written before the rate was derived from Part C carry Income-tax Act
        block rates, which under-depreciate. See schedule_ii_departure for why
        this is reported rather than migrated away.
      * A WDV ASSET THAT NEVER STOPS (FA-13). A reducing balance approaches its
        floor and never reaches it, so a row with no useful life and no salvage
        has no terminal at all and is still being charged years after it is
        worn out. See _wdv_with_no_stopping_point.
      * A DISPOSED ASSET WITH NO DISPOSAL ENTRY. The register says it was
        disposed of and the ledger holds no live disposal entry, so its cost and
        accumulated depreciation are still on the balance sheet.
      * AN ACQUISITION ENTRY WITH NO ASSET. The ledger holds a live acquisition
        entry for an asset the register does not hold.
      * AN INTANGIBLE ASSET AMORTISED IN THE WRONG LEDGER. Its amortisation is
        credited to the shared ledger on the tangible line (a Partner can move it).
      * THE ACCUMULATED AMORTISATION LEDGER DISAGREEING WITH THE ASSETS POINTED AT
        IT, named with its direction and never netted.

    This REPORTS. It repairs nothing and posts nothing: every remedy is a
    judgement — repost, delete a duplicate, re-link a bill — and which one is
    right depends on facts the ledger does not hold.
    """
    db = _db()
    if not db:
        return api_response(True, {"checked": 0, "findings": [], "not_checked": []})
    firm_id = current_user["firm_id"]
    assert_client_access(current_user, client_id)

    rows = _register_rows(db, firm_id, client_id)
    accumulated = fetch_accumulated_facts(db, firm_id, client_id, rows)
    findings = fa_integrity.register_findings(
        rows, live_bill_ids=_live_bill_ids(db, firm_id, rows),
        ledger=fetch_ledger_links(db, firm_id, client_id, rows),
        accumulated=accumulated)
    # The Accumulated Amortisation checks are SKIPPED, not failed, when their facts could not be read (`register_findings` treats "not
    # asked" as no finding). A reply that said "nothing to report" over a check that did not run would be a false clean result, so
    # the reply says which check did not run.
    not_checked = [CHECKS_NOT_RUN_SENTENCE] if checks_could_not_run(accumulated) else []

    return api_response(True, {
        "checked": len(rows),
        "findings": findings,
        "not_checked": not_checked,
        # An empty list is an ANSWER, and the count is what makes it one — "no
        # findings" over nothing checked is not the same statement.
        "clean": not findings and not not_checked,
    })


# ── Moving an intangible asset's accumulated amortisation into the ledger of its own (POST-A-345, stage 3) ────────────────────
#
# PREPARED BY THE PRODUCT, POSTED BY A PARTNER (`accounting`/`approve`): posted history is the CA's entry and not a migration's
# rewrite. Everything that decides what moves, and when it must not, is `services/amortisation_reclass_service` and
# `domain/fixed_assets/amortisation_reclass`; these three routes only ask who may and hand the answer back. The preview writes nothing.

class AmortisationReclassIn(BaseModel):
    client_id: str
    #: REQUIRED, no default (the opening-register import's rule): the date the reclassification is AS AT decides which balance sheets
    #: change, and a default of "today" would silently leave the year being filed for unchanged.
    as_at: IsoDate
    asset_ids: list[str]
    #: The total the Partner saw. A register that moved since is answered 409, not posted at a different figure.
    expected_total_paise: int
    #: Where the carried-over part (depreciation an asset already had when it was brought over) sits. Required when an asset has one:
    #: the shared ledger is a valid answer, but it is named on purpose and never assumed.
    carried_over_from_account_id: Optional[str] = None


@router.get("/amortisation-reclassification/summary")
def amortisation_reclassification_summary(
    client_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Whether the client holds an intangible asset the reclassification could move or has moved, from the register and the chart alone.
    What the Depreciation tab asks on every open, so that it costs a few rows and not a full preparation."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"unmoved": 0, "moved": 0, "unfinished": 0, "excluded": 0, "moved_assets": [], "refusal": None,
                                   "own_ledger": None})
    from services import amortisation_reclass_service as arcs
    return api_response(True, arcs.summary(db, current_user["firm_id"], client_id))


@router.get("/amortisation-reclassification")
def amortisation_reclassification_preview(
    client_id: str,
    as_at: str,
    carried_over_from_account_id: Optional[str] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What moving the client's intangible assets' accumulated amortisation into its own ledger would do, as at a stated date. Writes
    nothing. `ready` is false, with every reason in words, when it must not be posted."""
    assert_client_access(current_user, client_id)
    db = _db()
    as_at = query_day(as_at, "as_at", required=True)
    if not db:
        return api_response(True, {"as_at": as_at, "ready": False, "refusals": ["No database is configured."], "assets": [],
                                   "excluded": [], "reclassified": [], "own_ledger": None, "shared_ledger": None,
                                   "carried_over_ledger": None, "carried_over_candidates": [], "entry_dates": [], "later_dates": [],
                                   "carried_over_total_paise": 0, "journals_to_post": 0, "moves_count": 0, "pointed_only_count": 0,
                                   "total_to_move_paise": 0,
                                   "financial_years": []})
    from services import amortisation_reclass_service as arcs
    return api_response(True, arcs.preview(db, current_user["firm_id"], client_id, as_at, carried_over_from_account_id))


@router.post("/amortisation-reclassification")
def amortisation_reclassification_post(
    data: AmortisationReclassIn,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Post it: one journal per asset (and per tranche), each asset claimed by compare-and-set first, the claim undone if a journal
    fails. Partner only."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        raise HTTPException(status_code=503, detail="No database is configured.")
    from services import amortisation_reclass_service as arcs
    out = arcs.post(db, current_user["firm_id"], data.client_id, data.as_at, data.asset_ids, data.expected_total_paise,
                    data.carried_over_from_account_id, current_user)
    if out["moved"]:
        timeline_service.log(
            data.client_id, "accounting", "Accumulated Amortisation Reclassified",
            f"{len(out['moved'])} intangible asset(s) moved to the Accumulated Amortisation ledger as at {day_text(out['as_at'])}: "
            f"{rupee_text(out['total_moved_paise'])}.", "info", firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return api_response(True, out)


@router.post("/{asset_id}/amortisation-reclassification/reverse")
def amortisation_reclassification_undo(
    asset_id: str,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Undo one asset's reclassification. Allowed only while nothing has been posted or reversed on the asset since. Partner only."""
    db = _db()
    if not db:
        raise HTTPException(status_code=503, detail="No database is configured.")
    asset = _live_asset(db, asset_id, current_user["firm_id"])
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    assert_client_access(current_user, asset["client_id"], detail="Asset not found")
    from services import amortisation_reclass_service as arcs
    return api_response(True, arcs.undo(db, current_user["firm_id"], asset_id, current_user))
