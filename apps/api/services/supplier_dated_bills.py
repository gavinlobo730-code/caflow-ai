"""Purchase bills by the day on the SUPPLIER'S INVOICE, for the readers whose question is about that day (POST-A-964, `domain/purchases/supplier_date`).

Two indexed reads and not one: a bill booked on its invoice's own day is found by `bill_date`, and a late one by its own column. A late bill whose BOOKING falls in the range and whose
invoice does not is dropped from the first.
"""
from __future__ import annotations

from typing import Any, Callable

from core.db_paging import fetch_all
from domain.purchases import supplier_date


def read(query: Callable[[], Any], start: str, end: str, *, label: str, key: str = "id") -> list[dict]:
    """`query` answers a fresh `purchase_bills` query with its own select and filters, and no date. Its select names `bill_date` and `supplier_invoice_date`."""
    first, last = str(start)[:10], str(end)[:10]
    on_time = fetch_all(lambda: query().gte("bill_date", first).lte("bill_date", last), key=key, label=label)
    late = fetch_all(lambda: query().gte("supplier_invoice_date", first).lte("supplier_invoice_date", last), key=key, label=f"{label}: booked late")
    held = {row.get(key) for row in late}
    return [row for row in on_time if row.get(key) not in held and first <= (supplier_date.document_day(row) or "") <= last] + late
