"""
Journal posting service (Phase 3.5) — the single Draft → Approve → Post path.

A journal lives as a DRAFT (is_posted=false, off-books) until a human with the
'approve' permission posts it. Posting enforces the FY lock, flips is_posted via
the DB-immutable transition (prevent_posted_journal_update allows draft→posted
exactly once), writes the audit trail, and fires any DEFERRED downstream action
recorded on the draft's source (e.g. bank settlement). Reports/Ledger key off
is_posted, so drafts never touch the books. Integer paise; firm-scoped.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from services import journal_party_service, period_lock_service
from services.period_validation_service import period_validation_service
from services.timeline_service import timeline_service
from core.observability import capture_soft_failure

_logger = logging.getLogger("caflow.journal_posting")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JournalPostingService:

    # client_id and deleted_at are IN the projection, not added by one caller.
    # post_draft tested `je.get("deleted_at")` and logged the timeline against
    # `je.get("client_id")` while asking for neither, so both were always None:
    # a soft-deleted draft (migrations 275/276) could be posted to the books,
    # and every post_draft timeline entry was written with no client. The tests
    # could not see it because FakeDB skips its column projection whenever the
    # select carries an embed — and this one carries journal_lines(...).
    _SELECT = ("id, client_id, entry_date, reference_no, voucher_no, narration, entry_type, "
               "is_posted, status, deleted_at, "
               "source_type, source_id, created_by, created_at, posted_at, posted_by, "
               "journal_lines(account_id, debit_paise, credit_paise)")

    # ── Approval queue (Draft / Posted) ───────────────────────────────────────
    def list_journals(self, db, firm_id: str, client_id: Optional[str],
                      status: str = "draft",
                      allowed_client_ids: Optional[set[str]] = None) -> list[dict]:
        """`allowed_client_ids` narrows an omitted `client_id` to the caller's own
        assigned book (M2) — None means firm-wide (a firm-wide role, or a
        specific client_id already named and checked by the router). Filtered in
        Python, not pushed into the query, matching the effective_client_ids
        convention used elsewhere (task_extras_repository, ai_copilot_service) —
        an empty assigned set means "see nothing", which an empty `.in_()` list
        does not reliably express in PostgREST."""
        q = db.table("journal_entries").select(self._SELECT).eq(
            "firm_id", firm_id).is_("deleted_at", "null")
        if client_id:
            q = q.eq("client_id", client_id)
        if status == "draft":
            q = q.eq("is_posted", False)
        elif status == "posted":
            q = q.eq("is_posted", True)
        rows = q.order("created_at", desc=True).execute().data or []
        if not client_id and allowed_client_ids is not None:
            rows = [r for r in rows if str(r.get("client_id")) in allowed_client_ids]
        return [self._summarise(r) for r in rows]

    def _summarise(self, r: dict) -> dict:
        lines = r.get("journal_lines") or []
        total_debit = sum(int(l.get("debit_paise") or 0) for l in lines)
        total_credit = sum(int(l.get("credit_paise") or 0) for l in lines)
        return {
            "id": r["id"], "entry_date": r.get("entry_date"),
            "reference_no": r.get("reference_no"), "voucher_no": r.get("voucher_no"), "narration": r.get("narration"),
            "entry_type": r.get("entry_type"),
            "source_type": r.get("source_type"), "source_id": r.get("source_id"),
            "created_by": r.get("created_by"), "created_at": r.get("created_at"),
            "is_posted": bool(r.get("is_posted")),
            "posted_at": r.get("posted_at"), "posted_by": r.get("posted_by"),
            "total_debit_paise": total_debit, "total_credit_paise": total_credit,
            "line_count": len(lines),
        }

    # ── Approve & post a draft ─────────────────────────────────────────────────
    def post_draft(self, db, firm_id: str, journal_id: str, actor_id: Optional[str] = None,
                   actor_auth_id: Optional[str] = None) -> dict:
        """Approve a draft and put it on the books.

        actor_id is the internal public.users.id — it lands in
        journal_entries.posted_by, the same id space as created_by (which is
        FK-enforced against users(id)). actor_auth_id is the Supabase auth id,
        for the audit and timeline rows; it does NOT fall back to actor_id
        (an internal id there is the other kind of id, POST-A-377)."""
        res = (db.table("journal_entries").select(self._SELECT)
               .eq("id", journal_id).eq("firm_id", firm_id).maybe_single().execute())
        je = res.data
        if not je:
            raise HTTPException(status_code=404, detail="Journal entry not found.")
        if je.get("deleted_at"):
            raise HTTPException(status_code=409, detail="Journal entry has been deleted.")
        if je.get("is_posted"):
            raise HTTPException(status_code=409, detail="Journal entry is already posted.")

        lines = je.get("journal_lines") or []
        total_debit = sum(int(l.get("debit_paise") or 0) for l in lines)
        total_credit = sum(int(l.get("credit_paise") or 0) for l in lines)
        if total_debit == 0 or total_debit != total_credit:
            raise HTTPException(status_code=422,
                                detail="Cannot post an unbalanced or empty journal entry.")

        entry_date = str(je["entry_date"])[:10]
        # FY lock (Companies Act §128 / firm policy) — never post into a closed period.
        period_validation_service.validate_posting_date(firm_id, entry_date)
        # ...and the CLIENT's lock. validate_posting_date takes (firm_id, date)
        # and knows only the firm's own switch; a FILED RETURN and a finalised
        # year-end are facts about one client, and this is the moment the draft
        # actually reaches the books. A draft raised in June and approved in
        # September posts with its JUNE date, so checking at create was checking
        # when nothing was posted — the same deferred-posting gap already closed
        # on invoice issue and bill receive.
        period_lock_service.assert_open(db, firm_id, je.get("client_id"), entry_date)

        now = _now()
        try:
            db.table("journal_entries").update({
                "is_posted": True, "status": "posted", "posted_at": now,
                "posted_by": actor_id, "updated_at": now,
            }).eq("id", journal_id).eq("firm_id", firm_id).execute()
        except Exception as e:
            # Posting is when what a line names is settled (migration 983), so a document paid since the draft was saved is said here.
            if (said := journal_party_service.refused(e)) is not None:
                raise said from e
            raise

        self._audit(firm_id, journal_id, "approve", actor_auth_id, {
            "is_posted": True, "source_type": je.get("source_type"),
            "source_id": je.get("source_id"),
        })
        try:
            timeline_service.log(je.get("client_id"), "accounting", "Journal Posted",
                                 f"Draft {je.get('reference_no') or journal_id[:8]} approved and posted to the ledger",
                                 "success", firm_id=firm_id, entity_type="journal_entry",
                                 entity_id=journal_id, actor_id=actor_auth_id)   # the timeline's actor is the sign-in id (POST-A-377)
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="journal_posting.timeline", firm_id=firm_id, journal_id=journal_id)

        # Deferred downstream action — runs only now that the journal is on the books.
        settlement = self._dispatch_deferred(db, firm_id, je, journal_id, actor_id, actor_auth_id)
        return {"id": journal_id, "is_posted": True, "posted_at": now, "settlement": settlement}

    def _dispatch_deferred(self, db, firm_id, je, journal_id, actor_id, actor_auth_id=None) -> Optional[dict]:
        if je.get("source_type") == "bank_transaction" and je.get("source_id"):
            # Lazy import avoids a circular dependency (bank posting → this service).
            from services.bank_posting_service import bank_posting_service
            return bank_posting_service.settle_on_post(db, firm_id, je["source_id"], journal_id, actor_id,
                                                       actor_auth_id=actor_auth_id)
        return None

    # ── Audit ───────────────────────────────────────────────────────────────────
    def _audit(self, firm_id, journal_id, action, actor_id, new_data) -> None:
        try:
            from services.audit_service import log_event
            log_event(firm_id, "journal_entry", journal_id, action, actor_id=actor_id,
                      new_data=new_data, metadata={"source": "journal_workflow"})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="journal_posting.audit_log", firm_id=firm_id, journal_id=journal_id)


journal_posting_service = JournalPostingService()
