"""Whom each line of a manual journal is for, and what it settles: asked before it is saved and read by whoever adds up a party (POST-B-180, POST-B-186).

The settlement itself is the database's (migration 983): it moves with the entry, in the entry's own transaction, whichever way the entry comes to count or
stops counting. Nothing here writes to an invoice or a bill.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional, Sequence

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.accounting import control_accounts as CA
from domain.accounting import journal_parties as rule
from domain.accounting import journal_source as JS


def refused(e: BaseException) -> Optional[HTTPException]:
    """The database's refusal of what a line names, as this API says it. None: the error is about something else."""
    words = rule.refusal(str(e))
    return HTTPException(status_code=409, detail=words) if words else None


def _control_account(db: Any, firm_id: str, client_id: str, side: CA.ControlLedger) -> Optional[str]:
    from services.phase2_journal_service import phase2_journal_service
    return phase2_journal_service._find_account(db, firm_id, client_id, side.pattern, system_key=side.key)


def _owned(db: Any, firm_id: str, client_id: str, lines: list[dict]) -> tuple[set, set, dict, dict]:
    """The named rows that are this client's: its customers and suppliers, and each document with the party it is for."""
    own = privileged_for(db)

    def ids(key: str) -> list[str]:
        return sorted({str(ln[key]) for ln in lines if ln.get(key)})
    customers = {str(r["id"]) for r in fetch_all_in(lambda: own.table("customers").select("id").eq("firm_id", firm_id).eq("client_id", client_id),
                                                    "id", ids("customer_id"), label="journal_party.customers")}
    vendors = {str(r["id"]) for r in fetch_all_in(lambda: own.table("vendors").select("id").eq("firm_id", firm_id).eq("client_id", client_id),
                                                  "id", ids("vendor_id"), label="journal_party.vendors")}
    invoices = {str(r["id"]): str(r.get("customer_id")) for r in fetch_all_in(
        lambda: own.table("client_sales_invoices").select("id, customer_id").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
        "id", ids("settles_invoice_id"), label="journal_party.invoices")}
    bills = {str(r["id"]): str(r.get("vendor_id")) for r in fetch_all_in(
        lambda: own.table("purchase_bills").select("id, vendor_id").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
        "id", ids("settles_bill_id"), label="journal_party.bills")}
    return customers, vendors, invoices, bills


def names_for(db: Any, firm_id: str, client_id: str, lines: list[dict]) -> list[dict]:
    """The names each of these lines is to be saved with, one dict a line, each asked whose it is. A line that names nobody asks nothing."""
    named = [ln for ln in lines if any(ln.get(k) for k in rule.NAMES)]
    if not named:
        return [dict.fromkeys(rule.NAMES) for _ln in lines]
    for ln in named:
        wrong = rule.shape_problem(ln)
        if wrong:
            raise HTTPException(status_code=422, detail=wrong)
    customers, vendors, invoices, bills = _owned(db, firm_id, client_id, named)
    receivable = _control_account(db, firm_id, client_id, CA.AR) if any(ln.get("customer_id") for ln in named) else None
    payable = _control_account(db, firm_id, client_id, CA.AP) if any(ln.get("vendor_id") for ln in named) else None
    for ln in named:
        customer, vendor = str(ln.get("customer_id") or ""), str(ln.get("vendor_id") or "")
        if customer and customer not in customers:
            raise HTTPException(status_code=404, detail="Customer not found")
        if vendor and vendor not in vendors:
            raise HTTPException(status_code=404, detail="Vendor not found")
        if customer and str(ln["account_id"]) != str(receivable):
            raise HTTPException(status_code=422, detail=f"Only a line on {CA.AR.name} names a customer: it is the account the customer's statement is compared with.")
        if vendor and str(ln["account_id"]) != str(payable):
            raise HTTPException(status_code=422, detail=f"Only a line on {CA.AP.name} names a supplier: it is the account the supplier's statement is compared with.")
        if ln.get("settles_invoice_id") and invoices.get(str(ln["settles_invoice_id"])) != customer:
            raise HTTPException(status_code=404, detail="Invoice not found")
        if ln.get("settles_bill_id") and bills.get(str(ln["settles_bill_id"])) != vendor:
            raise HTTPException(status_code=404, detail="Purchase bill not found")
    return [{k: (str(ln[k]) if ln.get(k) else None) for k in rule.NAMES} for ln in lines]


def with_what_they_name(db: Any, firm_id: str, client_id: str, lines: list[dict]) -> None:
    """Puts `party_name` and `settles_no` on the lines that name something, for a screen."""
    named = [ln for ln in lines if ln.get("customer_id") or ln.get("vendor_id")]
    if not named:
        return
    own = privileged_for(db)

    def said(rows: Iterable[dict], column: str) -> dict[str, str]:
        return {str(r["id"]): str(r.get(column) or "") for r in rows}
    of = {
        "customer_id": said(fetch_all_in(lambda: own.table("customers").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                                         sorted({str(ln["customer_id"]) for ln in named if ln.get("customer_id")}), label="journal_party.customer_names"), "name"),
        "vendor_id": said(fetch_all_in(lambda: own.table("vendors").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                                       sorted({str(ln["vendor_id"]) for ln in named if ln.get("vendor_id")}), label="journal_party.vendor_names"), "name"),
        "settles_invoice_id": said(fetch_all_in(lambda: own.table("client_sales_invoices").select("id, invoice_no").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                                                sorted({str(ln["settles_invoice_id"]) for ln in named if ln.get("settles_invoice_id")}), label="journal_party.invoice_nos"), "invoice_no"),
        "settles_bill_id": said(fetch_all_in(lambda: own.table("purchase_bills").select("id, bill_no").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                                             sorted({str(ln["settles_bill_id"]) for ln in named if ln.get("settles_bill_id")}), label="journal_party.bill_nos"), "bill_no"),
    }
    for ln in named:
        ln["party_name"] = next((of[k].get(str(ln[k])) for k in ("customer_id", "vendor_id") if ln.get(k)), None) or None
        ln["settles_no"] = next((of[k].get(str(ln[k])) for k in ("settles_invoice_id", "settles_bill_id") if ln.get(k)), None) or None


# ── what a party's own totals read ──────────────────────────────────────────

def _lines_naming(db: Any, firm_id: str, client_id: str, kind: str, party_id: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None,
                  on_account: bool = False, sources: Sequence[str] = JS.NAMES_ITS_PARTY) -> list[dict]:
    """Every line on the books that names a customer (or a supplier), or this one, each with its entry: a manual journal's, tax deducted under GST and a refund. Few: a person recorded each."""
    column, settles = ("customer_id", "settles_invoice_id") if kind == rule.CUSTOMER else ("vendor_id", "settles_bill_id")

    def rows():
        q = (db.table("journal_lines")
             .select("id, debit_paise, credit_paise, narration, customer_id, vendor_id, settles_invoice_id, settles_bill_id, txn_currency, exchange_rate, txn_debit, txn_credit, "
                     "journal_entries!inner(id, entry_date, voucher_no, reference_no, narration, reversal_of)")
             .eq("journal_entries.firm_id", firm_id).eq("journal_entries.client_id", client_id).in_("journal_entries.source_type", list(sources))
             .eq("journal_entries.is_posted", True).is_("journal_entries.deleted_at", "null"))
        q = q.eq(column, party_id) if party_id else q.not_.is_(column, "null")
        q = q.is_(settles, "null") if on_account else q
        q = q.gte("journal_entries.entry_date", start) if start else q
        return q.lte("journal_entries.entry_date", end) if end else q
    return fetch_all(rows, label="journal_party.lines")


def statement_events(db: Any, firm_id: str, client_id: str, kind: str, party_id: str, start: Optional[str], end: Optional[str]) -> list[dict]:
    """Each movement of the party by a manual journal, as an event of its statement, in the shape `carried_over_voucher_service.statement_events` gives. No
    `start`: everything there is, for a caller that replays it all."""
    if db is None:
        return []
    events = []
    for ln in _lines_naming(db, firm_id, client_id, kind, party_id, start if start and end else None, end if start and end else None):
        entry, debit, credit = ln.get("journal_entries") or {}, int(ln.get("debit_paise") or 0), int(ln.get("credit_paise") or 0)
        number = entry.get("voucher_no") or entry.get("reference_no")
        words = ln.get("narration") or entry.get("narration")
        # in the currency of its own line: a refund of a credit in dollars takes dollars back (`party_opening_position` reads it the same way)
        currency = str(ln.get("txn_currency") or "INR").upper()
        moved = debit or credit if currency == "INR" else int(ln.get("txn_debit") or 0) + int(ln.get("txn_credit") or 0)
        events.append({
            "date": str(entry["entry_date"])[:10], "rank": 4, "type": "journal", "reference": number, "journal_entry_id": entry.get("id"),
            "particulars": f"Journal {number or ''}".strip() + (f": {words}" if words else ""), "debit_paise": debit, "credit_paise": credit,
            "counts_as": "debit_note" if debit > 0 else "credit_note", "txn_currency": currency, "exchange_rate": str(ln.get("exchange_rate") or 1), "txn_amount": moved,
        })
    return events


def on_account(db: Any, firm_id: str, client_id: str, kind: str, as_of: str) -> list[dict]:
    """What manual journals put on each party's account against no document, up to a day: {party_id, entry_id, entry_no, entry_date, lowers_paise}. Positive
    lowers what the customer owes or the supplier is owed. An entry and its reversal come to nothing, so neither is listed. A refund is not one: the credit it pays back is
    listed with the advances at what is left of it."""
    rows = _lines_naming(db, firm_id, client_id, kind, end=as_of, on_account=True, sources=JS.ON_A_PARTYS_ACCOUNT) if db is not None else []
    undone = {str(r["journal_entries"]["reversal_of"]) for r in rows if (r.get("journal_entries") or {}).get("reversal_of")}
    out = []
    for r in rows:
        entry = r.get("journal_entries") or {}
        if entry.get("reversal_of") or str(entry.get("id")) in undone:
            continue
        lowers = int(r.get("credit_paise") or 0) - int(r.get("debit_paise") or 0)
        out.append({"party_id": r.get("customer_id") or r.get("vendor_id"), "entry_id": entry.get("id"), "entry_no": entry.get("voucher_no") or entry.get("reference_no"),
                    "entry_date": str(entry.get("entry_date"))[:10], "lowers_paise": lowers if kind == rule.CUSTOMER else -lowers})
    return out


def bills_settled_by_journal(db: Any, firm_id: str, client_id: str, as_of: str) -> set[str]:
    """The bills a manual journal settled up to a day and still does. Whether that was a payment (a set-off, a bank entry typed by hand) or a sum given up is a
    fact about the entry that no column holds, so a rule that turns on PAYMENT names them to the CA. Tax deducted under GST is not asked: it is a payment, and `bill_payments` counts it."""
    left: dict[str, int] = {}
    for r in _lines_naming(db, firm_id, client_id, rule.VENDOR, end=as_of, sources=(JS.MANUAL,)) if db is not None else []:
        if r.get("settles_bill_id"):
            left[str(r["settles_bill_id"])] = left.get(str(r["settles_bill_id"]), 0) + int(r.get("debit_paise") or 0) - int(r.get("credit_paise") or 0)
    return {bill for bill, paise in left.items() if paise > 0}


def on_account_of(db: Any, firm_id: str, client_id: str, kind: str, names: dict, as_of: str) -> dict[str, Any]:
    """`on_account`, for an ageing report: the rows with their party's name, and what they come to together."""
    rows = [{**r, "party_name": names.get(r["party_id"])} for r in on_account(db, firm_id, client_id, kind, as_of)]
    return {"journals_on_account": rows, "total_journals_on_account_paise": sum(r["lowers_paise"] for r in rows)}


# ── what the journal editor offers ──────────────────────────────────────────

#: A party with more open documents than this is offered the oldest, and the screen says the list stopped.
OPEN_DOCUMENTS = 200


def journal_party_choices(db: Any, firm_id: str, client_id: str, kind: Optional[str] = None) -> dict[str, Any]:
    """The two accounts whose lines can name somebody, and, once one is chosen, the client's customers or suppliers."""
    parties = None
    if kind == rule.CUSTOMER:
        parties = fetch_all(lambda: privileged_for(db).table("customers").select("id, name, gstin").eq("firm_id", firm_id).eq("client_id", client_id)
                            .eq("is_active", True), label="journal_party.customer_choices")
    elif kind == rule.VENDOR:
        parties = fetch_all(lambda: privileged_for(db).table("vendors").select("id, name, gstin").eq("firm_id", firm_id).eq("client_id", client_id)
                            .eq("is_active", True), label="journal_party.vendor_choices")
    return {
        "accounts": {rule.CUSTOMER: _control_account(db, firm_id, client_id, CA.AR), rule.VENDOR: _control_account(db, firm_id, client_id, CA.AP)},
        "parties": None if parties is None else sorted(parties, key=lambda p: str(p.get("name") or "").lower()),
    }


def documents_a_journal_can_settle(db: Any, firm_id: str, client_id: str, kind: str, party_id: str) -> dict[str, Any]:
    """The party's open rupee invoices or bills, oldest first, as a line can settle them."""
    own = privileged_for(db)
    if kind == rule.CUSTOMER:
        rows = (own.table("client_sales_invoices").select("id, invoice_no, invoice_date, outstanding_paise, txn_currency")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", party_id).is_("deleted_at", "null")
                .not_.in_("status", ["draft", "cancelled"]).gt("outstanding_paise", 0).order("invoice_date").order("id").limit(OPEN_DOCUMENTS + 1).execute().data or [])
        found = [{"id": r["id"], "number": r.get("invoice_no"), "date": str(r.get("invoice_date"))[:10], "outstanding_paise": int(r["outstanding_paise"]),
                  "currency": r.get("txn_currency")} for r in rows]
    else:
        rows = (own.table("purchase_bills").select("id, bill_no, bill_date, outstanding_paise, txn_currency")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", party_id).is_("deleted_at", "null")
                .not_.in_("status", ["draft", "cancelled"]).gt("outstanding_paise", 0).order("bill_date").order("id").limit(OPEN_DOCUMENTS + 1).execute().data or [])
        found = [{"id": r["id"], "number": r.get("bill_no"), "date": str(r.get("bill_date"))[:10], "outstanding_paise": int(r["outstanding_paise"]),
                  "currency": r.get("txn_currency")} for r in rows]
    shown = found[:OPEN_DOCUMENTS]
    return {"documents": [{k: d[k] for k in ("id", "number", "date", "outstanding_paise")} for d in shown if (d["currency"] or "INR").upper() == "INR"],
            "in_foreign_currency": sum(1 for d in shown if (d["currency"] or "INR").upper() != "INR"), "stopped_at": OPEN_DOCUMENTS if len(found) > OPEN_DOCUMENTS else None}
