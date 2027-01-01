"""How a saved return differs from the books as they stand, and an unfiled one deleted with what it held written down."""

from __future__ import annotations


import logging
from typing import Optional
from fastapi import HTTPException
from domain.gst import credit_ledger
from models.common import api_response
from services.audit_service import log_event
from services.gst_workspace import return_desk

_logger = logging.getLogger("caflow.gst_workspace")


# ── A draft return is not a filing, and must be deletable ────────────────────
#
# WHY THESE EXIST
#   A CA presses Compute from Books to SEE a number — what does April owe? —
#   and saving is the only way to keep it. That leaves a row behind that looks
#   like a return in progress, and there was no way to remove it. Worse, the
#   books move afterwards: an invoice is corrected, a bill is received late, and
#   the saved figures quietly stop describing the period they are named after.
#
#   Three things follow, and they are one feature:
#     delete      — a draft nobody filed is a working note, not a record
#     recompute   — re-derive it from the books as they are now
#     the gate    — refuse to APPROVE a return whose figures the books no
#                   longer support, because approval is the CA saying they are
#                   right
#
# WHAT IS NEVER DELETABLE
#   A submitted return. It carries the real ARN and the gst_filings row that
#   journal_period_lock_reason (migration 266) reads to refuse edits inside a
#   filed period. Deleting it would silently unlock a filed period and let the
#   books move under a return already with the government. There is no override
#   flag for that: it is refused, and the CA is told to record reality instead.
_DELETABLE_STATUSES = ("draft", "validated", "ca_approved")


def _delete_return(current_user: dict, table: str, 
                   return_id: str, kind: str, rec: Optional[dict] = None):
    """Delete an unfiled return, writing what it held to the audit log first.

    `rec` is resolved by the CALLER via _load_return_or_none rather than here.
    tests/test_router_client_scope.py reads each endpoint's own source for a
    scope check, and a guard buried one call deep is a guard the next person
    editing the endpoint cannot see. It is also the right shape: the endpoint
    that owns the route owns the question of who may reach the row.
    """
    if rec is None:
        rec = return_desk._load_return_or_none(current_user, table, return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")

    status = rec.get("status") or "draft"
    if status not in _DELETABLE_STATUSES:
        raise HTTPException(status_code=409, detail=f"This {kind} is marked {status} and cannot be deleted. A filed return "
            "carries its ARN and the filing record that locks the period; removing "
            "it would unlock a period already filed with the government. If it was "
            "not actually filed, correct the status first.")

    refusal = return_desk._approval_needed_to_change(current_user, rec)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)

    firm_id = current_user["firm_id"]
    # Logged BEFORE the delete and with the whole row, so what was removed is
    # recoverable from the log rather than merely noted as having happened.
    log_event(
        firm_id=firm_id, entity_type=table, entity_id=return_id,
        action="delete", actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"), old_data=rec,
        metadata={"period": rec.get("period"), "status": status,
                  "reason": "unfiled return deleted by user"},
    )

    db = return_desk._return_writer()
    # Written out per table rather than `.table(table)`. The same reason as
    # _customer_names in gst_return_service: a dynamic table name is
    # invisible to tests/test_backend_columns_exist_pg.py, and this one
    # DELETES — the reference the schema check would least like to lose
    # sight of.
    if table == "gstr3b_returns":
        db.table("gstr3b_returns").delete().eq("id", return_id).eq("firm_id", firm_id).execute()
    elif table == "gstr1_returns":
        db.table("gstr1_returns").delete().eq("id", return_id).eq("firm_id", firm_id).execute()
    else:
        # Refused rather than executed: reaching here means a caller passed
        # a table this helper has never been reviewed against, and a delete
        # is not the operation to be permissive about.
        _logger.error("refusing to delete from unexpected table %r", table)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.")
    return api_response(True, {"deleted": True, "id": return_id,
                               "period": rec.get("period")})


def _registration_for(db, firm_id: str, rec: dict):
    """The registration a STORED return row was prepared under, or None.

    Which filing regime a return belongs to is a fact about the REGISTRATION
    (GST-20 put `filing_frequency` on each), and every caller here holds a row
    carrying `client_id` and `gstin` rather than a request. Resolving it is
    what lets a recompute and a filing record cover the same three months a
    QRMP return actually covered (GST-11).

    None rather than an exception: a stored row whose GSTIN the client no
    longer holds must still be readable and must still be markable as filed —
    the monthly window is then what it always was, which is the behaviour every
    one of these paths had before.
    """
    from services import client_gst_registration_service as regs
    try:
        return regs.resolve(db, firm_id, rec.get("client_id") or "",
                            rec.get("gstin") or None)
    except Exception:  # noqa: BLE001 — see the docstring
        return None


def _books_now(current_user: dict, rec: dict) -> dict:
    """The figures this period's books produce RIGHT NOW.

    Over the SAME window the saved return covers. Recomputing a QRMP quarter as
    one month would report every quarterly return as stale by two months of
    supplies and refuse the CA's own approval (GST-11).
    """
    from core.supabase_client import get_supabase
    from services import gst_return_service
    db = get_supabase()
    firm_id = current_user["firm_id"]
    reg = _registration_for(db, firm_id, rec)
    return gst_return_service.gstr3b_from_books(
        db, firm_id, rec.get("client_id") or "",
        rec.get("period") or "", rec.get("gstin") or "",
        frequency=(reg.filing_frequency if reg else None),
        state_code=(reg.state_code if reg else None))
_COMPARED = ("tax_liability_paise", "itc_claimed_paise", "net_tax_paise")


def _staleness(rec: dict, fresh: dict) -> dict:
    """How the saved return differs from the books as they stand.

    Compares the three figures the screen shows and the row stores. A return
    whose books have not moved is not stale; one whose books have is, and by
    how much — "changed" alone tells a CA nothing about whether it matters.

    A figure the books cannot give (the tax after credit, while the credit
    ledger's opening balance is not recorded) is compared with nothing and
    `not_comparable` says why; it is not a nil the saved figure differs from.
    """
    diffs = {}
    for k in _COMPARED:
        if k in fresh and fresh[k] is None:
            continue
        saved, now = int(rec.get(k) or 0), int(fresh.get(k) or 0)
        if saved != now:
            diffs[k] = {"saved_paise": saved, "books_paise": now,
                        "difference_paise": now - saved}
    return {
        "stale": bool(diffs),
        "differences": diffs,
        "not_comparable": credit_ledger.why_there_is_no_set_off(fresh),
        "saved": {k: int(rec.get(k) or 0) for k in _COMPARED},
        "books": {k: None if k in fresh and fresh[k] is None else int(fresh.get(k) or 0) for k in _COMPARED},
    }



def delete_gstr3b(*, return_id: str, current_user: dict):
    """Delete an unfiled GSTR-3B. Refused once submitted — see the block above."""
    rec = return_desk._load_return_or_none(current_user, "gstr3b_returns", return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _delete_return(current_user, "gstr3b_returns", 
                          return_id, "GSTR-3B", rec)


def delete_gstr1(*, return_id: str, current_user: dict):
    """Delete an unfiled GSTR-1. Refused once submitted."""
    rec = return_desk._load_return_or_none(current_user, "gstr1_returns", return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _delete_return(current_user, "gstr1_returns", 
                          return_id, "GSTR-1", rec)
