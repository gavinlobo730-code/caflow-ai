"""Ageing by party: one line per customer or supplier with what is open in each age bucket (POST-A-707, "Shape this report").

The receivables and payables ageing list one row per open document, each already bucketed by the service that read it. A CA
chasing payment reads it one customer at a time, so this adds the documents of each party into one line: the same buckets,
the party's total, and how many documents make it up. It adds nothing that is not already a row of the report, so the lines
always add up to the report's own bucket totals (a test holds that). Largest total first, then by name, then by id, so the
order is one order; a document with no party is its own line, named as such, never dropped.
"""
from __future__ import annotations

from typing import Iterable, Optional

from domain.reporting.party_advances import BUCKET_KEYS, empty_buckets



def counted_from_its_own_date(rows: Iterable[dict], *, payable: bool) -> Optional[str]:
    """What the ageing says about the documents nobody agreed a due date for. The notes to Schedule III age such a document "from the date of the transaction",
    and so do these reports: that count is how old it is and not how late it is paid, and the reader is told which (POST-A-998)."""
    n = sum(1 for r in rows if r.get("no_due_date"))
    if not n:
        return None
    one, many, day = ("bill", "bills", "the bill") if payable else ("invoice", "invoices", "the invoice")
    return (f"1 {one} here has no due date. Its days are counted from the date of {day}, so they say how old it is and not how late." if n == 1 else
            f"{n} {many} here have no due date. Their days are counted from the date of {day}, so they say how old each is and not how late.")


def by_party(rows: Iterable[dict], *, id_key: str, name_key: str,
             amount_key: str = "outstanding_paise", bucket_key: str = "aging_bucket") -> list[dict]:
    groups: dict[Optional[str], dict] = {}
    for r in rows:
        pid = r.get(id_key)
        g = groups.get(pid)
        if g is None:
            g = groups[pid] = {"party_id": pid, "party_name": r.get(name_key), "buckets": empty_buckets(),
                               "total_paise": 0, "documents": 0}
        amount = int(r.get(amount_key) or 0)
        bucket = r.get(bucket_key)
        if bucket not in BUCKET_KEYS:
            raise ValueError(f"an ageing row carries a bucket the report does not have: {bucket!r}")
        g["buckets"][bucket] += amount
        g["total_paise"] += amount
        g["documents"] += 1
    return sorted(groups.values(),
                  key=lambda g: (-g["total_paise"], (g["party_name"] or "").lower(), g["party_id"] is None, g["party_id"] or ""))
