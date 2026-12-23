"""Write the CA's memo on a bank line (POST-B-229). The rule is `domain/banking/memo.py`.

It writes three columns and posts nothing, so it is allowed on a line already in the books: it changes the note and never the voucher. On
such a line the tick is not taken from the request, because the voucher has been written and a tick changed now would say something about
it that is not true; clearing the memo clears the tick with it, which the table requires (migration 875).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from domain.banking import memo as rule

_logger = logging.getLogger("caflow.bank_memo")

IN_THE_BOOKS = "This line is already in the books, so the memo is a note on the line and the voucher's narration stays as it was posted."


def set_memo(db, firm_id: str, txn_id: str, *, memo: Optional[str], use_as_narration: bool, actor: Mapping[str, Any]) -> dict:
    rows = (privileged_for(db).table("bank_transactions").select("id, memo, memo_is_narration, posted_journal_id, description")
            .eq("id", txn_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Bank transaction not found.")
    txn, text = rows[0], rule.clean(memo)
    why = rule.problem(text)
    if why:
        raise HTTPException(status_code=422, detail=why)
    posted = bool(txn.get("posted_journal_id"))
    tick = bool(txn.get("memo_is_narration")) if posted else bool(use_as_narration)
    tick = tick and text is not None
    (privileged_for(db).table("bank_transactions")
     .update({"memo": text, "memo_is_narration": tick, "updated_at": datetime.now(timezone.utc).isoformat()})
     .eq("id", txn_id).eq("firm_id", firm_id).execute())
    try:
        from services.audit_service import log_event
        log_event(firm_id, "bank_transaction", txn_id, "update", actor_id=actor.get("auth_user_id"),
                  old_data={"memo": txn.get("memo"), "memo_is_narration": bool(txn.get("memo_is_narration"))},
                  new_data={"memo": text, "memo_is_narration": tick}, metadata={"source": "bank_memo"})
    except Exception as swallowed:                                                      # noqa: BLE001 - the note is saved; the log says so
        capture_soft_failure(swallowed, operation="bank_memo.audit_log", firm_id=firm_id, txn_id=txn_id)
    return {"id": txn_id, "memo": text, "memo_is_narration": tick, "note": IN_THE_BOOKS if posted else None,
            "voucher_narration": None if posted else rule.voucher_narration({**txn, "memo": text, "memo_is_narration": tick})}
