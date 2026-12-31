"""A period agreed with the bank statement: opened, ticked, certified, reopened and printed."""

from fastapi.responses import Response
from typing import Optional
from core.authz import assert_client_access, effective_client_ids
from services import personal_data_access
from models.banking import ReconciliationCreateIn, ReconciliationUpdateIn, ReconciliationAdjustmentIn, ReconcileItemsIn, ReconciliationReopenIn
from services.bank_reconciliation_service import bank_reconciliation_service
from core import db_provider
from services.banking import bank_scope

_db = db_provider.request_db


# ─── Reconciliation Engine (B.4) ──────────────────────────────────────────────

def create_reconciliation(*, data: ReconciliationCreateIn, current_user: dict):
    """Open a reconciliation session for a bank account + statement period (B.4.1)."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    return bank_reconciliation_service.create_session(
        db, current_user["firm_id"], data.client_id, data.bank_account_id,
        data.statement_start_date, data.statement_end_date,
        opening_balance_paise=data.opening_balance_paise,
        closing_balance_paise=data.closing_balance_paise,
        actor_id=current_user.get("auth_user_id"))


def list_reconciliations(*, client_id: Optional[str], bank_account_id: Optional[str], current_user: dict):
    db = _db()
    rows = bank_reconciliation_service.list_sessions(db, current_user["firm_id"], client_id, bank_account_id,
                                                     allowed_client_ids=effective_client_ids(current_user))
    return bank_scope._scope_rows(current_user, client_id, rows)


# NOTE: must be declared BEFORE /reconciliations/{recon_id} — FastAPI matches in
# declaration order, and the parameterised route would otherwise swallow this
# path and try to look up a session called "opening-suggestion".
def reconciliation_opening_suggestion(*, client_id: str, bank_account_id: str, current_user: dict):
    """Where a new reconciliation for this account should start (B.4.1).

    Returns the closing balance the last completed reconciliation tied out to,
    plus whether the books still agree with it — the beginning-balance mismatch
    check. Read-only; opens nothing.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    return bank_reconciliation_service.opening_suggestion(
        db, current_user["firm_id"], client_id, bank_account_id)


def get_reconciliation(*, recon_id: str, current_user: dict):
    """Session header + live tie-out summary + counts."""
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.get_session(
        db, current_user["firm_id"], recon_id)


def update_reconciliation(*, recon_id: str, data: ReconciliationUpdateIn, current_user: dict):
    """Adjust the opening/closing balance (rejected once completed).

    The documented adjustment is NOT settable here — see
    PUT /reconciliations/{id}/adjustment, which is Manager+ and needs a reason.
    A body still carrying `adjustments_paise` is rejected by the model rather
    than ignored: silently dropping it would show the CA a figure that never
    landed.
    """
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.update_session(
        db, current_user["firm_id"], recon_id, data.model_dump(exclude_none=True),
        actor_id=current_user.get("auth_user_id"))


def reconciliation_statement(*, recon_id: str, current_user: dict):
    """The two-sided Bank Reconciliation Statement (BANK-04).

        Balance as per Cash Book
          add  cheques issued but not yet presented
          less cheques/deposits banked but not yet credited
          add  amounts credited by the bank, not yet in the books
          less amounts debited by the bank, not yet in the books
          = Balance as per Pass Book

    Distinct from /report, which is the tie-out: every row THERE is a statement
    line, and that is the right shape for the WORK of reconciling. This is the
    DOCUMENT, and it reads the book side too — which nothing in this module did
    before, so a cheque issued and entered but not presented had no row anywhere
    in the product.

    Computed by public.bank_reconciling_items (migration 356) where there is a
    database, and by domain/banking/brs.py for the tests' in-memory databases, held identical by
    tests/test_brs_sql_parity_pg.py.
    """
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.brs(
        db, current_user["firm_id"], recon_id)


def set_reconciliation_adjustment(*, recon_id: str, data: ReconciliationAdjustmentIn, current_user: dict):
    """Record — or clear — the documented difference the reconciled lines do not
    explain. MANAGER+ , and a reason is mandatory for any non-zero figure.

    WHY IT HAS ITS OWN ROUTE AND ITS OWN TIER (BANK-05)

    This is the one figure in the module that can force a period to tie out, and
    completing a period freezes a snapshot that is rendered as a certified "Bank
    Reconciliation Statement". It used to ride on the generic PATCH under
    rbac("banking", "write") as a bare integer: no reason, no audit row, nothing
    printed on the document. An Executive who could not find a ₹47,300
    difference could type it in and complete the period, and nobody reading the
    PDF afterwards could tell what the ₹47,300 was.

    rbac("banking", "approve") is the Manager tier core/permissions.py has
    defined for signing off a reconciliation since it was written, and which no
    router referenced at all until this one. The reason, the author, the audit
    row, the timeline warning and the line on the PDF are in
    bank_reconciliation_service.set_adjustment; migration 355 backs the pairing
    with a CHECK so no other write path can leave a plug unexplained.
    """
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.set_adjustment(
        db, current_user["firm_id"], recon_id, data.adjustments_paise, data.reason,
        actor_id=current_user.get("auth_user_id"),
        # public.users.id — the column FKs users(id), not the auth id (CLAUDE.md).
        actor_internal_id=current_user.get("id"))


# `GET /reconciliations/{recon_id}/items` WAS DELETED HERE (25-09-2026, D21's
# shape). It was byte-identical to `/reconciliations/{recon_id}/report` below —
# the same `_assert_recon_scope`, the same
# `bank_reconciliation_service.report(db, firm_id, recon_id)`, the same payload
# — and the Reconcile screen calls `/report`. Two read paths for one fact is
# what this codebase refuses everywhere else, and the one nobody could reach is
# the one with no users to break. Its mock branch differed (it answered three
# empty lists where `/report` answers a reconciliation stub), which is the only
# way the two could ever have disagreed, and is a reason to remove it rather
# than a reason to keep it.
def reconcile_items(*, recon_id: str, data: ReconcileItemsIn, current_user: dict):
    """Manually reconcile posted transactions — explicit human confirmation (B.4.2).
    No automatic reconciliation."""
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.reconcile(
        db, current_user["firm_id"], recon_id, data.transaction_ids,
        actor_id=current_user.get("auth_user_id"))


def unreconcile_items(*, recon_id: str, data: ReconcileItemsIn, current_user: dict):
    """Manually unreconcile transactions (B.4.2)."""
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.unreconcile(
        db, current_user["firm_id"], recon_id, data.transaction_ids,
        actor_id=current_user.get("auth_user_id"))


def complete_reconciliation(*, recon_id: str, current_user: dict):
    """Finalize the reconciliation. Allowed only when the balance ties out; the
    session becomes immutable afterwards (B.4.1/B.4.3)."""
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.complete(
        db, current_user["firm_id"], recon_id, actor_id=current_user.get("auth_user_id"))


def preview_reconciliation(*, recon_id: str, data: ReconcileItemsIn, current_user: dict):
    """The tie-out as if these transactions were also reconciled (B.4 / 2.4).

    READ-ONLY — nothing is reconciled. Computed by the same tie-out the real
    reconcile uses, so the preview can never disagree with the result.
    """
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.preview(
        db, current_user["firm_id"], recon_id, data.transaction_ids)


def reconciliation_history(*, recon_id: str, current_user: dict):
    """Every certification this session has carried, newest first (B.4 / 2.7).

    A session completed, reopened and completed again froze a snapshot each
    time; only the current one lives on `snapshot`, the rest in reopen_history.
    """
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.history(
        db, current_user["firm_id"], recon_id)


def reconciliation_report_pdf(*, recon_id: str, current_user: dict):
    """The reconciliation statement as a PDF (B.4 / 2.6).

    For a COMPLETED session this serves the FROZEN snapshot — the figures the CA
    certified. A PDF that recomputed live would be a different document from the
    one that was signed off.
    """
    db = _db()
    recon_client = bank_scope._assert_recon_scope(db, current_user, recon_id)
    from services.bank_reconciliation_pdf_service import get_reconciliation_pdf
    pdf_bytes, filename = get_reconciliation_pdf(db, current_user["firm_id"], recon_id)
    # Who took the bank's lines away is kept (POST-B-008): recorded before the file leaves, or the file is not sent.
    personal_data_access.record(current_user, kind="bank", what="a bank reconciliation statement (PDF)",
                                route="/api/banking/reconciliations/{recon_id}/report.pdf", client_id=recon_client,
                                record_type="bank_reconciliation", record_id=recon_id)
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def reopen_reconciliation(*, recon_id: str, data: ReconciliationReopenIn, current_user: dict):
    """Undo a completion so a certified period can be corrected.

    PARTNER ONLY — rbac("accounting", "approve") is the same gate as posting a
    journal and setting a year lock, which is the right company for undoing a
    signed-off reconciliation. A substantive reason is required, the action is
    audit-logged and put on the client timeline, and the frozen snapshot is
    preserved in reopen_history rather than overwritten.
    """
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.reopen(
        db, current_user["firm_id"], recon_id, data.reason,
        actor_id=current_user.get("auth_user_id"))


def reconciliation_report(*, recon_id: str, current_user: dict):
    """Full backend-driven reconciliation report (B.4.4)."""
    db = _db()
    bank_scope._assert_recon_scope(db, current_user, recon_id)
    return bank_reconciliation_service.report(
        db, current_user["firm_id"], recon_id)


def reconciliation_report_csv(*, recon_id: str, current_user: dict):
    """CSV export of the reconciliation report (B.4.4). Returns a file download."""
    db = _db()
    csv_text = ""
    recon_client = bank_scope._assert_recon_scope(db, current_user, recon_id)
    csv_text = bank_reconciliation_service.report_csv(
        db, current_user["firm_id"], recon_id)
    personal_data_access.record(current_user, kind="bank", what="a bank reconciliation statement (CSV)",
                                route="/api/banking/reconciliations/{recon_id}/report.csv", client_id=recon_client,
                                record_type="bank_reconciliation", record_id=recon_id)
    return Response(
        content=csv_text, media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="reconciliation-{recon_id}.csv"'})
