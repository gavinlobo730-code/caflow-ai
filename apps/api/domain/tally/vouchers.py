"""What a voucher of a Tally day book is, and what it moved (POST-C-154).

TALLY'S OWN TYPE DECIDES WHETHER IT IS IN THE BOOKS. A sales order, a delivery note, a memorandum and a stock journal carry ledgers and amounts too and
move no account, so posting whatever has two sides that agree would book goods nobody has sold. Each voucher type is one of Tally's own or is under one
("Tax Invoice" under Sales), and the masters file says which. One neither file explains is NAMED and left out, never taken for a sale by its look.

ONE THAT TALLY ITSELF KEEPS OUT stays out: optional, cancelled, deleted. Each is counted, so the day book's own count can be tied to what came in.

THREE LAYOUTS. In accounting view the ledgers are `ALLLEDGERENTRIES.LIST`. In invoice view they are `LEDGERENTRIES.LIST` and the sales or purchase
ledger is only inside the item lines. A payroll voucher is laid out by employee and pay head, and what the pay heads leave over is on the voucher's own
party ledger, which is the salary payable.

Pure: no database.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable, Optional

from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.tally import documents

#: Tally's own types that move accounts -> the kind of entry this product's ledger knows. A note is a journal here, as the product's own notes are.
ACCOUNTED = {"contra": "Contra", "credit note": "Credit Note", "debit note": "Debit Note", "journal": "Journal", "payment": "Payment", "payroll": "Payroll",
             "purchase": "Purchase", "receipt": "Receipt", "sales": "Sales"}
ENTRY_TYPE = {"Contra": "Contra", "Credit Note": "Journal", "Debit Note": "Journal", "Journal": "Journal", "Payment": "Payment", "Payroll": "Journal",
              "Purchase": "Purchase", "Receipt": "Receipt", "Sales": "Sales"}
#: The rest of Tally's own types: orders, movements of stock, and the two kinds of entry Tally keeps off the books.
NOT_ACCOUNTED = {n.lower(): n for n in (
    "Attendance", "Delivery Note", "Job Work In Order", "Job Work Out Order", "Material In", "Material Out", "Memorandum", "Physical Stock",
    "Purchase Order", "Receipt Note", "Rejections In", "Rejections Out", "Reversing Journal", "Sales Order", "Stock Journal")}

#: Where the items of a voucher are, each with the sales or purchase ledger it goes to.
STOCK_LINES = ("ALLINVENTORYENTRIES.LIST", "INVENTORYENTRIES.LIST")
#: Why one of a type that does move accounts is not brought in, in the words the run ends with.
OPTIONAL, CANCELLED, OF_NOTHING, OTHER_YEAR, NOT_YET = "optional", "cancelled", "of no amount", "of another year", "dated after today"


def base_type(kind: str, types: dict[str, str]) -> Optional[str]:
    """Tally's own type this one is or is under, or None where neither the name nor the file says. `types` is the file's: a type -> the one above it."""
    seen: set[str] = set()
    name = kind.lower()
    while name and name not in seen:
        seen.add(name)
        above = types.get(name, "").lower()
        if not above or above == name:
            break
        name = above
    return ACCOUNTED.get(name) or NOT_ACCOUNTED.get(name)


@dataclass
class Vouchers:
    """The vouchers of a file: the ones that move accounts, and every other counted or named."""
    taken: list[dict] = field(default_factory=list)
    #: Why -> how many: one of the words above, or the type of Tally's own that moves no account.
    left_out: dict[str, int] = field(default_factory=dict)
    #: A type of the firm's own that nothing read so far explains -> how many vouchers are of it.
    unknown_types: dict[str, int] = field(default_factory=dict)
    #: Holds money and could not be read, each named.
    unread: list[str] = field(default_factory=list)
    #: Its two sides do not agree in the file, each named with the difference. No entry can be made of it.
    unbalanced: list[str] = field(default_factory=list)
    #: The sales and purchases of the year made ready as invoices and bills, taken out of `taken` (`documents.make_ready`).
    invoices: list[dict] = field(default_factory=list)
    bills: list[dict] = field(default_factory=list)
    #: Why others cannot be -> which they are, each named. One is not brought in as an entry instead.
    not_documents: dict[str, list[str]] = field(default_factory=dict)

    def count(self, why: str) -> None:
        self.left_out[why] = self.left_out.get(why, 0) + 1


def _text(node: ET.Element, tag: str) -> str:
    return (node.findtext(tag) or "").strip()


def _said_yes(node: ET.Element, tag: str) -> bool:
    return _text(node, tag).lower() == "yes"


def _line(name: str, credit_paise: int, entry: Optional[ET.Element], paise: Callable[[str], int], billed_on: Optional[str] = None) -> dict:
    line = {"ledger_name": name, "amount_paise": abs(credit_paise), "is_debit": credit_paise < 0}
    bills = [{"reference": _text(b, "NAME"), "kind": _text(b, "BILLTYPE"), "amount_paise": paise(b.findtext("AMOUNT") or ""),
              "credit_period": _text(b, "BILLCREDITPERIOD")} for b in (entry.findall("BILLALLOCATIONS.LIST") if entry is not None else []) if _text(b, "BILLTYPE")]
    if bills:
        line["bills"] = [{**b, "billed_on": billed_on} for b in bills]
    moved = next((b for b in (entry.findall("BANKALLOCATIONS.LIST") if entry is not None else []) if _text(b, "TRANSACTIONTYPE")), None)
    if moved is not None:
        line["instrument"] = {"how": _text(moved, "TRANSACTIONTYPE"), "number": _text(moved, "INSTRUMENTNUMBER")}
    return line


def _payroll_lines(voucher: ET.Element, paise: Callable[[str], int]) -> list[dict]:
    heads: dict[str, int] = {}
    for head in voucher.iterfind("CATEGORYENTRY.LIST/EMPLOYEEENTRIES.LIST/PAYHEADALLOCATIONS.LIST"):
        name = _text(head, "PAYHEADNAME")
        if name:
            heads[name] = heads.get(name, 0) + paise(head.findtext("AMOUNT") or "")
    over, payable = -sum(heads.values()), _text(voucher, "PARTYLEDGERNAME")
    if over and payable:
        heads[payable] = heads.get(payable, 0) + over
    return [_line(name, amount, None, paise) for name, amount in heads.items() if amount]


def lines_of(voucher: ET.Element, paise: Callable[[str], int], billed_on: Optional[str] = None) -> list[dict]:
    """The ledger lines of a voucher in any of the three layouts. A line of nil moves nothing and is left out. `billed_on` is the day of a bill it raises."""
    entries = voucher.findall("ALLLEDGERENTRIES.LIST")
    if not entries:
        entries = voucher.findall("LEDGERENTRIES.LIST")
        for items in STOCK_LINES:
            entries += voucher.findall(f"{items}/ACCOUNTINGALLOCATIONS.LIST")
    lines = [_line(_text(e, "LEDGERNAME"), paise(e.findtext("AMOUNT") or ""), e, paise, billed_on) for e in entries if _text(e, "LEDGERNAME")]
    return [ln for ln in lines if ln["amount_paise"]] or _payroll_lines(voucher, paise)


def known_as(kind: str, number: str, on: Optional[str]) -> str:
    return " ".join(p for p in (kind or "Voucher", number, f"of {day_text(on)}" if on else "") if p)


def take(node: ET.Element, on: Optional[str], paise: Callable[[str], int], day: Callable[[str], Optional[str]], out: Vouchers) -> None:
    """One voucher, held with its type as the file names it: which of Tally's own it is under is judged once the whole file is read (`settle`)."""
    kind, number = _text(node, "VOUCHERTYPENAME") or (node.get("VCHTYPE") or "").strip(), _text(node, "VOUCHERNUMBER")
    if any(_said_yes(node, tag) for tag in ("ISCANCELLED", "ISDELETED", "ISVOID")):
        out.count(CANCELLED)
        return
    if _said_yes(node, "ISOPTIONAL"):
        out.count(OPTIONAL)
        return
    # Tally ages a bill from the voucher's effective date, which is its own date unless somebody gave it another.
    lines = lines_of(node, paise, day(_text(node, "EFFECTIVEDATE")) or on)
    out.taken.append({
        # Tally's own id for the voucher, the same in every export of it. An export with none is known by what it says.
        "tally_id": _text(node, "GUID") or (node.get("REMOTEID") or "").strip() or known_as(kind, number, on), "name": known_as(kind, number, on),
        "voucher_number": number, "voucher_type": kind, "date": on, "narration": _text(node, "NARRATION"), "reference": _text(node, "REFERENCE"),
        "lines": lines, "moves_stock": any(node.find(tag) is not None for tag in STOCK_LINES), "_holds_money": any((a.text or "").strip() for a in node.iter("AMOUNT")),
        # What an invoice or a bill needs of it, kept only where it turns out to be a sale or a purchase (POST-B-175).
        "document": documents.held_by(node, paise, day),
    })


def settle(out: Vouchers, types: dict[str, str], *, today: str, year: Optional[tuple[str, str]] = None) -> None:
    """Sort what was taken: what stays in `taken` moves accounts, is of the job's year and has two sides that agree. `year` is its first and last day."""
    held, out.taken = out.taken, []
    for voucher in held:
        money = voucher.pop("_holds_money")
        base, on, name = base_type(voucher["voucher_type"], types), voucher["date"], voucher["name"]
        apart = sum(ln["amount_paise"] if ln["is_debit"] else -ln["amount_paise"] for ln in voucher["lines"])
        if base is None:
            kind = voucher["voucher_type"] or "no type"
            out.unknown_types[kind] = out.unknown_types.get(kind, 0) + 1
        elif base in NOT_ACCOUNTED.values():
            out.count(base)
        elif not voucher["lines"] and not money:
            out.count(OF_NOTHING)
        elif not voucher["lines"] or on is None:
            out.unread.append(name)
        elif year and not year[0] <= on <= year[1]:
            out.count(OTHER_YEAR)
        elif on > today:
            out.count(NOT_YET)
        elif apart:
            out.unbalanced.append(f"{name} ({rupee_text(abs(apart))} more in {'debits' if apart > 0 else 'credits'})")
        else:
            if base not in (documents.SALES, documents.PURCHASE):
                voucher.pop("document")
            out.taken.append({**voucher, "base_type": base})
