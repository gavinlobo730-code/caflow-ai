"""How long a customer has to pay, snapshotted on the invoice, and where an invoice leaves them against their limit."""

from datetime import date, timedelta
from typing import Optional
from fastapi import HTTPException
from core.authz import assert_client_access


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
def credit_position(*, client_id: str, customer_id: str, invoice_paise: int, current_user: dict):
    """Where one prospective invoice would leave a customer against their
    recorded credit limit (SALES-25 b).

    NOT STATUTORY. A credit limit is a commercial term between the client and
    their customer; no Act sets it and it changes no figure on the invoice, its
    tax or its journal. `domain/sales/credit_limit.py` says so on every answer.

    Served so the invoice FORM can warn while the CA is typing rather than
    only at save. The same module and the same three inputs decide both, so a
    warning shown here and a refusal at save cannot disagree — the shape a
    screen must never be allowed to get wrong is being invited to type
    something the server will refuse.

    `invoice_paise` defaults to 0, which answers "what does this customer owe
    against their limit right now" — a useful question on its own, and the one
    a customer list would ask.
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import customer_credit_service as _credit
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    cust = (db.table("customers").select("credit_limit_paise")
            .eq("id", customer_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return _credit.assess_invoice(
        db, firm_id, client_id, customer_id, invoice_paise,
        customer=cust[0]).as_dict()
_DEFAULT_CREDIT_DAYS = 30  # fallback when neither invoice nor customer sets terms (mirrors collections_service)


def _resolve_credit_terms(
    invoice_date: str,
    due_date: Optional[str],
    credit_days: Optional[int],
    customer_credit_days: Optional[int],
) -> tuple[Optional[str], Optional[int]]:
    """
    Resolve the credit terms to SNAPSHOT onto a new invoice, in priority order:
      1. explicit due_date (kept; credit_days derived from the gap when absent)
      2. explicit credit_days override
      3. the customer's credit_days default
      4. _DEFAULT_CREDIT_DAYS
    Returns (due_date_iso, credit_days). Pure; never raises on malformed input.
    Snapshotting here is what makes a saved invoice immune to later changes to the
    customer's Credit Days.
    """
    try:
        inv_d: Optional[date] = date.fromisoformat(str(invoice_date)[:10])
    except (ValueError, TypeError):
        # 'Never raises on malformed input' (docstring): with no readable invoice date, no due date or credit days are derived from it.
        inv_d = None

    if due_date:
        cd = credit_days
        if cd is None and inv_d is not None:
            try:
                cd = (date.fromisoformat(str(due_date)[:10]) - inv_d).days
            except (ValueError, TypeError):
                # The due date given is not a date: it is passed through as given and no credit days are derived from it.
                cd = None
        return str(due_date)[:10], (int(cd) if cd is not None else None)

    cd = credit_days
    if cd is None:
        cd = customer_credit_days
    if cd is None:
        cd = _DEFAULT_CREDIT_DAYS
    cd = max(0, int(cd))
    due = (inv_d + timedelta(days=cd)).isoformat() if inv_d is not None else None
    return due, cd


def _apply_credit_days_due_date(data: dict, base_invoice_date: Optional[str]) -> None:
    """On a draft edit: when credit_days is set without an explicit due_date, recompute due_date from the (new or stored)
    invoice_date in place. The rule is `services.credit_terms`'s, which purchase bills already use (POST-A-021: this was a second
    copy whose unreadable date was swallowed with no word)."""
    from services.credit_terms import apply_credit_days_due_date
    apply_credit_days_due_date(data, base_invoice_date)


def _apply_due_date_credit_days(data: dict, base_invoice_date: Optional[str]) -> None:
    """Mirror of _apply_credit_days_due_date: when due_date is set without credit_days, re-store credit_days as the day-gap, so the
    derived "Terms" label never goes stale. `services.credit_terms`'s rule, as above."""
    from services.credit_terms import apply_due_date_credit_days
    apply_due_date_credit_days(data, base_invoice_date)
