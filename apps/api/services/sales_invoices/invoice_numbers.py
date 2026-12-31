"""The number a sales invoice may take: CGST Rule 46(b), and once in a client's series."""

from typing import Optional
from fastapi import HTTPException
from core.authz import assert_client_access
from core.query_day import query_day
from domain.gst import invoice_series
from services import sales_numbering_service


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _assert_invoice_no_legal(invoice_no: str) -> None:
    """Refuse a number CGST Rule 46(b) does not permit — over sixteen
    characters, or carrying a character outside letters, digits, hyphen and
    slash. `domain/gst/invoice_series.py` is the rule and carries the reasoning.

    A REFUSAL, unlike a break in the sequence, which only warns: these two are
    not judgement calls, no legitimate series needs them, and both are rejected
    downstream by machines the CA cannot argue with — the GSTR-1 schema caps the
    document number at sixteen characters and the IRP rejects a malformed one
    outright. Refusing here costs an edit; not refusing costs a return.
    """
    problem = invoice_series.format_violation(invoice_no)
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def _assert_invoice_no_available(
    db, firm_id: str, client_id: str, invoice_no: str, exclude_id: Optional[str] = None,
) -> None:
    """Reject a duplicate invoice number for this client, and one Rule 46(b)
    does not allow at all.

    Numbering is SUGGESTED and manually overridable — `services/
    sales_numbering_service.py` reads the firm's own `invoice_settings` and
    pre-fills the next number in the series, and what is written is still
    whatever the request body carries. So a collision remains a genuine user
    mistake, not a numbering race: fail fast with a clear message rather than
    the graceful-retry-with-a-different-number pattern services/numbering.py
    uses for auto-generated document numbers, which would silently override
    what the CA typed.
    (Until 2026-09-12 numbering here was fully manual with no scheme at all.
    That was legal but left Rule 46(b)'s CONSECUTIVE limb unguarded and the
    firm's own Invoice Settings unread — SALES-12.)
    CGST Rule 46(b) requires uniqueness only within a financial year; Caflow
    enforces the stricter "unique for this client, full stop" — a partial
    unique index on (firm_id, client_id, invoice_no) WHERE deleted_at IS NULL
    (migration 151 added the constraint; migration 209 made it partial once
    soft-delete existed, so a deleted invoice's number is free to reuse).
    """
    _assert_invoice_no_legal(invoice_no)
    # deleted_at IS NULL — a soft-deleted invoice (e.g. an abandoned draft the
    # CA deleted) is invisible everywhere in the UI, but without this filter
    # its invoice_no stayed permanently blocked: the CA deletes draft "00002",
    # tries to reuse "00002" for a real invoice later, and gets a 409 for a
    # number the app shows nowhere as taken. The DB-level UNIQUE constraint is
    # a partial index with the same WHERE clause (migration 209) so this stays
    # true even on a concurrent-race fallback.
    q = (
        db.table("client_sales_invoices").select("id")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("invoice_no", invoice_no)
        .is_("deleted_at", "null")
    )
    if exclude_id:
        q = q.neq("id", exclude_id)
    if q.limit(1).execute().data:
        raise HTTPException(status_code=409, detail=f"Invoice number '{invoice_no}' already exists for this client.")


def next_invoice_number(*, client_id: str, invoice_date: Optional[str] = None, invoice_no: Optional[str] = None, current_user: dict):
    """The next number in this client's series, for the invoice form to pre-fill.

    CGST Rule 46(b): a consecutive serial number, at most sixteen characters,
    from the permitted character set, unique for the financial year. The firm's
    own `invoice_settings` (migration 126) say what the series looks like;
    `services/sales_numbering_service.py` reads them and this is the one route
    that serves the answer. The number stays EDITABLE — what gets written is
    whatever the create request carries, exactly as before.

    Declared above `/{invoice_id}`: FastAPI matches in declaration order, so a
    literal path segment placed after a parameterised one is never reached.

    `invoice_date` decides the financial year, not the clock — SALES-24. A
    March invoice keyed in April belongs to March's series.

    Passing `invoice_no` also asks the second question, which is the one the
    form asks on blur: is this number legal, and is it the next one? A
    `format_problem` is a refusal the create call will repeat; a `gap` is a
    warning the CA may accept.
    """
    assert_client_access(current_user, client_id)
    invoice_date = query_day(invoice_date, "invoice_date")
    firm_id = current_user.get("firm_id") or ""
    from core.supabase_client import get_supabase
    db = get_supabase()
    try:
        answer = sales_numbering_service.suggest(
            db, firm_id, client_id, invoice_date=invoice_date)
    except ValueError as e:
        # An unparseable invoice_date. The FY cannot be decided, so neither can
        # the series — say so rather than silently answering for today, which is
        # the exact substitution SALES-24 was about.
        raise HTTPException(status_code=422, detail=f"Invalid invoice date: {e}") from e
    typed = (invoice_no or "").strip()
    answer["format_problem"] = invoice_series.format_violation(typed) if typed else None
    answer["sequence_warning"] = (
        sales_numbering_service.gap_notice(
            db, firm_id, client_id, typed, invoice_date=invoice_date)
        if typed and not answer["format_problem"] else None)
    return answer
