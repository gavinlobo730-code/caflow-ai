"""Purchase bill routes. IT Act ss.194C, 194I and 194J (2025 Act s.393): tax is withheld from a contractor, a landlord and a professional.

Each route reads the request, asks who may (`rbac`), calls `services/purchase_bills/` and wraps the answer. Nothing is worked out here and no table is
read here (POST-A-039); `services/purchase_bills/__init__.py` says which module holds what.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""

from typing import Annotated, Optional
from fastapi import APIRouter, Depends, Query, Header
from models.answers import answers
from models.money_answers import PurchaseBillDetail, PurchaseBillRow
from models.common import api_response
from models.invoices import PurchaseBillIn, PurchaseBillUpdateIn
from core.permissions import rbac
from services import idempotency
from models.purchase_bill_requests import (
    BillFrom2BIn, BillInclusiveRateIn, ItemMeasuresIn, LandedCostBasisIn, LandedCostIn, NearDuplicateProbeIn, _BulkPurchaseBillsIn,
)
from services.purchase_bills import (
    bill_creation, bill_edits, bill_figures, bill_from_papers, bill_likeness, bill_reads, bill_receipt, bill_tds, landed_costs,
)
router = APIRouter(prefix="/api/purchase-bills", tags=["purchase_bills"])


@router.get("/", responses=answers(list[PurchaseBillRow]))
def list_purchase_bills(
    client_id: str = Query(..., description="CA client ID — required"),
    vendor_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None, description="Filter by bill_date >= from_date (YYYY-MM-DD)"),
    to_date: Optional[str] = Query(None, description="Filter by bill_date <= to_date (YYYY-MM-DD)"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List purchase bills with optional filters."""
    return api_response(True, bill_reads.list_purchase_bills(client_id=client_id, vendor_id=vendor_id, status=status, from_date=from_date,
                                                             to_date=to_date, limit=limit, offset=offset, current_user=current_user))


@router.post("/inclusive-rate")
def bill_inclusive_rate(
    data: BillInclusiveRateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """The unit rate before GST that a GST-inclusive figure on a supplier's bill stands for, with the line it gives, as the bill will compute it
    (POST-A-587)."""
    return api_response(True, bill_figures.bill_inclusive_rate(data=data, current_user=current_user))


@router.post("/")
def create_purchase_bill_keyed(
    data: PurchaseBillIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-A-620, the rule of POST-B-279:
    `services/idempotency.run_once`); without a key it runs as before."""
    return bill_creation.create_purchase_bill_keyed(data=data, current_user=current_user, idempotency_key=idempotency_key)


@router.post("/near-duplicates")
def probe_near_duplicates(
    data: NearDuplicateProbeIn,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Bills of this vendor the one being typed may be a second copy of."""
    return api_response(True, bill_likeness.probe_near_duplicates(data=data, current_user=current_user))


@router.get("/vendor-history")
def vendor_history(
    client_id: str = Query(..., description="CA client ID — required"),
    vendor_id: str = Query(..., description="The supplier the bill is from"),
    hsn: Optional[list[str]] = Query(
        None, description="HSN/SAC codes of the lines on the bill being typed"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What this supplier's earlier bills say about the one being typed (ai-23)."""
    return api_response(True, bill_likeness.vendor_history(client_id=client_id, vendor_id=vendor_id, hsn=hsn, current_user=current_user))


@router.post("/tds-preview")
def preview_purchase_bill_tds(
    data: PurchaseBillIn,
    # A QUERY parameter rather than a body field: the body is the create
    # model, and the preview must take exactly what the save takes or the two
    # can drift on shape as well as on arithmetic. On an EDIT the bill already
    # exists carrying its own taxable amount, so it has to be excluded from its
    # own FY-prior aggregate — the same reason update_purchase_bill excludes it.
    exclude_bill_id: Optional[str] = Query(default=None),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """What this bill will withhold, computed by the code that will withhold it."""
    return api_response(True, bill_tds.preview_purchase_bill_tds(data=data, exclude_bill_id=exclude_bill_id, current_user=current_user))


@router.post("/bulk")
def bulk_create_purchase_bills(
    payload: _BulkPurchaseBillsIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Create many purchase bills in ONE request."""
    return api_response(True, bill_creation.bulk_create_purchase_bills(payload=payload, current_user=current_user))


@router.get("/{bill_id}", responses=answers(PurchaseBillDetail))
def get_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Get a purchase bill with line items."""
    return api_response(True, bill_reads.get_purchase_bill(bill_id=bill_id, current_user=current_user))


@router.get("/{bill_id}/document-url")
def get_purchase_bill_document_url(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Mint a fresh signed URL for the bill's attached original invoice. document_url on the bill is a private-bucket storage PATH, not a browser-openable
    URL — signed URLs expire, so one is generated on demand here rather than stored (mirrors routers/client_documents.py's get_download_url). 404 when
    no document is attached."""
    return api_response(True, bill_reads.get_purchase_bill_document_url(bill_id=bill_id, current_user=current_user))


@router.delete("/{bill_id}")
def delete_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Hard-delete a DRAFT purchase bill."""
    return api_response(True, bill_edits.delete_purchase_bill(bill_id=bill_id, current_user=current_user))


@router.patch("/{bill_id}")
def update_purchase_bill(
    bill_id: str,
    data: PurchaseBillUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Update a purchase bill."""
    return api_response(True, bill_edits.update_purchase_bill(bill_id=bill_id, data=data, current_user=current_user))


@router.post("/{bill_id}/receive")
def receive_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Transition purchase bill draft → received."""
    return api_response(True, bill_receipt.receive_purchase_bill(bill_id=bill_id, current_user=current_user))


@router.post("/{bill_id}/cancel")
def cancel_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Cancel a purchase bill."""
    return api_response(True, bill_receipt.cancel_purchase_bill(bill_id=bill_id, current_user=current_user))


@router.post("/from-2b")
def create_bill_from_2b(
    data: BillFrom2BIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Create a DRAFT purchase bill from a GSTR-2B document with no bill in the books — the supplier filed it and the client never entered it (gst-13)."""
    return api_response(True, bill_from_papers.create_bill_from_2b(data=data, current_user=current_user))


@router.put("/{bill_id}/item-measures")
def put_item_measures(bill_id: str, data: ItemMeasuresIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Keep each item's weight or volume."""
    return api_response(True, landed_costs.put_item_measures(bill_id=bill_id, data=data, current_user=current_user))


@router.get("/{bill_id}/landed-costs")
def get_landed_costs(
    bill_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The charges on this bill, the basis in force, and the split they make."""
    return api_response(True, landed_costs.get_landed_costs(bill_id=bill_id, client_id=client_id, current_user=current_user))


@router.post("/{bill_id}/landed-costs")
def add_landed_cost(
    bill_id: str,
    data: LandedCostIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record a charge against a bill."""
    return api_response(True, landed_costs.add_landed_cost(bill_id=bill_id, data=data, current_user=current_user))


@router.delete("/{bill_id}/landed-costs/{charge_id}")
def delete_landed_cost(
    bill_id: str,
    charge_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Remove a charge that has not reached a receipt."""
    return api_response(True, landed_costs.delete_landed_cost(bill_id=bill_id, charge_id=charge_id, client_id=client_id, current_user=current_user))


@router.put("/landed-cost-basis")
def put_landed_cost_basis(
    data: LandedCostBasisIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record the client's basis, or override it for one consignment."""
    return api_response(True, landed_costs.put_landed_cost_basis(data=data, current_user=current_user))
