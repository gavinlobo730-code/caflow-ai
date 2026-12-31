"""Who may reach a sales invoice, and which client it belongs to."""

from typing import Optional
from fastapi import HTTPException
from core.authz import assert_client_access


# ---------------------------------------------------------------------------
# Client-assignment scope (M2)
# ---------------------------------------------------------------------------
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router enforced none of it — it did not import
# core.authz at all — so every endpoint here was firm-scoped and nothing more:
#
#   * `GET /?client_id=…` and `/outstanding` listed ANY client's invoices in the
#     firm to any authenticated member of it. No id-guessing needed.
#   * `POST /` created an invoice in any client's books.
#   * The `/{invoice_id}` endpoints accepted an id from any client, including
#     `/issue` and `/cancel`, which post and reverse real journals.
#
# Two entry points, because there are two ways an endpoint names its client:
# directly (a parameter, checked before anything else runs) or indirectly (an
# invoice id, which must be resolved to its client first).
def _invoice_owner(current_user: dict, invoice_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this invoice, firm-scoped.

    Returns a pair rather than just the id because "no such invoice" and "an
    invoice whose client_id came back empty" are different answers and must not
    collapse into one. `client_sales_invoices.client_id` is NOT NULL (migration
    050), so the second case means a projection that did not select the column,
    not a real orphan — and `assert_client_access(user, None)` treats it as a
    firm-level resource, which is the right reading of "no client to scope to".

    Deliberately does NOT filter `deleted_at` — resolving the owner of a
    soft-deleted invoice is still the right answer to "may this caller act on
    it"; whether the row is actionable stays each handler's own decision.
    """
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("client_sales_invoices").select("client_id")
            .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id"))
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_invoice_scope(current_user: dict, invoice_id: str) -> Optional[str]:
    """404 unless the caller may act on this invoice's client.

    404 rather than 403, and the same 404 as "no such invoice" — otherwise the
    status code becomes an oracle for which invoice ids are real.
    """
    found, client_id = _invoice_owner(current_user, invoice_id)
    if not found:
        # A missing row means "nothing to scope", not "denied": each handler still
        # raises its own 404.
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
    assert_client_access(current_user, client_id, detail=f"Invoice {invoice_id} not found")
    return client_id


def _assert_batch_scope(current_user: dict, client_ids) -> None:
    """Every DISTINCT client in a bulk payload, checked before ANY row is written.

    Per-row checking would let the rows before the first refusal land, so a
    mixed batch would be half-applied — and a bulk endpoint is exactly where
    someone would slip one foreign client_id in among fifty of their own.
    """
    for client_id in sorted({c for c in client_ids if c}):
        assert_client_access(current_user, client_id)
