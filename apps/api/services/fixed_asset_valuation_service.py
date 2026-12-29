"""Revaluing and impairing a client's fixed assets, undoing an impairment, and moving the surplus their use or sale has realised (POST-B-222, migration 1002).

THE RULES are `domain/fixed_assets/value` (what each entry does to one asset) and `domain/fixed_assets/untouched` (what it would have stood at without one), from AS 10 and
AS 28. This module reads the register, asks what the Standards ask of the entry as a whole, and records it.

THE DAY is the last or the first day of a month, with the asset's depreciation posted exactly to it, because depreciation is charged by the month and what an asset stands at
is known on those days alone. Land, on which nothing is charged, takes any day. From the next month to be charged, depreciation runs on what the asset then stands at.

RECORDING IT. The register and the entry's own rows are written first, in one database transaction that refuses an asset that moved since it was read; then ONE journal goes
through the posting kernel. A journal that fails puts the register back. Taking one back is the same the other way round, and only while each asset stands as the entry left it.

A return is not asked about: neither the entry nor the depreciation after it is in a GST return. A year the CA has closed refuses both.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import ist_fy_label, ist_today
from core.observability import capture_posting_failure
from domain.accounting import journal_source as JS
from domain.day_text import day_text
from domain.fixed_assets import charge, estimate, schedule_ii, untouched, value, value_disclosure
from domain.money_sentence import rupee_text
from models.fixed_asset_valuation import ImpairmentIn, ImpairmentReversalIn, RevaluationIn, SurplusTransferIn
from services import fixed_asset_shift_days, ind_as_service, period_lock_service
from services.numbering import next_sequence
from services.period_validation_service import period_validation_service
from services.phase2_journal_service import phase2_journal_service

INTANGIBLES = "Intangibles"
NUMBERED = "FAV-"
_ATTEMPTS = 6
#: What an entry is called on the screen, in a sentence and in the ledger.
WORDS = {value.REVALUATION: "Revaluation", value.IMPAIRMENT: "Impairment", value.REVERSAL: "Impairment reversed", value.TRANSFER: "Revaluation surplus moved to retained earnings"}
#: The estimate's columns an entry may revise, and the rest it always writes for an asset that is depreciated.
_REVISED = ("useful_life_years", "salvage_value_paise", "wdv_rate_percent")
_ESTIMATE = (*_REVISED, "estimate_from", "estimate_accumulated_paise")

NOT_FOUND = "That entry was not found."
A_MONTHS_EDGE = ("Choose the last or the first day of a month. Depreciation is charged by the month, so what an asset stands at is known on those days. Land takes any day.")
IND_AS = ("This client's statements for {fy} follow Ind AS. Ind AS 16, 36 and 38 have rules of their own for revaluing and impairing assets, and the product does not hold them "
          "yet, so nothing is worked out here. Post the entry as a journal.")


@dataclass(frozen=True)
class Worked:
    """What the entry does to one asset: the row as read, what moves, the register's columns before and after, and what the CA is told of it."""
    asset: dict
    change: value.Change
    before: dict
    after: dict
    given_paise: Optional[int] = None
    first_month: Optional[str] = None
    notes: tuple[str, ...] = ()
    #: How a figure nobody typed was worked out (what it would have stood at, what its use has realised). Kept with the entry.
    basis: Optional[str] = None

    @property
    def row_after(self) -> dict:
        return {**self.asset, **self.after}


@dataclass(frozen=True)
class Plan:
    kind: str
    valued_on: str
    client_id: str
    assets: tuple[Worked, ...]
    asset_category: Optional[str]
    treatment: Optional[str]
    particulars: dict
    notes: tuple[str, ...]

    @property
    def totals(self) -> value.Change:
        return value.joined(w.change for w in self.assets)

    @property
    def charges_from(self) -> Optional[str]:
        """The first month charged on the new amounts; none where nothing is charged on any of them."""
        months = [w.first_month for w in self.assets if w.first_month]
        return f"{min(months)}-01" if months else None


def _said(asset: Mapping[str, Any]) -> str:
    code, name = asset.get("asset_code"), asset.get("asset_name")
    return f"{code}, {name}" if code and name else str(code or name or "This asset")


def _refuse(sentence: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=sentence)


# ── What is on the register, and what has been recorded on it ──────────────────────────────────────────────────────────────────────────────────

def value_changes_on(db, firm_id: str, client_id: str, asset_ids: Iterable[str]) -> dict[str, list[dict]]:
    """Each asset's entries that have not been taken back, oldest first: the entry's kind, number, day and first month charged with what it did to the asset."""
    ids = sorted({str(i) for i in asset_ids})
    if not ids:
        return {}
    server = privileged_for(db)
    headers = {h["id"]: h for h in fetch_all(
        lambda: server.table("fixed_asset_valuations").select("id, kind, valuation_no, valued_on, charges_from, asset_category, particulars, created_at").eq("firm_id", firm_id)
        .eq("client_id", client_id).is_("taken_back_at", "null"), label="fixed_asset_valuations.standing")}
    if not headers:
        return {}
    lines = fetch_all_in(
        lambda: server.table("fixed_asset_valuation_lines").select(
            "id, valuation_id, asset_id, stood_at_paise, stands_at_paise, gross_paise, accumulated_paise, impairment_paise, surplus_paise, loss_paise, gain_paise, earnings_paise, before, after")
        .eq("firm_id", firm_id).eq("client_id", client_id), "asset_id", ids, label="fixed_asset_valuation_lines.standing")
    out: dict[str, list[dict]] = {}
    for line in lines:
        header = headers.get(line["valuation_id"])
        if header:
            out.setdefault(str(line["asset_id"]), []).append({**header, **line, "id": line["valuation_id"]})
    for entries in out.values():
        entries.sort(key=lambda e: (str(e["valued_on"])[:10], str(e["created_at"] or "")))
    return out


def for_the_note(entries: Mapping[str, Sequence[dict]], names: Mapping[str, str]) -> list[value_disclosure.Entry]:
    """The same entries one by one, each with every asset it moved."""
    by_entry: dict[str, list[dict]] = {}
    for own in entries.values():
        for entry in own:
            by_entry.setdefault(str(entry["id"]), []).append(entry)
    return [value_disclosure.Entry(header=lines[0], lines=lines, names=names) for lines in by_entry.values()]


def value_changes_of_asset(db, asset: Mapping[str, Any]) -> list[dict]:
    """One asset's, oldest first."""
    return value_changes_on(db, asset["firm_id"], asset["client_id"], [asset["id"]]).get(str(asset["id"]), [])


def named(entry: Mapping[str, Any]) -> str:
    return f"{str(WORDS[entry['kind']]).lower()} {entry['valuation_no']} of {day_text(entry['valued_on'])}"


def refuse_while_one_stands(db, asset: Mapping[str, Any], what: str) -> None:
    """409 where an entry stands on the asset. `what` says what cannot be done meanwhile: "Its cost, category and purchase are not corrected"."""
    entries = value_changes_of_asset(db, asset)
    if entries:
        raise _refuse(f"{what} while its {named(entries[-1])} stands. Take that entry back first, under Value changes.", 409)


def refuse_a_month_before_one(db, asset: Mapping[str, Any], period: str) -> None:
    """409 where taking back `period` ('YYYY-MM') would change what an entry was worked out on."""
    for entry in reversed(value_changes_of_asset(db, asset)):
        first = str(entry["charges_from"] or "")[:7]
        if entry["kind"] != value.TRANSFER and first and period < first:
            raise _refuse(f"The {named(entry)} was worked out on what this asset stood at once {charge.month_words(period)} was charged. Take that entry back first, "
                          "under Value changes.", 409)


def refuse_a_sale_before_one(db, asset: Mapping[str, Any], sold_on: str) -> None:
    """422 where the sale would be dated before an entry on the asset."""
    late = [e for e in value_changes_of_asset(db, asset) if str(e["valued_on"])[:10] > sold_on]
    if late:
        raise _refuse(f"Its {named(late[-1])} is dated after {day_text(sold_on)}. Take that entry back first, under Value changes, or date the sale after it.")


def refuse_taking_back_a_sale(db, asset: Mapping[str, Any]) -> None:
    """409 where the surplus of a sold asset has been moved since the sale."""
    sold_on = str(asset.get("disposal_date") or "")[:10]
    moved = [e for e in value_changes_of_asset(db, asset) if e["kind"] == value.TRANSFER and str(e["valued_on"])[:10] >= sold_on]
    if moved:
        raise _refuse(f"The surplus this asset had was moved to retained earnings after the sale ({named(moved[-1])}). Take that entry back first, under Value changes.", 409)


# ── The day ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _edge(on: str) -> Optional[tuple[str, str]]:
    """(the last month charged by the day, the first after it), where `on` is the last or the first day of a month."""
    day, month = date.fromisoformat(on), on[:7]
    if day.day == calendar.monthrange(day.year, day.month)[1]:
        return month, charge.next_month(month)
    return (charge.previous_month(month), month) if day.day == 1 else None


def _is_charged(asset: Mapping[str, Any]) -> bool:
    return (asset.get("asset_category") or "Other") not in schedule_ii.NOT_DEPRECIABLE


def _nothing_was_due(asset: dict, through: str) -> bool:
    """Whether every month up to `through` that has not been posted would have charged nothing."""
    posted = charge.month_label(asset.get("depreciation_posted_through"))
    first_due = charge.next_month(posted) if posted else str(asset["purchase_date"])[:7]
    return first_due > through or charge.charges_nothing_from(asset, first_due)


def _why_not_on_the_day(asset: dict, on: str, entries: Sequence[Mapping[str, Any]], *, of_a_sold_one: bool = False) -> Optional[str]:
    """Why the entry cannot be made on this asset on this day, or None."""
    if str(asset["purchase_date"])[:10] > on:
        return f"it was bought on {day_text(asset['purchase_date'])}, after that day"
    if asset.get("is_disposed") and not of_a_sold_one:
        return f"it was sold on {day_text(asset.get('disposal_date'))}; take the sale back first"
    if asset.get("depreciation_reversal_month"):
        return "a month of its depreciation is being taken back; finish that first"
    if entries and str(entries[-1]["valued_on"])[:10] > on:
        return f"its {named(entries[-1])} is already after that day"
    if of_a_sold_one or not _is_charged(asset):
        return None
    edge = _edge(on)
    if edge is None:
        return A_MONTHS_EDGE
    posted = charge.month_label(asset.get("depreciation_posted_through"))
    if posted and posted > edge[0]:
        return (f"its depreciation is posted up to {charge.month_words(posted)}, past that day. Take those months back first, or choose the last day of "
                f"{charge.month_words(posted)}")
    if posted != edge[0] and not _nothing_was_due(asset, edge[0]):
        return f"its depreciation is posted only up to {charge.month_words(posted)}" if posted else "none of its depreciation has been posted yet"
    return None


def _on_the_day(assets: Sequence[dict], on: str, entries: Mapping[str, list[dict]], *, sold_too: bool = False) -> None:
    """422 naming each asset the entry cannot be made on, and why."""
    problems = [(a, _why_not_on_the_day(a, on, entries.get(str(a["id"]), ()), of_a_sold_one=sold_too and bool(a.get("is_disposed")))) for a in assets]
    if any(p == A_MONTHS_EDGE for _, p in problems):
        raise _refuse(A_MONTHS_EDGE)
    said = [f"{_said(a)}: {p}" for a, p in problems if p]
    if said:
        more = f" And {len(said) - 5} more." if len(said) > 5 else ""
        raise _refuse(f"This cannot be recorded as on {day_text(on)}. " + ". ".join(said[:5]) + "." + more)


# ── The estimate from then on ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _estimate_after(asset: dict, asked: Any, moved: Mapping[str, Any], first_month: Optional[str]) -> dict[str, Any]:
    """The life, residual and rate the asset is charged by from `first_month`, which starts afresh on what it then stands at."""
    revised = {k: getattr(asked, k, None) for k in _REVISED}
    if first_month is None:
        if any(v is not None for v in revised.values()):
            raise _refuse(f"{_said(asset)}: nothing is charged on it, so it has no life, residual or rate to revise.")
        return {k: asset.get(k) for k in _ESTIMATE}
    if revised["wdv_rate_percent"] is not None and asset.get("depreciation_method", "WDV") == "SL":
        raise _refuse(f"{_said(asset)} is charged by the straight line, which has no rate. Revise its life or its residual.")
    out: dict[str, Any] = {k: asset.get(k) if v is None else (str(v) if isinstance(v, Decimal) else v) for k, v in revised.items()}
    out = {**out, "estimate_from": f"{first_month}-01", "estimate_accumulated_paise": moved["accumulated_depreciation_paise"]}
    row = {**asset, **moved, **out}
    if value.stands_at(row) > int(out["salvage_value_paise"] or 0) and untouched.life_is_over(row, first_month):
        years = charge.straight_line_life(row) if asset.get("depreciation_method", "WDV") == "SL" else int(out["useful_life_years"] or 0)
        ended = estimate.life_ends_on(str(asset["purchase_date"]), years)
        raise _refuse(f"{_said(asset)}: its life of {years} year{'' if years == 1 else 's'} ended on {day_text(ended.isoformat())}, so there is nothing left to spread what it "
                      f"stands at over. Say how many years it will last, counted from {day_text(asset['purchase_date'])}.")
    return out


def _opening_of_the_year(asset: Mapping[str, Any], accumulated: int) -> Optional[int]:
    """The year's opening accumulated depreciation, moved by what the entry moved the accumulated figure by: what the year has charged so far is a fact it does not change."""
    opening = asset.get("depreciation_fy_start_accum_paise")
    return None if opening is None else accumulated - (int(asset.get("accumulated_depreciation_paise") or 0) - int(opening))


def _worked(asset: dict, asked: Any, change: value.Change, kind: str, on: str, *, given: Optional[int], basis: Optional[str] = None) -> Worked:
    """The register's row once the change is made, with the estimate it is charged by from then on."""
    first = _edge(on)[1] if _is_charged(asset) and _edge(on) else None                                                     # type: ignore[index]
    moved = value.register_after(asset, change, kind=kind, on=on)
    after = {**moved, **_estimate_after(asset, asked, moved, first), "depreciation_fy_start_accum_paise": _opening_of_the_year(asset, moved["accumulated_depreciation_paise"])}
    before = {k: asset.get(k) for k in (*after, *untouched.KEPT)}
    before["revalued_on"] = str(asset["revalued_on"])[:10] if asset.get("revalued_on") else None
    before["current_wdv_paise"] = asset.get("current_wdv_paise")
    if not change.balances:                                                                                                # pragma: no cover - the arithmetic's own check
        raise RuntimeError("the entry does not balance")
    return Worked(asset=asset, change=change, before=before, after=after, given_paise=given, first_month=first, basis=basis,
                  notes=(*([basis] if basis else []), *_said_of_what_follows({**asset, **after}, first)))


def _said_of_what_follows(row: dict, first_month: Optional[str]) -> list[str]:
    """Where a reducing balance leaves the asset, and an amount nothing will be charged on."""
    if first_month is None:
        return []
    stands, salvage = value.stands_at(row), int(row.get("salvage_value_paise") or 0)
    if stands <= salvage:
        return [f"It will stand at no more than its residual of {rupee_text(salvage)}, so nothing more is charged on it." if salvage else "It will stand at nil, so nothing more is charged on it."]
    if row.get("depreciation_method", "WDV") == "SL" or not row.get("useful_life_years"):
        return []
    life = int(row["useful_life_years"])
    rate = charge.wdv_rate(row)
    ends = estimate.reducing_balance_ends_at(value.as_charged(row), life, rate)
    said = [f"At {rate.normalize():f}% a year it will stand at {rupee_text(max(ends, salvage))} when its life ends on {day_text(estimate.life_ends_on(str(row['purchase_date']), life).isoformat())}."]
    fits = estimate.reducing_balance_rate(int(row["purchase_cost_paise"]), stands, salvage, estimate.months_left(str(row["purchase_date"]), life, first_month))
    if fits is not None and fits != rate:
        residual = estimate.residual_paise(int(row["purchase_cost_paise"]), salvage)
        said.append(f"{fits.normalize():f}% a year would bring it to its residual of {rupee_text(residual)} by then. Give a rate if you want it changed.")
    return said


# ── What it would have stood at ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _since_first_impaired(entries: Sequence[dict]) -> list[dict]:
    """The asset's entries from the first impairment that has not been cleared since."""
    out: list[dict] = []
    for entry in entries:
        if out or (entry["kind"] == value.IMPAIRMENT):
            out.append(entry)
        if not int((entry["after"] or {}).get("impairment_paise") or 0) and entry["kind"] != value.TRANSFER:
            out = []
    return out


def _unimpaired(db, asset: dict, entries: Sequence[dict], on: str, given: Optional[int]) -> tuple[int, str]:
    """What the asset would stand at on the day had it never been impaired, and how that is known."""
    if given is not None:
        return given, f"Had it never been impaired it would stand at {rupee_text(given)}: the figure given here."
    since = [e for e in _since_first_impaired(entries) if e["kind"] != value.TRANSFER]
    if not since:
        raise _refuse(f"{_said(asset)}: the impairment on it was not recorded here, so what it would have stood at without it cannot be worked out. Give that figure.")
    edge = _edge(on)
    through = edge[0] if edge else on[:7]
    stood = untouched.stood_at(asset, since, through, fixed_asset_shift_days.of_asset(db, asset))
    return stood, f"Had it never been impaired it would stand at {rupee_text(stood)} on this day: what it stood at before {named(since[0])}, charged month by month since."


# ── Each kind of entry ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _the_assets(db, firm_id: str, client_id: str, asked: Sequence[Any]) -> list[tuple[dict, Any]]:
    """(the row, what was asked of it) in the order asked; 404 where one is not a live asset of this client."""
    rows = {str(r["id"]): r for r in fetch_all_in(
        lambda: db.table("fixed_assets").select("*").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), "id",
        [a.asset_id for a in asked], label="fixed_assets.valued")}
    missing = [a.asset_id for a in asked if a.asset_id not in rows]
    if missing:
        raise _refuse("Asset not found", 404)
    return [(rows[a.asset_id], a) for a in asked]


def _in_words(asset: dict, work: Callable[[], Any]) -> Any:
    """The rule's own refusal, with the asset it is about."""
    try:
        return work()
    except ValueError as exc:
        raise _refuse(f"{_said(asset)}: {exc}") from exc


def _names(assets: Sequence[Mapping[str, Any]]) -> str:
    said = "; ".join(_said(a) for a in assets[:5])
    return said + (f"; and {len(assets) - 5} more" if len(assets) > 5 else "")


def _the_whole_class(db, firm_id: str, entry: RevaluationIn, chosen: set[str]) -> list[str]:
    """AS 10 paragraph 39: the whole class is revalued with the asset. Refuses where part of it is left out and no day is given for the rest (paragraph 41)."""
    held = [a for a in fetch_all(lambda: db.table("fixed_assets").select("id, asset_code, asset_name, is_disposed, disposal_date").eq("firm_id", firm_id)
                                 .eq("client_id", entry.client_id).eq("asset_category", entry.asset_category).lte("purchase_date", entry.valued_on).is_("deleted_at", "null"),
                                 label="fixed_assets.class")]
    left_out = [a for a in held if str(a["id"]) not in chosen and not a.get("is_disposed")]
    sold = [a for a in held if a.get("is_disposed") and str(a.get("disposal_date") or "")[:10] > entry.valued_on]
    notes = [f"Held on the day and sold since, so left as they were: {_names(sold)}."] if sold else []
    if not left_out:
        return notes
    if not entry.rest_by:
        raise _refuse(f"When one asset is revalued, every asset of its class is (AS 10 paragraph 39). Not here: {_names(left_out)}. Give each its fair value, or say by which day the "
                      "rest will have been revalued.")
    if entry.rest_by <= entry.valued_on:
        raise _refuse("The day the rest will have been revalued by has to be after this one.")
    return [*notes, f"Part of the class only, on a rolling basis (AS 10 paragraph 41). To be revalued by {day_text(entry.rest_by)}: {_names(left_out)}."]


def _revaluation(db, firm_id: str, entry: RevaluationIn) -> Plan:
    if entry.asset_category == INTANGIBLES:
        raise _refuse("An intangible asset is carried at its cost less amortisation and impairment (AS 26 paragraph 62), so it is not revalued.")
    pairs = _the_assets(db, firm_id, entry.client_id, entry.assets)
    other = [a for a, _ in pairs if a.get("asset_category") != entry.asset_category]
    if other:
        raise _refuse(f"Not of this class ({entry.asset_category}): {_names(other)}.")
    entries = value_changes_on(db, firm_id, entry.client_id, [a["id"] for a, _ in pairs])
    _on_the_day([a for a, _ in pairs], entry.valued_on, entries)
    notes = _the_whole_class(db, firm_id, entry, {str(a["id"]) for a, _ in pairs})
    worked = []
    for asset, asked in pairs:
        said: Optional[str] = None
        unimpaired: Optional[int] = None
        if asset.get("impairment_paise") and not value.is_revalued(asset) and asked.fair_value_paise > value.stands_at(asset):
            unimpaired, how = _unimpaired(db, asset, entries.get(str(asset["id"]), ()), entry.valued_on, asked.unimpaired_paise)
            said = how + " A rise up to that is income, and the rest is surplus (AS 28 paragraph 102)."
        change = _in_words(asset, lambda a=asset, k=asked, u=unimpaired: value.revalue(a, k.fair_value_paise, entry.treatment, unimpaired_paise=u))
        worked.append(_worked(asset, asked, change, value.REVALUATION, entry.valued_on, given=asked.fair_value_paise, basis=said))
    particulars = entry.model_dump(include={"valuer_name", "independent_valuer", "registered_valuer", "from_market_prices", "method", "rest_by", "note"})
    return Plan(value.REVALUATION, entry.valued_on, entry.client_id, tuple(worked), entry.asset_category, entry.treatment, particulars, tuple(notes))


def _recoverable(asked: Any) -> Optional[int]:
    given = [p for p in (asked.selling_price_paise, asked.value_in_use_paise) if p is not None]
    return max(given) if given else None


def _goodwill_is_said(pairs: Sequence[tuple[dict, Any]]) -> None:
    for asset, asked in pairs:
        if asset.get("asset_category") == INTANGIBLES and asked.goodwill is None:
            raise _refuse(f"Say whether {_said(asset)} is goodwill: a group's loss is taken from its goodwill first, and goodwill's is reversed only in one case (AS 28 paragraphs 87 and 108).")
        if asked.goodwill and asset.get("asset_category") != INTANGIBLES:
            raise _refuse(f"{_said(asset)} is recorded under {asset.get('asset_category')}, and goodwill is an intangible asset.")


def _how_it_was_found(entry: Any) -> dict:
    kept = entry.model_dump(mode="json", include={"reason", "unit_name", "selling_price_basis", "value_in_use_estimated", "discount_rate_percent", "earlier_discount_rate_percent",
                                                  "exceptional_event", "note", "together", "selling_price_paise", "value_in_use_paise"})
    kept["by_asset"] = {a.asset_id: a.model_dump(mode="json", include={"selling_price_paise", "value_in_use_paise", "goodwill"}, exclude_none=True) for a in entry.assets}
    return {k: v for k, v in kept.items() if v not in (None, {}, False)}


def _impairment(db, firm_id: str, entry: ImpairmentIn) -> Plan:
    pairs = _the_assets(db, firm_id, entry.client_id, entry.assets)
    entries = value_changes_on(db, firm_id, entry.client_id, [a["id"] for a, _ in pairs])
    _on_the_day([a for a, _ in pairs], entry.valued_on, entries)
    _goodwill_is_said(pairs)
    notes: list[str] = []
    to: dict[str, int] = {}
    if entry.together:
        unit = [value.InTheUnit(str(a["id"]), value.stands_at(a), bound_paise=_recoverable(k) or 0, goodwill=bool(k.goodwill)) for a, k in pairs]
        try:
            parts, left = value.allocate_loss(unit, _recoverable(entry) or 0)
        except ValueError as exc:
            raise _refuse(str(exc)) from exc
        to = {u.asset_id: u.stands_paise - parts[u.asset_id] for u in unit if parts[u.asset_id]}
        if left:
            notes.append(f"{rupee_text(left)} of the loss could be taken from no asset, because each is at the least it may be brought down to. No entry is made of it (AS 28 paragraphs 88 "
                         "and 92).")
        untouched_ones = [a for a, _ in pairs if str(a["id"]) not in to]
        if untouched_ones:
            notes.append(f"No part of the loss falls on {_names(untouched_ones)}.")
    else:
        alone = [a for a, k in pairs if k.goodwill]
        if alone:
            raise _refuse(f"{_said(alone[0])} is goodwill, which brings in no money of its own, so it is tested with the group it belongs to (AS 28 paragraph 79). Choose the group's assets together.")
        to = {str(a["id"]): _recoverable(k) or 0 for a, k in pairs}
    worked = [_worked(a, k, _in_words(a, lambda a=a: value.impair(a, to[str(a["id"])])), value.IMPAIRMENT, entry.valued_on, given=_recoverable(k)) for a, k in pairs if str(a["id"]) in to]
    return Plan(value.IMPAIRMENT, entry.valued_on, entry.client_id, tuple(worked), None, None, _how_it_was_found(entry), tuple(notes))


def _reversal(db, firm_id: str, entry: ImpairmentReversalIn) -> Plan:
    pairs = _the_assets(db, firm_id, entry.client_id, entry.assets)
    entries = value_changes_on(db, firm_id, entry.client_id, [a["id"] for a, _ in pairs])
    _on_the_day([a for a, _ in pairs], entry.valued_on, entries)
    _goodwill_is_said(pairs)
    goodwill = [a for a, k in pairs if k.goodwill]
    if goodwill and not entry.exceptional_event:
        raise _refuse(f"{_said(goodwill[0])} is goodwill. Its impairment is reversed only where an exceptional event from outside the business caused it and later events have undone that "
                      "event (AS 28 paragraph 108). Say what they were, or leave it out.")
    if goodwill and not entry.together:
        raise _refuse(f"{_said(goodwill[0])} is goodwill, so what can be recovered is worked for the group it belongs to. Choose the group's assets together (AS 28 paragraphs 79 and 106).")
    said: dict[str, str] = {}
    most: dict[str, int] = {}
    for asset, asked in pairs:
        if asset.get("impairment_paise"):
            most[str(asset["id"])], said[str(asset["id"])] = _unimpaired(db, asset, entries.get(str(asset["id"]), ()), entry.valued_on, asked.unimpaired_paise)
    notes: list[str] = []
    to: dict[str, int] = {}
    if entry.together:
        unit = []
        for asset, asked in pairs:
            stands, own = value.stands_at(asset), _recoverable(asked)
            bound = min(most.get(str(asset["id"]), stands), own if own is not None else most.get(str(asset["id"]), stands))
            unit.append(value.InTheUnit(str(asset["id"]), stands, bound_paise=bound, goodwill=bool(asked.goodwill)))
        try:
            parts = value.allocate_rise(unit, _recoverable(entry) or 0, goodwill_too=bool(entry.exceptional_event))
        except ValueError as exc:
            raise _refuse(str(exc)) from exc
        to = {u.asset_id: u.stands_paise + parts[u.asset_id] for u in unit if parts[u.asset_id]}
        if not to:
            raise _refuse("No asset of the group can be raised: none has an impairment left that can be reversed (AS 28 paragraph 107).")
        still = [a for a, _ in pairs if str(a["id"]) not in to]
        if still:
            notes.append(f"Nothing is reversed on {_names(still)}.")
    else:
        to = {str(a["id"]): _recoverable(k) or 0 for a, k in pairs}
    worked = [_worked(a, k, _in_words(a, lambda a=a: value.reverse_impairment(a, to[str(a["id"])], most.get(str(a["id"]), 0))), value.REVERSAL, entry.valued_on,
                      given=_recoverable(k), basis=said.get(str(a["id"]))) for a, k in pairs if str(a["id"]) in to]
    return Plan(value.REVERSAL, entry.valued_on, entry.client_id, tuple(worked), None, None, _how_it_was_found(entry), tuple(notes))


def _realised_by_use(db, asset: dict, entries: Sequence[dict], on: str) -> tuple[int, str]:
    """What the asset's use has realised of its surplus and has not been moved yet (AS 10 paragraph 44), and how that is worked out."""
    since = [e for e in entries if e["kind"] == value.REVALUATION]
    if not since or not since[0]["charges_from"]:
        return 0, ""
    first = since[0]
    month = str(first["charges_from"])[:7]
    edge = _edge(on)
    charged_to = charge.month_label(asset.get("depreciation_posted_through")) or ""
    through = min(charged_to, edge[0] if edge else charge.previous_month(on[:7]))
    if through < month:
        return 0, ""
    from services.fixed_asset_charges import charged_in
    charged = charged_in(db, asset, month, through)
    rest = [e for e in entries[entries.index(first):] if e["kind"] != value.TRANSFER]
    before = value.stands_at({**asset, **first["before"]})
    on_cost = before - untouched.stood_at(asset, rest, through, fixed_asset_shift_days.of_asset(db, asset))
    moved = sum(int(e.get("earnings_paise") or 0) for e in entries if e["kind"] == value.TRANSFER)
    return max(0, charged - on_cost - moved), (
        f"From {charge.month_words(month)} to {charge.month_words(through)} it was charged {rupee_text(charged)}, and on what it cost it would have been charged {rupee_text(on_cost)}"
        + (f". {rupee_text(moved)} was moved before." if moved else "."))


def _transfer(db, firm_id: str, entry: SurplusTransferIn) -> Plan:
    pairs = _the_assets(db, firm_id, entry.client_id, entry.assets)
    entries = value_changes_on(db, firm_id, entry.client_id, [a["id"] for a, _ in pairs])
    worked = []
    for asset, asked in pairs:
        own, sold_on = entries.get(str(asset["id"]), []), str(asset.get("disposal_date") or "")[:10]
        if asset.get("is_disposed") and entry.valued_on < sold_on:
            raise _refuse(f"{_said(asset)} was sold on {day_text(sold_on)}. Its surplus is realised by the sale, so date this on that day or after it.")
        if own and str(own[-1]["valued_on"])[:10] > entry.valued_on:
            raise _refuse(f"{_said(asset)}: its {named(own[-1])} is already after that day.")
        held, said = int(asset.get("revaluation_surplus_paise") or 0), ""
        amount = asked.amount_paise
        if amount is None and asset.get("is_disposed"):
            amount, said = held, "It was sold, so the whole of its surplus is realised."
        elif amount is None:
            used, said = _in_words(asset, lambda a=asset, o=own: _realised_by_use(db, a, o, entry.valued_on))
            amount = min(used, held)
        change = _in_words(asset, lambda a=asset, n=amount: value.transfer_surplus(a, n))
        left = held - change.earnings_paise
        worked.append(Worked(asset=asset, change=change, before={"revaluation_surplus_paise": held}, after={"revaluation_surplus_paise": left}, given_paise=asked.amount_paise,
                             notes=(said,) if said else (), basis=said or None))
    return Plan(value.TRANSFER, entry.valued_on, entry.client_id, tuple(worked), None, None, entry.model_dump(include={"note"}, exclude_none=True), ())


def work_out(db, firm_id: str, entry: Any) -> Plan:
    """What the entry would do, or a refusal in words. Writes nothing."""
    if entry.valued_on > ist_today().isoformat():
        raise _refuse("The day has not come yet. An entry is dated today or earlier.")
    fy = ist_fy_label(entry.valued_on)
    client = (db.table("clients").select("id, accounting_framework, ind_as_from_fy").eq("id", entry.client_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
    if client is None:
        raise _refuse("Client not found", 404)
    if ind_as_service.follows_ind_as(client, fy):
        raise _refuse(IND_AS.format(fy=fy))
    by_kind: dict[str, Callable[[Any, str, Any], Plan]] = {
        value.REVALUATION: _revaluation, value.IMPAIRMENT: _impairment, value.REVERSAL: _reversal, value.TRANSFER: _transfer}
    return by_kind[entry.kind](db, firm_id, entry)


# ── What is shown before it is recorded ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _charged_a_month(row: dict, month: str) -> tuple[Optional[int], Optional[int]]:
    """(the month's charge, the year's figure), or neither where the asset has no basis for one."""
    try:
        monthly, annual, _, _ = charge.month_charge(row, month)
    except ValueError:
        # No rate or life of its own and none in Schedule II: nothing can be charged on it, and the screen draws a dash and no figure.
        return None, None
    return monthly, annual


def _asset_shown(w: Worked) -> dict:
    change = w.change
    out = {"asset_id": w.asset["id"], "asset_code": w.asset.get("asset_code"), "asset_name": w.asset.get("asset_name"), "asset_category": w.asset.get("asset_category"),
           "given_paise": w.given_paise, "stood_at_paise": change.before_paise, "stands_at_paise": change.after_paise, "gross_paise": change.gross_paise,
           "accumulated_paise": change.accumulated_paise, "impairment_paise": change.impairment_paise, "surplus_paise": change.surplus_paise, "loss_paise": change.loss_paise,
           "gain_paise": change.gain_paise, "earnings_paise": change.earnings_paise, "notes": list(w.notes), "first_month": w.first_month,
           "useful_life_years": w.row_after.get("useful_life_years"), "month_charge_before_paise": None, "month_charge_paise": None}
    if w.first_month:
        out["month_charge_before_paise"], _ = _charged_a_month(w.asset, w.first_month)
        out["month_charge_paise"], _ = _charged_a_month(w.row_after, w.first_month)
    return out


def _entry_shown(db, firm_id: str, plan: Plan) -> list[dict]:
    """The journal's legs by ledger, as they will be posted: one row for each ledger and side."""
    lines = phase2_journal_service.asset_valuation_lines(db, [(w.asset, w.change) for w in plan.assets], firm_id, plan.client_id)
    ids = sorted({ln["account_id"] for ln in lines})
    names = {r["id"]: r["account_name"] for r in fetch_all_in(lambda: db.table("chart_of_accounts").select("id, account_name").eq("firm_id", firm_id), "id", ids,
                                                             label="chart_of_accounts.valuation")}
    by_ledger: dict[tuple[str, bool], int] = {}
    for ln in lines:
        key = (ln["account_id"], bool(ln["debit_paise"]))
        by_ledger[key] = by_ledger.get(key, 0) + ln["debit_paise"] + ln["credit_paise"]
    shown = [{"account_id": a, "account_name": names.get(a) or "", "debit_paise": n if debit else 0, "credit_paise": 0 if debit else n} for (a, debit), n in by_ledger.items()]
    return sorted(shown, key=lambda r: (not r["debit_paise"], r["account_name"]))


def _totals(plan: Plan) -> dict[str, int]:
    t = plan.totals
    return {"assets": len(plan.assets), "stood_at_paise": t.before_paise, "stands_at_paise": t.after_paise, "gross_paise": t.gross_paise, "accumulated_paise": t.accumulated_paise,
            "impairment_paise": t.impairment_paise, "surplus_paise": t.surplus_paise, "loss_paise": t.loss_paise, "gain_paise": t.gain_paise, "earnings_paise": t.earnings_paise}


def _ledgers_or_words(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except ValueError as exc:
        raise _refuse(str(exc)) from exc


def preview_value_change(db, firm_id: str, entry: Any) -> dict:
    """What the CA reads before saying yes. Nothing is written."""
    plan = work_out(db, firm_id, entry)
    _ask_the_locks(db, firm_id, plan.client_id, plan.valued_on)
    return {"kind": plan.kind, "title": WORDS[plan.kind], "valued_on": plan.valued_on, "charges_from": plan.charges_from, "asset_category": plan.asset_category,
            "treatment": plan.treatment, "assets": [_asset_shown(w) for w in plan.assets], "totals": _totals(plan), "notes": list(plan.notes),
            "entry": _ledgers_or_words(lambda: _entry_shown(db, firm_id, plan))}


# ── Recording it, and taking it back ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _ask_the_locks(db, firm_id: str, client_id: str, on: str) -> None:
    period_validation_service.validate_posting_date(firm_id, on)
    period_lock_service.assert_not_closed(db, firm_id, client_id, on)


def _refusal(exc: BaseException) -> HTTPException:
    """A database function's own refusal as the status it is; anything else goes on as it came."""
    said = error_code(exc)
    if said not in ("P0002", "55000", "23514"):
        raise exc
    first = (getattr(exc, "args", None) or [None])[0]
    words = getattr(exc, "message", None) or (first.get("message") if isinstance(first, dict) else None) or str(exc)
    return _refuse(str(words).strip(), {"P0002": 404, "55000": 409, "23514": 422}[said])


def _line(w: Worked) -> dict:
    c = w.change
    return {"asset_id": w.asset["id"], "version": w.asset.get("register_version") or 0, "given_paise": w.given_paise, "stood_at_paise": c.before_paise, "stands_at_paise": c.after_paise,
            "gross_paise": c.gross_paise, "accumulated_paise": c.accumulated_paise, "impairment_paise": c.impairment_paise, "surplus_paise": c.surplus_paise,
            "loss_paise": c.loss_paise, "gain_paise": c.gain_paise, "earnings_paise": c.earnings_paise, "before": w.before, "after": w.after}


def _write_the_register(db, firm_id: str, plan: Plan, by: Optional[str]) -> tuple[str, str]:
    """(the entry's id, its number), the register moved with it in one transaction. A number somebody else took in between is asked for again."""
    server = privileged_for(db)
    basis = {str(w.asset["id"]): w.basis for w in plan.assets if w.basis}
    entry = {"kind": plan.kind, "valued_on": plan.valued_on, "charges_from": plan.charges_from, "asset_category": plan.asset_category, "treatment": plan.treatment,
             "particulars": {**plan.particulars, **({"basis": basis} if basis else {}), "totals": _totals(plan)}, "created_by": by}
    lines = [_line(w) for w in plan.assets]
    for attempt in range(_ATTEMPTS):
        number = f"{NUMBERED}{next_sequence(server, 'fixed_asset_valuations', NUMBERED, firm_id=firm_id, client_id=plan.client_id):04d}"
        try:
            made = server.rpc("record_fixed_asset_valuation", {"p_firm_id": firm_id, "p_client_id": plan.client_id, "p_entry": {**entry, "valuation_no": number}, "p_lines": lines}).execute().data
            return str(made[0] if isinstance(made, list) else made), number
        except Exception as exc:  # noqa: BLE001 - a number just taken is asked for again, and a refusal of the function is a sentence
            if error_code(exc) == "23505" and attempt < _ATTEMPTS - 1:
                continue
            raise _refusal(exc) from exc
    raise RuntimeError("no number could be taken")  # pragma: no cover


def _turn(db, firm_id: str, client_id: str, valuation_id: str, back: bool, by: Optional[str]) -> None:
    try:
        privileged_for(db).rpc("turn_fixed_asset_valuation", {"p_firm_id": firm_id, "p_client_id": client_id, "p_valuation_id": valuation_id, "p_back": back, "p_by": by}).execute()
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        raise _refusal(exc) from exc


def _undo_what_was_written(db, firm_id: str, client_id: str, valuation_id: str, by: Optional[str]) -> None:
    """The journal could not be posted: the register goes back, and the entry that never reached the books goes with it."""
    _turn(db, firm_id, client_id, valuation_id, True, by)
    privileged_for(db).table("fixed_asset_valuations").delete().eq("id", valuation_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()


def _narration(plan: Plan) -> str:
    many = len(plan.assets) > 1
    what = f"{len(plan.assets)} assets" + (f" of {plan.asset_category}" if plan.asset_category else "") if many else _said(plan.assets[0].asset)
    return f"{WORDS[plan.kind]}: {what}, as on {day_text(plan.valued_on)}"


def record_value_change(db, firm_id: str, entry: Any, by: Optional[str]) -> dict:
    """Record it and post its journal, or neither."""
    plan = work_out(db, firm_id, entry)
    _ask_the_locks(db, firm_id, plan.client_id, plan.valued_on)
    lines = _ledgers_or_words(lambda: phase2_journal_service.asset_valuation_lines(db, [(w.asset, w.change) for w in plan.assets], firm_id, plan.client_id))
    made, number = _write_the_register(db, firm_id, plan, by)
    try:
        journal_id = phase2_journal_service.journal_for_asset_valuation(
            {"id": made, "valuation_no": number, "valued_on": plan.valued_on}, lines, _narration(plan), firm_id, plan.client_id, created_by=by)
    except Exception as exc:
        try:
            _undo_what_was_written(db, firm_id, plan.client_id, made, by)
        except Exception as undo:
            capture_posting_failure(undo, operation="fixed_asset_valuations.undo", firm_id=firm_id, client_id=plan.client_id, valuation_id=made)
            raise _refuse(f"The journal could not be posted and the register could not be put back, so {number} shows on the assets and not in the ledger. Take it back under Value changes "
                          "before recording it again.", 502) from exc
        raise
    privileged_for(db).table("fixed_asset_valuations").update({"journal_entry_id": journal_id}).eq("id", made).eq("firm_id", firm_id).eq("client_id", plan.client_id).execute()
    return {"id": made, "valuation_no": number, "kind": plan.kind, "valued_on": plan.valued_on, "charges_from": plan.charges_from, "journal_entry_id": journal_id, "totals": _totals(plan),
            "client_id": plan.client_id}


def _header(db, firm_id: str, valuation_id: str) -> dict:
    rows = privileged_for(db).table("fixed_asset_valuations").select("*").eq("id", valuation_id).eq("firm_id", firm_id).limit(1).execute().data or []
    if not rows:
        raise _refuse(NOT_FOUND, 404)
    return rows[0]


def value_change_of_firm(db, firm_id: str, valuation_id: str) -> dict:
    """The entry's own row, 404 where the firm has none by that id."""
    return _header(db, firm_id, valuation_id)


def _lines_of(db, header: Mapping[str, Any]) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("fixed_asset_valuation_lines").select("*").eq("valuation_id", header["id"]).eq("firm_id", header["firm_id"])
                     .eq("client_id", header["client_id"]), label="fixed_asset_valuation_lines.of_one")


def _live_journal(db, header: Mapping[str, Any]) -> Optional[str]:
    rows = (db.table("journal_entries").select("id").eq("firm_id", header["firm_id"]).eq("client_id", header["client_id"]).eq("source_type", JS.ASSET_VALUATION)
            .eq("source_id", header["id"]).eq("is_reversed", False).is_("reversal_of", "null").limit(1).execute().data) or []
    return rows[0]["id"] if rows else None


def take_back_value_change(db, header: dict, by: Optional[str]) -> dict:
    """Put each asset back to how it stood before the entry, and reverse its journal on the same day, or neither."""
    firm_id, client_id, on = header["firm_id"], header["client_id"], str(header["valued_on"])[:10]
    if header.get("taken_back_at"):
        raise _refuse(f"{header['valuation_no']} was already taken back.", 409)
    _ask_the_locks(db, firm_id, client_id, on)
    asset_ids = [ln["asset_id"] for ln in _lines_of(db, header)]
    made_at = (on, str(header.get("created_at") or ""))
    later = sorted({(str(e["valued_on"])[:10], str(e["created_at"] or ""), e["valuation_no"]) for entries in value_changes_on(db, firm_id, client_id, asset_ids).values() for e in entries
                    if e["id"] != header["id"] and (str(e["valued_on"])[:10], str(e["created_at"] or "")) > made_at})
    if later:
        raise _refuse(f"{later[-1][2]}, dated {day_text(later[-1][0])}, was recorded on the same asset after this one. Take that back first.", 409)
    _turn(db, firm_id, client_id, header["id"], True, by)
    entry_id = _live_journal(db, header)
    try:
        if entry_id:
            phase2_journal_service.reverse_entry(db, firm_id, entry_id, on, narration=f"{WORDS[header['kind']]} {header['valuation_no']} taken back", created_by=by)
    except Exception as exc:
        try:
            _turn(db, firm_id, client_id, header["id"], False, by)
        except Exception as again:
            capture_posting_failure(again, operation="fixed_asset_valuations.put_on_again", firm_id=firm_id, client_id=client_id, valuation_id=header["id"])
            raise _refuse(f"The journal of {header['valuation_no']} could not be reversed, and the register could not be moved again to agree with it. Reverse that journal from the ledger.", 502) from exc
        raise
    return {"id": header["id"], "valuation_no": header["valuation_no"], "taken_back": True, "client_id": client_id}


# ── What has been recorded ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _shown(header: Mapping[str, Any]) -> dict:
    kept = header.get("particulars") or {}
    return {"id": header["id"], "valuation_no": header["valuation_no"], "kind": header["kind"], "title": WORDS[header["kind"]], "valued_on": str(header["valued_on"])[:10],
            "charges_from": str(header["charges_from"])[:10] if header.get("charges_from") else None, "asset_category": header.get("asset_category"), "treatment": header.get("treatment"),
            "journal_entry_id": header.get("journal_entry_id"), "taken_back": bool(header.get("taken_back_at")), "totals": kept.get("totals") or {},
            "particulars": {k: v for k, v in kept.items() if k not in ("totals", "by_asset", "basis")}}


def value_changes_of_client(db, firm_id: str, client_id: str) -> list[dict]:
    """Every entry of a client, the latest first."""
    rows = fetch_all(
        lambda: privileged_for(db).table("fixed_asset_valuations").select(
            "id, valuation_no, kind, valued_on, charges_from, asset_category, treatment, particulars, journal_entry_id, created_at, taken_back_at")
        .eq("firm_id", firm_id).eq("client_id", client_id), label="fixed_asset_valuations.client")
    return [_shown(h) for h in sorted(rows, key=lambda h: (str(h["valued_on"])[:10], str(h["created_at"] or "")), reverse=True)]


def value_change_in_full(db, header: Mapping[str, Any]) -> dict:
    """An entry with what it did to each asset."""
    lines = _lines_of(db, header)
    names = {str(r["id"]): r for r in fetch_all_in(
        lambda: db.table("fixed_assets").select("id, asset_code, asset_name, asset_category").eq("firm_id", header["firm_id"]).eq("client_id", header["client_id"]), "id",
        [ln["asset_id"] for ln in lines], label="fixed_assets.valued_names")}
    kept = header.get("particulars") or {}
    given, basis = kept.get("by_asset") or {}, kept.get("basis") or {}
    shown = [{**{k: ln[k] for k in ("asset_id", "given_paise", "stood_at_paise", "stands_at_paise", "gross_paise", "accumulated_paise", "impairment_paise", "surplus_paise", "loss_paise",
                                    "gain_paise", "earnings_paise")},
              **{k: (names.get(str(ln["asset_id"])) or {}).get(k) for k in ("asset_code", "asset_name", "asset_category")}, "how": given.get(str(ln["asset_id"])) or {},
              "basis": basis.get(str(ln["asset_id"]))} for ln in lines]
    said = value_disclosure.of_one(value_disclosure.Entry(header=header, lines=lines, names={i: _said(r) for i, r in names.items()}))
    return {**_shown(header), "assets": sorted(shown, key=lambda r: str(r["asset_code"] or r["asset_name"] or "")), "said": said}
