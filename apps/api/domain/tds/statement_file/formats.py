"""The government's own file format for a quarterly TDS statement: how many fields each record has, and the codes it takes (POST-B-132).

READ FROM Protean's published formats, stored in `docs/compliance/sources/protean/`: "Form Number 140 (26Q), Q1 to Q4 (Version 1.1) for Tax Year
2026-27 and onwards" of 22-07-2026 and "File Format 26Q Regular Q1 to Q4 Version 7.8" of 27-05-2025. A test reads those two files and holds every
figure and code below to them, so a new version of the format is a red test and not a rejected statement.

TWO LAYOUTS, ONE PER ACT, and nothing in a 2026 file is where a 1961 file has it: the challan record went from 41 fields to 30, the payee's from
54 to 45, surcharge and cess lost their fields, and the section became the four-digit payment code of section 393. The period picks the layout
(`vocabulary` says which Act), so a belated FY 2025-26 statement prepared today is still the 1961 one.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional


@dataclass(frozen=True)
class Layout:
    """One Act's records. `fields` counts each record's fields, and a record always has all of them: the format counts the delimiters."""
    act_2025: bool
    fields: Mapping[str, int]
    source: str


ACT_1961 = Layout(False, {"FH": 18, "BH": 72, "CD": 41, "DD": 54}, "file format 26Q, regular, version 7.8 of 27-05-2025")
ACT_2025 = Layout(True, {"FH": 18, "BH": 72, "CD": 30, "DD": 45}, "file format of Form 140, regular, version 1.1 of 22-07-2026")

#: The first year the 1961 layout is written for: before FY 2013-14 the section sits in the challan record and not in the payee's.
FIRST_FY_START = 2013

#: Annexure 1. These are the Income-tax Department's own numbers and NOT GST's: Maharashtra is 19 here and 27 there.
STATE_CODES: dict[str, str] = {
    "ANDAMAN AND NICOBAR ISLANDS": "01", "ANDHRA PRADESH": "02", "ARUNACHAL PRADESH": "03", "ASSAM": "04", "BIHAR": "05", "CHANDIGARH": "06",
    "DADRA & NAGAR HAVELI AND DAMAN & DIU": "07", "DELHI": "09", "GOA": "10", "GUJARAT": "11", "HARYANA": "12", "HIMACHAL PRADESH": "13",
    "JAMMU & KASHMIR": "14", "KARNATAKA": "15", "KERALA": "16", "LAKSHWADEEP": "17", "MADHYA PRADESH": "18", "MAHARASHTRA": "19", "MANIPUR": "20",
    "MEGHALAYA": "21", "MIZORAM": "22", "NAGALAND": "23", "ODISHA": "24", "PONDICHERRY": "25", "PUNJAB": "26", "RAJASTHAN": "27", "SIKKIM": "28",
    "TAMIL NADU": "29", "TRIPURA": "30", "UTTAR PRADESH": "31", "WEST BENGAL": "32", "CHHATTISGARH": "33", "UTTARAKHAND": "34", "JHARKHAND": "35",
    "TELANGANA": "36", "LADAKH": "37",
}
#: Other ways the same State is written on a client's record.
_STATE_ALIASES = {
    "ANDAMAN AND NICOBAR": "ANDAMAN AND NICOBAR ISLANDS", "DADRA AND NAGAR HAVELI AND DAMAN AND DIU": "DADRA & NAGAR HAVELI AND DAMAN & DIU",
    "DADRA AND NAGAR HAVELI": "DADRA & NAGAR HAVELI AND DAMAN & DIU", "DAMAN AND DIU": "DADRA & NAGAR HAVELI AND DAMAN & DIU",
    "JAMMU AND KASHMIR": "JAMMU & KASHMIR", "PUDUCHERRY": "PONDICHERRY", "ORISSA": "ODISHA", "UTTARANCHAL": "UTTARAKHAND", "NEW DELHI": "DELHI",
    "NCT OF DELHI": "DELHI", "CHATTISGARH": "CHHATTISGARH", "TAMILNADU": "TAMIL NADU",
}


def state_code(name: Optional[str]) -> Optional[str]:
    said = " ".join(str(name or "").upper().split())
    plain = said.replace("&", "AND")
    return STATE_CODES.get(said) or STATE_CODES.get(_STATE_ALIASES.get(said) or _STATE_ALIASES.get(plain) or "")


#: Annexure 4, for the kinds of client the product records. A society is not here: the annexure gives an association of persons two codes, one
#: of them for a trust, and an artificial juridical person a third, and which a registered society is, is the CA's to say.
CATEGORY_OF_ENTITY: dict[str, str] = {
    "Private Limited": "K", "Public Limited": "K", "Partnership": "F", "LLP": "F", "Proprietorship": "Q", "Individual": "Q", "HUF": "Q",
    "Trust": "T", "AOP": "P", "BOI": "B",
}
#: The categories a CA may choose. The government's own (A, S, D, E, G, H, L, N) are not offered: each needs fields this file does not write.
CATEGORIES: dict[str, str] = {
    "K": "Company", "M": "Branch / Division of Company", "P": "Association of Person (AOP)", "T": "Association of Person (Trust)",
    "J": "Artificial Juridical Person", "B": "Body of Individuals", "Q": "Individual/HUF", "F": "Firm",
}

#: Annexure 2 of the 1961 layout, by the key the books store. A section is here only under the limb whose rate it bears: `194I` and `194J` alone
#: have no code for a statement from FY 2013-14 and FY 2020-21, so an unsplit one is a stop and not a guess. A director's remuneration
#: (s.194J(1)(ba)) is 4JB: the annexure gives s.194J two codes, one "@2%" for technical services, film royalty and call centres, and one
#: "professional service or royalty etc. (@10%)", and the director's 10% is the second.
SECTION_CODES_1961: dict[str, str] = {
    "193": "193", "194": "194", "194A": "94A", "194B": "94B", "194C": "94C", "194D": "94D", "194G": "94G", "194H": "94H", "194I(A)": "4IA",
    "194I(B)": "4IB", "194J(A)": "4JA", "194J(B)": "4JB", "194J(BA)": "4JB", "194K": "94K", "194LA": "94L", "194O": "94O", "194Q": "94Q", "194R": "94R", "194S": "94S",
    "194T": "94T",
}

#: Annexure 7. 200 is tax the deductor pays over, 400 a demand the Department raised.
MINOR_HEADS = ("200", "400")
