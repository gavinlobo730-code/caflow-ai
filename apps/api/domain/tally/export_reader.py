"""Read a TallyPrime XML export into the parties, ledgers and vouchers it holds, or refuse it in words (POST-A-930).

WHY THIS EXISTS. Until 27-12-2026 the text went to the XML parser as it came, an error was logged and EMPTY LISTS were returned, so the CA was
told nought rows, no error and "can proceed": a false clean result. And every real TallyPrime file is such an error, because Tally writes two
things XML 1.0 forbids: `&#4;` before each of its own words ("Not Applicable", "Any"), and a raw control character inside a voucher class's name.
Read off the first real export seen (Tally's own sample company, brought by the owner on 27-12-2026):

  * only the characters XML forbids are taken out; every other character is the file's own;
  * a file that still cannot be read, and one that holds nothing of Tally's, is REFUSED (`UnreadableExport`), never answered with nothing;
  * a party is a ledger under Tally's Sundry Debtors or Sundry Creditors AT ANY DEPTH ("North Debtors" under Sundry Debtors), so the group tree is
    walked by Tally's own reserved name for the group, which survives a rename;
  * the GSTIN, the address and the State have a date they apply from: the row in force on the day is taken, and a party registered no longer has none;
  * an amount is integer paise read off its digits. A positive amount is a CREDIT and a negative one a debit, as Tally writes both.

The file is read as it streams and each piece is dropped once taken, because a practice's own masters run to tens of megabytes.

Pure: no database, and it judges no identifier (`domain/tally/party_identifiers` does).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterator, Optional

from core.ist_clock import ist_today
from domain.day_text import day_text

HOW_TO_EXPORT = (
    "In TallyPrime: press Alt+G, choose Chart of Accounts, then Ledgers; press Alt+E and choose Current; press C and set File Format to XML and "
    "Type of Masters to All Masters; then export.")


class UnreadableExport(ValueError):
    """The file is not one this can read. The text is a sentence for the person who chose it."""


# ── the characters XML 1.0 allows (its `Char` production), and nothing else taken out ──────────────────────────

_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_REFERENCE = re.compile(r"&#(x[0-9A-Fa-f]{1,6}|[0-9]{1,7});")


def _allowed(code: int) -> bool:
    return code in (0x9, 0xA, 0xD) or 0x20 <= code <= 0xD7FF or 0xE000 <= code <= 0xFFFD or 0x10000 <= code <= 0x10FFFF


def without_forbidden_characters(text: str) -> str:
    """The export with the characters no XML file may hold taken out, written as themselves or as a numeric reference."""
    def keep(m: re.Match) -> str:
        ref = m.group(1)
        return m.group(0) if _allowed(int(ref[1:], 16) if ref[0] == "x" else int(ref)) else ""
    return _REFERENCE.sub(keep, _FORBIDDEN.sub("", text.lstrip("\ufeff")))


# ── one value ─────────────────────────────────────────────────────────────────────────────────────────────

#: Tally's own words for "nothing chosen here". They are not data somebody typed.
_NOTHING_CHOSEN = frozenset({"not applicable", "any", "unknown", "end of list"})


def _text(node: ET.Element, path: str) -> str:
    value = " ".join((node.findtext(path) or "").split())
    return "" if value.lower() in _NOTHING_CHOSEN else value


def paise(text: str) -> int:
    """An amount as Tally writes it to paise: "70000.00", "-1,250.50", and "$100.00 @ ₹80/$ = ₹8000.00", whose rupees follow the equals sign.
    Positive is a credit. Nothing written is nil; text with no figure in it is an error and never nil."""
    said = (text or "").split("=")[-1].strip()
    if not said:
        return 0
    m = re.fullmatch(r"(-?)(?:[^\d.\-()]|\.(?=\D))*(-?)([\d,]*\.?\d*)\s*([^\d()]*)", said)
    digits = m.group(3).replace(",", "") if m else ""
    if m is None or not digits or digits == ".":
        raise UnreadableExport(f"The amount {text.strip()!r} in this file could not be read, so nothing was taken from it.")
    amount = int((Decimal(digits) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return -amount if m.group(1) or m.group(2) or m.group(4).strip().lower().startswith("dr") else amount


def day(text: str) -> Optional[str]:
    """20250401 as 2025-04-01, or None where it is not a day."""
    said = (text or "").strip()
    if not re.fullmatch(r"\d{8}", said):
        return None
    try:
        return date(int(said[:4]), int(said[4:6]), int(said[6:])).isoformat()
    except ValueError:
        return None      # eight digits that are no calendar day (20250231) are not a day, which is what this answers for anything else that is not one


# ── what a ledger says about a party ──────────────────────────────────────────────────────────────────────

def _in_force(ledger: ET.Element, tag: str, on: date) -> Optional[ET.Element]:
    """The row of a dated list (`LEDGSTREGDETAILS.LIST`, `LEDMAILINGDETAILS.LIST`) that applies on `on`: the latest that has begun, or the first
    where none has. An empty list, which Tally writes for every ledger that has none, is no row."""
    rows = [(day(_text(r, "APPLICABLEFROM")) or "", r) for r in ledger.findall(tag) if len(r)]
    if not rows:
        return None
    begun = [r for r in rows if r[0] <= on.isoformat()]
    return max(begun, key=lambda r: r[0])[1] if begun else min(rows, key=lambda r: r[0])[1]


def _gstin(ledger: ET.Element, on: date) -> str:
    row = _in_force(ledger, "LEDGSTREGDETAILS.LIST", on)
    if row is not None:
        return _text(row, "GSTIN")
    return _text(ledger, "PARTYGSTIN") or _text(ledger, "GSTREGISTRATIONNUMBER")          # as releases before TallyPrime 3 write it


_PINCODE = re.compile(r"[1-9]\d{5}")


def _address(ledger: ET.Element, on: date) -> dict:
    """The lines, the State and the pincode. A pincode that cannot be one stays at the end of the address, so nothing typed is lost."""
    row = _in_force(ledger, "LEDMAILINGDETAILS.LIST", on)
    at = row if row is not None else ledger
    lines = [" ".join((a.text or "").split()) for a in at.findall("ADDRESS.LIST/ADDRESS")] or [_text(at, "ADDRESS")]
    pincode = _text(at, "PINCODE")
    if pincode and not _PINCODE.fullmatch(pincode):
        lines, pincode = [*lines, pincode], ""
    return {
        "address": ", ".join(line.rstrip(",") for line in lines if line),
        "state": _text(at, "STATE") or _text(at, "LEDSTATENAME"),
        "pincode": pincode,
        "country": _text(at, "COUNTRY") or _text(ledger, "COUNTRYOFRESIDENCE"),
    }


# ── the group tree ────────────────────────────────────────────────────────────────────────────────────────

_PARTY_GROUPS = (("customers", ("sundry debtors", "trade receivable")), ("vendors", ("sundry creditors", "trade payable")))


def party_kind(group: str, groups: dict[str, tuple[str, str]]) -> Optional[str]:
    """'customers', 'vendors' or None: the ledger's group, or any group above it, is Tally's Sundry Debtors or Sundry Creditors. `groups` is
    name -> (its parent, Tally's reserved name for it)."""
    seen: set[str] = set()
    while group and group not in seen:
        seen.add(group)
        parent, reserved = groups.get(group, ("", ""))
        names = f"{group} | {reserved}".lower()
        for kind, words in _PARTY_GROUPS:
            if any(w in names for w in words):
                return kind
        group = parent
    return None


# ── a voucher ─────────────────────────────────────────────────────────────────────────────────────────────

def _entry_lines(voucher: ET.Element) -> list[dict]:
    """The ledger lines of a voucher in either view Tally writes. In invoice view the sales or purchase ledger is only inside the item lines
    (`ACCOUNTINGALLOCATIONS.LIST`), so a reader of the ledger entries alone finds one side of the entry."""
    entries = voucher.findall("ALLLEDGERENTRIES.LIST")
    if not entries:
        entries = voucher.findall("LEDGERENTRIES.LIST")
        for items in ("ALLINVENTORYENTRIES.LIST", "INVENTORYENTRIES.LIST"):
            entries += voucher.findall(f"{items}/ACCOUNTINGALLOCATIONS.LIST")
    lines = []
    for e in entries:
        name = _text(e, "LEDGERNAME")
        if not name:
            continue
        amount = paise(e.findtext("AMOUNT") or "")
        lines.append({"ledger_name": name, "amount_paise": abs(amount), "is_debit": amount < 0})
    return lines


# ── the file ──────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class TallyExport:
    customers: list[dict] = field(default_factory=list)
    vendors: list[dict] = field(default_factory=list)
    ledgers: list[dict] = field(default_factory=list)
    opening_balances: list[dict] = field(default_factory=list)
    journals: list[dict] = field(default_factory=list)
    masters: list[dict] = field(default_factory=list)
    #: Vouchers that hold money laid out in a way this does not read (a payroll voucher is laid out by employee), each named.
    unread_vouchers: list[str] = field(default_factory=list)


_CHUNK = 1 << 20
#: What makes a file Tally's: one of these is in it.
_KINDS = ("GROUP", "LEDGER", "VOUCHER", "STOCKITEM", "COSTCENTRE", "VOUCHERTYPE", "UNIT")


def _pieces(text: str) -> Iterator[ET.Element]:
    """Each group, ledger and voucher of the file in turn, emptied once the caller has taken it."""
    if "<!ENTITY" in text:
        raise UnreadableExport("This file defines XML entities, which no Tally export does, so it was not read.")
    parser: ET.XMLPullParser = ET.XMLPullParser(events=("end",))
    try:
        for at in range(0, len(text), _CHUNK):
            parser.feed(text[at:at + _CHUNK])
            for event in parser.read_events():
                node = event[-1]
                if isinstance(node, ET.Element) and node.tag in _KINDS:
                    yield node
                    node.clear()
        parser.close()
    except ET.ParseError as exc:
        line = getattr(exc, "position", (None, None))[0]
        raise UnreadableExport(
            "This file could not be read as a Tally XML export" + (f" (it stops making sense at line {line})" if line else "")
            + f", so nothing was taken from it. Export it again and choose the whole file. {HOW_TO_EXPORT}") from exc


def _party_or_ledger(node: ET.Element, on: date) -> dict:
    name = node.get("NAME") or _text(node, "NAME") or _text(node, "LANGUAGENAME.LIST/NAME.LIST/NAME")
    return {
        "tally_id": name, "name": name, "group": _text(node, "PARENT"),
        "opening_balance_paise": paise(node.findtext("OPENINGBALANCE") or ""),
        **_address(node, on),
        "email": _text(node, "EMAIL"), "phone": _text(node, "LEDGERMOBILE") or _text(node, "LEDGERPHONE"),
        "pan": _text(node, "INCOMETAXNUMBER"), "gstin": _gstin(node, on),
    }


def _take_voucher(node: ET.Element, out: TallyExport) -> None:
    number, kind, on = _text(node, "VOUCHERNUMBER"), _text(node, "VOUCHERTYPENAME"), day(node.findtext("DATE") or "")
    lines = _entry_lines(node)
    if lines:
        out.journals.append({"tally_id": number, "voucher_number": number, "voucher_type": kind, "date": on,
                             "narration": _text(node, "NARRATION"), "lines": lines})
    elif any((a.text or "").strip() for a in node.iter("AMOUNT")):
        # An attendance voucher holds no money and is no accounting entry; this one does.
        out.unread_vouchers.append(" ".join(p for p in (kind or "Voucher", number, f"of {day_text(on)}" if on else "") if p))


def read(xml_text: str, *, on: Optional[date] = None) -> TallyExport:
    """What the export holds. Raises `UnreadableExport` for a file that is not one, never an empty answer."""
    on = on or ist_today()
    if not (xml_text or "").strip():
        raise UnreadableExport(f"There is nothing in this file. {HOW_TO_EXPORT}")
    out, groups, held, found = TallyExport(), {}, [], False
    for node in _pieces(without_forbidden_characters(xml_text)):
        found = True
        if node.tag == "GROUP":
            groups[node.get("NAME") or _text(node, "NAME")] = (_text(node, "PARENT"), node.get("RESERVEDNAME") or "")
        elif node.tag == "LEDGER":
            held.append(_party_or_ledger(node, on))
        elif node.tag == "VOUCHER":
            _take_voucher(node, out)
    if not found:
        raise UnreadableExport(f"This file holds no Tally ledgers, groups or vouchers, so there is nothing to bring in. {HOW_TO_EXPORT}")
    # Judged once every group is read, because Tally may write a ledger before the group it is under.
    for ledger in held:
        kind = party_kind(ledger["group"], groups)
        if kind:
            getattr(out, kind).append(ledger)
            continue
        out.ledgers.append(ledger)
        if ledger["opening_balance_paise"]:
            out.opening_balances.append({"ledger_name": ledger["name"], "amount_paise": ledger["opening_balance_paise"], "group": ledger["group"]})
    return out
