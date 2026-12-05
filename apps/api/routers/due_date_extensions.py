"""The central list of due-date extensions, as every firm reads it (POST-B-324, migration 803).

An extension moves the due date of every obligation it covers, in every firm; a firm cannot change a statutory date itself, so
this router only READS the list. The product's own administrators record and withdraw entries on the platform pages
(`routers/platform.py`), each from a notification that was read. The list ships empty.
"""
from fastapi import APIRouter, Depends, Query

from core.permissions import rbac
from models.common import api_response
from services import due_date_extension_service

router = APIRouter(prefix="/api/due-date-extensions", tags=["due_date_extensions"])


@router.get("")
def list_due_date_extensions(
    include_withdrawn: bool = Query(False),
    current_user: dict = Depends(rbac("compliance", "read")),
):
    """The extensions in force (and, if asked, the withdrawn ones), newest recorded first: which obligation, which periods and
    states, the extended date, the notification and what was read. An empty list means none is recorded, never that no date was
    extended by law: an entry goes in only from a notification that was read."""
    rows = due_date_extension_service.listing(include_withdrawn=include_withdrawn)
    return api_response(True, {"rows": rows, "total": len(rows)})
