"""Bringing a client's fixed-asset register over, asset by asset, with the
depreciation each already carries (accounting-18).

Companies Act 2013 Schedule II and AS 10 / Ind AS 16 — an asset is carried at its
cost less the depreciation accumulated on it, and a migrated client's assets are
part-way through their lives. CGST Act s.7 — bringing a balance forward is not a
supply, so nothing here computes or declares any tax.

WHAT WAS MISSING
    The register could take an asset one way: `POST /api/fixed-assets`, which
    starts accumulated depreciation at nil and posts a fresh acquisition journal.
    A client arriving from Tally has a hundred assets at some position of their
    own, and the only routes to it were to let the runner charge every month since
    the purchase date on top of the balance the opening trial balance already
    carries, or to start the first posting late. Neither STATES where the asset
    stands, and `accumulated_depreciation_paise` has no writable door at all.

WHAT THIS MODULE DECIDES, AND WHAT IT DOES NOT
    Rows in, a verdict per asset out: no database handle, no clock (the caller
    passes `today`), no fetching. For every row it says whether the asset is NEW,
    ALREADY RECORDED (a re-upload) or REJECTED, and a rejected row carries EVERY
    problem it has — a file corrected one error at a time is a file uploaded
    nineteen times.

    The row is judged by the SAME rules the single form applies, not a looser set
    for a bulk door: the category must be one Schedule II Part C prescribes, a
    category with no prescribed life needs a rate or a life stated (the sentence
    is `schedule_ii.no_statutory_basis`, shared with `create_asset`), the code is
    judged by `asset_code.problem_with`, and then `integrity.register_findings` is
    asked of the finished row — "validate the register-integrity rules before
    saving" is that call, literally, so what a CA is told here is what
    `GET /register-integrity` would say after.

THE POSITION IS A MONTH END, AND INSIDE A YEAR IT NEEDS THE YEAR'S OPENING TOO (POST-B-219)
    Depreciation is charged one financial year at a time: a reducing balance is
    ONE annual figure computed from the year's OPENING written-down value, each
    month taking its share of it (`_annual_depreciation_for_period`). An asset stated as at
    30 September carries six months of that year's charge inside its accumulated
    figure, so the file also states what had accumulated when the year opened, and
    the rest of the year is charged off that. Without it the next month's charge
    would be computed off the wrong base for the rest of the year, so a row that
    does not give it is refused. A 31 March position needs no such figure, because
    the next financial year's opening IS the stated one. An asset bought inside the
    position's year had nothing accumulated when it opened, which is a fact and not
    a figure to ask for. A date that is not a month end is refused: the register
    charges whole months.

THE INPUT CREDIT ON THE PURCHASE IS CARRIED, NOT ASSUMED (POST-B-226)
    CGST Act s.18(6) charges a sale of capital goods the credit taken less a
    percentage a quarter, where that is more than the tax on the price, and Rule 43
    spreads the credit on a common capital good over sixty months. Both read the
    tax on the purchase and whether credit was taken, which an asset brought over
    did not carry, so both named the gap. The file may now give them. No return
    takes the credit again: GSTR-3B Table 4(A) reads the ledger and this register
    posts nothing.

IT POSTS NO JOURNAL, AND NAMES THAT
    migration 391's decision for assets. The ledger's Fixed Assets and
    Accumulated Depreciation balances arrive through the opening balances or an
    imported trial balance, and this register is their asset-by-asset breakup.
    An acquisition posted per asset as well would open the same position twice.
    The summary says so on every answer rather than letting a quiet success read
    as "the balance sheet now carries these", and the CA compares the totals it
    reports with the ledger.

WHAT IS REFUSED RATHER THAN GUESSED
    * A blank accumulated depreciation. Nil is a real answer and is TYPED; a blank
      is the column header that did not match, which would otherwise arrive as a
      hundred assets that have never been depreciated and be charged from scratch.
    * A blank method. It decides every later charge.
    * A put-to-use date is never taken from the purchase date (IT Act s.32(1),
      second proviso) — absent stays absent and is NAMED in the summary.
    * Nothing is overwritten. A code already on the register is skipped when it is
      the same opening asset and refused, naming the difference, when it is not.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Iterable, Optional

from core.ist_clock import ist_fy_label
from domain.day_text import day_text
from domain.fixed_assets import asset_code as asset_code_rule
from domain.fixed_assets import integrity as fa_integrity
from domain.fixed_assets import schedule_ii
from domain.income_tax import block_names
from domain.money_sentence import rupee_text
from domain.spreadsheet_cells import fold_name, parse_cell_date, why_not_a_date

NEW = "new"
ALREADY_RECORDED = "already_recorded"
REJECTED = "rejected"

#: One import is judged whole and written in chunks, and no journal is posted, so
#: this is not about a request outliving its caller — it is a bound on what a
#: single upload may ask the server to hold. A client with more assets than this
#: splits the file by class; a re-upload skips what is already in.
MAX_ROWS = 2000

#: What every answer says about the ledger, once, by the module that decides it.
NOTHING_IS_POSTED = (
    "Nothing was posted to the ledger. These assets are the asset-by-asset "
    "breakup of the Fixed Assets and Accumulated Depreciation balances the "
    "opening balances or an imported trial balance carry — compare the totals "
    "below with those two figures as at the position date. Posting an acquisition "
    "for each asset as well would count the same cost twice.")

_METHODS = {
    "wdv": "WDV", "written down value": "WDV", "written-down value": "WDV",
    "reducing balance": "WDV",
    "sl": "SL", "slm": "SL", "straight line": "SL", "straight-line": "SL",
    "straight line method": "SL",
}

_LIFE = re.compile(r"\d{1,3}")
_RATE = re.compile(r"\d{1,3}(?:\.\d{1,2})?")

_CATEGORY_BY_FOLDED = {fold_name(c): c for c in schedule_ii.CATEGORIES}


def _r(paise: int) -> str:
    return rupee_text(paise)


# ── the position date ────────────────────────────────────────────────────────

def position_problem(text: Optional[str], today: date) -> tuple[Optional[date], Optional[str]]:
    """The date the register is stated AS AT, or the sentence that says why not.

    Request-level, not per row: one position for the whole file, the way a trial
    balance has one date, and a file that mixed several would make "the next run
    starts from each asset's stated position" a different month for each asset.
    """
    raw = (text or "").strip()
    d = parse_cell_date(raw)
    if d is None:
        if not raw:
            return None, "The position date is blank — the date the accumulated depreciation is stated as at."
        return None, (f"The position date \"{raw}\" is not a date — {why_not_a_date(raw)}.")
    if d.day != calendar.monthrange(d.year, d.month)[1]:
        return None, (
            f"The position date must be the last day of a month: {day_text(d)} is not. "
            "Depreciation is charged a month at a time, so the register is stated as at a "
            "month end and the runner charges the months after it.")
    if d > today:
        return None, (f"The position date {day_text(d)} is in the future — an accumulated "
                      "depreciation can only be stated as at a date that has passed.")
    return d, None


def year_of(as_at: date) -> tuple[str, date]:
    """(the financial year the position falls in, the day it opened). April to March."""
    return ist_fy_label(as_at), date(as_at.year if as_at.month >= 4 else as_at.year - 1, 4, 1)


def inside_a_year(as_at: date) -> bool:
    """Whether the position leaves part of its own year to charge: any month end but 31 March."""
    return as_at.month != 3


def next_depreciation_month(as_at: date) -> str:
    """The month the next depreciation run starts at: the one after the position."""
    y, m = as_at.year, as_at.month + 1
    if m > 12:
        y, m = y + 1, 1
    return f"{y:04d}-{m:02d}"


# ── what a row is ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ImportRow:
    """One spreadsheet row, as typed.

    Dates, text and the two rate-like cells (life, rate) are TEXT: reading them is
    this module's rule, and a browser that did it would be a second
    implementation. Money is paise — `None` where the browser could not read the
    cell as an amount, so the row still arrives and is refused BY NUMBER instead
    of being dropped on the way and missing from the report.
    """
    row: int
    asset_code: str = ""
    asset_name: str = ""
    asset_category: str = ""
    purchase_date: str = ""
    put_to_use_date: str = ""
    cost_paise: Optional[int] = None
    accumulated_depreciation_paise: Optional[int] = None
    salvage_value_paise: Optional[int] = 0
    depreciation_method: str = ""
    useful_life_years: str = ""
    wdv_rate_percent: str = ""
    it_block_key: str = ""
    location: str = ""
    notes: str = ""
    #: What had accumulated when the position's year opened; asked for only where the position is inside a year.
    year_opening_accumulated_paise: Optional[int] = None
    #: The tax on the purchase, and whether input credit was taken on it, as typed ("Yes" / "No"). Nothing given is "not recorded".
    igst_paise: Optional[int] = 0
    cgst_paise: Optional[int] = 0
    sgst_paise: Optional[int] = 0
    credit_taken: str = ""


@dataclass(frozen=True)
class PlannedAsset:
    """The values of a `fixed_assets` row for an asset brought over.

    Written out as fields rather than a dict, and `as_row` is the DEFINITION of
    the columns: the service writes them literally (so the schema scanners can
    read the insert) and a test asserts its keys are exactly these.
    """
    asset_code: str
    asset_name: str
    asset_category: str
    purchase_date: str
    purchase_cost_paise: int
    salvage_value_paise: int
    accumulated_depreciation_paise: int
    depreciation_method: str
    useful_life_years: Optional[int]
    wdv_rate_percent: Optional[float]
    opening_position_date: str
    put_to_use_date: Optional[str] = None
    it_block_key: Optional[str] = None
    location: Optional[str] = None
    notes: Optional[str] = None
    #: The position's year and what had accumulated when it opened (migration 239's columns), both None for a 31 March position.
    depreciation_fy: Optional[str] = None
    depreciation_fy_start_accum_paise: Optional[int] = None
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    itc_eligible: Optional[bool] = None

    @property
    def current_wdv_paise(self) -> int:
        return self.purchase_cost_paise - self.accumulated_depreciation_paise

    def as_row(self) -> dict:
        return {
            "asset_code": self.asset_code,
            "asset_name": self.asset_name,
            "asset_category": self.asset_category,
            "purchase_date": self.purchase_date,
            "purchase_cost_paise": self.purchase_cost_paise,
            "salvage_value_paise": self.salvage_value_paise,
            "useful_life_years": self.useful_life_years,
            "depreciation_method": self.depreciation_method,
            "wdv_rate_percent": self.wdv_rate_percent,
            "accumulated_depreciation_paise": self.accumulated_depreciation_paise,
            "current_wdv_paise": self.current_wdv_paise,
            # "Posted through" the position date is what makes the next run start
            # the month after it and never the purchase month — and what lets a
            # skipped month be refused by name rather than silently charged.
            "depreciation_posted_through": self.opening_position_date,
            "opening_position_date": self.opening_position_date,
            "put_to_use_date": self.put_to_use_date,
            "it_block_key": self.it_block_key,
            "location": self.location,
            "notes": self.notes,
            "depreciation_fy": self.depreciation_fy,
            "depreciation_fy_start_accum_paise": self.depreciation_fy_start_accum_paise,
            # The same figure, kept as stated: the one above moves on when the next year is posted (migration 865).
            "opening_year_accumulated_paise": self.depreciation_fy_start_accum_paise,
            "igst_paise": self.igst_paise,
            "cgst_paise": self.cgst_paise,
            "sgst_paise": self.sgst_paise,
            "itc_eligible": self.itc_eligible,
        }

    def register_row(self) -> dict:
        """The row as `register_findings` reads it — the stored shape plus what
        a freshly read asset carries (`is_disposed`, no journal, no bill)."""
        return {**self.as_row(), "id": None, "is_disposed": False,
                "journal_entry_id": None, "purchase_bill_id": None,
                "acquisition_mode": None}


@dataclass(frozen=True)
class AssetVerdict:
    row: int
    asset_code: str
    status: str
    problems: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    planned: Optional[PlannedAsset] = None
    existing_id: Optional[str] = None

    @property
    def sentence(self) -> str:
        return " ".join(self.problems)


def _text(v) -> str:
    return (v if isinstance(v, str) else ("" if v is None else str(v))).strip()


def _nothing(v: Optional[str]) -> Optional[str]:
    t = _text(v)
    return t or None


def _read_method(raw: str) -> tuple[Optional[str], Optional[str]]:
    t = fold_name(raw)
    if not t:
        return None, ("The depreciation method is blank. It decides every later "
                      "charge, so it is stated rather than assumed — WDV or SL.")
    got = _METHODS.get(t)
    if got is None:
        return None, f"\"{_text(raw)}\" is not a depreciation method — WDV or SL."
    return got, None


def _read_life(raw: str) -> tuple[Optional[int], Optional[str]]:
    t = _text(raw)
    if not t:
        return None, None
    if not _LIFE.fullmatch(t) or not 1 <= int(t) <= 100:
        return None, (f"The useful life \"{t}\" is not a whole number of years between "
                      "1 and 100.")
    return int(t), None


def _read_rate(raw: str) -> tuple[Optional[Decimal], Optional[str]]:
    t = _text(raw).rstrip("%").strip()
    if not t:
        return None, None
    if not _RATE.fullmatch(t):
        return None, (f"The WDV rate \"{_text(raw)}\" is not a percentage with at most "
                      "two decimals, e.g. 15 or 13.91.")
    try:
        d = Decimal(t)
    except InvalidOperation:                      # pragma: no cover — regex-guarded
        return None, f"The WDV rate \"{_text(raw)}\" is not a number."
    if d > 100:
        return None, f"The WDV rate {d}% is more than 100%."
    return d, None


def _read_money(label: str, v: Optional[int]) -> tuple[Optional[int], Optional[str]]:
    if v is None:
        return None, f"The {label} is not an amount."
    if v < 0:
        return None, f"The {label} cannot be negative."
    return v, None


_YES_NO = {"yes": True, "y": True, "true": True, "no": False, "n": False, "false": False}


def credit_problem(tax_paise: int, credit_taken: Optional[bool]) -> Optional[str]:
    """Why a recorded tax and the answer about its credit do not go together, or None. Asked by this import and by the correction of an
    asset already brought over, so both doors say the same thing."""
    if tax_paise and credit_taken is None:
        return ("Tax on the purchase is given without saying whether input credit was taken on it. Section 18(6) and Rule 43 turn on "
                "that, so it is stated: Yes, or No where section 17(5) blocked it and the tax is in the cost.")
    if credit_taken and not tax_paise:
        return "Input credit is said to have been taken, but no CGST, SGST or IGST on the purchase is given."
    return None


def _read_credit(r: ImportRow) -> tuple[tuple[int, int, int], Optional[bool], list[str]]:
    """((IGST, CGST, SGST), was credit taken, problems) of one row."""
    problems: list[str] = []
    tax: list[int] = []
    for label, given in (("IGST", r.igst_paise), ("CGST", r.cgst_paise), ("SGST", r.sgst_paise)):
        amount, why = _read_money(f"{label} on the purchase", given)
        tax.append(amount or 0)
        if why:
            problems.append(why)
    typed = _text(r.credit_taken)
    taken = _YES_NO.get(fold_name(typed)) if typed else None
    if typed and taken is None:
        problems.append(f"\"{typed}\" does not say whether input credit was taken: Yes or No.")
    elif not problems:
        why = credit_problem(sum(tax), taken)
        if why:
            problems.append(why)
    return (tax[0], tax[1], tax[2]), taken, problems


def _read_year_opening(r: ImportRow, as_at: date, bought: Optional[date], accum: Optional[int],
                       category: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    """What the asset had accumulated when the position's year opened, for a position inside a year; None for a 31 March one."""
    if not inside_a_year(as_at):
        return None, None
    fy, opened = year_of(as_at)
    given = r.year_opening_accumulated_paise
    if category in schedule_ii.NOT_DEPRECIABLE or (bought is not None and bought >= opened):
        if given:
            return None, (f"The accumulated depreciation at {day_text(opened)} is {_r(given)}, but "
                          + (f"{category} is not depreciated (AS 10 paragraph 60)." if category in schedule_ii.NOT_DEPRECIABLE else "the asset was bought after that day."))
        return 0, None
    if given is None:
        return None, (f"The accumulated depreciation at {day_text(opened)} is blank or not an amount. The position is inside FY {fy}, and the "
                      "rest of that year is charged from what the asset stood at when the year opened. Write 0 if nothing had accumulated.")
    if given < 0:
        return None, f"The accumulated depreciation at {day_text(opened)} cannot be negative."
    if accum is not None and given > accum:
        return None, (f"The accumulated depreciation at {day_text(opened)} ({_r(given)}) is more than at {day_text(as_at)} ({_r(accum)}). It "
                      "only grows, so one of the two is wrong.")
    return given, None


def _read_dates(r: ImportRow, as_at: date) -> tuple[Optional[date], Optional[date], list[str]]:
    """(bought, put to use, problems) of one row."""
    problems: list[str] = []
    bought = parse_cell_date(_text(r.purchase_date))
    if bought is None:
        given = _text(r.purchase_date)
        problems.append(f"The purchase date \"{given}\" is not a date — {why_not_a_date(given)}." if given else "The purchase date is blank.")
    elif bought > as_at:
        problems.append(
            f"Bought on {day_text(bought)}, after the position date {day_text(as_at)}. "
            "An asset acquired after the position is an addition, not an opening "
            "balance — add it with Add Asset so its acquisition is posted.")
    put_to_use = None
    if _text(r.put_to_use_date):
        put_to_use = parse_cell_date(_text(r.put_to_use_date))
        if put_to_use is None:
            problems.append(f"The put-to-use date \"{_text(r.put_to_use_date)}\" is not a date — {why_not_a_date(_text(r.put_to_use_date))}.")
        elif bought is not None and put_to_use < bought:
            problems.append(f"Put to use on {day_text(put_to_use)}, before it was bought on {day_text(bought)}.")
    return bought, put_to_use, problems


@dataclass(frozen=True)
class _Extras:
    """What a row says beyond the asset's own figures, already judged."""
    year_opening: Optional[int]
    tax: tuple[int, int, int]           # IGST, CGST, SGST
    credit_taken: Optional[bool]
    block: Optional[str]
    problems: list[str]


def _read_extras(r: ImportRow, as_at: date, bought: Optional[date], accum: Optional[int], category: Optional[str],
                 held_blocks: tuple[str, ...]) -> _Extras:
    """The year's opening for a position inside a year, the input credit on the purchase, and the Income-tax block."""
    year_opening, no_opening = _read_year_opening(r, as_at, bought, accum, category)
    tax, credit_taken, credit_problems = _read_credit(r)
    block, no_block = block_names.settle(r.it_block_key, held_blocks)
    return _Extras(year_opening, tax, credit_taken, block, [w for w in (no_opening, *credit_problems, no_block) if w])


def plan(rows: Iterable[ImportRow], existing_by_code: dict[str, dict],
         *, as_at: date, held_blocks: Iterable[str] = ()) -> list[AssetVerdict]:
    """What each asset is, in file order. `held_blocks` are the Income-tax block names the client's blocks and assets already carry.

    `existing_by_code` — casefolded asset code → the register row holding it,
    INCLUDING a soft-deleted one (migration 351's unique index covers it, so a
    deleted asset still owns its code): `id`, `asset_name`, `asset_category`,
    `purchase_date`, `purchase_cost_paise`, `opening_position_date`, `deleted_at`.
    """
    position = as_at.isoformat()
    held_blocks = tuple(held_blocks)
    out: list[AssetVerdict] = []
    first_row_of: dict[str, int] = {}

    for r in rows:
        problems: list[str] = []
        warnings: list[str] = []
        code = _text(r.asset_code)
        key = code.casefold()

        # ── identity ──────────────────────────────────────────────────────
        if not code:
            problems.append(
                "The asset code is blank. It is the asset's identity — the number on "
                "the machine, what every depreciation entry is referenced by and what "
                "lets uploading the same file again recognise an asset already in.")
        else:
            why = asset_code_rule.problem_with(code)
            if why:
                problems.append(why)
            elif key in first_row_of:
                problems.append(
                    f"The asset code \"{code}\" is also on row {first_row_of[key]} of this "
                    "file. Two assets cannot share one code.")
            else:
                first_row_of[key] = r.row
        name = _text(r.asset_name)
        if not name:
            problems.append("The asset name is blank.")

        # ── category ──────────────────────────────────────────────────────
        category = _CATEGORY_BY_FOLDED.get(fold_name(r.asset_category))
        if category is None:
            given = _text(r.asset_category)
            problems.append(
                (f"\"{given}\" is not an asset category this register holds. " if given
                 else "The asset category is blank. ")
                + "Use one of: " + ", ".join(schedule_ii.CATEGORIES) + ".")

        # ── dates ─────────────────────────────────────────────────────────
        bought, put_to_use, wrong_dates = _read_dates(r, as_at)
        problems.extend(wrong_dates)

        # ── money ─────────────────────────────────────────────────────────
        cost, why = _read_money("cost", r.cost_paise)
        if why:
            problems.append(why)
        elif cost == 0:
            problems.append("The cost is nil — an asset carried at nothing is not an asset "
                            "to put on the register.")
            cost = None
        accum, why = _read_money("accumulated depreciation", r.accumulated_depreciation_paise)
        if why:
            problems.append(why)
        salvage, why = _read_money("salvage value", r.salvage_value_paise)
        if why:
            problems.append(why)

        if cost is not None and salvage is not None and salvage >= cost:
            problems.append(f"The salvage value {_r(salvage)} is not below the cost {_r(cost)}.")
            salvage = None
        if cost is not None and accum is not None:
            if accum > cost:
                problems.append(
                    f"The accumulated depreciation {_r(accum)} is more than the cost "
                    f"{_r(cost)} — an asset cannot be written down below nothing.")
            elif salvage is not None and accum > cost - salvage:
                problems.append(
                    f"The accumulated depreciation {_r(accum)} takes the asset below its "
                    f"salvage value ({_r(salvage)} of {_r(cost)}). Depreciation stops at the "
                    "salvage value, so this position cannot be real — check the figures, or "
                    "the salvage value.")
        if category in schedule_ii.NOT_DEPRECIABLE and accum:
            problems.append(f"{category} is not depreciated (AS 10 paragraph 60, which excepts a quarry or a landfill site; "
                            "Schedule II lists no useful life for land) — its accumulated depreciation is nil.")

        extras = _read_extras(r, as_at, bought, accum, category, held_blocks)
        problems.extend(extras.problems)

        # ── method, life and rate: the same basis create_asset resolves ───
        # Land is never depreciated whichever method the row carries, so a blank
        # here decides nothing and is not an invented answer: the column's own
        # default, exactly as the single form stores it.
        land_said_nothing = category in schedule_ii.NOT_DEPRECIABLE and not _text(r.depreciation_method)
        method, why = ("WDV", None) if land_said_nothing else _read_method(r.depreciation_method)
        if why:
            problems.append(why)
        life, why = _read_life(r.useful_life_years)
        if why:
            problems.append(why)
        rate, why = _read_rate(r.wdv_rate_percent)
        if why:
            problems.append(why)

        life_stored: Optional[int] = life
        rate_stored: Optional[Decimal] = rate
        # Only once every fact the basis is resolved FROM is readable: a second
        # sentence about a missing rate would repeat the real problem.
        if category is not None and method is not None and not problems:
            default = schedule_ii.default_class(category)
            # `is not None`, never `or`: an explicit 0.00 is a real answer. The
            # life uses `or` — a life of 0 is refused above, so the only falsy
            # value left is "not stated" (create_asset's own comment).
            rate_stored = rate if rate is not None else default["wdv_rate_percent"]
            life_stored = life or default["useful_life_years"]
            if category not in schedule_ii.NOT_DEPRECIABLE:
                if method == "WDV" and rate_stored is None:
                    problems.append(schedule_ii.no_statutory_basis(category, "WDV"))
                if method == "SL" and not life_stored:
                    problems.append(schedule_ii.no_statutory_basis(category, "SL"))

        # ── the finished row, through the register-integrity rules ────────
        planned: Optional[PlannedAsset] = None
        if (not problems and category is not None and bought is not None and cost is not None and salvage is not None
                and accum is not None and method is not None):          # no problem was found, so all of them were read
            planned = PlannedAsset(
                asset_code=code, asset_name=name, asset_category=category,
                purchase_date=bought.isoformat(), purchase_cost_paise=cost,
                salvage_value_paise=salvage, accumulated_depreciation_paise=accum,
                depreciation_method=method, useful_life_years=life_stored,
                wdv_rate_percent=None if rate_stored is None else float(rate_stored),
                opening_position_date=position,
                put_to_use_date=put_to_use.isoformat() if put_to_use else None,
                it_block_key=extras.block,
                location=_nothing(r.location), notes=_nothing(r.notes),
                depreciation_fy=year_of(as_at)[0] if inside_a_year(as_at) else None,
                depreciation_fy_start_accum_paise=extras.year_opening,
                igst_paise=extras.tax[0], cgst_paise=extras.tax[1], sgst_paise=extras.tax[2], itc_eligible=extras.credit_taken)
            for f in fa_integrity.register_findings([planned.register_row()], set()):
                if f.get("kind") == "wdv_asset_has_no_stopping_point":
                    problems.append(f["what_it_means"])
                else:
                    # A departure from Schedule II is ALLOWED (Part A) and must be
                    # disclosed, so it is reported beside the row and never blocks
                    # it — and any kind a later change adds is shown rather than
                    # swallowed.
                    warnings.append(f.get("what_it_means") or f.get("kind", ""))
            if (method == "WDV" and rate is not None and 0 < rate < 1
                    and category not in schedule_ii.NOT_DEPRECIABLE):
                warnings.append(
                    f"A WDV rate of {rate}% is unusual. A spreadsheet percentage cell that "
                    "shows 15% holds 0.15, and is read as a rate of 0.15% — check it is "
                    "not that.")

        # ── is it already on the register? ────────────────────────────────
        existing_id = None
        if not problems and planned is not None:
            held = existing_by_code.get(key)
            if held is not None:
                existing_id = held.get("id")
                differs = _how_it_differs(held, planned)
                if held.get("deleted_at"):
                    problems.append(
                        f"The code \"{code}\" belongs to an asset that was deleted. A "
                        "deleted asset keeps its code for good, because every journal "
                        "reference is built from it — use another code.")
                elif not held.get("opening_position_date"):
                    problems.append(
                        f"\"{code}\" is an asset added through Add Asset, with an acquisition "
                        f"on the ledger of its own ({_r(int(held.get('purchase_cost_paise') or 0))}, "
                        f"bought {day_text(held.get('purchase_date'))}). An import never "
                        "overwrites one — use another code.")
                elif differs:
                    problems.append(
                        f"\"{code}\" is already on the register as an opening asset, but "
                        f"{differs}. Nothing is overwritten — if the file is right, delete "
                        "the asset (allowed while nothing has been depreciated since its "
                        "position) and upload again.")
                else:
                    out.append(AssetVerdict(
                        row=r.row, asset_code=code, status=ALREADY_RECORDED,
                        warnings=_credit_the_register_does_not_have(held, planned), existing_id=existing_id))
                    continue

        if problems:
            out.append(AssetVerdict(row=r.row, asset_code=code, status=REJECTED,
                                    problems=tuple(dict.fromkeys(problems)),
                                    existing_id=existing_id))
        else:
            out.append(AssetVerdict(row=r.row, asset_code=code, status=NEW,
                                    warnings=tuple(dict.fromkeys(warnings)),
                                    planned=planned))
    return out


def _how_it_differs(held: dict, planned: PlannedAsset) -> Optional[str]:
    """What an existing opening asset disagrees with the row about, or None.

    Identity only — name, category, purchase date, cost and the position date.
    The accumulated depreciation is deliberately NOT compared: it moves, because
    a depreciation run after the import changes it, and a re-upload of the same
    file must still be recognised then.
    """
    parts = []
    if fold_name(held.get("asset_name")) != fold_name(planned.asset_name):
        parts.append(f"it is named \"{held.get('asset_name')}\"")
    if (held.get("asset_category") or "") != planned.asset_category:
        parts.append(f"it is a {held.get('asset_category')}")
    if str(held.get("purchase_date") or "")[:10] != planned.purchase_date:
        parts.append(f"it was bought on {day_text(held.get('purchase_date'))}")
    if int(held.get("purchase_cost_paise") or 0) != planned.purchase_cost_paise:
        parts.append(f"its cost is {_r(int(held.get('purchase_cost_paise') or 0))}")
    if str(held.get("opening_position_date") or "")[:10] != planned.opening_position_date:
        parts.append(f"it was stated as at {day_text(held.get('opening_position_date'))}")
    if not parts:
        return None
    return "this row says otherwise — " + ", ".join(parts) + " there"


def _credit_the_register_does_not_have(held: dict, planned: PlannedAsset) -> tuple[str, ...]:
    """A re-uploaded file that now states the input credit adds nothing to an asset already in, so it is said and not dropped."""
    stated = (planned.igst_paise, planned.cgst_paise, planned.sgst_paise, planned.itc_eligible)
    on_file = (int(held.get("igst_paise") or 0), int(held.get("cgst_paise") or 0), int(held.get("sgst_paise") or 0), held.get("itc_eligible"))
    if planned.itc_eligible is None or stated == on_file:
        return ()
    return ("The input credit in this file is not what the register holds for this asset, and an upload never changes an asset already in. "
            "Record it with Correct on the asset.",)


# ── what the file amounts to ─────────────────────────────────────────────────

@dataclass(frozen=True)
class Summary:
    received: int
    new: int
    already_recorded: int
    rejected: int
    cost_paise: int
    accumulated_paise: int
    by_category: list[dict] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    @property
    def net_paise(self) -> int:
        return self.cost_paise - self.accumulated_paise


def summarise(verdicts: Iterable[AssetVerdict]) -> Summary:
    vs = list(verdicts)
    new = [v.planned for v in vs if v.status == NEW and v.planned is not None]
    by_cat: dict[str, dict] = {}
    for p in new:
        b = by_cat.setdefault(p.asset_category, {
            "asset_category": p.asset_category, "assets": 0,
            "cost_paise": 0, "accumulated_paise": 0, "net_paise": 0})
        b["assets"] += 1
        b["cost_paise"] += p.purchase_cost_paise
        b["accumulated_paise"] += p.accumulated_depreciation_paise
        b["net_paise"] += p.current_wdv_paise

    gaps: list[str] = []
    no_use = sum(1 for p in new if p.put_to_use_date is None
                 and p.asset_category not in schedule_ii.NOT_DEPRECIABLE)
    if no_use:
        gaps.append(
            f"{no_use} depreciable asset{'s have' if no_use != 1 else ' has'} no put-to-use "
            "date. The Income-tax Act s.32 working names each as a gap instead of taking the "
            "purchase date for it — the second proviso to s.32(1) turns on the date an asset "
            "was put to use, which is not the date it was bought.")
    no_block = sum(1 for p in new if p.it_block_key is None and p.asset_category not in schedule_ii.NOT_DEPRECIABLE)
    if no_block:
        gaps.append(
            f"{no_block} asset{'s are' if no_block != 1 else ' is'} in no Income-tax Act "
            "s.32 block. The block is a determination the CA makes (s.2(11) groups by nature "
            "and rate, which a Schedule II category does not decide), so none is assumed.")
    no_credit = sum(1 for p in new if p.itc_eligible is None and p.asset_category not in schedule_ii.NOT_DEPRECIABLE)
    if no_credit:
        gaps.append(
            f"{no_credit} asset{'s do' if no_credit != 1 else ' does'} not say whether GST input credit was taken on the purchase. If one is sold, "
            "the section 18(6) working names that instead of computing the credit limb; Correct on the asset records it.")

    return Summary(
        received=len(vs),
        new=sum(1 for v in vs if v.status == NEW),
        already_recorded=sum(1 for v in vs if v.status == ALREADY_RECORDED),
        rejected=sum(1 for v in vs if v.status == REJECTED),
        cost_paise=sum(p.purchase_cost_paise for p in new),
        accumulated_paise=sum(p.accumulated_depreciation_paise for p in new),
        by_category=sorted(by_cat.values(), key=lambda b: b["asset_category"]),
        gaps=gaps)
