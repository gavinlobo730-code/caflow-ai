"""How much tax a client collects from its buyer on one sales invoice (POST-A-590).

THE TAX IS ON WHAT THE BUYER OWES. Section 394(1)(c) of the Income-tax Act, 2025 collects "at the time of debiting of the amount payable by the buyer ... or at the
time of receipt of such amount ..., whichever is earlier", so the base is the amount payable: the value of the goods with the GST and cess charged on it, before any
rounding of the total. Where only part of an invoice is of the kind the Act names, the person says how much.

THE TAX IS NOT PART OF THE PRICE. It is collected on top, it is the buyer's own income tax, and it is owed to the Government: it goes on the invoice's total and into
a ledger of its own, and on no GST return, e-invoice or e-way bill.

WHAT CHANGES THE RATE, each read from the Act and none assumed:
    * a buyer whose PAN is not recorded bears the higher of twice the rate and 5 per cent., and not over 20 per cent. (s.397(2)(b)(ii));
    * a buyer resident in India who declares that the goods go into manufacture or into generating power, and not for trading, bears none (s.394(2), goods of Sl.
      Nos. 1 to 5; the declaration is Form 127, rule 212), and a declaration with no PAN is no declaration (s.397(2)(f)(i));
    * a certificate of the Assessing Officer lowers it (s.395(3)), and a notification may lower it or take it away (s.400(1)).

WHO IS LEFT OUT IS THE PERSON'S ANSWER. A Government, a public sector company, a club or somebody buying for their own use is no buyer (s.402(6)), and an
individual or Hindu undivided family is a seller only past a turnover (s.402(33)). Nothing here holds those facts, so an invoice collects tax only when a person says what
it sells, and `who_is_left_out` puts the Act's own list beside the box.

WHAT IT DOES NOT WORK OUT is refused in words: a buyer outside India (surcharge and cess are added for some of them, and the 5 per cent. floor does not reach one
with no permanent establishment here), an invoice in a foreign currency, and a sale before 1 April 2026.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from core.ist_clock import ist_fy_label
from domain.money_sentence import rupee_text
from domain.money_text import percent_text
from domain.pan import is_pan
from domain.tcs import heads

#: The statement's own letters (Form 143, Annexure 6). "C" is never chosen: it is what a missing PAN does.
CERTIFICATE, DECLARATION, NO_PAN, NOTIFIED = "A", "B", "C", "Z"
REASONS_A_PERSON_GIVES = (DECLARATION, CERTIFICATE, NOTIFIED)
REASON_LABELS = {
    CERTIFICATE: "The Assessing Officer certified a lower rate",
    DECLARATION: "The buyer declared the goods go into manufacture or power, not trading",
    NO_PAN: "No PAN, so the higher rate",
    NOTIFIED: "A notification lowers the rate or takes it away",
}

_NO_PAN_FLOOR_BPS = 500
_NO_PAN_CAP_BPS = 2000
#: Field 33 of the collectee's record: "10 or 15 digit alphanumeric value".
_CERTIFICATE_NO = re.compile(r"(?:[A-Z0-9]{10}|[A-Z0-9]{15})")


class CannotCollect(ValueError):
    """Why the tax cannot be worked out on this invoice, said to the person raising it."""


@dataclass(frozen=True)
class Collection:
    head: heads.Head
    part_paise: Optional[int]       # what the person said is of this kind; None is the whole invoice
    base_paise: int
    rate_bps: int
    tax_paise: int
    reason: Optional[str]
    certificate_no: Optional[str]
    notes: tuple[str, ...] = field(default=())

    def columns(self) -> dict[str, Any]:
        """The invoice's own columns (migration 1018)."""
        return {"tcs_kind": self.head.key, "tcs_part_paise": self.part_paise, "tcs_base_paise": self.base_paise, "tcs_rate_bps": self.rate_bps,
                "tcs_paise": self.tax_paise, "tcs_reason": self.reason, "tcs_certificate_no": self.certificate_no}


#: The columns of an invoice no tax is collected on.
NONE: dict[str, Any] = {"tcs_kind": None, "tcs_part_paise": None, "tcs_base_paise": 0, "tcs_rate_bps": 0, "tcs_paise": 0, "tcs_reason": None,
                        "tcs_certificate_no": None}


def pan_of(customer: Optional[dict]) -> Optional[str]:
    """The buyer's PAN, or the one inside their GSTIN (characters 3 to 12 of it, CGST Rule 10(1))."""
    row = customer or {}
    own = str(row.get("pan") or "").strip().upper()
    inside = str(row.get("gstin") or "").strip().upper()[2:12]
    return own if is_pan(own) else inside if is_pan(inside) else None


def _when_there_is_no_pan(rate: int) -> int:
    return min(max(rate * 2, _NO_PAN_FLOOR_BPS), _NO_PAN_CAP_BPS)


def _the_rate(head: heads.Head, normal: int, pan: Optional[str], reason: Optional[str], given: Optional[int], certificate_no: str) -> tuple[int, Optional[str]]:
    if reason is None:
        return (normal, None) if pan else (_when_there_is_no_pan(normal), NO_PAN)
    if not pan:
        raise CannotCollect("The buyer's PAN is not recorded, so nothing lowers the rate: a declaration or a certificate does not stand without it (section 397(2) of "
                            "the Income-tax Act, 2025). Record the PAN on the customer first.")
    if reason == DECLARATION:
        if head.row not in heads.ROWS_A_DECLARATION_REACHES:
            raise CannotCollect(f"A buyer's declaration takes the tax off goods such as scrap, timber, tendu leaves, liquor, coal and iron ore (section 394(2) of the "
                                f"Income-tax Act, 2025). It does not reach this one: {head.label.lower()}.")
        return 0, DECLARATION
    if reason == NOTIFIED and head.row not in heads.ROWS_A_NOTIFICATION_REACHES:
        raise CannotCollect(f"The statement of tax collected takes a notification as the reason only on a sale above ₹10 lakh, such as a motor vehicle. It does not take it "
                            f"on this one: {head.label.lower()}.")
    if given is None:
        raise CannotCollect("Enter the rate the certificate gives." if reason == CERTIFICATE else "Enter the rate the notification gives. Where it takes the tax away, "
                            "enter 0.")
    if given >= normal:
        raise CannotCollect(f"{percent_text(given)} is not lower than the rate for this sale, which is {percent_text(normal)}.")
    if reason == CERTIFICATE:
        if given <= 0:
            raise CannotCollect("A certificate of the Assessing Officer lowers the rate of collection, and does not take it away (section 395(3) of the Income-tax "
                                "Act, 2025). Enter the rate it gives.")
        if not _CERTIFICATE_NO.fullmatch(certificate_no):
            raise CannotCollect("A certificate for a lower rate has a number of 10 or 15 letters and digits. Enter it as it is on the certificate.")
    return given, reason


def _notes(head: heads.Head, *, on: date, base: int, value_before_gst: int, whole: bool, reason: Optional[str], rate: int) -> tuple[str, ...]:
    out: list[str] = []
    if head.above_ten_lakh:
        if whole and value_before_gst <= heads.TEN_LAKH_PAISE:
            out.append(f"Before GST this sale is {rupee_text(value_before_gst)}, which is not above ₹10 lakh; only with the GST is it. The Act says \"sale consideration "
                       "exceeding ten lakh rupees\" and does not say whether GST is part of it. Decide whether tax is collected.")
        out.append("The limit is for a sale of this one kind. Where the invoice bills more than one article, decide whether each is above ₹10 lakh, and give only the "
                   "amount of those that are.")
    if reason == NO_PAN:
        out.append(f"The buyer's PAN is not recorded, so the rate is {percent_text(rate)}: the higher of twice the rate and 5% (section 397(2) of the Income-tax Act, "
                   "2025). Recording the PAN on the customer before you issue lowers it.")
    if reason == DECLARATION:
        out.append("Keep the buyer's Form 127 declaration, and send its copy to the Commissioner by the 7th of the next month (section 394(3) of the Income-tax Act, "
                   "2025).")
    gap = heads.rate_gap(ist_fy_label(on))
    return tuple(out + ([gap] if gap else []))


def work_out(*, kind: str, on: date, taxable_paise: int, payable_paise: int, customer: Optional[dict], outside_india: bool, currency: str = "INR",
             part_paise: Optional[int] = None, reason: Optional[str] = None, given_rate_bps: Optional[int] = None, certificate_no: Optional[str] = None) -> Collection:
    """The tax on one invoice. `payable_paise` is the value with its GST and cess, before rounding. Income-tax Act, 2025, section 394(1)."""
    head = heads.BY_KEY.get(kind)
    if head is None:
        raise CannotCollect("Choose what is being sold from the list.")
    if on < heads.BEGAN_ON:
        raise CannotCollect("Tax collected before 1 April 2026 came under the earlier Act and is not worked out here. Its last statement was due on 15 May 2026.")
    if (currency or "INR").upper() != "INR":
        raise CannotCollect("Tax collected at source is worked out on an invoice in rupees only.")
    if outside_india:
        raise CannotCollect("This buyer is outside India. Surcharge and cess are added for some buyers abroad and the rate without a PAN differs, so the tax on this sale "
                            "is not worked out here.")
    if part_paise is not None and not 0 < part_paise <= payable_paise:
        raise CannotCollect(f"The amount the tax is on has to be more than zero and not more than what the buyer owes, which is {rupee_text(payable_paise)} with GST.")
    base = payable_paise if part_paise is None else part_paise
    if head.above_ten_lakh and base <= heads.TEN_LAKH_PAISE:
        raise CannotCollect(f"Tax is collected on this kind of sale only above ₹10 lakh, and this one is {rupee_text(base)}.")
    number = re.sub(r"\s", "", str(certificate_no or "")).upper()
    rate, why = _the_rate(head, heads.rate_bps(head, on), pan_of(customer), reason, given_rate_bps, number)
    return Collection(head=head, part_paise=part_paise, base_paise=base, rate_bps=rate, tax_paise=base * rate // 10_000, reason=why,
                      certificate_no=number if why == CERTIFICATE else None,
                      notes=_notes(head, on=on, base=base, value_before_gst=taxable_paise, whole=part_paise is None, reason=why, rate=rate))


def who_is_left_out(head: heads.Head) -> str:
    """Section 402(6) of the Income-tax Act, 2025: who is no buyer for this row, and section 402(33): who is no seller."""
    buyer = {
        6: "a Government, an embassy or other mission of a foreign State, a local authority, or a public sector company that carries passengers",
        8: "a public sector company, a local authority, or a person the Central Government has notified",
        9: "a public sector company",
    }.get(head.row, "a public sector company, a Government, an embassy or other mission of a foreign State, a club, or somebody buying at retail for their own use")
    seller = ("" if head.row in (8, 9) else " An individual or a Hindu undivided family collects only where its turnover last year was above ₹1 crore in business or ₹50 lakh "
              "in a profession.")
    return f"No tax is collected from {buyer}.{seller}"


def choices(on: date) -> list[dict[str, Any]]:
    """What the invoice screen offers."""
    return [{"kind": h.key, "label": h.label, "rate_bps": heads.rate_bps(h, on), "who_is_left_out": who_is_left_out(h),
             "reasons": reasons_for(h)} for h in heads.HEADS]


def reasons_for(head: heads.Head) -> list[str]:
    """What can lower the rate of this kind of sale: a certificate reaches them all."""
    return [*([DECLARATION] if head.row in heads.ROWS_A_DECLARATION_REACHES else []), CERTIFICATE,
            *([NOTIFIED] if head.row in heads.ROWS_A_NOTIFICATION_REACHES else [])]


def printed_label(invoice: dict) -> str:
    """The line on the printed invoice."""
    return f"Income tax collected at source (TCS) @ {percent_text(int(invoice.get('tcs_rate_bps') or 0))}"
