"""What a brought-forward loss has LEFT, and what filing a return uses of it (POST-A-073, IT-10's other half).

`brought_forward_losses` carries one running total, `utilized_amount_paise`, and `remaining_amount_paise` beside it. Nothing ever wrote
either when a return was filed, so next year's computation reloaded the whole loss unless the CA edited it by hand. Writing the total back
is not enough, and the way it goes wrong is quiet: the computation screen offers `remaining_amount_paise`, so once a year's return has used
a loss, RECOMPUTING THAT SAME YEAR (a revised return under section 139(5), or a CA reopening the computation) would offer the loss net of
its own earlier use and understate the relief in the revised return. A wrong number where today there is none.

So the use is recorded PER FILING AND PER FINANCIAL YEAR, in `utilisations`:

    { "<filing id>": { "financial_year": "2025-26", "amount_paise": 4000000, "return_type": "original" } }

and the two totals become caches of it:

    utilized  = baseline + sum(amount of every entry)
    remaining = original - utilized

`baseline` is whatever was recorded by hand with no year and no filing behind it (the route that did it, which carried no year, is gone: a use is
now recorded by hand AS AN ENTRY, below). It is never
stored: it is `utilized - sum(entries)`, so a hand edit and a filing cannot disagree about it, and the rule below leaves it exactly as found (a take-back of it by name, below, is the one thing that removes it).

WHAT A COMPUTATION MAY USE is the loss less the uses of OTHER years: `remaining` plus whatever THIS year's filings already took. Computing
2025-26 again offers back the 2025-26 use and keeps every other year's.

A REVISED RETURN REPLACES THE ORIGINAL'S USE FOR THE SAME YEAR. The write is keyed by (filing, year) and removes the entries of that year that
belong to other filings, because a revised return is the return for the year; adding its use to the original's would count one year's relief
twice. Entries of OTHER years are never touched by a write. READ 18-12-2026 (IST), POST-A-366, owner-list S21: a revised return is the return
for the year corrected, furnished on discovering "any omission or any wrong statement therein" (Income-tax Act 1961 s.139(5); s.263(5) of the
2025 Act). AN UPDATED RETURN REPLACES THE YEAR'S USE TOO: it is "an updated return of his income ... for the previous year" (s.139(8A);
s.263(6)(a)), a whole return of the year's income, and the tax on it is worked out in full and credited with what the earlier return took
(s.140B(2)), so its set-off of a loss is the year's and not an addition to the earlier return's. It stands over the year's original and revised
returns, because the first proviso to s.139(8A) measures it against "the return furnished under sub-section (1) or sub-section (4) or
sub-section (5)" (s.263(6)(c)(ii)).

THE ORDER OF ACKNOWLEDGEMENT IS NOT THE ORDER OF THE RETURNS. A revised return can be acknowledged first and the original it replaced after (the
original stays at ready-for-filing until somebody records it), and replacing by arrival order would let the superseded original overwrite the return
that stands. Each entry therefore carries the kind of return that wrote it, an original never replaces a revised return's entry for the same year
(`Superseded`), a revised return never replaces an updated return's, and an updated return replaces whatever the year holds.

A YEAR'S USE CAN ALSO BE RECORDED BY HAND, AS AN ENTRY (POST-A-368). A return filed before this product, or one whose saved computation was never
pinned, leaves no entry, and the old route that typed a use in carried no year, so it became baseline that no year is ever offered back. A hand
entry is `{ "manual:<financial year>": { "financial_year": ..., "amount_paise": ..., "return_type": "manual" } }`: one per loss and year, SET and
never added to. It ranks BELOW a filing: a filing's write for the same year replaces it (the return is the evidence and the hand entry was the
stand-in), and it can never be written over a year a return already holds (`HeldByReturn`: the filing is the record, correct it there). Any entry,
a filing's included, can be TAKEN BACK; a taken-back filing entry comes back the next time that filing's loss records are written.

THE YEAR OF A HAND ENTRY IS HELD TO THE RECORD'S OWN YEARS AND TO THE ACT'S FIRST YEAR (POST-A-368). A brought-forward loss is first used in
the assessment year AFTER the one it arose in: every carry-forward section says the loss "shall ... be carried forward to the following assessment
year" and is set off against that year's income (Income-tax Act 1961 ss.71B, 72(1), 73(2), 73A(2) and 74(1), and ss.110(1), 111(1)(a) and 112(1)
of the Income-tax Act 2025, "the following tax year"; both stored, read 18-12-2026), while what is set off in the loss's own year is a set-off
under s.71 (s.109 of the 2025 Act), not a use of the carried-forward loss. So a hand entry for a year whose assessment year is the loss's own or
EARLIER is refused, and so is one LATER than the record's stored `expiry_assessment_year` (the last year the record says it may be set off in,
which is what `loss_set_off._is_available` refuses a computation past) (`OutsideTheRecordsYears`; `own_year` says which of the early two). A
record with no readable year or no stored expiry is not checked on that side. The year is compared as an assessment year, FY + 1
(`core.ist_clock.assessment_year_for`'s rule).

THE PART RECORDED BY HAND WITH NO YEAR CAN BE TAKEN BACK TOO (POST-A-368). It is not an entry, so it is named by `HAND_RECORDED`, an id no filing
and no year's hand entry can have; taking it back sets the total to the entries alone and moves nothing else.

Nothing here reads a database. The functions take a row and return the columns to store, so the same rule serves the compute route, the filing
write-back and a real-Postgres test, and none of them can drift from the others.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional


#: The kind of an entry a person recorded by hand rather than a return writing it.
MANUAL = "manual"

#: The id that names the part recorded by hand with no year (the baseline) for a take-back. No filing id (a uuid) and no hand entry
#: (`manual:<year>`) can be it.
HAND_RECORDED = "hand-recorded"

#: Which kind of return stands over which, for the same financial year. A higher kind replaces a lower one and a lower one never replaces a
#: higher one. An updated return stands over the original and the revised return it is measured against (the module docstring, POST-A-366). A
#: hand entry ranks below every return, so a filing's write replaces it and it replaces nothing.
_RANK = {MANUAL: -1, "original": 0, "revised": 1, "updated": 2}

#: The kinds of return that keep an (empty) entry for the year when they set off nothing of a loss: the entry is what stops a lower return,
#: acknowledged afterwards, from writing its use over the return that stands.
_HOLDS_THE_YEAR_WHEN_EMPTY = frozenset({"revised", "updated"})


class Superseded(ValueError):
    """A return of a lower kind was asked to replace the entry of a higher one for the same year. `by` is the filing id that holds it."""

    def __init__(self, by: str):
        super().__init__(f"the use for this year is held by return {by}, which stands over this one")
        self.by = by


class HeldByReturn(ValueError):
    """A hand entry was asked for a year that a return's own entry already holds. `by` is that filing id; correct the use on the return."""

    def __init__(self, by: str):
        super().__init__(f"the use for this year is held by return {by}, so it is corrected on that return and not by hand")
        self.by = by


class MoreThanTheRecordCanTake(ValueError):
    """A hand entry larger than what the record could still take. `room_paise` is what it could."""

    def __init__(self, room_paise: int):
        super().__init__("the record could take only a smaller amount for this year")
        self.room_paise = room_paise


class OutsideTheRecordsYears(ValueError):
    """A hand entry for a year the record itself puts outside the loss: before the loss's own assessment year, or after the last year its stored
    expiry allows. `first_ay` and `last_ay` are the record's own bounds (either may be None where the record does not say)."""

    def __init__(self, first_ay: Optional[str], last_ay: Optional[str], too_early: bool, own_year: bool = False):
        super().__init__("the year is outside the years this loss record covers")
        self.first_ay = first_ay
        self.last_ay = last_ay
        self.too_early = too_early
        #: The year asked about is the loss's own assessment year: the loss exists, but is first carried forward to the next year.
        self.own_year = own_year


class NoSuchEntry(KeyError):
    """The entry asked for is not on this record (it was never there, or somebody took it back first)."""


def _paise(value: Any) -> int:
    """A stored integer count of paise; anything else is 0 (a missing or NULL column is not a negative)."""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        # A stored integer count of paise; anything else is 0 (docstring): a missing or NULL column is not a negative.
        return 0


def entries_of(row: Mapping[str, Any]) -> dict[str, dict]:
    """The row's per-filing uses, tolerant of a row that predates the column (migration 567) or a value that is not an object."""
    raw = row.get("utilisations")
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, dict] = {}
    for filing_id, entry in raw.items():
        if not isinstance(entry, Mapping):
            continue
        fy = str(entry.get("financial_year") or "").strip()
        if not fy:
            continue
        kind = str(entry.get("return_type") or "original").strip().lower()
        out[str(filing_id)] = {"financial_year": fy, "amount_paise": _paise(entry.get("amount_paise")),
                               "return_type": kind if kind in _RANK else "original"}
    return out


def baseline_paise(row: Mapping[str, Any]) -> int:
    """What was recorded by hand: the stored total less every filing's entry. Never below zero."""
    return max(0, _paise(row.get("utilized_amount_paise")) - sum(e["amount_paise"] for e in entries_of(row).values()))


def used_in_year_paise(row: Mapping[str, Any], financial_year: str) -> int:
    """What filings for `financial_year` have already taken of this loss."""
    fy = (financial_year or "").strip()
    return sum(e["amount_paise"] for e in entries_of(row).values() if e["financial_year"] == fy)


def _year_start(financial_year: str) -> int | None:
    """The calendar year a financial-year label starts in (`2026-27` -> 2026), or None for a label that does not begin with four digits."""
    head = (financial_year or "").strip()[:4]
    return int(head) if len(head) == 4 and head.isdigit() else None


def _ay_label(start: int) -> str:
    return f"{start}-{str(start + 1)[-2:]}"


def outside_the_records_years(row: Mapping[str, Any], financial_year: str) -> Optional[OutsideTheRecordsYears]:
    """Why a use for `financial_year` falls outside the years the record itself gives the loss, or None.

    The year's assessment year is FY + 1. It is too early when that is the loss's own `assessment_year` or before it (a loss is carried forward
    to the FOLLOWING assessment year: see the module docstring) and too late when it is after the stored `expiry_assessment_year`. A bound the
    record does not hold, or holds in a form that cannot be read, is not checked."""
    fy = _year_start(financial_year)
    if fy is None:
        return None
    use_ay = fy + 1
    own = _year_start(str(row.get("assessment_year") or ""))
    last = _year_start(str(row.get("expiry_assessment_year") or ""))
    first_label = _ay_label(own) if own is not None else None
    last_label = _ay_label(last) if last is not None else None
    if own is not None and use_ay <= own:
        return OutsideTheRecordsYears(first_label, last_label, too_early=True, own_year=use_ay == own)
    if last is not None and use_ay > last:
        return OutsideTheRecordsYears(first_label, last_label, too_early=False)
    return None


def is_earlier_year(financial_year: str, than: str) -> bool:
    """True when `financial_year` starts in an earlier year than `than`. A label that cannot be read is neither earlier nor later."""
    a, b = _year_start(financial_year), _year_start(than)
    return a is not None and b is not None and a < b


def later_uses(row: Mapping[str, Any], financial_year: str) -> list[dict]:
    """The returns for years AFTER `financial_year` that have already taken part of this loss, oldest year first (POST-A-367).

    `available_for_year_paise` leaves these out, which is right for the year's own revised return and understates what an EARLIER year could
    have had: using more of the loss now may mean the later return has to be revised. This only reports the record's arithmetic; which year
    should have had the loss first is not decided here. Each item is `{"filing_id", "financial_year", "amount_paise", "return_type"}`.
    """
    found = [
        {"filing_id": fid, "financial_year": e["financial_year"], "amount_paise": e["amount_paise"], "return_type": e["return_type"]}
        for fid, e in entries_of(row).items()
        if e["amount_paise"] > 0 and is_earlier_year(financial_year, e["financial_year"])
    ]
    return sorted(found, key=lambda item: (_year_start(item["financial_year"]) or 0, item["filing_id"]))


def uses_view(row: Mapping[str, Any], filings: Optional[Mapping[str, Mapping[str, Any]]]) -> dict:
    """Where a loss went, as a screen shows it (POST-A-368): the part recorded by hand and one item per filing's use, oldest year first.

    `filings` maps a filing id to its row. `None` means the filings could not be read, and then an item says nothing about whether its return is
    still on file (`filing_found` is `None`, and so is the acknowledgement number): a failed read must not be worded as a return that is gone.
    An item whose return is not among the readable filings says `filing_found: False`. Nothing is added up here that the record does not
    already hold: the hand-recorded part is the stored total less the entries (`baseline_paise`), and an entry of no rupees is not a use (a
    revised return's is shown: it used none of the loss, and it holds its year).
    Each item is `{"entry_id", "filing_id", "financial_year", "return_type", "amount_paise", "filing_found", "acknowledgement_number"}`. The
    hand-recorded part is named for a take-back by `hand_recorded_entry_id` (`HAND_RECORDED`), or None where there is no such part."""
    items = []
    for fid, e in entries_of(row).items():
        # An entry of no rupees is not a use, EXCEPT a revised return's: it is kept on purpose (it is what stops the original, acknowledged later,
        # from writing over it) and it holds its year against a hand entry, so a person has to be able to see it, and take it back.
        if e["amount_paise"] <= 0 and e["return_type"] not in _HOLDS_THE_YEAR_WHEN_EMPTY:
            continue
        by_hand = e["return_type"] == MANUAL
        filing = None if filings is None or by_hand else filings.get(fid)
        ack = (filing or {}).get("acknowledgement_number")
        items.append({
            "entry_id": fid, "filing_id": fid, "financial_year": e["financial_year"], "return_type": e["return_type"],
            "amount_paise": e["amount_paise"],
            # A hand entry has no return behind it, which is a different thing from a return that could not be read or is gone.
            "filing_found": None if by_hand or filings is None else filing is not None,
            "acknowledgement_number": str(ack) if ack else None,
        })
    items.sort(key=lambda item: (_year_start(item["financial_year"]) or 0, item["filing_id"]))
    hand = baseline_paise(row)
    # The id a take-back of the hand-recorded part names, or None when there is none to take back.
    return {"hand_recorded_paise": hand, "hand_recorded_entry_id": HAND_RECORDED if hand > 0 else None, "uses": items}


def holds_entry_for(row: Mapping[str, Any], filing_id: str, financial_year: str, return_type: str = "original") -> bool:
    """True when the record already shows the use of `financial_year` that `filing_id` made, or shows it as held by a return that stands over
    it (a revised return replaced an original's entry, so the original's own id is rightly absent)."""
    fy = (financial_year or "").strip()
    kind = return_type if return_type in _RANK else "original"
    for fid, e in entries_of(row).items():
        if e["financial_year"] != fy:
            continue
        if fid == str(filing_id) or _RANK[e["return_type"]] >= _RANK[kind]:
            return True
    return False


def available_for_year_paise(row: Mapping[str, Any], financial_year: str) -> int:
    """What a computation for `financial_year` may set off: the loss less the uses of OTHER years.

    `remaining` is already net of every year, so this year's own use is put back. It cannot exceed the loss itself, and a row whose stored
    totals are inconsistent (a use larger than the original, which the CHECK-less column allows) never offers more than the original.
    """
    original = _paise(row.get("original_amount_paise"))
    remaining = _paise(row.get("remaining_amount_paise"))
    return min(original, remaining + used_in_year_paise(row, financial_year))


def after_filing(row: Mapping[str, Any], filing_id: str, financial_year: str, used_paise: int, return_type: str = "original") -> dict:
    """The columns to store once the return `filing_id`, of kind `return_type`, for `financial_year`, has used `used_paise` of this loss.

    - this filing's entry is set to `used_paise`. An ORIGINAL that used nothing has no entry. A REVISED or UPDATED return keeps an entry even
      when it used nothing, because that entry is what stops a lower return, acknowledged later, from writing over it;
    - every other filing's entry for the SAME year is removed, because a revised or updated return replaces the earlier use, EXCEPT that a
      lower kind never replaces a higher one's entry (`Superseded` is raised and nothing is computed);
    - entries of other years are untouched;
    - the use is capped at what the computation could have offered, so an inflated figure in a stored snapshot cannot take more than was
      there, and the totals can never exceed the original (the caller compares the recorded entry with `used_paise` to say so);
    - `utilized` and `remaining` are recomputed from the baseline and the entries, so they are a cache of them, written together.
    """
    fy = (financial_year or "").strip()
    fid = str(filing_id)
    kind = return_type if return_type in _RANK else "original"
    original = _paise(row.get("original_amount_paise"))
    entries = {k: dict(v) for k, v in entries_of(row).items()}
    for other, entry in entries.items():
        if other != fid and entry["financial_year"] == fy and _RANK[entry["return_type"]] > _RANK[kind]:
            raise Superseded(other)
    baseline = baseline_paise(row)
    entries = {k: v for k, v in entries.items() if v["financial_year"] != fy or k == fid}
    entries.pop(fid, None)
    other_years = sum(e["amount_paise"] for e in entries.values())
    room = max(0, original - baseline - other_years)
    use = min(_paise(used_paise), room)
    if use > 0 or kind in _HOLDS_THE_YEAR_WHEN_EMPTY:
        entries[fid] = {"financial_year": fy, "amount_paise": use, "return_type": kind}
    utilized = baseline + sum(e["amount_paise"] for e in entries.values())
    return {
        "utilisations": entries,
        "utilized_amount_paise": utilized,
        "remaining_amount_paise": max(0, original - utilized),
    }


def _totals(row: Mapping[str, Any], entries: Mapping[str, Mapping[str, Any]]) -> dict:
    """The three columns for `entries`: the hand-recorded baseline is left exactly as found, and the totals are a cache of it and them."""
    original = _paise(row.get("original_amount_paise"))
    utilized = baseline_paise(row) + sum(e["amount_paise"] for e in entries.values())
    return {"utilisations": dict(entries), "utilized_amount_paise": utilized, "remaining_amount_paise": max(0, original - utilized)}


def manual_entry_id(financial_year: str) -> str:
    """The key of the hand entry for a year: one per loss and year, so recording the year again SETS it."""
    return f"{MANUAL}:{(financial_year or '').strip()}"


def room_for_manual_paise(row: Mapping[str, Any], financial_year: str) -> int:
    """What a hand entry for `financial_year` could be: the loss less the hand-recorded baseline and every OTHER entry (this year's hand entry,
    if there is one, is the thing being replaced)."""
    key = manual_entry_id(financial_year)
    others = sum(e["amount_paise"] for k, e in entries_of(row).items() if k != key)
    return max(0, _paise(row.get("original_amount_paise")) - baseline_paise(row) - others)


def record_by_hand(row: Mapping[str, Any], financial_year: str, amount_paise: int) -> dict:
    """The columns to store once a person has recorded that `financial_year` used `amount_paise` of this loss (POST-A-368).

    - the year's hand entry is SET to the amount and never added to; an amount of nothing takes the entry away;
    - a year the record itself puts outside the loss (before its own assessment year, or after its stored expiry) is refused
      (`OutsideTheRecordsYears`); a nil is not, because a nil only takes away an entry made before this check existed;
    - a year that a return's entry holds (original or revised) is refused (`HeldByReturn`): the return is the record of that year's use and it is
      corrected there, so the two can never both stand for one year;
    - more than the record could still take is refused (`MoreThanTheRecordCanTake`), not stored as a smaller figure: the person typed a number
      and a different one must not be saved under it;
    - entries of other years and the baseline are untouched, and `utilized` / `remaining` are recomputed together.
    """
    fy = (financial_year or "").strip()
    if _year_start(fy) is None:
        raise ValueError("that is not a financial year")
    outside = outside_the_records_years(row, fy) if _paise(amount_paise) > 0 else None
    if outside is not None:
        raise outside
    entries = {k: dict(v) for k, v in entries_of(row).items()}
    for other, e in entries.items():
        if e["financial_year"] == fy and e["return_type"] != MANUAL:
            raise HeldByReturn(other)
    use = _paise(amount_paise)
    room = room_for_manual_paise(row, fy)
    if use > room:
        raise MoreThanTheRecordCanTake(room)
    key = manual_entry_id(fy)
    entries.pop(key, None)
    if use > 0:
        entries[key] = {"financial_year": fy, "amount_paise": use, "return_type": MANUAL}
    return _totals(row, entries)


def take_back(row: Mapping[str, Any], entry_id: str) -> dict:
    """The columns to store once the entry `entry_id` (a filing's id, or a hand entry's `manual:<year>`) is taken off this record. The baseline
    and every other entry are untouched. `NoSuchEntry` when the record has no such entry.

    `HAND_RECORDED` names the part recorded by hand with no year: taking it back sets the total to the entries alone, every entry stays, and
    `NoSuchEntry` when there is no such part."""
    entries = {k: dict(v) for k, v in entries_of(row).items()}
    if str(entry_id) == HAND_RECORDED:
        if baseline_paise(row) <= 0:
            raise NoSuchEntry(HAND_RECORDED)
        original = _paise(row.get("original_amount_paise"))
        utilized = sum(e["amount_paise"] for e in entries.values())
        return {"utilisations": entries, "utilized_amount_paise": utilized, "remaining_amount_paise": max(0, original - utilized)}
    if str(entry_id) not in entries:
        raise NoSuchEntry(str(entry_id))
    del entries[str(entry_id)]
    return _totals(row, entries)
