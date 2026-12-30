"""The cost centre a bank line belongs to, said before the line is passed (POST-A-965, migration 1005).

It is the other side of the line that belongs to a department, the rent and not the bank, so the posting puts it on that ledger's leg alone
(`bank_posting_service`). A line that settles a bill, an invoice or a receipt needs none: the document's own lines have said. Once the line is in the books its
entry is not rewritten for a label, and a journal between two centres on the one ledger moves the cost without moving the ledger.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from services.document_centres import centre_or_refuse

IN_THE_BOOKS = ("This line is already in the books, so its cost centre stays as it was posted. To move the amount to another cost centre, pass a journal between the two "
                "on the same ledger.")


def set_line_cost_centre(db, firm_id: str, txn_id: str, centre_id: Optional[str], *, actor: Mapping[str, Any]) -> dict:
    rows = (privileged_for(db).table("bank_transactions").select("id, client_id, cost_centre_id, posted_journal_id")
            .eq("id", txn_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Bank transaction not found.")
    txn = rows[0]
    if txn.get("posted_journal_id"):
        raise HTTPException(status_code=409, detail=IN_THE_BOOKS)
    centre = centre_or_refuse(db, firm_id, txn["client_id"], centre_id)
    (privileged_for(db).table("bank_transactions").update({"cost_centre_id": centre, "updated_at": datetime.now(timezone.utc).isoformat()})
     .eq("id", txn_id).eq("firm_id", firm_id).eq("client_id", txn["client_id"]).execute())
    try:
        from services.audit_service import log_event
        log_event(firm_id, "bank_transaction", txn_id, "update", actor_id=actor.get("auth_user_id"),
                  old_data={"cost_centre_id": txn.get("cost_centre_id")}, new_data={"cost_centre_id": centre}, metadata={"source": "bank_cost_centre"})
    except Exception as swallowed:                                                      # noqa: BLE001 - the centre is saved; the log says so
        capture_soft_failure(swallowed, operation="bank_cost_centre.audit_log", firm_id=firm_id, txn_id=txn_id)
    return {"id": txn_id, "cost_centre_id": centre}
