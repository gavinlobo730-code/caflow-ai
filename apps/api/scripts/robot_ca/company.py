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
    # The two the company bought its machine and its laptop from (stage 4): they sell no raw material.
    Party("machines", "Demo Machine Tools Nashik", "27", "ZZDPM2005E", 15),
    Party("computers", "Demo Computers Pune", "27", "ZZDPC2006F", 7),
)
SUPPLIER_OF = {item: s for s in SUPPLIERS for item in s.sells}

BANK = {"bank_name": "Demo Co-operative Bank", "account_no": "000120004821", "account_type": "Current"}

#: The promoters' money, credited to the bank on the first day: the two directors' (`DIRECTORS`), half each.
SHARE_CAPITAL_PAISE = 50_00_000_00
SHARE_CAPITAL_ACCOUNT = "Equity Share Capital"


def customer(key: str) -> Party:
    return next(c for c in CUSTOMERS if c.key == key)


def supplier(key: str) -> Optional[Party]:
    return next((s for s in SUPPLIERS if s.key == key), None)


# ── Stage 3: the people, the director's loan and the registrations payroll and TDS need ───────────────────────────────────

@dataclass(frozen=True)
class Employee:
    code: str
    name: str
    designation: str
    pan: str
    uan: str
    basic_paise: int
    hra_percent: float
    special_paise: int
    esi: bool
    #: Employed mainly in a managerial capacity, whom Maharashtra's Labour Welfare Fund Act does not count.
    manager: bool = False


#: Every name says it is made up. Their PANs, UANs and bank accounts are invented; a UAN starts 9999 and an account number
#: 0000, so neither can be anybody's. The plant manager's pay is the only one above the tax that a salary attracts, so the
#: quarterly salary statement has a deduction in it; the others are the shop floor, under the ESI wage limit.
EMPLOYEES = (
    Employee("DFW001", "Ravi Demo-Welder", "Welder", "ZZDPR3001A", "999900000001", 12_000_00, 20.0, 3_500_00, True),
    Employee("DFW002", "Sunil Demo-Fitter", "Fitter", "ZZDPS3002B", "999900000002", 11_500_00, 20.0, 3_000_00, True),
    Employee("DFW003", "Anita Demo-Painter", "Painter", "ZZDPA3003C", "999900000003", 10_500_00, 20.0, 2_500_00, True),
    Employee("DFW004", "Imran Demo-Helper", "Helper", "ZZDPI3004D", "999900000004", 9_500_00, 20.0, 2_000_00, True),
    Employee("DFW005", "Kavita Demo-Clerk", "Stores clerk", "ZZDPK3005E", "999900000005", 11_000_00, 20.0, 3_000_00, True),
    Employee("DFW006", "Mahesh Demo-Manager", "Plant manager", "ZZDPM3006F", "999900000006", 60_000_00, 40.0, 46_000_00, False, manager=True),
)

DEMO_IFSC = "DEMO0000001"
DEMO_BANK_NAME = "Demo Co-operative Bank"

#: Made-up registrations, in the shapes the product stores: an EPF establishment code, an ESIC employer code, a labour
#: identification number and Maharashtra's professional-tax registrations.
REGISTRATIONS = {"epf_establishment_code": "MHPUN0099999000", "esic_employer_code": "99000000990009999",
                 "lin": "9999999999"}
PT_STATE = "MH"
PT_REGISTRATIONS = {"ptrc_number": "27999999999P", "ptec_number": "99999999999P"}

#: The director lends the company money on 3 November 2025, at twelve per cent a year counted by the day (actual days over
#: 365), and the interest is credited to the loan at every month's end less the tax the company deducts from it (section
#: 194A of the 1961 Act until 31 March 2026; the product's engine decides the section, the threshold and the rate for each
#: year). November and not the first day: the live company's October bank statements were uploaded before this stage existed,
#: and a line dated in a week already uploaded would never reach the bank.
DIRECTOR = Party("director", "Demo Director One", "27", "ZZDPD4001G", 0)
DIRECTOR_LOAN_PAISE = 20_00_000_00
DIRECTOR_LOAN_ON = date(2025, 11, 3)
DIRECTOR_LOAN_INTEREST_BPS = 1200
#: The board, recorded in the MCA workspace: the AOC-4, MGT-7 and ADT-1 are signed by a director with a DIN (the product's MCA
#: walk-through, retired on 17-12-2026, refused a company with no director on record, and the robot stopped there on 7-12-2026,
#: at the first ADT-1). Two directors, both "Demo", both appointed the day the company was incorporated. The DINs are invented like the PANs:
#: eight digits, taken from the top of the range so that neither reads as an ordinary one.
DIRECTORS = ((DIRECTOR.name, "99990001", DIRECTOR.pan), ("Demo Director Two", "99990002", "ZZDPD4002H"))
LOAN_ACCOUNT = "Unsecured Loan from Director"
INTEREST_ACCOUNT = "Interest on Unsecured Loans"

#: The engagements the firm holds for the company, so the compliance calendar carries GST, TDS and payroll deadlines (the
#: calendar generates a deadline for a keyword in an active engagement's service). The fee is the firm's own business.
ENGAGEMENTS = (("GST Returns", 3_000_00), ("TDS Returns", 2_000_00), ("Payroll", 2_500_00), ("Advance Tax", 1_000_00))


@dataclass(frozen=True)
class Asset:
    """Something the company bought to keep, not to sell (stage 4). It comes as the supplier's tax invoice, entered as a
    purchase bill, and is capitalised from that bill, so its tax credit reaches the return through the bill as any other's."""
    key: str
    name: str
    #: The product's own category; the product takes the useful life from Schedule II Part C for it (a general plant and
    #: machinery's 15 years, an end user device's 3: read in the Companies Act 2013 as on 1-9-2026, stored under
    #: docs/compliance/sources/companies-act/) and the robot does not override it.
    category: str
    #: Both are in Schedule II (9% central tax) of Notification 9/2025-Central Tax (Rate): S. No. 442 (8456, machine
    #: tools working by plasma arc) and S. No. 456 (8471, automatic data processing machines), read in the stored copy.
    hsn: str
    #: The heading's own words, from the notification's row, for the firm's HSN library.
    hsn_description: str
    supplier: str
    bought_on: date
    cost_paise: int
    location: str
    custodian: str


#: The cutting machine every product passes through, and the accounts office's laptop, bought in November 2025 (the live
#: company's October bank statements were uploaded before this stage existed). Straight line, the company's choice
#: (Schedule II allows either method); the residual value is Schedule II Part A paragraph 3(i)'s five per cent.
ASSETS = (
    Asset("cutter", "CNC plasma cutting machine", "Plant & Machinery", "8456",
          "Machine-tools for working any material by removal of material by plasma arc processes", "machines", date(2025, 11, 5),
          9_50_000_00,
          "Factory floor, bay 1", "Production supervisor"),
    Asset("laptop", "Laptop for the accounts office", "Computer & IT Equipment", "8471",
          "Automatic data processing machines and units thereof", "computers", date(2025, 11, 7),
          75_000_00, "Accounts office", "Accounts executive"),
)
RESIDUAL_PERCENT = 5


#: The company's income-tax regime: section 115BAA, which a domestic company elects (Form 10-IC, filed on the income-tax portal
#: by the due date of its first return under the section) and which the product's engine computes at the rate it holds. The
#: product has nowhere to record the election itself; the robot states it on every computation it asks for.
TAX_REGIME = "115BAA"
