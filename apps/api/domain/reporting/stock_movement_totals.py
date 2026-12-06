"""A period's stock movements totalled by item and kind, and its production runs' yields (POST-B-217, Form 3CD clause 35).

TWO PATHS, ONE RULE. `public.stock_movement_totals` (migration 815) is what production runs: the answer is one row per item and
movement kind, and the input is every movement of the year, so CLAUDE.md's reporting rule puts the adding up in the database. This
module is the identical rule for everything with no database (mock mode, local development, the in-memory suite), and
`tests/test_stock_movement_totals_parity_pg.py` feeds the same rows to both and holds them identical.

WHAT IT ANSWERS, for movements and runs dated from `start` to `end` inclusive:

    movements       per (item, movement kind): net quantity, the increases and the decreases kept apart, net value, count. The
                    split matters twice over: a stock adjustment's excess and its shortage are separate answers in clause 35, and a
                    production run's reversal puts the components back (an increase) and takes the goods out (a decrease) under
                    one movement kind.
    yields          per (raw material, finished product) over the POSTED runs: how much of the material those runs used and how
                    much of the product they made. A run part-way through posting or reversal is not in it.
    runs_in_flight  how many runs dated in the period are part-way through posting or reversal.

Quantities are Decimal and leave as strings, values are whole paise, exactly as the SQL side's JSON reads back.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable

_IN_FLIGHT = ("posting", "reversing")


def _qty(v) -> Decimal:
    """NUMERIC(10,3) arrives from PostgREST as a string; never through a float."""
    if v is None or v == "":
        return Decimal("0")
    return Decimal(str(v))


def _within(day, start: str, end: str) -> bool:
    text = str(day or "")[:10]
    return bool(text) and start <= text <= end


def totals(movements: Iterable[dict], runs: Iterable[dict], components: Iterable[dict], start: str, end: str) -> dict:
    """The shape `public.stock_movement_totals` returns. `movements` are the client's `inventory_stock_ledger` rows, `runs` its
    `production_vouchers` and `components` those runs' `production_voucher_components`; this function applies the dates and the
    run statuses itself, so a caller cannot filter them a second, different way."""
    by_kind: dict[tuple[str, str], dict] = {}
    for m in movements:
        item = m.get("service_catalogue_id")
        if not item or not _within(m.get("movement_date"), start, end):
            continue
        key = (str(item), str(m.get("movement_type") or ""))
        acc = by_kind.setdefault(key, {"qty": Decimal("0"), "increase_qty": Decimal("0"), "decrease_qty": Decimal("0"),
                                       "value_paise": 0, "movements": 0})
        q = _qty(m.get("quantity_delta"))
        acc["qty"] += q
        if q > 0:
            acc["increase_qty"] += q
        elif q < 0:
            acc["decrease_qty"] -= q
        acc["value_paise"] += int(Decimal(str(m.get("value_delta_paise") or 0)))
        acc["movements"] += 1

    dated = [r for r in runs if _within(r.get("production_date"), start, end)]
    posted = {str(r["id"]): r for r in dated if r.get("status") == "posted"}
    by_pair: dict[tuple[str, str], dict] = {}
    for c in components:
        run = posted.get(str(c.get("production_voucher_id")))
        if run is None:
            continue
        key = (str(c["component_item_id"]), str(run["finished_item_id"]))
        acc = by_pair.setdefault(key, {"component_qty": Decimal("0"), "finished_qty": Decimal("0"), "runs": 0})
        acc["component_qty"] += _qty(c.get("quantity"))
        acc["finished_qty"] += _qty(run.get("quantity_produced"))
        acc["runs"] += 1

    return {
        "movements": [
            {"service_catalogue_id": item, "movement_type": kind, "qty": str(a["qty"]),
             "increase_qty": str(a["increase_qty"]), "decrease_qty": str(a["decrease_qty"]),
             "value_paise": a["value_paise"], "movements": a["movements"]}
            for (item, kind), a in sorted(by_kind.items())
        ],
        "yields": [
            {"component_item_id": comp, "finished_item_id": fin, "component_qty": str(a["component_qty"]),
             "finished_qty": str(a["finished_qty"]), "runs": a["runs"]}
            for (comp, fin), a in sorted(by_pair.items())
        ],
        "runs_in_flight": sum(1 for r in dated if r.get("status") in _IN_FLIGHT),
    }
