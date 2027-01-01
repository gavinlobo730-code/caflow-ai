"""
Which GST a document bears: IGST, or CGST with SGST (POST-A-998).
Prefix: /api/tax-heads

    GET ""?client_id=&side=sale|purchase|movement&party_id=&document_id=&registration_gstin=&place=&consignee_gstin=

What an editor shows before anything is typed, and the same function every one of those documents is saved by (`services/tax_heads_service`). Reads; writes nothing.
"""
import logging
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.permissions import rbac
from models.answers import answers
from models.common import api_response
from models.tax_heads_answers import TaxHeadsAnswer
from services import tax_heads_service

_logger = logging.getLogger("caflow.tax_heads")

router = APIRouter(prefix="/api/tax-heads", tags=["tax-heads"])


@router.get("", responses=answers(TaxHeadsAnswer))
def read_tax_heads(client_id: Annotated[str, Query()], side: Annotated[Literal["sale", "purchase", "movement"], Query(description="A movement is the goods of a delivery challan")],
                   party_id: Annotated[Optional[str], Query()] = None,
                   document_id: Annotated[Optional[str], Query(description="The invoice or bill a note corrects")] = None,
                   registration_gstin: Annotated[Optional[str], Query(max_length=15)] = None,
                   place: Annotated[Optional[str], Query(max_length=2, description="The place of supply the document states")] = None,
                   consignee_gstin: Annotated[Optional[str], Query(max_length=15)] = None,
                   current_user: dict = Depends(rbac("accounting", "read"))):
    """Whether the document is inter-State, what says so, and what to record where nothing does."""
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    try:
        db, firm_id = get_supabase(), current_user["firm_id"]
        found = (tax_heads_service.movement(db, firm_id, client_id, {"customer_id": party_id, "place_of_supply": place, "consignee_gstin": consignee_gstin})
                 if side == "movement" else
                 tax_heads_service.heads_of(db, firm_id, client_id, side=side, party_id=party_id, document_id=document_id,
                                            registration_state=(registration_gstin or "")[:2] or None, place=place))
    except Exception as e:
        log_door_failure(_logger, e, "work out which GST applies")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="work out which GST applies")) from e
    return api_response(True, found.as_dict())
