"""
What a credit or debit note is asked before it is typed (POST-A-585).
Prefix: /api/note-currency

    GET /{kind}?client_id=&document_id=&note_date=     the currency of the invoice or bill it corrects, and how the books take a note in it; null for one in rupees

Reads and computes; writes nothing. The note's own doors store the answer (`models/note_rate.py`).
"""
import logging
import os
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.ist_clock import ist_today
from core.permissions import rbac
from models.answers import answers
from models.common import api_response
from models.iso_date import IsoDate
from models.note_answers import NoteCurrencyQuestion
from services import note_question_service
from services.note_kinds import KINDS

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.note_currency")

router = APIRouter(prefix="/api/note-currency", tags=["note-currency"])

Kind = Literal["credit_note", "sales_debit_note", "debit_note", "purchase_credit_note"]


@router.get("/{kind}", responses=answers(Optional[NoteCurrencyQuestion]))
def read_note_currency(kind: Kind, client_id: Annotated[str, Query()], document_id: Annotated[str, Query()], note_date: Annotated[Optional[IsoDate], Query()] = None,
                       current_user: dict = Depends(rbac("accounting", "read"))):
    """The currency a note against this invoice or bill is in, and the one question it asks; null where the document is in rupees."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    try:
        found, question = note_question_service.note_question(get_supabase(), KINDS[kind], current_user["firm_id"], client_id, document_id, str(note_date or ist_today())[:10])
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "read this document's currency")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="read this document's currency")) from e
    if not found:
        raise HTTPException(status_code=404, detail=f"{KINDS[kind].document.capitalize()} not found")
    return api_response(True, question)
