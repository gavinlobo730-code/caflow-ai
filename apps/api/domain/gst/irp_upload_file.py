"""The file the e-invoice portal takes for many documents at once, and what each document still needs before it can go in it (POST-B-115).

WHAT IT IS. The portal's bulk upload takes a JSON list, one entry per document, in the shape of its own schema (version 1.1). The CA uploads it under
the client's login; the portal checks each document, signs it and gives the IRN. This module writes the list. It reaches no portal, gives no IRN and
records none: the result is brought back by the import that already exists (`domain/gst/irn_import`).

WHAT IT RESTS ON, all read and stored in `docs/compliance/sources/e-invoice/`:
    `irp-bulk-schema-and-rules-1.01.txt`     the portal's attributes, JSON schema, validations and sample, of the owner's download of 26-12-2026;
    `irp-tool-format-a.txt`                  the code by which the portal's own Excel tool writes a sale, a credit note and a debit note, and every
                                             message it refuses one with;
    `irp-tool-format-e-rcm-self-invoice.txt` the same for a self-invoice under reverse charge, where the CLIENT is the buyer and the supplier, who is
                                             not registered, is the seller.
The keys, their order and what a blank is written as are that code's. The earlier refusal to build this file (GST-32) was about not guessing what a
field MEANS; the portal's code answers that field by field.

A DOCUMENT THAT CANNOT BE WRITTEN TRULY IS LEFT OUT AND SAYS WHY. `problems` names each thing in words and where to correct it, and `entry` refuses a
document that has one. A sale on reverse charge is left out whole: our invoice states no rate for it, and the portal asks for the rate and the tax the
customer owes.

WHAT IS NOT WRITTEN: the transporter's particulars (an e-way bill is its own file), and a phone number or e-mail (optional, and a person's).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, Decimal
from typing import Any, Optional

from domain.day_text import day_text
from domain.gst import compensation_cess, ecommerce_operator, goods_or_services, gstin, irp_validations, uqc
from domain.gst import treatment as _treatment
from domain.gst.irp_master_codes import COUNTRY_CODES, CURRENCY_CODES, PORT_CODES, STATE_CODES
from domain.gst.irn_scope import RCMDOM, RCMIMP, SELF_INVOICE_IRP_ACCEPTS_FROM
from domain.gst.money import paise_to_rupees_2dp
from domain.money_sentence import rupee_text

VERSION = "1.1"
INVOICE, CREDIT_NOTE, DEBIT_NOTE, SELF_INVOICE = "invoice", "credit_note", "debit_note", "self_invoice"
KINDS = (INVOICE, CREDIT_NOTE, DEBIT_NOTE, SELF_INVOICE)
_TYPE = {INVOICE: "INV", CREDIT_NOTE: "CRN", DEBIT_NOTE: "DBN", SELF_INVOICE: "INV"}

#: What a supply is, in the portal's word for it.
SUPPLY_TYPE = {
    _treatment.REGULAR: "B2B",
    _treatment.SEZ_WITH_PAYMENT: "SEZWP",
    _treatment.SEZ_WITHOUT_PAYMENT: "SEZWOP",
    _treatment.EXPORT_WITH_PAYMENT: "EXPWP",
    _treatment.EXPORT_WITHOUT_PAYMENT: "EXPWOP",
    _treatment.DEEMED_EXPORT: "DEXP",
}
_EXPORT = frozenset({"EXPWP", "EXPWOP"})
_SEZ = frozenset({"SEZWP", "SEZWOP"})
_SELF = frozenset({RCMDOM, RCMIMP})

UNREGISTERED = "URP"
OTHER_COUNTRIES, OTHER_TERRITORY = "96", "97"
OUTSIDE_PIN = 999999
#: "IRN requests with Document Date from 01/04/2025 only will be accepted" (the portal's validation 9).
ACCEPTS_FROM = "2025-04-01"
MAX_ITEMS = 1000
MAX_BYTES = 2 * 1024 * 1024

NOT_PROVEN = ("This file is written the way the portal's own Excel tool writes it, and its rules are checked here first. No file made here has been "
              "loaded on the portal yet, so load a small one first. The portal still checks what only it can: that each GSTIN is active, that a pincode "
              "belongs to its State, and that an HSN or SAC code is on its list.")

_FORBIDDEN = re.compile(r'["\\]')
#: The schema's own expression for a document number. The portal's other door, the API, takes small letters too; this file does not.
_NUMBER = re.compile(r"^[A-Z1-9][A-Z0-9/-]{0,15}$")


@dataclass(frozen=True)
class Party:
    name: Optional[str]
    gstin: Optional[str]
    address: Optional[str]
    place: Optional[str]
    pincode: Optional[str]
    state_code: Optional[str]
    trade_name: Optional[str] = None


@dataclass(frozen=True)
class Item:
    description: Optional[str]
    code: Optional[str]
    quantity: Any
    unit: Optional[str]
    #: In thousandths of a rupee, which is as fine as the portal takes a price: a bill in another currency rarely comes to a whole number of paise.
    unit_price_mils: int
    taxable_paise: int
    rate_bps: int
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    cess_paise: int = 0
    cess_rate_bps: int = 0
    cess_specific_paise_per_unit: int = 0
    is_service: Optional[bool] = None


@dataclass(frozen=True)
class Document:
    kind: str
    number: Optional[str]
    date: str
    supply_type: str
    client: Party
    party: Party
    place_of_supply: Optional[str]
    items: list[Item] = field(default_factory=list)
    total_paise: int = 0
    round_off_paise: int = 0
    reverse_charge: bool = False
    #: The registration it is issued under is a Special Economic Zone unit's or developer's.
    client_is_sez: bool = False
    shipping_bill_no: Optional[str] = None
    shipping_bill_date: Optional[str] = None
    port_code: Optional[str] = None
    currency: Optional[str] = None
    #: Where an export goes, two letters (POST-A-920). The portal does not require it.
    destination_country: Optional[str] = None
    #: A self-invoice for a service from outside India: the supplier's country, two letters.
    origin_country: Optional[str] = None
    #: The invoice a note is against: its number and date.
    against: Optional[tuple[str, str]] = None
    #: A supply through an e-commerce operator (`ecommerce_operator`) and the number beside it. A note has its invoice's.
    ecommerce_supply: Optional[str] = None
    ecommerce_gstin: Optional[str] = None


# ── reading one value ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _text(value) -> str:
    return " ".join(str(value or "").split())


def _address(value) -> tuple[str, Optional[str]]:
    """An address as the portal's two lines of 100 characters, broken between words. The second is None where one is enough."""
    text = _text(value)
    if len(text) <= 100:
        return text, None
    cut = text.rfind(" ", 0, 101)
    cut = cut if cut > 0 else 100
    first, second = text[:cut].rstrip(" ,"), text[cut:].lstrip(" ,")
    return (first, second) if 3 <= len(second) <= 100 else (text[:97], text[97:197])


def _description(value) -> Optional[str]:
    """The product's description, or None: the field may be blank. The portal takes no double quote and no back slash, so an inch mark is written as
    two single quotes."""
    text = _text(value).replace('"', "''").replace("\\", "/")[:300]
    return text if len(text) >= 3 else None


def _pin(value) -> Optional[int]:
    digits = _text(value).replace(" ", "")
    return int(digits) if re.fullmatch(r"[1-9][0-9]{5}", digits) else None


def _service(item: Item) -> Optional[bool]:
    return goods_or_services.resolve(recorded=item.is_service, hsn_sac_code=item.code)[0]


def _quantity(item: Item) -> Decimal:
    return Decimal(str(item.quantity if item.quantity is not None else 0))


def _gross(item: Item) -> int:
    """The unit price by the quantity, in paise, and never less than the taxable value: the difference is the discount, which the portal takes away."""
    return max(int(_quantity(item) * item.unit_price_mils / 10), item.taxable_paise)


def price_that_covers(gross_paise: int, quantity: Any) -> int:
    """The smallest price, in thousandths of a rupee, that this quantity of it comes to at least `gross_paise`. For a line in another currency, whose
    price in rupees is only known through what the line came to."""
    qty = Decimal(str(quantity or 0))
    return int((Decimal(gross_paise) * 10 / qty).to_integral_value(rounding=ROUND_CEILING)) if qty > 0 else gross_paise * 10


def _cess(item: Item) -> tuple[int, int]:
    """(by value, by quantity). The two add up to the cess the document charged."""
    by_value = compensation_cess.line_cess(taxable_paise=item.taxable_paise, quantity=0, cess_rate_bps=item.cess_rate_bps).ad_valorem_paise
    by_value = min(by_value, item.cess_paise)
    return by_value, item.cess_paise - by_value


def _item_total(item: Item) -> int:
    return item.taxable_paise + item.igst_paise + item.cgst_paise + item.sgst_paise + item.cess_paise


def seller_and_buyer(doc: Document) -> tuple[Party, Party]:
    """A sale is the client's; a self-invoice has the supplier as the seller and the client as the buyer."""
    return (doc.party, doc.client) if doc.supply_type in _SELF else (doc.client, doc.party)


# ── what a document still needs ─────────────────────────────────────────────────────────────────────────────────────────────

def _name_problems(who: str, party: Party, *, short_place: bool) -> list[str]:
    out = []
    for what, value, least, most in ((f"{who} name", party.name, 3, 100), (f"{who} address", party.address, 3, 197),
                                     (f"{who} city or town", party.place, 3, 50 if short_place else 100)):
        text = _text(value)
        if not text:
            out.append(f"{what} is not recorded.")
        elif not least <= len(text) <= most:
            out.append(f"{what} has {len(text)} characters; the portal takes {least} to {most}.")
        elif _FORBIDDEN.search(text):
            out.append(f"{what} has a double quote or a back slash in it, which the portal does not take.")
    return out


def _where_problems(who: str, party: Party, *, outside: bool) -> list[str]:
    """The State and the pincode. A party outside India is written with the portal's own codes for that, so nothing is asked of it."""
    if outside:
        return []
    out = []
    state = _text(party.state_code)
    if state not in STATE_CODES or state == OTHER_COUNTRIES:
        out.append(f"{who} State is not recorded." if not state else f"{who} State code, {state}, is not one the portal takes for an address in India.")
    elif party.gstin and party.gstin != UNREGISTERED and party.gstin[:2] != state:
        out.append(f"{who} GSTIN is of State {party.gstin[:2]} and the State recorded is {state}; the portal takes the two only where they agree.")
    if _pin(party.pincode) is None:
        out.append(f"{who} pincode is not recorded." if not _text(party.pincode) else f"{who} pincode, {_text(party.pincode)}, is not six digits.")
    return out


def _party_problems(doc: Document) -> list[str]:
    seller, buyer = seller_and_buyer(doc)
    theirs = "The supplier's" if doc.supply_type in _SELF else "The customer's"
    ours = "The client's"
    out = _name_problems(ours, doc.client, short_place=doc.supply_type not in _SELF) + _where_problems(ours, doc.client, outside=False)
    if not doc.client.gstin:
        out.append("The client's GSTIN is not recorded.")
    outside = doc.supply_type in _EXPORT or doc.supply_type == RCMIMP
    out += _name_problems(theirs, doc.party, short_place=doc.supply_type in _SELF) + _where_problems(theirs, doc.party, outside=outside)
    if doc.supply_type not in _EXPORT | _SELF:
        if not buyer.gstin:
            out.append("The customer's GSTIN is not recorded.")
        elif gstin.problem_with(buyer.gstin):
            out.append(f"The customer's GSTIN, {buyer.gstin}, is not a valid one. {gstin.problem_with(buyer.gstin)}")
        elif buyer.gstin == seller.gstin:
            out.append("The customer's GSTIN is the client's own, which the portal does not take.")
    if doc.supply_type == RCMDOM and _text(doc.party.state_code) in (OTHER_COUNTRIES, OTHER_TERRITORY):
        out.append("The supplier's State is outside India, so this is an import of a service: record the supplier as a non-resident.")
    if doc.supply_type == RCMIMP and (_text(doc.origin_country).upper() not in COUNTRY_CODES or _text(doc.origin_country).upper() == "IN"):
        out.append("The supplier's country is not recorded as a two-letter code of another country. Set it on the supplier.")
    return out


def _tax_problems(doc: Document) -> list[str]:
    """The tax charged against where the supply is, by the portal's rules: an export or SEZ supply carries integrated tax or none, any other carries
    central and State tax exactly where the place of supply is the seller's own State."""
    if doc.supply_type not in SUPPLY_TYPE.values() and doc.supply_type not in _SELF:
        return ["What kind of supply this is could not be read."]
    igst, local = sum(i.igst_paise for i in doc.items), sum(i.cgst_paise + i.sgst_paise for i in doc.items)
    out = []
    if doc.supply_type in _EXPORT:
        place = OTHER_COUNTRIES
    else:
        place = _text(doc.place_of_supply)
        if place not in STATE_CODES or place == OTHER_COUNTRIES:
            return ["The place of supply is not recorded as a State."]
    if doc.supply_type in _EXPORT | _SEZ:
        if local:
            out.append("It charges central and State tax. The portal takes only integrated tax on an export or on a supply to an SEZ.")
        if doc.supply_type in ("EXPWP", "SEZWP") and not igst:
            out.append("It is marked as sent on payment of tax and charges none.")
        if doc.supply_type in ("EXPWOP", "SEZWOP") and igst:
            out.append("It is marked as sent without payment of tax and charges integrated tax.")
        return out
    if doc.supply_type == RCMIMP and not igst:
        out.append("The bill carries no integrated tax, and the portal asks for it on a service from outside India.")
    seller = OTHER_COUNTRIES if doc.supply_type == RCMIMP else _text(seller_and_buyer(doc)[0].state_code)
    if seller == place and igst:
        out.append(f"It charges integrated tax although the place of supply is the seller's own State, {place}. The portal takes that only under reverse charge.")
    if seller != place and local:
        out.append(f"It charges central and State tax although the seller is in State {seller} and the place of supply is State {place}.")
    return out


def _item_problems(doc: Document) -> list[str]:
    out = []
    if not doc.items:
        return ["It has no lines."]
    if len(doc.items) > MAX_ITEMS:
        out.append(f"It has {len(doc.items)} lines; the portal takes {MAX_ITEMS} on a document.")
    for n, item in enumerate(doc.items, 1):
        service, code = _service(item), _text(item.code)
        if irp_validations.hsn_finding(code, line_no=n) is not None or len(code) > 8:
            out.append(f"Line {n} needs an HSN or SAC code of 4 to 8 digits" + (f"; it has {code}." if code else "."))
        elif len(code) not in ((4, 5, 6) if service else (4, 6, 8)):
            out.append(f"Line {n} has a code of {len(code)} digits. The portal takes {'4, 5 or 6 for a service' if service else '4, 6 or 8 for goods'}.")
        elif service is not goods_or_services.is_service_code(code):
            out.append(f"Line {n} is recorded as {'a service' if service else 'goods'} and its code, {code}, is of {'goods' if service else 'a service'}. "
                       "The portal takes a code starting with 99 for a service and only for one.")
        if doc.supply_type == RCMIMP and service is False:
            out.append(f"Line {n} is goods. A self-invoice for an import is of services only.")
        if service is False and uqc.problem_with(item.unit) is not None:
            out.append(f"Line {n} is goods and needs a unit from the GST list" + (f"; it has {_text(item.unit)}." if _text(item.unit) else "."))
        if min(item.taxable_paise, item.igst_paise, item.cgst_paise, item.sgst_paise, item.cess_paise, item.unit_price_mils) < 0 or _quantity(item) < 0:
            out.append(f"Line {n} has a negative figure, which the portal does not take.")
        if item.rate_bps and not item.igst_paise + item.cgst_paise + item.sgst_paise and item.taxable_paise and doc.supply_type not in ("EXPWOP", "SEZWOP"):
            out.append(f"Line {n} has a GST rate and no tax.")
    return out


def _total_problems(doc: Document) -> list[str]:
    adds = sum(_item_total(i) for i in doc.items) + doc.round_off_paise
    if doc.items and adds != doc.total_paise:
        return [f"Its lines come to {rupee_text(adds)} and its total is {rupee_text(doc.total_paise)}."]
    return []


def _export_problems(doc: Document) -> list[str]:
    out: list[str] = []
    if doc.supply_type not in _EXPORT:
        return out
    if doc.port_code and _text(doc.port_code).upper() not in PORT_CODES:
        out.append(f"The port code, {_text(doc.port_code)}, is not on the portal's list.")
    if doc.shipping_bill_no and (len(_text(doc.shipping_bill_no)) > 20 or _FORBIDDEN.search(str(doc.shipping_bill_no))):
        out.append("The shipping bill number has more than 20 characters, or a quote or back slash in it.")
    if doc.currency and _text(doc.currency).upper() not in CURRENCY_CODES:
        out.append(f"The currency, {_text(doc.currency)}, is not on the portal's list.")
    return out


def problems(doc: Document, today: str) -> list[str]:
    """Everything that keeps this document out of the file, in words, or an empty list."""
    out = []
    finding = irp_validations.document_number_finding(doc.number)
    if finding is not None:
        out.append(f"Its number, {finding.value or 'which is blank'}, {finding.reason[0].lower()}{finding.reason[1:]}" if finding.value else finding.reason)
    elif not _NUMBER.match(_text(doc.number)):
        out.append(f"Its number, {_text(doc.number)}, has a small letter in it. The portal's upload takes capital letters, digits, / and - only.")
    accepts_from = SELF_INVOICE_IRP_ACCEPTS_FROM if doc.supply_type in _SELF else ACCEPTS_FROM
    if doc.date < accepts_from:
        out.append(f"The portal takes {'a self-invoice' if doc.supply_type in _SELF else 'a document'} dated {day_text(accepts_from)} or later.")
    elif doc.date > today:
        out.append("It is dated after today, which the portal does not take.")
    if doc.client_is_sez and doc.supply_type not in _SELF:
        return [*out, "It is issued under a Special Economic Zone registration, and the portal gives no IRN to a supplier in one."]
    if doc.reverse_charge and doc.supply_type not in _SELF:
        return [*out, "It is on reverse charge. The portal asks for the GST rate and the tax the customer owes, which the invoice does not state, so enter it "
                      "on the portal yourself."]
    if doc.ecommerce_supply in (ecommerce_operator.PAYS_TAX, ecommerce_operator.CLIENT_IS_OPERATOR):
        return [*out, "The e-commerce operator pays the tax on it (section 9(5)). The portal's file has one box for an operator's GSTIN and nothing that says "
                      "who pays, so enter it on the portal yourself."]
    return [*out, *_party_problems(doc), *_tax_problems(doc), *_item_problems(doc), *_total_problems(doc), *_export_problems(doc)]


# ── the entry ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _day(iso: Optional[str]) -> Optional[str]:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else None


def _money(paise: int) -> float:
    return paise_to_rupees_2dp(paise)


def _rate(bps: int) -> float:
    return round(bps / 100, 2)


def _party_entry(party: Party, *, unregistered: bool, outside: bool, place_of_supply: Optional[str] = None) -> dict:
    first, second = _address(party.address)
    trade = _text(party.trade_name)
    out: dict[str, Any] = {
        "Gstin": UNREGISTERED if unregistered else _text(party.gstin).upper(),
        "LglNm": _text(party.name),
        "TrdNm": trade if 3 <= len(trade) <= 100 and not _FORBIDDEN.search(trade) else None,
    }
    if place_of_supply is not None:
        out["Pos"] = place_of_supply
    return {**out, "Addr1": first, "Addr2": second, "Loc": _text(party.place), "Pin": OUTSIDE_PIN if outside else _pin(party.pincode),
            "Stcd": OTHER_COUNTRIES if outside else _text(party.state_code), "Ph": None, "Em": None}


def _item_entry(n: int, item: Item, *, self_invoice: bool, origin: Optional[str]) -> dict:
    by_value, by_quantity = _cess(item)
    gross, service, unit = _gross(item), bool(_service(item)), uqc.normalise(item.unit)
    out: dict[str, Any] = {
        "SlNo": str(n), "PrdDesc": _description(item.description), "IsServc": "Y" if service else "N", "HsnCd": _text(item.code), "Barcde": None,
        "Qty": float(_quantity(item)), "FreeQty": 0, "Unit": unit if unit in uqc.VALID_UQC_CODES else None,
        "UnitPrice": round(item.unit_price_mils / 1000, 3), "TotAmt": _money(gross), "Discount": _money(gross - item.taxable_paise), "PreTaxVal": 0,
        "AssAmt": _money(item.taxable_paise), "GstRt": _rate(item.rate_bps),
        "IgstAmt": _money(item.igst_paise), "CgstAmt": _money(item.cgst_paise), "SgstAmt": _money(item.sgst_paise),
        "CesRt": _rate(item.cess_rate_bps), "CesAmt": _money(by_value), "CesNonAdvlAmt": _money(by_quantity),
        "StateCesRt": 0, "StateCesAmt": 0, "StateCesNonAdvlAmt": 0, "OthChrg": 0, "TotItemVal": _money(_item_total(item)),
    }
    if self_invoice:
        out["OrgCntry"] = origin
    return out


def entry(doc: Document, today: str) -> dict:
    """The document as the portal's JSON has it. Raises ValueError with the first thing wrong where there is one: a document is written whole and true
    or not at all."""
    wrong = problems(doc, today)
    if wrong:
        raise ValueError(wrong[0])
    seller, buyer = seller_and_buyer(doc)
    ours, export, from_abroad = doc.supply_type in _SELF, doc.supply_type in _EXPORT, doc.supply_type == RCMIMP
    out: dict[str, Any] = {
        "Version": VERSION,
        "TranDtls": {"TaxSch": "GST", "SupTyp": doc.supply_type, "IgstOnIntra": "N", "RegRev": "Y" if ours else "N", 
                     "EcmGstin": doc.ecommerce_gstin if doc.ecommerce_supply == ecommerce_operator.COLLECTS_TCS else None},
        "DocDtls": {"Typ": _TYPE[doc.kind], "No": _text(doc.number), "Dt": _day(doc.date)},
        "SellerDtls": _party_entry(seller, unregistered=ours, outside=from_abroad),
        "BuyerDtls": _party_entry(buyer, unregistered=export, outside=export, place_of_supply=OTHER_COUNTRIES if export else _text(doc.place_of_supply)),
        "ValDtls": {
            "AssVal": _money(sum(i.taxable_paise for i in doc.items)), "IgstVal": _money(sum(i.igst_paise for i in doc.items)),
            "CgstVal": _money(sum(i.cgst_paise for i in doc.items)), "SgstVal": _money(sum(i.sgst_paise for i in doc.items)),
            "CesVal": _money(sum(i.cess_paise for i in doc.items)), "StCesVal": 0, "Discount": 0, "OthChrg": 0,
            "RndOffAmt": _money(doc.round_off_paise), "TotInvVal": _money(doc.total_paise)},
    }
    if export:
        out["ExpDtls"] = {"ShipBNo": _text(doc.shipping_bill_no) or None, "ShipBDt": _day(doc.shipping_bill_date),
                          "Port": _text(doc.port_code).upper() or None, "RefClm": None, "ForCur": _text(doc.currency).upper() or None, "CntCode": _text(doc.destination_country).upper() or None,
                          "ExpDuty": 0}
    if doc.against and _NUMBER.match(doc.against[0]):
        out["RefDtls"] = {"PrecDocDtls": [{"InvNo": doc.against[0], "InvDt": _day(doc.against[1]), "OthRefNo": None}]}
    out["ItemList"] = [_item_entry(n, i, self_invoice=ours, origin=_text(doc.origin_country).upper() if from_abroad else None)
                       for n, i in enumerate(doc.items, 1)]
    return out


def files(docs: list[Document], today: str) -> list[tuple[str, list[Document]]]:
    """The documents as one or more files, each within the portal's two megabytes, with the documents in each."""
    out: list[tuple[str, list[Document]]] = []
    batch: list[str] = []
    held: list[Document] = []
    size = 2
    for doc in docs:
        text = json.dumps(entry(doc, today), ensure_ascii=True, separators=(",", ":"))
        if batch and size + len(text) + 1 > MAX_BYTES:
            out.append(("[" + ",".join(batch) + "]", held))
            batch, held, size = [], [], 2
        batch.append(text)
        held.append(doc)
        size += len(text) + 1
    if batch:
        out.append(("[" + ",".join(batch) + "]", held))
    return out
