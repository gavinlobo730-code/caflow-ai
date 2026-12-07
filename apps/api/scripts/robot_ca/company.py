"""The robot's one company: who it is, what it buys, makes and sells, and whom it deals with (POST-A-648).

EVERYTHING HERE IS MADE UP, AND SAYS SO. The company, every customer and every supplier carry the word "Demo" in their name, so
nobody reading a screen, a return or a statement can take one for a real business. Their PANs and GSTINs are invented: each is
well formed and its GSTIN carries a correct check digit (computed here by `domain.gst.gstin.checksum_char`, never typed), because
the product refuses one that is not, and a demo company the product refused would show nothing. NOBODY HAS AN EMAIL ADDRESS OR A
PHONE NUMBER, so nothing the robot does can reach a person.

WHY STEEL, AND WHY 1 OCTOBER 2025. The company fabricates roofing trusses and mounting brackets from steel sections and sheet, so
it has raw materials, a bill of materials, production runs and finished goods: the manufacturing the product was built for on
6-12-2026 (POST-B-217) and the clause 35 quantities a tax audit asks for. It begins trading on 1 October 2025 so that every
document it ever issues falls under Notification 9/2025-Central Tax (Rate), in force from 22-09-2025, which was READ for every
code below (the text is `docs/compliance/sources/gst-notifications/09-2025-central-tax-rate.txt`): headings 7208 to 7212, 7216,
7308, 7318 and 7326, 3208 and 8311 are all in its Schedule II, 9 per cent central tax, so 18 per cent GST. The rate before
22-09-2025 was not read, and a company that began earlier would have needed it. The robot's own test reads the stored
notification and fails if any code here is not in Schedule II.

WHY THESE PARTIES. Three customers are in Maharashtra (the company's own state, so central and state tax) and two are not
(integrated tax); one supplier is in Gujarat for the same reason on the purchase side. The suppliers here sell goods only; the
services the company buys come with the TDS stage, once their rates are read.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from domain.gst.gstin import checksum_char

HOME_STATE = "27"  # Maharashtra

#: The first day the company trades. Its first financial year is the six months to 31-03-2026.
START = date(2025, 10, 1)


def gstin(state: str, pan: str) -> str:
    """A GSTIN for a made-up PAN: state code, PAN, entity number 1, the letter Z, and the check digit the product computes."""
    head = f"{state}{pan}1Z"
    return head + checksum_char(head)


COMPANY_NAME = "Demo Fabrication Works Private Limited"
COMPANY_PAN = "ZZDCD4821Q"          # the fourth letter C says company; the fifth is the first letter of its name
COMPANY_TAN = "PNED04821Q"
COMPANY_CIN = "U25111MH2025PTC482193"
#: Written on the client's notes, and read back before the robot will touch a client of this name: a client that carries the
#: name and not this marker is somebody else's, and the robot stops rather than write into it.
MARKER = "Made-up company kept by the nightly robot (POST-A-648). Not a real business: every party and figure is invented."

CLIENT = {
    "client_name": COMPANY_NAME,
    "entity_type": "Private Limited",
    "pan": COMPANY_PAN,
    "gstin": gstin(HOME_STATE, COMPANY_PAN),
    "state_code": HOME_STATE,
    "state": "Maharashtra",
    "address_line1": "Unit 7, Demo Industrial Estate",
    "city": "Pune",
    "pincode": "411019",
    "gst_filing_frequency": "monthly",
    # Registered from the day it began trading, so its calendar owes no GST return for a month before (POST-A-663).
    "gst_registration_date": "2025-10-01",
    "is_test": True,
    "notes": MARKER,
}


@dataclass(frozen=True)
class Item:
    key: str
    name: str
    hsn: str
    unit: str                 # a CBIC unit quantity code (domain/gst/uqc.py)
    hsn_description: str
    price_paise: int          # what one unit costs to buy (a material) or sells for (a product)
    made_here: bool = False


#: GST on every line is the Schedule II rate of Notification 9/2025-CT(Rate); see the module's header.
GST_RATE_PERCENT = 18.0

ITEMS = (
    Item("angle", "MS angle 40x40x5 mm", "7216", "KGS", "Angles, shapes and sections of iron or non-alloy steel", 62_00),
    Item("sheet", "MS sheet 2 mm cold rolled", "7209", "KGS", "Flat-rolled products of iron or non-alloy steel", 68_00),
    Item("bolt", "Hex bolt and nut set M10", "7318", "NOS", "Screws, bolts, nuts and washers of iron or steel", 9_00),
    Item("paint", "Synthetic enamel paint", "3208", "LTR", "Paints and varnishes based on synthetic polymers", 240_00),
    Item("rod", "Welding electrodes 3.15 mm", "8311", "KGS", "Electrodes coated with flux, for welding", 180_00),
    Item("truss", "Roofing truss set, 6 m span", "7308", "NOS", "Structures and parts of structures of iron or steel",
         11_500_00, made_here=True),
    Item("bracket", "Mounting bracket, mild steel", "7326", "NOS", "Other articles of iron or steel", 95_00, made_here=True),
)
ITEM = {i.key: i for i in ITEMS}

#: What one batch of each product takes. Quantities in the material's own unit.
RECIPES = {
    "truss": {"name": "Roofing truss set, standard", "output": 1,
              "components": {"angle": 85, "sheet": 12, "bolt": 24, "paint": 2, "rod": 1.5}},
    "bracket": {"name": "Mounting brackets, batch of 100", "output": 100,
                "components": {"sheet": 60, "bolt": 100, "paint": 1, "rod": 0.5}},
}


@dataclass(frozen=True)
class Party:
    key: str
    name: str
    state: str
    pan: str
    credit_days: int
    #: A customer's habit: how many days after the due date it usually pays (a supplier's is unused).
    pays_late_by: int = 0
    #: A supplier's goods.
    sells: tuple = ()

    @property
    def gstin(self) -> str:
        return gstin(self.state, self.pan)


CUSTOMERS = (
    Party("pune", "Demo Infra Projects Pune", "27", "ZZDPI1001K", 30, pays_late_by=3),
    Party("nashik", "Demo Warehousing Nashik", "27", "ZZDPW1002L", 45, pays_late_by=10),
    Party("kolhapur", "Demo Agro Sheds Kolhapur", "27", "ZZDPA1003M", 30, pays_late_by=0),
    Party("ahmedabad", "Demo Logistics Parks Ahmedabad", "24", "ZZDPL1004N", 60, pays_late_by=15),
    Party("bengaluru", "Demo Cold Chain Bengaluru", "29", "ZZDPC1005P", 30, pays_late_by=5),
)

SUPPLIERS = (
    Party("steel", "Demo Steel Traders Mumbai", "27", "ZZDPS2001A", 30, sells=("angle", "sheet")),
    Party("fasteners", "Demo Fasteners Pune", "27", "ZZDPF2002B", 30, sells=("bolt",)),
    Party("paints", "Demo Paints Thane", "27", "ZZDPP2003C", 45, sells=("paint",)),
    Party("welding", "Demo Welding Supplies Vapi", "24", "ZZDPW2004D", 30, sells=("rod",)),
)
SUPPLIER_OF = {item: s for s in SUPPLIERS for item in s.sells}

BANK = {"bank_name": "Demo Co-operative Bank", "account_no": "000120004821", "account_type": "Current"}

#: The promoters' money, credited to the bank on the first day.
SHARE_CAPITAL_PAISE = 50_00_000_00
SHARE_CAPITAL_ACCOUNT = "Equity Share Capital"


def customer(key: str) -> Party:
    return next(c for c in CUSTOMERS if c.key == key)


def supplier(key: str) -> Optional[Party]:
    return next((s for s in SUPPLIERS if s.key == key), None)
