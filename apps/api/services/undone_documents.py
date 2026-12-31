"""When a document that was undone came off the books, for whoever adds a party up on a day in between (POST-A-975).

A receipt of 28 April whose cheque the bank returned on 5 May is on the ledger from the one day to the other: its entry is dated the first and the reversal the second. The
same is true of a supplier's payment, and of an invoice or a bill cancelled later. The day is the reversal's own, read from the ledger, and is kept nowhere else.
`public.entry_undone_on` (migration 1016) is the same question in the database.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from core.db_paging import fetch_all_in


def undone_on(db: Any, firm_id: str, entry_ids: Iterable[Optional[str]]) -> dict[str, str]:
    """{posted entry: the day its reversal is dated}. An entry that was not reversed is not in it."""
    wanted = sorted({str(e) for e in entry_ids if e})
    if not wanted:
        return {}
    out: dict[str, str] = {}
    for row in fetch_all_in(lambda: db.table("journal_entries").select("id, reversal_of, entry_date").eq("firm_id", firm_id).eq("is_posted", True).is_("deleted_at", "null"),
                            "reversal_of", wanted, label="undone_documents.reversals"):
        entry, day = str(row["reversal_of"]), str(row["entry_date"])[:10]
        out[entry] = min(day, out.get(entry, day))
    return out


def with_the_day(db: Any, firm_id: str, documents: list[dict]) -> list[dict]:
    """These undone documents, each with `undone_on`. One whose reversal cannot be found is left out: it was on the books and is not, and no day says from when."""
    days = undone_on(db, firm_id, (d.get("journal_entry_id") for d in documents))
    return [{**d, "undone_on": days[str(d["journal_entry_id"])]} for d in documents if str(d.get("journal_entry_id")) in days]


def the_other_way(event: dict, day: str, what: str) -> dict:
    """The movement that undid a statement's line: the same amount on the other side, on its own day, and taken off the total the line was counted in."""
    return {**event, "date": str(day)[:10], "rank": 6, "type": f"{event['type']}_undone", "particulars": f"{event['particulars']}, {what}",
            "debit_paise": event["credit_paise"], "credit_paise": event["debit_paise"], "counts_as": event["type"]}


def how(document: dict) -> str:
    """What the statement says of a receipt or a payment that was undone."""
    return "undone: the bank returned the cheque" if document.get("cheque_returned_on") else "undone"
