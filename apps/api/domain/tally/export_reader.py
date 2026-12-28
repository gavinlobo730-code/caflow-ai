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
  * an amount is integer paise read off its digits. A positive amount is a CREDIT and a negative one a debit, as Tally writes both;
  * a party's opening balance is one figure and its open bills are listed under it, and the two need not agree: an amount held "on account" is in the
    balance and in no bill, so the rest is named and never spread over the bills (POST-C-153);
  * a stock item holds its opening quantity in its own unit, its value (a debit, so negative) and how much of it is at each place. The rate and
    the HSN code are dated lists, and an item that has none has none here (POST-C-157);
  * every other ledger is an account, by the Tally group it is under (`domain/tally/ledger_groups`), with its own opening balance (POST-C-155).

The file is read as it streams and each piece is dropped once taken, because a practice's own masters run to tens of megabytes.

Pure: no database, and it judges no identifier (`domain/tally/party_identifiers` does).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterator, Optional

from core.ist_clock import ist_today
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.tally import ledger_groups
from domain.tally.ledger_groups import Group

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


def _name(node: ET.Element) -> str:
    return node.get("NAME") or _text(node, "NAME") or _text(node, "LANGUAGENAME.LIST/NAME.LIST/NAME")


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


def _is_unregistered(ledger: ET.Element, on: date) -> bool:
    """Whether somebody recorded in Tally that the party has no GST registration. "Regular" is not read the other way: Tally writes it for a party
    with no GSTIN too, so it is no evidence of one, and a GSTIN says it by itself."""
    row = _in_force(ledger, "LEDGSTREGDETAILS.LIST", on)
    said = _text(row if row is not None else ledger, "GSTREGISTRATIONTYPE").lower()
    return said.startswith(("unregistered", "consumer")) and not _gstin(ledger, on)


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


def party_kind(group: str, groups: dict[str, Group]) -> Optional[str]:
    """'customers', 'vendors' or None: the ledger's group, or any group above it, is Tally's Sundry Debtors or Sundry Creditors."""
    for name in ledger_groups.path(group, groups):
        names = f"{name} | {groups[name].reserved if name in groups else ''}".lower()
        for kind, words in _PARTY_GROUPS:
            if any(w in names for w in words):
                return kind
    return None


# ── what a party owed or was owed when the books began ──

_DAYS = re.compile(r"(\d{1,4}) Days?", re.IGNORECASE)


def due_day(billed: str, credit_period: str) -> tuple[Optional[str], bool]:
    """(the day the bill fell due, whether the credit period could be read). Tally writes a period as "10 Days" or as the day itself, "31-Mar-25".
    None and True is a bill with no credit period; None and False is one written another way, which is named and never guessed."""
    said = credit_period.strip()
    if not said:
        return None, True
    days = _DAYS.fullmatch(said)
    if days:
        return (date.fromisoformat(billed) + timedelta(days=int(days.group(1)))).isoformat(), True
    try:
        return datetime.strptime(said, "%d-%b-%y").date().isoformat(), True
    except ValueError:                      # not swallowed: the False says so, and the reader names the bill and the words it could not read
        return None, False


def _credit_days(ledger: ET.Element) -> Optional[int]:
    """The credit period Tally keeps on the party ("45 Days"), or None where it holds none or writes it another way."""
    said = _DAYS.fullmatch(_text(ledger, "BILLCREDITPERIOD"))
    return int(said.group(1)) if said else None


def _open_bills(ledger: ET.Element) -> list[dict]:
    """Each bill Tally lists under a ledger with something open on it. The list also holds bills that are settled, with no amount."""
    rows = [(b, paise(b.findtext("OPENINGBALANCE") or "")) for b in ledger.findall("BILLALLOCATIONS.LIST")]
    return [{"reference": _text(b, "NAME"), "billed_on": day(b.findtext("BILLDATE") or ""), "credit_period": _text(b, "BILLCREDITPERIOD"),
             "is_advance": _text(b, "ISADVANCE").lower() == "yes", "amount_paise": amount} for b, amount in rows if amount]


# ── a stock item ──────────────────────────────────────────────────────────────────────────────────────────

_QUANTITY = re.compile(r"(-?[\d,]*\.?\d+)\s*(.*)")


def _quantity(text: str, unit: str) -> Optional[Decimal]:
    """" 200 nos" as 200, where the unit is the item's own. None is a quantity written another way ("2 Box 5 Pcs"), which is named and not guessed."""
    m = _QUANTITY.fullmatch(" ".join((text or "").split()))
    if m is None or m.group(2).strip().lower() != unit.lower():
        return None
    return Decimal(m.group(1).replace(",", ""))


def _latest(node: ET.Element, tag: str) -> Optional[ET.Element]:
    """The row of a dated list that began last. A catalogue item's rate is the one to start from next, not the one of the opening day."""
    rows = [(day(_text(r, "APPLICABLEFROM")) or "", r) for r in node.findall(tag) if len(r)]
    return max(rows, key=lambda x: x[0])[1] if rows else None


def _gst_rate_bps(details: Optional[ET.Element]) -> Optional[int]:
    """The integrated rate Tally holds for the item, or its central and State halves together. None where it holds none: never a rate assumed."""
    if details is None:
        return None
    if _text(details, "TAXABILITY").lower() in ("exempt", "nil rated"):
        return 0
    heads = {_text(r, "GSTRATEDUTYHEAD").lower(): _text(r, "GSTRATE") for r in details.findall("STATEWISEDETAILS.LIST/RATEDETAILS.LIST")}
    said = [heads.get("igst") or heads.get("integrated tax") or ""]
    if not said[0]:
        said = [heads.get("cgst") or heads.get("central tax") or "", heads.get("sgst/utgst") or heads.get("state tax") or heads.get("sgst") or ""]
    if not all(re.fullmatch(r"\d+(?:\.\d+)?", x) for x in said):
        return None
    bps = sum((Decimal(x) for x in said), Decimal(0)) * 100
    return int(bps) if bps == int(bps) else None


def _unit(symbol: str, units: dict[str, str]) -> Optional[str]:
    """The GST unit code of a Tally unit: the reporting code chosen on it ("NOS-NUMBERS"), else its own symbol, which may or may not be one."""
    return (units.get(symbol.lower()) or symbol).upper() or None


def _stock_item(node: ET.Element) -> dict:
    gst, hsn = _latest(node, "GSTDETAILS.LIST"), _latest(node, "HSNDETAILS.LIST")
    symbol, said = _text(node, "BASEUNITS"), _text(node, "OPENINGBALANCE")
    quantity, value = _quantity(said, symbol) if said else Decimal(0), -paise(node.findtext("OPENINGVALUE") or "")
    places = [{"godown": _text(b, "GODOWNNAME"), "batch": _text(b, "BATCHNAME"), "quantity": _text(b, "OPENINGBALANCE")}
              for b in node.findall("BATCHALLOCATIONS.LIST") if _text(b, "OPENINGBALANCE")]
    problem = None
    if quantity is None:
        problem = f"its opening quantity is written as {said}, which could not be read in {symbol or 'a unit of its own'}"
    elif quantity < 0:
        problem = f"Tally shows {said}: more had been sold than bought"
    elif quantity and value <= 0:
        problem = f"Tally puts no cost on its {said}"
    elif not quantity and value:
        problem = f"Tally holds {rupee_text(value)} against it with no quantity"
    return {
        "tally_id": _name(node), "name": _name(node),
        "kind": "service" if _text(node, "GSTTYPEOFSUPPLY").lower().startswith("service") else "good",
        "unit": symbol,
        "hsn": (_text(hsn, "HSNCODE") if hsn is not None else "") or (_text(gst, "HSNCODE") if gst is not None else ""),
        "gst_rate_bps": _gst_rate_bps(gst),
        "opening_qty": str(quantity) if quantity and not problem else None,
        "opening_value_paise": value if quantity and not problem else None,
        "opening_problem": problem,
        "places": places,
    }


#: A customer owes a debit and a supplier is owed a credit; Tally writes a credit as a positive figure.
_OWED_SIGN = {"customers": -1, "vendors": 1}


def _take_party_opening(party: dict, kind: str, bills: list[dict], out: "TallyExport") -> None:
    """The party's opening balance, and each of its open bills that can be carried in as a document still owed. The rest are named."""
    name, sign = party["name"], _OWED_SIGN[kind]
    who = {"party": name, "party_gstin": party["gstin"], "party_type": kind[:-1]}
    if party["opening_balance_paise"]:
        out.party_balances.append({"tally_id": name, "name": name, **who, "opening_balance_paise": sign * party["opening_balance_paise"]})
    for bill in bills:
        owed, label = sign * bill["amount_paise"], f"{name}, {bill['reference'] or 'no number'}"
        if owed < 0 or bill["is_advance"]:
            out.advances.append(f"{label} ({rupee_text(abs(owed))})")
        elif not bill["reference"] or not bill["billed_on"]:
            out.undated_bills.append(f"{label} ({rupee_text(owed)})")
        else:
            due, readable = due_day(bill["billed_on"], bill["credit_period"])
            if not readable:
                out.unread_credit_periods.append(f"{label} ({bill['credit_period']})")
            out.unpaid_bills.append({"tally_id": label, "name": label, **who, "document_no": bill["reference"], "document_date": bill["billed_on"],
                                     "due_date": due, "outstanding_paise": owed, "notes": None})


def _tell_repeated_numbers_apart(bills: list[dict]) -> None:
    """A sales invoice number is one per client in the books and Tally's reference is one per party ("1", "Opening"), so where bills of more than
    one customer carry the same reference each is given its customer's name beside it, and Tally's own reference is kept in the notes."""
    owners: dict[str, set[str]] = {}
    for b in bills:
        if b["party_type"] == "customer":
            owners.setdefault(b["document_no"], set()).add(b["party"])
    for b in bills:
        if b["party_type"] == "customer" and len(owners[b["document_no"]]) > 1:
            b["notes"] = f"The reference in Tally is {b['document_no']}, which bills of more than one customer carry."
            b["document_no"] = f"{b['document_no']} ({b['party']})"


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
    #: What each customer or supplier owed or was owed when the books began: a customer's debit and a supplier's credit are positive.
    party_balances: list[dict] = field(default_factory=list)
    #: The bills still unpaid then, each with its own number and date.
    unpaid_bills: list[dict] = field(default_factory=list)
    #: Not carried in one by one, each named: a bill on the other side (an advance, a credit), and one with no number or date.
    advances: list[str] = field(default_factory=list)
    undated_bills: list[str] = field(default_factory=list)
    #: Carried in with no due date, because the credit period is written in a way that is not read.
    unread_credit_periods: list[str] = field(default_factory=list)
    #: The stock items, each with its unit, HSN code, GST rate and what was on hand when the books began.
    stock_items: list[dict] = field(default_factory=list)
    #: A stock-in-hand ledger's own balance, where the file's stock items carry the value of the stock too: only the items' is taken.
    stock_ledgers: list[str] = field(default_factory=list)
    #: Ledgers under a group the firm made at the top, whose kind of asset, liability, income or expense Tally does not hold.
    own_groups: list[str] = field(default_factory=list)
    #: Income and expense ledgers that hold an opening balance.
    opened_income: list[str] = field(default_factory=list)
    #: Every opening balance this brings in added up, a credit positive: nil where Tally's books balance on the day they open and all of it can come in.
    difference_paise: int = 0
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
    name = _name(node)
    return {
        "tally_id": name, "name": name, "group": _text(node, "PARENT"), "reserved": _text(node, "RESERVEDNAME") or node.get("RESERVEDNAME") or "",
        "opening_balance_paise": paise(node.findtext("OPENINGBALANCE") or ""),
        **_address(node, on),
        "email": _text(node, "EMAIL"), "phone": _text(node, "LEDGERMOBILE") or _text(node, "LEDGERPHONE"),
        "pan": _text(node, "INCOMETAXNUMBER"), "gstin": _gstin(node, on), "unregistered": _is_unregistered(node, on), "credit_days": _credit_days(node),
        "bills": _open_bills(node),
    }


def _group(node: ET.Element) -> tuple[str, Group]:
    return _name(node), Group(_text(node, "PARENT"), node.get("RESERVEDNAME") or "", _text(node, "ISREVENUE").lower() == "yes",
                              _text(node, "ISDEEMEDPOSITIVE").lower() == "yes")


def _take_ledger(ledger: dict, groups: dict[str, Group], stock_is_in_items: bool, out: TallyExport) -> None:
    """A ledger that is no customer and no supplier: the account it becomes, and its own opening balance."""
    name, balance = ledger["name"], ledger["opening_balance_paise"]
    place = ledger_groups.place(name, ledger["reserved"], ledger["group"], groups)
    walked = ledger_groups.path(ledger["group"], groups)
    account = {"tally_id": name, "name": name, "group": ledger["group"], "opening_balance_paise": balance,
               "account_type": place.account_type if place else None, "account_subtype": place.subtype if place else None,
               "tally_group": place.group if place else None, "parent_group": walked[-1] if walked else None,
               "sub_group": walked[0] if len(walked) > 1 else None}
    out.ledgers.append(account)
    if place and place.subtype is None:
        out.own_groups.append(f"{name} (under {place.group})")
    if not balance:
        return
    if place and place.group.lower() == ledger_groups.STOCK_IN_HAND and stock_is_in_items:
        out.stock_ledgers.append(f"{name} ({rupee_text(abs(balance))})")
        return
    if place and place.account_type in (ledger_groups.REVENUE, ledger_groups.EXPENSE):
        out.opened_income.append(name)
    out.opening_balances.append({k: account[k] for k in ("tally_id", "name", "group", "tally_group", "account_type")} | {"amount_paise": balance})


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
    out, held, items, units, found = TallyExport(), [], [], {}, False
    groups: dict[str, Group] = {}
    for node in _pieces(without_forbidden_characters(xml_text)):
        found = True
        if node.tag == "GROUP":
            name, group = _group(node)
            groups[name] = group
        elif node.tag == "LEDGER":
            held.append(_party_or_ledger(node, on))
        elif node.tag == "VOUCHER":
            _take_voucher(node, out)
        elif node.tag == "UNIT":
            units[_name(node).lower()] = _text(node, "REPORTINGUQCDETAILS.LIST/REPORTINGUQCNAME").split("-")[0].strip()
        elif node.tag == "STOCKITEM":
            items.append(_stock_item(node))
    if not found:
        raise UnreadableExport(f"This file holds no Tally ledgers, groups or vouchers, so there is nothing to bring in. {HOW_TO_EXPORT}")
    # Judged once every group is read, because Tally may write a ledger before the group it is under.
    stock_value = sum(item["opening_value_paise"] or 0 for item in items)
    for ledger in held:
        kind, bills = party_kind(ledger["group"], groups), ledger.pop("bills")
        if kind:
            getattr(out, kind).append(ledger)
            _take_party_opening(ledger, kind, bills, out)
        else:
            _take_ledger(ledger, groups, bool(stock_value), out)
    out.difference_paise = (sum(p["opening_balance_paise"] for p in out.customers + out.vendors) + sum(o["amount_paise"] for o in out.opening_balances)
                            - stock_value)
    _tell_repeated_numbers_apart(out.unpaid_bills)
    # The unit's GST code is on the unit, which Tally may write after the item too.
    out.stock_items = [{**item, "unit": _unit(item["unit"], units)} for item in items]
    return out
