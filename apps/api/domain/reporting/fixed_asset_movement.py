"""
The Schedule III fixed-assets movement, computed once.

WHAT THIS IS
    Schedule III to the Companies Act 2013, Division I, requires the note on
    property, plant and equipment to be a MOVEMENT and not a snapshot: opening
    gross block, additions, deductions, closing gross block; then the same four
    for accumulated depreciation; then the net block at both ends. A note
    printing only the closing figures cannot be tied to last year's, which is
    the first thing a reader does with it.

WHY IT IS HERE AND NOT IN A ROUTER
    It was in `routers/year_end_notes.py`, and it was the only place in the
    product that knew how to build it. The fixed-asset module's own Reports tab
    therefore had no movement at all — it re-derived a gross block and an
    accumulated depreciation in the BROWSER, from the asset list, with no
    financial year applied to either (FA-15), while the note computed the right
    figures and rendered them nowhere (FA-05).

    Two screens needing one answer is the point at which a third implementation
    gets written. This module is the one implementation; both callers fetch
    their own rows — the note over `year_end_notes`' FY end, the FA route over
    an `fy` label — and pass them in.

WHAT IT TAKES AND WHAT IT REFUSES
    Rows in, movement out: no database handle, no fetching, no I/O. That is
    what makes it testable against a hand-written register and what keeps the
    paging rule (CLAUDE.md: every read of `fixed_assets` goes through
    `core.db_paging.fetch_all`) at the callers, where the query is.

    It refuses in one direction only. With no financial year to window on it
    reports the register AS IT STANDS — closing figures, no movement — rather
    than dating every asset into a year nobody named, and says so in a gap
    sentence. A movement with no period is not a conservative answer, it is a
    wrong one.

THREE THINGS THE ORIGINAL GOT WRONG, KEPT HERE BECAUSE THEY ARE EASY TO REDO

  1. THE CHARGE WAS THEORETICAL. It was `sum(annual charge for every asset on
     the register)` — whatever had actually been posted, and with no pro-rata
     for an asset bought in December. A note is a disclosure OF THE BOOKS. The
     total now comes off the ledger (the caller reads it) and the per-class
     split comes from the register's own record of what each asset was charged
     this year; where they disagree the difference is STATED, never absorbed.
  2. IT FILTERED OUT DISPOSED ASSETS, so an asset sold during the year vanished
     from the gross block instead of appearing as a deduction — last year's
     closing then did not tie to this year's opening and the reader could not
     see why. Every asset is included; only a SOFT-DELETED row is not, because
     migration 351 makes that a row created by mistake, which was never in the
     register at all.
  3. THERE WERE NO ADDITIONS OR DEDUCTIONS COLUMNS. Four closing figures and
     nothing to reconcile them with.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, Sequence
from domain.accounting import control_accounts
from domain.fixed_assets import value
from domain.money_sentence import rupee_text

_logger = logging.getLogger("caflow.fixed_asset_movement")

#: The ten figures of one class's movement, in the order Schedule III presents
#: them. A dict rather than a dataclass because every caller sums, renders and
#: serialises them as a set, and naming each one in three places is how a
#: column goes missing from one of them.
MOVEMENT_KEYS: tuple[str, ...] = (
    "opening_gross_paise", "additions_paise", "deductions_paise",
    "closing_gross_paise", "opening_accum_paise", "charge_paise",
    "accum_on_deductions_paise", "closing_accum_paise",
    "closing_net_paise", "opening_net_paise",
    # A revaluation or an impairment (POST-B-222), nil for nearly every client: what the class's cost was moved by, what of its depreciation went with it, and what
    # was written down for an impairment less what was reversed. "Accumulated depreciation" here is "aggregated with accumulated impairment losses" (AS 10 para 81(d)).
    "revaluation_paise", "accum_on_revaluation_paise", "impairment_paise", "closing_impairment_paise",
)
#: Those that are shown only where one of them is not nil. The last is a part of the closing accumulated depreciation, which ITR-6 takes in a box of its own.
VALUE_KEYS: tuple[str, ...] = MOVEMENT_KEYS[-4:]


def fy_window(fy_end: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """(first day, last day) of the financial year ending on `fy_end`.

    April to March (CLAUDE.md). Returns (None, None) where there is no FY end
    to work from, and every caller treats that as "cannot compute" rather than
    as a zero.
    """
    if not fy_end or len(str(fy_end)) < 10:
        return None, None
    end = str(fy_end)[:10]
    return f"{int(end[:4]) - 1}-04-01", end


def fy_end_for_label(fy_label: Optional[str]) -> Optional[str]:
    """"2025-26" -> "2026-03-31". The inverse of the label `fy_window` derives.

    Accepts the canonical `YYYY-YY` and the `YYYY-YYYY` spelling
    `core.ist_clock.normalise_fy_label` also takes, because a label reaching a
    report may have come from either. Returns None for anything else rather
    than guessing a year — a report dated to the wrong FY is worse than one
    that says it has no period.
    """
    text = str(fy_label or "").strip()
    if len(text) < 7 or text[4] != "-":
        return None
    head = text[:4]
    if not head.isdigit():
        return None
    return f"{int(head) + 1}-03-31"


@dataclass(frozen=True)
class Movement:
    """One client's movement, by class and in total.

    `split_known` is False where neither the register nor the ledger's own
    entries say how much of at least one asset's accumulated depreciation
    belongs to this year. The class-level charge is then incomplete, and the
    caller must say so rather than presenting a split that silently omits an
    asset.
    """
    classes: list[dict] = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    split_known: bool = True
    financial_year: Optional[str] = None
    windowed: bool = True


def _blank() -> dict:
    return {k: 0 for k in MOVEMENT_KEYS}


def _moved(entries: Sequence[Mapping[str, Any]], *keys: str) -> int:
    return sum(int(e.get(k) or 0) for e in entries for k in keys)


def _by_value(m: dict, entries: Sequence[Mapping[str, Any]]) -> None:
    """The year's own revaluations and impairments of one asset, on its class's row."""
    revalued = [e for e in entries if e["kind"] == value.REVALUATION]
    m["revaluation_paise"] += _moved(revalued, "gross_paise")
    m["accum_on_revaluation_paise"] += _moved(revalued, "accumulated_paise", "impairment_paise")
    m["impairment_paise"] += _moved([e for e in entries if e["kind"] in (value.IMPAIRMENT, value.REVERSAL)], "impairment_paise")


def year_of(day: Any) -> Optional[int]:
    """The calendar year the financial year of a day starts in: 2025 for any day of 2025-26."""
    text = str(day or "")[:10]
    return int(text[:4]) - (1 if text[5:7] < "04" else 0) if len(text) >= 7 else None


def _opened_at(a: Mapping[str, Any], year: int) -> Optional[int]:
    """The accumulated depreciation the asset opened that financial year with, where the row says it: nil for one bought in it, and what was kept for the year it was split in
    or brought over in, some of whose charge is on no entry of its own. None where the row does not."""
    split = a.get("split_year_opening_paise") if year == year_of(a.get("split_through")) else None
    brought = a.get("opening_year_accumulated_paise") if year == year_of(a.get("opening_position_date")) else None
    bought = 0 if year == year_of(a.get("purchase_date")) else None
    return next((int(x) for x in (split, brought, bought) if x is not None), None)


def _charged(a: Mapping[str, Any], year: int, moved: tuple[int, int], ledger: Optional[Mapping[int, int]]) -> tuple[Optional[int], int]:
    """(what the asset was charged in the financial year starting in `year`, or None where that is not on record; what it has been charged since).

    The row's own pair (`depreciation_fy` with its opening) speaks for the year it was LAST charged in. A year end is prepared in the year that follows, by when that year's
    first months are usually charged and the pair has moved on. An earlier year is then what the asset stood at when it ended less what it opened with where the row says that
    (`_opened_at`), and otherwise what the ledger's own depreciation entries of the asset say (`ledger`, by starting year; None where they could not be read). `moved` is what
    revaluations moved its accumulated depreciation by, within the year and after it."""
    accumulated, opened = int(a.get("accumulated_depreciation_paise") or 0), int(a.get("depreciation_fy_start_accum_paise") or 0)
    last = int(str(a["depreciation_fy"])[:4]) if a.get("depreciation_fy") else None
    brought = year_of(a.get("opening_position_date"))
    if last is None:
        return (None if accumulated and (brought is None or year <= brought) else 0), 0
    if year >= last:
        return (accumulated - opened if year == last else 0), 0
    since = accumulated - opened + sum(paise for charged_in, paise in (ledger or {}).items() if year < charged_in < last)
    if (ledger is None and last > year + 1) or (brought is not None and year < brought):
        return None, since
    opening, (within, after) = _opened_at(a, year), moved
    if opening is not None:
        return accumulated - since - after - within - opening, since
    split = year_of(a.get("split_through"))
    return (None if ledger is None or year in (brought, split) else ledger.get(year, 0)), since


def _in_another_class(rows: Sequence[Mapping[str, Any]], year: int) -> bool:
    """Whether a part was split, after the year asked about, out of an asset of another class held since before it: the charge of the year is on the asset it came out of."""
    held = {str(r.get("id")): r for r in rows}
    return any((year_of(r.get("split_through")) or 0) > year > (year_of(r.get("purchase_date")) or 0)
               and (held.get(str(r.get("component_of"))) or r).get("asset_category") != r.get("asset_category") for r in rows if r.get("carved_out"))


def movement_from_rows(rows: Iterable[dict], fy_end: Optional[str], entries: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
                       charged: Optional[Mapping[str, Mapping[int, int]]] = None) -> Movement:
    """The movement per asset class over the financial year ending `fy_end`.

    `rows` are `fixed_assets` rows — every one of them, disposed included, and
    soft-deleted ones already excluded by the caller's query.

    The gross-block movement comes from the REGISTER, which holds every fact it
    needs: a purchase date, a cost, and on a disposed row the disposal date and
    the accumulated depreciation it carried out with it. The per-class charge
    comes from `accumulated_depreciation_paise` less
    `depreciation_fy_start_accum_paise`, which the posting path writes — and
    that pair speaks only for the asset's CURRENT depreciation FY, so an earlier
    year is read from `charged`, each asset's posted depreciation by the year its
    financial year starts in (`_charged`). `split_known` says where even that
    does not answer.

    `entries` are each asset's revaluations and impairments that stand (`services/fixed_asset_valuation_service.value_changes_on`). The row holds the asset as it is after all of
    them, so what each did is taken off to say where it stood when the year opened, and one made after the year's end is taken off its closing figures too.
    """
    fy_start, fy_last = fy_window(fy_end)
    fy_label = f"{fy_start[:4]}-{fy_last[2:4]}" if fy_start and fy_last else None
    rows = list(rows)

    by_class: dict[str, dict] = {}
    split_known = not (fy_start and _in_another_class(rows, int(fy_start[:4])))

    for a in rows:
        cls = a.get("asset_category") or "Other"
        m = by_class.setdefault(cls, _blank())
        cost = int(a.get("purchase_cost_paise") or 0)
        accum = int(a.get("accumulated_depreciation_paise") or 0)
        bought = str(a.get("purchase_date") or "")[:10]
        sold = str(a.get("disposal_date") or "")[:10] if a.get("is_disposed") else ""

        own = (entries or {}).get(str(a.get("id")), ())
        behind = accum + int(a.get("impairment_paise") or 0)          # what stands against its cost: depreciation, and any impairment
        if not fy_start or not fy_last:
            m["closing_gross_paise"] += value.gross_paise(a)
            m["closing_accum_paise"] += behind
            m["closing_impairment_paise"] += int(a.get("impairment_paise") or 0)
            continue
        earlier = [e for e in own if str(e["valued_on"])[:10] < fy_start]
        within = [e for e in own if fy_start <= str(e["valued_on"])[:10] <= str(fy_last)]
        since_open = [e for e in own if str(e["valued_on"])[:10] >= fy_start]
        opened_at = cost + _moved(earlier, "gross_paise")

        held_at_open = bool(bought) and bought < fy_start and (not sold or sold >= fy_start)
        added = bool(bought) and fy_start <= bought <= fy_last
        removed = bool(sold) and fy_start <= sold <= fy_last

        moved = _moved(within, "accumulated_paise"), _moved([e for e in since_open if e not in within], "accumulated_paise")
        told, since = _charged(a, int(fy_start[:4]), moved, None if charged is None else charged.get(str(a.get("id")), {}))
        charge = told or 0
        if told is None and (held_at_open or added or removed):
            # An asset that was sold before the year began (or bought after it) enters none of this year's figures, so what it was depreciated in
            # does not make this year's split unknown.
            split_known = False

        if held_at_open:
            m["opening_gross_paise"] += opened_at
            m["opening_accum_paise"] += behind - since - charge - _moved(since_open, "accumulated_paise", "impairment_paise")
        if added:
            m["additions_paise"] += cost
        if held_at_open or added:
            _by_value(m, within)
            m["closing_impairment_paise"] += 0 if removed else int(a.get("impairment_paise") or 0) - _moved([e for e in since_open if e not in within], "impairment_paise")
        if removed:
            m["deductions_paise"] += value.gross_paise(a)
            m["accum_on_deductions_paise"] += behind
        m["charge_paise"] += charge

    for m in by_class.values():
        if fy_start:
            m["closing_gross_paise"] = (m["opening_gross_paise"] + m["additions_paise"]
                                        + m["revaluation_paise"] - m["deductions_paise"])
            m["closing_accum_paise"] = (m["opening_accum_paise"] + m["charge_paise"] + m["accum_on_revaluation_paise"]
                                        + m["impairment_paise"] - m["accum_on_deductions_paise"])
        m["opening_net_paise"] = m["opening_gross_paise"] - m["opening_accum_paise"]
        m["closing_net_paise"] = m["closing_gross_paise"] - m["closing_accum_paise"]

    classes = [{"asset_class": cls, **m} for cls, m in sorted(by_class.items())]
    totals = {k: sum(c[k] for c in classes) for k in MOVEMENT_KEYS}
    return Movement(classes=classes, totals=totals, split_known=split_known,
                    financial_year=fy_label, windowed=bool(fy_start))


def _depreciation_balances(db, firm_id: str, client_id: str, account_id: str, fy_start: str, fy_end: str) -> list[dict]:
    """The pre-aggregated monthly rows of the depreciation account for the year (`account_period_balances`)."""
    return (db.table("account_period_balances")
            .select("debit_paise,credit_paise,period_month")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("account_id", account_id)
            .gte("period_month", fy_start).lte("period_month", fy_end)
            .execute().data or [])


def posted_depreciation_paise(db, firm_id: str, client_id: str,
                              fy_start: Optional[str], fy_end: Optional[str]) -> Optional[int]:
    """What was actually POSTED as depreciation in the year, or None.

    THE POINT OF THE CHANGE (FA-05). This figure used to be
    `sum(_annual_depreciation_for_period(a, fy_end_month))` — the THEORETICAL
    full-year charge for every asset on the register, whatever had actually been
    posted, and with no pro-rata for an asset bought in December. A note is a
    disclosure of the books; a charge that need not match anything in the P&L is
    not one. So it is read off the ledger.

    Read from `account_period_balances` (migrations 227/228), which is twelve
    pre-aggregated rows rather than every depreciation journal of the year —
    CLAUDE.md's reporting rule, and the reason that table exists.

    None means the Depreciation Expense account could not be resolved or the
    cache had nothing for the year. The caller reports that as a GAP; a zero
    would be a claim that nothing was charged.
    """
    try:
        from services.phase2_journal_service import phase2_journal_service
        account_id = phase2_journal_service._find_account(
            db, firm_id, client_id, "%Depreciation Expense%")
    except Exception:                                             # noqa: BLE001
        return None
    if not account_id or not fy_start or not fy_end:
        return None
    rows = _depreciation_balances(db, firm_id, client_id, account_id, fy_start, fy_end)
    if not rows:
        return None
    # An expense account: debits are the charge, credits are reversals of it.
    return sum(int(r.get("debit_paise") or 0) - int(r.get("credit_paise") or 0)
               for r in rows)


def has_nothing_to_depreciate(db, firm_id: str, client_id: str, fy_start: str, fy_end: str) -> bool:
    """True only when the client has no fixed asset on the register AND the ledger, which was read, has no depreciation for the year.

    `posted_depreciation_paise` answers None both for a Depreciation Expense account that cannot be resolved and for an account with
    nothing posted in the year, and every client's standard chart carries the account, so the second is the commonest "nothing" there
    is: an individual with a small business and no assets reads None. With no register row there is nothing to depreciate and the
    ledger holds no depreciation: the charge is nil, which is a reading and not a failure to read (POST-A-268). The register is the
    owner of "what is there to depreciate", and it is asked here, in the module that owns depreciation.

    Anything else answers False and stays "could not be read": a register row (a charge is expected and has not been posted), a
    posting in the year, and above all a look that FAILS, because not being able to look is never the same as there being nothing to
    find. A deleted register row is not one."""
    try:
        rows = (db.table("fixed_assets").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                .is_("deleted_at", None).limit(1).execute().data) or []
        if rows:
            return False
        # The chart is asked directly and not through `_find_account`, which raises "not found" for a lookup that FAILED as well as for
        # an account that is not there. An INACTIVE account is looked at too (`_find_account` skips it): postings on one are depreciation
        # in the ledger, and not finding them would call the year nil.
        def chart():
            return db.table("chart_of_accounts").select("id").eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null")
        accounts = {a["id"] for a in (chart().eq("system_account_key", control_accounts.DEPRECIATION.key).execute().data or [])
                    + (chart().ilike("account_name", control_accounts.DEPRECIATION.pattern).execute().data or [])}
        for account_id in sorted(accounts):
            if _depreciation_balances(db, firm_id, client_id, account_id, fy_start, fy_end):
                return False
        return True
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("nothing-to-depreciate check for %s: %s", client_id, e)
        return False


def rupees(paise: int) -> str:
    """Paise as a plain rupee figure for a sentence a CA reads."""
    return rupee_text(paise, "Rs ")


def movement_gaps(movement: Movement, posted_charge_paise: Optional[int]) -> list[str]:
    """What this movement cannot vouch for, in sentences.

    Shared by both callers deliberately. The note and the Reports tab are
    looking at the same register through the same arithmetic, so a caveat that
    applies on one applies on the other — and two hand-written sets of caveats
    is how a screen comes to show a clean figure the note qualifies.

    `posted_charge_paise` is what the LEDGER carries for the year, or None
    where it could not be read. None is a gap, never a zero: a zero would be a
    claim that nothing was charged.

    A REGISTER WITH NO ASSETS IS NOT A LEDGER PROBLEM (apex-bank-assets-
    inventory-12a). `posted_charge_paise is None` used to reach the
    "could not be read from the ledger" sentence unconditionally — including
    for a client who genuinely has no fixed assets, where the Depreciation
    Expense account naturally resolves to nothing cached for the period. That
    told the CA their ledger might be broken over a client with nothing to
    depreciate. `movement.classes` is empty exactly when the caller's `rows`
    were, so it is the one place this module can tell "nothing was found" from
    "nothing is there" apart.
    """
    gaps: list[str] = []
    if not movement.classes:
        gaps.append("No assets are recorded for this client.")
        return gaps
    if not movement.windowed:
        gaps.append("No financial year was given, so this shows the register as "
                    "it stands rather than the year's movement.")
    elif posted_charge_paise is None:
        gaps.append("The depreciation actually posted for the year could not be "
                    "read from the ledger — the Depreciation Expense account "
                    "could not be resolved, or no entries were cached for the "
                    "period. The charge shown is the register's own record.")
    elif posted_charge_paise != movement.totals.get("charge_paise", 0):
        register = movement.totals.get("charge_paise", 0)
        gaps.append(
            f"The ledger carries {rupees(posted_charge_paise)} of depreciation "
            f"for the year and the register accounts for {rupees(register)}. "
            f"The difference of {rupees(abs(posted_charge_paise - register))} is "
            f"not explained here.")
    if not movement.split_known:
        gaps.append("What one or more assets were charged in this financial year "
                    "is not on record here, so this year's charge could not be "
                    "attributed to their class from the register.")
    return gaps
