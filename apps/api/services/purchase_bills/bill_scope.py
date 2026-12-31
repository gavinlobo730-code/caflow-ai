"""Who may reach a purchase bill, and which client it belongs to."""

from typing import Optional
from fastapi import HTTPException
from core.authz import assert_client_access


# ── Client-assignment scope (M2) ───────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router enforced none of it — it did not import
# core.authz at all — so `GET /?client_id=…` listed any client's payables to any
# member of the firm, `POST /` created a bill in any client's books, and the
# `/{bill_id}` endpoints accepted an id from any client, `/receive` included,
# which posts the bill's journal and its input GST credit.
#
# Same two entry points as sales_invoices: a client named directly by a
# parameter, or named indirectly by a bill id that must be resolved first.
def _bill_owner(current_user: dict, bill_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this bill, firm-scoped.

    A pair rather than just the id because "no such bill" and "a bill whose
    client_id came back empty" are different answers and must not collapse into
    one. `purchase_bills.client_id` is NOT NULL (migration 050), so the second
    case means a projection that did not select the column, not a real orphan —
    and `assert_client_access(user, None)` reads that as a firm-level resource.

    Deliberately does NOT filter `deleted_at` — who owns a soft-deleted bill is
    still the right answer to "may this caller act on it"; whether the row is
    actionable stays each handler's own decision.
    """
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("purchase_bills").select("client_id")
            .eq("id", bill_id).eq("firm_id", current_user.get("firm_id"))
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_bill_scope(current_user: dict, bill_id: str) -> Optional[str]:
    """404 unless the caller may act on this bill's client.

    404 rather than 403, and the same 404 as "no such bill" — otherwise the
    status code becomes an oracle for which bill ids are real.
    """
    found, client_id = _bill_owner(current_user, bill_id)
    if not found:
        # A missing row means "nothing to scope", not "denied": each handler
        # still raises its own 404.
        raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
    assert_client_access(current_user, client_id, detail=f"Purchase bill {bill_id} not found")
    return client_id


def _assert_body_client_is_the_bills(bill_client: Optional[str], body_client: Optional[str], bill_id: str) -> None:
    """404, in the missing-bill words, when the client the BODY names is not the client the bill belongs to (POST-A-338).

    `_assert_bill_scope` proves the caller may act on the bill's client and `assert_client_access` proves they may act on the body's,
    and a caller who reaches both could record a charge under one client against the other's bill. `bill_client` is None where the
    bill was not found, and there is nothing to compare."""
    if bill_client is not None and body_client is not None and str(bill_client).lower() != str(body_client).lower():
        raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")


def _assert_batch_scope(current_user: dict, client_ids) -> None:
    """Every DISTINCT client in a bulk payload, checked before ANY row is written.

    Per-row checking would let the rows before the first refusal land, leaving a
    mixed batch half-applied — and a bulk endpoint is exactly where one foreign
    client_id would be slipped in among fifty legitimate ones.
    """
    for client_id in sorted({c for c in client_ids if c}):
        assert_client_access(current_user, client_id)
