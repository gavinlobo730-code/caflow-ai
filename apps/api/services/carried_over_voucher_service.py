"""What the vouchers of a client's old books moved for one customer or supplier, for whoever adds up a party (POST-C-154, migration 944).

A statement and a control account's breakdown are built from this product's own documents, and these vouchers are none. The two readers here give them
in the shape each of those already uses, so a party's balance is the same whichever screen adds it up.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.accounting.opening_documents import RECEIVABLE
from domain.day_text import day_text
from domain.money_sentence import rupee_text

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


def moved_by_party(db: Any, firm_id: str, client_id: str, kind: str) -> dict[str, int]:
    """What the old vouchers added to what each customer owes, or to what each supplier is owed, since the opening day (`od.RECEIVABLE` or `od.PAYABLE`).

    Added up by the database (`carried_over_moved`, migration 948): a year's vouchers are not a set of rows to fetch for a total."""
    said = privileged_for(db).rpc("carried_over_moved", {"p_firm_id": firm_id, "p_client_id": client_id}).execute().data or {}
    return {str(party): int(paise) for party, paise in (said.get("customer" if kind == RECEIVABLE else "vendor") or {}).items()}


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


def bills_left_out(db: Any, firm_id: str, client_id: str, start: str, end: str, what_follows: str) -> Optional[str]:
    """The sentence for a report that reads purchase bills, where some of its days' purchases are old vouchers: how many, and what that does to THIS
    report (`what_follows`). None where there are none."""
    old = of_the_period(db, firm_id, client_id, start, end, ("Purchase",))
    return f"{counted(old, 'purchase voucher')} of this time came from the client's old books and {is_are(old)} not {a_bill(old)} here. {what_follows}" if old else None


def counted(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def is_are(count: int) -> str:
    return "is" if count == 1 else "are"


def a_bill(count: int) -> str:
    return "a bill" if count == 1 else "bills"


# ── tax deducted in the old books ────────────────────────────────────────────────

#: A ledger the tax deducted from others waits in, by its key or its name: what each firm of accountants called it in Tally is its own.
_TDS_LEDGER = re.compile(r"\bTDS\b|tax deducted at source", re.I)


@dataclass(frozen=True)
class DeductedThere:
    """What the old books' entries of some days put in the client's TDS ledgers, which no deduction row here stands behind."""
    entries: int = 0
    paise: int = 0

    def sentence(self, ending: str) -> Optional[str]:
        if not self.entries:
            return None
        entries = "1 entry" if self.entries == 1 else f"{self.entries} entries"
        return f"{entries} of the client's old books put {rupee_text(self.paise)} of tax deducted in its TDS ledgers in this time. {ending}"


def tds_deducted(db: Any, firm_id: str, client_id: str, start: str, end: str) -> DeductedThere:
    """Asked of the ledger, since an old entry records no payee and no section. Nothing is read where no old voucher is dated in these days."""
    if not any_in(db, firm_id, client_id, start, end):
        return DeductedThere()
    own = privileged_for(db)
    ledgers = [str(a["id"]) for a in fetch_all(
        lambda: own.table("chart_of_accounts").select("id, client_id, account_name, account_type, system_account_key").eq("firm_id", firm_id),
        label="carried_over_vouchers.tds_ledgers")
        if str(a.get("client_id") or client_id) == str(client_id) and str(a.get("account_type") or "").lower() == "liability"
        and (a.get("system_account_key") == "tds_payable" or _TDS_LEDGER.search(str(a.get("account_name") or "")))]
    lines = fetch_all_in(
        lambda: own.table("journal_lines").select("id, journal_entry_id, credit_paise, journal_entries!inner(firm_id, client_id, source_type, entry_date, deleted_at)")
        .eq("journal_entries.firm_id", firm_id).eq("journal_entries.client_id", client_id).eq("journal_entries.source_type", "carried_over_voucher")
        .is_("journal_entries.deleted_at", "null").gte("journal_entries.entry_date", start).lte("journal_entries.entry_date", end).gt("credit_paise", 0),
        "account_id", ledgers, label="carried_over_vouchers.tds")
    return DeductedThere(len({str(ln["journal_entry_id"]) for ln in lines}), sum(int(ln.get("credit_paise") or 0) for ln in lines))


def any_in(db: Any, firm_id: str, client_id: str, start: str, end: str) -> bool:
    return bool(privileged_for(db).table("carried_over_vouchers").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                .gte("voucher_date", start).lte("voucher_date", end).limit(1).execute().data)


# ── what a supplier was credited there ───────────────────────────────────────────

def credited_to_suppliers(db: Any, firm_id: str, client_id: str, start: str, end: str, vendor_id: Optional[str] = None) -> dict[str, dict]:
    """{supplier: {credited_paise, last_day}} of the old books' entries of these days. The amounts are as credited, so a purchase holds its GST."""
    def rows():
        query = (privileged_for(db).table("carried_over_voucher_parties").select("id, vendor_id, voucher_date, credit_paise")
                 .eq("firm_id", firm_id).eq("client_id", client_id).gt("credit_paise", 0).gte("voucher_date", start).lte("voucher_date", end))
        return query.eq("vendor_id", vendor_id) if vendor_id else query.not_.is_("vendor_id", "null")
    out: dict[str, dict] = {}
    for row in fetch_all(rows, label="carried_over_vouchers.suppliers"):
        held = out.setdefault(str(row["vendor_id"]), {"credited_paise": 0, "last_day": ""})
        held["credited_paise"] += int(row.get("credit_paise") or 0)
        held["last_day"] = max(held["last_day"], str(row["voucher_date"])[:10])
    return out


def supplier_sentence(db: Any, firm_id: str, client_id: str, vendor_id: str, start: str, end: str) -> str:
    """Said beside a year's total a TDS limit was tested on, where the old books credited the supplier more that the total does not hold."""
    held = credited_to_suppliers(db, firm_id, client_id, start, end, vendor_id).get(str(vendor_id))
    if not held:
        return ""
    return (f" The client's old books credited this supplier {rupee_text(held['credited_paise'])} (any GST included) up to {day_text(held['last_day'])}, which is NOT in that "
            f"total: record it on the TDS screen, under what was credited earlier in the year.")
