"""What the vouchers of a client's old books moved for one customer or supplier, for whoever adds up a party (POST-C-154, migration 944).

A statement and a control account's breakdown are built from this product's own documents, and these vouchers are none. The two readers here give them
in the shape each of those already uses, so a party's balance is the same whichever screen adds it up.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for

#: What an amount on a statement is counted under, by the voucher's own type and the side it moved: a sale with what was invoiced, a receipt with what
#: was received, and anything else that raises or lowers the balance with the notes, so the totals still lead from the opening to the closing balance.
_COUNTS_AS = {("customer", "Sales", True): "invoice", ("customer", "Receipt", False): "receipt",
              ("vendor", "Purchase", False): "bill", ("vendor", "Payment", True): "payment"}
_OTHERWISE = {("customer", True): "debit_note", ("customer", False): "credit_note", ("vendor", True): "debit_note", ("vendor", False): "credit_note"}


def statement_events(db: Any, firm_id: str, client_id: str, kind: str, party_id: str, start: Optional[str], end: Optional[str]) -> list[dict]:
    """Each movement of the party in the old books, as an event of its statement. No `start`: everything there is, for a caller that replays it all.

    Read with the API's own client, for a party the caller has already found under this firm and client."""
    def rows():
        query = (privileged_for(db).table("carried_over_voucher_parties")
                 .select("id, voucher_date, debit_paise, credit_paise, carried_over_vouchers!inner(voucher_type, base_type, voucher_number, reference)")
                 .eq("firm_id", firm_id).eq("client_id", client_id))
        query = query.eq("customer_id", party_id) if kind == "customer" else query.eq("vendor_id", party_id)
        return query.gte("voucher_date", start).lte("voucher_date", end) if start and end else query

    events = []
    for row in fetch_all(rows, label="carried_over_vouchers.statement"):
        voucher, debit, credit = row.get("carried_over_vouchers") or {}, int(row.get("debit_paise") or 0), int(row.get("credit_paise") or 0)
        number, reference = voucher.get("voucher_number"), voucher.get("reference")
        said = " ".join(p for p in (voucher.get("voucher_type"), number) if p)
        events.append({
            "date": str(row["voucher_date"])[:10], "rank": 4, "type": "carried_over_voucher", "reference": number or reference,
            "particulars": f"{said} (ref {reference})" if reference and number else said, "debit_paise": debit, "credit_paise": credit,
            "counts_as": _COUNTS_AS.get((kind, str(voucher.get("base_type")), debit > 0)) or _OTHERWISE[(kind, debit > 0)],
            "txn_currency": "INR", "exchange_rate": "1", "txn_amount": debit or credit,
        })
    return events


def parties_of(db: Any, firm_id: str, client_id: str, entry_ids: Iterable[str]) -> dict[tuple[str, int], tuple[str, str]]:
    """{(entry, line): (the party, 'customer' or 'vendor')} for the lines of these entries that moved one: `party_ledger_as_at`'s rule for a database
    with no functions."""
    own = privileged_for(db)
    entry_of = {str(v["id"]): str(v["journal_entry_id"]) for v in fetch_all_in(
        lambda: own.table("carried_over_vouchers").select("id, journal_entry_id").eq("firm_id", firm_id).eq("client_id", client_id),
        "journal_entry_id", sorted(set(entry_ids)), label="carried_over_vouchers.of_entries")}
    found = {}
    for row in fetch_all_in(lambda: own.table("carried_over_voucher_parties").select("id, voucher_id, line_order, customer_id, vendor_id")
                            .eq("firm_id", firm_id).eq("client_id", client_id), "voucher_id", sorted(entry_of), label="carried_over_vouchers.parties"):
        party = (str(row["customer_id"]), "customer") if row.get("customer_id") else (str(row["vendor_id"]), "vendor")
        found[(entry_of[str(row["voucher_id"])], int(row["line_order"]))] = party
    return found


def span(db: Any, firm_id: str, client_id: str) -> Optional[tuple[str, str]]:
    """The days the first and the last of this client's old vouchers are dated, or None where none came over."""
    def end(latest: bool) -> Optional[str]:
        rows = (privileged_for(db).table("carried_over_vouchers").select("voucher_date").eq("firm_id", firm_id).eq("client_id", client_id)
                .order("voucher_date", desc=latest).limit(1).execute().data)
        return str(rows[0]["voucher_date"])[:10] if rows else None
    first, last = end(False), end(True)
    return (first, last) if first and last else None


def of_the_period(db: Any, firm_id: str, client_id: str, start: str, end: str, base_types: Iterable[str]) -> int:
    """How many vouchers of these types came over for these days: what a return prepared here has to say it leaves out."""
    return len(fetch_all(lambda: privileged_for(db).table("carried_over_vouchers").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                         .in_("base_type", list(base_types)).gte("voucher_date", start).lte("voucher_date", end), label="carried_over_vouchers.period"))
