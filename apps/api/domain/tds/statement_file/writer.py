"""The TDS statement file itself: the text the government's File Validation Utility (FVU) checks and the CA then furnishes (POST-B-132).

WHAT IT IS MADE FROM. The statement the books already produced (`tds_return_service`, the same answer the screen shows) and who files it. Nothing
is computed here but the sums the format asks for, so the file cannot say anything the Summary and Deductees tabs do not.

IT IS A WHOLE FILE OR NONE. A record in the wrong shape gets the whole statement rejected, and a payee left out of an accepted one gets no credit
for tax that was withheld from them. So everything the format needs and the books do not hold is a STOP, in words that say what to record and
where, and no file is offered while there is one. What the CA should know and can live with is a NOTE.

WHAT THE FORMAT FORCES, each read from it and not chosen:
    * A payee's row sits under one challan, and in the 1961 layout its tax deducted must equal its tax deposited. So tax nobody has deposited, or
      whose challan is not recorded here, stops the file; and a deduction paid by two challans is two rows, whose amounts add up to the one paid.
    * A challan is whole rupees, and its total is at least what its rows deposit plus its interest, fee and other amounts.
    * An amount has two decimals, a rate four, a date is ddmmyyyy, a record has every one of its fields, and a line ends in CR LF.
    * The file is ASCII and `^` separates its fields, so neither that sign nor a letter outside ASCII can be in a name.

WHAT IT DOES NOT CLAIM. The FVU wants the list of paid challans the deductor downloads under its own login (the CSI file) before it will look at a
statement with a challan in it. That list needs a login the product does not have, so a statement with challans is held to the format here and
proven by the CA's own run of the FVU. `CHECKED_AS_FAR_AS` says which part was run through it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This builds a file; it transmits nothing.
"""
from __future__ import annotations

import re
import textwrap
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping, Optional

from core.brand import PRODUCT_NAME
from domain.money_sentence import rupee_text
from domain.pan import is_pan
from domain.tds.statement_file import formats

#: The Department's words for a payee whose PAN is not available, where none was given. The other two (PANAPPLIED, PANINVALID) are statements by
#: the payee, which nothing here records.
NO_PAN = "PANNOTAVBL"
_LINE, _LINES = 25, 5
#: What the file header calls the statement: the residents' or the salary one.
_FILE_TYPE = {"26Q": "NS1", "140": "NS1", "138": "SL1"}
_SALARY = "138"
#: Form 138's Annexure 6, of code C: "TDS deducted amount in deductee details should not be less than 20% of Amount paid/ credited in this case".
_SALARY_WITHOUT_A_PAN = 20.0
#: Below this rate the 1961 utility refuses a row with no PAN (its errors T-FV-4348 and T-FV-4278, seen on running it: 4% refused, 5% taken).
#: It is section 206AA's lowest rate, the one its provisos leave for sections 194O and 194Q.
_LEAST_WITHOUT_A_PAN = 5.0

CHECKED_AS_FAR_AS = (
    "The layout follows the Income-tax Department's published file format. The Department's File Validation Utility (FVU) accepts a statement of "
    "this layout with no tax in it. For one with challans it first asks for your list of paid challans (the CSI file, from e-Pay Tax under the "
    "deductor's TAN login), so run this file through the FVU with that list before you furnish it.")


@dataclass(frozen=True)
class Party:
    """The deductor, or the person responsible for deducting. `address` is the lines before the city."""
    name: str = ""
    pan: str = ""
    address: tuple[str, ...] = ()
    city: str = ""
    state: str = ""
    pincode: str = ""
    email: str = ""
    phone: str = ""
    designation: str = ""


@dataclass(frozen=True)
class Filing:
    """What the statement asks about its filing that no posted document says. None means nobody has answered."""
    category: Optional[str] = None
    filed_before: Optional[bool] = None
    previous_token: str = ""
    deductor_moved: Optional[bool] = None
    responsible_moved: Optional[bool] = None
    gstin: str = ""


@dataclass
class StatementFile:
    text: Optional[str] = None
    filename: Optional[str] = None
    stops: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    challans: int = 0
    rows: int = 0


def _money(p: int) -> str:
    """Rupees and two decimals with no grouping, as the format asks: a program reads it."""
    return f"{p // 100}.{p % 100:02d}"


def _day(iso: Any) -> str:
    d = date.fromisoformat(str(iso)[:10])
    return f"{d.day:02d}{d.month:02d}{d.year:04d}"


def _rate(pct: Any) -> str:
    return f"{float(pct or 0):.4f}"


def _ascii(value: Any) -> str:
    """The text as the file can carry it: accents dropped, the field separator and anything still outside ASCII a space, single spaces."""
    said = unicodedata.normalize("NFKD", str(value or "")).replace("’", "'").replace("–", "-").replace("—", "-")
    return " ".join("".join(" " if c == "^" or not (32 <= ord(c) < 127) else c for c in said if not unicodedata.combining(c)).split())


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _mobile(value: Any) -> str:
    """Ten digits, with the country code or a leading nought taken off, or nothing."""
    d = _digits(value)
    d = d[2:] if len(d) == 12 and d.startswith("91") else d[1:] if len(d) == 11 and d.startswith("0") else d
    return d if len(d) == 10 else ""


def _email_ok(value: str) -> bool:
    return len(value) <= 75 and bool(re.fullmatch(r"[^\s@^]+@[^\s@^]+\.[^\s@^]+", value))


def _address(party: Party) -> Optional[list[str]]:
    """The five lines of twenty-five letters, the city on the last, or None where the address does not fit them."""
    words = textwrap.wrap(_ascii(", ".join(a for a in party.address if a)), _LINE, break_long_words=True)
    city = _ascii(party.city)
    if len(words) > _LINES - 1 or len(city) > _LINE or not words:
        return None
    return words + [""] * (_LINES - 1 - len(words)) + [city]


def _record(kind: str, layout: formats.Layout, values: Mapping[int, str]) -> list[str]:
    out = [""] * layout.fields[kind]
    out[1] = kind
    for position, value in values.items():
        out[position - 1] = value
    return out


def _party_stops(who: str, where: str, p: Party) -> list[str]:
    """What a block of the batch header still needs, one sentence naming all of it."""
    need = []
    if not _ascii(p.name):
        need.append("name")
    if not is_pan(p.pan):
        need.append("PAN")
    if not any(a.strip() for a in p.address) or not p.city.strip():
        need.append("address and city")
    if formats.state_code(p.state) is None:
        need.append("State")
    if len(_digits(p.pincode)) != 6:
        need.append("pincode")
    if not _email_ok(p.email.strip()):
        need.append("email address")
    if not _mobile(p.phone):
        need.append("ten-digit mobile number")
    out = [f"{who}: the statement needs the {_and(need)}. {where}"] if need else []
    if "address and city" not in need and _address(p) is None:
        out.append(f"{who}: the address does not fit the statement's four lines of 25 letters and a city line. Shorten it. {where}")
    return out


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _several(names: list[str]) -> str:
    seen = list(dict.fromkeys(names))
    return ", ".join(seen[:5]) + (f" and {len(seen) - 5} more" if len(seen) > 5 else "")


@dataclass
class _Row:
    """One payee row: one deduction, or the part of it one challan paid."""
    source: dict
    challan: str
    amount: int
    tax: int
    surcharge: int
    cess: int


def _share(total: int, parts: list[int]) -> list[int]:
    """`total` divided over the parts in their proportion, in whole paise that add up to it: each takes what the parts so far have earned."""
    whole, out, done, given = sum(parts), [], 0, 0
    for p in parts:
        done += p
        upto = (total * done) // whole
        out.append(upto - given)
        given = upto
    return out


def _rows_of(d: dict) -> list[_Row]:
    parts = [(str(c), int(p)) for c, p in (d.get("deposited_by") or []) if int(p) > 0]
    amount, tax = int(d.get("payment_amount_paise") or 0), int(d.get("tds_deducted_paise") or 0)
    surcharge, cess = int(d.get("surcharge_paise") or 0), int(d.get("cess_paise") or 0)
    if tax == 0:
        return [_Row(d, "", amount, 0, 0, 0)]
    each = [p for _, p in parts]
    return [_Row(d, c, a, t, s, x) for (c, t), a, s, x in
            zip(parts, _share(amount, each), _share(surcharge, each), _share(cess, each), strict=True)]


def _whole_rupees(challan: dict) -> bool:
    return all(int(challan.get(k) or 0) % 100 == 0 for k in ("tds_paise", "surcharge_paise", "interest_paise", "penalty_paise", "total_paise"))


def _challan_name(c: dict) -> str:
    return f"challan {c.get('challan_no') or 'with no number'} of {c.get('payment_date') or 'no date'}"


def _challan_stops(challans: list[dict]) -> list[str]:
    out = []
    for c in challans:
        need = []
        if len(_digits(c.get("bsr_code"))) != 7:
            need.append("a 7-digit BSR code")
        if not 1 <= len(_digits(c.get("challan_no"))) <= 5:
            need.append("a challan serial number of up to 5 digits")
        if not c.get("payment_date"):
            need.append("the date it was paid")
        if str(c.get("minor_head") or "") not in formats.MINOR_HEADS:
            need.append("minor head 200 or 400")
        if need:
            out.append(f"The {_challan_name(c)} needs {_and(need)}. Retract it on the Challans tab and record it again.")
        if not _whole_rupees(c):
            out.append(f"The {_challan_name(c)} is not in whole rupees, and a challan is paid in whole rupees.")
        parts = sum(int(c.get(k) or 0) for k in ("tds_paise", "surcharge_paise", "interest_paise", "penalty_paise"))
        if parts != int(c.get("total_paise") or 0):
            out.append(f"The {_challan_name(c)} totals {rupee_text(int(c.get('total_paise') or 0))}, but its tax, surcharge, interest and penalty "
                       f"add up to {rupee_text(parts)}.")
    return out


def _too_low_without_a_pan(layout: formats.Layout, d: dict, salary: bool) -> bool:
    """Whether the format refuses this row: no PAN, and tax under the least rate it takes for one. Form 140 did not object to any."""
    if is_pan(str(d.get("deductee_pan") or "")) or not int(d.get("tds_deducted_paise") or 0):
        return False
    least = _SALARY_WITHOUT_A_PAN if salary else 0.0 if layout.act_2025 else _LEAST_WITHOUT_A_PAN
    return float(d.get("tds_rate_pct") or 0) < least


def _payee_stops(layout: formats.Layout, deductees: list[dict], *, salary: bool = False) -> list[str]:
    """What stops the file in the payees' rows, one sentence a cause, naming the payees."""
    unpaid, unnamed, no_reason, certificate, too_low = [], [], [], [], []
    uncoded: dict[str, list[str]] = {}
    short = 0
    for d in deductees:
        name = str(d.get("deductee_name") or "").strip()
        tax, paid = int(d.get("tds_deducted_paise") or 0), int(d.get("tds_deposited_paise") or 0)
        if tax > paid:
            unpaid.append(name)
            short += tax - paid
        if _section(layout, d) is None:
            uncoded.setdefault(_why_no_code(layout, d), []).append(name)
        if not _ascii(name) or name.startswith("Unknown "):
            unnamed.append(f"a payment of {d.get('payment_date')}")
        if _too_low_without_a_pan(layout, d, salary):
            too_low.append(name)
        if tax == 0 and not d.get("remark_flag") and not d.get("is_lower_deduction"):
            no_reason.append(name)
        if d.get("is_lower_deduction") and not re.fullmatch(r"[A-Z0-9]{10}([A-Z0-9]{5})?" if layout.act_2025 else r"[A-Z0-9]{10}", _certificate(d)):
            certificate.append(name)
    out = []
    if unpaid:
        out.append(f"{rupee_text(short)} of tax deducted has no challan recorded: {_several(unpaid)}. Every payee's row sits under the challan that "
                   "paid its tax, so pay it, record the challan and prepare the statement again.")
    out += [f"{_several(names)}: {why}" for why, names in uncoded.items()]
    if too_low:
        out.append(f"No PAN is recorded, and tax was deducted at less than {20 if salary else 5}%: {_several(too_low)}. The Department does not "
                   f"take such a row. Record the PAN on the {'employee' if salary else 'supplier'}, or correct the deduction.")
    if unnamed:
        out.append(f"A payee has no name: {_several(unnamed)}.")
    if no_reason:
        out.append(f"No tax was deducted and no reason is recorded for: {_several(no_reason)}.")
    if certificate:
        out.append(f"The lower-deduction certificate number is not one the statement takes ({'10 or 15' if layout.act_2025 else '10'} letters and "
                   f"digits): {_several(certificate)}.")
    return out


def _why_no_code(layout: formats.Layout, d: dict) -> str:
    """Why a row has no section code, in the words the statement's own row gives where it has them. Its last sentence, on reading the code off the Rules
    and keying it on the portal, is for a CA who keys: here the row is settled on the supplier and the file prepared again."""
    if layout.act_2025 and d.get("payment_code_gap"):
        return str(d["payment_code_gap"]).split(" Read the code off")[0].split(", or read the code off")[0].rstrip(".") + "."
    section = re.sub(r"\((\w+)\)$", lambda m: m.group(0).lower(), str(d.get("section_1961") or d.get("section") or "no section"))
    return f"the statement has no code for section {section}, so record the exact section on the supplier."


def _certificate(d: dict) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(d.get("lower_deduction_cert") or "").upper())


def _section(layout: formats.Layout, d: dict) -> Optional[str]:
    if layout.act_2025:
        return str(d["payment_code"]) if d.get("payment_code") else None
    return formats.SECTION_CODES_1961.get(str(d.get("section_1961") or "").strip().upper())


def _is_company(d: dict) -> bool:
    """1 or 2 in the 1961 layout. The PAN says it, by its fourth letter; where there is none, a company's name does, because section 4(1)(a) of the
    Companies Act 2013 ends every limited company's name in "Limited"."""
    pan = str(d.get("deductee_pan") or "")
    if is_pan(pan):
        return pan[3] == "C"
    return bool(re.search(r"\b(LIMITED|LTD)\b\.?$", _ascii(d.get("deductee_name")).upper()))


def _flag(d: dict) -> str:
    """Annexure 6. A certificate is A, a rate raised because there is no PAN is C, and a nil row's own reason is the caller's (`remark_flag`)."""
    if d.get("is_lower_deduction"):
        return "A"
    if not is_pan(str(d.get("deductee_pan") or "")) and int(d.get("tds_deducted_paise") or 0) > 0:
        return "C"
    return str(d.get("remark_flag") or "")


#: The number of a payee's own declaration, where the row's letter is B: 26 characters for a Form No. 121 (field 31), and ten in the earlier format (field 34),
#: which is optional there. One of another length was recorded as the payer allotted it and is left off the file, never cut.
_FORM_121_NUMBER, _DECLARATION_NUMBER_1961 = 26, 10


def _payee(layout: formats.Layout, r: _Row, *, line: int, challan_no: int, row_no: int, reference: int, salary: bool = False, deposited_on: str = "") -> list[str]:
    """One payee's record. The salary statement has no rate on it and asks the day the challan was paid; the residents' is the other way round."""
    d = r.source
    pan = str(d.get("deductee_pan") or "").upper()
    known = is_pan(pan)
    taxed = r.tax > 0
    paid_on, tax, amount = _day(d["payment_date"]), _money(r.tax), _money(r.amount)
    rate = _rate(d.get("tds_rate_pct") if taxed else 0)
    name = _ascii(d["deductee_name"])[:75].strip()
    flag, certificate = _flag(d), _certificate(d) if d.get("is_lower_deduction") else ""
    declared = re.sub(r"[^A-Z0-9]", "", str(d.get("declaration_number") or "").upper()) if flag == "B" else ""
    if layout.act_2025:
        return _record("DD", layout, {
            1: str(line), 3: "1", 4: str(row_no), 5: str(challan_no), 6: "O", 8: pan if known else NO_PAN, 9: name, 15: _section(layout, d) or "",
            18: "Y" if taxed else "N", 19: paid_on, 20: amount, 24: tax, 25: tax, 27: paid_on if taxed else "",
            28: "" if salary else rate, 29: deposited_on if salary else "", 31: declared if len(declared) == _FORM_121_NUMBER else "", 32: flag, 33: certificate})
    return _record("DD", layout, {
        1: str(line), 3: "1", 4: str(challan_no), 5: str(row_no), 6: "O", 8: "1" if _is_company(d) else "2", 10: pan if known else NO_PAN,
        12: "" if known else f"NOPAN{reference:05d}", 13: name, 14: _money(r.tax - r.surcharge - r.cess), 15: _money(r.surcharge), 16: _money(r.cess),
        17: tax, 19: tax, 22: amount, 23: paid_on, 24: paid_on if taxed else "", 26: rate, 30: flag, 33: _section(layout, d) or "",
        34: certificate or (declared if len(declared) == _DECLARATION_NUMBER_1961 else "")})


def _challan(layout: formats.Layout, c: Optional[dict], rows: list[_Row], *, line: int, number: int, quarter_end: str) -> list[str]:
    """One challan and the sums of its rows. `c` is None for the nil challan, which carries the rows no tax was deducted on."""
    tax = sum(r.tax for r in rows)
    surcharge, cess = sum(r.surcharge for r in rows), sum(r.cess for r in rows)
    nil = c is None
    c = c or {}
    income_tax = int(c.get("tds_paise") or 0)
    on_challan = int(c.get("surcharge_paise") or 0)
    interest, other, total = _money(int(c.get("interest_paise") or 0)), _money(int(c.get("penalty_paise") or 0)), _money(int(c.get("total_paise") or 0))
    bsr, serial = _digits(c.get("bsr_code")), _digits(c.get("challan_no")).zfill(5) if not nil else ""
    paid_on = _day(quarter_end if nil else c["payment_date"])
    head = "" if nil else str(c.get("minor_head"))
    same = {1: str(line), 3: "1", 4: str(number), 5: str(len(rows)), 6: "Y" if nil else "N"}
    if layout.act_2025:
        return _record("CD", layout, {
            **same, 8: _money(income_tax + on_challan), 9: interest, 10: "0.00", 11: other, 12: total, 13: "" if nil else "C", 15: bsr, 17: serial,
            19: paid_on, 21: _money(tax), 22: _money(tax), 23: head, 24: interest, 25: other})
    return _record("CD", layout, {
        **same, 12: serial, 16: bsr, 18: paid_on, 22: _money(income_tax), 23: _money(on_challan), 24: "0.00", 25: interest, 26: other, 27: total,
        29: _money(tax), 30: _money(tax - surcharge - cess), 31: _money(surcharge), 32: _money(cess), 33: _money(tax), 34: interest, 35: other,
        37: "" if nil else "N", 39: "0.00", 40: head})


def _batch(layout: formats.Layout, statement: dict, deductor: Party, person: Party, filing: Filing, *, category: str, challans: int, total: int) -> list[str]:
    fy = str(statement["financial_year"])
    start = int(fy[:4])
    home, theirs = _address(deductor) or [""] * _LINES, _address(person) or [""] * _LINES
    same = {
        1: "2", 3: "1", 4: str(challans), 5: str(statement["form"]), 9: _digits(filing.previous_token) if filing.filed_before else "",
        13: str(statement["tan"]).upper(), 15: deductor.pan.upper(), 16: f"{start + 1}{(start + 2) % 100:02d}", 17: f"{start}{(start + 1) % 100:02d}",
        18: str(statement["quarter"]), 19: _ascii(deductor.name)[:75], **{21 + i: v for i, v in enumerate(home)},
        26: formats.state_code(deductor.state) or "", 27: _digits(deductor.pincode), 28: deductor.email.strip(), 32: category,
        33: _ascii(person.name)[:75], 34: _ascii(person.designation)[:20], **{35 + i: v for i, v in enumerate(theirs)},
        40: formats.state_code(person.state) or "", 41: _digits(person.pincode), 42: person.email.strip(), 47: _money(total),
        52: "Y" if filing.filed_before else "N", 59: person.pan.upper(), 69: filing.gstin.strip().upper()}
    if statement["form"] == _SALARY:
        # How many salary detail records follow: none, for these three quarters. The format says to leave it empty; its own sample file writes a
        # nought and its checker refuses the statement without one (T-FV-2127, seen on running it).
        same[49] = "0"
    if layout.act_2025:
        return _record("BH", layout, {**same, 20: "INDIA", 29: "91", 30: _mobile(deductor.phone), 43: "INDIA", 44: "91", 45: _mobile(person.phone)})
    return _record("BH", layout, {
        **same, 20: "NA", 31: "Y" if filing.deductor_moved else "N", 43: _mobile(person.phone), 46: "Y" if filing.responsible_moved else "N", 51: "N"})


def _filing_stops(layout: formats.Layout, statement: dict, filing: Filing, category: Optional[str], person: Party) -> list[str]:
    form = statement["form"]
    out = []
    if category is None:
        out.append("Choose what kind of deductor this client is: the statement's list has no one entry for how the client is recorded.")
    if not _ascii(person.designation):
        out.append("The person responsible for deducting tax needs a designation, such as Proprietor or Director.")
    if filing.filed_before is None:
        out.append(f"Say whether a Form {form} statement was furnished for an earlier quarter.")
    elif filing.filed_before and len(_digits(filing.previous_token)) != 15:
        out.append(f"Give the 15-digit provisional receipt number (PRN) of the last Form {form} statement furnished before this one.")
    if not layout.act_2025 and (filing.deductor_moved is None or filing.responsible_moved is None):
        out.append("Say whether the client's address, or the responsible person's, has changed since the last statement.")
    return out


def _in_challan_order(statement: dict, rows: list[_Row]) -> tuple[list[tuple[Optional[dict], list[_Row]]], list[dict]]:
    """The challans that paid something on this statement, in date order, each with its rows, the nil rows last; and the challans that paid nothing."""
    by_id: dict[str, list[_Row]] = {}
    for r in rows:
        by_id.setdefault(r.challan, []).append(r)
    listed = sorted(statement.get("challans") or [], key=lambda c: (str(c.get("payment_date") or ""), str(c.get("challan_no") or ""), str(c.get("id") or "")))
    used: list[tuple[Optional[dict], list[_Row]]] = [(c, by_id[str(c.get("id"))]) for c in listed if str(c.get("id")) in by_id]
    if by_id.get(""):
        used.append((None, by_id[""]))
    return used, [c for c in listed if str(c.get("id")) not in by_id]


def layout_for(financial_year: str) -> Optional[formats.Layout]:
    start = int(str(financial_year)[:4])
    return formats.ACT_2025 if start >= 2026 else formats.ACT_1961 if start >= formats.FIRST_FY_START else None


def build(statement: dict, *, deductor: Party, person: Party, filing: Filing, entity_type: Optional[str], today: date) -> StatementFile:
    """The statement file, or what stops it. `statement` is what `tds_26q_from_books` or `tds_24q_from_books` answers, each payee carrying
    `deposited_by`. A salary statement comes here for the first three quarters of a 2025-Act year only (`statement_pack.no_file_because`)."""
    out = StatementFile()
    layout = layout_for(statement["financial_year"])
    if layout is None:
        out.stops.append(f"The file format held here begins with FY {formats.FIRST_FY_START}-{(formats.FIRST_FY_START + 1) % 100}.")
        return out
    deductees = list(statement.get("deductees") or [])
    salary = statement["form"] == _SALARY
    category = filing.category or formats.CATEGORY_OF_ENTITY.get(str(entity_type or ""))
    if category not in formats.CATEGORIES:
        category = None
    if not deductees:
        out.stops.append("There is no payee on this statement, and the statement needs at least one.")
    if str(statement["period"]["end"]) >= today.isoformat():
        out.stops.append("The quarter has not ended, and the statement is for the whole of it.")
    out.stops += _party_stops("The client", "Record it on the client's profile.", deductor)
    out.stops += _party_stops("The person responsible for deducting tax", "Fill it in on this screen.", person)
    out.stops += _filing_stops(layout, statement, filing, category, person)
    out.stops += _payee_stops(layout, deductees, salary=salary)
    rows = [r for d in deductees for r in _rows_of(d)]
    used, unused = _in_challan_order(statement, rows)
    out.stops += _challan_stops([c for c, _ in used if c is not None])
    if out.stops:
        return out

    lines = [_record("FH", layout, {1: "1", 3: _FILE_TYPE[str(statement["form"])], 4: "R", 5: _day(today), 6: "1", 7: "D", 8: str(statement["tan"]).upper(), 9: "1", 10: PRODUCT_NAME})]
    total = sum(int(c.get("total_paise") or 0) for c, _ in used if c is not None)
    lines.append(_batch(layout, statement, deductor, person, filing, category=category or "", challans=len(used), total=total))
    unknown = 0
    for number, (challan, own) in enumerate(used, start=1):
        lines.append(_challan(layout, challan, own, line=len(lines) + 1, number=number, quarter_end=statement["period"]["end"]))
        for row_no, r in enumerate(own, start=1):
            unknown += not is_pan(str(r.source.get("deductee_pan") or ""))
            lines.append(_payee(layout, r, line=len(lines) + 1, challan_no=number, row_no=row_no, reference=unknown,
                                salary=salary, deposited_on=_day(challan["payment_date"]) if challan else ""))
    out.text = "".join("^".join(line) + "\r\n" for line in lines)
    out.filename = f"{statement['form']}{statement['quarter']}.txt"
    out.challans, out.rows = len(used), len(rows)
    out.notes = _notes(layout, deductees, unused, salary=salary)
    return out


#: Sub-rule (4)(v) to (vii) of Rule 31A of the 1962 Rules puts these payments on the statement, and Annexure 6 of both formats has their codes. The books' own
#: statement carries the ones it can give a recorded reason for (POST-A-940), so where it carries none the file says what would bring one in.
NOTHING_DEDUCTED_IS_NOT_HERE = (
    "Only payments with tax deducted are in this file: no certificate for no deduction and no declaration ({declaration}, or a transporter's) is recorded for a "
    "payment of this quarter. If this client received one, record it and prepare the statement again.")


def _notes(layout: formats.Layout, deductees: list[dict], unused: list[dict], *, salary: bool = False) -> list[str]:
    notes = ["Only employees tax was deducted from are in this file."] if salary else []
    if not salary and not any(d.get("remark_flag") for d in deductees):
        notes.append(NOTHING_DEDUCTED_IS_NOT_HERE.format(declaration="Form 121" if layout.act_2025 else "Form 15G or 15H"))
    split = [str(d.get("deductee_name")) for d in deductees if len(d.get("deposited_by") or []) > 1]
    if split:
        notes.append(f"Paid by more than one challan, so shown as one row under each, with amounts that add up to the payment: {_several(split)}.")
    if unused:
        notes.append(f"Recorded for this quarter but not in the file, because no payee here was paid by it: {_several([_challan_name(c) for c in unused])}.")
    without = [d for d in deductees if not is_pan(str(d.get("deductee_pan") or ""))]
    if without:
        said = [f"{d.get('deductee_name')}" + ("" if layout.act_2025 else " (company)" if _is_company(d) else " (not a company)") for d in without]
        notes.append(f"No PAN, so shown as {NO_PAN} with code C where tax was deducted: {_several(said)}.")
    long = [str(d.get("deductee_name")) for d in deductees if len(_ascii(d.get("deductee_name"))) > 75]
    if long:
        notes.append(f"Longer than the 75 letters the statement takes, so cut there: {_several(long)}.")
    return notes
