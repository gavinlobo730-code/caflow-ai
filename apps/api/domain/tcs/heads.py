"""What tax is collected at source on, and at what rate (POST-A-590).

READ FROM the Income-tax Act, 2025, section 394(1) (Table, Sl. Nos. 1 to 9), with the rates section 85 of the Finance Act, 2026 put in it, both stored in
`docs/compliance/sources/income-tax/`. The code each row goes on the statement under is Annexure 2 of Protean's format of Form 143 (version of 22-07-2026,
`docs/compliance/sources/protean/`). A test reads the three texts and holds every row below to them.

FROM TAX YEAR 2026-27 ONLY. Before 1 April 2026 the tax was section 206C's: other rates, other codes, Form 27EQ, and for a motor vehicle another moment (the
receipt, never the bill). Every statement of that year fell due by 15 May 2026, so nothing of it is still to be collected, and it is refused in words.

REMITTANCES UNDER THE LIBERALISED REMITTANCE SCHEME (Sl. No. 7) ARE NOT HERE: an authorised dealer collects on them, and a bank's remittance is not a sales
invoice of a client of this product.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional

from core.ist_clock import ist_fy_label

#: The day section 394 began: section 1(3) of the Act.
BEGAN_ON = date(2026, 4, 1)

#: Column D of the Table, in basis points, by the serial number of the row.
RATES_BY_FY: Mapping[str, Mapping[int, int]] = {"2026-27": {1: 200, 2: 200, 3: 200, 4: 200, 5: 200, 6: 100, 8: 200, 9: 200}}
LATEST_VERIFIED_FY = "2026-27"

#: Column B of Sl. No. 6: "Sale consideration exceeding ten lakh rupees".
TEN_LAKH_PAISE = 10_00_000_00
#: The statement has one code for a tour package up to this much from a buyer in the year and another above it (Annexure 2, codes 1088 and 1089).
TOUR_LIMIT_PAISE = 10_00_000_00
#: Rows a buyer's declaration reaches: section 394(2), "Table: Sl. Nos. 1 to 5".
ROWS_A_DECLARATION_REACHES = (1, 2, 3, 4, 5)
#: The rows a notification under section 400(1) can be given as the reason for: the statement takes that letter on these codes alone (Annexure 6 of Form 143, letter Z;
#: the Department's checker refuses it on another, its error T_FV_6448, seen on running it).
ROWS_A_NOTIFICATION_REACHES = (6,)


@dataclass(frozen=True)
class Head:
    key: str
    row: int            # the serial number in the Table
    label: str          # what a person picks it by
    code: str           # Annexure 2 of Form 143
    above_ten_lakh: bool = False

    @property
    def section(self) -> str:
        return f"394(1) [Table: Sl. No. {self.row}]"


def _article(key: str, label: str, code: str) -> Head:
    return Head(key, 6, label, code, above_ten_lakh=True)


OVERSEAS_TOUR = Head("overseas_tour", 8, "Overseas tour package", "1088")
#: The code of a tour package once the buyer's packages of the year pass the limit.
TOUR_CODE_ABOVE = "1089"

HEADS: tuple[Head, ...] = (
    Head("scrap", 4, "Scrap", "1073"),
    Head("liquor", 1, "Alcoholic liquor for human consumption", "1068"),
    Head("tendu_leaves", 2, "Tendu leaves", "1069"),
    Head("timber_forest_lease", 3, "Timber obtained under a forest lease", "1070"),
    Head("timber_other", 3, "Timber obtained in any other way", "1071"),
    Head("forest_produce", 3, "Other forest produce obtained under a forest lease", "1072"),
    Head("minerals", 5, "Coal, lignite or iron ore", "1074"),
    _article("motor_vehicle", "Motor vehicle above ₹10 lakh", "1075"),
    _article("wrist_watch", "Wrist watch above ₹10 lakh", "1076"),
    _article("art", "Art piece such as an antique, painting or sculpture, above ₹10 lakh", "1077"),
    _article("collectible", "Collectible such as a coin or stamp, above ₹10 lakh", "1078"),
    _article("boat_or_helicopter", "Yacht, rowing boat, canoe or helicopter above ₹10 lakh", "1079"),
    _article("sunglasses", "Pair of sunglasses above ₹10 lakh", "1080"),
    _article("bag", "Bag such as a handbag or purse, above ₹10 lakh", "1081"),
    _article("shoes", "Pair of shoes above ₹10 lakh", "1082"),
    _article("sportswear", "Sportswear or equipment such as a golf kit, above ₹10 lakh", "1083"),
    _article("home_theatre", "Home theatre system above ₹10 lakh", "1084"),
    _article("horse", "Horse for racing or polo above ₹10 lakh", "1085"),
    OVERSEAS_TOUR,
    Head("parking_lot", 9, "Use of a parking lot for business", "1090"),
    Head("toll_plaza", 9, "Use of a toll plaza for business", "1091"),
    Head("mine_or_quarry", 9, "Use of a mine or quarry for business, other than for mineral oil", "1092"),
)
BY_KEY: Mapping[str, Head] = {h.key: h for h in HEADS}


def rates_for(financial_year: str) -> Mapping[int, int]:
    """The year's own rates, or the latest ones held: the Table stands until a Finance Act changes it. `rate_gap` says when it is the second."""
    return RATES_BY_FY.get(financial_year) or RATES_BY_FY[LATEST_VERIFIED_FY]


def rate_gap(financial_year: str) -> Optional[str]:
    if financial_year in RATES_BY_FY:
        return None
    return (f"The rate is the one in force in FY {LATEST_VERIFIED_FY}. The Finance Act of FY {financial_year} has not been read here, so check that it did not "
            "change it.")


def rate_bps(head: Head, on: date) -> int:
    return rates_for(ist_fy_label(on))[head.row]


def code_for(head: Head, *, above_the_tour_limit: bool = False) -> str:
    return TOUR_CODE_ABOVE if head is OVERSEAS_TOUR and above_the_tour_limit else head.code
