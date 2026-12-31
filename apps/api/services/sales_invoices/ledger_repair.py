"""An issued invoice with no ledger entry, and a draft that has one: found, and put right."""

import logging
from typing import Optional
from fastapi import HTTPException
from domain.accounting import journal_figures, opening_documents
from core.authz import assert_client_access, filter_by_client
from services.audit_service import log_event
from services.document_header_writer import update_header
from services import issue_readiness_service
from services.period_validation_service import period_validation_service
from services.internal_client_service import is_internal_client, assert_partner_for_internal_id, is_partner
from services.sales_invoices import invoice_scope

_logger = logging.getLogger("caflow.sales_invoices")


# ---------------------------------------------------------------------------
# Batch 3.1 — issued-but-unposted detection + remediation
# ---------------------------------------------------------------------------
def list_unposted(*, client_id: Optional[str], current_user: dict):
    """List issued-but-unposted invoices (status='issued' AND journal_entry_id IS NULL).
    These are legacy/edge invoices that need a journal reposted. The internal
    practice client's invoices are visible only to Partners (G1)."""
    # Optional client_id, so it needs both halves: check the one that was asked
    # for, or — for the firm-wide view — narrow the result to the caller's own
    # book rather than handing an Executive every client's unposted invoices.
    if client_id:
        assert_client_access(current_user, client_id)
    try:
        firm_id = current_user.get("firm_id", "")
        partner = is_partner(current_user)
        from core.supabase_client import get_supabase
        db = get_supabase()
        q = (db.table("client_sales_invoices").select("*")
             .eq("firm_id", firm_id).eq("status", "issued").is_("journal_entry_id", None))
        if client_id:
            q = q.eq("client_id", client_id)
        rows = q.execute().data or []
        # A carried-over opening document posts no journal BY DESIGN (its receivable is in the opening balance), so it is not "issued
        # without an entry": listing it would put a permanent warning on every migrated client and offer a repost that cannot work
        # (POST-A-092; `domain/accounting/opening_documents` is the one rule).
        rows = opening_documents.without_carried_over(rows)
        if not client_id:
            rows = filter_by_client(current_user, rows)
        # G1: hide the internal client's invoices from non-Partners.
        if not partner:
            rows = [r for r in rows if not is_internal_client(r.get("client_id"), firm_id)]
        return {"unposted": rows, "count": len(rows)}
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_unposted: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e
_OPENING_DOCUMENT_POSTS_NOTHING = ("This invoice was carried over from the books the client kept before. It posts no journal entry by design: its "
                                   "receivable is already in the client's opening balance, and posting one would count it twice.")


#: How many stranded drafts are asked "what stands in the way of finishing this?" in one reading. Each question is several reads, and a
#: firm with more than this many stranded drafts has a different problem; the rest are listed unchecked and the answer says so.
POSTED_DRAFTS_CHECKED_AT_MOST = 25


def list_posted_drafts(*, client_id: Optional[str], current_user: dict):
    """Draft invoices that already have a live Sales entry in the ledger (POST-A-092): the other direction of `maintenance/unposted`.

    Since migration 577 an issue posts the entry and marks the invoice issued in one transaction, so an issue cannot leave this behind.
    An issue made before it could (a failure between its two statements), and an invoice edited and re-issued since, can. Such an
    invoice's revenue and output tax are in the ledger and the customer's balance while the invoice list, the receipts screen and
    GSTR-1 do not count it, and nothing else names the difference. Each row says which entry is behind the draft, and what, if
    anything, stands in the way of finishing it: issuing the draft again finishes it when the entry carries the very figures the draft
    does (the posting reuses the entry and the invoice is marked issued with it), and is refused in words when it does not.

    The match is the one the posting makes: the entry's source is this draft, or it is a live, unreversed Sales entry of the same client
    under the draft's number and date. Reads and writes nothing. The internal practice client's invoices are visible only to Partners (G1)."""
    if client_id:
        assert_client_access(current_user, client_id)
    firm_id = current_user.get("firm_id", "")
    try:
        from core.db_paging import fetch_all, fetch_all_in
        from core.supabase_client import get_supabase
        db = get_supabase()

        def _drafts():
            q = (db.table("client_sales_invoices").select("*").eq("firm_id", firm_id).eq("status", "draft").is_("deleted_at", "null"))
            return q.eq("client_id", client_id) if client_id else q

        drafts = fetch_all(_drafts, "id", label="posted_drafts.drafts")
        if not client_id:
            drafts = filter_by_client(current_user, drafts)
        if not is_partner(current_user):
            drafts = [d for d in drafts if not is_internal_client(d.get("client_id"), firm_id)]

        def _sales_entries():
            return (db.table("journal_entries").select("id,client_id,reference_no,entry_date,source_id")
                    .eq("firm_id", firm_id).eq("entry_type", "Sales").eq("is_reversed", False)
                    .is_("deleted_at", "null").is_("reversal_of", "null"))

        by_source = fetch_all_in(_sales_entries, "source_id", [d["id"] for d in drafts], "id", label="posted_drafts.by_source")
        by_number = fetch_all_in(_sales_entries, "reference_no", [d.get("invoice_no") for d in drafts if d.get("invoice_no")],
                                 "id", label="posted_drafts.by_number")
        entries = {e["id"]: e for e in [*by_source, *by_number]}.values()
        out = []
        for d in sorted(drafts, key=lambda r: (str(r.get("invoice_date") or ""), str(r.get("invoice_no") or ""), str(r.get("id")))):
            held = next((e for e in entries
                         if str(e.get("client_id")) == str(d.get("client_id")) and (
                             str(e.get("source_id") or "") == str(d["id"])
                             or (e.get("reference_no") == d.get("invoice_no")
                                 and str(e.get("entry_date"))[:10] == str(d.get("invoice_date"))[:10]))), None)
            if held is None:
                continue
            out.append({"invoice": d, "entry": held})
        rows = []
        for n, item in enumerate(out):
            d, held = item["invoice"], item["entry"]
            blockers = None
            if n < POSTED_DRAFTS_CHECKED_AT_MOST:
                blockers = [b.as_dict() for b in issue_readiness_service.blockers_for_sales_invoice(db, firm_id, d)]
            rows.append({
                "invoice_id": d["id"], "client_id": d.get("client_id"), "invoice_no": d.get("invoice_no"),
                "invoice_date": d.get("invoice_date"), "total_paise": d.get("total_paise"),
                "entry_id": held["id"], "entry_reference_no": held.get("reference_no"), "entry_date": held.get("entry_date"),
                # None is "not asked" (past the limit); an empty list is "nothing in the way": a screen must not read one as the other.
                "blockers": blockers,
            })
        checked = min(len(rows), POSTED_DRAFTS_CHECKED_AT_MOST)
        return {"drafts": rows, "count": len(rows), "checked": checked, "not_checked": len(rows) - checked}
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_posted_drafts: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


def _assert_repostable(inv: dict) -> None:
    """Only an ISSUED invoice that is not a carried-over opening document has an entry to repost (422 in words otherwise)."""
    if inv.get("status") != "issued":
        raise HTTPException(status_code=422, detail="Only issued invoices can be reposted")
    if opening_documents.carried_over(inv):
        raise HTTPException(status_code=422, detail=_OPENING_DOCUMENT_POSTS_NOTHING)


def repost_journal(*, invoice_id: str, current_user: dict):
    """Remediate an issued-but-unposted invoice by posting its journal.
    Idempotent: if a journal already exists it is reused (_create_journal de-dups
    by reference_no+date+client) and the link is set. Returns the journal id."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:
        from services.phase2_journal_service import phase2_journal_service
        firm_id = current_user.get("firm_id", "")

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        assert_partner_for_internal_id(inv.get("client_id"), current_user)
        _assert_repostable(inv)
        if inv.get("journal_entry_id"):
            return {"invoice_id": invoice_id, "journal_entry_id": inv["journal_entry_id"], "already_posted": True}

        # H3: reposting writes a dated journal — it must respect the FY lock exactly
        # like issue_invoice does (this path previously skipped the check).
        if inv.get("invoice_date"):
            period_validation_service.validate_posting_date(firm_id or "", inv["invoice_date"])

        try:
            journal_id = phase2_journal_service.journal_for_sales_invoice(
                inv, firm_id, inv.get("client_id", ""), created_by=current_user.get("id"))
        except journal_figures.EntryCannotBeReused as ve:
            raise HTTPException(status_code=409, detail=f"Cannot repost — {ve}") from ve
        except ValueError as ve:
            raise HTTPException(status_code=422, detail=f"Cannot repost — {ve} Seed the Chart of Accounts and retry.") from ve
        if not journal_id:
            raise HTTPException(status_code=500, detail="Cannot repost — journal posting failed. Retry after setup.")

        update_header(
            db, "client_sales_invoices", invoice_id, {"journal_entry_id": journal_id},
            firm_id=firm_id, client_id=inv.get("client_id"), actor=current_user,
            before={"journal_entry_id": inv.get("journal_entry_id")})
        log_event(firm_id, "sales_invoice", invoice_id, "repost_journal",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data={"journal_entry_id": journal_id})
        return {"invoice_id": invoice_id, "journal_entry_id": journal_id, "already_posted": False}
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("repost_journal: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e
