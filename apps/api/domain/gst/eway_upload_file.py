"""The two files the e-way bill portal takes for many bills at once, and what each bill still needs before it can go in one (POST-B-116).

WHAT THEY ARE. The portal's bulk generation takes a JSON file with one entry per bill, and its bulk vehicle update one with an entry per change of
vehicle. The CA, or the client, loads either under the client's login; the portal checks each entry and gives the number and the validity. This module
writes the files. It reaches no portal, gives no number and records none.

WHAT THEY REST ON, read and stored in `docs/compliance/sources/e-way-bill/`: the portal's attributes, schema, validations and code lists for each file
(`bulk-generation-format-…`, `vehicle-update-format-…`, version 1.1.1026) and the messages and writing code of the portal's own Excel tools
(`bulk-generation-tool-…`, `vehicle-update-tool-…`), all of the owner's download of 26-12-2026. The keys and their order are the tools'.

WHICH ENTRY A MOVEMENT IS. Only movements OUT of the client are written, which is what the product's records are. A tax invoice is `INV`, or `BIL` where
the registration pays under the composition levy (CGST s.31(3)(c)); a delivery challan is `CHL`, and the portal takes no rate of tax on one, so a challan
that charges tax is left out by name and never written with the tax hidden in another box.

A BILL THAT CANNOT BE WRITTEN TRULY IS LEFT OUT AND SAYS WHY: `problems` names each thing, and `entry` refuses a bill that has one.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional

from domain.day_text import day_text
from domain.gst import goods_or_services, gstin, uqc
from domain.gst.irp_upload_file import OUTSIDE_PIN, UNREGISTERED, Party
from domain.gst.money import paise_to_rupees_2dp
from domain.money_sentence import rupee_text

VERSION = "1.1.1026"
TAX_INVOICE, BILL_OF_SUPPLY, DELIVERY_CHALLAN = "INV", "BIL", "CHL"
_WORD = {TAX_INVOICE: "invoice", BILL_OF_SUPPLY: "bill of supply", DELIVERY_CHALLAN: "challan"}

SUPPLY, EXPORT, JOB_WORK, OWN_USE, OTHERS, LOTS, LINE_SALES, RECIPIENT_NOT_KNOWN, EXHIBITION = 1, 3, 4, 5, 8, 9, 10, 11, 12
#: Why goods on a delivery challan move, of the portal's list for a movement out (its Table 2).
CHALLAN_SUB_TYPES = {
    JOB_WORK: "Job work", OWN_USE: "For own use", OTHERS: "Others", LOTS: "SKD, CKD or lots", LINE_SALES: "Line sales",
    RECIPIENT_NOT_KNOWN: "Recipient not known", EXHIBITION: "Exhibition or fairs",
}
#: The client is the consignee too: the goods go out without having been sold to anybody named.
_TO_ITSELF = frozenset({OWN_USE, LINE_SALES, RECIPIENT_NOT_KNOWN, EXHIBITION})

MODE = {"road": 1, "rail": 2, "air": 3, "ship": 4}
#: `R` a regular vehicle, `O` over dimensional cargo. The portal takes only `R` by rail or air and only `O` by ship.
_VEHICLE_TYPE = {"regular": "R", "over_dimensional": "O"}
#: The States on the portal's tool's list, which has no 25 (the old Daman and Diu). 99, other countries, is the State an export is billed to and never one goods move between.
STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana", "07": "Delhi",
    "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli", "27": "Maharashtra", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar", "36": "Telangana", "37": "Andhra Pradesh",
    "38": "Ladakh", "97": "Other Territory",
}
_OTHER_COUNTRIES, _OTHER_TERRITORY = 99, "97"
MAX_DISTANCE_KM = 4000

NOT_PROVEN = ("This file is written the way the portal's own Excel tool writes it, and its rules are checked here first. No file made here has been "
              "loaded on the portal yet, so load a small one first. The portal still checks what only it can: that each GSTIN is active, that a pincode "
              "belongs to its State, that the distance is the one between the two pincodes, and that an HSN code is on its list.")

#: The portal's own patterns for a vehicle number, joined: a registration number, a temporary one (TR, TM), a defence (DF), a Bhutan (BP) or a Nepal
#: (NP) vehicle. The BH series of the Central Motor Vehicles Rules is not on its list.
_VEHICLE = re.compile(r"^(?:[A-Z]{2}\d{2}[A-Z]{1,3}\d{4}|[A-Z]{2}\d{6}|[A-Z]{3}\d{4}|[A-Z]{2}\d{3}[A-Z]\d{4}|(?:DF|TR|TM|BP|NP)[0-9A-Z]{3,13})$")
#: A transporter's own GSTIN, or the TRANSIN the portal gives one who is not registered: 15 characters beginning with a State code.
_TRANSPORTER = re.compile(r"^\d{2}[A-Z0-9]{13}$")
_DOCUMENT_NUMBER = re.compile(r"^[A-Za-z0-9/.-]{1,16}$")
_TRANSPORT_NUMBER = re.compile(r"^[A-Za-z0-9/.-]{1,15}$")
_PIN = re.compile(r"^[1-9]\d{5}$")
_NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9 \-/.]+")
_NOT_IN_AN_ADDRESS = re.compile(r"[^A-Za-z0-9 @#\-/,&.]+")


@dataclass(frozen=True)
class Place:
    """One end of the movement. Everything blank is "the same as the party's own address"."""
    state_code: Optional[str] = None
    address: Optional[str] = None
    place: Optional[str] = None
    pincode: Optional[str] = None

    @property
    def elsewhere(self) -> bool:
        return any(str(v or "").strip() for v in (self.address, self.place, self.pincode))


@dataclass(frozen=True)
class Goods:
    description: Optional[str]
    hsn: Optional[str]
    quantity: Any
    unit: Optional[str]
    taxable_paise: int
    rate_bps: int = 0
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    cess_paise: int = 0
    cess_rate_bps: int = 0
    cess_specific_paise_per_unit: int = 0
    is_service: Optional[bool] = None


@dataclass(frozen=True)
class Transport:
    mode: Optional[str] = None
    vehicle_type: Optional[str] = None
    vehicle_number: Optional[str] = None
    distance_km: Optional[int] = None
    transporter_id: Optional[str] = None
    transporter_name: Optional[str] = None
    document_no: Optional[str] = None
    document_date: Optional[str] = None


@dataclass(frozen=True)
class Bill:
    document_type: str
    number: Optional[str]
    date: str
    client: Party
    party: Party
    dispatch: Place
    ship_to: Place
    transport: Transport
    goods: list[Goods] = field(default_factory=list)
    total_paise: int = 0
    export: bool = False
    #: Either party is in a Special Economic Zone, where the portal wants integrated tax even within a State.
    sez: bool = False
    sub_type: Optional[int] = None
    sub_type_words: Optional[str] = None


# ── reading one value ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _clean(value, allowed: re.Pattern, limit: int) -> str:
    """Text as the portal takes it: a character it does not take becomes a space. Only fields the portal leaves optional are written this way."""
    return re.sub(r"\s+", " ", allowed.sub(" ", str(value or ""))).strip()[:limit].strip()


def _address(value) -> tuple[str, str]:
    """An address as the portal's two lines of 120 characters, broken between words."""
    text = _clean(value, _NOT_IN_AN_ADDRESS, 1000)
    if len(text) <= 120:
        return text, ""
    cut = text.rfind(" ", 0, 121)
    cut = cut if cut > 0 else 120
    return text[:cut].strip(" ,"), text[cut:].strip(" ,")[:120].strip()


def state_of(value) -> Optional[str]:
    """A two-digit State code out of what was typed for a place: the code, or the State's name."""
    text = str(value or "").strip()
    if text.isdigit() and len(text) <= 2:
        return text.zfill(2) if text.zfill(2) in STATES else None
    return next((c for c, name in STATES.items() if name.casefold() == text.casefold()), None)


def vehicle_number(value) -> str:
    return re.sub(r"[\s-]+", "", str(value or "")).upper()


def _is_goods(line: Goods) -> bool:
    return goods_or_services.resolve(recorded=line.is_service, hsn_sac_code=line.hsn)[0] is not True


def _day(iso: Optional[str]) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else ""


def _money(paise: int) -> float:
    return float(paise_to_rupees_2dp(paise))


def _rate(bps: int) -> float:
    return float(Decimal(bps) / 100)


def _taxes(bill: Bill) -> dict[str, int]:
    return {k: sum(getattr(g, f"{k}_paise") for g in bill.goods) for k in ("igst", "cgst", "sgst", "cess")}


def _own_place(party: Party) -> Place:
    return Place(party.state_code, party.address, party.place, party.pincode)


def ends(bill: Bill) -> tuple[Party, Place, Place]:
    """Who the goods are billed to, and the two places they really move between. Where nothing else is recorded a place is the party's own address, and a
    State recorded alone is taken with it only where it is that address's own."""
    to = bill.client if bill.sub_type in _TO_ITSELF else bill.party

    def really(recorded: Place, own: Place) -> Place:
        if recorded.elsewhere:
            return Place(recorded.state_code or own.state_code, recorded.address, recorded.place, recorded.pincode)
        return own if (recorded.state_code or own.state_code) == own.state_code else Place(recorded.state_code)
    return to, really(bill.dispatch, _own_place(bill.client)), really(bill.ship_to, _own_place(bill.party))


# ── what a bill still needs ─────────────────────────────────────────────────────────────────────────────────────────────────

def _document_problems(bill: Bill, today: str) -> list[str]:
    word, out = _WORD[bill.document_type], []
    if not _DOCUMENT_NUMBER.fullmatch(str(bill.number or "")):
        out.append(f"The {word}'s number ({bill.number or 'none'}) is not one the portal takes: up to 16 letters and digits, with - / or a full stop.")
    if not bill.date:
        out.append(f"The {word} has no date.")
    elif bill.date > today:
        out.append(f"The {word} is dated {day_text(bill.date)}, which has not come. The portal takes a document dated today or before.")
    if bill.document_type == DELIVERY_CHALLAN:
        if bill.sub_type not in CHALLAN_SUB_TYPES:
            out.append("Say why the goods move: the portal asks for one of its own reasons where goods move on a challan.")
        elif bill.sub_type == OTHERS and not _clean(bill.sub_type_words, _NOT_IN_AN_ADDRESS, 100):
            out.append("The reason is \"Others\", so the portal asks for it in words.")
    return out


def _party_problems(bill: Bill) -> list[str]:
    out, to = [], ends(bill)[0]
    wrong = gstin.problem_with(bill.client.gstin or "")
    if wrong or not bill.client.gstin:
        out.append(f"The client's GSTIN: {wrong or 'none is recorded'}. The file is loaded under that registration.")
    if to.gstin and gstin.problem_with(to.gstin):
        out.append(f"The customer's GSTIN {to.gstin}: {gstin.problem_with(to.gstin)}")
    if bill.sub_type == OTHERS and not to.gstin:
        out.append("The portal takes a movement for \"Others\" only to a party with a GSTIN, or to the client itself.")
    if bill.export and to.gstin:
        out.append("It is an export, and the customer has a GSTIN recorded. The portal takes an export only to a buyer without one.")
    if not bill.export and not to.gstin and state_of(to.state_code) is None:
        out.append("The customer has no GSTIN and no State recorded.")
    return out


def _place_problems(bill: Bill) -> list[str]:
    out = []
    _to, leaves, goes = ends(bill)
    for where, verb, correct in ((leaves, "leave from", "Dispatch from"), (goes, "go to", "Ship to")):
        state = state_of(where.state_code)
        if state is None:
            out.append(f"\"{correct}\" is not a State of India: give the State the goods {verb}"
                       + (", which for an export is the port's." if bill.export and verb == "go to" else "."))
            continue
        pin = str(where.pincode or "").strip()
        if state == _OTHER_TERRITORY:
            continue                                                  # the portal takes one pincode there, and `entry` writes it
        if not _PIN.fullmatch(pin):
            out.append(f"The pincode of the place the goods {verb} is not recorded" + (f" as six digits ({pin})" if pin else "") + ".")
    return out


def _tax_problems(bill: Bill) -> list[str]:
    tax, to = _taxes(bill), ends(bill)[0]
    word, charged = _WORD[bill.document_type], sum(tax.values())
    if bill.document_type == DELIVERY_CHALLAN and charged:
        return [f"The challan charges {rupee_text(charged)} of tax, and the portal's file takes no tax on a delivery challan. Make this bill on the portal."]
    if bill.document_type == BILL_OF_SUPPLY and charged:
        return [f"The client pays under the composition levy and this document charges {rupee_text(charged)} of tax, which it may not collect (CGST s.10(4))."]
    out = []
    ours, theirs = (bill.client.gstin or "")[:2], (to.gstin or "")[:2]
    if theirs and not bill.sez:
        if ours == theirs and tax["igst"]:
            out.append(f"Both GSTINs are of one State and the {word} charges IGST. The portal asks for CGST and SGST there.")
        if ours != theirs and tax["cgst"] + tax["sgst"]:
            out.append(f"The two GSTINs are of different States and the {word} charges CGST and SGST. The portal asks for IGST there.")
    if any(g.cess_specific_paise_per_unit for g in bill.goods):
        out.append("A line charges cess by the unit. The portal's box for it takes one of a short list of figures, so make this bill on the portal.")
    taxable = sum(g.taxable_paise for g in bill.goods)
    if bill.total_paise < 0 or taxable + charged > bill.total_paise + 200:
        out.append(f"The lines and their tax come to {rupee_text(taxable + charged)} and the {word}'s total is {rupee_text(bill.total_paise)}. "
                   "The portal allows a difference of Rs 2.")
    return out


def _goods_problems(bill: Bill) -> list[str]:
    if not bill.goods:
        return [f"The {_WORD[bill.document_type]} has no lines."]
    out = [] if any(_is_goods(g) for g in bill.goods) else ["Every line is a service. An e-way bill is for the movement of goods."]
    for n, g in enumerate(bill.goods, 1):
        code = str(g.hsn or "").strip()
        if not (code.isdigit() and 4 <= len(code) <= 8 and len(code) % 2 == 0):
            out.append(f"Line {n}: the HSN code ({code or 'none'}) is not 4, 6 or 8 digits.")
        if g.taxable_paise < 0:
            out.append(f"Line {n}: its value is below zero.")
        if _is_goods(g) and g.unit and not uqc.is_valid(g.unit):
            out.append(f"Line {n}: the unit \"{g.unit}\" is not one of the GST unit codes.")
    return out


def _transport_problems(bill: Bill, today: str) -> list[str]:
    t, out = bill.transport, []
    if t.distance_km is None or not 1 <= t.distance_km <= MAX_DISTANCE_KM:
        out.append(f"The distance is not recorded as 1 to {MAX_DISTANCE_KM} km. For an export it is the distance to the port.")
    if t.mode not in MODE:
        return [*out, "How the goods move is not recorded: road, rail, air or ship."]
    vehicle, transporter = vehicle_number(t.vehicle_number), str(t.transporter_id or "").strip().upper()
    if vehicle and not _VEHICLE.fullmatch(vehicle):
        out.append(f"The vehicle number {vehicle} is not in a form the portal takes.")
    if transporter and not _TRANSPORTER.fullmatch(transporter):
        out.append(f"The transporter's ID {transporter} is not 15 characters beginning with a State code.")
    number, day = str(t.document_no or "").strip(), t.document_date
    if number and not _TRANSPORT_NUMBER.fullmatch(number):
        out.append(f"The transport document's number ({number}) is not up to 15 letters and digits, with - / or a full stop.")
    if day and bill.date and not bill.date <= day <= today:
        out.append(f"The transport date {day_text(day)} is not between the document's own date and today.")
    carried = bool(number and day)
    if t.mode == "road":
        if t.vehicle_type not in _VEHICLE_TYPE:
            out.append("Say whether the vehicle is a regular one or carries over dimensional cargo.")
        if not vehicle and not transporter:
            out.append("Give the vehicle's number, or the ID of the transporter who will add it.")
        elif vehicle and not day:
            out.append("The portal asks for the transport date where a vehicle's number is given.")
    elif t.mode in ("rail", "air") and not carried:
        out.append(f"By {t.mode} the portal asks for the transport document's number and its date.")
    elif t.mode == "ship" and not carried and not (vehicle and day):
        out.append("By ship the portal asks for the transport document's number and date, or a vehicle's number and the date.")
    return out


def problems(bill: Bill, today: str) -> list[str]:
    """Everything that would have the portal refuse this bill, or that would say something the document does not. Empty means it goes in the file."""
    return [*_document_problems(bill, today), *_party_problems(bill), *_place_problems(bill), *_goods_problems(bill), *_tax_problems(bill),
            *_transport_problems(bill, today)]


# ── writing ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def transaction_type(bill: Bill) -> int:
    """1 regular, 2 the goods go somewhere other than the buyer's address, 3 they leave from somewhere other than the seller's, 4 both."""
    to, leaves, goes = ends(bill)
    from_elsewhere = leaves != _own_place(bill.client)
    to_elsewhere = bill.export or goes != _own_place(to)
    return 1 + 2 * from_elsewhere + 1 * to_elsewhere


def _place_entry(side: str, where: Place) -> dict:
    first, second = _address(where.address)
    pin = OUTSIDE_PIN if state_of(where.state_code) == _OTHER_TERRITORY else int(str(where.pincode))
    return {f"{side}Addr1": first, f"{side}Addr2": second, f"{side}Place": _clean(where.place, _NOT_IN_AN_ADDRESS, 50), f"{side}Pincode": pin}


def _item_entry(n: int, g: Goods) -> dict:
    charged = g.igst_paise + g.cgst_paise + g.sgst_paise
    half = _rate(g.rate_bps) / 2
    name = _clean(g.description, _NOT_IN_AN_ADDRESS, 100)
    return {
        "itemNo": n, "productName": name, "productDesc": name, "hsnCode": str(g.hsn).strip(), "quantity": float(Decimal(str(g.quantity or 0))),
        "qtyUnit": uqc.normalise(g.unit) if uqc.is_valid(g.unit) else "OTH", "taxableAmount": _money(g.taxable_paise),
        "sgstRate": half if charged and not g.igst_paise else 0, "cgstRate": half if charged and not g.igst_paise else 0,
        "igstRate": _rate(g.rate_bps) if g.igst_paise else 0, "cessRate": _rate(g.cess_rate_bps) if g.cess_paise else 0, "cessNonAdvol": 0,
    }


def entry(bill: Bill, today: str) -> dict:
    """One bill as the portal's tool writes it."""
    if why := problems(bill, today):
        raise ValueError(f"{bill.number}: {' '.join(why)}")
    to, leaves, goes = ends(bill)
    t, tax = bill.transport, _taxes(bill)
    taxable = sum(g.taxable_paise for g in bill.goods)
    vehicle = "" if t.mode in ("rail", "air") else vehicle_number(t.vehicle_number)
    sub = bill.sub_type if bill.document_type == DELIVERY_CHALLAN else EXPORT if bill.export else SUPPLY
    main = max((g for g in bill.goods if _is_goods(g)), key=lambda g: g.taxable_paise)
    return {
        "userGstin": bill.client.gstin, "supplyType": "O", "subSupplyType": sub,
        "subSupplyDesc": _clean(bill.sub_type_words, _NOT_IN_AN_ADDRESS, 100) if sub == OTHERS else "",
        "docType": bill.document_type, "docNo": bill.number, "docDate": _day(bill.date), "transType": transaction_type(bill),
        "fromGstin": bill.client.gstin, "fromTrdName": _clean(bill.client.name, _NOT_IN_A_NAME, 100), **_place_entry("from", leaves),
        "fromStateCode": int((bill.client.gstin or "")[:2]), "actualFromStateCode": int(state_of(leaves.state_code) or 0),
        "toGstin": to.gstin or UNREGISTERED, "toTrdName": _clean(to.name, _NOT_IN_A_NAME, 100), **_place_entry("to", goes),
        "toStateCode": _OTHER_COUNTRIES if bill.export else int(to.gstin[:2] if to.gstin else state_of(to.state_code) or 0),
        "actualToStateCode": int(state_of(goes.state_code) or 0),
        "totalValue": _money(taxable), "cgstValue": _money(tax["cgst"]), "sgstValue": _money(tax["sgst"]), "igstValue": _money(tax["igst"]),
        "cessValue": _money(tax["cess"]), "TotNonAdvolVal": 0, "OthValue": _money(bill.total_paise - taxable - sum(tax.values())),
        "totInvValue": _money(bill.total_paise), "transMode": MODE[t.mode or ""], "transDistance": t.distance_km,
        "transporterName": _clean(t.transporter_name, _NOT_IN_A_NAME, 25), "transporterId": str(t.transporter_id or "").strip().upper(),
        "transDocNo": str(t.document_no or "").strip(), "transDocDate": _day(t.document_date), "vehicleNo": vehicle,
        "vehicleType": {"rail": "R", "air": "R", "ship": "O"}.get(t.mode or "", _VEHICLE_TYPE.get(t.vehicle_type or "", "")),
        "mainHsnCode": str(main.hsn).strip(), "itemList": [_item_entry(n, g) for n, g in enumerate(bill.goods, 1)],
    }


def generation_file(bills: list[Bill], today: str) -> str:
    """The file for one GSTIN's bills. The portal's tool writes one registration's at a time, so bills of two are refused here."""
    if len({b.client.gstin for b in bills}) != 1:
        raise ValueError("One file holds the bills of one GSTIN.")
    return json.dumps({"version": VERSION, "billLists": [entry(b, today) for b in bills]}, ensure_ascii=True, indent=1)


# ── a change of vehicle ─────────────────────────────────────────────────────────────────────────────────────────────────────

BREAKDOWN, TRANSHIPMENT, OTHER_REASON, FIRST_TIME = 1, 2, 3, 4
CHANGE_REASONS = {FIRST_TIME: "First vehicle", BREAKDOWN: "Breakdown", TRANSHIPMENT: "Transhipment", OTHER_REASON: "Others"}
_BILL_NUMBER = re.compile(r"^\d{12}(?:\d{2})?$")


@dataclass(frozen=True)
class VehicleChange:
    """The vehicle some bills go on with: one lorry often carries several."""
    reason: int
    from_place: str
    mode: str = "road"
    vehicle_number: Optional[str] = None
    vehicle_type: Optional[str] = None
    from_state: Optional[str] = None
    document_no: Optional[str] = None
    document_date: Optional[str] = None
    remark: Optional[str] = None


def change_problems(change: VehicleChange, today: str) -> list[str]:
    """What the portal's own tool refuses a change of vehicle for."""
    out, vehicle = [], vehicle_number(change.vehicle_number)
    number, day = str(change.document_no or "").strip(), change.document_date
    if change.reason not in CHANGE_REASONS:
        out.append("Say why the vehicle changes.")
    if change.reason == OTHER_REASON and not _clean(change.remark, _NOT_IN_AN_ADDRESS, 25):
        out.append("The reason is \"Others\", so the portal asks for it in a few words.")
    if not _clean(change.from_place, _NOT_IN_AN_ADDRESS, 50):
        out.append("Give the place the goods go on from.")
    if change.from_state and state_of(change.from_state) is None:
        out.append("The State the goods go on from is not a State of India.")
    if change.mode not in MODE:
        out.append("How the goods go on is not one of road, rail, air or ship.")
    if vehicle and not _VEHICLE.fullmatch(vehicle):
        out.append(f"The vehicle number {vehicle} is not in a form the portal takes.")
    if number and not _TRANSPORT_NUMBER.fullmatch(number):
        out.append(f"The transport document's number ({number}) is not up to 15 letters and digits, with - / or a full stop.")
    if day and day > today:
        out.append(f"The transport document is dated {day_text(day)}, which has not come.")
    if change.mode == "road" and not vehicle:
        out.append("By road the portal asks for the vehicle's number.")
    if change.mode == "road" and change.vehicle_type not in _VEHICLE_TYPE:
        out.append("Say whether the vehicle is a regular one or carries over dimensional cargo.")
    if change.mode in ("rail", "air") and not (number and day):
        out.append(f"By {change.mode} the portal asks for the transport document's number and its date.")
    if change.mode == "ship" and not (number and day) and not (vehicle and day):
        out.append("By ship the portal asks for the transport document's number and date, or a vehicle's number and the date.")
    return out


def bill_number_problem(number) -> Optional[str]:
    return None if _BILL_NUMBER.fullmatch(str(number or "").strip()) else f"Its number ({number or 'none'}) is not the 12 digits the portal gives, or the 14 from 1 January 2027."


def vehicle_file(client_gstin: str, bill_numbers: list[str], change: VehicleChange, today: str) -> str:
    """The file that moves these bills onto one vehicle. Every key is written: the portal's schema requires each, and its tool writes a blank as ""."""
    if why := [*change_problems(change, today), *filter(None, map(bill_number_problem, bill_numbers))]:
        raise ValueError(" ".join(why))
    by_road = change.mode in ("road", "ship")
    one = {
        "transMode": MODE[change.mode], "vehicleType": (_VEHICLE_TYPE.get(change.vehicle_type or "", "") if by_road else ""),
        "vehicleNo": vehicle_number(change.vehicle_number) if by_road else "", "docNo": str(change.document_no or "").strip(), "docDate": _day(change.document_date),
        "fromPlace": _clean(change.from_place, _NOT_IN_AN_ADDRESS, 50), "fromState": int(state_of(change.from_state) or 0), "reason": change.reason,
        "remark": _clean(change.remark, _NOT_IN_AN_ADDRESS, 25),
    }
    return json.dumps({"version": VERSION, "userGstin": client_gstin, "vehicleUpdts": [{"ewbno": int(str(n).strip()), **one} for n in bill_numbers]}, ensure_ascii=True, indent=1)
