"""
Audit log query endpoint — Partner only.

The edit log the proviso to Rule 3(1) of the Companies (Accounts) Rules 2014
requires, made readable. Every filter is applied IN THE DATABASE and the log is
paged with a cursor; what this replaced returned the most recent 200 rows
firm-wide with no date range and no paging, and its one caller then filtered
those 200 in the browser. See services/audit_service for why an IST date is not
a UTC date and why the cursor has to break ties on the id.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from core.authz import assert_client_access
from core.permissions import rbac
from core.query_day import query_day
from models.common import api_response
from services import audit_query_service as audit_query
from services import personal_data_access

_logger = logging.getLogger("caflow.audit")
router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def get_audit_log(
    entity_type: Optional[str] = Query(
        None, description="One type, or a comma list — 'journal_entry,journal_line' "
                          "is one question, because migration 266 keys a line's "
                          "audit row to its PARENT entry id"),
    entity_id: Optional[str] = Query(None),
    actor_id: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None, description="IST date, inclusive (YYYY-MM-DD)"),
    date_to: Optional[str] = Query(None, description="IST date, inclusive (YYYY-MM-DD)"),
    cursor: Optional[str] = Query(None, description="next_cursor from the previous page"),
    limit: int = Query(audit_query.DEFAULT_PAGE, ge=1, le=audit_query.MAX_PAGE),
    current_user: dict = Depends(rbac("audit", "read")),
):
    """One page of the firm's audit log, newest first. Asks `audit` `read`, a Partner's to start with and a tick of its own
    (POST-A-550): it used to ask `accounting` `approve`, so whoever was let to approve journals read the whole log.

    `next_cursor` is null on the last page. There is deliberately no total: a
    count over the whole log to render one page is the cost this endpoint
    exists to remove, and `has_more` is what a "Load more" control needs.
    """
    from core.supabase_client import get_supabase
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    try:
        return api_response(True, audit_query.query(
            get_supabase(), current_user["firm_id"],
            entity_type=entity_type, entity_id=entity_id, actor_id=actor_id,
            action=action, date_from=date_from, date_to=date_to,
            cursor=cursor, limit=limit))
    except audit_query.AuditQueryRefused as e:
        # A refusal names what to do next, so it is shown as written.
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:                                       # noqa: BLE001
        _logger.error("audit read failed: %s", e)
        raise HTTPException(status_code=500, detail="The audit log could not be read just now. Please try again.") from e


@router.get("/entity/{entity_type}/{entity_id}")
def get_entity_history(
    entity_type: str,
    entity_id: str,
    cursor: Optional[str] = Query(None),
    limit: int = Query(audit_query.DEFAULT_PAGE, ge=1, le=audit_query.MAX_PAGE),
    current_user: dict = Depends(rbac("audit", "read")),
):
    """Everything that ever happened to ONE row, oldest change last.

    The question an auditor actually asks, and the one the old endpoint could
    not answer from any screen even though it already accepted entity_id: for a
    journal entry, `entity_type` is sent as 'journal_entry,journal_line',
    because a line's audit row is keyed to the parent entry (migration 266) and
    an entry's history that omits its lines omits the amounts.
    """
    from core.supabase_client import get_supabase
    try:
        return api_response(True, audit_query.query(
            get_supabase(), current_user["firm_id"],
            entity_type=entity_type, entity_id=entity_id,
            cursor=cursor, limit=limit))
    except audit_query.AuditQueryRefused as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:                                       # noqa: BLE001
        _logger.error("audit read failed: %s", e)
        raise HTTPException(status_code=500, detail="The audit log could not be read just now. Please try again.") from e


#: How many rows of the personal-data access log one request may ask for.
ACCESS_LOG_MAX_PAGE = 200


@router.get("/personal-data-reads")
def personal_data_reads(
    client_id: str = Query(..., min_length=1, description="Whose records: one client at a time"),
    limit: int = Query(50, ge=1, le=ACCESS_LOG_MAX_PAGE),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("audit", "read")),
):
    """Who opened this client's payroll, bank or document records, or exported them, newest first (POST-B-008, migration 799).

    Asks `audit` `read`, the audit log's own pair (a Partner's to start with), and the client's assignment like every client
    route. A window of `limit` rows from `offset` with the total, so a screen can say how many there are and that it stopped.
    The log is append-only and nothing removes a row."""
    assert_client_access(current_user, client_id)
    rows, total = personal_data_access.window(current_user["firm_id"], client_id=client_id, limit=limit, offset=offset)
    return api_response(True, {"rows": rows, "total": total, "returned": len(rows), "offset": offset, "limit": limit})
