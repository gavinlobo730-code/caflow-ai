"""What the companies of a group owe and sell each other, read from both companies' books where both are kept here (POST-B-191).

A company is found in another's customer or supplier list by its PAN, which names the person whatever the branch or the spelling (a GSTIN carries it). Both
sides are shown: AS 21, paragraphs 16 and 17 take what is between them out in full, and where the two books do not agree, that is for a person to settle
before it can be. Nothing is taken out by this; it is what an adjustment is started from.

Of a jointly controlled company only the client's share of each line is in the group (AS 27, paragraph 30), so that share of what is between them is what can be taken out.
None of an associate's sales, purchases or debts is in the group's figures, so an associate is not compared, and is said (POST-A-982).
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from core.authz import can_access_client
from core.db_paging import fetch_all
from core.ist_clock import fy_bounds
from domain.accounting.opening_documents import without_carried_over
from domain.consolidation import group as g
from domain.consolidation.holding import WHOLE, part
from services.consolidation import records
from services.customer_statement_service import customer_statement_service
from services.vendor_statement_service import vendor_statement_service

_NOT_A_DOCUMENT = ("draft", "cancelled")


def _pan(row: dict) -> Optional[str]:
    pan, gstin = str(row.get("pan") or "").strip().upper(), str(row.get("gstin") or "").strip().upper()
    return pan or (gstin[2:12] if len(gstin) == 15 else None)


def _is(row: dict, pan: str) -> bool:
    gstin = str(row.get("gstin") or "").strip().upper()
    return str(row.get("pan") or "").strip().upper() == pan or (len(gstin) == 15 and gstin[2:12] == pan)


def _customers(db: Any, firm_id: str, client_id: str, pan: str) -> list[dict]:
    rows = fetch_all(lambda: db.table("customers").select("id, name, pan, gstin").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                     label="consolidation.customers", strict=True)
    return [r for r in rows if _is(r, pan)]


def _vendors(db: Any, firm_id: str, client_id: str, pan: str) -> list[dict]:
    rows = fetch_all(lambda: db.table("vendors").select("id, name, pan, gstin").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                     label="consolidation.vendors", strict=True)
    return [r for r in rows if _is(r, pan)]


def _value(rows: Iterable[dict]) -> int:
    return sum(int(r.get("taxable_amount_paise") or 0) for r in without_carried_over(list(rows)) if (r.get("status") or "") not in _NOT_A_DOCUMENT)


def _sold(db: Any, firm_id: str, client_id: str, parties: list[str], start: str, end: str) -> int:
    return _value(fetch_all(lambda: db.table("client_sales_invoices").select("id, taxable_amount_paise, status, is_opening").eq("firm_id", firm_id)
                            .eq("client_id", client_id).in_("customer_id", parties).is_("deleted_at", "null").gte("invoice_date", start).lte("invoice_date", end),
                            "id", label="consolidation.sold", strict=True))


def _bought(db: Any, firm_id: str, client_id: str, parties: list[str], start: str, end: str) -> int:
    return _value(fetch_all(lambda: db.table("purchase_bills").select("id, taxable_amount_paise, status, is_opening").eq("firm_id", firm_id)
                            .eq("client_id", client_id).in_("vendor_id", parties).is_("deleted_at", "null").gte("bill_date", start).lte("bill_date", end),
                            "id", label="consolidation.bought", strict=True))


def _companies(db: Any, firm_id: str, client_id: str, financial_year: str, current_user: dict) -> tuple[list[dict], list[str]]:
    """The members of the group whose books are kept here and may be read, the parent first; and what stops the rest."""
    start, end = fy_bounds(financial_year)
    here = [m for m in records.members(db, firm_id, client_id)
            if m.get("member_client_id") and str(m["control_from"])[:10] <= end and (not m.get("control_to") or str(m["control_to"])[:10] >= start)]
    named = {str(m["member_client_id"]): str(m["name"]) for m in here if m["kind"] != g.ASSOCIATE}
    share = {str(m["member_client_id"]): int(m["holding_bps"]) for m in here if m["kind"] == g.JOINT_VENTURE}
    said = [f"{m['name']} is an associate, so what it sold, bought and owes is not in the group's figures and none of it is taken out. Of a profit still unrealised between "
            "you, the group's share comes out (AS 23, paragraph 13), and is an adjustment to state." for m in here if m["kind"] == g.ASSOCIATE]
    said += [f"{name}'s books are not among your clients, so they are not read." for cid, name in named.items() if not can_access_client(current_user, cid)]
    ids = [client_id, *(cid for cid in named if can_access_client(current_user, cid))]
    rows = {str(r["id"]): r for r in (db.table("clients").select("id, client_name, legal_name, pan, gstin").eq("firm_id", firm_id).in_("id", ids).execute().data or [])}
    out = []
    for cid in ids:
        row = rows.get(cid)
        if not row:
            continue
        name, pan = named.get(cid) or row.get("legal_name") or row.get("client_name"), _pan(row)
        if not pan:
            said.append(f"{name} has no PAN on record, so it cannot be found in the others' books.")
        out.append({"client_id": cid, "name": name, "pan": pan, "share_bps": share.get(cid, WHOLE)})
    return out, said


def _in_the_group(paise: int, seller: dict, buyer: dict) -> int:
    """How much of an amount between two companies is in the group's figures: all of it, but for a jointly controlled company, which is in at the client's share."""
    return part(part(paise, seller["share_bps"]), buyer["share_bps"])


def what_is_between(db: Any, *, client_id: str, financial_year: str, current_user: dict) -> dict:
    """Each pair that dealt with each other in the year or owed at its end: what the seller's books say and what the buyer's do."""
    firm_id = current_user["firm_id"]
    start, end = fy_bounds(financial_year)
    companies, said = _companies(db, firm_id, client_id, financial_year, current_user)
    pairs = []
    for seller in companies:
        for buyer in companies:
            if seller is buyer:
                continue
            as_customer = _customers(db, firm_id, seller["client_id"], buyer["pan"]) if buyer["pan"] else []
            as_supplier = _vendors(db, firm_id, buyer["client_id"], seller["pan"]) if seller["pan"] else []
            if not as_customer and not as_supplier:
                continue
            owed_to = sum(customer_statement_service.generate(db, firm_id, seller["client_id"], str(c["id"]), start, end)["closing_balance_paise"] for c in as_customer)
            owed_by = sum(vendor_statement_service.generate(db, firm_id, buyer["client_id"], str(v["id"]), start, end)["closing_balance_paise"] for v in as_supplier)
            sold = _sold(db, firm_id, seller["client_id"], [str(c["id"]) for c in as_customer], start, end) if as_customer else 0
            bought = _bought(db, firm_id, buyer["client_id"], [str(v["id"]) for v in as_supplier], start, end) if as_supplier else 0
            if not (owed_to or owed_by or sold or bought):
                continue
            pairs.append({"sold_in_the_group_paise": _in_the_group(sold, seller, buyer), "owed_in_the_group_paise": _in_the_group(owed_to, seller, buyer),
                          "jointly_controlled": [c["name"] for c in (seller, buyer) if c["share_bps"] != WHOLE], "seller": seller["name"], "buyer": buyer["name"], "seller_has_it": bool(as_customer), "buyer_has_it": bool(as_supplier),
                          "sold_paise": sold, "bought_paise": bought, "owed_to_the_seller_paise": owed_to, "owed_by_the_buyer_paise": owed_by})
    return {"financial_year": financial_year, "pairs": pairs, "notes": said}
