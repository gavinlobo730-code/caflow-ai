"""
Manual Journal service (Phase 0.5 hardening).

Production manual journals post through the SAME posting kernel as every other
accounting workflow — phase2_journal_service._create_journal — so there is no
alternative posting path. Double-entry balance, the journal_entries CHECK
constraint, and FY-lock validation all apply identically.

Capabilities:
  * unlimited balanced lines (validated by the model + re-checked here + asserted
    by the kernel),
  * draft (off-books) or posted (to the ledger) status,
  * narration + per-line narration,
  * attachments (supporting documents) persisted on the entry,
  * audit trail (the router emits log_event; posting/approval go through
    journal_posting_service which audits too),
  * approval-ready: a draft is later posted via journal_posting_service.post_draft
    (accounting.approve), and any posted manual journal can be reversed via the
    shared reversal endpoint.

Integer paise only; firm-scoped; never auto-submits anything externally.
"""
from __future__ import annotations

import uuid
import logging
from typing import Optional

from fastapi import HTTPException

from domain.accounting import journal_source as JS
from domain.accounting import line_order

from services.phase2_journal_service import phase2_journal_service
from services import journal_party_service, period_lock_service
from services.period_validation_service import period_validation_service
from domain.money_sentence import rupee_text

_logger = logging.getLogger("caflow.manual_journal")

# Identifies entries created through the manual-journal workflow (vs auto-posted
# invoices/receipts/bank/etc.) for the approval queue and audit.
MANUAL_SOURCE = "manual"


def _is_manual(entry: dict) -> bool:
    """Whether this entry was typed by a person rather than posted by a
    document. NULL counts as NOT manual — the sales-invoice journal carries no
    source_type at all (phase2_journal_service._create_journal passes none on
    that path), so a blocklist of known source types would have let exactly the
    entry this guard exists for straight through."""
    return (entry.get("source_type") or "") == MANUAL_SOURCE


#: Why an entry of the client's old books is not changed on its own: the customer or supplier it moved is kept beside it, and a statement reads that.
OLD_BOOKS_ENTRY = ("This entry is a voucher brought in from the client's old books as it stood there. Pass a journal of your own for a correction, or undo "
                   "the import that brought it in.")


def _not_manual_message(entry: dict) -> str:
    """Migration 338's sentence, so the screen and the database say the same
    thing whichever of them refuses first.

    The document is named in WORDS now — "a sales invoice", not "a
    sales_invoice" — because every posting path stamps a source since the
    journal_source sweep, and echoing a column value at a CA was only ever
    tolerable while most entries had none to echo. `label_for` still falls back
    to "source document" for an entry posted before its path stamped one."""
    if entry.get("source_type") == JS.CARRIED_OVER_VOUCHER:
        return OLD_BOOKS_ENTRY
    label = JS.label_for(entry.get("source_type"))
    return (f"This entry was posted automatically from {'an' if label[0].lower() in 'aeio' else 'a'} {label}. "
            "Correct the document itself — editing its journal would leave the "
            "document and the ledger saying different things.")

ALLOWED_ENTRY_TYPES = {
    "Journal", "Contra", "Payment", "Receipt", "Sales", "Purchase", "Opening",
}


def _cost_centre(db, firm_id: str, client_id: str, centre_id):
    """The client's own cost centre, or None — never somebody else's.

    ONE resolver for both write paths (ACC-13). `cost_centre_service.resolve`
    is the rule; this turns its refusal into the 422 the CA reads, because a
    value naming another client's department is the exact failure the check
    exists to prevent and it is invisible until somebody reads a report. The
    database refuses it again — migration 418 extended migration 360's
    statement-level trigger, since the column carries only a GLOBAL FK — and
    this is the sentence rather than the SQLSTATE.
    """
    from services import cost_centre_service
    try:
        return cost_centre_service.resolve(db, firm_id, client_id, centre_id)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


class ManualJournalService:
    """Create manual journal entries via the single posting kernel."""

    def create(self, db, firm_id: str, data: dict, actor_id: Optional[str] = None) -> dict:
        """Create a manual journal (draft or posted) through _create_journal.

        Args:
            db:       Supabase client (production).
            firm_id:  Tenant firm id.
            data:     {client_id, entry_date, reference_no?, narration?, entry_type?,
                       status?, attachments?, lines:[{account_id,debit_paise,credit_paise,narration?}]}
            actor_id: INTERNAL users.id (journal_entries.created_by FKs to users.id),
                      never the Supabase auth id.

        Returns a summary of the created entry. Raises HTTPException(422) on invalid
        input and HTTPException(422) (via period validation) on a locked FY.
        """
        client_id = data.get("client_id")
        entry_date = data.get("entry_date")
        if not client_id or not entry_date:
            raise HTTPException(status_code=422, detail="client_id and entry_date are required.")

        entry_type = data.get("entry_type") or "Journal"
        if entry_type not in ALLOWED_ENTRY_TYPES:
            raise HTTPException(status_code=422, detail=f"Invalid entry_type '{entry_type}'.")

        status = (data.get("status") or "draft").lower()
        if status not in ("draft", "posted"):
            raise HTTPException(status_code=422, detail="status must be 'draft' or 'posted'.")
        is_posted = status == "posted"

        lines = data.get("lines") or []
        if len(lines) < 2:
            raise HTTPException(status_code=422, detail="A journal entry must have at least 2 lines.")
        total_debit = sum(int(l.get("debit_paise") or 0) for l in lines)
        total_credit = sum(int(l.get("credit_paise") or 0) for l in lines)
        if total_debit == 0:
            raise HTTPException(status_code=422, detail="A journal entry cannot be empty (zero value).")
        if total_debit != total_credit:
            raise HTTPException(
                status_code=422,
                detail=f"Unbalanced entry: debit {rupee_text(total_debit)} != credit {rupee_text(total_credit)}.",
            )

        # FY lock only bites when the entry actually goes onto the books now. A draft
        # is validated later, when it is approved/posted (journal_posting_service).
        if is_posted:
            period_validation_service.validate_posting_date(firm_id, entry_date)
            # ...and the FILED-RETURN lock, which is the asymmetry ACC-12 leads
            # with: editing a June journal after June's GSTR-3B was filed is
            # refused by migration 266, and creating one was not. A manual
            # journal is the free-form path — it can credit GST Output Payable
            # or debit an ITC ledger directly — so it is exactly the posting a
            # filed return has to stop, and the one the kernel's closure check
            # deliberately does not cover (a receipt or a bank entry cannot
            # change what a GSTR-1 reported; a manual journal can).
            #
            # `assert_open` also asks the two closures, so this is not a second
            # question: it is the same one, asked with the branch this path
            # needs and the kernel's does not.
            period_lock_service.assert_open(db, firm_id, client_id, entry_date)

        # A stable, unique reference keeps the kernel's dedup (ref+date+client) from
        # ever collapsing two distinct manual journals that share a blank reference.
        reference_no = data.get("reference_no") or f"MJ-{uuid.uuid4().hex[:8].upper()}"

        kernel_lines = [{
            "account_id": l["account_id"],
            "debit_paise": int(l.get("debit_paise") or 0),
            "credit_paise": int(l.get("credit_paise") or 0),
            "narration": l.get("narration") or "",
            # ACC-13. Resolved HERE rather than in the kernel: the kernel is
            # the one posting path for twenty-six document types and does not
            # know which of them a client tags, and refusing a centre inside it
            # would turn a typo on one screen into a 500 on every posting. The
            # DATABASE still refuses it (migration 418's trigger), so the
            # kernel needs no branch to be safe.
            "cost_centre_id": _cost_centre(db, firm_id, client_id,
                                           l.get("cost_centre_id")),
            "customer_id": who["customer_id"],
            "vendor_id": who["vendor_id"],
            "settles_invoice_id": who["settles_invoice_id"],
            "settles_bill_id": who["settles_bill_id"],
        } for l, who in zip(lines, journal_party_service.names_for(db, firm_id, client_id, lines), strict=True)]

        try:
            entry_id = phase2_journal_service._create_journal(
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=entry_date,
                reference_no=reference_no,
                narration=data.get("narration") or "",
                entry_type=entry_type,
                lines=kernel_lines,
                is_posted=is_posted,
                source_type=MANUAL_SOURCE,
                created_by=actor_id,
                attachments=data.get("attachments") or [],
            )
        except Exception as e:
            # What a named document has left is asked inside the posting's own transaction (migration 983), so its refusal arrives from there.
            if (said := journal_party_service.refused(e)) is not None:
                raise said from e
            raise

        return {
            "id": entry_id,
            "client_id": client_id,
            "entry_date": entry_date,
            "reference_no": reference_no,
            "narration": data.get("narration") or "",
            "entry_type": entry_type,
            "is_posted": is_posted,
            "status": "posted" if is_posted else "draft",
            "source_type": MANUAL_SOURCE,
            "attachments": data.get("attachments") or [],
            "total_debit_paise": total_debit,
            "total_credit_paise": total_credit,
            "line_count": len(kernel_lines),
        }


    # ── read one ─────────────────────────────────────────────────────────────

    def get(self, db, firm_id: str, entry_id: str) -> dict:
        """One entry with its lines, plus whether it may still be edited.

        `lock_reason` is the whole point of returning more than the row: the
        editor has to know BEFORE the CA types anything whether this period is
        still open, and "why not" is more use than "no". It is resolved by the
        same database function the write path enforces with, so the screen and
        the ledger cannot disagree about what is editable.
        """
        rows = (db.table("journal_entries")
                .select("id, client_id, entry_date, reference_no, voucher_no, narration, entry_type, "
                        "is_posted, is_reversed, source_type, created_at, attachments, "
                        "lines:journal_lines(id, account_id, debit_paise, credit_paise, "
                        "narration, line_order, created_at, cost_centre_id, customer_id, vendor_id, settles_invoice_id, settles_bill_id, "
                        "account:chart_of_accounts(account_name, account_code))")
                .eq("id", entry_id).eq("firm_id", firm_id)
                .is_("deleted_at", None).limit(1).execute().data) or []
        if not rows:
            raise HTTPException(status_code=404, detail="Journal entry not found.")
        entry = rows[0]

        # ACC-16 — the voucher's own order, or the conventional one derived for
        # a line written before migration 384. PostgREST cannot express "debits
        # before credits" as an ORDER BY (no expression ordering, no boolean
        # column), so the sort happens here, in the one rule both sides share.
        lines = line_order.in_display_order(entry.get("lines") or [])
        # The account is embedded as a nested object (one query, not a second
        # round trip) — flattened here so the response stays the same flat line
        # shape every other field already has, rather than a screen that reads
        # `line.account_name` having to know one field is nested and the rest
        # are not. `account_id` carries a NOT NULL FK to chart_of_accounts, so
        # the embed is always present; `.pop(..., None) or {}` still renders
        # the line with both names absent rather than raising if it ever is not
        # (apex-sales-purchases-01 — this is what let the six document-view
        # drawers' journal drill-through show an account name instead of a raw
        # account_id, once they read this endpoint instead of the mock-backed
        # journal LIST route).
        for ln in lines:
            acc = ln.pop("account", None) or {}
            ln["account_name"] = acc.get("account_name")
            ln["account_code"] = acc.get("account_code")
        journal_party_service.with_what_they_name(db, firm_id, str(entry.get("client_id") or ""), lines)
        entry["lines"] = lines
        entry["total_debit_paise"] = sum(int(l.get("debit_paise") or 0) for l in lines)
        entry["total_credit_paise"] = sum(int(l.get("credit_paise") or 0) for l in lines)
        entry["status"] = "posted" if entry.get("is_posted") else "draft"
        entry["lock_reason"] = self._lock_reason(
            db, firm_id, entry.get("client_id"), entry.get("entry_date"))
        # `editable` is what the editor reads before the CA types anything, so
        # it carries the same three limits the write path enforces — including
        # the manual-only one, which it did not until migration 338.
        entry["editable"] = (entry["lock_reason"] is None
                             and not entry.get("is_reversed")
                             and _is_manual(entry))
        return entry

    def _lock_reason(self, db, firm_id: str, client_id: Optional[str],
                     entry_date: Optional[str]) -> Optional[str]:
        if not client_id or not entry_date:
            return None
        try:
            res = db.rpc("journal_period_lock_reason", {
                "p_firm": firm_id, "p_client": client_id, "p_date": entry_date,
            }).execute()
        except Exception as e:
            # Fail CLOSED. If we cannot establish that the period is open, we do
            # not get to assume it is — an edit wrongly allowed into a filed
            # period is not recoverable from the UI.
            _logger.warning("journal_period_lock_reason unavailable (%s) — treating as locked", e)
            return "Could not confirm this period is open for editing. Try again."
        return res.data or None

    # ── edit ─────────────────────────────────────────────────────────────────

    def update(self, db, firm_id: str, entry_id: str, data: dict,
               actor_id: Optional[str] = None) -> dict:
        """Correct an entry, posted or draft.

        WHY A POSTED ENTRY MAY BE EDITED AT ALL
            The proviso to Rule 3(1) of the Companies (Accounts) Rules 2014
            requires an edit log of each change made in books of account — which
            presumes changes happen. Nothing in the Companies Act or the IT Act
            forbids correcting a posted entry; what ends the right is the CA
            locking the year or a return being filed for the period. See
            migration 266 for the full reasoning.

        DRAFTS take the ordinary path: nothing is on the books yet, so the rows
        are rewritten directly and the immutability triggers never fire.

        POSTED entries go through edit_posted_journal, which is the only thing
        allowed to move them. It re-checks the period, enforces Dr = Cr in
        integer paise, rewrites the lines, rebuilds the reporting passbook for
        the client and asserts no drift — atomically, so a failure anywhere
        leaves the ledger exactly as it was. Doing any of that here in Python
        would be several statements with no transaction around them, which is
        how the passbook drifted the last time.
        """
        entry = self.get(db, firm_id, entry_id)

        # MANUAL ONLY — the gate migration 275 gave the discard path and 338
        # gives this one. An auto-posted journal is corrected by correcting its
        # DOCUMENT: rewriting the entry alone leaves the GL saying one thing and
        # client_sales_invoices another, and since GSTR-1 is built from the
        # invoice rows and the trial balance from the GL, the return and the
        # books stop agreeing with nothing recording why.
        #
        # Checked in the database as well, which is what makes it a rule rather
        # than a convention. It is repeated here so the CA gets the sentence
        # instead of a SQLSTATE, and so a DRAFT auto-posted entry — which never
        # reaches the RPC — is refused too.
        if not _is_manual(entry):
            raise HTTPException(status_code=422, detail=_not_manual_message(entry))

        if entry.get("is_reversed"):
            raise HTTPException(
                status_code=422,
                detail="This entry has been reversed and can no longer be edited.")
        if entry["lock_reason"]:
            raise HTTPException(status_code=422, detail=entry["lock_reason"])

        lines = data.get("lines")
        if lines is not None:
            if len(lines) < 2:
                raise HTTPException(status_code=422, detail="A journal entry must have at least 2 lines.")
            total_debit = sum(int(l.get("debit_paise") or 0) for l in lines)
            total_credit = sum(int(l.get("credit_paise") or 0) for l in lines)
            if total_debit == 0:
                raise HTTPException(status_code=422, detail="A journal entry cannot be empty (zero value).")
            if total_debit != total_credit:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unbalanced entry: debit {rupee_text(total_debit)} != credit {rupee_text(total_credit)}.")
        else:
            total_debit = entry["total_debit_paise"]
            total_credit = entry["total_credit_paise"]

        new_date = data.get("entry_date") or entry["entry_date"]
        # Moving an entry INTO a locked period is as much a change to that
        # period as editing one already there. The RPC checks this too; checking
        # here as well gives the CA the reason rather than a database error.
        if new_date != entry["entry_date"]:
            moved_into = self._lock_reason(db, firm_id, entry["client_id"], new_date)
            if moved_into:
                raise HTTPException(status_code=422, detail=moved_into)

        # SUPPORTING DOCUMENTS ARE A DRAFT-ONLY EDIT, AND IT SAYS SO (ACC-25).
        #
        # `prevent_posted_journal_modification` (last defined in migration 274)
        # lets a posted entry's HEADER change only inside
        # `journal_edit_in_progress()`, and the one thing that sets that flag is
        # `edit_posted_journal` — which rewrites LINES and carries no
        # attachments parameter. So a posted entry cannot gain a document
        # without replacing that function, which is the posting kernel's own
        # edit path and an owner decision rather than a convenience.
        #
        # Refused rather than ignored. Silently discarding what the CA typed is
        # the defect this half of ACC-25 exists to fix, and doing it here would
        # reproduce it one layer down.
        if "attachments" in data and entry.get("is_posted"):
            raise HTTPException(
                status_code=422,
                detail="A posted entry's supporting documents cannot be "
                       "changed here. The ledger allows a posted entry to be "
                       "corrected only through the edit path, which rewrites "
                       "its lines and does not carry documents. Attach the "
                       "document to the reversal, or record it against the "
                       "source document instead.")

        if entry.get("is_posted"):
            if lines is None:
                raise HTTPException(
                    status_code=422,
                    detail="Editing a posted entry must send its full set of lines.")
            named = journal_party_service.names_for(db, firm_id, entry["client_id"], lines)
            period_validation_service.validate_posting_date(firm_id, new_date)
            try:
                db.rpc("edit_posted_journal", {
                    "p_firm": firm_id,
                    "p_client": entry["client_id"],
                    "p_entry_id": entry_id,
                    # ⚠️ FIVE KEYS, NOT FOUR. `edit_posted_journal` REPLACES
                    # every line — "replace rather than reconcile" — so a key
                    # missing here is a value ERASED on the first correction,
                    # silently. Migration 384 recorded four and said an
                    # override branch would be dead code; migration 418's
                    # cost_centre_id is the fifth, and the departmental P&L
                    # would simply have shown less. Migration 983's four names
                    # are the sixth to the ninth: what the old lines settled is
                    # given back when they go, so a name lost here reopens the
                    # invoice.
                    "p_lines": [{
                        "account_id": l["account_id"],
                        "debit_paise": int(l.get("debit_paise") or 0),
                        "credit_paise": int(l.get("credit_paise") or 0),
                        "narration": l.get("narration") or "",
                        "cost_centre_id": _cost_centre(
                            db, firm_id, entry["client_id"], l.get("cost_centre_id")),
                        "customer_id": who["customer_id"],
                        "vendor_id": who["vendor_id"],
                        "settles_invoice_id": who["settles_invoice_id"],
                        "settles_bill_id": who["settles_bill_id"],
                    } for l, who in zip(lines, named, strict=True)],
                    "p_narration": data.get("narration"),
                    "p_reference_no": data.get("reference_no"),
                    "p_entry_date": new_date,
                    "p_actor": actor_id,
                }).execute()
            except HTTPException:
                raise
            except Exception as e:
                # The RPC raises for a locked period, an unbalanced entry and
                # passbook drift alike. Its message is written for the CA, so it
                # is surfaced rather than replaced with something vaguer.
                _logger.exception("edit_posted_journal failed for %s", entry_id)
                from core.exceptions import postgres_message
                raise (journal_party_service.refused(e) or HTTPException(status_code=422, detail=postgres_message(e))) from e
        else:
            header = {k: v for k, v in {
                "entry_date": data.get("entry_date"),
                "narration": data.get("narration"),
                "reference_no": data.get("reference_no"),
                "entry_type": data.get("entry_type"),
                # ACC-25. An EMPTY LIST survives this filter and is meant to:
                # it is the CA removing the documents, which is a different
                # answer from not mentioning them.
                "attachments": data.get("attachments"),
            }.items() if v is not None}
            if header.get("entry_type") and header["entry_type"] not in ALLOWED_ENTRY_TYPES:
                raise HTTPException(status_code=422, detail=f"Invalid entry_type '{header['entry_type']}'.")
            if header:
                db.table("journal_entries").update(header).eq("id", entry_id).eq("firm_id", firm_id).execute()
            if lines is not None:
                named = journal_party_service.names_for(db, firm_id, entry["client_id"], lines)
                db.table("journal_lines").delete().eq("journal_entry_id", entry_id).execute()
                # `line_order` is the position in the array the CA saved, the
                # same thing post_journal_atomic's WITH ORDINALITY records on
                # the create path (migration 384). Written here because this
                # path does its own INSERT and does not go through the RPC —
                # without it an EDITED voucher would fall back to the derived
                # order while the one beside it kept the order it was typed in.
                db.table("journal_lines").insert([{
                    "journal_entry_id": entry_id,
                    "account_id": l["account_id"],
                    "debit_paise": int(l.get("debit_paise") or 0),
                    "credit_paise": int(l.get("credit_paise") or 0),
                    "narration": l.get("narration") or "",
                    "line_order": i,
                    # Same reason as line_order above: this path does its own
                    # INSERT and does not reach the RPC, so a draft edited here
                    # would lose its allocation while the posted one beside it
                    # kept the one the CA chose (ACC-13, migration 418).
                    "cost_centre_id": _cost_centre(
                        db, firm_id, entry["client_id"], l.get("cost_centre_id")),
                    "customer_id": who["customer_id"],
                    "vendor_id": who["vendor_id"],
                    "settles_invoice_id": who["settles_invoice_id"],
                    "settles_bill_id": who["settles_bill_id"],
                } for i, (l, who) in enumerate(zip(lines, named, strict=True))]).execute()

        return self.get(db, firm_id, entry_id)


manual_journal_service = ManualJournalService()
