"""
Capital gains computation — IT Act 1961 Section 45 (chargeability), Section 48
(mode of computation + indexation proviso), Section 2(42A) (holding-period
classification), Section 111A (STCG, listed equity/equity MF), Section 112A
(LTCG, listed equity/equity MF), Section 112 (LTCG, other assets), Section
115BBH (VDA/cryptocurrency), Section 50AA (debt mutual funds, Finance Act
2023), Section 55(2)(ac) (the Section 112A grandfathered cost).

## TWO FACTS DECIDE MONEY HERE AND NEITHER IS DERIVABLE FROM THE OTHERS

Both are tri-state inputs carried on `public.capital_gains` by migration 402,
nullable with no default and no backfill, and both are REFUSED AND NAMED
rather than guessed — the same shape as `transferred_asset_nature`
(migration 385) and `fixed_assets.rule_43_use`.

  * `is_listed_security` (IT-28). The proviso to Section 2(42A) gives a
    security listed in a recognised stock exchange in India — a bond or a
    debenture as much as a share — a TWELVE-month holding period where an
    unlisted one needs twenty-four. The asset type cannot carry it, because a
    debenture is the same kind of asset either way. Unrecorded takes the
    unlisted period, which over-states the tax, and `listing_gap` says so.

  * `fmv_31_01_2018_paise` (IT-19). Section 55(2)(ac) deems the cost of a
    Section 112A asset acquired before 01-02-2018 to be the higher of the
    actual cost and the lower of the 31-01-2018 fair market value and the
    sale value. That fair market value is a fact about one scrip on one day —
    the highest quoted price, or the net asset value for an unlisted unit —
    which nothing in this product holds and nothing can derive. Unrecorded
    leaves the ACTUAL cost standing, which is limb (i)'s own floor, so the
    gain reported is the LARGEST the section can produce; the gap names the
    over-statement rather than hiding it.

R3.1b: this capability did not exist in the backend at all before this
module — apps/web/app/income-tax/capital-gains/page.tsx computed AND
PERSISTED these figures entirely client-side (a CLAUDE.md "zero business
logic in the frontend" violation with real financial consequences: the
capital_gains register's stored gain_type/tax_rate_percent/indexed_cost_paise
were never validated server-side). This module ports that page's existing
classification/rate logic — treating it as this codebase's existing, cited
baseline (its section references and Budget 2024 dates were already
reasonably specific) — restructured as data + pure functions, plus a Cost
Inflation Index (CII) table that previously existed ONLY in the frontend.

A genuine inconsistency was found and fixed while unifying the frontend's
two independent implementations: the calculator (`computeGains`) computed
the real "lower of 12.5% without indexation OR 20% with indexation" choice
for property LTCG (the actual Budget 2024 grandfather-clause mechanism for
resident individuals/HUFs on immovable property acquired before 23 Jul
2024), but the register (`getRegTaxRate`) just hardcoded a flat 20% for
every non-equity LTCG asset type, never computing or offering the 12.5%
alternative at all. This module follows the calculator's more complete
logic for every caller (both the interactive estimator and the register),
so the register's stored tax_rate_percent will now reflect the real
lower-of comparison for property instead of always defaulting to 20%.

## THE DATE OF TRANSFER DECIDES — the 23-07-2024 fork

The ported logic applied the post-Budget-2024 rates, the post-Budget-2024
₹1,25,000 exemption and a single 24-month holding threshold to EVERY
transfer, whatever its date. That is a wrong number on any transfer made
before the Finance (No. 2) Act 2024's own commencement date, and the
register holds real historical transfers. The Act amended Sections 111A,
112A, 112, 2(42A) and the second proviso to Section 48 for transfers made
**on or after 23 July 2024**; a transfer before that date is governed by
the earlier law indefinitely, the same "fork, not migration" shape
CLAUDE.md records for the TDS vocabulary. Every rate, exemption and
holding threshold below is therefore chosen by `sale_date`, and the
grandfathering conditions additionally by `purchase_date`.

VERIFICATION STATUS: the CII table and the "only immovable property gets an
indexation choice" asymmetry are ported verbatim from the pre-existing
frontend implementation — the only source for these figures anywhere in
this repo — not independently re-derived. The date-dependent rates,
exemptions and holding periods added later ARE stated against the sections
they come from, in the comments beside each. Flagged for the same "pending
statutory verification" treatment as FY2026-27 income-tax figures
(statutory_rates.py) and the non-Karnataka Professional Tax slabs
(routers/payroll.py) — see roadmap R3.1/R3.12. Updating CII_BY_FY for a
newly-notified year, or correcting any of the rates below, is a pure data
change, not a code change.

Integer paise throughout — never float in any stored or returned amount.
"""
from __future__ import annotations

import calendar
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from itertools import product
from typing import Any, Optional
from domain.day_text import day_text
from domain.money_sentence import rupee_text, rupee_whole_text


# ── The statutory fork dates ────────────────────────────────────────────────
# Finance (No. 2) Act 2024. The capital-gains rates (Sections 111A, 112A,
# 112), the Section 112A exemption, the Section 2(42A) holding periods and
# the availability of indexation under the second proviso to Section 48 all
# changed for transfers made ON OR AFTER this date. It is the date of
# TRANSFER that decides, not the financial year — FY 2024-25 straddles it.
FINANCE_NO2_ACT_2024 = date(2024, 7, 23)

# Section 50AA (Finance Act 2023) reaches, in its own words, a unit of a
# Specified Mutual Fund "acquired on or after the 1st day of April, 2023".
# A unit acquired before that date is an ordinary capital asset and keeps
# the Section 2(42A)/112 treatment — see the debt-MF branch below.
SECTION_50AA_FROM = date(2023, 4, 1)

# Section 50AA(b), inserted by s.21 of the Finance (No. 2) Act 2024 (read 25-12-2026,
# finance-no-2-act-2024.txt; s.76(2)(b) of the 2025 Act is the same): "an unlisted bond or an
# unlisted debenture which is transferred or redeemed or matures on or after the 23rd day of
# July, 2024" is deemed a SHORT-TERM asset, "Notwithstanding anything contained in clause (42A)
# of section 2". So the holding period never matters, and a zero coupon bond (a bond by
# s.2(48)'s own words) that is not listed is inside it too. Until that date such a bond was
# charged 12.5% after twenty-four months here, which under-stated the tax (POST-A-732).
SECTION_50AA_BONDS_FROM = date(2024, 7, 23)
_SPECIFIED_FUND_DEBT_TEST_FROM = date(2025, 4, 1)

# ── Section 55(2)(ac) — the Section 112A grandfathered cost ─────────────────
# Section 112A charged listed equity to tax for the first time from AY
# 2019-20, and Section 55(2)(ac) protects the appreciation that had already
# happened when it did: for such an asset ACQUIRED BEFORE 1 FEBRUARY 2018 the
# cost of acquisition is deemed to be
#
#     HIGHER of  (i)  the actual cost, and
#                (ii) LOWER of (a) the fair market value on 31 JANUARY 2018
#                              (b) the full value of the consideration.
#
# Both limbs matter and each guards against one failure. Limb (i) is why the
# substitution can never CREATE a loss out of a fall since 2018 — a real loss
# on the actual cost still comes through, because the actual cost wins. Limb
# (ii)(b) is why it can never turn a gain into a loss — capped at the sale
# value, the deemed cost gives a nil gain at worst.
#
# Both dates READ 17-12-2026 (the no-assumption sweep, POST-A-732, code.md P3-3): s.55(2)(ac) of the 1961 Act, "acquired
# before the 1st day of February, 2018" and the fair market value "as on the 31st day of January, 2018"
# (docs/compliance/sources/income-tax/ita-1961-pages-0201-0300.txt), and the same two dates in the Income-tax Act 2025's
# section with "(7) For the purposes of sections 72 and 73, "cost of acquisition"" (income-tax-act-2025.txt). A test holds
# both constants to those words.
SECTION_55_2_AC_FMV_DATE = date(2018, 1, 31)
#: "acquired before the 1st day of February, 2018" — so the test is strictly
#: `purchase_date < this`, and an asset bought ON 1 February 2018 is outside.
#: Written as its own constant rather than as `FMV_DATE + 1 day`, because
#: they are two facts of the section that happen to be adjacent.
SECTION_55_2_AC_ACQUIRED_BEFORE = date(2018, 2, 1)


# ── Cost Inflation Index (CII) — IT Act Section 48, 2nd proviso ─────────────
# Base year FY 2001-02 = 100. Ported verbatim from the pre-existing frontend
# table — see module docstring's verification-status note. CBDT typically
# notifies each FY's CII partway through that year, so a not-yet-notified
# FY has no entry here; cii_for() falls back to the latest known year rather
# than guessing.
#
# 2025-26 was carried in this table as 380, a figure with no source anywhere
# — the signature of a number typed in before the notification landed. CBDT
# Notification 70/2025 of 01-07-2025 notifies 376, and six independent
# professional publishers agree on it; a targeted search found nothing
# asserting 380. 2026-27 is 384, Notification 85/2026 of 15-07-2026, issued
# under s. 72(8)(a) of the Income-tax Act 2025 — the same Act fork
# domain/tds/vocabulary.py already models. Every older entry cross-checks.
# See docs/audits/2026-09-07-market-research/income-tax-tds-primary.md §5.3.
CII_BY_FY: dict[str, int] = {
    "2001-02": 100, "2002-03": 105, "2003-04": 109, "2004-05": 113, "2005-06": 117,
    "2006-07": 122, "2007-08": 129, "2008-09": 137, "2009-10": 148, "2010-11": 167,
    "2011-12": 184, "2012-13": 200, "2013-14": 220, "2014-15": 240, "2015-16": 254,
    "2016-17": 264, "2017-18": 272, "2018-19": 280, "2019-20": 289, "2020-21": 301,
    "2021-22": 317, "2022-23": 331, "2023-24": 348, "2024-25": 363, "2025-26": 376,
    "2026-27": 384,
}
# This marker means "the last year a human checked against the notification
# itself". It stayed at 2025-26 while 376 and 384 were secondary-sourced, and
# moved on 05-12-2026, when both notifications the owner supplied were read
# (docs/compliance/sources/income-tax/, POST-A-627): Notification 70/2025
# (S.O. 2954(E), under s. 48 of the 1961 Act) inserts "25 2025-26 376", in
# force from 01-04-2026; Notification 85/2026 (S.O. 3889(E) of 15-07-2026,
# under s. 72(8)(a) of the Income-tax Act 2025) specifies 384 for 2026-27,
# applying to tax year 2026-27 and later.
LATEST_CII_FY = "2026-27"

#: The years whose index was READ off its own notification, all stored under docs/compliance/sources/income-tax/
#: (POST-A-767): 44/2017 (S.O. 1790(E) of 05-06-2017) for 2001-02 to 2017-18, 26/2018 for 2018-19, 63/2019 for 2019-20, 32/2020 for 2020-21,
#: 73/2021 for 2021-22, 62/2022 for 2022-23, 39/2023 for 2023-24 (21/2023 had inserted the same figure in April as "provisional"), 44/2024,
#: 70/2025 and 85/2026. Every year held is read since 26-12-2026. A year entered before its own notification is read goes in the set below,
#: and an answer whose indexation rests on it says so (POST-A-732).
CII_NOT_READ: frozenset[str] = frozenset()
CII_READ_FROM_NOTIFICATION = frozenset(CII_BY_FY) - CII_NOT_READ

#: The newest year the TABLE holds, which is a different fact from the newest
#: year a human has verified, and is what an unknown year must fall back to.
#:
#: These two were the same variable until 2026-09-08, and holding LATEST_CII_FY
#: back at 2025-26 (deliberately — see above) while 2026-27 went into the table
#: made `cii_for("2027-28")` return **376**, older AND LOWER than the table's
#: own newest value. A lower index on the acquisition year means a smaller
#: indexed cost, a larger gain and more tax — so the verification marker, whose
#: whole purpose is to stop a guess being promoted to a fact, was quietly
#: changing a taxpayer's liability. Derived rather than written down, so the
#: two cannot drift again.
_NEWEST_CII_FY = max(CII_BY_FY)

#: Explanation (iii) to s.48 (s.72(8)(b) of the 2025 Act) divides by the index "for the first year in which the asset was held by
#: the assessee or for the year beginning on the 1st day of April, 2001, whichever is later", so an asset bought before that year
#: is indexed from it. Until 25-12-2026 such a year fell to the NEWEST index, which gave no indexation at all.
CII_BASE_FY = "2001-02"
#: s.55(2)(b)(i) and (1)(b)(2)(i) (s.90 of the 2025 Act): an asset the assessee owned before this day may take its fair market value on it as the
#: cost, and only the improvements made from it count.
ASSET_VALUED_AS_ON = date(2001, 4, 1)
#: s.28 of the Finance Act 2022 inserted s.115BBH "with effect from the 1st day of April, 2023": AY 2023-24, transfers from here.
SECTION_115BBH_FROM = date(2022, 4, 1)


def cii_year(fy: str) -> str:
    """The year whose index stands for this one: the year itself, or the base year for one before it."""
    return max(fy, CII_BASE_FY)


def cii_for(fy: str) -> int:
    """CII for a given FY string ('2025-26'); falls back to the NEWEST YEAR IN
    THE TABLE for anything not in it (matches statutory_rates.rates_for's same
    unknown-future-year convention).

    The fallback anchor is `_NEWEST_CII_FY`, not `LATEST_CII_FY`. The second is
    a verification marker — the last year somebody read the notification — and
    using it as the anchor made an unknown year read an index older than one
    the table already holds. See the note on _NEWEST_CII_FY.

    A year BEFORE the 2001-02 base takes the base year's index (`cii_year`).
    The fair market value on 1 April 2001 that s.55(2)(b)(i) lets the assessee
    take as the cost is a valuation nobody in this system holds, so it is
    asked for in words (`_owned_before_2001_gap`) and never invented."""
    return CII_BY_FY.get(cii_year(fy), CII_BY_FY[_NEWEST_CII_FY])


def cii_is_notified(fy: str) -> bool:
    """Whether the index for this FY is a REAL entry or the fallback (IT-29).

    `cii_for` cannot say — it returns an int either way, and that is the whole
    trap this module's own docstring describes in the abstract: a missing year
    is not an error, it is a confidently wrong number. The CII for a year is
    notified PARTWAY THROUGH that year (usually around June), so at 1 April the
    entry legitimately does not exist yet and a sale in the first weeks of a
    year is indexed at the PREVIOUS year's, lower, index — a smaller indexed
    cost, a larger gain, more tax.

    Over-taxation is the safe direction for an ESTIMATE shown on a screen. It
    is not safe for a figure written into the register, which nothing
    recomputes once the notification lands, so the caller uses this to decide
    whether it has a number worth storing."""
    return cii_year(fy) in CII_BY_FY


def fy_for_date(d: date) -> str:
    """Indian FY string ('2025-26') for a given date — Apr 1 to Mar 31."""
    start_year = d.year if d.month >= 4 else d.year - 1
    return f"{start_year}-{str(start_year + 1)[2:]}"


# ── Asset types ──────────────────────────────────────────────────────────────
# Accepts both the interactive calculator's asset types and the persisted
# register's (coarser) asset types — both map onto the same underlying
# treatment. "bonds"/"other"/"unlisted"/"gold" are all "other assets" under
# Section 112.
#
# WHETHER A SECURITY IS LISTED IS A DIFFERENT FACT FROM WHAT KIND OF ASSET IT
# IS, AND IT DECIDES THE HOLDING PERIOD (IT-28). The asset type says "bonds";
# the proviso to Section 2(42A) turns on whether that bond is a security
# LISTED in a recognised stock exchange in India, and a listed one is
# long-term after twelve months where an unlisted one needs twenty-four. The
# two cannot be collapsed into the asset type — a debenture is the same kind
# of asset listed or not — so `is_listed_security` is its own tri-state
# parameter, carried on the register by migration 402 and REFUSED rather than
# guessed where nobody has recorded it. `listing_gap` below says what
# unrecorded does and why that direction is the safe one.
_EQUITY_LIKE = frozenset({"equity", "equity_shares", "mutual_funds"})
_PROPERTY_LIKE = frozenset({"property"})
_DEBT_MF_LIKE = frozenset({"debt_mf"})
_VDA_LIKE = frozenset({"vda"})
_BOND_LIKE = frozenset({"bonds"})
_UNLISTED_SHARE_LIKE = frozenset({"unlisted"})
# Everything else (unlisted, gold, bonds, other, ...) falls through to the
# generic "other assets" Section 112 treatment.

#: The asset types for which "is it listed?" is a LIVE, UNANSWERED question.
#:
#: Derived from what the proviso to Section 2(42A) reaches rather than from a
#: list of things that sounded plausible, and every exclusion is its own
#: decision:
#:
#:   * `equity` / `equity_shares` / `mutual_funds` are already on twelve
#:     months — a listed equity share and a unit of an equity-oriented fund
#:     are both named there, so the asset type has already answered it.
#:   * `property` and `gold` are not securities and cannot be listed.
#:   * `vda` is charged under Section 115BBH whatever the holding period.
#:   * `unlisted` ANSWERS THE QUESTION IN ITS OWN NAME. Honouring
#:     `is_listed_security=True` against it would let a caller contradict the
#:     asset type the same row was created with.
#:   * `debt_mf` is a UNIT. The limb read "(other than a unit)" until Act 15
#:     of 2024 omitted the words with effect from 23-07-2024, so a LISTED
#:     debt-fund unit outside s.50AA takes twelve months for a transfer from
#:     that day and its listing is asked; before it, the flag is not honoured
#:     (`_UNIT_LISTING_COUNTS_FROM`).
#:
#: The same limb reaches a ZERO COUPON BOND (Section 2(48)) whether or not it
#: is listed, and that is a THIRD fact: `is_zero_coupon_bond`, asked on the
#: types in `_ZERO_COUPON_IS_ASKED` (POST-A-719).
_LISTING_IS_ASKED = frozenset({"bonds", "other", "debt_mf"})
#: A listed UNIT reaches the twelve-month limb only for a transfer on or after
#: 23-07-2024: footnote 7 to s.2(42A) records "(other than a unit)" omitted by
#: Act 15 of 2024 "w.r.e.f. 23-7-2024" (read 15-12-2026, POST-A-719). Before
#: that date a listed debt-fund unit still needed thirty-six months.
_UNIT_LISTING_COUNTS_FROM = date(2024, 7, 23)
#: The asset types a notified zero coupon bond (s.2(48)) can be recorded on.
#: The proviso to s.2(42A) gives it twelve months whether or not it is listed,
#: and the proviso to s.112(1) caps the tax on a transfer before 23-07-2024 at
#: ten per cent without indexation. Whether a bond is one is a fact (s.2(48)(c):
#: notified by the Central Government), asked as a tri-state and never inferred.
_ZERO_COUPON_COUNTS = frozenset({"bonds", "other"})
#: And where nobody has said, it is asked for a bond only: "another asset" sits beside "bonds" in the same list, so choosing it says it is none.
_ZERO_COUPON_IS_ASKED = frozenset({"bonds"})

ASSET_TYPES = ("equity", "debt_mf", "property", "unlisted", "vda", "gold")
#: What the register keeps: its own older words and, since migration 900, the calculator's finer four. Its CHECK holds this list.
REGISTER_ASSET_TYPES = ("equity_shares", "mutual_funds", "property", "bonds", "other", "debt_mf", "unlisted", "vda", "gold")


# ── Who the assessee is — the Section 112 grandfathering gate ───────────────
# The second proviso to clause (a) of Section 112(1) (Finance (No. 2) Act
# 2024; it was called the "fifth proviso" here until 17-12-2026) lets the
# tax on a long-term gain be capped at 20% computed WITH indexation, but
# only where the asset is land or building or both, only where it was
# acquired before 23-07-2024, and only where the assessee is a RESIDENT
# individual or Hindu undivided family. A company, an LLP, a firm and a
# non-resident get the flat 12.5% and nothing else.
#
# "unspecified" is the default because no caller in this repository supplies
# the assessee's status today (services/income_tax's request models have
# no such field), and inventing "resident individual" for every caller would
# hand the option to exactly the assessees the proviso excludes. Unspecified
# therefore charges the flat rate — the direction that cannot under-tax —
# while still returning both candidate figures so a CA can see the option
# and re-run it once the status is stated.
ASSESSEE_RESIDENT_INDIVIDUAL_HUF = "resident_individual_huf"
ASSESSEE_OTHER = "other"
ASSESSEE_UNSPECIFIED = "unspecified"
ASSESSEE_TYPES = (ASSESSEE_RESIDENT_INDIVIDUAL_HUF, ASSESSEE_OTHER, ASSESSEE_UNSPECIFIED)


# ── Holding period — IT Act Section 2(42A) ──────────────────────────────────
_LONG_TERM_MONTHS_LISTED = 12
# From 23-07-2024 Section 2(42A) knows only two holding periods: 12 months
# for a listed security, 24 months for everything else. Before that date an
# asset outside the provisos (gold, a debt-fund unit, an ordinary "other"
# asset) needed THIRTY-SIX months, and two needed 24 under a third proviso the
# Finance (No. 2) Act 2024 omitted: a share of a company not listed in India
# (s.3(e) of the Finance Act 2016, from AY 2017-18) and land or building (s.3
# of the Finance Act 2017, from AY 2018-19). Both Acts read 25-12-2026
# (finance-act-2016-s3-section-2-42A.txt, finance-act-2017-s3-section-2-42A.txt);
# the unlisted share was on 36 months here until then.
_LONG_TERM_MONTHS_OTHER_FROM_23_JUL_2024 = 24
_LONG_TERM_MONTHS_OTHER_BEFORE_23_JUL_2024 = 36
_LONG_TERM_MONTHS_PROPERTY_BEFORE_23_JUL_2024 = 24
_LONG_TERM_MONTHS_UNLISTED_SHARE_BEFORE_23_JUL_2024 = 24

# §112A(2)(i) as substituted by Act 15 of 2024 "w.r.e.f. 23-7-2024" (stored,
# docs/compliance/sources/income-tax/ita-1961-s112A.txt, read 17-12-2026): tax on
# the gain "exceeding one lakh twenty-five thousand rupees", at ten per cent for a
# transfer before 23-07-2024 and twelve and one-half after, with the proviso that
# the limit "shall apply on aggregate" of both. So the whole of FY 2024-25 has
# the one ₹1,25,000 limit, a transfer of April to 22 July 2024 included. Only a
# year before FY 2024-25 keeps the earlier ₹1,00,000 (the pre-substitution text,
# not stored, and FY 2023-24 is POST-A-721's).
_LTCG_112A_EXEMPTION_PAISE = 125_000_00            # ₹1,25,000, FY 2024-25 onwards
_LTCG_112A_EXEMPTION_PRE_2024_PAISE = 100_000_00   # ₹1,00,000, FY 2023-24 and earlier
_LTCG_112A_EXEMPTION_125K_FROM = date(2024, 4, 1)  # the first day of FY 2024-25


def long_term_threshold_months(
    asset_type: str,
    sale_date: date,
    is_listed_security: Optional[bool] = None,
    is_zero_coupon_bond: Optional[bool] = None,
) -> int:
    """The Section 2(42A) threshold in force on the date of TRANSFER.

    `is_listed_security` is a TRI-STATE: True (listed on a recognised stock
    exchange in India), False (not listed), None (nobody recorded it). None
    takes the unlisted threshold and the caller reports the gap — see
    `listing_gap`."""
    if asset_type in _EQUITY_LIKE:
        # Proviso to Section 2(42A) — a listed security (and a unit of an
        # equity-oriented fund) has been 12 months throughout the period this
        # module covers.
        return _LONG_TERM_MONTHS_LISTED
    if is_zero_coupon_bond is True and asset_type in _ZERO_COUPON_COUNTS:
        # The proviso names "a zero coupon bond" on both sides of the fork.
        return _LONG_TERM_MONTHS_LISTED
    if is_listed_security is True and asset_type in _LISTING_IS_ASKED:
        # The same limb, reached by the same words. A listed debenture or
        # bond is "a security listed in a recognised stock exchange in India"
        # and has carried 12 months on both sides of the Finance (No. 2) Act
        # 2024 fork. A UNIT joined it only from 23-07-2024.
        if asset_type not in _DEBT_MF_LIKE or sale_date >= _UNIT_LISTING_COUNTS_FROM:
            return _LONG_TERM_MONTHS_LISTED
    if sale_date >= FINANCE_NO2_ACT_2024:
        return _LONG_TERM_MONTHS_OTHER_FROM_23_JUL_2024
    if asset_type in _PROPERTY_LIKE:
        # Immovable property came down from 36 to 24 months by Finance Act
        # 2017 for transfers on or after 01-04-2017. A transfer older than
        # that is not modelled and cannot arise here: no return covering it
        # is still filable.
        return _LONG_TERM_MONTHS_PROPERTY_BEFORE_23_JUL_2024
    if asset_type in _UNLISTED_SHARE_LIKE:
        return _LONG_TERM_MONTHS_UNLISTED_SHARE_BEFORE_23_JUL_2024
    return _LONG_TERM_MONTHS_OTHER_BEFORE_23_JUL_2024


def _add_months(d: date, months: int) -> date:
    """Calendar-month arithmetic, clamping to the last day of a short month
    (31 Jan + 1 month = 28/29 Feb)."""
    total = d.month - 1 + months
    year = d.year + total // 12
    month = total % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def holding_months(purchase_date: date, sale_date: date) -> int:
    """Whole months COMPLETED in the Section 2(42A) period of holding.

    Section 2(42A) counts the period from the date of acquisition to the
    date IMMEDIATELY PRECEDING the date of transfer, so an asset bought on
    1 Jan and sold on 1 Jan the next year was held for 12 months less a day,
    not 12 months. This used to be a bare calendar-month subtraction
    ((sale.year - buy.year) * 12 + (sale.month - buy.month)), which counted
    that holding as a full 12 months and — one line further on — classified
    it long-term. A holding one day short of the threshold was getting the
    long-term rate.

    Display only. is_long_term() below is the classifier, and the two are
    consistent by construction: is_long_term is exactly
    `holding_months(...) >= long_term_threshold_months(...)`."""
    n = (sale_date.year - purchase_date.year) * 12 + (sale_date.month - purchase_date.month)
    while n > 0 and _add_months(purchase_date, n) >= sale_date:
        n -= 1
    return max(0, n)


def section_50aa_reaches(
    asset_type: str,
    purchase_date: date,
    sale_date: date,
    is_listed_security: Optional[bool] = None,
    is_zero_coupon_bond: Optional[bool] = None,
) -> bool:
    """Whether Section 50AA deems the gain short-term however long the asset was held.

    Two limbs (s.50AA(a) and (b); s.76(2) of the 2025 Act): a unit of a Specified Mutual Fund
    acquired on or after 01-04-2023, and an UNLISTED bond or debenture transferred on or after
    23-07-2024. A bond whose listing is not recorded is taken as unlisted, the direction that
    cannot under-tax, and `listing_gap` names it. A market linked debenture is the section's
    third subject and nothing here records one, so the note on a bond's long-term answer says so."""
    if asset_type in _DEBT_MF_LIKE:
        return purchase_date >= SECTION_50AA_FROM
    is_bond = asset_type in _BOND_LIKE or (
        asset_type in _ZERO_COUPON_COUNTS and is_zero_coupon_bond is True)
    return is_bond and is_listed_security is not True and sale_date >= SECTION_50AA_BONDS_FROM


def is_long_term(
    asset_type: str,
    purchase_date: date,
    sale_date: date,
    is_listed_security: Optional[bool] = None,
    is_zero_coupon_bond: Optional[bool] = None,
) -> bool:
    """Section 2(42A) classification from the two DATES, not from a month
    count. The asset is long-term only where the period of holding EXCEEDS
    the threshold: sold exactly N months after it was bought, the asset has
    been held for N months (the date of transfer itself being excluded) and
    is still short-term. Section 50AA comes first: it deems its assets
    short-term "notwithstanding anything contained in clause (42A)"."""
    if section_50aa_reaches(asset_type, purchase_date, sale_date, is_listed_security,
                            is_zero_coupon_bond):
        return False
    threshold = long_term_threshold_months(asset_type, sale_date, is_listed_security,
                                           is_zero_coupon_bond)
    return sale_date > _add_months(purchase_date, threshold)


@dataclass(frozen=True)
class GrandfatheredCost:
    """What Section 55(2)(ac) makes the cost of acquisition, and why."""
    cost_paise: int
    #: True only where the SUBSTITUTION actually ran — the section reached the
    #: transfer AND a 31-01-2018 fair market value was supplied.
    applied: bool
    #: Settled reasons. A value the caller supplied that the section does not
    #: reach is named here rather than silently discarded.
    caveats: tuple[str, ...] = ()
    working: tuple[str, ...] = ()


def _specified_fund_test(sale_date: date) -> str:
    """Which fund Section 50AA calls a Specified Mutual Fund. The Explanation's test changed
    "with effect from the 1st day of April, 2026" (s.21(b) of the Finance (No. 2) Act 2024), which
    is AY 2026-27: a transfer from 01-04-2025. The 2025 Act (s.76(5)(b)) keeps the later one."""
    if sale_date >= _SPECIFIED_FUND_DEBT_TEST_FROM:
        return ("This is for a fund that invests more than 65% in debt and money market "
                "instruments; any other fund that is not equity oriented is an Other Asset.")
    return ("This is for a fund that invests not more than 35% in shares of domestic companies; "
            "any other fund that is not equity oriented is an Other Asset.")


def _rupees(paise: int) -> str:
    """DISPLAY ONLY, for the working sentences — the same helper and the same
    carve-out as `reinvestment_exemption._rupees`. Nothing computed from this
    is stored or returned as an amount; every figure this module answers with
    stays in integer paise."""
    return rupee_text(paise, "Rs ")


def section_55_2_ac_cost(
    *,
    asset_type: str,
    purchase_date: date,
    sale_date: date,
    purchase_cost_paise: int,
    sale_value_paise: int,
    fmv_31_01_2018_paise: Optional[int] = None,
    is_listed_security: Optional[bool] = None,
) -> GrandfatheredCost:
    """The Section 112A grandfathered cost of acquisition (IT-19).

    Section 55(2)(ac) deems the cost of a long-term capital asset being an
    equity share, a unit of an equity-oriented fund or a unit of a business
    trust — the assets Section 112A charges — ACQUIRED BEFORE 01-02-2018 to be
    the HIGHER of the actual cost and the LOWER of the 31-01-2018 fair market
    value and the full value of the consideration.

    NO ROUNDING HAPPENS HERE AND NONE IS NEEDED: every limb is a `max` or a
    `min` of amounts already in integer paise, so there is no division to take
    a direction on. That is worth stating rather than leaving to inference —
    the two roundings this repository argues about (ESI up, the GST discount
    down) both exist because a quotient had to land somewhere, and this one
    has no quotient.

    THE 31-01-2018 FAIR MARKET VALUE IS AN INPUT AND IS REFUSED WHEN ABSENT.
    The Explanation to the clause makes it the highest price quoted on that
    date (or the last preceding trading day) for a listed share, and the net
    asset value for an unlisted unit — a fact per scrip, per date, that no
    ledger in this product holds and that cannot be derived from the cost or
    the sale value. So the section is NOT applied, the ACTUAL cost stands, and
    the gap is NAMED. That is honest rather than conservative: limb (i) makes
    the actual cost a FLOOR on the deemed cost, so the gain reported without
    the substitution is the LARGEST the section can produce — an upper bound
    on the tax, not a guess at it.

    THE FIGURE IS THE WHOLE HOLDING'S, not a per-share price: the register
    holds no quantity, and `purchase_cost_paise` and `sale_value_paise` are
    both totals for what was transferred, so the fair market value must be the
    same shape or the three limbs are not comparable.
    """
    long_term = is_long_term(asset_type, purchase_date, sale_date, is_listed_security)
    reaches = (asset_type in _EQUITY_LIKE
               and long_term
               and purchase_date < SECTION_55_2_AC_ACQUIRED_BEFORE)

    if not reaches:
        caveats: tuple[str, ...] = ()
        if fmv_31_01_2018_paise is not None:
            # A supplied value that is not used is NAMED, never silently
            # dropped — the SALES-31 shape, where a caller filled in a field
            # that was honoured under test and discarded in production.
            if asset_type not in _EQUITY_LIKE:
                why = ("s.55(2)(ac) reaches only an equity share, a unit of an "
                       "equity-oriented fund or a unit of a business trust — the "
                       "assets s.112A charges.")
            elif not long_term:
                why = ("s.55(2)(ac) reaches a LONG-TERM capital asset, and this "
                       "transfer is short-term; s.111A charges it on the actual "
                       "cost.")
            else:
                why = (f"s.55(2)(ac) reaches an asset acquired before "
                       f"{day_text(SECTION_55_2_AC_ACQUIRED_BEFORE)}, "
                       f"and this one was acquired on "
                       f"{day_text(purchase_date)}.")
            caveats = (
                "The 31-01-2018 fair market value supplied has NOT been used: "
                + why,)
        return GrandfatheredCost(cost_paise=purchase_cost_paise, applied=False,
                                 caveats=caveats)

    if fmv_31_01_2018_paise is None:
        # Nobody has said, and `_agreed` asks wherever the value would change the cost.
        return GrandfatheredCost(cost_paise=purchase_cost_paise, applied=False)

    # (ii): lower of the 31-01-2018 fair market value and the full value of
    # the consideration. (i) then floors it at the actual cost.
    capped_fmv = min(fmv_31_01_2018_paise, sale_value_paise)
    deemed = max(purchase_cost_paise, capped_fmv)
    return GrandfatheredCost(
        cost_paise=deemed,
        applied=True,
        working=(
            f"s.55(2)(ac)(ii): lower of the 31-01-2018 fair market value "
            f"{_rupees(fmv_31_01_2018_paise)} and the full value of the "
            f"consideration {_rupees(sale_value_paise)} = "
            f"{_rupees(capped_fmv)}.",
            f"s.55(2)(ac)(i): higher of the actual cost "
            f"{_rupees(purchase_cost_paise)} and that = {_rupees(deemed)}, "
            f"which is the deemed cost of acquisition.",
        ),
    )


def _round_paise(numerator: int, denominator: int) -> int:
    """Integer round-half-up division — never a float intermediate."""
    if denominator == 0:
        return 0
    half = denominator // 2
    if numerator >= 0:
        return (numerator + half) // denominator
    return -((-numerator + half) // denominator)


@dataclass(frozen=True)
class CapitalGainsResult:
    holding_months: int
    is_long_term: bool
    gain_paise: int                          # Section 48: sale - what selling cost - cost - improvement (no indexation)
    indexed_cost_paise: int                  # cost adjusted by CII (meaningful only where compared)
    gain_with_indexation_paise: int
    # The rate actually charged (post lower-of, where applicable). None on a gain taxed at the assessee's own slab rate, which a
    # transfer cannot know: 30% was shown as an estimate until POST-A-998.
    tax_rate_percent: Optional[float]
    tax_with_indexation_percent: Optional[float]  # the alternative rate, only when a real choice exists
    # Tax at tax_rate_percent, None where that is. The name is the
    # post-23-07-2024 default, where the headline rate is the one WITHOUT
    # indexation. On a Section 112 transfer made BEFORE 23-07-2024 there is
    # no such choice — indexation is mandatory under the second proviso to
    # Section 48 — and this field then holds the 20% tax on the INDEXED
    # gain, which is the tax at tax_rate_percent as documented. The field
    # name is kept because services/income_tax/gains_register.py::_cg_response and
    # apps/web/lib/data/income-tax.ts read it by name.
    tax_without_indexation_paise: Optional[int]
    tax_with_indexation_paise: Optional[int]  # tax at tax_with_indexation_percent — only when a choice exists
    tax_liability_paise: Optional[int]       # final tax payable (lower of the two, if both computed) —
                                              # exposed explicitly so callers never re-derive this rounding
                                              # themselves (integer round-half-up, not float Math.round)
    section_ref: str
    note: str
    is_at_slab_rate: bool                    # True where the gain joins the assessee's other income at their own slab
    #: False while the index of a year, or the year of an improvement, is not known. The indexed figures are then not given to anybody: the
    #: answer does not turn on them, or there would be no answer (IT-29, POST-A-998).
    indexed_cost_is_known: bool = True
    #: What selling it cost, as it came off the price (s.48(i); s.50AA(ii)). None on a crypto asset, where s.115BBH(2)(a) allows none of it.
    transfer_expense_paise: Optional[int] = None
    #: The improvements as s.48 indexes them, which is part of `indexed_cost_paise`.
    indexed_improvement_paise: int = 0
    #: Each improvement as the return asks for it: (the year it was made, its cost, its indexed cost).
    improvements: tuple[tuple[Optional[str], int, int], ...] = ()
    # THE INDEX IS IN THE TABLE BUT NOT READ OFF ITS NOTIFICATION (POST-A-732).
    # The year is held, but nobody here has read its figure against CBDT's own text.
    # Empty where both years were read. Stamped by compute_capital_gains.
    index_source_note: str = ""
    # THE COST THE GAIN WAS ACTUALLY COMPUTED ON (IT-19) — the actual cost of
    # acquisition, or the Section 55(2)(ac) deemed cost where the substitution
    # ran. Improvement is NOT in it: that is a separate limb of Section 48 and
    # is added on top, exactly as `gain_paise` does.
    cost_of_acquisition_paise: int = 0
    grandfathered_cost_is_applied: bool = False
    # FACTS NOBODY RECORDED, one sentence each, never a guess — and a DIFFERENT
    # thing from `caveats`, which are settled reasons. The panel renders them
    # differently: a gap is actionable (go and record this), a caveat says the
    # section does not reach the transfer. Same split as
    # `domain/gst/rcm_documents.Decision`.
    gaps: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()
    grandfathering_working: tuple[str, ...] = ()
    # The two indices the indexed cost was worked out with: the base year's for an asset bought before 2001-02.
    cii_purchase: int = 0
    cii_sale: int = 0


def _owned_before_2001_gap(asset_type: str, purchase_date: date) -> Optional[str]:
    """s.55(2)(b)(i), and s.55(1)(b)(2)(i) for improvements. A s.112A asset has its own rule, s.55(2)(ac)."""
    if purchase_date >= ASSET_VALUED_AS_ON or asset_type in _EQUITY_LIKE or asset_type in _VDA_LIKE:
        return None
    return (
        "This asset was acquired before 1 April 2001, so the assessee may take its fair market value on that day as the cost "
        "(s.55(2)(b)(i); for land or a building, not more than its stamp duty value on that day where there is one). The cost "
        "entered has been used. To take that value, enter it as the purchase cost, and enter only the improvements made on or "
        "after 1 April 2001 (s.55(1)(b)).")


@dataclass(frozen=True)
class Improvement:
    """What one improvement cost and the financial year it was made in, None where nobody has said (Explanation (iv) to s.48)."""
    cost_paise: int
    financial_year: Optional[str] = None


class GainNotKnown(ValueError):
    """The tax on a transfer turns on a fact nobody has said, so there is no figure (POST-A-998).

    `questions` is what to record. It is a ValueError because every reader of the register already leaves out a row it cannot work,
    and one of these must never be worked on a guess by a reader that forgot to ask."""

    def __init__(self, questions: Iterable[str], held_for_months: int = 0) -> None:
        self.questions = tuple(questions)
        self.holding_months = held_for_months
        super().__init__(" ".join(self.questions))


@dataclass(frozen=True)
class _Transfer:
    """The facts of one transfer. All but the first five can be "nobody has said"."""
    asset_type: str
    purchase_date: date
    sale_date: date
    purchase_cost_paise: int
    sale_value_paise: int
    improvements: tuple[Improvement, ...] = ()
    assessee_type: str = ASSESSEE_UNSPECIFIED
    is_listed_security: Optional[bool] = None
    fmv_31_01_2018_paise: Optional[int] = None
    is_zero_coupon_bond: Optional[bool] = None
    #: s.48(i): "expenditure incurred wholly and exclusively in connection with such transfer". Nil is an answer and None is not.
    transfer_expense_paise: Optional[int] = None
    #: Tried while the year of sale has no notified index. Never a fact about the transfer.
    sale_index: Optional[int] = None


def _unsaid(t: _Transfer) -> list[tuple[str, tuple]]:
    """Each fact nobody has said, with every answer it can have, or the two ends of them where it is an amount, a year or an index."""
    out: list[tuple[str, tuple]] = []
    if t.transfer_expense_paise is None and t.asset_type not in _VDA_LIKE:
        out.append(("transfer_expense_paise", (0, t.sale_value_paise)))
    if t.asset_type in _LISTING_IS_ASKED and t.is_listed_security is None:
        out.append(("is_listed_security", (True, False)))
    if t.asset_type in _ZERO_COUPON_IS_ASKED and t.is_zero_coupon_bond is None:
        out.append(("is_zero_coupon_bond", (True, False)))
    if (t.asset_type in _EQUITY_LIKE and t.purchase_date < SECTION_55_2_AC_ACQUIRED_BEFORE and t.fmv_31_01_2018_paise is None):
        out.append(("fmv_31_01_2018_paise", (0, t.sale_value_paise)))
    if t.asset_type in _PROPERTY_LIKE and t.assessee_type == ASSESSEE_UNSPECIFIED:
        out.append(("assessee_type", (ASSESSEE_RESIDENT_INDIVIDUAL_HUF, ASSESSEE_OTHER)))
    if any(i.cost_paise and i.financial_year is None for i in t.improvements):
        out.append(("improvements", tuple(
            tuple(replace(i, financial_year=i.financial_year or year) for i in t.improvements)
            for year in (cii_year(fy_for_date(t.purchase_date)), fy_for_date(t.sale_date)))))
    if not cii_is_notified(cii_year(fy_for_date(t.sale_date))):
        out.append(("sale_index", (1, 1_000_000)))
    return out


def _agreed(t: _Transfer, read: Callable[[CapitalGainsResult], Any]) -> Any:
    """What `read` takes off the working, where it is the same whatever the unsaid facts turn out to be; otherwise GainNotKnown, naming the
    facts that move it. So a fact that changes nothing is never asked for."""
    unsaid = _unsaid(t)
    names = [name for name, _ in unsaid]
    readings = {picked: read(_work(replace(t, **dict(zip(names, picked, strict=True)))))
                for picked in product(*(answers for _, answers in unsaid))}
    if len(set(readings.values())) > 1:
        moving = [name for i, (name, answers) in enumerate(unsaid)
                  if any(readings[picked] != readings[picked[:i] + (other,) + picked[i + 1:]] for picked in readings for other in answers)]
        raise GainNotKnown((_QUESTION[name](t) for name in moving), holding_months(t.purchase_date, t.sale_date))
    return read(_work(t)) if not unsaid else next(iter(readings.values()))


def _the_tax(sold: date) -> Callable[[CapitalGainsResult], tuple]:
    """Everything a person is shown or a return is filled from, as one value that two workings can be compared by. At the slab rate it is the
    same tax whichever section put the gain there."""
    return lambda r: (r.is_long_term, None if r.is_at_slab_rate else r.section_ref, r.gain_paise, section_48_gain_paise(r, sold), r.tax_rate_percent, r.tax_liability_paise)


def _asks_transfer_expense(t: _Transfer) -> str:
    return ("What did selling it cost: the brokerage or commission, a lawyer's fee, any stamp duty the seller paid? "
            + ("S.50AA(ii)" if section_50aa_reaches(t.asset_type, t.purchase_date, t.sale_date, t.is_listed_security, t.is_zero_coupon_bond) else "S.48(i)")
            + " takes what was spent wholly and exclusively on the sale off the price. Enter 0 if nothing was spent, and leave out securities "
            "transaction tax, which is never deducted.")


def _asks_listing(t: _Transfer) -> str:
    what = "this bond or debenture" if t.asset_type in _BOND_LIKE else "this asset a security that was"
    if t.asset_type in _BOND_LIKE and t.sale_date >= SECTION_50AA_BONDS_FROM:
        why = (f"A listed one is long-term after {_LONG_TERM_MONTHS_LISTED} months (the proviso to s.2(42A)) and pays 12.5%; s.50AA makes the gain on an "
               "unlisted one sold on or after 23-07-2024 short-term however long it was held, at the slab rate.")
    elif t.asset_type in _BOND_LIKE:
        why = (f"A listed one is long-term after {_LONG_TERM_MONTHS_LISTED} months (the proviso to s.2(42A)) and its tax stops at 10% (the proviso to "
               f"s.112(1)); an unlisted one needs {long_term_threshold_months(t.asset_type, t.sale_date, False)} months and pays 20%, unless it is a "
               "notified zero coupon bond.")
    else:
        why = (f"A listed security is long-term after {_LONG_TERM_MONTHS_LISTED} months (the proviso to s.2(42A)), where another asset needs "
               f"{long_term_threshold_months(t.asset_type, t.sale_date, False)}"
               + (", and its tax on a transfer before 23-07-2024 stops at 10% without indexation (the proviso to s.112(1))."
                  if t.sale_date < FINANCE_NO2_ACT_2024 else "."))
    return f"Is {what} listed on a recognised stock exchange in India? {why}"


def _asks_zero_coupon(t: _Transfer) -> str:
    return (f"Is this a notified zero coupon bond (s.2(48))? One is long-term after {_LONG_TERM_MONTHS_LISTED} months whether or not it is listed (the "
            "proviso to s.2(42A)), and its tax on a transfer before 23-07-2024 stops at 10% of the gain without indexation (the proviso to s.112(1)).")


def _asks_fair_value(t: _Transfer) -> str:
    return (f"What was the whole holding worth on {day_text(SECTION_55_2_AC_FMV_DATE)}? It was acquired before "
            f"{day_text(SECTION_55_2_AC_ACQUIRED_BEFORE)}, so s.55(2)(ac) makes its cost the higher of what was paid and the lower of that fair market value "
            "and the sale value. Take the highest quoted price of that day, or the net asset value for an unlisted unit, for the WHOLE holding sold.")


def _asks_assessee(t: _Transfer) -> str:
    return ("Is the seller a resident individual or a HUF? On land or a building acquired before 23-07-2024 the second proviso to s.112(1)(a) lets one pay the "
            "lower of 12.5% without indexation and 20% with it. Nobody else can.")


def _asks_improvement_year(t: _Transfer) -> str:
    return ("In which financial year was each improvement made? S.48 indexes an improvement from the year it took place, and the tax with indexation is part "
            "of this answer.")


def _asks_index(t: _Transfer) -> str:
    return (f"The Cost Inflation Index for {cii_year(fy_for_date(t.sale_date))} is not held here, and the tax with indexation is part of this answer. CBDT "
            "notifies a year's index partway through it, usually around June, and its first notification can itself be provisional, as the one of April 2023 was: "
            "work this sale out once the final one is out.")


_QUESTION: dict[str, Callable[[_Transfer], str]] = {
    "transfer_expense_paise": _asks_transfer_expense, "is_listed_security": _asks_listing, "is_zero_coupon_bond": _asks_zero_coupon, "fmv_31_01_2018_paise": _asks_fair_value,
    "assessee_type": _asks_assessee, "improvements": _asks_improvement_year, "sale_index": _asks_index,
}


def _refuse_what_the_law_does_not_reach(t: _Transfer) -> None:
    if t.asset_type in _VDA_LIKE and t.sale_date < SECTION_115BBH_FROM:
        raise GainNotKnown((
            "This crypto asset was sold before 1 April 2022, and section 115BBH applies from assessment year 2023-24. The tax of the earlier year is not "
            "worked out here: compute it under the rules of that year.",), holding_months(t.purchase_date, t.sale_date))
    first, last = cii_year(fy_for_date(t.purchase_date)), fy_for_date(t.sale_date)
    for i in t.improvements:
        if i.financial_year is not None and not first <= i.financial_year <= last:
            raise ValueError(
                f"An improvement is dated {i.financial_year}. It has to fall between {first} and {last}: from the year the asset was acquired, or from 2001-02 "
                "where that is later (s.55(1)(b) counts nothing spent before 1 April 2001), to the year it was sold.")


def compute_capital_gains(
    asset_type: str,
    purchase_date: date,
    sale_date: date,
    purchase_cost_paise: int,
    sale_value_paise: int,
    improvement_cost_paise: int = 0,
    assessee_type: str = ASSESSEE_UNSPECIFIED,
    is_listed_security: Optional[bool] = None,
    fmv_31_01_2018_paise: Optional[int] = None,
    is_zero_coupon_bond: Optional[bool] = None,
    improvements: Optional[Sequence[Improvement]] = None,
    transfer_expense_paise: Optional[int] = None,
) -> CapitalGainsResult:
    """Section 45/48 gain, Section 2(42A) classification, and the applicable
    special tax rate — integer paise throughout, and every rate chosen by the
    date of TRANSFER (see the module docstring's 23-07-2024 fork).

    Raises GainNotKnown where a fact nobody has said would move any of it
    (POST-A-998). Until then the listing was taken as no, the 31-01-2018 value as
    nil, the seller as outside the 20% option, an improvement as unindexed and an
    index not yet notified as last year's, each with a sentence beside the figure;
    and what selling it cost was taken as nothing, with none.

    `improvement_cost_paise` is one improvement whose year nobody has said;
    `improvements` gives each with its year and wins over it."""
    return _settled(_Transfer(
        asset_type, purchase_date, sale_date, purchase_cost_paise, sale_value_paise,
        tuple(improvements) if improvements is not None else ((Improvement(improvement_cost_paise),) if improvement_cost_paise else ()),
        assessee_type, is_listed_security, fmv_31_01_2018_paise, is_zero_coupon_bond, transfer_expense_paise))


def _settled(t: _Transfer) -> CapitalGainsResult:
    _refuse_what_the_law_does_not_reach(t)
    _agreed(t, _the_tax(t.sale_date))
    return _work(t)


def _work(t: _Transfer) -> CapitalGainsResult:
    """One transfer worked on the facts given. Nothing outside `_agreed` and `_settled` calls it, because it reads "nobody has said" as an answer."""
    asset_type, purchase_date, sale_date = t.asset_type, t.purchase_date, t.sale_date
    grandfathered = section_55_2_ac_cost(
        asset_type=asset_type, purchase_date=purchase_date, sale_date=sale_date,
        purchase_cost_paise=t.purchase_cost_paise, sale_value_paise=t.sale_value_paise,
        fmv_31_01_2018_paise=t.fmv_31_01_2018_paise,
        is_listed_security=t.is_listed_security)
    purchase_fy = cii_year(fy_for_date(purchase_date))
    sale_fy = cii_year(fy_for_date(sale_date))
    cii_sale = t.sale_index or cii_for(sale_fy)
    index_of = lambda fy: cii_sale if fy == sale_fy else cii_for(fy)  # noqa: E731
    improvements = tuple(
        (i.financial_year, i.cost_paise, _round_paise(i.cost_paise * cii_sale, index_of(i.financial_year or sale_fy))) for i in t.improvements)
    indexed_improvement_paise = sum(indexed for _, _, indexed in improvements)
    result = _compute_capital_gains(
        t, cost_of_acquisition_paise=grandfathered.cost_paise, cii_purchase=index_of(purchase_fy), cii_sale=cii_sale,
        indexed_improvement_paise=indexed_improvement_paise)
    owned_before_2001 = _owned_before_2001_gap(asset_type, purchase_date)
    known = all(cii_is_notified(fy) for fy in (purchase_fy, sale_fy)) and all(i.financial_year or not i.cost_paise for i in t.improvements)
    result = replace(
        result,
        cost_of_acquisition_paise=grandfathered.cost_paise,
        transfer_expense_paise=None if asset_type in _VDA_LIKE else t.transfer_expense_paise,
        grandfathered_cost_is_applied=grandfathered.applied,
        gaps=(owned_before_2001,) if owned_before_2001 else (),
        caveats=grandfathered.caveats,
        grandfathering_working=grandfathered.working,
        cii_purchase=index_of(purchase_fy), cii_sale=cii_sale,
        indexed_improvement_paise=indexed_improvement_paise, improvements=improvements,
        indexed_cost_is_known=known,
    )
    unread = sorted({fy for fy in (purchase_fy, sale_fy)
                     if cii_is_notified(fy) and fy not in CII_READ_FROM_NOTIFICATION})
    if unread:
        result = replace(result, index_source_note=(
            f"The Cost Inflation Index for {' and '.join(unread)} is in this "
            f"build's table but has not been read off its CBDT notification. "
            f"Every other year's has been. "
            "Check the index against the notification before relying on the "
            "indexed figures."))
    return result


#: Said of a gain that joins the assessee's other income. Its tax is the computation's to work out.
AT_THE_SLAB_RATE = ("It is taxed at the assessee's income slab rate, together with their other income, so its tax is worked out in the computation of income "
                    "and not here.")
#: The section reference of a gain charged on the INDEXED cost with no choice, before 23-07-2024.
SECTION_112_INDEXED = "Section 112"


def _bond_before_the_fork(months: int, gain_paise: int, indexed_cost_paise: int, gain_with_indexation_paise: int, *,
                          at_ten_percent: bool, also: str = "") -> CapitalGainsResult:
    """A long-term bond or debenture transferred before 23-07-2024 (read 25-12-2026).

    A proviso to s.48 says the second proviso, which indexes, shall not apply to "a bond or debenture other than— (a) capital
    indexed bonds issued by the Government; or (b) Sovereign Gold Bond". So the 20% of s.112(1) falls on the gain without
    indexation, and the proviso to s.112(1) stops a listed one, or a zero coupon bond, at 10% of the same gain."""
    rate = 10 if at_ten_percent else 20
    tax = _round_paise(max(0, gain_paise) * rate, 100)
    which = "a listed bond or debenture, or a zero coupon bond," if at_ten_percent else "a bond or debenture that is not listed,"
    law = "10% (the proviso to Section 112(1))" if at_ten_percent else "20% (Section 112(1))"
    return CapitalGainsResult(
        months, True, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
        float(rate), None, tax, None, tax,
        "Section 112 (proviso to sub-section (1))" if at_ten_percent else "Section 112 (no indexation)",
        f"LTCG on {which} transferred before 23-07-2024: {law}, on the gain without indexation, because Section 48 gives a bond or "
        "debenture none. A capital indexed bond of the Government and a Sovereign Gold Bond are the two exceptions: for one of "
        "those, compare 20% of the gain with indexation." + also, False,
    )


def _of_the_register(row: dict) -> _Transfer:
    """The facts one row of `capital_gains` keeps. Raises KeyError, TypeError or ValueError on a row that cannot be read."""
    spent = int(row.get("improvement_cost_paise") or 0)
    kept = row.get("improvements") or ()
    return _Transfer(
        row["asset_type"], date.fromisoformat(str(row["purchase_date"])[:10]), date.fromisoformat(str(row["sale_date"])[:10]),
        int(row.get("purchase_cost_paise") or 0), int(row.get("sale_value_paise") or 0),
        tuple(Improvement(int(i["cost_paise"]), i.get("financial_year")) for i in kept) if kept else ((Improvement(spent),) if spent else ()),
        row.get("assessee_type") or ASSESSEE_UNSPECIFIED, row.get("is_listed_security"), row.get("fmv_31_01_2018_paise"), row.get("is_zero_coupon_bond"),
        row.get("transfer_expense_paise"))


def compute_register_entry(row: dict) -> CapitalGainsResult:
    """The working for one row of `capital_gains`, from the facts the row keeps. Raises KeyError, TypeError or ValueError on a row
    that cannot be read, and GainNotKnown (a ValueError) on one that waits for a fact."""
    return _settled(_of_the_register(row))


def register_entry_gain(row: dict) -> tuple[int, bool]:
    """(the gain s.48 gives, whether it is long-term) of one row. Raises like `compute_register_entry`, but only for a fact that moves one of
    the two: a seller whose status nobody has said still has a gain."""
    t = _of_the_register(row)
    _refuse_what_the_law_does_not_reach(t)
    return _agreed(t, lambda r: (section_48_gain_paise(r, t.sale_date), r.is_long_term))


def section_48_gain_paise(result: CapitalGainsResult, sale_date: date) -> int:
    """The gain s.48 gives, which is what s.54, s.54B, s.54EC and s.54F exempt from. It is taken on the s.55(2)(ac) cost where that
    applies, without an improvement for a crypto asset, and, for a long-term asset transferred before 23-07-2024 that s.48 indexed,
    on the indexed cost. From that day the 20% option for property only compares two taxes, so the gain is the plain one."""
    indexed = sale_date < FINANCE_NO2_ACT_2024 and (
        result.section_ref == SECTION_112_INDEXED or result.tax_with_indexation_paise is not None)
    return result.gain_with_indexation_paise if indexed else result.gain_paise


def _compute_capital_gains(
    t: _Transfer, *, cost_of_acquisition_paise: int, cii_purchase: int, cii_sale: int, indexed_improvement_paise: int,
) -> CapitalGainsResult:
    asset_type, purchase_date, sale_date = t.asset_type, t.purchase_date, t.sale_date
    purchase_cost_paise = t.purchase_cost_paise
    improvement_cost_paise = sum(i.cost_paise for i in t.improvements)
    assessee_type, is_listed_security, is_zero_coupon_bond = t.assessee_type, t.is_listed_security, t.is_zero_coupon_bond
    months = holding_months(purchase_date, sale_date)
    long_term = is_long_term(asset_type, purchase_date, sale_date, is_listed_security,
                             is_zero_coupon_bond)
    # Transfers on or after 23-07-2024 are governed by the Finance (No. 2)
    # Act 2024 amendments; anything earlier keeps the pre-amendment law.
    pre_2024 = sale_date < FINANCE_NO2_ACT_2024

    # Section 48 is computed on the cost of acquisition, which Section
    # 55(2)(ac) may DEEM to be something other than what was paid. The
    # substitution is resolved by the caller above so it happens once.
    # Section 115BBH(2)(a): "no deduction in respect of any expenditure (other
    # than cost of acquisition, if any)" for a virtual digital asset, so an
    # improvement cost typed against one is not taken off, and the note says so.
    is_vda = asset_type in _VDA_LIKE
    cost_paise = cost_of_acquisition_paise + (0 if is_vda else improvement_cost_paise)
    # The full value LESS what selling it cost: s.48(i), and s.50AA(ii) for the assets it reaches, whose words are the same (s.72(1)(a) and
    # C of s.76(3)'s formula in the 2025 Act). It is never indexed: the second proviso to s.48 indexes only the two costs of clause (ii).
    realised_paise = t.sale_value_paise - (0 if is_vda else t.transfer_expense_paise or 0)
    gain_paise = realised_paise - cost_paise

    # Indexation runs on the ACTUAL cost, not the Section 55(2)(ac) deemed
    # one: the substitution reaches only assets Section 112A charges, and
    # Section 112A allows no indexation at all — so the two never meet, and
    # taking the deemed cost here would put a figure on the indexed line of a
    # transfer whose indexed line is never read.
    indexed_cost_paise = _round_paise(purchase_cost_paise * cii_sale, cii_purchase) + indexed_improvement_paise
    gain_with_indexation_paise = realised_paise - indexed_cost_paise


    # Section 111A/112A — listed equity / equity-oriented mutual funds.
    #
    # Both sections require securities transaction tax to have been paid on
    # the transfer (and, for 112A, on the acquisition too, subject to the
    # notified exceptions). The asset type says so: the screen offers these as
    # "STT paid", and a listed share sold without it is an "other" asset that
    # is listed, which s.112 and the slab rate reach. Likewise Section 112A itself only runs from
    # 01-04-2018; a listed-equity LTCG on a transfer before that date was
    # exempt under the then Section 10(38), which this module does not
    # model. No such transfer can arise in a filable return today.
    if asset_type in _EQUITY_LIKE:
        if not long_term:
            # Section 111A: 15% before 23-07-2024, 20% from that date
            # (Finance (No. 2) Act 2024).
            rate = 15.0 if pre_2024 else 20.0
            rate_bps = 1500 if pre_2024 else 2000
            taxable = max(0, gain_paise)
            tax = _round_paise(taxable * rate_bps, 10000)
            return CapitalGainsResult(
                months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
                rate, None, tax, None, tax, "Section 111A",
                f"STCG on listed equity/equity MF: {rate:g}% "
                + ("(pre-23-07-2024 rate)." if pre_2024
                   else "(Finance (No. 2) Act 2024, transfers from 23-07-2024)."),
                False,
            )
        # Section 112A: 10% before 23-07-2024 and 12.5% from that date, over
        # ₹1,25,000 for any transfer in FY 2024-25 or later (₹1,00,000 for an
        # earlier year; see the constants) — on the gain computed above, which for a
        # holding acquired before 01-02-2018 is measured against the Section
        # 55(2)(ac) GRANDFATHERED cost where the caller supplied a 31-01-2018
        # fair market value (asked for wherever it changes the answer). See
        # `section_55_2_ac_cost`.
        #
        # Both ceilings are ANNUAL — Section 112A(2) exempts the first slice
        # of the assessee's aggregate 112A gain for the year, not of each
        # transfer. This function computes ONE transfer, so a caller that
        # sums several transfers' tax_liability_paise will have applied the
        # exemption once per transfer. That is why the return-level engine
        # (itr_engine.py) takes the year's aggregate 112A gain as a single
        # figure and applies the exemption to it exactly once.
        exemption = (_LTCG_112A_EXEMPTION_PRE_2024_PAISE if sale_date < _LTCG_112A_EXEMPTION_125K_FROM
                     else _LTCG_112A_EXEMPTION_PAISE)
        rate = 10.0 if pre_2024 else 12.5
        rate_bps = 1000 if pre_2024 else 1250
        taxable = max(0, gain_paise - exemption)
        tax = _round_paise(taxable * rate_bps, 10000)
        return CapitalGainsResult(
            months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
            rate, None, tax, None, tax, "Section 112A",
            f"LTCG on listed equity/equity MF: {rate:g}% on gains exceeding "
            f"{rupee_whole_text(exemption)} "
            + ("(pre-23-07-2024 rate and exemption)." if pre_2024
               else "(Finance (No. 2) Act 2024, transfers from 23-07-2024)."),
            False,
        )

    # Section 50AA — debt mutual funds (Finance Act 2023): the gain is
    # DEEMED short-term however long the unit was held, so it is always
    # taxed at the assessee's own slab rate, which no transfer can know, so
    # the gain is given and its tax is not.
    #
    # The section reaches only a unit "acquired on or after the 1st day of
    # April, 2023". A unit bought before that date is an ordinary capital
    # asset — it falls through to the Section 2(42A)/112 treatment below,
    # which for a transfer before 23-07-2024 means a 36-month holding
    # threshold and 20% with indexation if long-term. Applying Section 50AA
    # to every debt-MF row regardless of when it was bought charged slab
    # rate on gains the section does not reach, including on transfers made
    # before the section commenced at all.
    # From 23-07-2024 it reaches an unlisted bond or debenture as well.
    if section_50aa_reaches(asset_type, purchase_date, sale_date, is_listed_security,
                            is_zero_coupon_bond):
        if asset_type in _DEBT_MF_LIKE:
            reached = ("Debt MF (acquired on or after 1 Apr 2023): the gain is short-term however "
                       "long the unit was held. " + _specified_fund_test(sale_date))
        else:
            reached = ("Unlisted bond or debenture transferred on or after 23-07-2024: the gain is "
                       "short-term however long it was held.")
        return CapitalGainsResult(
            months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
            None, None, None, None, None,
            "Section 50AA (Finance Act 2023)" if asset_type in _DEBT_MF_LIKE
            else "Section 50AA (Finance (No. 2) Act 2024)",
            f"{reached} {AT_THE_SLAB_RATE}", True,
        )

    # Section 115BBH — VDA/cryptocurrency: flat 30%, regardless of holding
    # period (STCG/LTCG classification is computed above only for display).
    # The section runs from AY 2023-24 (transfers from 01-04-2022); an
    # earlier transfer has no figure (`_refuse_what_the_law_does_not_reach`).
    if is_vda:
        rate = 30.0
        taxable = max(0, gain_paise)
        tax = _round_paise(taxable * 30, 100)
        return CapitalGainsResult(
            months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
            rate, None, tax, None, tax, "Section 115BBH",
            "VDA/cryptocurrency: 30% flat regardless of holding period. The 1% TDS of section 194S "
            "(section 393(1) of the 2025 Act from FY 2026-27) is deducted by the payer where the year's "
            "consideration passes its limit, and is a credit against this tax, not a second tax."
            + (" Only the cost of acquisition is allowed (section 115BBH(2)(a)), so "
               + " and ".join(w for w, typed in (("the improvement cost", improvement_cost_paise), ("what selling it cost", t.transfer_expense_paise)) if typed)
               + " was not taken off." if improvement_cost_paise or t.transfer_expense_paise else "")
            + (" This is a loss: it is not set off against any income and is not carried forward "
               "(section 115BBH(2)(b); section 194 of the 2025 Act from FY 2026-27)." if gain_paise < 0 else ""), False,
        )

    # Section 112 — every other asset (immovable property, unlisted shares,
    # bonds, gold, "other", and a pre-01-04-2023 debt MF unit). STCG is at the
    # slab rate; LTCG depends on the date of transfer.
    debt_mf_note = (
        " This unit was acquired before 1 Apr 2023, so Section 50AA does not reach it."
        if asset_type in _DEBT_MF_LIKE else
        " If this is a market linked debenture, Section 50AA makes the gain short-term at the "
        "slab rate however long it was held."
        if asset_type in _BOND_LIKE and long_term and sale_date >= SECTION_50AA_FROM else ""
    )

    if not long_term:
        return CapitalGainsResult(
            months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
            None, None, None, None, None, "Section 48",
            "STCG on this asset. " + AT_THE_SLAB_RATE + debt_mf_note, True,
        )

    if pre_2024:
        # Section 112(1) read with the second proviso to Section 48: before
        # 23-07-2024 a long-term gain on a non-equity asset was charged at
        # 20% on the INDEXED cost.
        #
        # THE PROVISO TO SECTION 112(1), read 15-12-2026 from the stored s.112
        # (POST-A-719): where the transfer "takes place before the 23rd day of
        # July, 2024, being listed securities (other than a unit) or zero
        # coupon bond", tax above "ten per cent of the amount of capital gains
        # before giving effect to the provisions of the second proviso to
        # section 48" is ignored. It is a proviso to the whole sub-section, so
        # it reaches every assessee, and its ten per cent is on the gain
        # WITHOUT indexation. So such an asset pays the lower of the two. A
        # unit is excluded by the proviso's own words; a listed unit that is
        # not an equity-fund unit stays on 20% with indexation.
        zero_coupon = is_zero_coupon_bond is True and asset_type in _ZERO_COUPON_COUNTS
        if asset_type in _BOND_LIKE or zero_coupon:
            return _bond_before_the_fork(
                months, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
                at_ten_percent=is_listed_security is True or zero_coupon,
                also=debt_mf_note)
        taxable_indexed = max(0, gain_with_indexation_paise)
        tax_indexed = _round_paise(taxable_indexed * 20, 100)
        capped = (is_listed_security is True and asset_type in _LISTING_IS_ASKED
                  and asset_type not in _DEBT_MF_LIKE)
        if capped:
            tax_ten = _round_paise(max(0, gain_paise) * 10, 100)
            final_tax = min(tax_ten, tax_indexed)
            return CapitalGainsResult(
                months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
                10.0, 20.0, tax_ten, tax_indexed, final_tax, "Section 112 (proviso to sub-section (1))",
                "LTCG on a listed security (other than a unit) transferred "
                "before 23-07-2024: 20% with indexation or 10% without, whichever is lower "
                "(the proviso to Section 112(1))." + debt_mf_note, False,
            )
        return CapitalGainsResult(
            months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
            20.0, None, tax_indexed, None, tax_indexed, SECTION_112_INDEXED,
            "LTCG on this asset transferred before 23-07-2024: 20% WITH indexation "
            "(Section 112(1) with the 2nd proviso to Section 48) — indexation is mandatory "
            "here, not a choice." + debt_mf_note, False,
        )

    # From 23-07-2024: 12.5% flat, and the second proviso to Section 48 no
    # longer gives indexation at all — EXCEPT under the second proviso to
    # clause (a) of Section 112(1), the grandfather clause for land or building acquired
    # before 23-07-2024 held by a resident individual or HUF, whose tax is
    # capped at 20% computed with indexation.
    taxable_flat = max(0, gain_paise)
    tax_flat = _round_paise(taxable_flat * 125, 1000)  # 12.5%, no indexation

    grandfatherable = asset_type in _PROPERTY_LIKE and purchase_date < FINANCE_NO2_ACT_2024
    if grandfatherable:
        on_index: Optional[int] = _round_paise(max(0, gain_with_indexation_paise) * 20, 100)  # 20%, with indexation
        indexed_rate: Optional[float] = 20.0
        if assessee_type == ASSESSEE_RESIDENT_INDIVIDUAL_HUF:
            final_tax = min(tax_flat, on_index or 0)
            note = (
                "LTCG on immovable property acquired before 23-07-2024: 12.5% without "
                "indexation OR 20% with indexation (second proviso to Section 112(1)(a), "
                "resident individual/HUF) — whichever is lower."
            )
        else:
            # A company, an LLP, a firm or a non-resident is outside the
            # proviso. An assessee whose status nobody has stated comes here
            # only where the option would not have charged less.
            final_tax, on_index, indexed_rate = tax_flat, None, None
            note = "LTCG on immovable property: 12.5% without indexation. " + (
                "The 20%-with-indexation option (second proviso to Section 112(1)(a)) is open only to a resident individual or HUF."
                if assessee_type == ASSESSEE_OTHER else
                "The 20%-with-indexation option of a resident individual or HUF (second proviso to Section 112(1)(a)) would not charge less.")
        return CapitalGainsResult(
            months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
            12.5, indexed_rate, tax_flat, on_index, final_tax, "Section 112 (Finance (No. 2) Act 2024)",
            note, False,
        )

    return CapitalGainsResult(
        months, long_term, gain_paise, indexed_cost_paise, gain_with_indexation_paise,
        12.5, None, tax_flat, None, tax_flat, "Section 112 (Finance (No. 2) Act 2024)",
        "LTCG on this asset: 12.5% without indexation (transfers from 23-07-2024) — no "
        "indexation choice for this asset type." + debt_mf_note, False,
    )
