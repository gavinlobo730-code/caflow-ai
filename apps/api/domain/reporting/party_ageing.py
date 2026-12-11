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
