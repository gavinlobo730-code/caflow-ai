"""
Inventory — stock register, per-item movement ledger, and manual stock
adjustment for kind='good' Product/Service catalogue items (migration 188;
costing engine in domain/inventory_service.py). Most stock movements are
written as a side effect of issuing a sales invoice, receiving a purchase
bill, issuing a credit/debit note (routers/sales_invoices.py,
routers/purchase_bills.py, routers/credit_notes.py, routers/debit_notes.py),
or seeding an opening balance (routers/service_catalogue.py) — never
directly through this router. The one exception is POST .../adjust below:
a CA-initiated physical-count correction, damage, theft, destruction or
free-sample giveaway, the only movement with no other document to attach to.
"""
import os
import logging
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional
from models.common import api_response
from models.inventory import (StockAdjustmentIn, WriteOffCreditIn, units_by_bill, NrvWritedownIn, NrvWritedownPreviewIn,
                              NrvReviewSheetIn, NrvReviewPostIn,
                              StockCountOpenIn, StockCountSaveIn,
                              CostingPolicyIn, StockEffectRetryIn, StockEffectSettleIn)
from core.permissions import rbac
from services.audit_service import audited
from core.authz import assert_client_access
from core.db_paging import fetch_all_ordered
from services.audit_service import log_event
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services import write_off_credit_service
from domain.inventory import adjustment_effect

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.inventory")

router = APIRouter(prefix="/api/inventory", tags=["inventory"])


def _last_ledger_rows(db, firm_id: str, client_id: str, item_ids: set[str]) -> dict[str, dict]:
    """Each item's current (most-recently-recorded) ledger row: the running_qty_units / running_avg_cost_paise / running_value_paise
    every new movement chains from (domain/inventory_service.py::_last_ledger_row), for the whole register in ONE question (POST-A-435).

    WHAT IT REPLACED. A scan of the client's movements newest first, with an IN list that shrank as items were found (INV-07), capped
    at eight pages of a thousand. Each page found the items among its rows, so it ran out only when page after page was filled by one
    busy item each; every item older than eight such items was not reached, and the register showed it as zero quantity and zero
    value, with a log line only. The answer is one row per item, so it is asked where the
    rows are: `public.stock_latest_rows` (migration 588) probes each item once and returns its latest row, newest `created_at` and then
    `id`, the order `_last_ledger_row` chains from.

    `services/stock_latest_rows_service.latest_rows_for` asks it (the nightly cache-drift check asks the same function): on the
    privileged client after the route asserted the caller's access, as ONE jsonb array (a set of rows would be cut at 1,000), raising on
    anything else so the route says the register could not be loaded rather than showing zeros. An item absent from the answer has
    never had a movement, which the register shows as nothing received.
    """
    from services.stock_latest_rows_service import latest_rows_for
    return latest_rows_for(db, firm_id, client_id, item_ids)


@router.get("/items")
def list_stock_items(
    client_id: str = Query(..., description="CA client ID — stock is client-owned, same as the catalogue"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Stock register: every kind='good' catalogue item for this client, with
    its current on-hand quantity, moving-average cost, and stock value —
    read from inventory_stock_ledger's running totals (the authoritative
    figures every posting chains from), not recomputed from
    service_catalogue's cache. qty * avg_cost re-rounds an already-rounded
    average cost at display time, which can drift a few paise per item from
    the ledger's exact cumulative value and, summed across the whole
    register, no longer ties to the Balance Sheet Inventory account. Items
    with no ledger history yet (never received a stock-in movement) show 0,
    same as before."""
    assert_client_access(current_user, client_id)
    try:
        if _USE_MOCK:
            return api_response(True, [])

        firm_id = current_user.get("firm_id")
        from core.supabase_client import get_supabase
        db = get_supabase()
        # Every good of the client, in name order (POST-A-435): one request answered at most a thousand, so a client with more goods
        # saw the first thousand with nothing saying so. The shared ordered reader ends the order in id.
        rows = fetch_all_ordered(
            lambda: (db.table("service_catalogue")
                     .select("id, name, description, hsn_sac, unit, kind, is_active")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("kind", "good")),
            ("name",), label="inventory.stock_register_items")
        last_rows = _last_ledger_rows(db, firm_id, client_id, {r["id"] for r in rows})
        for r in rows:
            last = last_rows.get(r["id"])
            qty = float(last["running_qty_units"]) if last else 0.0
            avg = int(last["running_avg_cost_paise"]) if last else 0
            value = int(last["running_value_paise"]) if last else 0
            r["stock_qty_units"] = qty
            r["avg_cost_paise"] = avg
            r["stock_value_paise"] = value
        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_stock_items: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load the stock register. Please try again.") from e


@router.get("/stock-summary")
def stock_summary(
    client_id: str = Query(..., description="CA client ID — stock is client-owned"),
    as_of: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to today in IST"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Closing stock as at a date — the statement that ties to the Inventories
    line on the balance sheet, and the quantitative-details working paper a
    §44AB audit expects.

    Distinct from GET /items, which is the CURRENT position and takes no date.
    The two deliberately answer different questions: /items reads each item's
    latest running totals (the perpetual chain every future movement costs
    off), this sums the DELTAS up to a date. Over an item's whole history the
    two agree exactly — `_compute_stock_out` force-closes so that the deltas
    sum to the running value — and as at any earlier date only this one can
    answer at all, because the running totals are chained in INSERTION order.
    See migration 363 and domain/reporting/stock_position.py."""
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of")
    try:
        from services import stock_position_service
        if _USE_MOCK:
            return api_response(True, stock_position_service.position(
                None, current_user.get("firm_id"), client_id, as_of))

        from core.supabase_client import get_supabase
        return api_response(True, stock_position_service.position(
            get_supabase(), current_user.get("firm_id"), client_id, as_of))
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("stock_summary: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load the stock summary. Please try again.") from e


@router.get("/stock-ageing")
def stock_ageing(
    client_id: str = Query(..., description="CA client ID — stock is client-owned"),
    as_of: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to today in IST"),
    service_catalogue_id: Optional[str] = Query(None, description="One item, or the whole register"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """How long has the stock ON HAND been held (INV-04, migration 408).

    A DIFFERENT QUESTION FROM DAYS IDLE, which this router already answers.
    Days Idle is about the ITEM — when did it last move — and an item selling
    steadily has a recent answer while still carrying units bought three years
    ago behind the ones that keep turning over. Those units are the
    obsolescence AS-2 paragraphs 5 and 20 make the CA write down to net realisable
    value, and `/items/{id}/writedown` has offered the write-down since it was
    written with nothing to decide it on.

    Ageing assumes goods leave oldest-first for EVERY client, whatever cost
    formula their books use: AS-2 paragraph 16's choice governs what an issue
    is valued at, not which carton was carried out. The value in each band is
    the item's own carrying amount split in proportion to quantity — not the
    cost of the units in that band — because under the weighted average the
    layer costs would not sum to the carrying amount and the report would not
    foot to the Inventories line. Every answer says so.

    Computes and writes nothing: no provision, no percentage. AS-2 paragraph
    21 makes net realisable value an estimate of selling price less the costs
    to complete and sell, which is a fact about the market no ledger holds.
    """
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of")
    try:
        from services import stock_ageing_service
        if _USE_MOCK:
            return api_response(True, stock_ageing_service.ageing(
                None, current_user.get("firm_id"), client_id, as_of,
                service_catalogue_id))

        from core.supabase_client import get_supabase
        return api_response(True, stock_ageing_service.ageing(
            get_supabase(), current_user.get("firm_id"), client_id, as_of,
            service_catalogue_id))
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("stock_ageing: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load the stock ageing. Please try again.") from e


@router.get("/reorder")
def reorder_report(
    client_id: str = Query(..., description="CA client ID — stock is client-owned"),
    as_of: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to today in IST"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What is at or below its reorder level, grouped by item group (INV-03).

    `service_catalogue.category` has been a free-text grouping since migration
    180 and nothing has ever grouped by it, and there was no reorder level at
    all — so the one question a stock master answers between counts, what do I
    need to buy, was read item by item off the register.

    AN ABSENT LEVEL IS NOT ZERO and is reported as its own state: zero is a
    real answer meaning "tell me when it runs out", so reading NULL as zero
    would record a decision nobody made and park every item in the "above"
    bucket for ever. An unrecorded item GROUP is likewise its own row rather
    than folded into another.

    The on-hand figure is the LEDGER's (`stock_position_as_at`), never
    `service_catalogue.stock_qty_units`, which migration 188 documents as a
    cache: a purchasing prompt off a drifted cache says there is stock there is
    not. Nothing statutory turns on any of it — this computes a prompt, posts
    nothing and moves no stock.
    """
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of")
    try:
        from services import reorder_service
        if _USE_MOCK:
            return api_response(True, reorder_service.assess(
                None, current_user.get("firm_id"), client_id, as_of))

        from core.supabase_client import get_supabase
        return api_response(True, reorder_service.assess(
            get_supabase(), current_user.get("firm_id"), client_id, as_of))
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("reorder_report: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load the reorder report. Please try again.") from e


@router.get("/item-groups")
def item_groups(
    client_id: str = Query(..., description="CA client ID — stock is client-owned"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The item groups this client already uses, most-used first.

    Served so the picker offers what EXISTS rather than an empty text box: two
    spellings of one group are two groups in every report. A suggestion and
    never a constraint — typing a new one is how the first group is created.
    """
    assert_client_access(current_user, client_id)
    try:
        from services import reorder_service
        if _USE_MOCK:
            return api_response(True, {"groups": []})

        from core.supabase_client import get_supabase
        return api_response(True, {"groups": reorder_service.item_groups(
            get_supabase(), current_user.get("firm_id"), client_id)})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("item_groups: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load the item groups. Please try again.") from e


@router.get("/items/{service_catalogue_id}/ledger")
def get_item_stock_ledger(
    service_catalogue_id: str,
    client_id: str = Query(...),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Movement history for one stock item — mirrors the accounting Ledger
    view's shape (opening/running balance per row)."""
    assert_client_access(current_user, client_id)
    start_date = query_day(start_date, "start_date")
    end_date = query_day(end_date, "end_date")
    try:
        if _USE_MOCK:
            return api_response(True, {"item": None, "lines": []})

        firm_id = current_user.get("firm_id")
        from core.supabase_client import get_supabase
        from domain.inventory_service import get_stock_ledger
        from domain.reporting import stock_position
        from services import stock_position_service
        db = get_supabase()

        item_resp = (
            db.table("service_catalogue").select("id, name, unit, stock_qty_units, avg_cost_paise")
            .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute()
        )
        if not item_resp.data:
            raise HTTPException(status_code=404, detail="Stock item not found.")

        lines = get_stock_ledger(db, service_catalogue_id, start_date, end_date, firm_id=firm_id, client_id=client_id)

        # ── THE BALANCE COLUMN IS A PROPERTY OF THE ORDER IT IS SHOWN IN ─────
        # `lines` come back ordered by (movement_date, created_at) while each
        # row's STORED running totals were chained in insertion order — see
        # _last_ledger_row, which explains why the chain must stay that way.
        # The two orders disagree the moment a document is entered late, and
        # the screen rendered the stored columns beside the date order, so
        # neither row footed: +20 against a balance of 110 sitting above -10
        # against a balance of 90.
        #
        # So the balance shown is DERIVED here, from the deltas, in the order
        # displayed, running forward from the position as at the day before the
        # range. Added as new keys rather than overwriting running_qty_units /
        # running_value_paise: those are what the database holds and what every
        # future movement costs off, and relabelling them in the response would
        # tell the screen something untrue.
        opening_qty, opening_value = stock_position_service.opening_for_item(
            db, firm_id, client_id, service_catalogue_id, start_date)
        lines = stock_position.ledger_with_balances(lines, opening_qty, opening_value)
        closing_qty = lines[-1]["balance_qty_units"] if lines else str(opening_qty)
        closing_value = lines[-1]["balance_value_paise"] if lines else opening_value

        return api_response(True, {
            "item": item_resp.data[0],
            "lines": lines,
            "opening": {"qty_units": str(opening_qty),
                        "value_paise": opening_value,
                        "as_at": start_date or None},
            "closing": {"qty_units": closing_qty,
                        "value_paise": closing_value,
                        "as_at": end_date or None},
        })
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_item_stock_ledger: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load the stock ledger. Please try again.") from e


def _credit_to_give_back(db, service_catalogue_id: str, data, *, firm_id: str) -> dict:
    """The credit of the goods being written off, from the bills they came on; what cannot be is refused in words (POST-B-223)."""
    try:
        return write_off_credit_service.credit_to_give_back(
            db, firm_id=firm_id, client_id=data.client_id, service_catalogue_id=service_catalogue_id, quantity=Decimal(str(data.quantity)), named=units_by_bill(data.bills), is_interstate=data.itc_reversal_is_interstate)
    except write_off_credit_service.CreditRefused as e:
        raise HTTPException(status_code=422, detail=str(e)) from None


@router.post("/items/{service_catalogue_id}/write-off-credit")
def write_off_credit(service_catalogue_id: str, data: WriteOffCreditIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """What writing these units off would give back (CGST Act s.17(5)(h)), bill by bill, before anything is posted. Writes nothing."""
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    db, firm_id = get_supabase(), current_user.get("firm_id") or ""
    rows = (db.table("service_catalogue").select("id, kind, gst_rate_bps").eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", data.client_id).limit(1).execute()).data
    if not rows:
        raise HTTPException(status_code=404, detail="Stock item not found.")
    return api_response(True, write_off_credit_service.for_the_screen(_credit_to_give_back(db, service_catalogue_id, data, firm_id=firm_id)))


@router.post("/items/{service_catalogue_id}/adjust")
def adjust_stock(
    service_catalogue_id: str,
    data: StockAdjustmentIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Manual stock adjustment — physical count correction, damage, theft,
    destruction, or free samples given away. The CA explicitly confirms both
    the quantity/direction and whether it triggers an ITC reversal (CGST Act
    §17(5)(h)) before this posts; never inferred or auto-triggered."""
    assert_client_access(current_user, data.client_id)
    try:
        if data.direction == "increase" and data.reverse_itc:
            raise HTTPException(
                status_code=422,
                detail="ITC reversal only applies to a decrease (loss/write-off), not a surplus.",
            )
        if _USE_MOCK:
            return api_response(True, None)

        firm_id = current_user.get("firm_id")
        from core.supabase_client import get_supabase
        from domain.inventory_service import apply_stock_adjustment
        db = get_supabase()

        item_resp = (
            db.table("service_catalogue").select("id, kind, gst_rate_bps")
            .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", data.client_id)
            .limit(1).execute()
        )
        if not item_resp.data:
            raise HTTPException(status_code=404, detail="Stock item not found.")
        if item_resp.data[0].get("kind") != "good":
            raise HTTPException(status_code=422, detail="Only stock-tracked products can be adjusted.")

        period_validation_service.validate_posting_date(firm_id or "", data.adjustment_date)
        # A write-off that REVERSES INPUT TAX CREDIT (CGST Act s.17(5)(h)) registers the reversal that GSTR-3B Table 4(B)
        # declares for the month, so it is a document that feeds a return and the client's filed-return lock applies to
        # it (POST-A-089). A plain adjustment moves stock and the P&L and declares nothing, so it is NOT asked: refusing
        # every correction dated inside a filed month would stop routine stock-keeping, which is the argument migration
        # 361 records for leaving the posting kernel open. The question is the EFFECT (a decrease, marked, of goods that
        # carried credit), the one the count sheet asks too (`domain/inventory/adjustment_effect`), so the two doors
        # cannot disagree about one shortage.
        gives_back = _credit_to_give_back(db, service_catalogue_id, data, firm_id=firm_id or "") if data.reverse_itc else None
        if gives_back and adjustment_effect.reaches_a_return(direction=data.direction, reverse_itc=data.reverse_itc, credit_paise=gives_back["credit"].total_paise):
            period_lock_service.assert_open(db, firm_id or "", data.client_id, data.adjustment_date, only_in_gstr3b=True)

        reference_no = data.reference_no or f"ADJ-{data.adjustment_date}"
        movement = apply_stock_adjustment(
            db, firm_id=firm_id or "", client_id=data.client_id, service_catalogue_id=service_catalogue_id,
            movement_date=data.adjustment_date, quantity=data.quantity, direction=data.direction,
            reverse_itc=data.reverse_itc, reference_no=reference_no,
            itc_reversal_is_interstate=data.itc_reversal_is_interstate,
            credit=gives_back["credit"] if gives_back else None, said=gives_back["said"] if gives_back else None,
            # journal_entries.created_by FK references users(id), not auth_user_id.
            created_by=current_user.get("id"),
        )
        log_event(
            firm_id or "", "inventory_adjustment", service_catalogue_id, "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            new_data={
                "direction": data.direction, "quantity": data.quantity, "reason": data.reason,
                "reverse_itc": data.reverse_itc,
                "itc_reversal_is_interstate": data.itc_reversal_is_interstate,
                "credit_given_back": {**gives_back["credit"].heads, "how": gives_back["said"]} if gives_back else None,
                "notes": data.notes,
            },
        )
        return api_response(True, movement)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("adjust_stock: %s", e)
        raise HTTPException(status_code=500, detail="Unable to record the stock adjustment. Please try again.") from e


@router.get("/stock-effects/unrecorded")
def documents_with_unrecorded_stock(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The client's issued documents whose stock effect was not all recorded (POST-A-092): a goods line with no stock row, or a stock
    row with a value and no journal. The database function does the counting (migration 579). A read that could not be made is a
    failure, never an empty list: an empty list means every goods document has its stock."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {"total": 0, "documents": []})
    from core.supabase_client import get_supabase
    from services import stock_effect_retry_service as retry_service
    found = retry_service.unrecorded_documents(get_supabase(), firm_id=current_user.get("firm_id") or "", client_id=client_id)
    if found is None:
        raise HTTPException(status_code=500, detail="Could not check which documents have unrecorded stock just now. This is not the same as there being none.")
    return api_response(True, found)


@router.post("/stock-effects/retry")
def retry_stock_effect(
    data: StockEffectRetryIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Complete the stock effect of ONE issued document: the lines that did not move are moved and what has no journal is journalled
    (POST-A-092). The same four functions a first issue calls, run again so that a line already recorded is not recorded twice.
    A missing document and another client's document are the same 404."""
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        raise HTTPException(status_code=503, detail="Stock cannot be completed in the demo without a database.")
    firm_id = current_user.get("firm_id") or ""
    from core.supabase_client import get_supabase
    from services import stock_effect_retry_service as retry_service
    try:
        answer = retry_service.retry(
            get_supabase(), firm_id=firm_id, client_id=data.client_id, kind=data.kind, document_id=data.document_id,
            # journal_entries.created_by FK references users(id), not auth_user_id.
            created_by=current_user.get("id"),
        )
    except retry_service.NotFound:
        raise HTTPException(status_code=404, detail="Document not found.") from None
    except retry_service.Refused as refusal:
        raise HTTPException(status_code=409, detail=str(refusal)) from None
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("retry_stock_effect: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete the stock for this document just now. Check the list and try again.") from e
    log_event(
        firm_id, "stock_effect", data.document_id, "retry",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        new_data={"kind": data.kind, "recorded": answer.get("recorded")},
    )
    return api_response(True, answer)


@router.get("/stock-effects/settled")
def documents_marked_settled(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The client's documents the CA marked as settled by hand (POST-A-092, migration 620), newest first, each with the reason they typed. A read that could
    not be made is a failure, never an empty list: an empty list means no document is marked."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {"settlements": []})
    from core.supabase_client import get_supabase
    from services import stock_effect_retry_service as retry_service
    try:
        rows = retry_service.settlements(get_supabase(), firm_id=current_user.get("firm_id") or "", client_id=client_id)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("documents_marked_settled: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="Could not read the documents marked as settled just now. This is not the same as there being none.") from e
    return api_response(True, {"settlements": rows})


@router.post("/stock-effects/settle")
def settle_stock_effect(
    data: StockEffectSettleIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Mark ONE listed document's stock effect as settled by hand, with the reason the CA gives (POST-A-092, migration 620): the list stops offering it and
    "Complete the stock" refuses it in words. It moves no stock and posts no journal, and it does not check the claim: it records it, with who and when.
    A missing document and another client's are the same 404; a document that is not on the list is refused in words."""
    from domain.inventory import stock_settlement
    assert_client_access(current_user, data.client_id)
    problem = stock_settlement.reason_problem(data.reason)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if _USE_MOCK:
        raise HTTPException(status_code=503, detail="A document cannot be marked in the demo without a database.")
    firm_id = current_user.get("firm_id") or ""
    from core.supabase_client import get_supabase
    from services import stock_effect_retry_service as retry_service
    try:
        mark = retry_service.settle(
            get_supabase(), firm_id=firm_id, client_id=data.client_id, kind=data.kind, document_id=data.document_id, reason=data.reason,
            # users.id is the internal id, as for every `*_by` column; the name is kept as it was when the mark was made.
            settled_by=current_user.get("id"), settled_by_name=current_user.get("full_name") or current_user.get("email"),
        )
    except retry_service.NotFound:
        raise HTTPException(status_code=404, detail="Document not found.") from None
    except retry_service.Refused as refusal:
        raise HTTPException(status_code=409, detail=str(refusal)) from None
    except ValueError as bad:
        raise HTTPException(status_code=422, detail=str(bad)) from None
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("settle_stock_effect: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="Unable to mark this document just now. Nothing was changed.") from e
    log_event(
        firm_id, "stock_effect", data.document_id, "settle",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        new_data={"kind": data.kind, "reason": mark["reason"]},
    )
    return api_response(True, mark)


@router.delete("/stock-effects/settled/{settlement_id}")
def take_back_a_stock_settlement(
    settlement_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Take a mark back (POST-A-092): the document is listed again if its stock is still not all recorded. The mark's own client is the one whose access is
    proved; a missing mark, another firm's and an id that is not one are the same 404."""
    if _USE_MOCK:
        raise HTTPException(status_code=503, detail="A mark cannot be taken back in the demo without a database.")
    firm_id = current_user.get("firm_id") or ""
    from core.supabase_client import get_supabase
    from services import stock_effect_retry_service as retry_service
    db = get_supabase()
    try:
        mark = retry_service.get_settlement(db, firm_id=firm_id, settlement_id=settlement_id)
    except retry_service.NotFound:
        raise HTTPException(status_code=404, detail="Mark not found.") from None
    assert_client_access(current_user, mark["client_id"], detail="Mark not found.")
    try:
        retry_service.remove(db, firm_id=firm_id, client_id=mark["client_id"], settlement_id=settlement_id)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("take_back_a_stock_settlement: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="Unable to take the mark off just now. Nothing was changed.") from e
    log_event(
        firm_id, "stock_effect", str(mark.get("document_id") or settlement_id), "unsettle",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        new_data={"kind": mark.get("document_kind")},
    )
    from domain.inventory import stock_settlement
    return api_response(True, {"removed": True, "message": stock_settlement.TAKEN_BACK})


@router.post("/items/{service_catalogue_id}/writedown")
def writedown_stock_to_nrv(
    service_catalogue_id: str,
    data: NrvWritedownIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Write inventory down to net realisable value when NRV has fallen
    below the current moving-average cost (AS-2 / Ind AS 2 / ICDS-II:
    inventory must be carried at the LOWER of cost or NRV). No quantity
    change — value only. A no-op (200, data=null) if NRV x the quantity on
    hand is not below the carrying value on the stock ledger, or the item has
    no stock yet. `POST .../writedown-preview` answers the same question
    without posting."""
    assert_client_access(current_user, data.client_id)
    try:
        if _USE_MOCK:
            return api_response(True, None)

        firm_id = current_user.get("firm_id")
        from core.supabase_client import get_supabase
        from domain.inventory_service import apply_nrv_writedown
        db = get_supabase()

        item_resp = (
            db.table("service_catalogue").select("id, kind")
            .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", data.client_id)
            .limit(1).execute()
        )
        if not item_resp.data:
            raise HTTPException(status_code=404, detail="Stock item not found.")
        if item_resp.data[0].get("kind") != "good":
            raise HTTPException(status_code=422, detail="Only stock-tracked products can be written down.")

        period_validation_service.validate_posting_date(firm_id or "", data.writedown_date)
        # THE CLIENT'S OWN CLOSURES TOO (its finalised year-end), asked BEFORE the stock row is written: the posting kernel refuses the
        # journal in a closed year, and `apply_nrv_writedown` writes the stock row first, so a write-down that reached it would stand in
        # the stock ledger with no journal behind it and move the closed year's closing stock on its own. The same call the stock-effect
        # retry makes; a filed return is not asked, for the reason the dated-posting list gives (no GST line, no credit reversed).
        period_lock_service.assert_not_closed(db, firm_id or "", data.client_id, data.writedown_date)

        reference_no = data.reference_no or f"NRV-{data.writedown_date}"
        movement = apply_nrv_writedown(
            db, firm_id=firm_id or "", client_id=data.client_id, service_catalogue_id=service_catalogue_id,
            movement_date=data.writedown_date, nrv_per_unit_paise=data.nrv_per_unit_paise,
            # journal_entries.created_by FK references users(id), not auth_user_id.
            reference_no=reference_no, created_by=current_user.get("id"),
        )
        log_event(
            firm_id or "", "inventory_nrv_writedown", service_catalogue_id, "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            new_data={"nrv_per_unit_paise": data.nrv_per_unit_paise, "notes": data.notes, "applied": bool(movement)},
        )
        return api_response(True, movement)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("writedown_stock_to_nrv: %s", e)
        raise HTTPException(status_code=500, detail="Unable to record the write-down. Please try again.") from e


@router.post("/items/{service_catalogue_id}/writedown-preview")
def preview_writedown_stock_to_nrv(
    service_catalogue_id: str,
    data: NrvWritedownPreviewIn,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What the write-down above would do for this NRV right now, asked without doing it (POST-A-134).

    The write-down modal showed a figure it worked out itself in the browser, from the rounded average cost, which is
    not the number that posts. The answer here is `domain.inventory_service.preview_nrv_writedown`, which runs the very
    function the posting runs, on the same ledger row: the carrying value, the value after, and the amount written
    down (0 when NRV x quantity is not below the carrying value). Reads only: no movement, no journal, no audit entry.
    """
    assert_client_access(current_user, data.client_id)
    try:
        if _USE_MOCK:
            return api_response(True, None)

        firm_id = current_user.get("firm_id")
        from core.supabase_client import get_supabase
        from domain.inventory_service import preview_nrv_writedown
        db = get_supabase()

        item_resp = (
            db.table("service_catalogue").select("id, kind")
            .eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", data.client_id)
            .limit(1).execute()
        )
        if not item_resp.data:
            raise HTTPException(status_code=404, detail="Stock item not found.")
        if item_resp.data[0].get("kind") != "good":
            raise HTTPException(status_code=422, detail="Only stock-tracked products can be written down.")

        return api_response(True, preview_nrv_writedown(db, service_catalogue_id, data.nrv_per_unit_paise))
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("preview_writedown_stock_to_nrv: %s", e)
        raise HTTPException(status_code=500, detail="Unable to work out the write-down. Please try again.") from e


# ── The cross-item NRV review (POST-A-111, the rest of INV-10) ───────────────
# A year-end valuation reviews the whole register, and the write-down above
# takes ONE item per call. These two routes are the sheet and the batch: the
# CA types an NRV for the items they judge to have fallen below cost, sees what
# each would write down, and posts the lot under one reference.
#
# NOTHING HERE POSTS DIRECTLY, AND NOTHING HERE ESTIMATES AN NRV.
# `services/nrv_review_service.post` calls `apply_nrv_writedown` once per line,
# the function `writedown_stock_to_nrv` above calls; the rule is
# `domain/inventory/nrv_review.py`. CA REVIEW REQUIRED — every NRV is the CA's.

@router.post("/nrv-review/preview")
def preview_nrv_review(
    data: NrvReviewSheetIn,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The review sheet: every stock-tracked product that holds stock now, with its quantity and carrying value, and for each NRV the
    CA has typed, what it would write down. The arithmetic is the posting's own (`_compute_nrv_writedown`) on the same ledger row.
    Reads only: no movement, no journal, no audit entry. POST because the typed NRVs are a body, as for the single preview."""
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        from domain.inventory import nrv_review
        return api_response(True, nrv_review.build_sheet([], {}, {}))
    from core.supabase_client import get_supabase
    from services import nrv_review_service
    try:
        return api_response(True, nrv_review_service.review_sheet(
            get_supabase(), firm_id=current_user.get("firm_id") or "", client_id=data.client_id,
            lines=[line.model_dump() for line in data.lines]))
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("preview_nrv_review: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load the NRV review just now. Please try again.") from e


@router.post("/nrv-review/post")
def post_nrv_review(
    data: NrvReviewPostIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Write each reviewed item down to the NRV the CA entered, under one reference, one line at a time through the single-item
    door's function. A line whose NRV is not below the carrying value is left alone and said to be; a line that could not be
    recorded is named; posting the same sheet again writes down only what is still above the value entered.

    # CA REVIEW REQUIRED — the CA confirms the sheet before this runs.
    """
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        raise HTTPException(status_code=503, detail="Write-downs cannot be posted in the demo without a database.")
    firm_id = current_user.get("firm_id") or ""
    from core.supabase_client import get_supabase
    from services import nrv_review_service
    db = get_supabase()
    period_validation_service.validate_posting_date(firm_id, data.writedown_date)
    # The client's finalised year as well, before any line is written: the single door's question, for the single door's reason.
    period_lock_service.assert_not_closed(db, firm_id, data.client_id, data.writedown_date)
    reference_no = (data.reference_no or "").strip() or f"NRV-{data.writedown_date}"
    try:
        result = nrv_review_service.post_review(
            db, firm_id=firm_id, client_id=data.client_id, writedown_date=data.writedown_date,
            reference_no=reference_no, lines=[line.model_dump() for line in data.lines],
            # journal_entries.created_by FK references users(id), not auth_user_id.
            created_by=current_user.get("id"),
        )
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("post_nrv_review: %s", e)
        raise HTTPException(status_code=500, detail="Unable to post the write-downs just now. The register shows what was recorded; posting "
                                         "the same sheet again writes down only what is still above the value entered.") from e
    # One audit entry per line, the single door's own event, so an item's trail reads the same whichever door wrote it, and the
    # CA's judgement is kept for a line that wrote nothing down too.
    for kind, rows in (("posted", result["posted"]), ("not_needed", result["not_needed"]), ("failed", result["failed"])):
        for row in rows:
            log_event(
                firm_id, "inventory_nrv_writedown", row["service_catalogue_id"], "create",
                actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                new_data={"nrv_per_unit_paise": row["nrv_per_unit_paise"], "notes": data.notes, "applied": kind == "posted",
                          "outcome": kind, "reference_no": reference_no, "review": True},
            )
    return api_response(True, result)


# ── The physical count (INV-08) ──────────────────────────────────────────────
# Stock-taking at 31 March produces a sheet with a hundred variances, and
# `POST /items/{id}/adjust` above takes ONE item per call. These four routes
# are the round trip the finding names: open a sheet, key the counted
# quantities back, see the variance list, post one batch under one reference.
#
# NOTHING HERE POSTS DIRECTLY. `services/stock_count_service.post_session`
# calls `domain/inventory_service.apply_stock_adjustment` once per varying
# line — the same function the single-item path above calls. One write path.
# CA REVIEW REQUIRED — the variance list is confirmed before it posts.

def _count_plan_response(session: dict, plan, credits: Optional[dict] = None) -> dict:
    given = credits or {}
    return {
        "session": {
            "id": session["id"],
            "client_id": session["client_id"],
            "count_date": str(session["count_date"])[:10],
            "reference_no": session["reference_no"],
            "status": session["status"],
            "notes": session.get("notes"),
            "posted_at": session.get("posted_at"),
        },
        "lines": [{
            "service_catalogue_id": p.line.service_catalogue_id,
            "item_name": p.line.item_name,
            "unit": p.line.unit,
            # The figure the sheet was printed against, and the one the
            # variance is measured against now. Both, because they can differ
            # and the CA needs to see that they did.
            "system_qty_units": str(p.line.system_qty_units),
            "current_qty_units": str(p.line.current_qty_units),
            "counted_qty_units": (None if p.line.counted_qty_units is None
                                  else str(p.line.counted_qty_units)),
            "variance_qty_units": (None if p.line.variance_qty_units is None
                                   else str(p.line.variance_qty_units)),
            "direction": p.direction,
            "reason": p.reason,
            "reverse_itc": p.line.reverse_itc,
            "itc_reversal_is_interstate": p.line.itc_reversal_is_interstate,
            # What posting this line gives back, and how it was reached (POST-B-223). None on a line that gives nothing back.
            "credit_to_give_back": ({"total_paise": given[p.line.service_catalogue_id]["credit"].total_paise, "said": given[p.line.service_catalogue_id]["said"]}
                                    if p.line.service_catalogue_id in given else None),
            "will_post": p.will_post,
            "gaps": p.gaps,
            "caveats": p.caveats,
            "notes": p.line.notes,
        } for p in plan.lines],
        "counted_count": plan.counted_count,
        "variance_count": plan.variance_count,
        "postable_count": len(plan.postable),
        "blocked_count": plan.blocked_count,
        "gaps": plan.gaps,
    }


@router.post("/count-sessions")
def open_count_session(
    data: StockCountOpenIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Open a count sheet with one line per stock item and the books' figure
    as at the COUNT DATE — not as at today, which would give the CA a variance
    against a position the count was never taken against."""
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        return api_response(True, {"id": "mock-session", **data.model_dump()})
    from core.supabase_client import get_supabase
    from services import stock_count_service
    return api_response(True, stock_count_service.open_session(
        get_supabase(), firm_id=current_user.get("firm_id"), client_id=data.client_id,
        count_date=data.count_date, reference_no=data.reference_no,
        notes=data.notes, created_by=current_user.get("id")))


@router.get("/count-sessions")
def list_count_sessions(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, [])
    from core.supabase_client import get_supabase
    # Spelled out rather than passed as the service's SESSION_COLUMNS: the
    # column guard reads every `.select()` against the real schema and can
    # only do so on a literal. A test holds the two identical.
    rows = (get_supabase().table("stock_count_sessions").select(
                "id, firm_id, client_id, count_date, reference_no, status, notes, "
                "created_at, created_by, posted_at, posted_by")
            .eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id)
            .order("count_date", desc=True).execute().data) or []
    return api_response(True, rows)


@router.get("/count-sessions/{session_id}")
def get_count_session(
    session_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The sheet and what it will post. The variance is recomputed here, never
    stored — see domain/inventory/count_session.py."""
    if _USE_MOCK:
        return api_response(True, {"session": None, "lines": []})
    from core.supabase_client import get_supabase
    from services import stock_count_service
    db = get_supabase()
    session, plan = stock_count_service.read_plan(
        db, firm_id=current_user.get("firm_id"), session_id=session_id)
    assert_client_access(current_user, session["client_id"])
    return api_response(True, _count_plan_response(session, plan, stock_count_service.credits_of(db, firm_id=current_user.get("firm_id") or "", session=session, plan=plan)))


@router.patch("/count-sessions/{session_id}")
@audited("stock_count_session", "update")
def save_count_session(
    session_id: str,
    data: StockCountSaveIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """The counted quantities and the s.17(5)(h) decisions, in one call.

    Bulk by design: the whole point of the session is that a hundred-line
    sheet is one round trip rather than a hundred.
    """
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        return api_response(True, {"saved": len(data.entries)})
    from core.supabase_client import get_supabase
    from services import stock_count_service
    db = get_supabase()
    session, _ = stock_count_service.read_plan(
        db, firm_id=current_user.get("firm_id"), session_id=session_id)
    if session["client_id"] != data.client_id:
        raise HTTPException(status_code=404, detail="Count sheet not found.")
    saved = stock_count_service.save_counts(
        db, firm_id=current_user.get("firm_id"), session_id=session_id,
        entries=[e.model_dump(exclude_unset=True) for e in data.entries])
    session, plan = stock_count_service.read_plan(
        db, firm_id=current_user.get("firm_id"), session_id=session_id)
    credits = stock_count_service.credits_of(db, firm_id=current_user.get("firm_id") or "", session=session, plan=plan)
    return api_response(True, {"saved": saved, **_count_plan_response(session, plan, credits)})


@router.post("/count-sessions/{session_id}/post")
def post_count_session(
    session_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Post every varying line, under the session's own reference.

    # CA REVIEW REQUIRED — the CA confirms the variance list before this runs.
    """
    if _USE_MOCK:
        return api_response(True, {"session_id": session_id, "posted_count": 0,
                                   "posted": [], "failed": [], "failed_count": 0})
    from core.supabase_client import get_supabase
    from services import stock_count_service
    db = get_supabase()
    session, _ = stock_count_service.read_plan(
        db, firm_id=current_user.get("firm_id"), session_id=session_id)
    assert_client_access(current_user, session["client_id"])
    result = stock_count_service.post_session(
        db, firm_id=current_user.get("firm_id"), session_id=session_id,
        actor_id=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "stock_count_session", session_id, "post",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"reference_no": result["reference_no"],
                        "posted_count": result["posted_count"],
                        "failed_count": result["failed_count"]})
    return api_response(True, result)



# ── Which cost formula the books are kept on (AS-2 paragraph 16, INV-02) ─────
# The engine is `domain/inventory/costing.py` and the reads are
# `services/inventory_costing_policy_service.py`. Nothing is decided here.


@router.get("/costing-policy")
def get_costing_policy(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The client's cost formula, the alternatives, and what a change means.

    Also answers for a client with NOTHING recorded, which is the common case
    and is not the same as having no answer: every book in this product has
    been kept on the weighted average because it was the only formula there
    was, so the response says which formula is in force AND that nobody has
    chosen it.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    from services import inventory_costing_policy_service as svc
    db = get_supabase()
    firm_id = current_user.get("firm_id") or ""
    data = svc.read_policy(db, firm_id=firm_id, client_id=client_id)
    data["methods_used"] = svc.ledger_methods_used(
        db, firm_id=firm_id, client_id=client_id)
    return api_response(True, data)


@router.put("/costing-policy")
def put_costing_policy(
    data: CostingPolicyIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record the client's cost formula.

    A CHANGE IS A CHANGE IN ACCOUNTING POLICY (AS-5 paragraph 29) and it is
    PROSPECTIVE: nothing already priced is re-costed, so the server refuses a
    date stock has already moved on or after rather than quietly restating a
    closing stock figure that is in a filed return. The refusal is a 422
    carrying the sentence, because the CA has something to do about it — pick
    the start of the next period — and an opaque failure would send them to
    the database.
    """
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    from services import inventory_costing_policy_service as svc
    db = get_supabase()
    firm_id = current_user.get("firm_id") or ""
    result = svc.set_policy(
        db, firm_id=firm_id, client_id=data.client_id,
        method=data.method, effective_from=data.effective_from,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(
        firm_id, "client", data.client_id, "update",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data={"inventory_costing_method": result.get("method"),
                  "effective_from": data.effective_from},
    )
    return api_response(True, result)


# ═══════════════════════════════════════════════════════════════════════════
# WHERE THE STOCK IS, AND WHICH LOT IT CAME FROM (INV-03a, migration 398)
# ═══════════════════════════════════════════════════════════════════════════
# `domain/inventory/location.py` decides whether a transfer is a supply,
# `domain/inventory/batches.py` decides what is expiring, and
# `services/inventory_location_service.py` fetches. Nothing below decides
# either — in particular nothing here knows Schedule I paragraph 2, and nothing
# here buckets an expiry date.

from datetime import date as _date  # noqa: E402 — module already imported above

from pydantic import BaseModel as _BaseModel, Field, field_validator, model_validator  # noqa: E402
from core.ist_clock import ist_today  # noqa: E402
from core import db_provider
from core.query_day import query_day
from models.iso_date import OptionalIsoDate, a_real_date  # noqa: E402


class GodownIn(_BaseModel):
    """A place a client keeps stock.

    `state_code` and `gstin` are OPTIONAL and not derived from each other: a
    client with one registration needs neither, and a client with several needs
    both — CGST s.25(1) requires a registration in every State a taxable supply
    is made from, and which of them a warehouse operates under is a fact about
    the business rather than about its postcode.
    """
    client_id: str
    name: str
    code: Optional[str] = None
    address: Optional[str] = None
    state_code: Optional[str] = None
    gstin: Optional[str] = None
    is_default: bool = False
    notes: Optional[str] = None

    @field_validator("name")
    @classmethod
    def has_a_name(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("Name the godown — it is what a CA reads on the "
                             "stock statement.")
        return v.strip()

    @field_validator("state_code")
    @classmethod
    def two_digits(cls, v):
        if v in (None, ""):
            return None
        value = str(v).strip()
        if len(value) != 2 or not value.isdigit():
            raise ValueError("A state code is the two digits a GSTIN starts "
                             "with, e.g. 27 for Maharashtra.")
        return value

    @field_validator("gstin")
    @classmethod
    def a_real_gstin(cls, v):
        if v in (None, ""):
            return None
        # THE CHECK DIGIT, not a shape regex. A valid-shaped wrong GSTIN on a
        # godown decides whether a stock transfer is a supply between distinct
        # persons — see domain/gst/gstin.py and the GST-29 bullet in CLAUDE.md.
        from domain.gst.gstin import problem_with
        value = str(v).strip().upper()
        problem = problem_with(value)
        if problem:
            raise ValueError(problem)
        return value


class BatchIn(_BaseModel):
    """One lot of one item.

    `expiry_date` is OPTIONAL with no default: plenty of stock does not expire,
    and a batch with none recorded is NAMED as having none rather than assumed
    sound.
    """
    client_id: str
    service_catalogue_id: str
    batch_no: str
    manufactured_on: Optional[str] = None
    expiry_date: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("batch_no")
    @classmethod
    def has_a_number(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("A batch needs the lot number on the carton.")
        return v.strip()

    @field_validator("manufactured_on", "expiry_date")
    @classmethod
    def dates_are_dates(cls, v, info):
        # A blank date is no date (it was stored as "", which a DATE column cannot take); anything else is a real day, kept as the canonical YYYY-MM-DD so the order below
        # compares like with like (the old reading kept the first ten characters as typed: "20260101" sorted after "2026-12-31", and "2026-12-311" was silently cut).
        return a_real_date(v, info.field_name) if v is not None and str(v).strip() else None

    @field_validator("manufactured_on")
    @classmethod
    def made_on_a_day_that_has_come(cls, v):
        """A lot is made before it is recorded: a manufacture date after today (in India) is a lot that does not exist yet (PRE-A-015, fifteenth slice). The expiry is a plan and may be any day."""
        if v and _date.fromisoformat(v) > ist_today():
            raise ValueError("The manufacture date cannot be after today's date in India.")
        return v

    @model_validator(mode="after")
    def a_lot_does_not_lapse_before_it_is_made(self):
        if self.manufactured_on and self.expiry_date and _date.fromisoformat(self.expiry_date) < _date.fromisoformat(self.manufactured_on):
            raise ValueError("The expiry date cannot be before the manufacture date.")
        return self


class TransferIn(_BaseModel):
    client_id: str
    service_catalogue_id: str
    from_godown_id: str
    to_godown_id: str
    quantity: str
    movement_date: str
    batch_id: Optional[str] = None
    reference_no: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("movement_date")
    @classmethod
    def moved_on_a_date(cls, v: str) -> str:
        # A real day, kept as the canonical YYYY-MM-DD (the old reading kept the first ten characters as typed, so "2026-12-311" was silently cut to a different day).
        return a_real_date(v, "The date the stock moved")

    @field_validator("quantity")
    @classmethod
    def quantity_is_a_quantity(cls, v: str) -> str:
        # The quantity went to `Decimal(str(quantity))` as typed: "1,500" or "5 kg" raised inside the service and answered 500, and a fourth decimal was rounded by the
        # NUMERIC(10,3) column so the value no longer matched what was typed (domain/quantity.py, INV-09). Sign and zero are the service's own sentence.
        from domain.quantity import quantity_violation
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v


class TransferInvoiceIn(_BaseModel):
    """The draft tax invoice for stock moved between two registrations. Rule 28's way of reaching the value is stated, never defaulted."""
    client_id: str
    basis: str
    #: What the way chosen asks for, a unit, in paise. Rule 28's 110% of cost asks for nothing: the cost is the transfer's own.
    stated_paise: Optional[int] = Field(default=None, gt=0)
    #: That the condition the way depends on is met, ticked by the CA.
    confirmed: bool = False
    gst_rate_bps: Optional[int] = Field(default=None, ge=0, le=10_000)
    income_account_id: Optional[str] = None
    invoice_date: OptionalIsoDate = None


def _loc():
    from services import inventory_location_service as svc
    return svc


_loc_db = db_provider.request_db


@router.get("/godowns")
def list_godowns(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Every place this client keeps stock, and which one a movement defaults to."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        from domain.inventory import location as _loc_domain
        return api_response(True, {"godowns": [], "default_godown_id": None,
                                   "unallocated_means": _loc_domain.UNALLOCATED_MEANS})
    return api_response(True, _loc().list_godowns(
        _loc_db(), firm_id=current_user.get("firm_id") or "", client_id=client_id))


@router.post("/godowns")
def create_godown(
    data: GodownIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        return api_response(True, {"id": "mock-godown", **data.model_dump()})
    firm_id = current_user.get("firm_id") or ""
    row = _loc().create_godown(
        _loc_db(), firm_id=firm_id, client_id=data.client_id, name=data.name,
        code=data.code, address=data.address, state_code=data.state_code,
        gstin=data.gstin, is_default=data.is_default, notes=data.notes,
        actor_id=current_user.get("id"))
    log_event(firm_id, "godown", str(row.get("id") or ""), "create",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=row)
    return api_response(True, row)


@router.delete("/godowns/{godown_id}")
def close_godown(
    godown_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Close a godown. Refused while it still holds stock."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {"ok": True, "closed": True})
    firm_id = current_user.get("firm_id") or ""
    result = _loc().close_godown(_loc_db(), firm_id=firm_id,
                                 client_id=client_id, godown_id=godown_id)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(firm_id, "godown", godown_id, "delete",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"))
    return api_response(True, result)


@router.post("/godowns/{godown_id}/reopen")
def reopen_godown(
    godown_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Reopen a closed godown. Does not restore it as the default."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {"ok": True, "reopened": True})
    firm_id = current_user.get("firm_id") or ""
    result = _loc().reopen_godown(_loc_db(), firm_id=firm_id,
                                  client_id=client_id, godown_id=godown_id)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(firm_id, "godown", godown_id, "reopen",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"))
    return api_response(True, result)


@router.get("/batches")
def list_batches(
    client_id: str = Query(...),
    service_catalogue_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, [])
    return api_response(True, _loc().list_batches(
        _loc_db(), firm_id=current_user.get("firm_id") or "",
        client_id=client_id, service_catalogue_id=service_catalogue_id))


@router.post("/batches")
def create_batch(
    data: BatchIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        return api_response(True, {"id": "mock-batch", **data.model_dump()})
    firm_id = current_user.get("firm_id") or ""
    row = _loc().create_batch(
        _loc_db(), firm_id=firm_id, client_id=data.client_id,
        service_catalogue_id=data.service_catalogue_id,
        batch_no=data.batch_no, manufactured_on=data.manufactured_on,
        expiry_date=data.expiry_date, notes=data.notes,
        actor_id=current_user.get("id"))
    log_event(firm_id, "inventory_batch", str(row.get("id") or ""), "create",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=row)
    return api_response(True, row)


@router.get("/position-detail")
def position_detail(
    client_id: str = Query(...),
    as_of: str = Query(..., description='"YYYY-MM-DD"'),
    service_catalogue_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Closing stock per item PER GODOWN PER BATCH, as at a date.

    The same deltas `stock_position_as_at` sums, grouped one grain finer, so
    the totals agree by construction.
    """
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of", required=True)
    try:
        when = _date.fromisoformat(str(as_of)[:10])
    except Exception as _cause:
        raise HTTPException(status_code=422, detail="The date must be YYYY-MM-DD.") from _cause
    if _USE_MOCK:
        return api_response(True, {"as_of": when.isoformat(), "rows": [],
                                   "total_value_paise": 0})
    return api_response(True, _loc().position_detail(
        _loc_db(), firm_id=current_user.get("firm_id") or "",
        client_id=client_id, as_of=when,
        service_catalogue_id=service_catalogue_id))


@router.get("/expiry")
def expiry_report(
    client_id: str = Query(...),
    as_of: str = Query(..., description='"YYYY-MM-DD"'),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What has expired and what is about to, by lot."""
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of", required=True)
    try:
        when = _date.fromisoformat(str(as_of)[:10])
    except Exception as _cause:
        raise HTTPException(status_code=422, detail="The date must be YYYY-MM-DD.") from _cause
    if _USE_MOCK:
        from domain.inventory import batches as _b
        return api_response(True, _b.expiry_report([], as_of=when).as_dict())
    return api_response(True, _loc().expiry_report(
        _loc_db(), firm_id=current_user.get("firm_id") or "",
        client_id=client_id, as_of=when))


@router.get("/transfer-preview")
def transfer_preview(
    client_id: str = Query(...),
    from_godown_id: str = Query(...),
    to_godown_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Whether moving stock between these two godowns is a supply.

    ASKED BEFORE THE MOVE and on its own, because between two registrations it
    needs a tax invoice — a decision about a document, not about stock.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        from domain.inventory import location as _loc_domain
        return api_response(True, {"is_supply": None,
                                   "reason": _loc_domain.REGISTRATION_NOT_RECORDED,
                                   "same_registration": None, "gaps": []})
    result = _loc().transfer_preview(
        _loc_db(), firm_id=current_user.get("firm_id") or "",
        client_id=client_id, from_godown_id=from_godown_id,
        to_godown_id=to_godown_id)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    return api_response(True, result)


@router.post("/transfer")
def transfer_stock(
    data: TransferIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Move stock from one godown to another. Posts no journal.

    Within one entity the stock is worth what it was worth before it was
    carried across the yard, and the two ledger rows carry equal and opposite
    value — so every total that already ties still ties. A cross-registration
    move IS a supply and the answer says so; the tax invoice is the CA's.
    """
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        return api_response(True, {"ok": True, "quantity": data.quantity,
                                   "value_paise": 0, "decision": {}})
    firm_id = current_user.get("firm_id") or ""
    result = _loc().transfer(
        _loc_db(), firm_id=firm_id, client_id=data.client_id,
        service_catalogue_id=data.service_catalogue_id,
        from_godown_id=data.from_godown_id, to_godown_id=data.to_godown_id,
        quantity=data.quantity, movement_date=data.movement_date,
        batch_id=data.batch_id, reference_no=data.reference_no,
        notes=data.notes, actor_id=current_user.get("id"))
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(firm_id, "inventory_transfer", data.service_catalogue_id, "create",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=result)
    return api_response(True, result)


@router.get("/transfer-supplies")
def transfer_supplies(client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """Stock moved between two registrations of this client, the transfers still owing a tax invoice first."""
    assert_client_access(current_user, client_id)
    from services import stock_transfer_supply_service as supplies
    if _USE_MOCK:
        return api_response(True, supplies.nothing_listed())
    return api_response(True, supplies.listing(_loc_db(), current_user.get("firm_id") or "", client_id))


@router.post("/transfer-supplies/{supply_id}/invoice")
def prepare_transfer_invoice(supply_id: str, data: TransferInvoiceIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Prepare the DRAFT tax invoice for one transfer. Nothing is posted or issued: the CA numbers it and issues it."""
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        raise HTTPException(status_code=404, detail="That transfer was not found for this client.")
    from services import stock_transfer_supply_service as supplies
    made = supplies.prepare_invoice(
        _loc_db(), actor=current_user, client_id=data.client_id, supply_id=supply_id, basis=data.basis, stated_paise=data.stated_paise,
        confirmed=data.confirmed, gst_rate_bps=data.gst_rate_bps, income_account_id=data.income_account_id, invoice_date=data.invoice_date)
    log_event(current_user.get("firm_id") or "", "stock_transfer_supply", supply_id, "prepare_invoice",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"basis": data.basis, "stated_paise": data.stated_paise, "confirmed": data.confirmed, **made})
    return api_response(True, made)
