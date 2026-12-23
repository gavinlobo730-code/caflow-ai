"""Which suppliers put input tax credit at risk, across the clients a member may see (POST-B-105, the owner's decision of 1-12-2026).

ONE ROW FOR EACH SUPPLIER, with the clients affected and the credit at risk, from what the practice already holds: the stored GSTR-2B rows
and the bills the section 16(2)(aa) pass withholds (`itc_time_bar_candidates`, the read the section 16(4) list rests on), beside the
months a CA recorded the supplier's GSTR-3B as not filed. Nothing new is fetched, nothing is sent to a portal, and no other firm's
clients are ever looked at.

THE SUM IS THE DATABASE'S (`public.supplier_reliability`, migration 873), because the answer is a row for each supplier and the bills
behind it are not: a practice's year of purchases is never brought here.

WHOSE CLIENTS: `scope` is `effective_client_ids(user)`. None is every client of the firm (a Partner), an empty set is none. The practice's
own books are in nobody's list.
"""
from __future__ import annotations

from typing import Optional

from core.db_provider import privileged_for
from core.ist_clock import fy_bounds

#: The most suppliers one answer lists. The count beside it is the whole one, and the screen says when the list stops.
MOST_ROWS = 200

HOW_IT_IS_COUNTED = (
    "A bill counts as not filed when the GSTR-2B for its month was reconciled after the bill was recorded and does not carry it, and no "
    "later month's GSTR-2B carries it either.",
    "A bill counts as filed for less when the GSTR-2B carries less tax on a head than the bill does.",
    "\"GSTR-3B not filed\" is what a member of the practice recorded after looking on the portal (CGST Rule 37A). It counts the credit of the "
    "documents that match a bill, for the months recorded.",
    "A month with no GSTR-2B reconciled says nothing about a supplier, so its bills are in no figure here.",
)


def supplier_view(db, firm_id: str, *, scope: Optional[set[str]], financial_year: str) -> dict:
    start, end = fy_bounds(financial_year)
    got = privileged_for(db).rpc("supplier_reliability", {
        "p_firm_id": firm_id, "p_client_ids": None if scope is None else sorted(str(c) for c in scope),
        "p_from": start, "p_to": end, "p_limit": MOST_ROWS}).execute().data
    if not isinstance(got, dict):
        raise RuntimeError(f"supplier_reliability returned {type(got).__name__}, not a document")
    shown = len(got["suppliers"])
    return {**got, "financial_year": financial_year, "scoped": scope is not None,
            "shown": shown, "list_is_cut": shown < int(got["supplier_count"]), "how_it_is_counted": list(HOW_IT_IS_COUNTED)}
