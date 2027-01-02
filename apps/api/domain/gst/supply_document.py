"""What a printed sales document IS, and the words the law puts on its face (POST-A-919).

Every sale printed as "TAX INVOICE (Issued under Section 31 ... read with Rule 46)", whatever was sold and whoever sold it. The texts, read from the stored Act and Rules:

  * CGST s.31(3)(c): a registered person supplying EXEMPT goods or services, or paying tax under section 10 (the composition levy), "shall issue, instead of a tax
    invoice, a bill of supply". Rule 49 lists what one holds. s.2(47) makes a nil-rated, a wholly exempt and a non-taxable supply all exempt supplies.
  * Rule 5(1)(f): a person paying under section 10 puts "composition taxable person, not eligible to collect tax on supplies" at the top of it.
  * Rule 46A: one "invoice-cum-bill of supply" may cover taxable and exempt supplies together, to an UNREGISTERED person.
  * Rule 46, the proviso on exports: the invoice carries one of two endorsements for an export or a supply to a Special Economic Zone, according to whether integrated
    tax was paid, and for an export the address of delivery and the country of destination.
  * s.31(1) and (2) speak of a REGISTERED person, so a client with no GSTIN issues no tax invoice at all.

WHAT IS NOT DECIDED HERE. A document that charges tax is never called a bill of supply, whatever else is recorded: it is a tax invoice with something wrong in it, and
`question` says what. Nothing here refuses: which of two recorded facts is the wrong one is the CA's to say.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping, Optional, Sequence

from domain.day_text import day_text
from domain.gst import ecommerce_operator, treatment
from domain.gst.delivery_challan import NO_TAX_ON_A_NON_SUPPLY
from domain.gst.irp_master_codes import COUNTRY_NAMES
from domain.gst.irn_scope import IrnScope, assess
from domain.gst.registrations import COMPOSITION
from domain.gst.supply_classification import UNTAXED_SUPPLY_TYPES
from domain.money_sentence import rupee_text

COMPOSITION_WORDS = "composition taxable person, not eligible to collect tax on supplies"
_ZERO_RATED = "SUPPLY MEANT FOR EXPORT/SUPPLY TO SEZ UNIT OR SEZ DEVELOPER FOR AUTHORISED OPERATIONS "
ON_PAYMENT = _ZERO_RATED + "ON PAYMENT OF INTEGRATED TAX"
UNDER_BOND = _ZERO_RATED + "UNDER BOND OR LETTER OF UNDERTAKING WITHOUT PAYMENT OF INTEGRATED TAX"
_WITH_PAYMENT = frozenset({treatment.EXPORT_WITH_PAYMENT, treatment.SEZ_WITH_PAYMENT})
_WITHOUT_PAYMENT = frozenset({treatment.EXPORT_WITHOUT_PAYMENT, treatment.SEZ_WITHOUT_PAYMENT})
_EXPORTS = frozenset({treatment.EXPORT_WITH_PAYMENT, treatment.EXPORT_WITHOUT_PAYMENT})
_OUTSIDE_INDIA = "96"


@dataclass(frozen=True)
class SupplyDocument:
    title: str
    #: The line under the title that names the provision, or "" where none applies.
    issued_under: str
    #: "Invoice" or "Bill of Supply", for "... No:" and "... Date:".
    label: str = "Invoice"
    #: "Taxable Value" on a tax invoice (Rule 46(k)); a bill of supply states a "value of supply" (Rule 49(g)), none of which is taxed.
    value_word: str = "Taxable Value"
    #: Words the law puts on the document's face.
    says: tuple[str, ...] = ()
    #: What this kind of document must hold and this one does not.
    not_held: tuple[str, ...] = ()
    #: Facts for the block beside the supplier, as "label: value": the invoice a note corrects, and why.
    facts: tuple[str, ...] = ()
    #: Rule 46(p)'s statement is an invoice's. Rule 53(1A) asks no such thing of a note.
    states_reverse_charge: bool = True
    #: Above the recipient's name. A note is given to them; it does not bill them.
    recipient_word: str = "Bill To"


TAX_INVOICE = SupplyDocument("TAX INVOICE", "(Issued under Section 31, CGST Act 2017 read with Rule 46, CGST Rules 2017)")
BILL_OF_SUPPLY = SupplyDocument("BILL OF SUPPLY", "(Issued under Section 31(3)(c), CGST Act 2017 read with Rule 49, CGST Rules 2017)", label="Bill of Supply", value_word="Value")
INVOICE_CUM_BILL = SupplyDocument("INVOICE-CUM-BILL OF SUPPLY", "(Issued under Section 31, CGST Act 2017 read with Rule 46A, CGST Rules 2017)")
UNREGISTERED = SupplyDocument("INVOICE", "")

#: A credit or debit note to a customer (POST-A-922). s.34(1) and (3) are about a TAX invoice and the tax on it, so a note that moves no tax cites neither.
_NOTE_TITLES = {"credit": ("CREDIT NOTE", "Credit Note", "34(1)"), "debit": ("DEBIT NOTE", "Debit Note", "34(3)")}

_AN_EXPORT_SAYS = "Rule 46, the proviso on the export of goods or services."


#: Rule 46(s), inserted by Notification 14/2022-Central Tax from the day it was published.
DECLARATION_FROM = "2022-07-05"
NO_IRN_DECLARATION = (
    "I/We hereby declare that though our aggregate turnover in any preceding financial year from 2017-18 onwards is more than the aggregate turnover notified under "
    "sub-rule (4) of rule 48, we are not required to prepare an invoice in terms of the provisions of the said sub-rule.")


def no_irn_declaration(document: SupplyDocument, *, invoice_date: str, scope: IrnScope, has_irn: bool) -> Optional[str]:
    """The declaration of Rule 46(s) (POST-A-921): on an invoice with no IRN, from a client whose RECORDED turnover was over the notified limit, where Rule 48(4) does not
    reach the supply. A turnover nobody recorded prints nothing, and neither does an invoice that needs an IRN and has none: "we are not required" would be untrue of it."""
    if has_irn or document.label != TAX_INVOICE.label or document.title == UNREGISTERED.title or str(invoice_date)[:10] < DECLARATION_FROM:
        return None
    over = scope.turnover_paise is not None and scope.threshold_paise is not None and scope.turnover_paise > scope.threshold_paise
    return NO_IRN_DECLARATION if over and scope.verdict == "not_required" else None


def _tax(row: Mapping[str, Any]) -> int:
    return sum(int(row.get(f"{head}_paise") or 0) for head in ("cgst", "sgst", "igst", "cess"))


def _supply_type(invoice: Mapping[str, Any]) -> str:
    return str(invoice.get("supply_type") or "taxable").strip().lower()


def is_exempt_supply(invoice: Mapping[str, Any]) -> bool:
    """The whole document is an exempt supply and charges nothing."""
    return _supply_type(invoice) in UNTAXED_SUPPLY_TYPES and _tax(invoice) == 0


def _treatment(invoice: Mapping[str, Any]) -> str:
    """The export or SEZ route, a place of supply outside India being an export here as it is in both returns (`gst_return_service._supply_type_on_the_gstr3b`)."""
    igst = int(invoice.get("igst_paise") or 0)
    said = treatment.treatment_for_invoice(supply_type=invoice.get("supply_type"), invoice_type=invoice.get("invoice_type"), igst_paise=igst)
    if said == treatment.REGULAR and str(invoice.get("supply_state_code") or "").strip()[:2] == _OUTSIDE_INDIA:
        return treatment.EXPORT_WITH_PAYMENT if igst > 0 else treatment.EXPORT_WITHOUT_PAYMENT
    return said


def irn_scope_of(invoice: Mapping[str, Any], *, buyer_gstin: Optional[str], highest_turnover_paise: Optional[int]) -> IrnScope:
    return assess(treatment=_treatment(invoice), recipient_gstin=buyer_gstin, invoice_date=str(invoice.get("invoice_date") or "")[:10], highest_aato_paise=highest_turnover_paise)


def _lines_with_no_tax(invoice: Mapping[str, Any], lines: Sequence[Mapping[str, Any]]) -> list[str]:
    """The numbers of the lines at a RECORDED rate of nil, where nothing else says why no tax is charged on them (reverse charge, a zero-rated supply, an operator who
    pays it). A supply that "attracts nil rate of tax" is an exempt supply (s.2(47))."""
    if invoice.get("is_reverse_charge") or invoice.get("ecommerce_supply") == ecommerce_operator.PAYS_TAX or _treatment(invoice) in _WITH_PAYMENT | _WITHOUT_PAYMENT:
        return []
    return [str(i) for i, ln in enumerate(lines, start=1) if ln.get("gst_rate_bps") is not None and int(ln["gst_rate_bps"]) == 0 and _tax(ln) == 0]


def country_of_destination(code: Optional[str]) -> Optional[str]:
    """The two-letter code an export's country is kept as (POST-A-920). A ValueError in words for one the e-invoice portal does not list, and for India: goods that stay
    here are not exported."""
    said = (code or "").strip().upper()
    if not said:
        return None
    if said == "IN" or said not in COUNTRY_NAMES:
        raise ValueError("Choose the country the goods go to from the list. India is not on it, because a supply that stays in India is not an export.")
    return said


def _delivery(invoice: Mapping[str, Any]) -> Optional[str]:
    where = " ".join(str(invoice.get("delivery_address") or "").split())
    return f"Address of Delivery: {where}" if where else None


def document_for(invoice: Mapping[str, Any], lines: Sequence[Mapping[str, Any]], *, registration_type: Optional[str], supplier_registered: bool,
                 buyer_registered: bool) -> SupplyDocument:
    """The document a sale is, saying where the goods go (POST-A-920). An export must carry the address of delivery and the country of destination, and each one it does not
    hold is named; on any other sale an address that was recorded is printed (Rule 46(e), (f) and (o)) and none is asked for."""
    kind = _kind_for(invoice, lines, registration_type=registration_type, supplier_registered=supplier_registered, buyer_registered=buyer_registered)
    address, country = _delivery(invoice), None
    lacks: list[str] = []
    if _treatment(invoice) in _EXPORTS and kind.title != UNREGISTERED.title:
        name = COUNTRY_NAMES.get(str(invoice.get("destination_country") or ""))
        country = f"Country of Destination: {name}" if name else None
        lacks = [f"{what} — {_AN_EXPORT_SAYS}" for what, held in (("Address of delivery", address), ("Country of destination", country)) if not held]
    said = tuple(words for words in (address, country) if words)
    return replace(kind, facts=kind.facts + said, not_held=kind.not_held + tuple(lacks)) if said or lacks else kind


#: A composition dealer's paper is a bill of supply with its own words on it, and a regular person's is not; only one that bears no tax could be either.
TYPE_NOT_RECORDED = ("What type of GST registration the supplier has — a person paying under section 10 issues a bill of supply that says so (CGST s.31(3)(c), "
                     "Rules 5(1)(f) and 49). Record it on the client's details.")


def _kind_for(invoice: Mapping[str, Any], lines: Sequence[Mapping[str, Any]], *, registration_type: Optional[str], supplier_registered: bool,
              buyer_registered: bool) -> SupplyDocument:
    if not supplier_registered:
        return UNREGISTERED
    tax = _tax(invoice)
    if not registration_type and tax == 0 and _treatment(invoice) not in _WITH_PAYMENT | _WITHOUT_PAYMENT:
        kind = BILL_OF_SUPPLY if is_exempt_supply(invoice) else TAX_INVOICE
        return replace(kind, not_held=(*kind.not_held, TYPE_NOT_RECORDED))
    if registration_type == COMPOSITION and tax == 0:
        return replace(BILL_OF_SUPPLY, says=(COMPOSITION_WORDS,))
    if is_exempt_supply(invoice):
        return BILL_OF_SUPPLY
    route = _treatment(invoice)
    if route in _WITH_PAYMENT | _WITHOUT_PAYMENT:
        return replace(TAX_INVOICE, says=(ON_PAYMENT if route in _WITH_PAYMENT else UNDER_BOND,))
    if tax and not buyer_registered and _lines_with_no_tax(invoice, lines):
        return INVOICE_CUM_BILL
    return TAX_INVOICE


def note_document(kind: str, note: Mapping[str, Any], *, supplier: Mapping[str, Any], buyer: Mapping[str, Any], against: Optional[Mapping[str, Any]]) -> SupplyDocument:
    """What a printed note is, with the particulars of Rule 53(1A) it holds beyond the figures, and the ones it does not. `against` is the invoice it corrects."""
    title, label, section = _NOTE_TITLES[kind]
    under = f"(Issued under Section {section}, CGST Act 2017 read with Rule 53(1A), CGST Rules 2017)" if _tax(note) and supplier.get("gstin") else ""
    number = str((against or {}).get("invoice_no") or "").strip()
    day = str((against or {}).get("invoice_date") or "")[:10]
    held = [("Against Invoice", f"{number}, dated {day_text(day)}" if number and day else number), ("Reason", str(note.get("reason") or "").replace("_", " ").strip())]
    lacks = [
        (not supplier.get("gstin"), "Supplier GSTIN — Rule 53(1A)(a)."),
        (not supplier.get("address"), "Supplier address — Rule 53(1A)(a)."),
        (not buyer.get("address"), "Address of the recipient — Rule 53(1A)(e) and (f)."),
        (not buyer.get("gstin") and not buyer.get("state_code"), "State of the recipient and its code — Rule 53(1A)(f)."),
        (not (number and day), "Serial number and date of the invoice this note corrects — Rule 53(1A)(g)."),
    ]
    where = _delivery(against or {})
    return SupplyDocument(title, under, label, value_word="Taxable Value" if _tax(note) else "Value",
                          facts=tuple(f"{k}: {v}" for k, v in held if v) + ((where,) if where else ()),
                          not_held=tuple(words for missing, words in lacks if missing), states_reverse_charge=False, recipient_word="To")


def challan_document(challan: Mapping[str, Any], *, legend: str, reason: str, missing: Sequence[str], is_supply: bool) -> SupplyDocument:
    """One of the three copies of a delivery challan (Rule 55, POST-A-922). `legend` is the copy's marking in Rule 55(2)'s own words, and `missing` the clauses of
    Rule 55(1) the challan does not hold (`delivery_challan.missing_particulars`)."""
    held = [("Reason", reason), ("Vehicle No", challan.get("vehicle_no")), ("Transporter", challan.get("transporter_name")), ("Transporter ID", challan.get("transporter_id"))]
    return SupplyDocument("DELIVERY CHALLAN", "(Issued in lieu of an invoice under Rule 55, CGST Rules 2017)", "Challan",
                          says=(legend,) if is_supply else (legend, NO_TAX_ON_A_NON_SUPPLY), facts=tuple(f"{k}: {v}" for k, v in held if str(v or "").strip()),
                          not_held=tuple(missing), states_reverse_charge=False, recipient_word="Consignee")


def question(invoice: Mapping[str, Any], lines: Sequence[Mapping[str, Any]], *, registration_type: Optional[str], buyer_registered: bool) -> Optional[str]:
    """What the CA should look at before this document is sent, or None. A warning and never a refusal."""
    tax = _tax(invoice)
    if registration_type == COMPOSITION and tax:
        return (f"This client's GST registration is recorded as paying under the composition levy, and this document charges {rupee_text(tax)} of tax. A person under that "
                "levy may not collect tax (CGST Act section 10(4)) and issues a bill of supply (section 31(3)(c)). If the client pays under it, set the lines to 0%. If it had "
                "not opted for the levy, or had left it, on this date, the document is right and the registration's type is what to correct.")
    if registration_type == COMPOSITION or _supply_type(invoice) != "taxable":
        return None
    bare = _lines_with_no_tax(invoice, lines)
    if not bare:
        return None
    which = f"Line {bare[0]} bears" if len(bare) == 1 else f"Lines {', '.join(bare)} bear"
    if not tax:
        return ("No line of this document bears tax and its Supply Type is Taxable, so it prints as a tax invoice and the return declares it as a taxable supply. If what was "
                "sold is exempt, nil-rated or outside GST, set the Supply Type to that, and it prints as a bill of supply (CGST Act section 31(3)(c)).")
    if buyer_registered:
        return (f"{which} no tax and the others do. One document may cover taxable and exempt supplies together only for a buyer who is not registered (CGST Rule 46A), and this "
                "buyer is. Raise the exempt lines on a document of their own, with the Supply Type set to exempt, which prints as a bill of supply.")
    return None
