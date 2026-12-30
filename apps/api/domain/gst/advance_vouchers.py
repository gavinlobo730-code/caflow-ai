"""The two documents an advance from a customer carries: a receipt voucher and a refund voucher (POST-A-770).

THE ACT, READ (docs/compliance/sources/gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt)
    * s.31(3)(d): "a registered person shall, on receipt of advance payment with respect to any supply of goods or services or both, issue a
      receipt voucher or any other document, containing such particulars as may be prescribed". It reaches an advance for goods too: what
      Notification 66/2017-Central Tax took away is the tax on one, not the document.
    * s.31(3)(e): where a receipt voucher was issued "but subsequently no supply is made and no tax invoice is issued in pursuance thereof,
      the said registered person may issue ... a refund voucher against such payment". So it follows a receipt voucher, there is one against a
      payment, and it reaches only the part of the advance no invoice has taken.
    * Rules 50 and 51 give the particulars. Rule 51(e) puts the receipt voucher's number and date on the refund voucher.

WHAT AN ADVANCE IS, ON A RECEIPT
    What was received less what settled an invoice that already existed on that day. An invoice dated after the receipt is one the advance is
    later set against, and that does not unmake the advance. GSTR-1 Table 11A measures it by the same function (`received_paise`), so a
    voucher and the return state one figure.

INCOME TAX THE CUSTOMER WITHHELD IS PART OF WHAT WAS RECEIVED (POST-A-775)
    No text held here names TDS on an advance, so this is a reading, from three that are held: "consideration" is "any payment made or to be
    made, whether in money or otherwise, in respect of ... the supply" (s.2(31)(a)); the supply is deemed made "to the extent it is covered by
    ... the payment", and the payment is received on the day it "is entered in the books of account of the supplier" (s.13(2), Explanation (i)
    and (ii)). The tax withheld is paid by the customer for that supply, and the receipt's own entry puts it in the books with the money.
    Declared at the cash alone, an advance of 90,000 with 10,000 withheld was declared at 90,000 and later taken back, when an invoice took
    it, at 1,00,000. The voucher and the return's working both say the tax withheld is in the figure.

THE TAX IS THE RECEIPT'S, NEVER WORKED OUT HERE
    The rate, the place of supply and whether the supply is inter-state are recorded on the receipt when the money comes, and Table 11A
    declares them. A voucher for a client that bears tax on advances (s.13(2), services) with one of the three missing is REFUSED, because
    it would state a tax its own return does not. For any other client no tax is charged on the advance and the voucher says so.
    Rule 50's proviso (eighteen per cent. where the rate cannot be determined, and inter-State where the nature of the supply cannot) is a
    statement about the supply that only the CA can make, so it is quoted and not applied.

WHAT IS NOT DECIDED HERE
    How GSTR-1 takes back the tax declared on an advance that is refunded is not in a stored text. s.54(8)(c) lets the tax on a supply "not
    provided, either wholly or partially, and for which invoice has not been issued, or where a refund voucher has been issued" be claimed as
    a refund. The refund voucher says both and changes no return's figure.

Pure: no database, no clock.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from domain.banking.charge_gst import split_inclusive_charge
from domain.gst.rcm_documents import Party, TaxHead
from domain.money_sentence import rupee_text

KIND_RECEIPT = "receipt_voucher"
KIND_REFUND = "refund_voucher"
KINDS = (KIND_RECEIPT, KIND_REFUND)

SECTION_FOR_KIND = {KIND_RECEIPT: "CGST Act s.31(3)(d)", KIND_REFUND: "CGST Act s.31(3)(e)"}
RULE_FOR_KIND = {KIND_RECEIPT: "CGST Rule 50", KIND_REFUND: "CGST Rule 51"}
TITLE_FOR_KIND = {KIND_RECEIPT: "Receipt voucher", KIND_REFUND: "Refund voucher"}
#: Each kind runs its own series: Rules 50(b) and 51(b) allow "one or multiple series", as Rule 46(b) does.
PREFIX_FOR_KIND = {KIND_RECEIPT: "RV", KIND_REFUND: "RFV"}

#: Rule 50(e) and Rule 51(f). A receipt records money and not what it is for, so the CA states it.
DESCRIPTION_MAX = 300

NOT_AN_ADVANCE = ("All of this receipt settled invoices that already existed on the day the money came, so none of it is an advance and "
                  "section 31(3)(d) asks for no receipt voucher.")
REVERSED = "This receipt was reversed, so there is no payment for a voucher to evidence."
NO_RECEIPT_VOUCHER = ("Section 31(3)(e) gives a refund voucher against a payment a receipt voucher was issued for, and none has been issued "
                      "for this receipt. Issue the receipt voucher first.")
NOTHING_LEFT = ("The whole of this advance has been set against invoices, so there is no part of it for which no supply was made and no "
                "invoice issued.")


@dataclass(frozen=True)
class Allocation:
    """One live allocation of the receipt: how much, and the date of the invoice it settles (None where the invoice cannot be read)."""
    paise: int
    invoice_date: Optional[str]


def received_paise(receipt: dict[str, Any]) -> int:
    """What the customer paid: the money, and the income tax withheld from it (the module's header gives the reading)."""
    return int(receipt.get("amount_paise") or 0) + int(receipt.get("tds_paise") or 0)


def advance_paise(receipt: dict[str, Any], allocations: Iterable[Allocation]) -> int:
    """The part of the money that was an advance on the day it came. An invoice whose date cannot be read counts as existing, the direction
    that never states an advance that was not one."""
    day = str(receipt.get("receipt_date") or "")[:10]
    settled = sum(a.paise for a in allocations if not a.invoice_date or str(a.invoice_date)[:10] <= day)
    return max(received_paise(receipt) - settled, 0)


def advance_left_paise(receipt: dict[str, Any], allocations: Iterable[Allocation]) -> int:
    """What no invoice has taken yet, and has not been paid back."""
    return max(received_paise(receipt) - int(receipt.get("refunded_paise") or 0) - sum(a.paise for a in allocations), 0)


@dataclass(frozen=True)
class Answer:
    """`reasons`: the Act asks for no such document. `gaps`: something has to be recorded first. The two are shown differently."""
    due: bool
    reasons: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)


def receipt_voucher_due(receipt: dict[str, Any], advance: int, *, bears_tax: bool, reverse_charge: bool) -> Answer:
    if receipt.get("is_reversed"):
        return Answer(False, reasons=[REVERSED])
    if advance <= 0:
        return Answer(False, reasons=[NOT_AN_ADVANCE])
    if not bears_tax or reverse_charge:
        return Answer(True)
    missing = [words for key, words in (("gst_rate_bps", "a GST rate"), ("place_of_supply", "a place of supply"),
                                        ("is_interstate", "whether the supply is inter-state")) if receipt.get(key) in (None, "")]
    if not missing:
        return Answer(True)
    return Answer(False, gaps=[
        "This client bears tax on an advance when it is received (section 13(2)), and this receipt does not record " + ", ".join(missing)
        + ". Rule 50 puts the rate and the tax on the voucher, and GSTR-1 Table 11A declares the same figures. Reverse the receipt and record "
          "it again with them. Where the rate could not be determined when the money came, Rule 50's proviso charges eighteen per cent., and "
          "where the nature of the supply could not, it is treated as inter-State."])


def refund_voucher_due(receipt: dict[str, Any], receipt_voucher: Optional[dict[str, Any]], left: int) -> Answer:
    if receipt.get("is_reversed"):
        return Answer(False, reasons=[REVERSED])
    if not receipt_voucher:
        return Answer(False, gaps=[NO_RECEIPT_VOUCHER])
    if left <= 0:
        return Answer(False, reasons=[NOTHING_LEFT])
    return Answer(True)


@dataclass(frozen=True)
class Treatment:
    """How the advance is taxed: what the receipt records, and what only the CA can state."""
    rate_bps: Optional[int]
    is_interstate: Optional[bool]
    place_of_supply: Optional[str]
    bears_tax: bool
    reverse_charge: bool


def _split(amount: int, t: Treatment) -> tuple[int, list[TaxHead]]:
    """(taxable value, the tax heads) of an amount that includes its tax, split as Table 11A splits it."""
    if not t.bears_tax or t.reverse_charge or not t.rate_bps or amount <= 0:
        return amount, []
    sp = split_inclusive_charge(amount, int(t.rate_bps), is_interstate=bool(t.is_interstate))
    heads = (("IGST", sp.igst_paise),) if t.is_interstate else (("CGST", sp.cgst_paise), ("SGST", sp.sgst_paise))
    return sp.taxable_paise, [TaxHead(head=h, amount_paise=p) for h, p in heads]


def _caveats(kind: str, receipt: dict[str, Any], t: Treatment) -> list[str]:
    said: list[str] = []
    if t.reverse_charge:
        said.append("Tax on this supply is payable by the recipient on reverse charge, so the voucher charges none.")
        if t.bears_tax and t.rate_bps:
            said.append("The receipt records a GST rate, so GSTR-1 Table 11A declares tax on this advance as this client's own. Under reverse "
                        "charge it is not: record the receipt without a rate.")
    elif not t.bears_tax:
        said.append("No tax is charged on this advance: this client is not marked as bearing tax on advances. That is right for goods "
                    "(Notification 66/2017-Central Tax). An advance for a service is taxed when it is received (section 13(2)).")
    if int(receipt.get("tds_paise") or 0) > 0:
        said.append(f"The amount includes income tax of {rupee_text(int(receipt['tds_paise']))} the customer withheld, as GSTR-1 Table 11A "
                    "does. No text held here names TDS on an advance: section 2(31) counts any payment for the supply, in money or "
                    "otherwise, and section 13(2) taxes it when it is entered in the books, which the receipt does for both parts.")
    if (receipt.get("txn_currency") or "INR") != "INR":
        said.append(f"The money came in {receipt['txn_currency']}. The voucher states it in rupees, at the rate recorded on the receipt.")
    if kind == KIND_REFUND:
        said.append("This voucher posts nothing and changes no return. Record the money going back where it left the bank. How GSTR-1 takes "
                    "back tax already declared on a refunded advance is not in a text held here; section 54(8)(c) lets the tax on a supply "
                    "that was not made be claimed as a refund.")
    return said


def particulars(kind: str, *, receipt: dict[str, Any], amount_paise: int, treatment: Treatment, supplier: Party, recipient: Party,
                description: str, document_no: str, document_date: str, state_name: Optional[str] = None,
                receipt_voucher: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """What the document says, as stored and printed: one object for the screen, the row and the PDF."""
    taxable, heads = _split(amount_paise, treatment)
    pos = (treatment.place_of_supply or "").strip()
    gaps: list[str] = []
    if not supplier.gstin:
        gaps.append(f"{RULE_FOR_KIND[kind]}(a) puts the supplier's GSTIN on the voucher, and none is recorded for this client.")
    if not description.strip():
        gaps.append(f"{RULE_FOR_KIND[kind]}({'e' if kind == KIND_RECEIPT else 'f'}) asks what the "
                    f"{'advance' if kind == KIND_RECEIPT else 'refund'} is for. State it.")
    return {
        "kind": kind, "title": TITLE_FOR_KIND[kind], "section": SECTION_FOR_KIND[kind], "rule": RULE_FOR_KIND[kind],
        "document_no": document_no, "document_date": document_date,
        "supplier": _party(supplier), "recipient": _party(recipient),
        "description": description.strip(),
        "amount_paise": int(amount_paise), "taxable_paise": int(taxable),
        "rate_bps": int(treatment.rate_bps) if heads and treatment.rate_bps else None,
        "taxes": [{"head": h.head, "amount_paise": h.amount_paise} for h in heads],
        "total_tax_paise": sum(h.amount_paise for h in heads),
        "place_of_supply": {"code": pos, "name": state_name or ""} if pos else None,
        "tax_payable_on_reverse_charge": bool(treatment.reverse_charge),
        "receipt": {"no": receipt.get("receipt_no"), "date": str(receipt.get("receipt_date") or "")[:10]},
        "receipt_voucher": ({"no": receipt_voucher.get("document_no"), "date": str(receipt_voucher.get("document_date") or "")[:10]}
                            if receipt_voucher else None),
        "gaps": gaps, "caveats": _caveats(kind, receipt, treatment),
    }


def _party(p: Party) -> dict[str, Any]:
    return {"name": p.name, "address": p.address, "gstin": p.gstin, "state_code": p.state_code}


def date_problem(day: str, *, receipt_date: str, today: str, receipt_voucher_date: Optional[str] = None) -> Optional[str]:
    """Why the voucher cannot carry this date of issue, or None."""
    if day > today:
        return "A voucher cannot be dated on a day that has not come."
    if receipt_voucher_date and day < receipt_voucher_date[:10]:
        return "A refund voucher cannot be dated before the receipt voucher it answers."
    if day < receipt_date[:10]:
        return "A voucher cannot be dated before the money was received."
    return None


def refund_problem(amount: int, *, left: int, voucher_amount: int) -> Optional[str]:
    """Why this amount cannot be refunded on a voucher, or None."""
    if amount <= 0:
        return "State how much was refunded."
    most = min(left, voucher_amount)
    if amount > most:
        return (f"{rupee_text(most)} of this advance has not been set against an invoice, and a refund voucher cannot state more: section "
                "31(3)(e) is for a payment no supply was made for.")
    return None
