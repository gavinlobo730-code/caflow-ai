"""Which of the client's GST registrations a document is issued or received under (POST-B-091).

WHAT THE OWNER DECIDED (29 November 2026)
    Each invoice, bill and note names its registration, defaulting to the client's main one, and the returns, the 2B reconciliation
    and the amendments split by registration. Migration 793 put `registration_gstin` on the seven documents a return reads, and the
    database refuses a GSTIN the client does not hold.

WHAT IS STORED
    None for the client's MAIN registration (`clients.gstin`), and the GSTIN itself for an ADDITIONAL one. So a document whose writer
    chose nothing, every document written before 793, and every path that does not know about registrations (the recurring
    generator, a sales order billed, an opening document, the demo seeder) all mean the main registration, by one rule, and a document
    under an additional registration keeps the number it was issued or received under (CGST Rule 46(a) prints the supplier's GSTIN).

WHAT A CHOICE CHANGES
    The STATE the client is in for this document. An invoice issued under a Karnataka registration is supplied from Karnataka, so the
    supplier's state, and with it IGST against CGST and SGST, is the registration's (`state_code`), never the main registration's.
    None means the client's own chain (`place_of_supply.supplier_state_code`), exactly as before this module.

WHAT IT DOES NOT DO
    Choosing nothing reads nothing: no request that names no registration pays for a read or meets a new refusal.
    `domain/gst/registrations.for_document` is the rule (a GSTIN the client does not hold, or an additional registration not in force
    on the document's date, is refused); this module turns its answer into what a document stores.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException

from services import client_gst_registration_service as registrations


@dataclass(frozen=True)
class DocumentRegistration:
    #: What the document's `registration_gstin` holds: None for the main registration, the GSTIN for an additional one.
    stored: Optional[str]
    #: The additional registration's state, or None for the client's own (the main registration's) chain.
    state_code: Optional[str]


#: The client's main registration: nothing stored, the client's own state.
MAIN = DocumentRegistration(stored=None, state_code=None)


#: CGST Act section 2(61): a distributor is an office that receives invoices for input services and shares their credit. A sale or an advance under it would be in no return.
DOES_NOT_SELL = ("An Input Service Distributor receives invoices for services and shares their credit. It does not sell or take advances (CGST Act section 2(61)). Choose the "
                 "registration this is issued under.")


def choose(db, firm_id: str, client_id: str, gstin: Optional[str], *, on: Optional[str], receiving: bool = False) -> DocumentRegistration:
    """What a new or edited document stores for the registration the person chose. None chosen is the main registration and reads
    nothing; a GSTIN the client does not hold, or an additional registration not in force on `on`, is a 422 in words. `receiving` is a
    supplier's bill or note, the only kind an Input Service Distributor has (POST-B-102)."""
    wanted = (gstin or "").strip().upper()
    if not wanted:
        return MAIN
    chosen = registrations.for_document(db, firm_id, client_id, wanted, on=on)
    if chosen is None or chosen.is_primary:
        return MAIN
    if chosen.files_gstr6 and not receiving:
        raise HTTPException(status_code=422, detail=DOES_NOT_SELL)
    return DocumentRegistration(stored=chosen.gstin, state_code=chosen.state_code)


def inherited(db, firm_id: str, client_id: str, original_stored: Optional[str], chosen: Optional[str], *,
              on: Optional[str], original: str, note: str, receiving: bool = False) -> DocumentRegistration:
    """A note follows the document it corrects: a credit or debit note changes the tax that document declared, which was declared in
    ITS registration's return, so the note is declared there too. Naming none takes the original's; naming the same one is the same
    choice (the main registration is stored as None, so naming the main GSTIN against a main-registration original is that choice);
    naming another is refused. The original's state is the note's: what the note stores, and the state it is supplied from."""
    stored = (original_stored or "").strip().upper() or None
    if (chosen or "").strip() and choose(db, firm_id, client_id, chosen, on=on, receiving=receiving).stored != stored:
        where = stored or "the client's main registration"
        raise HTTPException(
            status_code=422,
            detail=(f"This {note} corrects {original} recorded under {where}, so it is recorded under that registration too: the "
                    f"tax it changes was declared in that registration's return. Leave the registration as it is."))
    if stored is None:
        return MAIN
    return DocumentRegistration(stored=stored, state_code=stored[:2])


#: The two kinds of document a note corrects, and how a sentence names each.
SALES_INVOICE = "client_sales_invoices"
PURCHASE_BILL = "purchase_bills"
_ORIGINAL_WORDS = {SALES_INVOICE: "the invoice", PURCHASE_BILL: "the bill"}


def original_registration(db, firm_id: str, client_id: str, table: str, row_id: str) -> Optional[str]:
    """What the invoice or bill a note corrects stores for its registration (None: the main registration). Read under the note's own
    firm and client; the caller has already refused an original that is not this client's, so a row not found here answers None."""
    if table == SALES_INVOICE:
        query = db.table("client_sales_invoices").select("registration_gstin")
    elif table == PURCHASE_BILL:
        query = db.table("purchase_bills").select("registration_gstin")
    else:
        raise ValueError(f"a note corrects an invoice or a bill, not {table}")
    rows = query.eq("id", row_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
    return (rows[0].get("registration_gstin") if rows else None) or None


def for_note(db, firm_id: str, client_id: str, *, original_table: str, original_id: Optional[str],
             original_stored: Optional[str] = None, chosen: Optional[str], on: Optional[str], note: str) -> DocumentRegistration:
    """The registration a credit or debit note is recorded under: the original's, for a note against one (read unless the caller has
    it as `original_stored`), and the one chosen for a note against none."""
    receiving = original_table == PURCHASE_BILL
    if original_id:
        stored = original_stored if original_stored is not None else original_registration(
            db, firm_id, client_id, original_table, original_id)
        return inherited(db, firm_id, client_id, stored, chosen, on=on, original=_ORIGINAL_WORDS[original_table], note=note, receiving=receiving)
    return choose(db, firm_id, client_id, chosen, on=on, receiving=receiving)


def on_note_edit(db, firm_id: str, row: dict, data: dict, *, link_field: str, date_field: str, original_table: str,
                 cleared: bool, note: str) -> None:
    """A draft note's registration, when the edit names one, changes or takes away the document it corrects, or moves its date. Sets
    `data["registration_gstin"]` to what the note stores, or leaves `data` alone when the edit touches none of those. An issued note
    never reaches here with any of them: only its notes may change."""
    moved = bool(data.get(date_field) and row.get("registration_gstin"))
    if "registration_gstin" not in data and link_field not in data and not cleared and not moved:
        return
    client_id = row.get("client_id") or ""
    original_id = None if cleared else (data.get(link_field) or row.get(link_field))
    if "registration_gstin" in data:
        chosen = data.get("registration_gstin")
    else:
        chosen = None if original_id else row.get("registration_gstin")
    data["registration_gstin"] = for_note(db, firm_id, client_id, original_table=original_table, original_id=original_id,
                                          chosen=chosen, on=data.get(date_field) or row.get(date_field), note=note).stored
