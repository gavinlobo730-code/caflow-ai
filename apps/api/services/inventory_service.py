"""
Inventory costing engine — AS-2 paragraph 16 valuation for stock-tracked
(kind='good') Product/Service catalogue items.

TWO COST FORMULAS, AND ONE FUNCTION FORKS ON THEM (INV-02). AS-2 paragraph 16
permits the weighted average or first-in, first-out, and paragraph 16 makes
the choice a property of the ENTERPRISE'S inventories — so it is a per-client
policy on `clients.inventory_costing_method`, resolved through
`domain/inventory/costing.py`, and no caller may pick one per movement.

A RECEIPT COSTS THE SAME EITHER WAY. Every stock-IN movement (purchase,
opening balance) adds its own exact total cost to the running value and
recomputes the average cost per unit from that total (never re-derived from a
rounded per-unit figure — see _compute_stock_in), whichever formula is in
force. Only the stock-OUT movement differs: it prices the outgoing units at
the CURRENT average, or off the OLDEST layers first under FIFO. That is why
the fork is confined to `record_stock_out` / `_compute_stock_out_fifo`, why
the oversold-absorb split and the force-close are common to both, and why
`domain/reporting/stock_position.py` needs no knowledge of the formula at all.

inventory_stock_ledger (migration 188) is the authoritative, append-only
audit trail: each row's running_qty_units / running_value_paise are computed
from the PREVIOUS row's running totals plus this movement's delta — never
from service_catalogue's cached stock_qty_units/avg_cost_paise, which exist
only for fast reads and are kept in sync as a side effect of each insert
here. This avoids rounding drift accumulating across many small movements
(see the "force-close at zero" comment in _compute_stock_out).

All money is integer paise (CLAUDE.md). Quantity uses Decimal (matching the
NUMERIC(10,3) columns) — quantity is not money, but Decimal still avoids the
float-imprecision class of bug for the same reason paise avoids it for money.

Stock-tracking failures must NEVER block the sale/purchase they're attached
to — record_stock_out never raises, even for an item with no stock history
yet (it records the movement as "oversold" from a zero baseline instead of
skipping; see record_stock_out's own docstring). The core sales-invoice /
purchase-bill posting flows this plugs into were live production code
before inventory existed; nothing here may regress them.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
import functools
from collections import Counter
from types import MappingProxyType
from typing import Iterable, Mapping, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all_in, fetch_all_ordered
from core.db_provider import privileged_for
from core.ist_clock import ist_today, ist_date_of
from core.observability import capture_posting_failure
from domain.accounting import centre_legs
from domain.accounting import journal_source as JS
from domain.currency.lines_in_rupees import in_rupees
from domain.inventory import costing
from domain.inventory import landed_cost as landed
from domain.inventory import note_goods
from domain.inventory import stock_effect as stock_effects
from domain.inventory import stock_resume
from domain.inventory import write_off_credit

_logger = logging.getLogger("caflow.inventory")


def _note_unresolved_catalogue_ids(document: str, wanted: list, resolved: list) -> None:
    """Say, in the log, that a document line named an item this client does not hold.

    Since the lookup is made under the firm (engineering-28) AND the client (the
    catalogue is the client's, POST-A-109) an id that is not this client's, or no
    longer exists, resolves to nothing and the line is not a goods line here: it
    moves no stock and earns no cost-of-goods entry. That is the right outcome and it
    used to be invisible, because the same id was silently processed against whichever
    firm or client owned it. Only the COUNT is logged: an id the client does not own is
    not the client's to be told about, and a service line, which does resolve, is not
    counted.
    """
    missing = len(wanted) - len(resolved)
    if missing > 0:
        _logger.warning(
            "%s: %d line item id(s) did not resolve to an item of this firm and "
            "client and moved no stock", document, missing)


def _round_paise(value) -> int:
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _compute_stock_in(prev_qty: Decimal, prev_value_paise: int, quantity: Decimal, total_cost_paise: int) -> dict:
    """Pure moving-average math for a stock-IN movement. No I/O.

    new average = (prior value + this movement's exact total cost) / new qty
    — computed from the exact total, never from qty * a rounded unit cost,
    so the average never drifts across repeated stock-ins.

    task #103 (oversold absorb + COGS true-up): while prev_qty <= 0 — an
    oversold position, force-closed to prev_value_paise == 0 by
    _compute_stock_out — this stock-in is at least partly REPLENISHING units
    that were already sold at an assumed cost (Rs 0, since the sale had
    nothing to price them at) before their real cost was known. That
    covering portion's cost must NOT become "value on hand": the quantity it
    corresponds to is already gone. It comes back out as `trueup_paise` —
    the real cost of those already-sold units — for the caller to post as a
    Dr COGS correcting entry (mirroring mainstream ERPs: QuickBooks assigns
    Rs 0 average cost to an oversold item, then "posts... an adjustment
    entry to both COGS and inventory assets" once the bill arrives;
    Microsoft Dynamics names this exact mechanism "Adjusting Transaction for
    the Oversold Inventory Item" — reverse the estimated-cost posting,
    repost at the real cost). Only the portion of this stock-in beyond what
    clears the deficit is genuine new on-hand stock, valued at its own real
    cost — this mirrors _compute_stock_out's existing force-close invariant
    (qty <= 0 always pairs with value == 0) instead of contradicting it.
    """
    if quantity <= 0:
        raise ValueError("Stock-in quantity must be positive.")
    if total_cost_paise < 0:
        raise ValueError("Stock-in cost cannot be negative.")
    new_qty = prev_qty + quantity
    unit_cost = _round_paise(total_cost_paise / quantity)

    deficit_qty = min(quantity, -prev_qty) if prev_qty < 0 else Decimal(0)
    trueup_paise = _round_paise(unit_cost * deficit_qty) if deficit_qty > 0 else 0

    if new_qty <= 0:
        # Still oversold (or exactly zeroed out) after this stock-in — the
        # whole movement covers the deficit; none of it is value on hand.
        return {
            "quantity_delta": quantity,
            "unit_cost_paise": unit_cost,
            "value_delta_paise": 0,
            "running_qty_units": new_qty,
            "running_avg_cost_paise": 0,
            "running_value_paise": 0,
            "trueup_paise": total_cost_paise,
        }

    # Any deficit is now fully cleared; the remainder is genuine new stock.
    # prev_value_paise is always 0 here whenever prev_qty <= 0 (force-close
    # invariant), so when there was no deficit at all (prev_qty >= 0,
    # deficit_qty == 0, trueup_paise == 0) this reduces to exactly the
    # original formula: new_value = prev_value_paise + total_cost_paise.
    excess_value = total_cost_paise - trueup_paise
    new_value = prev_value_paise + excess_value
    new_avg = _round_paise(new_value / new_qty)
    return {
        "quantity_delta": quantity,
        "unit_cost_paise": unit_cost,
        "value_delta_paise": excess_value,
        "running_qty_units": new_qty,
        "running_avg_cost_paise": new_avg,
        "running_value_paise": new_value,
        "trueup_paise": trueup_paise,
    }


def _compute_stock_out(prev_qty: Decimal, prev_value_paise: int, prev_avg_paise: int, quantity: Decimal) -> dict:
    """Pure moving-average math for a stock-OUT movement. No I/O. Prices the
    outgoing units at the CURRENT moving-average cost.

    Force-closes the running value to exactly 0 once quantity reaches zero
    (or goes negative, i.e. oversold beyond recorded stock) rather than
    subtracting quantity * prev_avg — many small sales at a rounded per-unit
    cost would otherwise leave a stray nonzero value hanging off a
    zero/negative quantity forever.
    """
    if quantity <= 0:
        raise ValueError("Stock-out quantity must be positive.")
    new_qty = prev_qty - quantity
    out_value = _round_paise(quantity * prev_avg_paise)
    # Force-close: when the quantity is exhausted (or oversold), the movement
    # relieves EXACTLY what was on the books — value_delta = -prev_value, not
    # -(qty × avg). The two differ by the rounding residue (or, on an
    # oversell, by the whole phantom cost of units that never had value), and
    # value_delta drives the COGS journal — the old -(qty × avg) delta posted
    # COGS for value the ledger never held, driving the Inventory GL negative
    # while the ledger's running value force-closed to 0. With this, the
    # deltas always sum to the running value.
    if new_qty <= 0:
        out_value = prev_value_paise
    new_value = 0 if new_qty <= 0 else prev_value_paise - out_value
    new_avg = _round_paise(new_value / new_qty) if new_qty > 0 else 0
    return {
        "quantity_delta": -quantity,
        "unit_cost_paise": prev_avg_paise,
        "value_delta_paise": -out_value,
        "running_qty_units": new_qty,
        "running_avg_cost_paise": new_avg,
        "running_value_paise": new_value,
    }


def _compute_stock_out_fifo(prev_qty: Decimal, prev_value_paise: int,
                            quantity: Decimal, layers) -> dict:
    """Pure FIFO math for a stock-OUT movement. No I/O. Prices the outgoing
    units off the OLDEST layers first (AS-2 paragraph 16's first-in, first-out
    cost formula) instead of at the current weighted average.

    THE SHAPE IS THE MOVING AVERAGE'S, DELIBERATELY. Only the NUMBER differs:
    `value_delta_paise` still drives the COGS journal and still sums to the
    running value, `running_avg_cost_paise` is still the value on hand over
    the quantity on hand (under FIFO that is the layer-weighted average, which
    is what a register should show), and the force-close at zero is unchanged.
    That is what lets one posting path, one ledger and one closing-stock
    function serve both formulas — and it is why
    `domain/reporting/stock_position.py` needs no change at all.

    The issue's cost is CLAMPED to what the books hold, the same discipline
    `record_stock_out_at_value` applies: layers are replayed from the ledger
    and the running value is chained on it, so the two agree — but a clamp is
    the difference between a rounding residue and a running value that has
    gone negative, and only one of those is recoverable.
    """
    if quantity <= 0:
        raise ValueError("Stock-out quantity must be positive.")
    new_qty = prev_qty - quantity
    issue = costing.consume(layers, quantity)
    out_value = min(issue.value_paise, prev_value_paise)
    # Force-close — see _compute_stock_out. Identical rule, identical reason:
    # when the quantity is exhausted the movement relieves EXACTLY what was on
    # the books, so the deltas always sum to the running value.
    if new_qty <= 0:
        out_value = prev_value_paise
    new_value = 0 if new_qty <= 0 else prev_value_paise - out_value
    new_avg = _round_paise(new_value / new_qty) if new_qty > 0 else 0
    return {
        "quantity_delta": -quantity,
        # What this issue actually cost per unit — NOT the running average.
        # Under FIFO the two differ, and this column is the one a purchase
        # return prices itself off (_sale_unit_cost_for_return).
        "unit_cost_paise": _round_paise(Decimal(out_value) / quantity),
        "value_delta_paise": -out_value,
        "running_qty_units": new_qty,
        "running_avg_cost_paise": new_avg,
        "running_value_paise": new_value,
    }


def ledger_writer(request_db):
    """The client the stock ledger and the item's cached stock figures are WRITTEN with: the privileged one where there is one,
    the caller's own where there is no other (a test double), and None staying None. The ledger's running totals
    are what every later movement chains from and its deltas are what closing stock is summed from and what ties to the
    Inventory control account, and `service_catalogue.stock_qty_units`, `avg_cost_paise` and `stock_version` are a copy of
    its last row (what the catalogue's Stock column, the product form's "stock already started" gate, the item block of the
    item ledger and the stock reconciliation show or compare; the stock register, the reorder check and the next movement's
    cost read the LEDGER, not the copy), so a signed-in session will not be allowed to write either (migrations that follow
    take the writes away). Every route that reaches a posting here
    has already checked the caller's access to the client. The privileged client carries no row security, so each statement
    it runs here names the firm and the client itself: the compare-and-set on the item (which used to lean on row security
    to confine it to the caller's own clients) names both, and an item that is not this client's matches nothing, exactly as
    an item the caller could not see did. Reads stay on the caller's client."""
    if not request_db:
        return request_db
    from core import db_provider
    return db_provider.service_db_or_none() or request_db


def _last_ledger_row(db, service_catalogue_id: str) -> Optional[dict]:
    """The row every new movement chains its running totals from.

    INSERTION order (created_at), NOT movement_date: each row's running
    totals are computed once, at insert time, from the row inserted before
    it. Ordering by movement_date here made a BACKDATED document — a bill
    dated July 1 received on July 15, after a July-10 sale was already
    recorded — permanently fall out of the chain: the next movement's
    "previous row" was still the July-10 sale (later movement_date), so the
    backdated purchase's quantity and value vanished from every future
    running total (and from the service_catalogue cache) while its journal
    stayed on the GL. Late entry of documents is routine for CAs; chaining
    strictly by when each movement was RECORDED keeps the running ledger,
    the cache, and the GL consistent — the standard perpetual-system
    behaviour (cost applied as at time of recording). movement_date remains
    the document's own "as of" date for display/filtering."""
    resp = (
        db.table("inventory_stock_ledger")
        .select("running_qty_units, running_value_paise, running_avg_cost_paise")
        .eq("service_catalogue_id", service_catalogue_id)
        .order("created_at", desc=True)
        # Two rows recorded in one instant resolve to the same one every time, and to the one the stock register shows
        # (`public.stock_latest_rows`, migration 588, breaks the tie the same way: POST-A-435).
        .order("id", desc=True)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def resolve_costing_policy(db, client_id: str) -> "costing.CostingPolicy":
    """Which cost formula this client's books are kept on (AS-2 paragraph 16).

    Resolved ONCE PER DOCUMENT by the posting paths and handed down to each
    line — `clients` is one Singapore-to-Mumbai round trip (CLAUDE.md,
    "Reporting performance") and an invoice has as many lines as it has
    lines. `CostingPolicy` carries the client it belongs to so a line can
    refuse a policy that is not its own; see `record_stock_out`.

    A client with nothing recorded reads as the weighted average, and that is
    not a guess — see `costing.UNRECORDED_MEANS`.
    """
    try:
        rows = (
            db.table("clients").select("id, inventory_costing_method")
            .eq("id", client_id).limit(1).execute().data
        )
    except Exception as e:
        # Never block the document. A client row that cannot be read means
        # the formula in force is the one every book in this product has
        # always been kept on.
        capture_posting_failure(e, operation="resolve_costing_policy", client_id=client_id)
        rows = None
    recorded = (rows[0].get("inventory_costing_method") if rows else None)
    return costing.policy_for(client_id, recorded)


def _policy(db, client_id: str, policy) -> "costing.CostingPolicy":
    """The policy to price this movement on — resolved, or the caller's own.

    A POLICY BELONGING TO ANOTHER CLIENT IS REFUSED. AS-2 paragraph 16 assigns
    the cost of the inventories by one formula and AS-1 paragraph 10(b) keeps
    a policy consistent, so a
    per-movement choice is not something this engine accepts; passing one down
    is a cached READ, and carrying the client id is what keeps it a cached
    read however the plumbing is later rearranged. The alternative — a bare
    string parameter — is one refactor away from a caller picking a formula.
    """
    if policy is None:
        return resolve_costing_policy(db, client_id)
    if str(policy.client_id) != str(client_id):
        raise ValueError(
            f"A cost formula belongs to a client: this movement is client "
            f"{client_id} and the policy passed is client {policy.client_id}'s.")
    return policy


def movements_still_in_play(db, service_catalogue_id: str) -> tuple[list[dict], Decimal]:
    """The item's movements since it last ran out, in the order they were recorded, and how many units it was short by then. What
    `_open_layers` replays for the cost, and `write_off_credit_service` for the bills the units on hand came on (POST-B-223)."""
    from core.db_paging import fetch_all

    watermark = None
    watermark_id = None
    opening_deficit = Decimal(0)
    try:
        wm_rows = (
            db.table("inventory_stock_ledger")
            .select("id, created_at, running_qty_units")
            .eq("service_catalogue_id", service_catalogue_id)
            .lte("running_qty_units", 0)
            .order("created_at", desc=True).order("id", desc=True).limit(1).execute().data
        )
        wm_qty = (Decimal(str(wm_rows[0].get("running_qty_units") or 0))
                  if wm_rows else None)
        if wm_qty is not None and wm_qty <= 0:
            watermark = wm_rows[0].get("created_at")
            watermark_id = wm_rows[0].get("id")
            # THE WATERMARK CARRIES ITS OWN DEFICIT. A force-close at exactly
            # zero starts the replay clean, but a row force-closed BELOW zero
            # is an oversell: its value is zero and its quantity is not, and
            # the next receipt clears that deficit before any of it becomes
            # stock on hand (`_compute_stock_in`'s absorb split). Starting the
            # replay at zero instead would turn that receipt into a layer of
            # its whole quantity and value units that were already sold.
            opening_deficit = -wm_qty
    except Exception as e:
        capture_posting_failure(e, operation="_open_layers.watermark",
                                service_catalogue_id=service_catalogue_id)

    def _q():
        q = (
            db.table("inventory_stock_ledger")
            # `running_value_paise` is read for the WRITE-DOWN branch only:
            # a movement that changes value and not quantity re-costs every
            # layer to the new carrying amount, and taking that from the row
            # itself is what keeps the layers tied to the books exactly.
            .select("id, created_at, quantity_delta, value_delta_paise, "
                    "running_value_paise, movement_type, source_type, source_id")
            .eq("service_catalogue_id", service_catalogue_id)
        )
        # >= rather than >, because `gte` is the comparison every driver and
        # double in this codebase implements; the watermark row itself is
        # dropped below. It is the force-close, so it contributes nothing.
        return q.gte("created_at", watermark) if watermark else q

    rows = fetch_all(_q, key="id", label="inventory.fifo_layers")
    # fetch_all orders by id; the replay must be in INSERTION order, which is
    # what `_last_ledger_row` chains the running totals in.
    rows.sort(key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")))
    # Dropped by ID, not by timestamp: two rows sharing a `created_at` would
    # otherwise both go, and the second of them is a real movement. The
    # timestamp is what the query can filter on; the id is what identifies the
    # row — which is what makes the whole watermark an optimisation that can
    # only narrow the read and never change the answer.
    if watermark_id:
        rows = [r for r in rows if str(r.get("id")) != str(watermark_id)]
    return rows, opening_deficit


def _open_layers(db, service_catalogue_id: str, prev: Optional[dict]) -> tuple:
    """The receipts still on hand for this item, oldest first — FIFO's input.

    DERIVED FROM THE LEDGER, NEVER STORED (see `costing.layers_from_movements`
    for why). The replay starts at the most recent row whose running quantity
    was at or below ZERO, because the force-close invariant pairs that with a
    running value of exactly zero: every layer is consumed there, so nothing
    before it can matter. That is what bounds the read for a fast-moving item
    — an item that sells out is replayed from its last sell-out, not from the
    day it was created.

    THE WATERMARK QUERY CAN ONLY NARROW, NEVER CORRUPT. Its answer is
    re-checked in Python before it is used, and ignored if it does not
    actually hold a quantity at or below zero, so a filter that behaves
    differently on some driver costs a longer read and never a wrong price.
    """
    if prev is None:
        return ()
    rows, opening_deficit = movements_still_in_play(db, service_catalogue_id)
    position = costing.layers_from_movements(rows, opening_deficit=opening_deficit)
    prev_qty = Decimal(str(prev.get("running_qty_units") or 0))
    if position.quantity != prev_qty:
        # A QUANTITY DISAGREEMENT IS NOT A ROUNDING DIFFERENCE. The value one
        # below is expected on a cancellation reversal and is re-based; this
        # one means the replay reconstructed a different number of units from
        # the same rows the running totals were chained on, and the re-base
        # would then spread the right value over the wrong quantity — which is
        # exactly the shape the watermark's own oversold deficit had before it
        # was carried. Logged loudly rather than absorbed.
        _logger.warning(
            "_open_layers: service_catalogue_id=%s FIFO replay holds %s units "
            "but the ledger holds %s — the layers do not describe this item's "
            "position and the next issue will be priced off them",
            service_catalogue_id, position.quantity, prev_qty,
        )
    prev_value = int(prev.get("running_value_paise") or 0)
    if costing.value_of(position.layers) != prev_value:
        _logger.warning(
            "_open_layers: service_catalogue_id=%s FIFO layers total %d but the "
            "ledger holds %d — re-basing the layers on the books "
            "(a cancellation reversal prices itself at the original value, "
            "which is not a first-in first-out concept)",
            service_catalogue_id, costing.value_of(position.layers), prev_value,
        )
        return costing.rebase(position.layers, prev_value)
    return position.layers


class _StockCASConflict(Exception):
    """Internal signal (task #241): another concurrent movement on the same
    item already claimed service_catalogue.stock_version between our read
    and our write attempt — the caller must re-read fresh state and retry.
    See _with_stock_cas_retry."""


def _read_stock_version(db, service_catalogue_id: str) -> int:
    row = (
        db.table("service_catalogue").select("stock_version")
        .eq("id", service_catalogue_id).limit(1).execute().data
    )
    return int((row[0].get("stock_version") if row else None) or 0)


def _with_stock_cas_retry(fn, *, max_attempts: int = 6):
    """Runs `fn()` — a zero-arg closure that reads the current stock state,
    computes a movement, and calls _insert_and_cache — retrying whenever a
    concurrent movement on the same item wins the compare-and-set race
    (_StockCASConflict), up to max_attempts. Raises HTTPException(409) once
    exhausted; every current caller of the functions that use this already
    wraps its own top-level call in try/except Exception and fails soft
    (this module's docstring: "Stock-tracking failures must NEVER block the
    sale/purchase they're attached to"), so a raised 409 here is only ever
    logged, not propagated to block the document — mirroring the established
    CAS-retry pattern in services/purchase_payment_service.py (task #148)
    and services/bank_posting_service.py (task #220) for the same class of
    lost-update race."""
    for _attempt in range(max_attempts):
        try:
            return fn()
        except _StockCASConflict:
            continue
    raise HTTPException(status_code=409, detail="Stock ledger is being updated concurrently — please retry.")


def _insert_and_cache(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    movement_type: str, calc: dict, source_type: Optional[str], source_id: Optional[str],
    reference_no: Optional[str], created_by: Optional[str], expected_version: int,
    costing_method: str,
) -> dict:
    """Lost-update guard (task #241): two concurrent movements on the SAME
    item both reading the same _last_ledger_row before either writes would
    otherwise both insert a ledger row chained from identical stale totals,
    and race to overwrite service_catalogue's cache — silently dropping one
    movement's effect (oversell goes undetected, moving-average cost
    corrupted). CAS-claims service_catalogue.stock_version FIRST — an
    INTEGER counter, not the NUMERIC(10,3) stock_qty_units cache itself,
    which can round-trip through Postgres in a different string form than
    what was written and make a string-equality guard unreliable — and only
    once that succeeds is the append-only ledger row inserted.

    expected_version == 0 also matches a row whose stock_version is NULL/
    missing (a legacy row from before this column existed, or an in-memory
    test double that never set it) — semantically the same "never
    written" state as an explicit 0.
    """
    claimed_version = expected_version + 1
    update_payload = {
        "stock_qty_units": str(calc["running_qty_units"]),
        "avg_cost_paise": calc["running_avg_cost_paise"],
        "stock_version": claimed_version,
    }
    # The item's cache is written with the privileged client and NAMES the firm and the client: the statement used to lean on
    # row security to confine it to the caller's clients, and the privileged client has none (POST-A-327).
    claim = (
        ledger_writer(db).table("service_catalogue").update(update_payload)
        .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("stock_version", expected_version)
        .execute()
    )
    if not claim.data and expected_version == 0:
        # A row whose stock_version is NULL/missing (a legacy row from
        # before this column existed, or an in-memory test double that
        # never set it) never matches .eq("stock_version", 0) — try the
        # NULL form too before concluding a real conflict.
        claim = (
            ledger_writer(db).table("service_catalogue").update(update_payload)
            .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .is_("stock_version", "null")
            .execute()
        )
    if not claim.data:
        raise _StockCASConflict(service_catalogue_id)

    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "service_catalogue_id": service_catalogue_id,
        "movement_date": movement_date,
        "movement_type": movement_type,
        "quantity_delta": str(calc["quantity_delta"]),
        "unit_cost_paise": calc["unit_cost_paise"],
        "value_delta_paise": calc["value_delta_paise"],
        "running_qty_units": str(calc["running_qty_units"]),
        "running_avg_cost_paise": calc["running_avg_cost_paise"],
        "running_value_paise": calc["running_value_paise"],
        "source_type": source_type,
        "source_id": source_id,
        "reference_no": reference_no,
        "created_by": created_by,
        # WHICH FORMULA WAS IN FORCE when this movement was priced (migration
        # 394). Required rather than defaulted, because a call site that
        # forgets it would stamp the DB default on a row the other formula
        # priced — and this column is what makes a change of accounting
        # policy derivable (AS-5 paragraph 32) instead of remembered. It
        # records the POLICY, not the mechanism: a cancellation reversal
        # prices itself at the original value under either formula and is
        # still stamped with the one in force.
        "costing_method": costing_method,
        # Stamped explicitly (not left to the DB default) because
        # _last_ledger_row chains running totals by insertion order — an
        # explicit microsecond timestamp keeps that ordering deterministic
        # and identical between production and the in-memory test doubles.
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        inserted = ledger_writer(db).table("inventory_stock_ledger").insert(row).execute()
    except Exception:
        # THE CLAIM ABOVE ALREADY MOVED THE CACHE (ledger POST-A-321). The ledger is what every later movement chains from and
        # what closing stock is summed from; the item's cached quantity and cost are a copy of its tail. A refused insert
        # (a constraint, a network error) left the copy AHEAD of the chain, and every caller swallows this failure by design
        # (a sale must still issue), so the stock screen showed a movement the ledger never recorded. Put the copy back to the
        # ledger's tail, then raise as before so the caller reports it.
        _restore_stock_cache_from_ledger(db, service_catalogue_id, claimed_version=claimed_version,
                                         firm_id=firm_id, client_id=client_id)
        raise
    return inserted.data[0] if inserted.data else row


def _restore_stock_cache_from_ledger(db, service_catalogue_id: str, *, claimed_version: int, firm_id: str, client_id: str) -> None:
    """Put an item's cached quantity and average cost back to what its ledger's last row says, after a movement claimed the
    cache and then failed to record itself. The restore is a compare-and-set on the version the failed movement wrote
    (`claimed_version`), so a movement that has since claimed the item has already rewritten the cache from the ledger and is
    left alone; it writes the version one further on, so the counter only ever moves forward. An item with no ledger row has
    a cache of nothing, which is what the ledger says. Best-effort and reported: a failure here leaves the copy ahead, which is
    the state this function exists to end, so it is never silent."""
    try:
        tail = _last_ledger_row(db, service_catalogue_id)
        restored = {
            "stock_qty_units": str(tail["running_qty_units"]) if tail else "0",
            "avg_cost_paise": int(tail.get("running_avg_cost_paise") or 0) if tail else 0,
            "stock_version": claimed_version + 1,
        }
        (ledger_writer(db).table("service_catalogue").update(restored)
         .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", client_id)
         .eq("stock_version", claimed_version).execute())
    except Exception as swallowed:
        capture_posting_failure(
            swallowed, operation="_insert_and_cache.restore_cache",
            service_catalogue_id=service_catalogue_id,
        )


def _set_ledger_journal_entry_id(db, ledger_row_id: Optional[str], journal_entry_id: Optional[str]) -> None:
    """Backfill inventory_stock_ledger.journal_entry_id once the COGS/
    Inventory/return journal for this movement (or batch of movements) is
    known — the column exists from migration 188 but a movement is always
    recorded BEFORE its journal is posted, so it can only be set after the
    fact. Best-effort: a failure here never affects the movement or journal
    that already succeeded, it only degrades this cross-reference."""
    if not ledger_row_id or not journal_entry_id:
        return
    try:
        ledger_writer(db).table("inventory_stock_ledger").update(
            {"journal_entry_id": journal_entry_id}
        ).eq("id", ledger_row_id).execute()
    except Exception as e:
        capture_posting_failure(
            e, operation="_set_ledger_journal_entry_id",
            ledger_row_id=ledger_row_id, journal_entry_id=journal_entry_id,
        )


def seed_opening_balance(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    opening_qty, opening_cost_paise, created_by: Optional[str] = None,
    policy=None,
) -> Optional[dict]:
    """Idempotent — a no-op if an opening row already exists for this item
    (the product form may re-save without changing opening stock) or if
    opening qty/cost are not both set. Also posts (and links, via
    _set_ledger_journal_entry_id) a Dr Inventory / Cr Opening Balance Equity
    journal for the movement — see post_opening_stock_journal_entry."""
    if opening_qty is None or opening_cost_paise is None:
        return None
    qty = Decimal(str(opening_qty))
    if qty <= 0:
        return None
    existing = (
        db.table("inventory_stock_ledger").select("id")
        .eq("service_catalogue_id", service_catalogue_id).eq("movement_type", "opening")
        .limit(1).execute()
    )
    if existing.data:
        return None
    resolved = _policy(db, client_id, policy)
    # Chain from the CURRENT running totals, not a hardcoded zero baseline —
    # an opening balance added AFTER movements already exist (e.g. the item
    # was sold/oversold before the CA set up its opening stock) previously
    # recorded running_qty = opening qty alone and overwrote the cache with
    # it, silently discarding the prior movements from the running position.
    def _attempt():
        # Version read BEFORE the ledger read (task #241): if a rival
        # movement completes between the two, the ledger read then sees the
        # rival's FRESH row while `version` is still the pre-rival token —
        # the CAS below will correctly detect the mismatch and force a
        # retry. Reading them in the opposite order would let a rival's
        # write land invisibly in the gap and have the CAS pass against
        # already-stale `calc`.
        version = _read_stock_version(db, service_catalogue_id)
        prev = _last_ledger_row(db, service_catalogue_id)
        prev_qty = Decimal(str(prev["running_qty_units"])) if prev else Decimal("0")
        prev_value = int(prev["running_value_paise"]) if prev else 0
        calc = _compute_stock_in(prev_qty, prev_value, qty, int(opening_cost_paise))
        row = _insert_and_cache(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, movement_type="opening", calc=calc,
            source_type=None, source_id=None, reference_no=None, created_by=created_by,
            expected_version=version, costing_method=resolved.method,
        )
        return row, calc

    row, calc = _with_stock_cas_retry(_attempt)
    journal_id = post_opening_stock_journal_entry(
        db, firm_id=firm_id, client_id=client_id, movement_date=movement_date,
        value_paise=int(calc["value_delta_paise"]), item_count=1, created_by=created_by,
        trueup_paise=int(calc.get("trueup_paise", 0)),
    )
    _set_ledger_journal_entry_id(db, row.get("id") if row else None, journal_id)
    return row


def seed_opening_balances_batch(
    db, *, firm_id: str, created_by: Optional[str], rows: list[dict],
    policies: Optional[dict] = None,
) -> None:
    """Batched equivalent of seed_opening_balance for a batch of BRAND-NEW
    service_catalogue rows (bulk import only — see bulk_create_services).
    Every row here was just assigned a fresh uuid a moment ago in this same
    request, so — unlike the single-row path — there is no possible
    pre-existing ledger row to guard against, which is what let
    seed_opening_balance get away with 4 sequential round trips per item
    (existing-check, ledger insert, cache update... twice for anything that
    also re-reads). Collapsing that per-row loop to one ledger batch insert
    and one cache batch upsert is what actually fixes the multi-minute bulk
    import hang: 300+ products no longer means 1,000+ round trips, it means
    2. Never raises — a seeding failure here is logged and simply leaves
    those items without a seeded opening balance, matching
    seed_opening_balance's own never-block guarantee for the CSV import UX
    (a bad opening balance must never fail the whole product/service batch).

    Also posts ONE combined Dr Inventory / Cr Opening Balance Equity journal
    PER CLIENT in the batch (see post_opening_stock_journal_entry) — posted
    BEFORE the ledger insert so journal_entry_id can be written directly on
    each ledger row in that same insert, with no separate per-row backfill
    UPDATE needed (the per-document movement types above post their journal
    AFTER the ledger row because they don't know its value until
    record_stock_in/out computes it; here every row's value is already known
    from pure Python math, so the ordering can just be flipped)."""
    ledger_rows: list[dict] = []
    cache_rows: list[dict] = []
    fallback_date = ist_today().isoformat()
    totals_by_client: dict = {}
    # `policies` is the caller's — `bulk_create_services` resolves it out of
    # the SAME `clients` read that gives it the default opening-balance date,
    # because two reads of one row are two Singapore-to-Mumbai round trips and
    # this is the function whose per-row loop is what made a 300-product
    # import hang. Absent, it is resolved here, once per DISTINCT client and
    # never per row.
    policies = dict(policies or {})

    for row in rows:
        if row.get("kind") != "good":
            continue
        opening_qty = row.get("opening_qty_units")
        opening_cost_paise = row.get("opening_cost_paise")
        if opening_qty is None or opening_cost_paise is None:
            continue
        qty = Decimal(str(opening_qty))
        if qty <= 0:
            continue
        # opening_balance_date, when the key is present at all, is the
        # caller's RESOLVED "as of" date (see routers/service_catalogue.py's
        # _resolve_opening_balance_date) — an explicit None/blank there means
        # the resolved date fell in a locked financial year, so this row's
        # seeding is skipped rather than silently falling back to today.
        # Callers that never resolved a date at all (the key is absent) keep
        # the old created_at/today fallback for backward compatibility.
        if "opening_balance_date" in row:
            movement_date = row.get("opening_balance_date")
            if not movement_date:
                continue
        else:
            # The Indian day of the row's stored stamp, not its first ten characters (the UTC day).
            stamped = ist_date_of(row.get("created_at"))
            movement_date = stamped.isoformat() if stamped else fallback_date
        calc = _compute_stock_in(Decimal("0"), 0, qty, int(opening_cost_paise))
        client_id = row["client_id"]
        if client_id not in policies:
            policies[client_id] = resolve_costing_policy(db, client_id)
        ledger_rows.append({
            "firm_id": firm_id,
            "client_id": client_id,
            "service_catalogue_id": row["id"],
            "movement_date": movement_date,
            # created_at stamped explicitly — see _insert_and_cache: the
            # running-total chain orders by insertion time.
            "created_at": datetime.now(timezone.utc).isoformat(),
            "movement_type": "opening",
            "quantity_delta": str(calc["quantity_delta"]),
            "unit_cost_paise": calc["unit_cost_paise"],
            "value_delta_paise": calc["value_delta_paise"],
            "running_qty_units": str(calc["running_qty_units"]),
            "running_avg_cost_paise": calc["running_avg_cost_paise"],
            "running_value_paise": calc["running_value_paise"],
            "source_type": None,
            "source_id": None,
            "reference_no": None,
            "created_by": created_by,
            # Which formula was in force — see _insert_and_cache. An opening
            # balance costs the same under both, but the stamp is what makes
            # a later change of policy derivable (AS-5 paragraph 32).
            "costing_method": policies[client_id].method,
        })
        cache_rows.append({
            "id": row["id"],
            # RLS's WITH CHECK for service_catalogue (firm_id = get_my_firm_id(),
            # can_access_client(client_id)) is evaluated against the row an
            # upsert WOULD insert, even when the row already exists and the
            # statement resolves to an UPDATE via ON CONFLICT — a payload with
            # only {id, stock_qty_units, avg_cost_paise} leaves firm_id/
            # client_id NULL on that candidate row and gets rejected with
            # "new row violates row-level security policy" before the UPDATE
            # ever runs. name is also NOT NULL with no column default, so it's
            # included too. All three are re-written to their EXISTING values
            # (never touched by the actual UPDATE for a row that already
            # matches), just present so the phantom insert candidate is valid.
            "firm_id": firm_id,
            "client_id": client_id,
            "name": row.get("name"),
            "stock_qty_units": str(calc["running_qty_units"]),
            "avg_cost_paise": calc["running_avg_cost_paise"],
        })
        totals = totals_by_client.setdefault(client_id, {"value_paise": 0, "movement_date": movement_date, "count": 0})
        totals["value_paise"] += int(calc["value_delta_paise"])
        totals["count"] += 1

    if not ledger_rows:
        return

    journal_id_by_client: dict = {}
    for client_id, totals in totals_by_client.items():
        journal_id_by_client[client_id] = post_opening_stock_journal_entry(
            db, firm_id=firm_id, client_id=client_id, movement_date=totals["movement_date"],
            value_paise=totals["value_paise"], item_count=totals["count"], created_by=created_by,
        )
    for lr in ledger_rows:
        lr["journal_entry_id"] = journal_id_by_client.get(lr["client_id"])

    try:
        ledger_writer(db).table("inventory_stock_ledger").insert(ledger_rows).execute()
    except Exception as e:
        capture_posting_failure(
            e, operation="seed_opening_balances_batch.ledger_insert",
            firm_id=firm_id, row_count=len(ledger_rows),
        )
        # The journals above were posted BEFORE this insert (so each ledger row could carry its journal's id), and a refused
        # insert left the general ledger carrying inventory the stock ledger lacks, the tie-out the ledger exists to protect
        # (ledger POST-A-321). But a failure the client SAW is not always a failure the database HAD: an insert that
        # committed and then timed out reaches here too, and reversing the journals then would leave the stock ledger
        # carrying inventory the general ledger lacks, the mirror-image mismatch. So ask the ledger what it holds.
        recorded = _opening_rows_that_landed(db, firm_id=firm_id, item_ids=[lr["service_catalogue_id"] for lr in ledger_rows])
        if recorded is None:
            return                      # could not tell (reported): reversing could be as wrong as leaving it, so neither
        if not recorded:
            # none landed (one statement: all or none): reverse what was posted, same-day so it nets within the period
            # the original was open in
            _reverse_unrecorded_opening_journals(
                db, firm_id=firm_id, created_by=created_by,
                posted={c: (journal_id_by_client.get(c), totals["movement_date"]) for c, totals in totals_by_client.items()},
            )
            return
        # the insert committed although the client saw it fail: the ledger HAS the rows, the journals stand, and the cache
        # is written below as after any successful insert
    _write_opening_cache(db, firm_id=firm_id, cache_rows=cache_rows)


def record_stock_in(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    quantity, total_cost_paise: int, movement_type: str = "purchase",
    source_type: Optional[str] = None, source_id: Optional[str] = None,
    reference_no: Optional[str] = None, created_by: Optional[str] = None,
    policy=None,
) -> dict:
    """A RECEIPT COSTS THE SAME UNDER BOTH FORMULAS, and that is why there is
    one of these rather than two. AS-2 paragraph 16's formulas assign cost to
    what goes OUT; what comes in is its own invoice's cost either way, and the
    running value rises by exactly that under FIFO as under the weighted
    average. So the FIFO fork lives entirely in `record_stock_out`, and the
    oversold-absorb split (`_compute_stock_in`) is common to both — which is
    also why `domain/reporting/stock_position.py` needs no change at all."""
    resolved = _policy(db, client_id, policy)

    def _attempt():
        # Version read BEFORE the ledger read — see seed_opening_balance's
        # _attempt for why the order matters (task #241).
        version = _read_stock_version(db, service_catalogue_id)
        prev = _last_ledger_row(db, service_catalogue_id)
        prev_qty = Decimal(str(prev["running_qty_units"])) if prev else Decimal("0")
        prev_value = int(prev["running_value_paise"]) if prev else 0
        calc = _compute_stock_in(prev_qty, prev_value, Decimal(str(quantity)), int(total_cost_paise))
        row = _insert_and_cache(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, movement_type=movement_type, calc=calc,
            source_type=source_type, source_id=source_id, reference_no=reference_no, created_by=created_by,
            expected_version=version, costing_method=resolved.method,
        )
        # task #103: surfaced separately from the ledger row (no DB column for
        # it) — apply_purchase_to_inventory uses this to post a Dr COGS true-up
        # for the portion of this stock-in that covered a prior oversold
        # deficit; see _compute_stock_in's docstring.
        row["trueup_paise"] = calc.get("trueup_paise", 0)
        return row

    return _with_stock_cas_retry(_attempt)


def record_stock_out_at_value(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    quantity, value_paise: int, movement_type: str,
    source_type: Optional[str] = None, source_id: Optional[str] = None,
    reference_no: Optional[str] = None, created_by: Optional[str] = None,
    policy=None,
) -> dict:
    """Stock-OUT at an EXPLICIT value instead of the current moving average —
    used by cancellation reversals, which must remove exactly the value the
    original movement added (the journal side reverses the original entry at
    its original value; pricing the reversal at the CURRENT average instead
    permanently split the Inventory GL from the stock ledger whenever the
    average had moved between receive and cancel). The value is clamped to
    what's actually on the books so a reversal can never drive the running
    value negative; the mismatch case logs a warning for the CA."""
    qty = Decimal(str(quantity))
    if qty <= 0:
        raise ValueError("Stock-out quantity must be positive.")
    # DELIBERATELY NOT FORKED ON THE FORMULA. A cancellation reversal removes
    # exactly the value the original movement added, because the journal side
    # reverses that entry at its original value — pricing it any other way
    # splits the Inventory GL from the stock ledger, which is the defect this
    # function exists to fix. Under FIFO that can take out a newer layer's
    # cost while the quantity comes off the oldest, and `_open_layers`
    # re-bases the layers on the books afterwards rather than pretending the
    # two agree. The row is still STAMPED with the policy in force: the column
    # records the formula the books are kept on, not the mechanism.
    resolved = _policy(db, client_id, policy)

    def _attempt():
        # Version read BEFORE the ledger read — see seed_opening_balance's
        # _attempt for why the order matters (task #241).
        version = _read_stock_version(db, service_catalogue_id)
        prev = _last_ledger_row(db, service_catalogue_id)
        prev_qty = Decimal(str(prev["running_qty_units"])) if prev else Decimal("0")
        prev_value = int(prev["running_value_paise"]) if prev else 0
        new_qty = prev_qty - qty
        out_value = prev_value if new_qty <= 0 else min(int(value_paise), prev_value)
        if out_value != int(value_paise):
            _logger.warning(
                "record_stock_out_at_value: service_catalogue_id=%s requested value %d clamped to %d (books held less)",
                service_catalogue_id, int(value_paise), out_value,
            )
        new_value = prev_value - out_value
        new_avg = _round_paise(new_value / new_qty) if new_qty > 0 else 0
        calc = {
            "quantity_delta": -qty,
            "unit_cost_paise": _round_paise(Decimal(out_value) / qty) if qty else 0,
            "value_delta_paise": -out_value,
            "running_qty_units": new_qty,
            "running_avg_cost_paise": new_avg,
            "running_value_paise": new_value if new_qty > 0 else 0,
        }
        return _insert_and_cache(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, movement_type=movement_type, calc=calc,
            source_type=source_type, source_id=source_id, reference_no=reference_no, created_by=created_by,
            expected_version=version, costing_method=resolved.method,
        )

    return _with_stock_cas_retry(_attempt)


def record_stock_out(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    quantity, movement_type: str = "sale",
    source_type: Optional[str] = None, source_id: Optional[str] = None,
    reference_no: Optional[str] = None, created_by: Optional[str] = None,
    policy=None,
) -> dict:
    """Prices the outgoing units on THE CLIENT'S OWN COST FORMULA — the
    current weighted average, or the oldest layers first where the client's
    books are kept on FIFO (AS-2 paragraph 16). This is the one place the two
    formulas differ: a receipt costs the same either way, so everything else
    in this module is common to both.

    If this item has no stock history at all yet (no opening balance, no prior
    purchase), starts from a zero baseline instead of skipping — the
    movement still records (quantity goes negative, i.e. "oversold", at
    Rs 0 cost) so a CA sees on the Inventory page that this item needs its
    opening stock set up, rather than the sale leaving no trace anywhere.
    Cost stays 0 until a real purchase/opening balance establishes an
    average; the oversold quantity self-corrects the next time stock comes
    in, exactly like any other stock-in blending into the running average.
    FIFO behaves identically there and deliberately so: an oversell is not a
    cost formula question, and two formulas disagreeing about stock that was
    never bought would be a difference about nothing."""
    resolved = _policy(db, client_id, policy)

    def _attempt():
        # Version read BEFORE the ledger read — see seed_opening_balance's
        # _attempt for why the order matters (task #241).
        version = _read_stock_version(db, service_catalogue_id)
        prev = _last_ledger_row(db, service_catalogue_id)
        if prev is None:
            _logger.warning(
                "record_stock_out: no stock history for service_catalogue_id=%s — recording as oversold at Rs 0 cost until stock is set up",
                service_catalogue_id,
            )
        prev_qty = Decimal(str(prev["running_qty_units"])) if prev else Decimal("0")
        prev_value = int(prev["running_value_paise"]) if prev else 0
        prev_avg = int(prev["running_avg_cost_paise"]) if prev else 0
        if resolved.is_fifo:
            calc = _compute_stock_out_fifo(
                prev_qty, prev_value, Decimal(str(quantity)),
                _open_layers(db, service_catalogue_id, prev),
            )
        else:
            calc = _compute_stock_out(prev_qty, prev_value, prev_avg, Decimal(str(quantity)))
        if calc["running_qty_units"] < 0:
            _logger.warning(
                "record_stock_out: service_catalogue_id=%s oversold by %s units — stock now negative",
                service_catalogue_id, abs(calc["running_qty_units"]),
            )
        return _insert_and_cache(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, movement_type=movement_type, calc=calc,
            source_type=source_type, source_id=source_id, reference_no=reference_no, created_by=created_by,
            expected_version=version, costing_method=resolved.method,
        )

    return _with_stock_cas_retry(_attempt)


def get_stock_ledger(db, service_catalogue_id: str, start_date: Optional[str] = None, end_date: Optional[str] = None, *,
                     firm_id: str, client_id: str) -> list[dict]:
    def base_q():
        q = (db.table("inventory_stock_ledger").select("*")
             .eq("firm_id", firm_id).eq("client_id", client_id).eq("service_catalogue_id", service_catalogue_id))
        if start_date:
            q = q.gte("movement_date", start_date)
        if end_date:
            q = q.lte("movement_date", end_date)
        return q

    # OFFSET-paged, not keyset (task #221): an un-paged .execute() silently capped at PostgREST's ~1000-row limit for a high-turnover SKU
    # with years of daily movements, truncating the running balance shown to the CA. Keyset by id cannot keep the display order, which is
    # (movement_date, created_at): the running totals are shown in it. The shared ordered reader (POST-A-045) ends the order in `id`, so two
    # movements that tie on both are shown in one order on every request and neither is read twice or dropped at a page boundary.
    return fetch_all_ordered(base_q, ("movement_date", "created_at"), label="inventory.stock_ledger")


def movement_for_a_link(db, movement_id: str, *, firm_id: str, client_id: str) -> Optional[dict]:
    """The item and the day of one stock movement, for a ledger row that was posted for it (POST-A-981), or None where this client has no such movement."""
    rows = (db.table("inventory_stock_ledger").select("id, service_catalogue_id, movement_date")
            .eq("id", movement_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    return rows[0] if rows else None


# ── COGS / Inventory journal postings ────────────────────────────────────────
# Deliberately posted as SEPARATE journal entries alongside the sales-invoice
# / purchase-bill's own (unmodified, already-tested) entry, rather than
# threading extra lines into that existing posting code — this keeps the
# already-live invoice/bill journal logic completely untouched, so an
# inventory-posting failure can never affect it. Both functions swallow
# every exception and return None on failure (never raise): quantity
# tracking (record_stock_in/out above) already happened regardless, and a
# missing Inventory/COGS control account is a setup gap for the firm to fix
# later via the Chart of Accounts, not a reason to fail an already-issued
# sale or already-received purchase.

def post_cogs_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    value_paise: int, reference_no: str, source_type: Optional[str] = None,
    source_id: Optional[str] = None, created_by: Optional[str] = None, must_match: Optional[str] = None,
    by_centre: Mapping[Optional[str], int] = MappingProxyType({}),
) -> Optional[str]:
    """Dr Cost of Goods Sold / Cr Inventory for one sale's worth of stock-out
    value. CGST Act is silent on COGS (a financial-statement concept, not a
    GST one) — this only affects the P&L/Balance Sheet, never a GST return.
    `by_centre` is what of it the lines of each cost centre sold (POST-A-965): what goods cost belongs to whoever sold them."""
    if value_paise <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
        cogs_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Cost of Goods Sold%", system_key="cogs")
        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-COGS", narration=f"Cost of goods sold — {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=[
                *({"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": value, "credit_paise": 0, "narration": f"COGS — {item_name}"}
                  for leg, value in centre_legs.one_figure_by_centre(cogs_id, value_paise, by_centre).items()),
                {"account_id": inventory_id, "debit_paise": 0, "credit_paise": value_paise, "narration": f"Inventory reduction — {item_name}"},
            ],
            must_match=must_match,
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_cogs_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, value_paise=value_paise,
        )
        return None


def post_inventory_receipt_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    reference_no: str, items: list[dict],
    source_type: Optional[str] = None, source_id: Optional[str] = None, created_by: Optional[str] = None,
    must_match: Optional[str] = None,
) -> Optional[str]:
    """Dr Inventory (one combined total) / Cr [each line's own resolved
    expense account, grouped] — a reclassification that moves EVERY
    stock-tracked line on this document OUT of the expense account(s) it
    landed on by default and INTO Inventory, posted as ONE journal entry for
    the whole document (not one per line — a per-line journal would share
    this document's reference_no across all its calls, and
    _create_journal's idempotency guard, keyed on
    firm+client+reference_no+entry_date, would mistake lines 2+ for
    duplicate postings of line 1 and silently drop their value from the
    General Ledger while the stock ledger still recorded them correctly).
    Resolves each line's credit side with the SAME fallback order
    journal_for_purchase_bill itself uses (explicit expense_account_id →
    "%Purchase%" → "%Expense%"), grouped by resolved account exactly like
    journal_for_purchase_bill's own by_account grouping, so this always nets
    against whatever account(s) actually received the debit.

    items: [{"value_paise": int, "expense_account_id": Optional[str], "cost_centre_id": Optional[str]}, ...]
    — one entry per qualifying stock-in line on this document. The centre is the one the cost was booked under, so the cost comes out of the
    department it went into (POST-A-965): left out, that department kept the cost of goods that are now stock."""
    total_value = sum(int(i["value_paise"]) for i in items if int(i["value_paise"]) > 0)
    if total_value <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
        purchases_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Purchase%")

        by_account: dict = {}
        for i in items:
            value_paise = int(i["value_paise"])
            if value_paise <= 0:
                continue
            acc = centre_legs.Leg(i.get("expense_account_id") or purchases_id, i.get("cost_centre_id"))
            by_account[acc] = by_account.get(acc, 0) + value_paise

        lines = [
            {"account_id": inventory_id, "debit_paise": total_value, "credit_paise": 0, "narration": f"Inventory — {item_name}"},
        ]
        lines.extend(
            {"account_id": acc.account, "cost_centre_id": acc.centre, "debit_paise": 0, "credit_paise": amt, "narration": f"Reclassify from expense — {item_name}"}
            for acc, amt in by_account.items()
        )
        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-INV", narration=f"Capitalise purchase as inventory — {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=lines, must_match=must_match,
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_inventory_receipt_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, total_value_paise=total_value,
        )
        return None


def post_inventory_trueup_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    reference_no: str, items: list[dict],
    source_type: Optional[str] = None, source_id: Optional[str] = None, created_by: Optional[str] = None,
) -> Optional[str]:
    """Dr Cost of Goods Sold (one combined total) / Cr [each line's own
    resolved expense account, grouped] — task #103's oversold-replenishment
    true-up. For the portion of a stock-in that covers units already sold
    while the item was oversold (COGS assumed Rs 0 at sale time, since the
    real cost wasn't known yet — see _compute_stock_in), this corrects that
    estimate to the now-known real cost. Mirrors
    post_inventory_receipt_journal_entry's account-resolution/grouping
    exactly, but the debit lands on COGS instead of Inventory: this cost was
    already consumed by an earlier sale, it was never going to sit on the
    balance sheet as on-hand stock.

    items: [{"value_paise": int, "expense_account_id": Optional[str]}, ...]
    — one entry per stock-in line that had a true-up (deficit-covering)
    portion; a line whose stock-in was entirely genuine new stock (no prior
    deficit) simply contributes 0 here and is skipped."""
    total_value = sum(int(i["value_paise"]) for i in items if int(i["value_paise"]) > 0)
    if total_value <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        cogs_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Cost of Goods Sold%", system_key="cogs")
        purchases_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Purchase%")

        by_account: dict = {}
        for i in items:
            value_paise = int(i["value_paise"])
            if value_paise <= 0:
                continue
            acc = centre_legs.Leg(i.get("expense_account_id") or purchases_id, i.get("cost_centre_id"))
            by_account[acc] = by_account.get(acc, 0) + value_paise

        lines = [
            {"account_id": cogs_id, "debit_paise": total_value, "credit_paise": 0,
             "narration": f"Cost of goods sold — oversold true-up — {item_name}"},
        ]
        lines.extend(
            {"account_id": acc.account, "cost_centre_id": acc.centre, "debit_paise": 0, "credit_paise": amt,
             "narration": f"Reclassify from expense — oversold true-up — {item_name}"}
            for acc, amt in by_account.items()
        )
        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-COGSTRUEUP", narration=f"Oversold cost true-up — {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=lines,
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_inventory_trueup_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, total_value_paise=total_value,
        )
        return None


def items_with_an_opening_row(db, *, firm_id: str, item_ids: list) -> Optional[set]:
    """The ids, among `item_ids`, that have an opening row in the stock ledger, or None when the ledger could not be asked (reported).
    Read with the request's own client: the rows are the caller's clients' (the privileged client is used only to WRITE the
    ledger), and a brand-new item has no opening row of an earlier import to be mistaken for this one's."""
    from core.db_paging import fetch_all_in
    try:
        rows = fetch_all_in(
            lambda: db.table("inventory_stock_ledger").select("id, service_catalogue_id")
            .eq("firm_id", firm_id).eq("movement_type", "opening"),
            "service_catalogue_id", item_ids, label="seed_opening_balances_batch: which opening rows landed",
        )
    except Exception as swallowed:
        capture_posting_failure(swallowed, operation="seed_opening_balances_batch.ledger_probe", firm_id=firm_id,
                                row_count=len(item_ids))
        return None
    return {str(r["service_catalogue_id"]) for r in rows}


def _opening_rows_that_landed(db, *, firm_id: str, item_ids: list) -> Optional[bool]:
    """Did the batch's opening rows reach the stock ledger? True/False, or None when the ledger could not be asked (reported)."""
    landed = items_with_an_opening_row(db, firm_id=firm_id, item_ids=item_ids)
    return None if landed is None else bool(landed)


def _write_opening_cache(db, *, firm_id: str, cache_rows: list) -> None:
    """Cache the opening quantity and cost of the batch's items. The upsert is written with the privileged client, which carries
    no row security, and an upsert rewrites the firm, the client and the name of a row it finds by id. So it is handed only the
    rows whose id the CALLER's own client reads under this firm AND this client (row security is the second lock on that
    read): an id that is another client's, or that nobody can see, is left out and never overwritten, and the omission is
    logged (POST-A-327). Never raises: a read that fails writes NO cache (the ledger and the journals stand, and the cache is
    a copy that the stock reconciliation names when it disagrees) and is reported."""
    try:
        mine = _cache_rows_of_these_clients_items(db, firm_id=firm_id, cache_rows=cache_rows)
        if len(mine) != len(cache_rows):
            _logger.warning(
                "seed_opening_balances_batch: %d of %d opening-stock cache rows name an item that is not this firm's and "
                "this client's (or that the caller's client cannot read) and were left out", len(cache_rows) - len(mine), len(cache_rows))
        if mine:
            ledger_writer(db).table("service_catalogue").upsert(mine, on_conflict="id").execute()
    except Exception as e:
        capture_posting_failure(
            e, operation="seed_opening_balances_batch.cache_upsert",
            firm_id=firm_id, row_count=len(cache_rows),
        )


def _cache_rows_of_these_clients_items(db, *, firm_id: str, cache_rows: list) -> list:
    """The batch's cache rows whose item the caller's client reads as this firm's AND the row's own client's. A read failure
    raises (see `_write_opening_cache`)."""
    from core.db_paging import fetch_all_in
    found = fetch_all_in(
        lambda: db.table("service_catalogue").select("id, client_id").eq("firm_id", firm_id),
        "id", [r["id"] for r in cache_rows], label="seed_opening_balances_batch: which items are these clients'",
    )
    owner = {str(r["id"]): str(r["client_id"]) for r in found}
    return [r for r in cache_rows if owner.get(str(r["id"])) == str(r["client_id"])]


def _reverse_unrecorded_opening_journals(db, *, firm_id: str, created_by: Optional[str], posted: dict) -> None:
    """Reverse each opening-stock journal a batch posted whose ledger rows were then refused. `posted` maps a client to
    (journal entry id or None, the entry's date); a client whose journal was never posted (a chart without the accounts, a
    zero total) has nothing to reverse. Each reversal is its own attempt and its own report, so one refusal does not leave
    the rest standing."""
    from services.phase2_journal_service import phase2_journal_service
    for client_id, (journal_id, entry_date) in posted.items():
        if not journal_id:
            continue
        try:
            phase2_journal_service.reverse_entry(
                db, firm_id, journal_id, entry_date,
                narration="Reversal: the opening stock this entry brought forward was not recorded in the stock ledger",
                created_by=created_by,
            )
        except Exception as swallowed:
            capture_posting_failure(
                swallowed, operation="seed_opening_balances_batch.reverse_journal",
                firm_id=firm_id, client_id=client_id, journal_entry_id=journal_id,
            )


def post_opening_stock_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, value_paise: int,
    item_count: int, created_by: Optional[str] = None, trueup_paise: int = 0,
) -> Optional[str]:
    """Dr Inventory / Cr Opening Balance Equity for opening stock brought
    onto the books — the SAME contra ACCOUNT opening_balance_service already
    uses for customers'/vendors'/bank accounts' opening positions, so the
    Trial Balance and Balance Sheet reconcile with what the Inventory page
    shows instead of silently omitting it. This was the one inventory
    movement type with no journal at all: purchase receipts, sales/COGS,
    sale/purchase returns, write-offs and NRV write-downs above all post
    their own entry; seed_opening_balance / seed_opening_balances_batch only
    ever wrote the ledger row and the service_catalogue cache.

    source_type is DELIBERATELY NOT "Opening" (services/opening_balance_
    service.py's OPENING_SOURCE) even though entry_type is — that constant
    is the identity marker services/opening_balance_service.py's
    _current_opening_net() uses to find "the auto-maintained AR/AP/Bank
    opening family it manages, per its own module docstring ("A user's own
    manually-created 'Opening' entry uses source_type='manual', so it is
    never touched by this service"). _plan_opening() deltas EVERY account
    appearing in that family against its AR/AP/Bank targets, including ones
    it has no target for (Inventory isn't one) — so an inventory-opening
    entry tagged source_type="Opening" gets silently zeroed out (or double-
    posted) the next time ANY customer/vendor/bank opening balance changes,
    corrupting the Inventory account. Confirmed live: importing 40 vendors'
    opening balances against a client that already had an inventory opening
    balance posted a combined delta entry that credited Inventory by its
    FULL original value on top of an otherwise-correct AR/AP adjustment.

    ONE combined entry for `item_count` items/value_paise, not one per item
    — Inventory is a single control account regardless of which item the
    value belongs to (the same reason opening_balance_service posts one
    Trade Receivables line for every customer's opening balance combined,
    not one per customer); the per-item breakdown already lives in
    service_catalogue / inventory_stock_ledger, not the journal. Callers
    seeding many items in one batch should sum value_paise across the whole
    batch and call this ONCE — calling it per item would reintroduce the
    same per-row round-trip cost seed_opening_balances_batch exists to avoid.

    trueup_paise (task #103): opening stock entered for an item ALREADY
    oversold in the ledger (a sale recorded before its opening balance was
    set up — see seed_opening_balance's docstring) corrects part of that
    earlier sale's assumed-Rs-0 COGS to its now-known real cost, per
    _compute_stock_in's oversold-absorb split. That portion is Dr Cost of
    Goods Sold instead of Dr Inventory — it was never going to sit on the
    balance sheet as on-hand stock — but still nets against the same Opening
    Balance Equity contra as the rest of this entry.

    Never raises — a missing chart-of-accounts entry degrades the journal
    (the opening quantity/cost is still recorded in the ledger either way),
    not a reason to fail whatever created the item(s)."""
    total = int(value_paise) + int(trueup_paise)
    if total <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        obe_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Opening Balance Equity%")
        reference_no = f"OPENING-STOCK-{uuid.uuid4().hex[:8].upper()}"
        narration = (
            f"Opening stock brought forward — {item_count} item{'s' if item_count != 1 else ''}"
        )
        lines = []
        if value_paise > 0:
            inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
            lines.append({"account_id": inventory_id, "debit_paise": int(value_paise), "credit_paise": 0, "narration": "Opening stock"})
        if trueup_paise > 0:
            cogs_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Cost of Goods Sold%", system_key="cogs")
            lines.append({"account_id": cogs_id, "debit_paise": int(trueup_paise), "credit_paise": 0,
                          "narration": "Cost of goods sold — oversold true-up on opening stock"})
        lines.append({"account_id": obe_id, "debit_paise": 0, "credit_paise": total, "narration": "Opening balance contra"})
        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=reference_no, narration=narration,
            entry_type="Opening", source_type=JS.OPENING_STOCK, source_id=None, created_by=created_by,
            lines=lines,
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_opening_stock_journal_entry",
            firm_id=firm_id, client_id=client_id, value_paise=value_paise,
            trueup_paise=trueup_paise, item_count=item_count,
        )
        return None


# ── Per-document orchestration ───────────────────────────────────────────────
# One call per issued sales invoice / received purchase bill. Both catch
# every exception internally and never raise — called AFTER the invoice/bill
# itself is already committed, so a failure here must never surface as a
# failure of the sale or purchase that triggered it.

def _stopped(effect: "stock_effects.StockEffect", exc: Exception) -> None:
    """Record that a per-document call stopped, and, when the loop over the goods lines had FINISHED and every line had moved, that
    the journal behind them was not posted (a call that stopped partway through a line has not finished the loop, and
    `moved == reached` proves nothing then). Only the exception's TYPE is kept: the message of a database error can carry an identifier, and
    the sentence a screen prints is written by `stock_effect`, never from an exception."""
    effect.stopped_by = type(exc).__name__
    if (effect.lines_done and effect.goods_lines > 0 and effect.moved_lines == effect.goods_lines
            and effect.journal == stock_effects.JOURNAL_NOT_OWED):
        effect.journal = stock_effects.JOURNAL_NOT_POSTED


def _refused(effect: "stock_effects.StockEffect", exc: "stock_resume.CannotResume") -> None:
    """A retry met a line it cannot complete exactly. The sentence is `stock_resume`'s own, written for a screen, and nothing is
    sent to the error log: this is an answer, not a fault."""
    effect.stopped_by = "CannotResume"
    effect.cannot_resume = str(exc)


def _resume_or_record(prior, effect, item_id, qty, put_in_stock, *, refuse: str = stock_resume.REFUSE_NONE, cost_paise=None):
    """`(movement, journalled)` for one goods line: the row an earlier run wrote for it (a retry; `journalled` says a journal already
    carries it, so there is nothing left to do) or the one `put_in_stock()` writes now. A first run has no `prior` and always writes.
    (The callable is not called `record`: the firm-scope reader ties a call to a helper by NAME, and `record` is another service's.)"""
    row = prior.take(item_id, qty, refuse=refuse, cost_paise=cost_paise) if prior is not None else None
    if row is not None:
        effect.moved_lines += 1
        return row, bool(row.get("journal_entry_id"))
    movement = put_in_stock()
    effect.moved_lines += 1
    return movement, False


def _must_match(resume: bool, document: str):
    """The document an existing journal entry must belong to for a retry to reuse it; None on a first run (the kernel's default)."""
    return document if resume else None


def _apply_failed(effect: "stock_effects.StockEffect", exc: Exception, operation: str, **context) -> None:
    """The one place the four stock functions answer an exception: a retry's own refusal is an answer (its sentence, no error log), anything
    else is a stopped call that goes to the error log with where it was."""
    if isinstance(exc, stock_resume.CannotResume):
        _refused(effect, exc)
        return
    _stopped(effect, exc)
    capture_posting_failure(exc, operation=operation, **context)


def _prior_movements(db, resume: bool, *, firm_id: str, client_id: str, source_type: str, source_id: str, movement_type: str):
    """What the document's stock rows already are, for a retry; None for a first run, which looks at nothing."""
    if not resume:
        return None
    return stock_resume.PriorMovements.load(
        db, firm_id=firm_id, client_id=client_id, source_type=source_type, source_id=source_id, movement_type=movement_type)


def apply_sale_to_inventory(db, *, firm_id: str, client_id: str, invoice: dict, created_by: Optional[str] = None,
                            resume: bool = False) -> "stock_effects.StockEffect":
    """Stock-out and COGS journal for an issued sales invoice. Never raises; RETURNS what it did (POST-A-092), so the route
    can say on the response when the stock effect was not all recorded. A caller that ignores the return behaves as before.

    `resume=True` is the retry (`stock_resume`): a line whose stock row an earlier run wrote is not written again, a row with no
    journal behind it is journalled with the lines this run adds, and a document that is whole is left alone."""
    effect = stock_effects.StockEffect("sales_invoice", reference=invoice.get("invoice_no"))
    try:
        # ONE read of the client's cost formula for the whole document, not
        # one per line — `clients` is a Singapore-to-Mumbai round trip
        # (CLAUDE.md, "Reporting performance"). The policy carries its own
        # client so a line cannot be priced on another client's formula.
        policy = resolve_costing_policy(db, client_id)
        lines = (
            db.table("client_sales_invoice_lines")
            .select("id, description, quantity, service_catalogue_id, cost_centre_id")
            .eq("sales_invoice_id", invoice["id"])
            .order("id")  # the order a retry reads them in too (`stock_resume`), so a row is matched to the same line both times
            .execute().data
        ) or []
        catalogue_ids = list({l["service_catalogue_id"] for l in lines if l.get("service_catalogue_id")})
        if not catalogue_ids:
            return effect
        # A line's `service_catalogue_id` is a field of the REQUEST that created
        # the document, and nothing at create time checks it belongs to the
        # caller's firm. Resolved WITHOUT the firm, a line naming another firm's
        # item moved that firm's stock, wrote the movement under this one and
        # priced the COGS off the other firm's average cost. An item that is not
        # this firm's is simply not a goods line here. The catalogue is also
        # CLIENT-owned (migration 182: `client_id` NOT NULL), and the firm filter
        # alone left a line for one client naming another client's item of the
        # same firm moving THAT client's stock and pricing off ITS average cost,
        # so the client is part of the lookup too (POST-A-109).
        items = (
            db.table("service_catalogue").select("id, kind, name")
            .in_("id", catalogue_ids).eq("firm_id", firm_id).eq("client_id", client_id).execute().data
        ) or []
        _note_unresolved_catalogue_ids("sale", catalogue_ids, items)
        goods_by_id = {i["id"]: i for i in items if i.get("kind") == "good"}
        invoice_no = invoice.get("invoice_no") or invoice["id"]
        prior = _prior_movements(db, resume, firm_id=firm_id, client_id=client_id, source_type="sales_invoice",
                                 source_id=invoice["id"], movement_type="sale")
        if prior is not None:
            prior.rehearse([(l["service_catalogue_id"], l["quantity"]) for l in lines
                            if goods_by_id.get(l.get("service_catalogue_id")) and l.get("quantity") and float(l["quantity"]) > 0])
        total_value = 0
        by_centre: Counter = Counter()
        movement_ids = []
        for line in lines:
            item = goods_by_id.get(line.get("service_catalogue_id"))
            qty = line.get("quantity")
            if not item or not qty or float(qty) <= 0:
                continue
            effect.goods_lines += 1
            movement, journalled = _resume_or_record(prior, effect, item["id"], qty, functools.partial(
                record_stock_out, db, firm_id=firm_id, client_id=client_id, service_catalogue_id=item["id"],
                movement_date=invoice["invoice_date"], quantity=qty, movement_type="sale",
                source_type="sales_invoice", source_id=invoice["id"], reference_no=invoice.get("invoice_no"),
                created_by=created_by,
                policy=policy,
            ))
            if journalled:
                continue  # moved and journalled by an earlier run: nothing left to do for this line
            total_value += abs(int(movement["value_delta_paise"]))
            by_centre[centre_legs.centre_of(line)] += abs(int(movement["value_delta_paise"]))
            if movement and movement.get("id"):
                movement_ids.append(movement["id"])
        effect.lines_done = True
        # ONE combined COGS journal for the WHOLE invoice, not one per line —
        # every line shares the same reference_no, and _create_journal's
        # idempotency guard (keyed on firm+client+reference_no+entry_date)
        # would otherwise mistake lines 2+ for duplicate postings of line 1
        # and silently drop their value from the General Ledger while the
        # stock ledger still records them correctly. A movement with no cost
        # basis (Rs 0, "oversold") contributes nothing here; total_value<=0
        # then skips posting entirely until a real average cost exists.
        if total_value > 0:
            journal_id = post_cogs_journal_entry(
                db, firm_id=firm_id, client_id=client_id, movement_date=invoice["invoice_date"],
                item_name=f"invoice {invoice_no}", value_paise=total_value,
                reference_no=invoice_no,
                source_type="sales_invoice", source_id=invoice["id"], created_by=created_by,
                must_match=_must_match(resume, f"invoice {invoice_no}"), by_centre=by_centre,
            )
            effect.note_journal(bool(journal_id))
            for mid in movement_ids:
                _set_ledger_journal_entry_id(db, mid, journal_id)
    except Exception as e:
        _apply_failed(
            effect, e, "apply_sale_to_inventory",
            firm_id=firm_id, client_id=client_id, source_id=invoice.get("id"),
            reference_no=invoice.get("invoice_no"),
        )
    return effect


def _blocked_tax_on_line(line: dict) -> int:
    """The part of a purchase line's GST that belongs in the COST of the goods.

    AS-2 (and Ind AS 2) paragraph 6: the cost of purchase comprises the price
    plus "duties and taxes (OTHER THAN THOSE SUBSEQUENTLY RECOVERABLE by the
    enterprise from the taxing authorities)". Creditable GST is recoverable, so
    it is excluded and always was. Credit BLOCKED by CGST Act §17(5) is not
    recoverable from anyone — so it is part of what the goods cost, and
    capitalising it is not an option the standard offers.

    WHAT IT WAS DOING INSTEAD (INV-05). `apply_purchase_to_inventory` costed a
    receipt at `taxable_amount_paise` alone, while the purchase-bill journal
    had already debited the blocked tax to the line's EXPENSE account
    (phase2_journal_service, the `blocked_total` block). The inventory receipt
    journal then moved only the taxable value out of that expense account and
    into Inventory, so the blocked tax stayed behind:

        Rs 1,000 of goods, Rs 180 of blocked tax
          bill        Dr Expense 1,180                Cr Payables 1,180
          receipt     Dr Inventory 1,000              Cr Expense 1,000
          left with   Inventory 1,000, Expense 180

    Closing stock was understated by the blocked tax and the period's expense
    overstated by it, on every goods purchase carrying blocked credit — and
    because the moving average is computed off the same figure, every later
    COGS was wrong too.

    THE CREDIT SIDE NEEDS NOTHING NEW. The expense account already holds the
    blocked tax, so relieving it in full keeps the receipt journal balanced
    against the account it was posted to. That is also what keeps
    `stock_position_as_at` tying to the Inventory control account: the ledger's
    `value_delta_paise` and the journal's debit are the same number by
    construction, and this changes both at once.

    NULL `itc_eligible` IS TREATED AS ELIGIBLE, matching migration 240's
    `NOT NULL DEFAULT true` and the pre-existing behaviour: a line nobody has
    flagged carries recoverable credit and nothing is capitalised.
    """
    if line.get("itc_eligible", True) is not False:
        return 0
    return (int(line.get("cgst_paise") or 0)
            + int(line.get("sgst_paise") or 0)
            + int(line.get("igst_paise") or 0)
            + int(line.get("cess_paise") or 0))


def own_lines_of_charges(db, charges: list, *, firm_id: str, client_id: str) -> dict:
    """charge id -> the one bill line it belongs to, for a duty Customs assessed on an item that names its line (POST-B-197). Read off the item each time and
    never copied: a bill whose lines were rewritten since has lost the link, and that duty is then spread like any other charge."""
    items = {str(c["bill_of_entry_line_id"]): str(c["id"]) for c in charges if c.get("bill_of_entry_line_id")}
    if not items:
        return {}
    rows = (db.table("bill_of_entry_lines").select("id, purchase_bill_line_id")
            .eq("firm_id", firm_id).eq("client_id", client_id).in_("id", list(items)).execute().data) or []
    return {items[str(r["id"])]: str(r["purchase_bill_line_id"]) for r in rows if r.get("purchase_bill_line_id")}


def freight_measures_of(db, items: Iterable[dict], *, firm_id: str, client_id: str) -> dict:
    """{item id: {"weight_kg", "volume_cbm"}} for these catalogue rows: what was typed on the item, else what its own unit says (POST-B-224). None where neither does."""
    held = list(items)
    ids = sorted({str(i["id"]) for i in held})
    if not ids:
        return {}
    typed = {str(r["service_catalogue_id"]): r for r in fetch_all_in(
        lambda: privileged_for(db).table("item_freight_measures").select("id, service_catalogue_id, weight_kg, volume_cbm").eq("firm_id", firm_id).eq("client_id", client_id),
        "service_catalogue_id", ids, label="landed_cost.measures")}
    return {str(i["id"]): {name: landed.measure_in_force(name, (typed.get(str(i["id"])) or {}).get(name), i.get("unit")) for name, _words in landed.MEASURES.values()}
            for i in held}


def _landed_costs_for(db, *, bill: dict, lines: list, goods_by_id: dict, firm_id: str, client_id: str):
    """This bill's unapplied landed costs, and each goods line's share.

    The charges are read under the firm and the client the receipt is posted for (POST-A-008): `_mark_landed_costs_applied` stamps them
    under the same two, so the charges taken into the cost and the charges marked as spent are one set. A charge recorded under another
    client against this bill, which no route has written since POST-A-338, is neither.

    Returns `(charges, plan)` where `plan` maps a line id to a list of
    `(Leg(expense_account_id, cost_centre_id), paise)` — one entry per charge that reached it, so
    the receipt journal can credit each charge's OWN account rather than
    folding them together.

    `domain/inventory/landed_cost.py` decides the basis and the split; this
    reads. Never raises: a failure here must leave the receipt exactly as it
    was before AS-2 paragraph 6 was implemented, which is a correct-but-
    incomplete cost rather than no cost at all.
    """
    try:
        charges = (
            db.table("purchase_bill_landed_costs")
            .select("id, description, amount_paise, expense_account_id, source, applied_at, bill_of_entry_line_id, cost_centre_id")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("bill_id", bill["id"]).is_("applied_at", "null")
            .execute().data
        ) or []
        own_line = own_lines_of_charges(db, charges, firm_id=firm_id, client_id=client_id)
    except Exception as e:
        capture_posting_failure(e, operation="_landed_costs_for", bill_id=bill.get("id"))
        return [], {}
    if not charges:
        return [], {}

    # The BILL's basis wins over the client's — the consignment that differs
    # from the client's usual is what the override exists for.
    recorded = None
    try:
        rows = (
            db.table("clients").select("id, landed_cost_basis")
            .eq("id", bill.get("client_id")).limit(1).execute().data
        ) or []
        recorded = rows[0].get("landed_cost_basis") if rows else None
    except Exception as e:
        capture_posting_failure(e, operation="_landed_costs_for.basis",
                                client_id=bill.get("client_id"))
    basis = landed.basis_for(recorded, bill.get("landed_cost_basis"))

    # GOODS LINES ONLY. A service line never reaches the stock ledger, so a
    # share allocated to one would simply disappear out of the cost.
    try:
        measures = freight_measures_of(db, goods_by_id.values(), firm_id=firm_id, client_id=client_id) if basis in landed.MEASURES else {}
    except Exception as e:
        # Unread is not "none typed", but the answer is the same and is reported: nothing is split, and the charge stays unapplied.
        capture_posting_failure(e, operation="_landed_costs_for.measures", bill_id=bill.get("id"))
        measures = {}
    goods_lines = [
        landed.Line(
            line_id=str(l.get("id")),
            service_catalogue_id=str(l.get("service_catalogue_id") or ""),
            cost_paise=int(l.get("taxable_amount_paise") or 0) + _blocked_tax_on_line(l),
            quantity=Decimal(str(l.get("quantity") or 0)),
            item=str((goods_by_id.get(l.get("service_catalogue_id")) or {}).get("name") or ""),
            **measures.get(str(l.get("service_catalogue_id")), {}),
        )
        for l in lines if goods_by_id.get(l.get("service_catalogue_id"))
    ]
    split = landed.apportion_many(
        goods_lines,
        [(str(c["id"]), int(c.get("amount_paise") or 0)) for c in charges],
        basis=basis, own_line=own_line,
    )
    account_by_charge = {str(c["id"]): centre_legs.Leg(c.get("expense_account_id") or "", centre_legs.centre_of(c)) for c in charges}
    plan: dict = {}
    for charge_id, one in getattr(split, "per_charge", {}).items():
        for line_id, paise in one.by_line.items():
            plan.setdefault(line_id, []).append((account_by_charge[charge_id], paise))
    if split.unapportioned_paise:
        _logger.warning(
            "_landed_costs_for: bill=%s %d paise of landed cost could not be "
            "apportioned — %s", bill.get("id"), split.unapportioned_paise,
            "; ".join(split.gaps))
    # Only the charges that actually reached a line are applied; one that
    # could not be split stays unapplied and keeps being reported.
    applied = {cid for cid, one in getattr(split, "per_charge", {}).items()
               if one.by_line}
    return [c for c in charges if str(c["id"]) in applied], plan


def _bill_has_landed_costs(db, bill_id, firm_id) -> bool:
    """True when the bill has any freight, insurance or duty charge recorded against it, applied or not. A retry of a bill that has some
    cannot rebuild how their share was added to each line, so it asks (and a read that fails raises: guessing here is a wrong cost)."""
    rows = (db.table("purchase_bill_landed_costs").select("id")
            .eq("bill_id", bill_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    return bool(rows)


def _refuse_a_purchase_retry_that_cannot_be_exact(db, prior, *, bill_id, firm_id, lines: list, goods_by_id: dict, plan: dict) -> None:
    """Everything a retry of a purchase bill can refuse, asked BEFORE the first write (`stock_resume`): a bill with freight, insurance or
    duty whose stock has no journal, and a row that is not its line's (another quantity or cost) or was recorded against stock already short.
    A first run (`prior` is None) has nothing to refuse."""
    if prior is None:
        return
    if prior.has_unjournalled() and _bill_has_landed_costs(db, bill_id, firm_id):
        raise stock_resume.CannotResume(stock_resume.LANDED_COSTS_SENTENCE)
    owed = []
    for line in lines:
        qty = line.get("quantity")
        if not goods_by_id.get(line.get("service_catalogue_id")) or not qty or float(qty) <= 0:
            continue
        cost = (int(line.get("taxable_amount_paise") or 0) + _blocked_tax_on_line(line)
                + sum(int(p) for _acct, p in plan.get(str(line.get("id")), [])))
        if cost > 0:
            owed.append((line["service_catalogue_id"], qty, cost))
    prior.rehearse(owed, refuse=stock_resume.REFUSE_ANY_SHORT)


def _mark_landed_costs_applied(db, charges: list, *, firm_id: str, client_id: str) -> None:
    """Stamp `applied_at` once the receipt has actually posted.

    Written with the privileged client, naming the firm and the client the receipt was posted for (POST-A-008, the accounting working
    tables): the charges were read under the same two.

    AFTER the journal, never before: a charge marked applied on a receipt that
    failed would be silently left out of the cost for ever, with nothing
    reporting it — which is the one outcome this whole feature exists to stop.
    """
    if not charges:
        return
    stamp = datetime.now(timezone.utc).isoformat()
    for charge in charges:
        try:
            privileged_for(db).table("purchase_bill_landed_costs").update(
                {"applied_at": stamp}).eq("id", charge["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        except Exception as e:
            capture_posting_failure(e, operation="_mark_landed_costs_applied",
                                    landed_cost_id=charge.get("id"))


def apply_purchase_to_inventory(db, *, firm_id: str, client_id: str, bill: dict, created_by: Optional[str] = None,
                                resume: bool = False) -> "stock_effects.StockEffect":
    """Stock-in and the receipt journal for a received purchase bill. Never raises; RETURNS what it did (POST-A-092).

    `resume=True` is the retry (`stock_resume`). A line recorded while the item was already oversold is REFUSED on a retry, journalled
    or not: its cost split between stock on hand and a cost-of-goods-sold true-up is not kept on the row."""
    effect = stock_effects.StockEffect("purchase_bill", reference=bill.get("bill_no") or bill.get("our_reference"))
    try:
        # ONE read of the client's cost formula for the whole document, not
        # one per line — `clients` is a Singapore-to-Mumbai round trip
        # (CLAUDE.md, "Reporting performance"). The policy carries its own
        # client so a line cannot be priced on another client's formula.
        policy = resolve_costing_policy(db, client_id)
        # The cost is in rupees; a bill in a foreign currency keeps its lines in that currency.
        lines = in_rupees(bill, (
            db.table("purchase_bill_lines")
            .select("id, description, quantity, taxable_amount_paise, expense_account_id, "
                    "service_catalogue_id, itc_eligible, cgst_paise, sgst_paise, igst_paise, "
                    "cess_paise, cost_centre_id")
            .eq("bill_id", bill["id"])
            .order("id")  # the order a retry reads them in too (`stock_resume`), so a row is matched to the same line both times
            .execute().data
        ) or [])
        catalogue_ids = list({l["service_catalogue_id"] for l in lines if l.get("service_catalogue_id")})
        if not catalogue_ids:
            return effect
        # The firm and client filters are what keep a line naming another firm's
        # or another client's item out; see apply_sale_to_inventory for why.
        items = (
            db.table("service_catalogue").select("id, kind, name, unit")
            .in_("id", catalogue_ids).eq("firm_id", firm_id).eq("client_id", client_id).execute().data
        ) or []
        _note_unresolved_catalogue_ids("purchase", catalogue_ids, items)
        goods_by_id = {i["id"]: i for i in items if i.get("kind") == "good"}
        # AS-2 paragraph 6 — freight inward, insurance and non-creditable duty
        # are part of what the goods cost (INV-05). Read and split BEFORE the
        # per-line loop, because the split is over the whole bill's goods lines
        # and a line cannot know its own share.
        charges, plan = _landed_costs_for(db, bill=bill, lines=lines,
                                          goods_by_id=goods_by_id, firm_id=firm_id, client_id=client_id)
        # Stock-ledger rows keep the human-facing bill number; the JOURNAL
        # reference must be system-unique (vendor bill numbers collide across
        # vendors — see phase2_journal_service.purchase_bill_journal_ref).
        reference_no = bill.get("bill_no") or bill.get("our_reference") or bill["id"]
        from services.phase2_journal_service import purchase_bill_journal_ref
        journal_ref = purchase_bill_journal_ref(bill["id"])
        prior = _prior_movements(db, resume, firm_id=firm_id, client_id=client_id, source_type="purchase_bill",
                                 source_id=bill["id"], movement_type="purchase")
        _refuse_a_purchase_retry_that_cannot_be_exact(db, prior, bill_id=bill["id"], firm_id=firm_id, lines=lines,
                                                      goods_by_id=goods_by_id, plan=plan)
        receipt_items = []
        trueup_items = []
        movement_ids = []
        for line in lines:
            item = goods_by_id.get(line.get("service_catalogue_id"))
            qty = line.get("quantity")
            own_cost_paise = (int(line.get("taxable_amount_paise") or 0)
                              + _blocked_tax_on_line(line))
            # This line's share of the bill's freight, insurance and
            # non-creditable duty (AS-2 par. 6).
            share = plan.get(str(line.get("id")), [])
            cost_paise = own_cost_paise + sum(int(p) for _acct, p in share)
            if not item or not qty or float(qty) <= 0 or cost_paise <= 0:
                continue
            effect.goods_lines += 1
            movement, journalled = _resume_or_record(
                prior, effect, item["id"], qty, functools.partial(
                record_stock_in, db, firm_id=firm_id, client_id=client_id, service_catalogue_id=item["id"],
                    movement_date=bill["bill_date"], quantity=qty, total_cost_paise=cost_paise,
                    movement_type="purchase", source_type="purchase_bill", source_id=bill["id"],
                    reference_no=reference_no, created_by=created_by,
                    policy=policy,
                ), refuse=stock_resume.REFUSE_ANY_SHORT, cost_paise=cost_paise)
            if journalled:
                continue  # moved and journalled by an earlier run: nothing left to do for this line
            # EACH CONTRIBUTING ACCOUNT IS CREDITED WITH WHAT IT CONTRIBUTED.
            # The line's own cost relieves the LINE's expense account; each
            # charge's share relieves the account that charge already landed
            # on — which is the whole mechanism (INV-05a): the transporter's
            # bill posted Dr Freight / Cr Transporter, so this posts
            # Dr Inventory / Cr Freight and the expense nets to zero.
            #
            # `split_pro_rata` is EXACT where the movement took the whole cost,
            # which is every ordinary receipt; it only rounds where part of the
            # cost covered an oversold deficit, and then it is the defensible
            # split rather than charging one account the residue.
            contributors = [(centre_legs.Leg(line.get("expense_account_id") or "", centre_legs.centre_of(line)), own_cost_paise)]
            contributors += [(acct, int(p)) for acct, p in share]
            for (acct, _w), got in zip(
                    contributors,
                    landed.split_pro_rata(int(movement["value_delta_paise"]),
                                          [w for _a, w in contributors]), strict=False):
                if got:
                    receipt_items.append({
                        "value_paise": got, "expense_account_id": acct.account, "cost_centre_id": acct.centre,
                    })
            # task #103: a stock-in that (fully or partly) covers a prior
            # oversold deficit splits its cost between real on-hand value
            # (receipt_items above) and a COGS true-up (this) — see
            # _compute_stock_in / post_inventory_trueup_journal_entry.
            trueup_paise = int(movement.get("trueup_paise") or 0)
            if trueup_paise > 0:
                # Split across the SAME contributors, for the same reason: the
                # true-up is part of this receipt's cost and the accounts that
                # carried it are the ones to relieve.
                for (acct, _w), got in zip(
                        contributors,
                        landed.split_pro_rata(trueup_paise,
                                              [w for _a, w in contributors]), strict=False):
                    if got:
                        trueup_items.append({
                            "value_paise": got, "expense_account_id": acct.account, "cost_centre_id": acct.centre,
                        })
            if movement and movement.get("id"):
                movement_ids.append(movement["id"])
        effect.lines_done = True
        # ONE combined journal for the WHOLE bill (grouped by resolved expense
        # account — see post_inventory_receipt_journal_entry's docstring),
        # not one per line — every line shares the same reference_no, and
        # _create_journal's idempotency guard (keyed on firm+client+
        # reference_no+entry_date) would otherwise mistake lines 2+ for
        # duplicate postings of line 1 and silently drop their value from the
        # General Ledger while the stock ledger still records them correctly.
        if receipt_items:
            journal_id = post_inventory_receipt_journal_entry(
                db, firm_id=firm_id, client_id=client_id, movement_date=bill["bill_date"],
                item_name=f"purchase bill {reference_no}", reference_no=journal_ref,
                items=receipt_items,
                source_type="purchase_bill", source_id=bill["id"], created_by=created_by,
                must_match=_must_match(resume, f"purchase bill {reference_no}"),
            )
            effect.note_journal(bool(journal_id))
            for mid in movement_ids:
                _set_ledger_journal_entry_id(db, mid, journal_id)
            # The receipt is posted, so the charges it carried are spent. ONLY then (no charges are passed when it did not post): a charge
            # marked applied on a receipt that did not post is left out of the cost for ever, which is the outcome
            # `_mark_landed_costs_applied` says it exists to prevent.
            _mark_landed_costs_applied(db, charges if journal_id else [], firm_id=firm_id, client_id=client_id)
        # Separate COGS true-up journal (own reference suffix, see
        # post_inventory_trueup_journal_entry) — posted independently of the
        # receipt journal above since a bill fully absorbed into a prior
        # deficit has trueup_items but no receipt_items at all.
        if trueup_items:
            trueup_id = post_inventory_trueup_journal_entry(
                db, firm_id=firm_id, client_id=client_id, movement_date=bill["bill_date"],
                item_name=f"purchase bill {reference_no}", reference_no=journal_ref,
                items=trueup_items,
                source_type="purchase_bill", source_id=bill["id"], created_by=created_by,
            )
            effect.note_journal(bool(trueup_id))
    except Exception as e:
        _apply_failed(
            effect, e, "apply_purchase_to_inventory",
            firm_id=firm_id, client_id=client_id, source_id=bill.get("id"),
            reference_no=bill.get("bill_no"),
        )
    return effect


# ── Reversal on cancellation ─────────────────────────────────────────────────
# cancel_invoice / cancel_purchase_bill reverse the document's main journal
# entry but know nothing about inventory — these two functions are the stock
# side of that same cancellation, called alongside it. A reversal is NOT a
# rewind to the original state: it adds/removes the original quantity at the
# CURRENT moving average (via the same record_stock_in/record_stock_out used
# for a normal movement) since other transactions may have happened in
# between — the same principle a real moving-average ledger uses everywhere
# else. Idempotent (checked via the sale_reversal/purchase_reversal rows
# themselves) and never raises: a cancellation must succeed even if its
# inventory reversal hits a problem.

def _today() -> str:
    return ist_today().isoformat()


def reverse_sale_stock(db, *, firm_id: str, client_id: str, invoice_id: str, invoice_no: str, created_by: Optional[str] = None) -> None:
    try:
        # ONE read of the client's cost formula for the whole document, not
        # one per line — `clients` is a Singapore-to-Mumbai round trip
        # (CLAUDE.md, "Reporting performance"). The policy carries its own
        # client so a line cannot be priced on another client's formula.
        policy = resolve_costing_policy(db, client_id)
        # The ledger is read by the document's id, which is only unique within
        # its own table: asking for the movements of THIS firm's and THIS
        # client's document is what keeps a reversal from reading (and then
        # reversing) another's rows (POST-A-109).
        already = (
            db.table("inventory_stock_ledger").select("id")
            .eq("source_type", "sales_invoice").eq("source_id", invoice_id).eq("movement_type", "sale_reversal")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data
        )
        if already:
            return
        original_moves = (
            db.table("inventory_stock_ledger").select("*")
            .eq("source_type", "sales_invoice").eq("source_id", invoice_id).eq("movement_type", "sale")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .execute().data
        ) or []
        today = _today()
        movement_ids = []
        for mv in original_moves:
            qty = abs(Decimal(str(mv["quantity_delta"])))
            value = abs(int(mv["value_delta_paise"]))
            if qty <= 0:
                continue
            movement = record_stock_in(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=mv["service_catalogue_id"],
                movement_date=today, quantity=qty, total_cost_paise=value, movement_type="sale_reversal",
                source_type="sales_invoice", source_id=invoice_id, reference_no=invoice_no, created_by=created_by,
                policy=policy,
            )
            if movement and movement.get("id"):
                movement_ids.append(movement["id"])

        from services.phase2_journal_service import phase2_journal_service
        # Same invoice_no-or-id fallback apply_sale_to_inventory used when it
        # POSTED the COGS journal — an invoice with no invoice_no otherwise
        # posted "{id}-COGS" but this reverse path searched "-COGS" and never
        # found it (stock restored, COGS journal left standing).
        cogs_ref = f"{invoice_no or invoice_id}-COGS"
        jr = (
            db.table("journal_entries").select("id")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("reference_no", cogs_ref).eq("is_posted", True)
            .limit(1).execute().data
        )
        if jr:
            jrnl_id = jr[0]["id"]
            already_reversed = (
                db.table("journal_entries").select("id").eq("firm_id", firm_id).eq("reversal_of", jrnl_id)
                .limit(1).execute().data
            )
            if not already_reversed:
                reversal_id = phase2_journal_service.reverse_entry(
                    db, firm_id, jrnl_id, today,
                    narration=f"Cancellation of invoice {invoice_no} — inventory reversal",
                    created_by=created_by,
                )
                for mid in movement_ids:
                    _set_ledger_journal_entry_id(db, mid, reversal_id)
    except Exception as e:
        capture_posting_failure(
            e, operation="reverse_sale_stock",
            firm_id=firm_id, client_id=client_id, source_id=invoice_id, reference_no=invoice_no,
        )


def post_sale_return_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    value_paise: int, reference_no: str, source_type: Optional[str] = None,
    source_id: Optional[str] = None, created_by: Optional[str] = None, must_match: Optional[str] = None,
    by_centre: Mapping[Optional[str], int] = MappingProxyType({}),
) -> Optional[str]:
    """Dr Inventory / Cr Cost of Goods Sold — the mirror of
    post_cogs_journal_entry, for the returned-goods value on a credit note.
    Goods coming back into stock reverse the COGS that was posted when they
    were originally sold."""
    if value_paise <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
        cogs_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Cost of Goods Sold%", system_key="cogs")
        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-INVRET", narration=f"Inventory restored — sales return {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=[
                {"account_id": inventory_id, "debit_paise": value_paise, "credit_paise": 0, "narration": f"Inventory — {item_name}"},
                *({"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": 0, "credit_paise": value, "narration": f"COGS reversed — {item_name}"}
                  for leg, value in centre_legs.one_figure_by_centre(cogs_id, value_paise, by_centre).items()),
            ],
            must_match=must_match,
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_sale_return_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, value_paise=value_paise,
        )
        return None


def post_purchase_return_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    value_paise: int, reference_no: str, source_type: Optional[str] = None,
    source_id: Optional[str] = None, created_by: Optional[str] = None, must_match: Optional[str] = None,
    by_centre: Mapping[Optional[str], int] = MappingProxyType({}),
) -> Optional[str]:
    """Dr [Purchases/Expense] / Cr Inventory — the mirror of
    post_inventory_receipt_journal_entry, for the returned-goods value on a
    debit note. The debit side is the ledger journal_for_debit_note itself uses (purchases, else
    general expenses, domain/accounting/control_accounts) since
    a debit note line carries no per-line expense_account_id override."""
    if value_paise <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
        expense_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Purchase%")
        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-INVRET", narration=f"Inventory reduced — purchase return {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=[
                *({"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": value, "credit_paise": 0, "narration": f"Reclassify to expense — {item_name}"}
                  for leg, value in centre_legs.one_figure_by_centre(expense_id, value_paise, by_centre).items()),
                {"account_id": inventory_id, "debit_paise": 0, "credit_paise": value_paise, "narration": f"Inventory — {item_name}"},
            ],
            must_match=must_match,
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_purchase_return_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, value_paise=value_paise,
        )
        return None


def _sale_unit_cost_for_return(db, service_catalogue_id: str, invoice_id: Optional[str]) -> Optional[int]:
    """Cost basis for goods coming BACK into stock on a sales return: the
    unit cost the original sale relieved them at (the invoice's own 'sale'
    ledger rows), so the return restores exactly what the sale took out.
    None when the CN isn't linked to an invoice or the invoice had no sale
    movement for this item — the caller falls back to the current average."""
    if not invoice_id:
        return None
    rows = (
        db.table("inventory_stock_ledger").select("unit_cost_paise")
        .eq("source_type", "sales_invoice").eq("source_id", invoice_id)
        .eq("service_catalogue_id", service_catalogue_id).eq("movement_type", "sale")
        .limit(1).execute().data
    ) or []
    return int(rows[0]["unit_cost_paise"]) if rows else None


def apply_credit_note_to_inventory(db, *, firm_id: str, client_id: str, credit_note: dict, created_by: Optional[str] = None,
                                   resume: bool = False) -> "stock_effects.StockEffect":
    """Sales return: goods physically return to stock AT COST — the original
    sale's unit cost when the credit note references its invoice, else the
    item's current moving average — never at the credit note's taxable
    (SELLING) value. AS-2/Ind AS 2: inventory is carried at cost; restocking
    at the selling price inflated inventory by the sales margin and
    over-credited COGS (a full-margin return produced phantom negative
    COGS). A separate Dr Inventory / Cr COGS journal posts for the same
    realized total. Called AFTER the credit note is already issued and its
    own GL journal + AR sub-ledger application have committed
    (routers/credit_notes.py) — fail-soft, never raises; RETURNS what it did (POST-A-092).

    `resume=True` is the retry (`stock_resume`). A line with no journal behind it that was recorded while the item was already
    oversold is REFUSED on a retry, because its cost cannot be rebuilt from the row."""
    effect = stock_effects.StockEffect("credit_note", reference=credit_note.get("credit_note_no"))
    if note_goods.says_no_goods_came_back(credit_note):
        # POST-A-371: a note that says no goods came back (a price, rate or discount correction) moves neither stock nor cost. Asked here
        # as well as at the route because the retry (`stock_effect_retry_service`) calls this function directly.
        return effect
    try:
        # ONE read of the client's cost formula for the whole document, not
        # one per line — `clients` is a Singapore-to-Mumbai round trip
        # (CLAUDE.md, "Reporting performance"). The policy carries its own
        # client so a line cannot be priced on another client's formula.
        policy = resolve_costing_policy(db, client_id)
        cn_id = credit_note["id"]
        cn_no: str = credit_note.get("credit_note_no") or cn_id
        invoice_id = credit_note.get("sales_invoice_id")
        lines = (
            db.table("credit_note_lines")
            .select("id, description, quantity, taxable_amount_paise, service_catalogue_id, cost_centre_id")
            .eq("credit_note_id", cn_id)
            .order("id")  # the order a retry reads them in too (`stock_resume`), so a row is matched to the same line both times
            .execute().data
        ) or []
        catalogue_ids = list({l["service_catalogue_id"] for l in lines if l.get("service_catalogue_id")})
        if not catalogue_ids:
            return effect
        # The firm and client filters are what keep a line naming another firm's
        # or another client's item out; see apply_sale_to_inventory for why.
        items = (
            db.table("service_catalogue").select("id, kind, name")
            .in_("id", catalogue_ids).eq("firm_id", firm_id).eq("client_id", client_id).execute().data
        ) or []
        _note_unresolved_catalogue_ids("credit note", catalogue_ids, items)
        goods_by_id = {i["id"]: i for i in items if i.get("kind") == "good"}
        prior = _prior_movements(db, resume, firm_id=firm_id, client_id=client_id, source_type="credit_note",
                                 source_id=cn_id, movement_type="sale_return")
        if prior is not None:
            prior.rehearse([(l["service_catalogue_id"], l["quantity"]) for l in lines
                            if goods_by_id.get(l.get("service_catalogue_id")) and l.get("quantity") and float(l["quantity"]) > 0],
                           refuse=stock_resume.REFUSE_UNJOURNALLED_SHORT)
        total_value = 0
        by_centre: Counter = Counter()
        movement_ids = []
        for line in lines:
            item = goods_by_id.get(line.get("service_catalogue_id"))
            qty = line.get("quantity")
            if not item or not qty or float(qty) <= 0:
                continue
            effect.goods_lines += 1
            movement = (prior.take(item["id"], qty, refuse=stock_resume.REFUSE_UNJOURNALLED_SHORT) if prior is not None else None)
            if movement is not None:
                effect.moved_lines += 1
                if movement.get("journal_entry_id"):
                    continue  # moved and journalled by an earlier run: nothing left to do for this line
                # Not short when it was recorded (the retry refuses that), so the whole cost went into stock: the row's own value.
                value = int(movement["value_delta_paise"])
            else:
                unit_cost = _sale_unit_cost_for_return(db, item["id"], invoice_id)
                if unit_cost is None:
                    prev = _last_ledger_row(db, item["id"])
                    unit_cost = int(prev["running_avg_cost_paise"]) if prev else 0
                value = _round_paise(Decimal(str(qty)) * unit_cost)
                movement = record_stock_in(
                    db, firm_id=firm_id, client_id=client_id, service_catalogue_id=item["id"],
                    movement_date=credit_note["credit_note_date"], quantity=qty, total_cost_paise=value,
                    movement_type="sale_return", source_type="credit_note", source_id=cn_id,
                    reference_no=cn_no, created_by=created_by,
                    policy=policy,
                )
                effect.moved_lines += 1
            total_value += value
            by_centre[centre_legs.centre_of(line)] += value
            if movement and movement.get("id"):
                movement_ids.append(movement["id"])
        effect.lines_done = True
        if total_value > 0:
            journal_id = post_sale_return_journal_entry(
                db, firm_id=firm_id, client_id=client_id, movement_date=credit_note["credit_note_date"],
                item_name=f"credit note {cn_no}", value_paise=total_value, reference_no=cn_no,
                source_type="credit_note", source_id=cn_id, created_by=created_by,
                must_match=(f"credit note {cn_no}" if resume else None), by_centre=by_centre,
            )
            effect.note_journal(bool(journal_id))
            for mid in movement_ids:
                _set_ledger_journal_entry_id(db, mid, journal_id)
    except Exception as e:
        _apply_failed(
            effect, e, "apply_credit_note_to_inventory",
            firm_id=firm_id, client_id=client_id, source_id=credit_note.get("id"),
            reference_no=credit_note.get("credit_note_no"),
        )
    return effect


def apply_debit_note_to_inventory(db, *, firm_id: str, client_id: str, debit_note: dict, created_by: Optional[str] = None,
                                  resume: bool = False) -> "stock_effects.StockEffect":
    """Purchase return: goods physically leave stock. Stock-OUT at the
    CURRENT moving-average cost (same convention as a sale), plus a
    separate Dr Expense / Cr Inventory journal entry for the realised
    value. Called AFTER the debit note is already issued and its own GL
    journal + AP sub-ledger application have committed
    (routers/debit_notes.py) — fail-soft, never raises; RETURNS what it did (POST-A-092). `resume=True` is the retry
    (`stock_resume`)."""
    effect = stock_effects.StockEffect("debit_note", reference=debit_note.get("debit_note_no"))
    if note_goods.says_no_goods_came_back(debit_note):
        # POST-A-371: a price or rate correction moves neither stock nor cost; see apply_credit_note_to_inventory.
        return effect
    try:
        # ONE read of the client's cost formula for the whole document, not
        # one per line — `clients` is a Singapore-to-Mumbai round trip
        # (CLAUDE.md, "Reporting performance"). The policy carries its own
        # client so a line cannot be priced on another client's formula.
        policy = resolve_costing_policy(db, client_id)
        dn_id = debit_note["id"]
        dn_no: str = debit_note.get("debit_note_no") or dn_id
        lines = (
            db.table("debit_note_lines")
            .select("id, description, quantity, service_catalogue_id, cost_centre_id")
            .eq("debit_note_id", dn_id)
            .order("id")  # the order a retry reads them in too (`stock_resume`), so a row is matched to the same line both times
            .execute().data
        ) or []
        catalogue_ids = list({l["service_catalogue_id"] for l in lines if l.get("service_catalogue_id")})
        if not catalogue_ids:
            return effect
        # The firm and client filters are what keep a line naming another firm's
        # or another client's item out; see apply_sale_to_inventory for why.
        items = (
            db.table("service_catalogue").select("id, kind, name")
            .in_("id", catalogue_ids).eq("firm_id", firm_id).eq("client_id", client_id).execute().data
        ) or []
        _note_unresolved_catalogue_ids("debit note", catalogue_ids, items)
        goods_by_id = {i["id"]: i for i in items if i.get("kind") == "good"}
        prior = _prior_movements(db, resume, firm_id=firm_id, client_id=client_id, source_type="debit_note",
                                 source_id=dn_id, movement_type="purchase_return")
        if prior is not None:
            prior.rehearse([(l["service_catalogue_id"], l["quantity"]) for l in lines
                            if goods_by_id.get(l.get("service_catalogue_id")) and l.get("quantity") and float(l["quantity"]) > 0])
        total_value = 0
        by_centre: Counter = Counter()
        movement_ids = []
        for line in lines:
            item = goods_by_id.get(line.get("service_catalogue_id"))
            qty = line.get("quantity")
            if not item or not qty or float(qty) <= 0:
                continue
            effect.goods_lines += 1
            movement, journalled = _resume_or_record(prior, effect, item["id"], qty, functools.partial(
                record_stock_out, db, firm_id=firm_id, client_id=client_id, service_catalogue_id=item["id"],
                movement_date=debit_note["debit_note_date"], quantity=qty, movement_type="purchase_return",
                source_type="debit_note", source_id=dn_id, reference_no=dn_no, created_by=created_by,
                policy=policy,
            ))
            if journalled:
                continue  # moved and journalled by an earlier run: nothing left to do for this line
            total_value += abs(int(movement["value_delta_paise"]))
            by_centre[centre_legs.centre_of(line)] += abs(int(movement["value_delta_paise"]))
            if movement.get("id"):
                movement_ids.append(movement["id"])
        effect.lines_done = True
        if total_value > 0:
            journal_id = post_purchase_return_journal_entry(
                db, firm_id=firm_id, client_id=client_id, movement_date=debit_note["debit_note_date"],
                item_name=f"debit note {dn_no}", value_paise=total_value, reference_no=dn_no,
                source_type="debit_note", source_id=dn_id, created_by=created_by,
                must_match=_must_match(resume, f"debit note {dn_no}"), by_centre=by_centre,
            )
            effect.note_journal(bool(journal_id))
            for mid in movement_ids:
                _set_ledger_journal_entry_id(db, mid, journal_id)
    except Exception as e:
        _apply_failed(
            effect, e, "apply_debit_note_to_inventory",
            firm_id=firm_id, client_id=client_id, source_id=debit_note.get("id"),
            reference_no=debit_note.get("debit_note_no"),
        )
    return effect


def reverse_purchase_stock(db, *, firm_id: str, client_id: str, bill_id: str, bill_reference: str, created_by: Optional[str] = None) -> None:
    try:
        # ONE read of the client's cost formula for the whole document, not
        # one per line — `clients` is a Singapore-to-Mumbai round trip
        # (CLAUDE.md, "Reporting performance"). The policy carries its own
        # client so a line cannot be priced on another client's formula.
        policy = resolve_costing_policy(db, client_id)
        already = (
            db.table("inventory_stock_ledger").select("id")
            .eq("source_type", "purchase_bill").eq("source_id", bill_id).eq("movement_type", "purchase_reversal")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data
        )
        if already:
            return
        original_moves = (
            db.table("inventory_stock_ledger").select("*")
            .eq("source_type", "purchase_bill").eq("source_id", bill_id).eq("movement_type", "purchase")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .execute().data
        ) or []
        today = _today()
        movement_ids = []
        for mv in original_moves:
            qty = abs(Decimal(str(mv["quantity_delta"])))
            if qty <= 0:
                continue
            # Reverse at the ORIGINAL received value, not the current moving
            # average — the journal side reverses the original "-INV" entry at
            # its original value, and the two sides must remove the same
            # amount or Inventory GL permanently drifts from the stock ledger.
            movement = record_stock_out_at_value(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=mv["service_catalogue_id"],
                movement_date=today, quantity=qty, value_paise=abs(int(mv["value_delta_paise"])),
                movement_type="purchase_reversal",
                source_type="purchase_bill", source_id=bill_id, reference_no=bill_reference, created_by=created_by,
                policy=policy,
            )
            if movement.get("id"):
                movement_ids.append(movement["id"])

        from services.phase2_journal_service import phase2_journal_service, purchase_bill_journal_ref
        # New receipts post the capitalisation journal under the system-unique
        # PB-{id} base ref; receipts from before that fix used the vendor's
        # bill number — try both so old bills stay reversible.
        jr = None
        for inv_ref in (f"{purchase_bill_journal_ref(bill_id)}-INV", f"{bill_reference}-INV"):
            jr = (
                db.table("journal_entries").select("id")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("reference_no", inv_ref).eq("is_posted", True)
                .limit(1).execute().data
            )
            if jr:
                break
        if jr:
            jrnl_id = jr[0]["id"]
            already_reversed = (
                db.table("journal_entries").select("id").eq("firm_id", firm_id).eq("reversal_of", jrnl_id)
                .limit(1).execute().data
            )
            if not already_reversed:
                reversal_id = phase2_journal_service.reverse_entry(
                    db, firm_id, jrnl_id, today,
                    narration=f"Cancellation of purchase bill {bill_reference} — inventory reversal",
                    created_by=created_by,
                )
                for mid in movement_ids:
                    _set_ledger_journal_entry_id(db, mid, reversal_id)

        # task #103: also reverse any oversold COGS true-up posted alongside
        # this bill's receipt (post_inventory_trueup_journal_entry) —
        # cancelling the bill withdraws the "real cost" that correction was
        # based on, so leaving it standing would permanently correct an
        # earlier oversold sale's COGS using a cost from a bill that no
        # longer exists. Independent of the -INV journal above: a bill that
        # was ENTIRELY a true-up (fully absorbed into a prior deficit, no
        # excess) never posts a -INV journal at all.
        trueup_ref = f"{purchase_bill_journal_ref(bill_id)}-COGSTRUEUP"
        tjr = (
            db.table("journal_entries").select("id")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("reference_no", trueup_ref).eq("is_posted", True)
            .limit(1).execute().data
        )
        if tjr:
            tjrnl_id = tjr[0]["id"]
            already_reversed_trueup = (
                db.table("journal_entries").select("id").eq("firm_id", firm_id).eq("reversal_of", tjrnl_id)
                .limit(1).execute().data
            )
            if not already_reversed_trueup:
                phase2_journal_service.reverse_entry(
                    db, firm_id, tjrnl_id, today,
                    narration=f"Cancellation of purchase bill {bill_reference} — oversold true-up reversal",
                    created_by=created_by,
                )
    except Exception as e:
        capture_posting_failure(
            e, operation="reverse_purchase_stock",
            firm_id=firm_id, client_id=client_id, source_id=bill_id, reference_no=bill_reference,
        )


# ── Manual stock adjustment ──────────────────────────────────────────────────
# The only movement not driven by a sales invoice / purchase bill / credit
# note / debit note — a CA-initiated physical-count correction, damage,
# theft, destruction or free-sample giveaway (routers/inventory.py). CGST
# Act §17(5)(h): ITC must be reversed for goods lost, stolen, destroyed,
# written off, or given away as gifts/free samples — never for a favourable
# count surplus. Whether reverse_itc applies is a CA judgment call passed in
# by the caller, never inferred here (see models/inventory.py's docstring).

def _movement_journal_ref(prefix: str, movement_id) -> str:
    """System-unique journal reference for a manual inventory movement
    (adjustment / NRV write-down) — same fix as purchase_bill_journal_ref
    (services/phase2_journal_service.py). routers/inventory.py defaults its
    reference_no to just the adjustment/writedown DATE when the CA doesn't
    supply one, which has no uniqueness guarantee: two same-day adjustments
    (different items, or the same item twice) produced identical journal
    reference_no values, and _create_journal's (firm, client, reference_no,
    entry_date) idempotency guard silently deduped the second journal onto
    the first — its value never posted to the General Ledger even though the
    stock ledger recorded it correctly. The ledger row's own DB-generated id
    is unique per movement, so the journal reference derives from it; the
    human-facing reference_no stays on the stock ledger row for the CA to
    read (record_stock_adjustment/record_nrv_writedown, called separately
    above)."""
    return f"{prefix}-{str(movement_id)[:8].upper()}"

def record_stock_adjustment(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    quantity, direction: str, reference_no: Optional[str] = None, created_by: Optional[str] = None,
    policy=None,
) -> dict:
    """direction="increase": stock-IN valued at the CURRENT average cost —
    keeps the average stable rather than diluting/inflating it with an
    assumed cost for stock whose origin is unknown (a physical count found
    more than the books show). direction="decrease": stock-OUT, priced at
    the current average like a sale (record_stock_out's own zero-baseline
    behavior applies unchanged if this item somehow has no history yet)."""
    if direction == "increase":
        prev = _last_ledger_row(db, service_catalogue_id)
        prev_avg = int(prev["running_avg_cost_paise"]) if prev else 0
        total_cost_paise = _round_paise(Decimal(str(quantity)) * prev_avg)
        return record_stock_in(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, quantity=quantity, total_cost_paise=total_cost_paise,
            movement_type="adjustment", source_type="adjustment", source_id=None,
            reference_no=reference_no, created_by=created_by,
            policy=policy,
        )
    return record_stock_out(
        db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
        movement_date=movement_date, quantity=quantity, movement_type="adjustment",
        source_type="adjustment", source_id=None, reference_no=reference_no, created_by=created_by,
        policy=policy,
    )


def _register_itc_reversal(
    db, *, firm_id: str, client_id: str, journal_entry_id: str, movement_date: str,
    item_name: str, credit: write_off_credit.WriteOffCredit, said: list[str],
    created_by: Optional[str] = None,
) -> None:
    """Declare the §17(5)(h) reversal on GSTR-3B Table 4(B)(1) (INV-06).

    IT WAS POSTED AND DECLARED NOWHERE. 4(B)(1) is derived from cancelled bills
    and blocked credit on bill lines, and the reversal register refused
    permanent grounds outright — so the GL gave the credit back and the
    prepared return still claimed it. Migration 362 widened the register;
    this is what puts the row in it.

    THE HEADS ARE THE PURCHASES' (POST-B-223). A write-off is not a supply, so
    nothing on it says whether the credit taken was IGST or CGST+SGST: that is a
    fact about the bills the goods came on, and `domain/inventory/write_off_credit`
    reads it there. Goods that came on no bill recorded here are worked at the
    item's own rate, split intra-State unless the CA says otherwise, and the
    row's own note says which units those are.

    FAIL-SOFT, like everything else on this path. A register row that cannot be
    written must not take the stock movement down with it — the movement is the
    fact, and the declaration can be added by hand. It is logged, not swallowed
    silently.
    """
    try:
        from services import itc_register_service

        itc_register_service.record_reversal(
            db, firm_id, client_id,
            journal_entry_id=journal_entry_id,
            period=f"{str(movement_date)[5:7]}{str(movement_date)[:4]}",
            reason_code="section_17_5_h",
            amounts=credit.heads,
            purchase_bill_id=credit.portions[0][0].bill_id if len(credit.portions) == 1 and credit.rate_quantity <= 0 else None,
            notes=" ".join([f"Stock write-off — {item_name}.", *said]),
            actor_id=created_by,
        )
    except Exception as e:                                        # noqa: BLE001
        capture_posting_failure(
            e, operation="register_stock_writeoff_itc_reversal",
            firm_id=firm_id, client_id=client_id,
            journal_entry_id=journal_entry_id, itc_reversed=credit.total_paise,
        )


def post_stock_writeoff_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    value_paise: int, gst_rate_bps: int, reverse_itc: bool, reference_no: str,
    source_type: Optional[str] = None, source_id: Optional[str] = None, created_by: Optional[str] = None,
    itc_reversal_is_interstate: Optional[bool] = None,
    credit: Optional[write_off_credit.WriteOffCredit] = None, said: Optional[list[str]] = None,
) -> Optional[str]:
    """Dr Stock Write-off Expense / Cr Inventory for the item's carrying
    value, plus — when reverse_itc is True — an additional Dr [same
    write-off account] / Cr input credit reversing the ITC originally claimed
    on the goods (CGST Act §17(5)(h)), each head to its own ledger. `credit` is
    what the bills they came on say (POST-B-223); without one the whole value
    is APPROXIMATED at this item's own gst_rate_bps, and the note says so."""
    if value_paise <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
        writeoff_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Write%off%")

        lines = [
            {"account_id": writeoff_id, "debit_paise": value_paise, "credit_paise": 0, "narration": f"Stock write-off — {item_name}"},
            {"account_id": inventory_id, "debit_paise": 0, "credit_paise": value_paise, "narration": f"Inventory reduced — {item_name}"},
        ]
        if credit is None:
            credit = write_off_credit.worked({}, {}, quantity=Decimal(1), value_paise=value_paise, rate_bps=gst_rate_bps, is_interstate=itc_reversal_is_interstate)
            said = write_off_credit.said(credit, is_interstate=itc_reversal_is_interstate)
        if reverse_itc and credit.unsaid_paise:
            raise ValueError(write_off_credit.ASK_WHERE_BOUGHT)      # both doors ask before this; nothing is split on nobody's word
        itc_reversed = credit.total_paise if reverse_itc else 0
        if itc_reversed > 0:
            lines.append({"account_id": writeoff_id, "debit_paise": itc_reversed, "credit_paise": 0, "narration": f"ITC reversed (CGST Act §17(5)(h)) — {item_name}"})
            lines.extend(phase2_journal_service.input_tax_lines(
                db, firm_id, client_id, {"CGST": credit.heads["cgst_paise"], "SGST": credit.heads["sgst_paise"], "IGST": credit.heads["igst_paise"]},
                side="credit_paise", narration=f"GST input credit reversed — {item_name}"))
            if credit.heads["cess_paise"] > 0:
                lines.append({"account_id": phase2_journal_service._find_account(db, firm_id, client_id, "%Compensation Cess Input%", system_key="gst_cess_input"),
                              "debit_paise": 0, "credit_paise": credit.heads["cess_paise"], "narration": f"Compensation cess credit reversed — {item_name}"})

        journal_id = phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-WOFF", narration=f"Stock write-off — {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=lines,
        )
        if reverse_itc and itc_reversed and journal_id:
            _register_itc_reversal(
                db, firm_id=firm_id, client_id=client_id, journal_entry_id=journal_id,
                movement_date=movement_date, item_name=item_name,
                credit=credit, said=said or [], created_by=created_by,
            )
        return journal_id
    except Exception as e:
        capture_posting_failure(
            e, operation="post_stock_writeoff_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, value_paise=value_paise,
        )
        return None


def post_stock_surplus_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    value_paise: int, reference_no: str, source_type: Optional[str] = None,
    source_id: Optional[str] = None, created_by: Optional[str] = None,
) -> Optional[str]:
    """Dr Inventory / Cr Miscellaneous Income — a physical count found MORE
    stock than the books show. No GST/ITC implication: CGST Act §17(5)(h)
    governs credit reversal on lost/destroyed/gifted goods, not a
    favourable count."""
    if value_paise <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
        income_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Miscellaneous Income%")
        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-SURP", narration=f"Stock surplus — {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=[
                {"account_id": inventory_id, "debit_paise": value_paise, "credit_paise": 0, "narration": f"Inventory increased — {item_name}"},
                {"account_id": income_id, "debit_paise": 0, "credit_paise": value_paise, "narration": f"Stock surplus — {item_name}"},
            ],
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_stock_surplus_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, value_paise=value_paise,
        )
        return None


def apply_stock_adjustment(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    quantity, direction: str, reverse_itc: bool = False, reference_no: Optional[str] = None,
    created_by: Optional[str] = None, itc_reversal_is_interstate: Optional[bool] = None,
    policy=None, credit: Optional[write_off_credit.WriteOffCredit] = None, said: Optional[list[str]] = None,
) -> Optional[dict]:
    """One call per manual stock adjustment (routers/inventory.py). Fail-soft
    — never raises; a missing chart-of-accounts entry degrades the journal,
    never the stock movement itself. Returns the ledger row, or None if the
    item can't be found (the router already 404s on that case, so this is
    only a defensive fallback)."""
    try:
        items = (
            db.table("service_catalogue").select("id, name, gst_rate_bps")
            .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data
        ) or []
        if not items:
            return None
        item = items[0]
        item_name = item.get("name") or "item"

        movement = record_stock_adjustment(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, quantity=quantity, direction=direction,
            reference_no=reference_no, created_by=created_by,
            policy=policy,
        )
        value_paise = abs(int(movement["value_delta_paise"]))
        journal_ref = _movement_journal_ref("ADJ", movement.get("id"))
        if direction == "decrease":
            journal_id = post_stock_writeoff_journal_entry(
                db, firm_id=firm_id, client_id=client_id, movement_date=movement_date,
                item_name=item_name, value_paise=value_paise, gst_rate_bps=int(item.get("gst_rate_bps") or 0),
                reverse_itc=reverse_itc, reference_no=journal_ref,
                source_type=JS.STOCK_ADJUSTMENT, source_id=movement.get("id"), created_by=created_by,
                itc_reversal_is_interstate=itc_reversal_is_interstate, credit=credit, said=said,
            )
        else:
            journal_id = post_stock_surplus_journal_entry(
                db, firm_id=firm_id, client_id=client_id, movement_date=movement_date,
                item_name=item_name, value_paise=value_paise, reference_no=journal_ref,
                source_type=JS.STOCK_ADJUSTMENT, source_id=movement.get("id"), created_by=created_by,
            )
        _set_ledger_journal_entry_id(db, movement.get("id"), journal_id)
        if direction == "decrease" and reverse_itc and credit is not None:
            from services import write_off_credit_service
            write_off_credit_service.keep_the_bills(db, firm_id=firm_id, client_id=client_id, item_id=service_catalogue_id, movement_id=str(movement.get("id")), credit=credit,
                                                    actor_id=created_by)
        return movement
    except Exception as e:
        capture_posting_failure(
            e, operation="apply_stock_adjustment",
            firm_id=firm_id, client_id=client_id, source_id=service_catalogue_id,
            reference_no=reference_no,
        )
        return None


# ── Lower-of-cost-or-NRV write-down ──────────────────────────────────────────
# AS-2 / Ind AS 2 / ICDS-II: inventory must be carried at the LOWER of cost
# or net realisable value. A VALUE-only movement — quantity never changes —
# distinct from a manual stock adjustment (which always represents a
# quantity change). movement_type='nrv_writedown' (migration 191).

def _compute_nrv_writedown(prev_qty: Decimal, prev_value_paise: int, nrv_per_unit_paise: int) -> Optional[dict]:
    """Pure math, no I/O. Returns None when NRV is already >= the current
    carrying value — no write-down needed, inventory stays at cost (the
    normal case)."""
    if prev_qty <= 0:
        return None
    new_value = _round_paise(prev_qty * nrv_per_unit_paise)
    if new_value >= prev_value_paise:
        return None
    new_avg = _round_paise(Decimal(new_value) / prev_qty)
    return {
        "quantity_delta": Decimal("0"),
        "unit_cost_paise": nrv_per_unit_paise,
        "value_delta_paise": new_value - prev_value_paise,  # negative
        "running_qty_units": prev_qty,
        "running_avg_cost_paise": new_avg,
        "running_value_paise": new_value,
    }


def preview_nrv_writedown(db, service_catalogue_id: str, nrv_per_unit_paise: int) -> dict:
    """What `record_nrv_writedown` would do for this NRV right now, WITHOUT doing it (POST-A-134).

    The write-down modal used to work this out in the browser as (average cost - NRV) x quantity in binary floating
    point. That is a different formula from the one that posts: this module compares the CARRYING VALUE on the
    ledger's latest row (the exact total cost, which is not average cost x quantity because the average is rounded to
    a paisa) with the exact quantity x NRV rounded half up. So the preview could say "no write-down needed" where the
    server would post one, or name an amount a few paise or rupees away from the one that posted. It now asks here,
    and the arithmetic is `_compute_nrv_writedown`, the function the posting uses, read from the same row.

    Reads only. Nothing is inserted, no version is bumped, no journal is posted."""
    return nrv_writedown_answer(_last_ledger_row(db, service_catalogue_id), nrv_per_unit_paise)


def preview_issue_value(db, service_catalogue_id: str, quantity, policy) -> int:
    """What issuing `quantity` of the item now would take out of the books, on the client's own formula, WITHOUT recording it
    (POST-B-217: a production run asks it before its first movement, so other outputs valued above the run's cost are refused
    while nothing has moved). The same arithmetic `record_stock_out` runs, read from the same latest row and layers."""
    prev = _last_ledger_row(db, service_catalogue_id)
    prev_qty = Decimal(str(prev["running_qty_units"])) if prev else Decimal("0")
    prev_value = int(prev["running_value_paise"]) if prev else 0
    prev_avg = int(prev["running_avg_cost_paise"]) if prev else 0
    if policy.is_fifo:
        calc = _compute_stock_out_fifo(prev_qty, prev_value, Decimal(str(quantity)), _open_layers(db, service_catalogue_id, prev))
    else:
        calc = _compute_stock_out(prev_qty, prev_value, prev_avg, Decimal(str(quantity)))
    return abs(int(calc["value_delta_paise"]))


def nrv_writedown_answer(prev: Optional[dict], nrv_per_unit_paise: int) -> dict:
    """What a write-down to this NRV would do to the stock this ledger row holds: the one answer the single-item preview
    and the cross-item review (POST-A-111) both give, from `_compute_nrv_writedown`, the function the posting runs.

    `prev` is the item's latest ledger row (`_last_ledger_row`, or the same row `stock_latest_rows` returns for many items
    at once), or None for an item that has never moved. Pure: no I/O, no rounding of its own."""
    if prev is None:
        return {"has_stock": False, "needed": False, "quantity_units": "0",
                "carrying_value_paise": 0, "new_value_paise": 0, "write_down_paise": 0}
    prev_qty = Decimal(str(prev["running_qty_units"]))
    prev_value = int(prev["running_value_paise"])
    calc = _compute_nrv_writedown(prev_qty, prev_value, nrv_per_unit_paise)
    if calc is None:
        return {"has_stock": prev_qty > 0, "needed": False, "quantity_units": str(prev_qty),
                "carrying_value_paise": prev_value, "new_value_paise": prev_value, "write_down_paise": 0}
    return {"has_stock": True, "needed": True, "quantity_units": str(prev_qty),
            "carrying_value_paise": prev_value, "new_value_paise": calc["running_value_paise"],
            "write_down_paise": -calc["value_delta_paise"]}


def record_nrv_writedown(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    nrv_per_unit_paise: int, reference_no: Optional[str] = None, created_by: Optional[str] = None,
    policy=None,
) -> Optional[dict]:
    """Returns None if this item has no stock (nothing to write down) or if
    the supplied NRV is already >= the current average cost — both
    legitimate no-ops, never an error."""
    resolved = _policy(db, client_id, policy)

    def _attempt():
        # Version read BEFORE the ledger read — see seed_opening_balance's
        # _attempt for why the order matters (task #241).
        version = _read_stock_version(db, service_catalogue_id)
        prev = _last_ledger_row(db, service_catalogue_id)
        if prev is None:
            return None
        prev_qty = Decimal(str(prev["running_qty_units"]))
        prev_value = int(prev["running_value_paise"])
        calc = _compute_nrv_writedown(prev_qty, prev_value, nrv_per_unit_paise)
        if calc is None:
            return None
        return _insert_and_cache(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, movement_type="nrv_writedown", calc=calc,
            source_type="nrv_writedown", source_id=None, reference_no=reference_no, created_by=created_by,
            expected_version=version, costing_method=resolved.method,
        )

    return _with_stock_cas_retry(_attempt)


def post_nrv_writedown_journal_entry(
    db, *, firm_id: str, client_id: str, movement_date: str, item_name: str,
    value_paise: int, reference_no: str, source_type: Optional[str] = None,
    source_id: Optional[str] = None, created_by: Optional[str] = None,
) -> Optional[str]:
    """Dr Inventory Write-down Expense / Cr Inventory for the shortfall
    between cost and net realisable value (AS-2 / Ind AS 2 / ICDS-II)."""
    if value_paise <= 0:
        return None
    try:
        from services.phase2_journal_service import phase2_journal_service

        inventory_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
        writedown_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Write%down%")

        return phase2_journal_service._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=movement_date,
            reference_no=f"{reference_no}-NRV", narration=f"Inventory write-down to net realisable value — {item_name}",
            entry_type="Journal", source_type=source_type, source_id=source_id, created_by=created_by,
            lines=[
                {"account_id": writedown_id, "debit_paise": value_paise, "credit_paise": 0, "narration": f"NRV write-down — {item_name}"},
                {"account_id": inventory_id, "debit_paise": 0, "credit_paise": value_paise, "narration": f"Inventory reduced to NRV — {item_name}"},
            ],
        )
    except Exception as e:
        capture_posting_failure(
            e, operation="post_nrv_writedown_journal_entry",
            firm_id=firm_id, client_id=client_id, reference_no=reference_no,
            source_type=source_type, source_id=source_id, value_paise=value_paise,
        )
        return None


def apply_nrv_writedown(
    db, *, firm_id: str, client_id: str, service_catalogue_id: str, movement_date: str,
    nrv_per_unit_paise: int, reference_no: Optional[str] = None, created_by: Optional[str] = None,
    policy=None,
) -> Optional[dict]:
    """One call per manual NRV write-down (routers/inventory.py). Fail-soft
    — never raises. Returns None when there's no stock to write down or NRV
    is already >= cost (both legitimate no-ops, not failures), and when the
    item is not this firm's and this client's: the route asks that already,
    but this function is the one that moves the stock, so it asks too, as
    `apply_stock_adjustment` now does (POST-A-109)."""
    try:
        items = (
            db.table("service_catalogue").select("id, name")
            .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data
        ) or []
        if not items:
            return None
        item_name = items[0].get("name") or "item"

        movement = record_nrv_writedown(
            db, firm_id=firm_id, client_id=client_id, service_catalogue_id=service_catalogue_id,
            movement_date=movement_date, nrv_per_unit_paise=nrv_per_unit_paise,
            reference_no=reference_no, created_by=created_by,
            policy=policy,
        )
        if not movement:
            return None
        write_down_paise = abs(int(movement["value_delta_paise"]))
        journal_ref = _movement_journal_ref("NRV", movement.get("id"))
        journal_id = post_nrv_writedown_journal_entry(
            db, firm_id=firm_id, client_id=client_id, movement_date=movement_date,
            item_name=item_name, value_paise=write_down_paise, reference_no=journal_ref,
            source_type=JS.STOCK_WRITEDOWN, source_id=movement.get("id"), created_by=created_by,
        )
        _set_ledger_journal_entry_id(db, movement.get("id"), journal_id)
        return movement
    except Exception as e:
        capture_posting_failure(
            e, operation="apply_nrv_writedown",
            firm_id=firm_id, client_id=client_id, source_id=service_catalogue_id,
            reference_no=reference_no,
        )
        return None
