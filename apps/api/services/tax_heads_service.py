"""Whether a document's tax is IGST, or CGST with SGST, for every document but the invoice itself (POST-A-998).

A credit or debit note, a quotation, an order, a challan that is a supply and a sale of an asset each had a box, "Inter-State", that started unticked, and an unticked
box was read as the answer: a note to a customer in another State took CGST and SGST, the wrong heads in the return, on nobody's word. The two States are on record,
so they are asked.

THE ORDER
    1. The document a note corrects. CGST Act section 34 corrects the tax THAT document charged, so the note is in its heads, whatever is ticked.
    2. What the person said. A supply may be somewhere other than the customer (a hotel, a building), and no record shows it.
    3. The two States on record (`domain/gst/inter_state`), with section 7(2) and (4) before them for a supplier outside India.
    4. Nobody: then a document with tax on it is refused, in the words of what to record. One with no tax has no heads to choose, and is saved.

The sales invoice and the purchase bill have rules of their own (the invoice states its place of supply and kind of supply) and take step 4 from here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal, Mapping, Optional

from fastapi import HTTPException

from domain.gst import inter_state
from domain.gst import place_of_supply as pos

Side = Literal["sale", "purchase"]


@dataclass(frozen=True)
class TaxHeads:
    #: None: not known, and `said` is what to record.
    inter_state: Optional[bool]
    said: str
    #: What answered: the document a note corrects, the person, the two States, or nothing.
    by: Literal["document", "person", "states", "nobody"]

    def as_dict(self) -> dict[str, Any]:
        return {"inter_state": self.inter_state, "said": self.said, "by": self.by}


def bears_tax(lines: Iterable[Mapping[str, Any]]) -> bool:
    """Whether any line, as a person typed it or as it is stored, carries a GST rate. A line that names none has none to split."""
    return any(float(ln.get("gst_rate_percent") or 0) > 0 or int(ln.get("gst_rate_bps") or 0) > 0 for ln in lines)


def settled(inter: Optional[bool], said: str, *, taxed: bool) -> bool:
    """The answer a document is saved with. Not known and taxed is refused."""
    if inter is None and taxed:
        raise HTTPException(status_code=422, detail=said)
    return bool(inter)


def _customer_row(db: Any, firm_id: str, client_id: str, customer_id: Optional[str]) -> dict:
    rows = (db.table("customers").select(f"id, {pos.CUSTOMER_COLUMNS}").eq("id", str(customer_id)).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data
            if customer_id else None)
    return rows[0] if rows else {}


def _who_ordered(db: Any, firm_id: str, client_id: str, order_id: Optional[str]) -> Optional[str]:
    """The customer of the sales order a challan delivers, for one that names the order alone."""
    if not order_id:
        return None
    rows = db.table("sales_orders").select("customer_id").eq("firm_id", firm_id).eq("client_id", client_id).eq("id", order_id).limit(1).execute().data or []
    return rows[0].get("customer_id") if rows else None


def _supplier_row(db: Any, firm_id: str, client_id: str, vendor_id: Optional[str]) -> dict:
    rows = (db.table("vendors").select("id, gstin, state_code, residential_status").eq("id", str(vendor_id)).eq("firm_id", firm_id).eq("client_id", client_id).limit(1)
            .execute().data if vendor_id else None)
    return rows[0] if rows else {}


def _corrected(db: Any, firm_id: str, client_id: str, side: Side, document_id: str) -> Optional[bool]:
    """Whether the invoice or bill a note corrects is in IGST; None where there is no such document."""
    invoice_or_bill = (db.table("client_sales_invoices").select("id, is_interstate").eq("id", str(document_id)).eq("firm_id", firm_id).eq("client_id", client_id) if side == "sale"
                       else db.table("purchase_bills").select("id, is_interstate").eq("id", str(document_id)).eq("firm_id", firm_id).eq("client_id", client_id))
    rows = invoice_or_bill.limit(1).execute().data
    return bool(rows[0].get("is_interstate")) if rows else None


def _client_state(db: Any, firm_id: str, client_id: str, registration_state: Optional[str]) -> Optional[str]:
    if registration_state:
        return registration_state
    rows = db.table("clients").select("gstin, state_code").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data
    return pos.supplier_state_code(rows[0] if rows else None)


def vendor_state_of(vendor: Mapping[str, Any]) -> Optional[str]:
    """A supplier's State: the one recorded, else the first two characters of the GSTIN."""
    code = (vendor.get("state_code") or "").strip()
    return code or (vendor.get("gstin") or "").strip()[:2] or None


def heads_of(db: Any, firm_id: str, client_id: str, *, side: Side, party_id: Optional[str], document_id: Optional[str] = None, said: Optional[bool] = None,
             registration_state: Optional[str] = None, place: Optional[str] = None) -> TaxHeads:
    """The heads of one document, in the order above. `place` is the place of supply the document states, where it has one."""
    if document_id:
        original = _corrected(db, firm_id, client_id, side, document_id)
        if original is not None:
            what = "invoice" if side == "sale" else "bill"
            tax = "IGST" if original else "CGST and SGST"
            return TaxHeads(original, f"The {what} it corrects is in {tax}, so this is too (CGST Act section 34).", "document")
    if said is not None:
        return TaxHeads(said, "As you chose.", "person")
    client_state = _client_state(db, firm_id, client_id, registration_state)
    if side == "sale":
        customer = _customer_row(db, firm_id, client_id, party_id)
        where, source = pos.recipient_place_of_supply(stated=place, customer=customer, supplier_state=client_state)
        inter, why = inter_state.is_inter_state(gst_treatment=None, supplier_state_code=client_state, place_of_supply=where or None)
        if source == pos.SOURCE_SUPPLIER_STATE and party_id:
            why = ("No address is recorded for the customer, so the place of supply is this client's own State, and the tax is CGST and SGST "
                   "(IGST Act sections 10(1)(ca) and 12(2)(b)). Record the customer's State if it is another.")
    else:
        vendor = _supplier_row(db, firm_id, client_id, party_id)
        inter, why = inter_state.of_a_purchase(vendor, vendor_state=vendor_state_of(vendor), client_state=client_state)
    return TaxHeads(inter, why, "nobody" if inter is None else "states")


def settle(db: Any, firm_id: str, client_id: str, *, side: Side, party_id: Optional[str], lines: Iterable[Mapping[str, Any]], document_id: Optional[str] = None,
           said: Optional[bool] = None, registration_state: Optional[str] = None, place: Optional[str] = None) -> bool:
    """Whether the document is inter-State, or the refusal of one that carries tax where it is not known."""
    found = heads_of(db, firm_id, client_id, side=side, party_id=party_id, document_id=document_id, said=said, registration_state=registration_state, place=place)
    return settled(found.inter_state, found.said, taxed=bears_tax(lines))


#: What a challan is asked where its States do not answer. The e-way bill of goods sent for job work turns on it whatever they are worth (CGST Rule 138(1), third
#: proviso), and so does the place of supply the challan must print (CGST Rule 55(1)(viii)), so one that carries no tax is asked as well.
_SAY_IT = "Choose \"Yes, to another State\" or \"No, inside one State\" on the challan"


def movement(db: Any, firm_id: str, client_id: str, challan: Mapping[str, Any]) -> TaxHeads:
    """Whether the goods of a delivery challan go to another State: what the person said, else the place it states, else where the consignee's GSTIN, the customer and the
    job worker are. Two of them in different States, or none on record, is no answer."""
    said = challan.get("is_inter_state")
    if said is not None:
        return TaxHeads(bool(said), "As you chose.", "person")
    here = _client_state(db, firm_id, client_id, None)
    if not here:
        return TaxHeads(None, f"No State is recorded for this client, so whether the goods go to another State is not known. {_SAY_IT}, or record it first.", "nobody")
    place = (challan.get("place_of_supply") or "").strip()
    buyer = challan.get("customer_id") or _who_ordered(db, firm_id, client_id, challan.get("order_id"))
    customer, _source = pos.recipient_place_of_supply(stated=None, customer=_customer_row(db, firm_id, client_id, buyer), supplier_state=None)
    they_are_in = {place} if place else {
        state for state in (pos.supplier_state_code({"gstin": challan.get("consignee_gstin")}), customer, vendor_state_of(_supplier_row(db, firm_id, client_id, challan.get("vendor_id"))))
        if state}
    crosses = {state != here for state in they_are_in}
    if len(crosses) == 1:
        inter = crosses.pop()
        return TaxHeads(inter, f"The goods go from State {here} to State {', '.join(sorted(they_are_in))}." if inter else f"The goods stay in State {here}.", "states")
    why = ("The consignee's GSTIN and the party are in different States" if crosses else "No State is recorded for the person the goods go to")
    return TaxHeads(None, f"{why}, so whether the goods go to another State is not known. {_SAY_IT}.", "nobody")


def of_a_movement(db: Any, firm_id: str, client_id: str, challan: Mapping[str, Any]) -> bool:
    """The same, as a challan is saved with it."""
    found = movement(db, firm_id, client_id, challan)
    return settled(found.inter_state, found.said, taxed=True)


def of_an_edited_order(db: Any, firm_id: str, *, side: Side, row: Mapping[str, Any], fields: Mapping[str, Any], lines: list) -> bool:
    """A quotation or an order whose lines are being replaced. What it was stays unless the edit says otherwise, or moves the party or the place."""
    said = fields.get("is_inter_state")
    if said is None and not any(fields.get(key) not in (None, row.get(key)) for key in ("customer_id", "vendor_id", "place_of_supply", "supply_state_code")):
        said = bool(row.get("is_inter_state"))
    now = {**row, **fields}
    return settle(db, firm_id, str(row.get("client_id") or ""), side=side, party_id=now.get("customer_id") or now.get("vendor_id"), lines=lines, said=said,
                  place=now.get("supply_state_code") or now.get("place_of_supply"))


#: The party and the document a note names, by side.
_A_NOTES_OWN = {"sale": ("customer_id", "sales_invoice_id"), "purchase": ("vendor_id", "purchase_bill_id")}


def of_a_new_note(db: Any, firm_id: str, client_id: str, *, side: Side, data: Mapping[str, Any]) -> bool:
    """A credit or debit note as it is made. Its party and its document have been proved the client's by then."""
    party, link = _A_NOTES_OWN[side]
    return settle(db, firm_id, client_id, side=side, party_id=data.get(party), lines=data.get("lines") or [], document_id=data.get(link), said=data.get("is_interstate"),
                  registration_state=(data.get("registration_gstin") or "")[:2] or None)


def of_an_edited_note(db: Any, firm_id: str, *, side: Side, note: Mapping[str, Any], data: dict, lines: Optional[list], cleared: bool) -> None:
    """The same for a draft being edited: puts `is_interstate` on `data` where the edit can change it, and nothing where it cannot.

    The tax on every line follows the heads, so an edit that would change them without sending the lines is refused and not half done. An issued note keeps its
    party, its document and its tax, so nothing is asked of it."""
    if str(note.get("status") or "draft").lower() != "draft":
        return
    party, link = _A_NOTES_OWN[side]
    moved = any(key in data and data[key] != note.get(key) for key in (party, link, "registration_gstin", "is_interstate")) or cleared
    if lines is None and not moved:
        return
    now = {**note, **data}
    said = data.get("is_interstate")
    found = heads_of(db, firm_id, str(note.get("client_id") or ""), side=side, party_id=now.get(party), document_id=None if cleared else now.get(link),
                     said=bool(note.get("is_interstate")) if said is None and not moved else said, registration_state=(now.get("registration_gstin") or "")[:2] or None)
    taxed = bears_tax(lines) if lines is not None else int(note.get("total_gst_paise") or 0) > 0
    inter = settled(found.inter_state, found.said, taxed=taxed)
    if lines is None and taxed and inter != bool(note.get("is_interstate")):
        raise HTTPException(status_code=422, detail=f"This changes the tax on every line of the note. {found.said} Send the lines with it and the tax is worked out again.")
    data["is_interstate"] = inter
