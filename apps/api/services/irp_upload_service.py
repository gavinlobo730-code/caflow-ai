"""The books' own invoices, notes and self-invoices, read for the e-invoice portal's upload file (POST-B-115).

`domain/gst/irp_upload_file` is the shape and the rules. This reads what each document says, under the firm and the client the route proved, and answers
two things: the files, each for one GSTIN of the client, and every document asked for that is not in one, with what to correct.

IT RECORDS NOTHING ABOUT AN INVOICE. No IRN record is made and no status moves: a file that was made was not necessarily uploaded, and only the portal's
answer, brought back by the import, is an IRN.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: the CA uploads the file on the portal under the client's login. Nothing here reaches it.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from typing import Callable, Iterable, Optional

from core.db_paging import fetch_all_in
from domain.accounting import opening_documents
from domain.currency.lines_in_rupees import in_rupees, is_foreign
from domain.gst import goods_or_services, irn_cancellation, irn_scope, irp_upload_file as rule, place_of_supply, treatment
from domain.gst import registrations as reg
from domain.gst.other_charges import is_charge
from services.gst_return_service import _BILL_POSTED, _SALES_POSTED

MAX_DOCUMENTS = 500

NOT_FOUND = "It was not found for this client."
NOT_ISSUED = "It is not issued, so it has no IRN to ask for."
CARRIED_OVER = "It was carried over from the books before this product: the invoice was issued elsewhere."
HAS_AN_IRN = "It has an IRN already."

#: What each kind is read from, and the e-invoice record's column that names it.
_RECORD_COLUMN = {rule.INVOICE: "sales_invoice_id", rule.CREDIT_NOTE: "sales_credit_note_id", rule.DEBIT_NOTE: "sales_debit_note_id",
                  rule.SELF_INVOICE: "rcm_document_id"}


@dataclass
class _Read:
    """One document asked for: the file's own view of it, or why there is none."""
    kind: str
    id: str
    number: Optional[str] = None
    date: Optional[str] = None
    party: Optional[str] = None
    document: Optional[rule.Document] = None
    problem: Optional[str] = None


def _by_id(rows: Iterable[dict]) -> dict[str, dict]:
    return {str(r["id"]): r for r in rows}


def _grouped(rows: Iterable[dict], column: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r.get("sort_order") or 0, str(r.get("id")))):
        out[str(r[column])].append(r)
    return out


class _Client:
    """The client as the seller, or the buyer of a self-invoice, under each of its registrations."""

    def __init__(self, db, firm_id: str, client_id: str):
        self.row = (db.table("clients").select("id, client_name, legal_name, trade_name, gstin, state_code, address_line1, address_line2, city, pincode, "
                                               "gst_registration_type")
                    .eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data or [{}])[0]
        self.others = {str(r.get("gstin") or "").upper(): r for r in (
            db.table("client_gst_registrations").select("gstin, state_code, trade_name, address_line1, address_line2, city, pincode, registration_type")
            .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").order("created_at").execute().data or [])}

    def under(self, stored: Optional[str]) -> tuple[rule.Party, bool]:
        """The client's particulars under the registration a document names, and whether that registration is in a Special Economic Zone."""
        party, kind = self.registration(stored)
        return party, kind in (reg.SEZ_UNIT, reg.SEZ_DEVELOPER)

    def registration(self, stored: Optional[str]) -> tuple[rule.Party, Optional[str]]:
        """The client's particulars under the registration a document names, and what kind of registration it is. None named is
        the main one, and for a client with no main GSTIN the first other. The legal name is the person's whichever it is; the address is the
        registration's own, and a blank one is a gap and never the main office's."""
        main = str(self.row.get("gstin") or "").strip().upper()
        gstin = str(stored or "").strip().upper() or main or next(iter(self.others), "")
        name = self.row.get("legal_name") or self.row.get("client_name")
        at = self.row if gstin == main or gstin not in self.others else self.others[gstin]
        kind = at.get("gst_registration_type") if at is self.row else at.get("registration_type")
        address = ", ".join(str(at[k]).strip() for k in ("address_line1", "address_line2") if str(at.get(k) or "").strip())
        return rule.Party(name=name, gstin=gstin or None, address=address, place=at.get("city"), pincode=at.get("pincode"),
                          state_code=(at.get("state_code") or gstin[:2] or None), trade_name=at.get("trade_name")), kind


def _party(row: Optional[dict]) -> rule.Party:
    row = row or {}
    gstin = str(row.get("gstin") or "").strip().upper() or None
    return rule.Party(name=row.get("name"), gstin=gstin, address=row.get("address"), place=row.get("city"), pincode=row.get("pincode"),
                      state_code=(row.get("state_code") or (gstin or "")[:2] or None))


def _item(line: dict, *, foreign: bool) -> rule.Item:
    """One line, its money already in rupees. A charge for freight or packing is an item of its own to the portal, one OTH where it goes with goods."""
    charge = is_charge(line)
    taxable, discount = int(line.get("taxable_amount_paise") or 0), int(line.get("discount_paise") or 0)
    service = goods_or_services.resolve(recorded=line.get("is_service"), hsn_sac_code=line.get("hsn_sac"))[0]
    price = (rule.price_that_covers(taxable + discount, line.get("quantity")) if foreign else int(line.get("rate_paise") or 0) * 10)
    return rule.Item(
        description=line.get("description"), code=line.get("hsn_sac"), quantity=line.get("quantity"),
        unit="OTH" if charge and service is False else line.get("unit"), unit_price_mils=price, taxable_paise=taxable,
        rate_bps=int(line.get("gst_rate_bps") or 0), igst_paise=int(line.get("igst_paise") or 0), cgst_paise=int(line.get("cgst_paise") or 0),
        sgst_paise=int(line.get("sgst_paise") or 0), cess_paise=int(line.get("cess_paise") or 0), cess_rate_bps=int(line.get("cess_rate_bps") or 0),
        cess_specific_paise_per_unit=int(line.get("cess_specific_paise_per_unit") or 0), is_service=line.get("is_service"))


def _customers(db, firm_id: str, rows: Iterable[dict]) -> dict[str, dict]:
    return _by_id(fetch_all_in(lambda: db.table("customers").select("id, name, gstin, address, city, state, pincode, state_code").eq("firm_id", firm_id),
                               "id", {str(r["customer_id"]) for r in rows if r.get("customer_id")}, key="id", label="irp_upload.customers"))


def _sale(kind: str, row: dict, lines: list[dict], customer: Optional[dict], client: _Client, *, against: Optional[dict] = None) -> rule.Document:
    """A sales invoice, or a note to a customer, which says nothing of what kind of supply it is: the invoice it is against does (CGST s.34)."""
    supply = against if against is not None else row
    export_or_not = treatment.treatment_for_invoice(supply_type=supply.get("supply_type"), invoice_type=supply.get("invoice_type"),
                                                    igst_paise=int(row.get("igst_paise") or 0))
    ours, sez = client.under(row.get("registration_gstin"))
    number, day = {rule.INVOICE: ("invoice_no", "invoice_date"), rule.CREDIT_NOTE: ("credit_note_no", "credit_note_date"),
                   rule.DEBIT_NOTE: ("debit_note_no", "debit_note_date")}[kind]
    where, _source = place_of_supply.recipient_place_of_supply(stated=supply.get("supply_state_code"), customer=customer, supplier_state=ours.state_code)
    return rule.Document(
        kind=kind, number=row.get(number), date=str(row.get(day) or "")[:10], supply_type=rule.SUPPLY_TYPE[export_or_not], client=ours,
        party=_party(customer), place_of_supply=where, items=[_item(ln, foreign=is_foreign(row)) for ln in in_rupees(row, lines)],
        # What the buyer owes less the income tax collected from them, which is no part of the value of the supply (GSTN's e-invoice questions and answers, No. 49).
        total_paise=int(row.get("total_paise") or 0) - int(row.get("tcs_paise") or 0), round_off_paise=int(row.get("round_off_paise") or 0),
        reverse_charge=bool(supply.get("is_reverse_charge")), client_is_sez=sez,
        shipping_bill_no=supply.get("shipping_bill_no"), shipping_bill_date=str(supply.get("shipping_bill_date") or "")[:10] or None,
        port_code=supply.get("port_code"), destination_country=supply.get("destination_country"), currency=supply.get("txn_currency"),
        ecommerce_supply=supply.get("ecommerce_supply"), ecommerce_gstin=supply.get("ecommerce_gstin"),
        against=(str(against["invoice_no"]), str(against.get("invoice_date") or "")[:10]) if against and against.get("invoice_no") else None)


def _invoice_rows(db, firm_id: str, client_id: str, ids: Iterable[str]) -> list[dict]:
    return fetch_all_in(
        lambda: db.table("client_sales_invoices").select(
            "id, client_id, customer_id, invoice_no, invoice_date, status, is_opening, registration_gstin, supply_type, invoice_type, supply_state_code, "
            "is_reverse_charge, txn_currency, txn_taxable, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, round_off_paise, "
            "total_paise, tcs_paise, shipping_bill_no, shipping_bill_date, port_code, destination_country, ecommerce_supply, ecommerce_gstin, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id),
        "id", ids, key="id", label="irp_upload.invoices")


def _invoices(db, firm_id: str, client_id: str, ids: list[str], client: _Client) -> dict[str, _Read]:
    rows = [r for r in _invoice_rows(db, firm_id, client_id, ids) if not r.get("deleted_at")]
    lines = _grouped(fetch_all_in(lambda: db.table("client_sales_invoice_lines").select("*"), "sales_invoice_id", [r["id"] for r in rows], key="id",
                                  label="irp_upload.invoice_lines"), "sales_invoice_id")
    customers, out = _customers(db, firm_id, rows), {}
    for r in rows:
        customer = customers.get(str(r.get("customer_id")))
        read = _Read(rule.INVOICE, str(r["id"]), r.get("invoice_no"), str(r.get("invoice_date") or "")[:10], (customer or {}).get("name"))
        if r.get("status") not in _SALES_POSTED:
            read.problem = NOT_ISSUED
        elif opening_documents.carried_over(r):
            read.problem = CARRIED_OVER
        else:
            read.document = _sale(rule.INVOICE, r, lines.get(read.id, []), customer, client)
        out[read.id] = read
    return out


def _notes(db, firm_id: str, client_id: str, ids: list[str], client: _Client, kind: str) -> dict[str, _Read]:
    credit = kind == rule.CREDIT_NOTE
    if credit:
        rows = fetch_all_in(lambda: db.table("credit_notes").select(
            "id, customer_id, sales_invoice_id, credit_note_no, credit_note_date, registration_gstin, status, taxable_amount_paise, igst_paise, cgst_paise, "
            "sgst_paise, cess_paise, total_paise, txn_currency, txn_taxable")
                            .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), "id", ids, key="id", label="irp_upload.credit_notes")
        lines = _grouped(fetch_all_in(lambda: db.table("credit_note_lines").select("*"), "credit_note_id", [r["id"] for r in rows], key="id",
                                      label="irp_upload.credit_note_lines"), "credit_note_id")
    else:
        rows = fetch_all_in(lambda: db.table("sales_debit_notes").select(
            "id, customer_id, sales_invoice_id, debit_note_no, debit_note_date, registration_gstin, status, taxable_amount_paise, igst_paise, cgst_paise, "
            "sgst_paise, cess_paise, total_paise, txn_currency, txn_taxable")
                            .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), "id", ids, key="id", label="irp_upload.debit_notes")
        lines = _grouped(fetch_all_in(lambda: db.table("sales_debit_note_lines").select("*"), "debit_note_id", [r["id"] for r in rows], key="id",
                                      label="irp_upload.debit_note_lines"), "debit_note_id")
    against = _by_id(_invoice_rows(db, firm_id, client_id, {str(r["sales_invoice_id"]) for r in rows if r.get("sales_invoice_id")}))
    customers, out = _customers(db, firm_id, rows), {}
    for r in rows:
        customer = customers.get(str(r.get("customer_id")))
        read = _Read(kind, str(r["id"]), r.get("credit_note_no" if credit else "debit_note_no"),
                     str(r.get("credit_note_date" if credit else "debit_note_date") or "")[:10], (customer or {}).get("name"))
        if r.get("status") != "issued":
            read.problem = NOT_ISSUED
        else:
            read.document = _sale(kind, r, lines.get(read.id, []), customer, client, against=against.get(str(r.get("sales_invoice_id")), {}))
        out[read.id] = read
    return out


def _self_invoices(db, firm_id: str, client_id: str, ids: list[str], client: _Client) -> dict[str, _Read]:
    """A self-invoice carries no lines of its own: they are its bill's, which it was made from. Where the two no longer come to one total the file's own
    check says so."""
    rows = [r for r in fetch_all_in(
        lambda: db.table("rcm_documents").select("id, kind, vendor_id, purchase_bill_id, document_no, document_date, taxable_paise, igst_paise, cgst_paise, "
                                                 "sgst_paise, cess_paise").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
        "id", ids, key="id", label="irp_upload.self_invoices") if r.get("kind") == "self_invoice"]
    bills = _by_id(fetch_all_in(
        lambda: db.table("purchase_bills").select("id, status, registration_gstin, txn_currency, txn_taxable, taxable_amount_paise, igst_paise, cgst_paise, "
                                                  "sgst_paise, cess_paise").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
        "id", {str(r["purchase_bill_id"]) for r in rows if r.get("purchase_bill_id")}, key="id", label="irp_upload.bills"))
    lines = _grouped(fetch_all_in(lambda: db.table("purchase_bill_lines").select("*"), "bill_id", list(bills), key="id", label="irp_upload.bill_lines"), "bill_id")
    vendors = _by_id(fetch_all_in(
        lambda: db.table("vendors").select("id, name, address, city, pincode, state_code, residential_status, country_of_residence").eq("firm_id", firm_id),
        "id", {str(r["vendor_id"]) for r in rows if r.get("vendor_id")}, key="id", label="irp_upload.vendors"))
    out = {}
    for r in rows:
        bill, vendor = bills.get(str(r.get("purchase_bill_id")), {}), vendors.get(str(r.get("vendor_id")), {})
        supply_type, unsaid = irn_scope.self_invoice_irp_type(vendor.get("residential_status"))
        read = _Read(rule.SELF_INVOICE, str(r["id"]), r.get("document_no"), str(r.get("document_date") or "")[:10], vendor.get("name"))
        ours, _sez = client.under(bill.get("registration_gstin"))
        if bill.get("status") not in _BILL_POSTED:
            read.problem = "The bill it was made from is not on the books, so what it charges cannot be read."
        elif supply_type is None:
            read.problem = unsaid
        else:
            read.document = rule.Document(
                kind=rule.SELF_INVOICE, number=read.number, date=read.date or "", supply_type=supply_type,
                client=ours, party=_party(vendor), place_of_supply=ours.state_code,
                items=[_item(ln, foreign=is_foreign(bill)) for ln in in_rupees(bill, lines.get(str(bill["id"]), []))],
                total_paise=sum(int(r.get(k) or 0) for k in ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise", "cess_paise")),
                reverse_charge=True, origin_country=vendor.get("country_of_residence"))
        out[read.id] = read
    return out


_READERS: dict[str, Callable[..., dict[str, _Read]]] = {
    rule.INVOICE: _invoices,
    rule.CREDIT_NOTE: partial(_notes, kind=rule.CREDIT_NOTE),
    rule.DEBIT_NOTE: partial(_notes, kind=rule.DEBIT_NOTE),
    rule.SELF_INVOICE: _self_invoices,
}


#: What a sentence calls each kind.
_WORD = {rule.INVOICE: "invoice", rule.CREDIT_NOTE: "credit note", rule.DEBIT_NOTE: "debit note", rule.SELF_INVOICE: "self-invoice"}


def _why_not_again(db, firm_id: str, kind: str, ids: list[str]) -> dict[str, str]:
    """The documents the portal takes no more: one with a live IRN, and one whose IRN was cancelled (POST-A-932)."""
    column = _RECORD_COLUMN[kind]
    records = fetch_all_in(
        lambda: db.table("einvoice_records").select("id, status, irn, sales_invoice_id, sales_credit_note_id, sales_debit_note_id, rcm_document_id")
        .eq("firm_id", firm_id), column, ids, key="id", label="irp_upload.records")
    out = {str(r[column]): irn_cancellation.number_is_spent(_WORD[kind]) for r in records if irn_cancellation.cancelled_irn([r])}
    return out | {str(r[column]): HAS_AN_IRN for r in records if r.get("status") == "generated" and str(r.get("irn") or "").strip()}


def make(db, firm_id: str, client_id: str, asked: list[tuple[str, str]], *, today: str) -> dict:
    """The files for the documents asked for, and every document with whether it is in one."""
    client = _Client(db, firm_id, client_id)
    wanted: dict[str, list[str]] = {}
    for kind, one in dict.fromkeys(asked):
        wanted.setdefault(kind, []).append(one)
    reads: list[_Read] = []
    for kind, ids in wanted.items():
        found, taken = _READERS[kind](db, firm_id, client_id, ids, client), _why_not_again(db, firm_id, kind, ids)
        for one in ids:
            read = found.get(one) or _Read(kind, one, problem=NOT_FOUND)
            if one in taken and read.document is not None:
                read.problem, read.document = taken[one], None
            reads.append(read)

    said, ready = [], defaultdict(list)
    for r in sorted(reads, key=lambda r: (r.date or "", r.number or "", r.id)):
        why = [r.problem] if r.problem else rule.problems(r.document, today) if r.document is not None else [NOT_FOUND]
        said.append({"kind": r.kind, "id": r.id, "number": r.number, "date": r.date, "party": r.party, "ready": not why, "problems": why})
        if not why and r.document is not None:
            ready[r.document.client.gstin].append(r.document)
    files = []
    for gstin, docs in sorted(ready.items()):
        parts = rule.files(docs, today)
        for n, (text, held) in enumerate(parts, 1):
            files.append({"name": f"einvoice-{gstin}-{today}" + (f"-{n}" if len(parts) > 1 else "") + ".json", "gstin": gstin,
                          "documents": len(held), "content": text})
    return {"documents": said, "files": files, "ready": sum(d["ready"] for d in said), "left_out": sum(not d["ready"] for d in said),
            "not_proven": rule.NOT_PROVEN}
