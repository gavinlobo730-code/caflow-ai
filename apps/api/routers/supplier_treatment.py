"""The same supplier treated differently by two of the firm's clients (POST-B-183). It reads, and changes and learns nothing."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from core import db_provider
from core.authz import effective_client_ids
from core.permissions import rbac
from domain.practice import supplier_treatment as rule
from models.common import api_response
from models.fy import FYLabel
from services import supplier_treatment_service

router = APIRouter(prefix="/api/supplier-treatment", tags=["supplier-treatment"])
_db = db_provider.request_db_or_none


@router.get("")
def list_suppliers_treated_differently(financial_year: Annotated[FYLabel, Query()], current_user: dict = Depends(rbac("accounting", "read"))):
    """Each GSTIN that billed two or more of the clients THIS PERSON may see, where they were treated differently, with the bills."""
    db = _db()
    if db is None:
        return api_response(True, {"financial_year": financial_year, "suppliers": [], "note": rule.NOTE, "too_few_clients": False})
    return api_response(True, supplier_treatment_service.suppliers_treated_differently(db, firm_id=current_user["firm_id"], client_ids=effective_client_ids(current_user), financial_year=financial_year))
