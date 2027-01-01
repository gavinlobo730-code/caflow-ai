"""A Tally sale or purchase of the current year as the sales invoice or the purchase bill this product records (POST-B-175).

THE OWNER'S DECISION (29-11-2026): this year's sales and purchases feed GSTR-1 and GSTR-3B like any other invoice and bill, unlike a past year's, which
come in as they stood and declare nothing (`vouchers`). So what is read here has to be right to the paisa and complete, or the voucher is named and left
for the CA: its number, its party, the place of supply, every line with its HSN code and rate, and the tax and the total the paper has.

WHAT IS TAKEN FROM WHERE. The lines are the voucher's own. Which ledger is CGST and which is a TDS ledger is what the masters file says of the ledger,
never its name. A line's rate is what Tally kept on it; where it kept none (freight, a sales ledger typed with no item) the rate is worked back from the
tax the voucher charged, and used only where that comes to a real rate and to no other.

WHAT IS LEFT OUT, EACH IN WORDS. A sale abroad or to an SEZ, a deemed export, reverse charge, a sale through an e-commerce operator, credit Tally marks as
not allowed (the product needs the clause and Tally does not hold it), an import. Each needs something Tally does not have.

Pure: no database. The ids are the caller's to find (`services/tally_documents_service`).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Callable, Optional

from domain.day_text import day_text
from domain.gst import inward_untaxed, invoice_series
from domain.money_sentence import rupee_text
from domain.spreadsheet_cells import fold_name
from domain.tally import party_identifiers

SALES, PURCHASE = "Sales", "Purchase"
#: Tally's word for what a tax ledger is for (`GSTDUTYHEAD`) -> our column. A TDS or TCS ledger is held under its tax type.
GST_HEADS = {"cgst": "cgst_paise", "central tax": "cgst_paise", "sgst/utgst": "sgst_paise", "sgst": "sgst_paise", "state tax": "sgst_paise",
             "igst": "igst_paise", "integrated tax": "igst_paise", "cess": "cess_paise"}
TDS, TCS = "tds", "tcs"

#: What Tally calls a line's kind of supply -> the document's, and a bill line's.
_UNTAXED = {"exempt": ("exempt", inward_untaxed.EXEMPT), "nil rated": ("nil_rated", inward_untaxed.NIL_RATED),
            "non-gst": ("non_gst", inward_untaxed.NON_GST), "non gst": ("non_gst", inward_untaxed.NON_GST)}
_ORDINARY = frozenset({"", "regular", "unregistered", "consumer", "unregistered/consumer", "composition", "unknown"})
_CHOSEN = frozenset({"not applicable", "any", "unknown", "end of list"})
_MONEY_FOR = {"Receipt": SALES, "Payment": PURCHASE}
#: A note is on the same returns as the document it is for, so where those come in as documents it is not left an entry.
_NOTE_ON = {"Credit Note": SALES, "Debit Note": PURCHASE}
#: Less than this is a rounding, on the paper and here.
_A_RUPEE = 100


# ── what the voucher holds ───────────────────────────────────────────────────

def _text(node: ET.Element, tag: str) -> str:
    value = " ".join((node.findtext(tag) or "").split())
    return "" if value.lower() in _CHOSEN else value


def _yes(node: ET.Element, tag: str) -> bool:
    return _text(node, tag).lower() == "yes"


def _rates(line: ET.Element) -> dict[str, str]:
    """Each duty head Tally kept on the line with its rate. A cess that is by quantity is marked, because its figure is no percentage."""
    held = {}
    for row in line.findall("RATEDETAILS.LIST"):
        head, rate = _text(row, "GSTRATEDUTYHEAD").lower(), _text(row, "GSTRATE")
        if head and rate:
            held[head] = rate if "value" in _text(row, "GSTRATEVALUATIONTYPE").lower() else "by quantity"
    return held


def _said_of(line: ET.Element) -> dict:
    return {"hsn": _text(line, "GSTHSNNAME"), "taxability": _text(line, "GSTOVRDNTAXABILITY"), "supply": _text(line, "GSTOVRDNTYPEOFSUPPLY"),
            "rates": _rates(line), "reverse_charge": _yes(line, "GSTOVRDNISREVCHARGEAPPL"), "no_credit": _yes(line, "GSTOVRDNINELIGIBLEITC")}


def held_by(voucher: ET.Element, paise: Callable[[str], int], day: Callable[[str], Optional[str]]) -> Optional[dict]:
    """What a sale or a purchase needs from its voucher, or None for one with no party. An amount keeps Tally's sign: a credit is positive."""
    party = _text(voucher, "PARTYLEDGERNAME")
    if not party:
        return None
    entries = voucher.findall("LEDGERENTRIES.LIST") or voucher.findall("ALLLEDGERENTRIES.LIST")
    items = voucher.findall("ALLINVENTORYENTRIES.LIST") or voucher.findall("INVENTORYENTRIES.LIST")
    return {
        "party": party, "party_gstin": _text(voucher, "PARTYGSTIN").upper(), "company_gstin": _text(voucher, "CMPGSTIN").upper(),
        "registration": _text(voucher, "GSTREGISTRATIONTYPE"), "place": _text(voucher, "PLACEOFSUPPLY"), "state": _text(voucher, "STATENAME"),
        "buyer": _text(voucher, "BASICBUYERNAME") or _text(voucher, "PARTYMAILINGNAME"),
        "country": _text(voucher, "COUNTRYOFRESIDENCE"), "supplier_day": day(voucher.findtext("REFERENCEDATE") or ""),
        "reverse_charge": _yes(voucher, "ISREVERSECHARGEAPPLICABLE"), "through_operator": _yes(voucher, "ISECOMMERCESUPPLY"),
        "items": [{"name": _text(i, "STOCKITEMNAME"), "ledger": _text(i, "ACCOUNTINGALLOCATIONS.LIST/LEDGERNAME"), "quantity": _text(i, "BILLEDQTY"),
                   "given": _text(i, "ACTUALQTY"), "rate": _text(i, "RATE"), "amount_paise": paise(i.findtext("AMOUNT") or ""), **_said_of(i)} for i in items],
        "ledgers": [{"name": _text(e, "LEDGERNAME"), "amount_paise": paise(e.findtext("AMOUNT") or ""), **_said_of(e)}
                    for e in entries if _text(e, "LEDGERNAME")],
    }


def tax_head(ledger: ET.Element) -> Optional[str]:
    """What tax a ledger of the masters file is for: a column of ours, "tds" or "tcs", or None for one that is no tax ledger."""
    kind = _text(ledger, "TAXTYPE").lower()
    if kind == "gst":
        return GST_HEADS.get(_text(ledger, "GSTDUTYHEAD").lower())
    return kind if kind in (TDS, TCS) else None


# ── what it becomes ───────────────────────────────────────────────────────────

class CannotBe(ValueError):
    """Why the voucher is not made an invoice or a bill: `why`, the same for every voucher of its kind, and what on this one it is `about`."""

    def __init__(self, why: str, about: str = ""):
        super().__init__(why)
        self.why, self.about = why, about


@dataclass
class Document:
    """An invoice or a bill with the names Tally used in place of our ids: `party`, and on a line the stock `item` and the sales or purchase `ledger`."""
    kind: str
    party: str
    fields: dict
    lines: list[dict]
    #: The tax by head and the total on the paper, and on a bill the TDS withheld there.
    printed: dict
    #: What Tally keeps of it on the party's line: the references it opened and the ones it was set against. A receipt or a payment names them.
    bills: list[dict] = field(default_factory=list)
    #: The ledgers of it read as a discount.
    discounts: list[str] = field(default_factory=list)


def _quantity(line: dict) -> tuple[Decimal, str]:
    m = re.fullmatch(r"([\d,]*\.?\d+)\s*(.*)", line["quantity"])
    if m is None or "=" in line["quantity"] or re.search(r"\d", m.group(2)):
        raise CannotBe("a quantity on it is missing or written in a way that is not read", f"{line['name']}, {line['quantity'] or 'no quantity'}")
    if line["given"] and line["given"] != line["quantity"]:
        raise CannotBe("more or fewer goods moved than were billed", f"{line['name']}, {line['given']} moved and {line['quantity']} billed")
    quantity = Decimal(m.group(1).replace(",", ""))
    if quantity <= 0 or quantity != quantity.quantize(Decimal("0.001")):
        raise CannotBe("a quantity on it has more than three decimals, which is the most held here", f"{line['name']}, {line['quantity']}")
    return quantity, m.group(2)


def _percent(rates: dict[str, str]) -> Optional[Decimal]:
    """The line's whole rate: the integrated one, or its central and State halves together. None where Tally kept none."""
    def of(*heads: str) -> Optional[Decimal]:
        said = next((rates[h] for h in heads if h in rates), None)
        return Decimal(said) if said and re.fullmatch(r"\d+(\.\d+)?", said) else None
    whole = of("igst", "integrated tax")
    if whole is not None:
        return whole
    centre, state = of("cgst", "central tax"), of("sgst/utgst", "sgst", "state tax")
    return None if centre is None or state is None else centre + state


def _worked_back(tax_paise: int, value_paise: int) -> Optional[Decimal]:
    """The one rate that charges this tax on this value, or None. Rates in use are half per cents and the two small ones, and a value too small to tell
    one from the next is not judged."""
    if value_paise < 10 * _A_RUPEE:
        return None
    bps = Decimal(tax_paise) * 10_000 / value_paise
    for step in (50, 25, 10):
        near = (bps / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step
        if near > 0 and abs(near * value_paise / 10_000 - tax_paise) <= 2:
            return near / 100
    return None


def _only_an_ordinary_supply(held: dict, kind: str) -> None:
    """Refuses a supply that needs more than Tally holds."""
    abroad = held["country"] and held["country"].lower() != "india"
    place = held["place"] or held["state"]
    if abroad or (place and party_identifiers.code_of(place) is None):
        where = held["country"] if abroad else place
        raise CannotBe("it is a sale abroad, and an export needs its shipping bill and whether it was under a bond, which are recorded on the invoice here"
                       if kind == SALES else "it is a purchase from abroad, and an import needs its bill of entry, which is recorded here with the bill", where)
    lines = held["items"] + held["ledgers"]
    checks = (
        (held["registration"].lower() not in _ORDINARY, "the party's kind of registration in Tally is one whose supplies are recorded here by hand"),
        (held["reverse_charge"] or any(ln["reverse_charge"] for ln in lines), "its tax is under reverse charge, which is recorded here by hand"),
        (held["through_operator"], "it was sold through an e-commerce operator, whose GSTIN Tally does not give"),
        (kind == PURCHASE and any(ln["no_credit"] for ln in lines), "Tally marks its credit as not allowed and does not say under which clause"),
    )
    for so, why in checks:
        if so:
            raise CannotBe(why, held["registration"] if held["registration"].lower() not in _ORDINARY else "")


@dataclass
class _Sides:
    """The voucher's ledger lines sorted: `value` lines are part of the supply."""
    total: int = 0
    taxes: dict[str, int] = field(default_factory=lambda: dict.fromkeys(("cgst_paise", "sgst_paise", "igst_paise", "cess_paise"), 0))
    withheld: int = 0
    rounding: int = 0
    taken_off: int = 0
    #: The ledgers read as a discount. Whether each is one, and not cash or a card that paid for part of it, only the client's own accounts can say.
    discounts: list[str] = field(default_factory=list)
    value: list[dict] = field(default_factory=list)


def _sorted(held: dict, sign: int, tax_ledgers: dict[str, str]) -> _Sides:
    """Which of the voucher's ledgers is the party, a tax, TDS, the rounding, a discount, or part of the value. `sign` makes the supply's side positive."""
    out, party = _Sides(), fold_name(held["party"])
    for line in held["ledgers"]:
        amount, head = sign * line["amount_paise"], tax_ledgers.get(fold_name(line["name"]))
        if fold_name(line["name"]) == party:
            out.total -= amount
        elif head == TCS:
            raise CannotBe("it carries tax collected at source, which an invoice brought in from Tally does not take", line["name"])
        elif head == TDS:
            out.withheld -= amount
        elif head:
            out.taxes[head] += amount
        elif abs(amount) < _A_RUPEE:
            out.rounding += amount
        elif amount < 0:
            out.taken_off -= amount
            out.discounts.append(line["name"])
        else:
            out.value.append({**line, "amount_paise": amount, "is_item": False})
    if out.total <= 0:
        raise CannotBe("its party is not charged anything on it", held["party"])
    if out.withheld < 0 or min(out.taxes.values()) < 0:
        raise CannotBe("a tax on it is on the other side from its goods")
    return out


def _lines(held: dict, sides: _Sides, sign: int) -> list[dict]:
    """Every line of the value, the discount given on the whole of it taken off in proportion."""
    lines = [{**i, "amount_paise": sign * i["amount_paise"], "is_item": True} for i in held["items"]] + sides.value
    free = next((ln["name"] for ln in lines if ln["amount_paise"] <= 0), None)
    if free:
        raise CannotBe("something on it is at no value", free)
    if not lines:
        raise CannotBe("it has no goods, service or income ledger on it")
    gross = sum(ln["amount_paise"] for ln in lines)
    if sides.taken_off >= gross:
        raise CannotBe("the discount on it is as much as its goods")
    left = sides.taken_off
    for at, line in enumerate(lines):
        share = left if at == len(lines) - 1 else sides.taken_off * line["amount_paise"] // gross
        line["net_paise"], left = line["amount_paise"] - share, left - share
    return lines


def _put_rates(lines: list[dict], sides: _Sides) -> None:
    """Each line's rate and why it bears none, where Tally says; the rest from the tax that is left, or named."""
    unsaid = []
    for line in lines:
        kind = _UNTAXED.get(line["taxability"].lower())
        percent = Decimal(0) if kind else _percent(line["rates"])
        line["untaxed"], line["percent"] = kind, percent
        if percent is None:
            unsaid.append(line)
    tax = sides.taxes["cgst_paise"] + sides.taxes["sgst_paise"] + sides.taxes["igst_paise"]
    left = tax - sum((ln["percent"] * ln["net_paise"] / 100 for ln in lines if ln["percent"] is not None), Decimal(0))
    if unsaid and abs(left) >= _A_RUPEE:
        rate = _worked_back(int(left), sum(ln["net_paise"] for ln in unsaid)) if left > 0 else None
        if rate is None:
            raise CannotBe("Tally keeps no GST rate for a line of it, and the tax on the voucher does not come to one", ", ".join(ln["name"] for ln in unsaid))
        left = Decimal(0)
        for line in unsaid:
            line["percent"] = rate
    for line in unsaid:
        line["percent"] = Decimal(0) if line["percent"] is None else line["percent"]
    if abs(left) >= 2 * _A_RUPEE:
        raise CannotBe("its tax is not what its lines come to at their rates", f"{rupee_text(tax)}, and the lines come to {rupee_text(int(tax - left))}")


def _cess(line: dict, sides: _Sides) -> Optional[int]:
    said = line["rates"].get("cess")
    if not sides.taxes["cess_paise"] or not said:
        return None
    if said == "by quantity":
        raise CannotBe("its cess is charged by quantity, and that rate is recorded here on the line", line["name"])
    return int(Decimal(said) * 100)


def _in_common(line: dict, sides: _Sides) -> dict:
    said = {"description": line["name"], "hsn_sac": line["hsn"] if re.fullmatch(r"\d{4,8}", line["hsn"]) else None,
            "gst_rate_percent": float(line["percent"]), "cess_rate_bps": _cess(line, sides)}
    return {**said, "item": line["name"] if line["is_item"] else None, "ledger": line["ledger"] if line["is_item"] else line["name"]}


def _due(bills: list[dict], on: str, due_day: Callable[[str, str], tuple[Optional[str], bool]]) -> Optional[str]:
    """The day the one bill of the voucher falls due, where Tally gives it a credit period that is read. None leaves it to the party's own terms."""
    new = [b for b in bills if b["kind"].lower() == "new ref"]
    return due_day(on, new[0]["credit_period"])[0] if len(new) == 1 and new[0].get("credit_period") else None


def _goes_with(charge: dict, lines: list[dict]) -> Optional[int]:
    """The place of the goods a freight or packing charge is part of the value of (CGST Act s.15(2)(c)): the highest in value at its rate. None where it has
    a code of its own or no goods bear its rate, and then it is a line like any other."""
    if charge["is_item"] or charge["hsn"]:
        return None
    alike = [at for at, ln in enumerate(lines) if ln["is_item"] and ln["percent"] == charge["percent"] and bool(ln["untaxed"]) == bool(charge["untaxed"])]
    return max(alike, key=lambda at: lines[at]["net_paise"]) if alike else None


def _sale_line(line: dict, sides: _Sides, lines: list[dict]) -> dict:
    """At the rate Tally shows where the quantity at that rate covers the value; else at the value over the quantity, a paisa up, and the rest off it."""
    net = line["net_paise"]
    supply = {"services": True, "goods": False}.get(line["supply"].lower())
    said = {**_in_common(line, sides), "is_service": supply}
    if not line["is_item"]:
        return {**said, "quantity": 1.0, "rate_paise": net, "discount_paise": 0, "goes_with": _goes_with(line, lines)}
    said["goes_with"] = None
    quantity, unit = _quantity(line)
    shown = re.match(r"[\d,]+(\.\d{1,2})?(?=/|$)", line["rate"])
    rate = int(Decimal(shown.group(0).replace(",", "")) * 100) if shown else 0
    if int(quantity * rate) < net:
        rate = int((Decimal(net) / quantity).to_integral_value(rounding=ROUND_CEILING))
    return {**said, "quantity": float(quantity), "unit_there": unit, "rate_paise": rate, "discount_paise": int(quantity * rate) - net}


def as_invoice(voucher: dict, tax_ledgers: dict[str, str], *, charges_tax: bool, due_day: Callable[[str, str], tuple[Optional[str], bool]]) -> Document:
    """The sales invoice. `charges_tax` is whether the client is one whose sales bear GST, so that one with no tax on it has to say why."""
    held, sides, lines = _worked(voucher, SALES, 1, tax_ledgers)
    problem = invoice_series.format_violation(voucher["voucher_number"])
    if problem:
        raise CannotBe("its number is one a tax invoice may not carry", problem)
    silent = [ln["name"] for ln in lines if not ln["percent"] and not ln["untaxed"]]
    if charges_tax and silent:
        raise CannotBe("no GST is charged on something on it, and Tally does not say whether that is exempt, nil rated or outside GST, which GSTR-1 has to say",
                       ", ".join(silent))
    kinds = {ln["untaxed"][0] for ln in lines if ln["untaxed"]}
    untaxed = all(ln["untaxed"] for ln in lines)
    if untaxed and len(kinds) > 1:
        raise CannotBe("it mixes exempt, nil rated and non-GST goods, which are recorded here on an invoice each")
    value, tax = sum(ln["net_paise"] for ln in lines), sum(sides.taxes.values())
    rupee = (value + tax + 50) // 100 * 100
    if sides.rounding and value + tax + sides.rounding != rupee:
        raise CannotBe("it is not rounded to the nearest rupee, which is how an invoice is rounded here",
                       f"by {rupee_text(abs(sides.rounding))} to {rupee_text(sides.total)}")
    if sides.withheld:
        raise CannotBe("it has TDS on it, which a customer takes off what they pay and not off the invoice")
    return Document(SALES, held["party"], {
        "invoice_no": voucher["voucher_number"], "invoice_date": voucher["date"], "due_date": _due(_bills(voucher, held), voucher["date"], due_day),
        "reference_no": voucher.get("reference") or None, "notes": voucher.get("narration") or None,
        "supply_state_code": party_identifiers.code_of(held["place"] or held["state"]), "supply_type": kinds.pop() if untaxed else None,
        "registration_gstin": held["company_gstin"] or None, "round_off_enabled": bool(sides.rounding),
    }, [_sale_line(ln, sides, lines) for ln in lines], {**sides.taxes, "total_paise": sides.total}, _bills(voucher, held), sides.discounts)


def as_bill(voucher: dict, tax_ledgers: dict[str, str], *, due_day: Callable[[str, str], tuple[Optional[str], bool]]) -> Document:
    """The purchase bill, under the supplier's own number and the day on it."""
    held, sides, lines = _worked(voucher, PURCHASE, -1, tax_ledgers)
    references = _its_own(voucher, held)
    number = voucher.get("reference") or (references[0] if len(references) == 1 else "")
    # A seller who gave no GSTIN and charged no tax is in nobody's GSTR-2B, so a cash memo with no number on it is still a bill.
    if not number and (held["party_gstin"] or any(sides.taxes.values())):
        raise CannotBe("Tally holds no number of the supplier's own for it, and that is what GSTR-2B is matched by")
    on, theirs, notes = voucher["date"], held["supplier_day"], [voucher.get("narration") or ""]
    if theirs and theirs != on:
        if theirs[:7] == on[:7]:
            on = theirs
        else:
            notes.append(f"The supplier's bill is dated {day_text(theirs)} and was entered in Tally on {day_text(on)}.")
    composition = held["registration"].lower() == "composition"
    made = []
    for line in lines:
        quantity, unit = _quantity(line) if line["is_item"] else (Decimal(1), "")
        kind = (line["untaxed"][1] if line["untaxed"] else inward_untaxed.COMPOSITION if composition else None) if not line["percent"] else None
        made.append({**_in_common(line, sides), "quantity": float(quantity), "unit_there": unit, "is_service": line["supply"].lower() == "services",
                     "rate_paise": int((Decimal(line["net_paise"]) / quantity).to_integral_value(rounding=ROUND_HALF_UP)),
                     "printed_value_paise": line["net_paise"], "untaxed_kind": kind})
    return Document(PURCHASE, held["party"], {
        "bill_no": number or None, "bill_date": on, "due_date": _due(_bills(voucher, held), on, due_day), "our_reference": voucher["name"],
        "notes": " ".join(n for n in notes if n), "registration_gstin": held["company_gstin"] or None,
    }, made, {**sides.taxes, "total_paise": sides.total + sides.withheld, "tds_paise": sides.withheld}, _bills(voucher, held), sides.discounts)


def _bills(voucher: dict, held: dict) -> list[dict]:
    party = fold_name(held["party"])
    return [b for ln in voucher["lines"] if fold_name(ln["ledger_name"]) == party for b in ln.get("bills") or []]


def _its_own(voucher: dict, held: dict) -> list[str]:
    """The references Tally opened for this document. One it was set against (`Agst Ref`) is another document's."""
    return [b["reference"] for b in _bills(voucher, held) if b["reference"] and b["kind"].lower() == "new ref"]


def _worked(voucher: dict, kind: str, sign: int, tax_ledgers: dict[str, str]) -> tuple[dict, _Sides, list[dict]]:
    held = voucher.get("document")
    if not held:
        raise CannotBe("it names no party")
    if not tax_ledgers and (held["ledgers"][1:] or any(_percent(i["rates"]) for i in held["items"])):
        raise CannotBe("nothing read so far says which of its ledgers are tax ledgers. Read the All Masters file for this client first, then this one")
    _only_an_ordinary_supply(held, kind)
    sides = _sorted(held, sign, tax_ledgers)
    lines = _lines(held, sides, sign)
    _put_rates(lines, sides)
    return held, sides, lines



def make_ready(taken: list[dict], kinds: tuple[str, ...], tax_ledgers: dict[str, str], *, charges_tax: bool,
               due_day: Callable[[str, str], tuple[Optional[str], bool]]) -> tuple[list[dict], list[dict], list[dict], dict[str, list[str]]]:
    """(the invoices, the bills, the vouchers that stay entries, why others cannot be a document -> which they are). `kinds` are Tally's own types to turn into
    documents. One that cannot be is not left among the entries: an entry goes on no return, and nobody would see that a sale is missing from one."""
    made: dict[str, list[dict]] = {SALES: [], PURCHASE: []}
    stay: list[dict] = []
    named: dict[str, list[str]] = {}
    for voucher in taken:
        base = voucher["base_type"]
        if _NOTE_ON.get(base, base) not in kinds:
            # Money received or paid is set against the year's documents, once they are in the books (`domain/tally/settlements`).
            stay.append({**voucher, "sets_off": True} if _MONEY_FOR.get(base) in kinds else voucher)
            continue
        try:
            if base in _NOTE_ON:
                raise CannotBe("a credit or debit note is recorded here against the invoice or bill it is for")
            one = (as_invoice(voucher, tax_ledgers, charges_tax=charges_tax, due_day=due_day) if base == SALES
                   else as_bill(voucher, tax_ledgers, due_day=due_day))
        except CannotBe as no:
            named.setdefault(no.why, []).append(voucher["name"] + (f" ({no.about})" if no.about else ""))
            continue
        held = voucher["document"]
        made[base].append({"tally_id": voucher["tally_id"], "name": voucher["name"], "date": voucher["date"], "party": one.party,
                           "party_gstin": held["party_gstin"], "buyer": held.get("buyer") or "", "discounts": one.discounts, "fields": one.fields, "lines": one.lines, "printed": one.printed, "bills": one.bills})
    return made[SALES], made[PURCHASE], stay, named
