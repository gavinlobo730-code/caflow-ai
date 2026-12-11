"""A client's sales register or purchase register: its invoices or bills of a range of days, counted and summed per month, per
customer or supplier, and in all (POST-A-681, the owner's choice of 11-12-2026, IST).

The production path is the database: `public.document_register` (migration 820), because the answer is a few dozen numbers and
the input is every document of the year (CLAUDE.md's reporting rule). This module is its mock-mode twin, the same rule over rows
already in memory, and `tests/test_document_register_parity_pg.py` holds the two identical.

WHAT IS COUNTED
    A document on the books: an invoice issued, part paid or paid, a bill received, part paid or paid (the statuses the GST return
    build reads, `services/gst_return_service._SALES_POSTED` and `_BILL_POSTED`). A draft is off the books and a cancelled
    document is reversed in the ledger. A document carried over as an opening balance (`is_opening`) was issued before the books
    came here and belongs to an earlier year's register. Credit and debit notes are neither invoices nor bills.

Every figure is in paise, as each document records it in rupees. The figure columns are NOT NULL in the schema; a row without one
(an in-memory double) is read as nil, as the database's COALESCE would read it.
"""
from __future__ import annotations

from typing import Iterable, Literal

Kind = Literal["sales", "purchases"]

KINDS: tuple[str, ...] = ("sales", "purchases")
ON_THE_BOOKS: dict[str, tuple[str, ...]] = {
    "sales": ("issued", "partially_paid", "paid"),
    "purchases": ("received", "partially_paid", "paid"),
}
_DATE = {"sales": "invoice_date", "purchases": "bill_date"}
_PARTY = {"sales": "customer_id", "purchases": "vendor_id"}
FIGURES: tuple[str, ...] = ("taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "cess_paise", "total_paise")
_SOURCE = {"taxable_paise": "taxable_amount_paise"}


def _blank() -> dict:
    return {"documents": 0, **{f: 0 for f in FIGURES}}


def _add(acc: dict, row: dict) -> None:
    acc["documents"] += 1
    for f in FIGURES:
        acc[f] += int(row.get(_SOURCE.get(f, f)) or 0)


def register(rows: Iterable[dict], kind: str, start: str, end: str) -> dict:
    """The register of `kind` over [start, end] (ISO dates, both counted), from the client's own documents. `rows` are rows of
    `client_sales_invoices` (sales) or `purchase_bills` (purchases) already narrowed to one firm and one client."""
    if kind not in KINDS:
        raise ValueError(f"a register is of sales or purchases, not {kind!r}")
    months: dict[str, dict] = {}
    parties: dict[object, dict] = {}
    totals = _blank()
    for row in rows:
        if row.get("status") not in ON_THE_BOOKS[kind] or row.get("is_opening"):
            continue
        day = str(row.get(_DATE[kind]) or "")[:10]
        if not day or day < start or day > end:
            continue
        _add(months.setdefault(day[:7], _blank()), row)
        _add(parties.setdefault(row.get(_PARTY[kind]), _blank()), row)
        _add(totals, row)
    by_month = [{"month": m, **v} for m, v in sorted(months.items())]
    # Largest total first, then by id, with no party last: the database's ORDER BY total_paise DESC, party_id NULLS LAST.
    by_party = sorted(({"party_id": p, **v} for p, v in parties.items()),
                      key=lambda r: (-r["total_paise"], r["party_id"] is None, str(r["party_id"] or "")))
    return {"by_month": by_month, "by_party": by_party, "totals": totals}
