"""
Closing stock as at a date, and the drill-down that foots (INV-01).

Two paths, one rule. public.stock_position_as_at (migration 363) is what
production runs — the answer is one row per item and the input is every
movement for years, so CLAUDE.md's reporting rule puts the aggregation in the
database. domain/reporting/stock_position.py is the identical rule for
everything with no DATABASE_URL, and tests/test_stock_position_parity_pg.py
holds the two identical.

The fallback is deliberate and not free: it reads the client's whole movement
history into Python, which is exactly what the rule forbids in production. It
exists because mock mode and local dev have no SQL functions at all, it logs
loudly when it is reached, and it is the reason the parity test exists.
"""
from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all_in, fetch_all_ordered
from core.ist_clock import ist_today
from domain.reporting import stock_position

_logger = logging.getLogger("caflow.stock_position")

# Column lists are written out AT THE CALL rather than held in a constant.
# test_backend_columns_exist_pg.py parses every select list and checks it
# against the real schema, and it can only read a literal — a name it has to
# resolve counts against the "unreadable" budget instead, columns unchecked.
# Of all the selects to leave unchecked, one feeding a stock statement that
# ties to the balance sheet is a poor candidate.

_PAGE = 1000


def _as_of(as_of: Optional[str]) -> str:
    """Today in IST when unasked. A stock statement dated by the server's UTC
    clock is dated yesterday for five and a half hours every night, which is
    the difference between including and excluding a 31 March movement."""
    if not as_of:
        return ist_today().isoformat()
    text = str(as_of)[:10]
    try:
        date.fromisoformat(text)
    except ValueError as _cause:
        raise HTTPException(status_code=422,
                            detail=f"as_of must be YYYY-MM-DD, got {as_of!r}") from _cause
    return text


def _fetch_movements(db, firm_id: str, client_id: str, as_of: str,
                     item_id: Optional[str] = None) -> list[dict]:
    """Every movement up to the date. OFFSET-paged for the same reason
    get_stock_ledger is: an un-paged PostgREST read silently caps at ~1000
    rows, and a truncated stock statement is a wrong stock statement that
    looks right."""
    def q():
        base = (db.table("inventory_stock_ledger").select("service_catalogue_id, movement_date, quantity_delta, value_delta_paise")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .lte("movement_date", as_of))
        if item_id:
            base = base.eq("service_catalogue_id", item_id)
        return base

    # The shared ordered reader (POST-A-045), for the reason stock_ageing_service gives: the order ends in `id`, so a movement that
    # ties on the date and the instant is read exactly once.
    return fetch_all_ordered(q, ("movement_date", "created_at"), label="stock_position.movements", page_size=_PAGE)


def _fetch_catalogue(db, firm_id: str, client_id: str) -> dict[str, dict]:
    rows = (db.table("service_catalogue").select("id, name, unit, hsn_sac, kind, is_active")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("kind", "good").execute().data) or []
    return {str(r["id"]): r for r in rows}


def position(db, firm_id: str, client_id: str, as_of: Optional[str] = None,
             item_id: Optional[str] = None) -> dict:
    """Closing stock per item as at a date. Tries the SQL aggregate first."""
    if not client_id:
        raise HTTPException(status_code=422,
                            detail="client_id is required — stock is client-owned")
    at = _as_of(as_of)

    if db is None:
        # No database at all — mock mode. An empty register in the right shape,
        # never a fabricated one.
        return {"as_of": at, "items": [], "total_value_paise": 0, "total_items": 0}

    if hasattr(db, "rpc"):
        try:
            res = db.rpc("stock_position_as_at", {
                "p_firm": firm_id, "p_client": client_id,
                "p_as_of": at, "p_item": item_id,
            }).execute()
            out = getattr(res, "data", None)
            if isinstance(out, dict) and "items" in out:
                return out
            raise ValueError(
                f"stock_position_as_at returned {type(out).__name__}, not a position")
        except Exception as e:                              # noqa: BLE001
            _logger.error("stock_position_as_at failed (%s %s %s) — falling back "
                          "to the Python rule: %s", firm_id, client_id, at, e)

    return stock_position.position(
        _fetch_movements(db, firm_id, client_id, at, item_id),
        at,
        _fetch_catalogue(db, firm_id, client_id),
    )


def opening_position(db, firm_id: str, client_id: str, start: str, end: str) -> dict:
    """Stock per item as the period from `start` to `end` opened: the day before's, and what was ENTERED as opening stock inside it.

    A client who joined on 1 April has no movement on the day before. What it brought is dated 1 April, and read off the day before alone it is not opening stock
    at all, so whatever is worked from the opening (the year's purchases, the goods a year made) carries the whole of it by mistake (POST-A-343)."""
    before = position(db, firm_id, client_id, date.fromordinal(date.fromisoformat(start).toordinal() - 1).isoformat())
    items = {str(r["service_catalogue_id"]): dict(r) for r in before.get("items") or []}
    for m in movement_totals(db, firm_id, client_id, start, end).get("movements") or []:
        if m.get("movement_type") != "opening":
            continue
        row = items.setdefault(str(m["service_catalogue_id"]), {"service_catalogue_id": m["service_catalogue_id"], "qty_units": "0", "value_paise": 0})
        row["value_paise"] = int(row.get("value_paise") or 0) + int(m.get("value_paise") or 0)
        row["qty_units"] = str(Decimal(str(row.get("qty_units") or "0")) + Decimal(str(m.get("qty") or "0")))
    return {**before, "items": list(items.values()), "total_value_paise": sum(int(r["value_paise"]) for r in items.values()), "total_items": len(items)}


def ledgers_opened_in(db, firm_id: str, client_id: str, account_ids: list[str], start: str, end: str) -> tuple[dict[str, int], Optional[str]]:
    """What opening-balance entries dated in the period put into each of these ledgers, and the last day one was dated: `opening_position`'s rule for a ledger.

    One line an item at most, and none after a client's first year. An entry later reversed is left out: its reversal takes the same sum off again."""
    if db is None or not account_ids:
        return {}, None

    def lines_q():
        return (db.table("journal_lines")
                .select("id, account_id, debit_paise, credit_paise, journal_entries!inner(firm_id, client_id, entry_type, entry_date, status, deleted_at, is_reversed)")
                .eq("journal_entries.firm_id", firm_id).eq("journal_entries.client_id", client_id).eq("journal_entries.entry_type", "Opening")
                .eq("journal_entries.status", "posted").eq("journal_entries.is_reversed", False).is_("journal_entries.deleted_at", "null")
                .gte("journal_entries.entry_date", start).lte("journal_entries.entry_date", end))
    out: dict[str, int] = {}
    last: Optional[str] = None
    for ln in fetch_all_in(lines_q, "account_id", account_ids, label="stock_position.opened_in"):
        out[str(ln["account_id"])] = out.get(str(ln["account_id"]), 0) + int(ln.get("debit_paise") or 0) - int(ln.get("credit_paise") or 0)
        last = max(last or "", str(ln["journal_entries"]["entry_date"])[:10])
    return out, last


def opening_for_item(db, firm_id: str, client_id: str, item_id: str,
                     before: Optional[str]) -> tuple[Decimal, int]:
    """The item's quantity and value as at the day BEFORE `before`, which is
    what the drill-down's balance column runs forward from.

    No `before` means no opening: the range starts at the beginning of the
    item's history, so the opening is nil rather than the whole position.
    """
    if not before:
        return Decimal("0"), 0
    day = str(before)[:10]
    try:
        prior = (date.fromisoformat(day).toordinal() - 1)
    except ValueError as _cause:
        raise HTTPException(status_code=422,
                            detail=f"start_date must be YYYY-MM-DD, got {before!r}") from _cause
    at = date.fromordinal(prior).isoformat()

    out = position(db, firm_id, client_id, at, item_id)
    for row in out.get("items") or []:
        if str(row.get("service_catalogue_id")) == str(item_id):
            return (Decimal(str(row.get("qty_units") or "0")),
                    int(row.get("value_paise") or 0))
    return Decimal("0"), 0


def movement_totals(db, firm_id: str, client_id: str, start: str, end: str) -> dict:
    """A period's stock movements totalled per item and movement kind, the posted production runs' yields, and how many runs are
    part-way through posting or reversal (POST-B-217, Form 3CD clause 35). Tries `public.stock_movement_totals` (migration 815)
    first; falls back to `domain/reporting/stock_movement_totals.py` over the rows, which is the same rule, pinned by
    `tests/test_stock_movement_totals_parity_pg.py`. The fallback reads the period's rows and is for mock mode and local
    development, as `position`'s is; it logs loudly when it is reached with a database that has the function."""
    from domain.reporting import stock_movement_totals

    if db is None:
        return {"movements": [], "yields": [], "runs_in_flight": 0}
    if hasattr(db, "rpc"):
        try:
            res = db.rpc("stock_movement_totals", {
                "p_firm": firm_id, "p_client": client_id, "p_from": start, "p_to": end,
            }).execute()
            out = getattr(res, "data", None)
            if isinstance(out, dict) and "movements" in out:
                return out
            raise ValueError(f"stock_movement_totals returned {type(out).__name__}, not totals")
        except Exception as e:                              # noqa: BLE001
            _logger.error("stock_movement_totals failed (%s %s %s..%s) — falling back to the Python rule: %s",
                          firm_id, client_id, start, end, e)

    def movements_q():
        return (db.table("inventory_stock_ledger").select("service_catalogue_id, movement_date, movement_type, quantity_delta, value_delta_paise")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .gte("movement_date", start).lte("movement_date", end))

    def runs_q():
        return (db.table("production_vouchers").select("id, production_date, finished_item_id, quantity_produced, status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .gte("production_date", start).lte("production_date", end))

    movements = fetch_all_ordered(movements_q, ("movement_date", "created_at"), label="stock_movement_totals.movements",
                                  page_size=_PAGE)
    runs = fetch_all_ordered(runs_q, ("production_date",), label="stock_movement_totals.runs", page_size=_PAGE)
    posted = [str(r["id"]) for r in runs if r.get("status") == "posted"]
    components = []
    if posted:
        def components_q():
            return (db.table("production_voucher_components").select("id, production_voucher_id, component_item_id, quantity")
                    .eq("firm_id", firm_id).eq("client_id", client_id))

        components = fetch_all_in(components_q, "production_voucher_id", posted, label="stock_movement_totals.components")
    return stock_movement_totals.totals(movements, runs, components, start, end)
