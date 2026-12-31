"""Who may reach a bank account, a statement, a line or a reconciliation, and which client it belongs to."""

from fastapi import HTTPException
from typing import Optional
from core.authz import assert_client_access, filter_by_client
from core.db_provider import privileged_for


def _scope_rows(current_user: dict, client_id: Optional[str], rows: list) -> list:
    """M2 assignment scoping for the "all clients" list endpoints below: when a
    specific client is requested the caller must actually be allowed to see it
    (assert_client_access); when no client is specified (firm-wide view), narrow
    the result set to the caller's assigned clients instead of returning every
    client in the firm's banking data to an Executive/Reviewer who isn't
    assigned to all of them."""
    if client_id:
        assert_client_access(current_user, client_id)
        return rows
    return filter_by_client(current_user, rows)


def _assert_row_scope(db, current_user: dict, table: str, row_id: str, label: str) -> str:
    """M2 assignment scoping for the endpoints below that are addressed by ROW ID.

    `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
    Manager, Executive or Reviewer sees only the clients in
    `user_client_assignments`. Endpoints that take a `client_id` parameter
    enforce that with `assert_client_access` / `_scope_rows`. Endpoints addressed
    by a row id have no `client_id` in the request, so they used to check
    `firm_id` and stop — which let a transaction or reconciliation id belonging
    to another manager's client straight through, on reads AND on writes
    (`/post` writes a journal into that client's books).

    The row id is the only thing standing between the two, and ids leak: they
    appear in URLs, in exports, in support threads. Firm scoping is not the same
    control as assignment scoping and cannot substitute for it.

    404 for both "no such row" and "not your client" — existence is not
    disclosed, matching `assert_client_access`'s own choice.

    Returns the row's client_id so a caller that needs it does not re-read.
    """
    rows = (privileged_for(db).table(table).select("client_id")
            .eq("id", row_id).eq("firm_id", current_user["firm_id"])
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail=f"{label} not found.")
    assert_client_access(current_user, rows[0].get("client_id"), detail=f"{label} not found.")
    return rows[0].get("client_id")


def _assert_bank_account_scope(db, current_user: dict, bank_account_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_accounts", bank_account_id, "Bank account")


def _assert_txn_scope(db, current_user: dict, txn_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_transactions", txn_id, "Bank transaction")


def _assert_statement_scope(db, current_user: dict, statement_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_statements", statement_id, "Statement")


def _assert_recon_scope(db, current_user: dict, recon_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_reconciliations", recon_id, "Reconciliation")


def _assert_txn_batch_scope(db, current_user: dict, txn_ids: list) -> None:
    """Same rule for the batch endpoints, which name their rows in the BODY.

    These were missed by the first sweep because it looked for `{…_id}` in the
    path, and a list of ids in a JSON body matches nothing in a path. Found by
    tests/test_router_client_scope.py, which walks the registered routes rather
    than pattern-matching their URLs.

    Every DISTINCT client in the batch is checked BEFORE any row is touched.
    Per-row checking would let the rows before the first refusal land — and a
    batch endpoint is exactly where one foreign id would be slipped in among
    fifty legitimate ones. One read for the whole batch, not one per row.
    """
    ids = [i for i in (txn_ids or []) if i]
    if not ids:
        return
    rows = (privileged_for(db).table("bank_transactions").select("client_id")
            .in_("id", ids).eq("firm_id", current_user["firm_id"])
            .execute().data) or []
    for client_id in sorted({r.get("client_id") for r in rows if r.get("client_id")}):
        assert_client_access(current_user, client_id)
