"""What GSTN's own offline tool refuses in a GSTR-1 row, asked of the file before the CA uploads it (POST-A-803).

THE SOURCE
    Returns Offline Tool V3.2.4, `utility/returnStructure.js`: `validateExcelMandatoryFields`, `validateNoteSupplyType`,
    `validatePOSWithSupStCode` and `regExObj`. The lines are kept word for word in
    `docs/compliance/sources/gst-offline-utilities/gstr1-offline-tool/what-the-tool-writes-and-refuses.txt`, and each rule below names its case.
    The tool holds a filled worksheet to them; the portal is not known to hold an uploaded file to exactly the same ones, so a row reported here
    is one the department's own tool would not accept from a worksheet, and a file with nothing reported has NOT been accepted by the portal. The tool
    asks none of this of a FILE it opens: run on 26-12-2026 it took four faulty ones in silence (`tests/fixtures/gstn_tools/README.md`).

WHAT IT LEAVES OUT
    The GSTIN of a customer: `domain/gst/gstin.problem_with` asks more than the tool does, check digit included, and
    `domain/gst/validator` already reports it. The shape of the file (which keys a section has) is this product's own work and not the CA's, so it is
    a test and not a message: `tests/test_the_gstr1_file_is_one_the_offline_tool_would_write.py`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterator, Optional

from domain.gst.gstr1_items import item_detail

#: `regExObj().rates`, and the same list in case 'hsn(b2b)'.
RATES = frozenset({0.0, 0.1, 0.25, 1.0, 1.5, 3.0, 5.0, 6.0, 7.5, 12.0, 18.0, 28.0, 40.0})
_DOCUMENT_NUMBER = re.compile(r"[a-zA-Z0-9\-/]{1,16}")
#: case 'doc_issue': one to sixteen characters, at least one of them a letter or a digit other than nought.
_SERIAL_NUMBER = re.compile(r"(?=.{1,16}$)[a-zA-Z0-9/\-]*[a-zA-Z1-9][a-zA-Z0-9/\-]*")
_SHIPPING_BILL_NUMBER = re.compile(r"[0-9]{3,7}")
_PORT_CODE = re.compile(r"[a-zA-Z0-9]{1,6}")
_EXPORT_NOTE_TYPES = frozenset({"EXPWP", "EXPWOP"})

_IN_WORDS = {
    "b2b": "Supplies to registered customers", "b2ba": "Amended supplies to registered customers",
    "b2cl": "Large supplies to consumers", "b2cla": "Amended large supplies to consumers",
    "b2cs": "Supplies to consumers", "b2csa": "Amended supplies to consumers",
    "exp": "Exports", "expa": "Amended exports",
    "cdnr": "Notes to registered customers", "cdnra": "Amended notes to registered customers",
    "cdnur": "Notes to unregistered customers", "cdnura": "Amended notes to unregistered customers",
    "at": "Advances received", "txpd": "Advances adjusted", "hsn": "HSN summary", "doc_issue": "Documents issued",
}


@dataclass(frozen=True)
class Refusal:
    section: str
    reference_no: str
    field: str
    reason: str

    @property
    def message(self) -> str:
        return f"{_IN_WORDS.get(self.section, self.section)}: {self.reason} The GST department's offline tool refuses the row."


def _amount(value: Any, digits: int) -> bool:
    """`^\\d{0,n}(\\.\\d{0,2})?$` read as a number: not negative, no more digits than that before the point, no more than two after it."""
    n = float(value or 0)
    return n >= 0 and n < 10 ** digits and round(n, 2) == n


def _not_a_number(value: Any) -> bool:
    """`Number(x) != 0`: a document number made only of noughts is refused."""
    return bool(re.fullmatch(r"0+", str(value or "")))


def _documents(payload: dict) -> Iterator[tuple[str, dict, dict]]:
    """(section, group, entry) for every document the file names by number."""
    for section, key in (("b2b", "inv"), ("b2ba", "inv"), ("b2cl", "inv"), ("b2cla", "inv"), ("exp", "inv"), ("expa", "inv"),
                         ("cdnr", "nt"), ("cdnra", "nt")):
        for group in payload.get(section) or []:
            for entry in (group or {}).get(key) or []:
                yield section, group, entry
    for section in ("cdnur", "cdnura"):
        for entry in payload.get(section) or []:
            yield section, {}, entry


def _document_problems(section: str, entry: dict, supplier_state: str) -> Iterator[tuple[str, str]]:
    is_note = section.startswith("cdn")
    number = entry.get("nt_num" if is_note else "inum")
    if not _DOCUMENT_NUMBER.fullmatch(str(number or "")) or _not_a_number(number):
        yield "reference_no", ("the document number must be one to sixteen letters, digits, hyphens and slashes, and not all noughts "
                               "(CGST Rule 46(b)).")
    if not _amount(entry.get("val"), 13):
        yield "val", "the document's value is negative or too large."

    details = [item_detail(i) for i in entry.get("itms") or []]
    if any(float(d.get("rt") or 0) not in RATES for d in details):
        yield "gst_rate", "a line has a rate of tax that is not one of the GST rates."
    if any(not _amount(d.get("txval"), 11) or not _amount(d.get("csamt"), 11) for d in details):
        yield "taxable_value", "a taxable value or a cess is negative or too large."
    if is_note and any(not float(d.get("txval") or 0) > 0 for d in details):
        yield "taxable_value", "a credit or debit note must have a taxable value above nil."
    if entry.get("inv_typ") == "DE" and entry.get("rchrg") == "Y":
        yield "reverse_charge", "a deemed export cannot be under reverse charge."

    if section in ("cdnur", "cdnura") and entry.get("typ") not in _EXPORT_NOTE_TYPES and str(entry.get("pos") or "") == supplier_state:
        yield "place_of_supply", "a note against a large supply to a consumer must have another State as its place of supply."
    if section in ("exp", "expa"):
        bill, day = str(entry.get("sbnum") or ""), str(entry.get("sbdt") or "")
        if bool(bill) != bool(day):
            yield "shipping_bill", "a shipping bill needs both its number and its date."
        if bill and not _SHIPPING_BILL_NUMBER.fullmatch(bill):
            yield "shipping_bill", "a shipping bill number is three to seven digits."
        if entry.get("sbpcode") and not _PORT_CODE.fullmatch(str(entry["sbpcode"])):
            yield "shipping_bill", "a port code is up to six letters and digits."


def _hsn_rows(payload: dict) -> list[dict]:
    hsn = payload.get("hsn") or {}
    return [row for key in ("data", "hsn_b2b", "hsn_b2c") for row in hsn.get(key) or []]


def _summary_problems(payload: dict) -> Iterator[Refusal]:
    """The rows that name no document: consumers' supplies and advances."""
    for section in ("b2cs", "b2csa", "at", "txpd"):
        for row in payload.get(section) or []:
            for item in row.get("itms") or ([row] if section.startswith("b2cs") else []):
                if float(item.get("rt") or 0) not in RATES:
                    yield Refusal(section, "", "gst_rate", f"{item.get('rt'):g}% is not one of the GST rates.")
                # An advance ADJUSTED may not be negative; one RECEIVED may, and may not be nil (cases 'at' and 'atadj').
                if section == "txpd" and not _amount(item.get("ad_amt"), 11):
                    yield Refusal(section, "", "taxable_value", "an advance adjusted is negative or too large.")


def _hsn_problems(payload: dict) -> Iterator[Refusal]:
    for row in _hsn_rows(payload):
        code, quantity = str(row.get("hsn_sc") or ""), float(row.get("qty") or 0)
        if round(quantity, 2) != quantity:
            yield Refusal("hsn", code, "quantity", f"the quantity {quantity:g} has more than two decimals.")
        if float(row.get("rt") or 0) not in RATES:
            yield Refusal("hsn", code, "gst_rate", f"{row.get('rt'):g}% is not one of the GST rates.")


def _series_problems(payload: dict) -> Iterator[Refusal]:
    for nature in (payload.get("doc_issue") or {}).get("doc_det") or []:
        for span in nature.get("docs") or []:
            for end in ("from", "to"):
                if not _SERIAL_NUMBER.fullmatch(str(span.get(end) or "")):
                    yield Refusal("doc_issue", str(span.get(end) or ""), "reference_no", (
                        "a serial number must be one to sixteen letters, digits, hyphens and slashes with something in it other than noughts."))
            if int(span.get("cancel") or 0) > int(span.get("totnum") or 0):
                yield Refusal("doc_issue", str(span.get("from") or ""), "cancelled", "more documents are cancelled than were issued.")


def refusals(payload: Optional[dict]) -> list[Refusal]:
    """Every row of a GSTR-1 file the department's offline tool would refuse, and why. Empty is not an acceptance."""
    payload = payload or {}
    supplier_state = str(payload.get("gstin") or "")[:2]
    out = [Refusal(section, str(entry.get("nt_num") or entry.get("inum") or ""), field, reason)
           for section, _group, entry in _documents(payload)
           for field, reason in _document_problems(section, entry, supplier_state)]
    return [*out, *_summary_problems(payload), *_hsn_problems(payload), *_series_problems(payload)]
