"""The purchase cycle before the bill (PUR-25).

Purchase order, goods receipt, and the three-way match. Thin surface over
`services/purchase_cycle_service.py`, which is in turn a fetch layer over
`domain/purchases/order_cycle.py` (the commercial chain) and
`domain/purchases/three_way_match.py` (the comparison and the two statutes it
settles: CGST s.16(2)(b) and MSMED s.15 with s.2(b)).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here moves stock or blocks a
# bill. The supplier's invoice is still received through the existing purchase
# path, which is what creates the expense, the input credit and the payable. One
# route posts: a CA recording what is owed on a day for goods received and not
# billed (`services/goods_accrual_service.py`), which the next day takes back.
"""
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from services.audit_service import log_event
from models.purchase_cycle import (
    BilledOnIn, GoodsNotBilledIn, GoodsReceiptIn, GoodsReceiptUpdateIn, PurchaseOrderIn,
    PurchaseOrderUpdateIn,
)
from models.sales_cycle import SendTradeDocumentIn
from domain.purchases import order_cycle as oc
from domain.purchases import three_way_match as twm
from domain.purchases.goods_accrual import Answer
from domain.sales.trade_document import PURCHASE_ORDER
from models.iso_date import IsoDate
from services import goods_accrual_service as accrual
from services import purchase_cycle_service as svc
from services import trade_document_service as paper
from services.purchase_order_billing import bill_from_an_order
from core import db_provider

router = APIRouter(prefix="/api/purchase-cycle", tags=["purchase_cycle"])


def _mock() -> bool:
    return not os.environ.get("SUPABASE_URL")


# Every route here is already rbac()-gated. get_supabase() is the
# RLS-enforced `authenticated` client under USE_USER_JWT, which has no
# INSERT/UPDATE/DELETE grant on purchase_orders/goods_receipt_notes (or
# their line tables), so the whole purchase cycle 500'd on both read and
# write. Same fix as routers/fixed_assets.py (PR #626).
_db = db_provider.service_db


@router.get("/vocabulary")
def vocabulary(current_user: dict = Depends(rbac("accounting", "read"))):
    """Every label and every statutory sentence the screen renders.

    Served rather than spelled in TypeScript: a second copy of a statutory
    sentence drifts, and here the drift would be a CA told the wrong thing
    about when a credit is available or when a payment falls due.
    """
    return api_response(True, {
        "order_statuses": list(oc.ORDER_STATUSES),
        "order_open_statuses": list(oc.ORDER_OPEN_STATUSES),
        "receipt_statuses": list(oc.GRN_STATUSES),
        "posts_nothing": oc.POSTS_NOTHING,
        "section_16_2_b": twm.SECTION_16_2_B,
        "bill_to_ship_to": twm.BILL_TO_SHIP_TO_NOT_MODELLED,
        "msmed_acceptance": twm.MSMED_ACCEPTANCE,
        "no_tolerance": twm.NO_TOLERANCE_IS_APPLIED,
    })


# ── Purchase orders ─────────────────────────────────────────────────────────

@router.get("/orders")
def list_orders(
    client_id: str = Query(...),
    only_open: bool = Query(False),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, [])
    return api_response(True, svc.list_orders(
        _db(), current_user.get("firm_id"), client_id, only_open))


@router.get("/orders/{order_id}/lines")
def order_lines(
    order_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, [])
    svc.order_of_client(_db(), current_user.get("firm_id"), order_id, client_id)
    return api_response(True, svc.order_lines(
        _db(), current_user.get("firm_id"), order_id))


@router.get("/orders/{order_id}/position")
def order_position(
    order_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What this order still has open, per line. Derived, never stored."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"order": None, "lines": [],
                                   "status_would_be": "approved", "moves": [],
                                   "posts_nothing": oc.POSTS_NOTHING})
    svc.order_of_client(_db(), current_user.get("firm_id"), order_id, client_id)
    return api_response(True, svc.order_open_position(
        _db(), current_user.get("firm_id"), order_id))


@router.get("/orders/{order_id}/bill-seed")
def bill_seed(order_id: str, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """What a new bill for this order starts with: what has arrived and is not billed (POST-B-210). Writes nothing."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"order": {"id": order_id, "document_no": None, "currency": "INR"}, "seed": {"vendor_id": None, "lines": []}, "notes": []})
    svc.order_of_client(_db(), current_user.get("firm_id"), order_id, client_id)
    return api_response(True, bill_from_an_order(_db(), current_user.get("firm_id"), order_id))


def _order_as_paper(db, row: dict) -> paper.TradeDocument:
    return paper.TradeDocument(PURCHASE_ORDER, row, svc.order_lines(db, row["firm_id"], row["id"]))


@router.get("/orders/{order_id}/pdf")
def download_order_pdf(order_id: str, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The approved order as the page the supplier is given (POST-B-204). Transmits nothing."""
    assert_client_access(current_user, client_id)
    if _mock():
        raise HTTPException(status_code=501, detail="PDF not available in mock mode")
    db = _db()
    row = svc.order_of_client(db, current_user["firm_id"], order_id, client_id)
    return paper.trade_document_pdf(db, current_user["firm_id"], client_id, _order_as_paper(db, row))


@router.get("/orders/{order_id}/sends")
def order_sends(order_id: str, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """Who the order was mailed to and when, what the mail service answered, and what stops the page or the mail today."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"send_to": None, "cannot_print": None, "cannot_send": None, "moves": [], "sends": []})
    db = _db()
    row = svc.order_of_client(db, current_user["firm_id"], order_id, client_id)
    return api_response(True, paper.how_a_trade_document_was_sent(db, current_user["firm_id"], client_id, _order_as_paper(db, row)))


@router.post("/orders/{order_id}/send")
def send_order(order_id: str, payload: SendTradeDocumentIn, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "write"))):
    """Mail the approved order to the supplier, once, by this click. The order's status is not touched."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"sent": True, "sent_to": payload.to_email, "said": None})
    db = _db()
    row = svc.order_of_client(db, current_user["firm_id"], order_id, client_id)
    return api_response(True, paper.send_trade_document(db, current_user, client_id, _order_as_paper(db, row), typed=payload.to_email))


def _audit(current_user: dict, entity: str, entity_id: str, action: str, client_id: str, data: dict) -> None:
    """Who made or amended a purchase order or goods receipt (POST-A-167): neither table nor their lines carries a row-level audit trigger."""
    log_event(current_user.get("firm_id") or "", entity, entity_id, action,
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"client_id": client_id, **data})


def _amended(payload) -> dict:
    """The fields an amendment APPLIED, for its audit event. In these update models None means unchanged and the service applies only
    what is not None (`update_order`, `update_receipt`), so a field left alone, or sent as null, is not in the event: recorded as null it
    would read as cleared, an objection date included, while the stored row still carries it. What is written is the service's, unchanged."""
    return payload.model_dump(exclude_none=True)


@router.post("/orders")
def create_order(
    payload: PurchaseOrderIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    assert_client_access(current_user, payload.client_id)
    if _mock():
        return api_response(True, {"id": "mock-purchase-order",
                                   "document_no": payload.document_no})
    made = svc.create_order(_db(), current_user.get("firm_id"), payload.model_dump(), current_user.get("id"))
    _audit(current_user, "purchase_order", str((made or {}).get("id") or ""), "create", payload.client_id,
           {"document_no": payload.document_no})
    return api_response(True, made)


@router.patch("/orders/{order_id}")
def update_order(
    order_id: str,
    payload: PurchaseOrderUpdateIn,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Amend a purchase order. One with a goods receipt against it keeps its
    lines — a receipt was already checked for over-receipt against them."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"id": order_id})
    svc.order_of_client(_db(), current_user.get("firm_id"), order_id, client_id)
    amended = svc.update_order(_db(), current_user.get("firm_id"), order_id, payload.model_dump())
    _audit(current_user, "purchase_order", order_id, "update", client_id, _amended(payload))
    return api_response(True, amended)


# ── Goods receipts ──────────────────────────────────────────────────────────

@router.get("/receipts")
def list_receipts(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, [])
    return api_response(True, svc.list_receipts(
        _db(), current_user.get("firm_id"), client_id))


@router.get("/receipts/{receipt_id}/lines")
def receipt_lines(
    receipt_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, [])
    svc.receipt_of_client(_db(), current_user.get("firm_id"), receipt_id, client_id)
    return api_response(True, svc.receipt_lines(
        _db(), current_user.get("firm_id"), receipt_id))


@router.post("/receipts")
def create_receipt(
    payload: GoodsReceiptIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    assert_client_access(current_user, payload.client_id)
    if _mock():
        return api_response(True, {"id": "mock-goods-receipt",
                                   "document_no": payload.document_no,
                                   "received_on": payload.received_on})
    made = svc.create_receipt(_db(), current_user.get("firm_id"), payload.model_dump(), current_user.get("id"))
    _audit(current_user, "goods_receipt", str((made or {}).get("id") or ""), "create", payload.client_id,
           {"document_no": payload.document_no, "received_on": payload.received_on})
    return api_response(True, made)


@router.patch("/receipts/{receipt_id}")
def update_receipt(
    receipt_id: str,
    payload: GoodsReceiptUpdateIn,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Amend a goods receipt, including recording an objection and its removal.

    That is the one edit here that moves a statutory date: MSMED s.2(b)'s
    Explanation runs the fifteen days from the day the objection was removed
    rather than the day of delivery.
    """
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"id": receipt_id})
    svc.receipt_of_client(_db(), current_user.get("firm_id"), receipt_id, client_id)
    amended = svc.update_receipt(_db(), current_user.get("firm_id"), receipt_id, payload.model_dump())
    # The objection and its removal are the edit that moves a statutory date (MSMED s.2(b) Explanation), so the fields go in the event.
    _audit(current_user, "goods_receipt", receipt_id, "update", client_id, _amended(payload))
    return api_response(True, amended)


# ── The match ───────────────────────────────────────────────────────────────

@router.get("/bills/{bill_id}/match")
def match_bill(
    bill_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """This bill against its purchase order and its goods receipts.

    Reports. Blocks nothing, posts nothing, and applies no tolerance.
    """
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"bill_id": bill_id, "matched": False,
                                   "has_order": False, "has_receipt": False,
                                   "lines": [], "differences": [], "gaps": [],
                                   "caveats": [], "acceptance_date": None,
                                   "acceptance_source": "",
                                   "ca_review_required": True})
    svc.bill_of_client(_db(), current_user.get("firm_id"), bill_id, client_id)
    return api_response(True, svc.match_bill(
        _db(), current_user.get("firm_id"), bill_id))


# ── Received and not billed, at a period end (POST-B-210) ─────────────

@router.put("/receipts/{receipt_id}/billed-on")
def set_billed_on(receipt_id: str, payload: BilledOnIn, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "write"))):
    """Which bill a delivery nobody ordered was billed on. One against an order needs none: its bill's lines name the order's."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"receipt_id": receipt_id, "bill_id": payload.bill_id})
    svc.receipt_of_client(_db(), current_user.get("firm_id"), receipt_id, client_id)
    said = accrual.billed_on(_db(), current_user.get("firm_id"), client_id, receipt_id, payload.bill_id, current_user)
    _audit(current_user, "goods_receipt", receipt_id, "billed_on", client_id, {"bill_id": payload.bill_id})
    return api_response(True, said)


def _told(payload: GoodsNotBilledIn) -> tuple[dict, dict]:
    return {a.key: Answer(rate_paise=a.rate_paise, account_id=a.account_id) for a in payload.answers}, payload.rates


@router.post("/received-not-billed/working")
def received_not_billed(payload: GoodsNotBilledIn, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """What had arrived by a day and was not billed by it, beside what the books hold for that day. Computes and writes nothing."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"as_at": payload.as_at, "rows": [], "total_paise": 0, "gaps": [], "notes": [], "currencies": [], "standing": None, "changed": None, "days": [], "ledgers": []})
    db, firm_id = _db(), current_user.get("firm_id")
    return api_response(True, {**accrual.goods_owed_view(db, firm_id, client_id, payload.as_at, *_told(payload)), "ledgers": accrual.ledger_choices(db, firm_id, client_id)})


@router.post("/received-not-billed")
def record_received_not_billed(payload: GoodsNotBilledIn, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "write"))):
    """Record what is owed on the day and take it back the next. # CA REVIEW REQUIRED: a CA presses this for a day they name."""
    assert_client_access(current_user, client_id)
    if _mock():
        raise HTTPException(status_code=503, detail="There are no books to record this in.")
    try:
        return api_response(True, accrual.record_goods_owed(_db(), current_user.get("firm_id"), client_id, payload.as_at, *_told(payload), current_user))
    except ValueError as e:         # a ledger this chart does not have, in the kernel's own words
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.delete("/received-not-billed")
def take_back_received_not_billed(as_at: Annotated[IsoDate, Query(...)], client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "write"))):
    """Take back what was recorded for a day: a correcting entry, with nothing deleted."""
    assert_client_access(current_user, client_id)
    if _mock():
        raise HTTPException(status_code=503, detail="There are no books to record this in.")
    return api_response(True, accrual.record_goods_owed(_db(), current_user.get("firm_id"), client_id, as_at, {}, {}, current_user, nothing=True))
