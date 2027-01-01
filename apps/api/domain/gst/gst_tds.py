"""Tax deducted at source under GST (CGST Act section 51): who deducts, from what and how much, and FORM GSTR-7 (POST-B-102).

WHO DEDUCTS
    Section 51 is in force from 1 October 2018 for Government departments, local authorities, Government agencies, and the bodies Notification 50/2018-Central Tax names
    (an authority or body with fifty-one per cent. or more of Government equity or control, a society the Government set up, a public sector undertaking). From 10 October 2024
    Notification 25/2024 adds "any registered person receiving supplies of metal scrap falling under Chapters 72 to 81 ... from other registered person", which is the one an
    ordinary factory or trader meets. Each deducts under a registration of its own (rule 12), and which of the two it is decides what it deducts from: EVERY_SUPPLY or METAL_SCRAP.

FROM WHAT, AND HOW MUCH
    "at the rate of one per cent. from the payment made or credited to the supplier ... of taxable goods or services or both, where the total value of such supply, under a contract,
    exceeds two lakh and fifty thousand rupees". The value leaves out the tax and cess in the invoice (the Explanation). One per cent. is central tax and the State's Act takes the same;
    where the supply bears integrated tax it is two per cent. (IGST Act section 20, first proviso). WHETHER A CONTRACT PASSES THE LIMIT IS A FACT NO BILL HOLDS: a bill for Rs 50,000 may be
    under a contract for Rs 10,00,000. So a bill is asked about, and only one that is over the limit by itself is said to be within the section.
    No deduction is made where the supplier's location and the place of supply are in one State and the recipient is registered in another (the proviso to section 51(1)).

THE RETURN
    FORM GSTR-7 for the month is due by the 10th of the next (section 39(3), rule 66), and the tax is paid with it from the electronic cash ledger. FROM NOVEMBER 2024 IT IS OWED FOR EVERY
    MONTH "whether or not any deductions have been made" (the proviso to section 39(3), Finance (No. 2) Act 2024 section 124, in force 1-11-2024 by Notification 17/2024); GSTN's GSTR-7
    FAQ 8 still says a nil return is not mandatory, and the Act governs. Table 3 lists each supplier's invoice: the rules asked for that from April 2025 (Notifications 12/2024 and 9/2025)
    and the portal takes it from September 2025 (GSTN's GSTR-7 manual), so an earlier month is by supplier. Table 4 says again the whole of a row of an earlier month's return.
    WHAT A ROW IS: the portal takes one row for each supplier's invoice in a month, so two deductions on one invoice in a month are one row of Table 3, and that row is what Table 4 amends.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Optional, Sequence

from core.ist_clock import ist_fy_label
from domain.day_text import day_text
from domain.gst import late_filing
from domain.money_sentence import rupee_text

SECTION_51_FROM = date(2018, 10, 1)
METAL_SCRAP_FROM = date(2024, 10, 10)
CONTRACT_LIMIT_PAISE = 2_50_000_00
EACH_HALF_BPS = 100
INTEGRATED_BPS = 200
#: The first month whose Table 3 the portal takes invoice by invoice.
INVOICE_WISE_FROM = date(2025, 9, 1)
#: "the system will not accept invoice dates earlier than 1st July 2017" (GSTN's GSTR-7 manual, 5.12 Note 2).
GST_BEGAN = date(2017, 7, 1)

EVERY_SUPPLY, METAL_SCRAP = "every_supply", "metal_scrap"
DEDUCTS_ON: dict[str, str] = {
    EVERY_SUPPLY: "A Government department, local authority, Government agency, public sector undertaking or other body the Government named: from every taxable supply",
    METAL_SCRAP: "A business that buys metal scrap from registered suppliers: from the scrap alone",
}

#: Why no tax is due on a bill, where only a person can say. What the bill itself answers (the place of supply, no taxable line, no scrap) is `why_the_bill_is_outside`.
NOT_DUE: dict[str, str] = {
    "contract_within_the_limit": "What the contract covers that bears GST is not above ₹2,50,000, without the tax",
    "between_public_bodies": "Both are bodies that deduct (third proviso to Notification 50/2018)",
    "both_public_sector_undertakings": "Both are public sector undertakings (second proviso to Notification 50/2018)",
    "not_metal_scrap": "What was bought is not metal scrap",
    "reverse_charge": "Its tax is paid on reverse charge",
    "other": "Another reason, said in the note",
}
#: The two of them a buyer of scrap cannot say: the third proviso leaves out the person who deducts on scrap (Notification 25/2024).
NOT_DUE_FOR_A_PUBLIC_BODY_ONLY = frozenset({"between_public_bodies", "both_public_sector_undertakings"})
#: Section 51 does not speak of reverse charge. A professional site reports paragraph 4 of the GST Council Law Committee's working procedure of September 2018 (taxguru.in, read 29-12-2026;
#: the paper itself was not found), so the question is put to the CA with that and is not answered here.
REVERSE_CHARGE_NOTE = ("This bill is on reverse charge. The section does not say whether tax is deducted from it. The GST Council's Law Committee is reported to have written in 2018 that it is not. "
                       "You decide: deduct, or say none is due.")

# The Customs Tariff's own headings for waste and scrap of the metals of Chapters 72 to 81, from the HSN list GSTN publishes (docs/compliance/sources/gst-hsn-sac/hsn-master.csv). In
# Chapters 72 to 80 it is a whole heading; in Chapter 81 it is a sub-heading of each metal.
_SCRAP_HEADINGS = ("7204", "7404", "7503", "7602", "7802", "7902", "8002")
_SCRAP_IN_81 = ("810197", "810297", "810330", "810420", "810530", "810730", "810830", "810930", "811020", "811213", "811222", "811252", "811261",
                "81060020", "81069010", "81110020", "81123020", "81123120", "81124020", "81124120", "81130020")


#: Every start of a code that is metal scrap, and the sub-headings of Chapter 81 that hold unwrought metal, powders and scrap together, whose own words do not say which.
SCRAP_CODES = (*_SCRAP_HEADINGS, *_SCRAP_IN_81)
MIXED_CODES = ("811231", "811241", "811292", "810600", "811100", "811300")


def is_metal_scrap(hsn: Optional[str]) -> Optional[bool]:
    """Whether a code of the tariff is one of waste and scrap of Chapters 72 to 81. None where the code is missing or too short to say."""
    code = re.sub(r"\D", "", str(hsn or ""))
    if not code:
        return None
    if len(code) >= 2 and not ("72" <= code[:2] <= "81"):
        return False
    if code.startswith(SCRAP_CODES):
        return True
    return None if any(h.startswith(code) for h in SCRAP_CODES) or code.startswith(MIXED_CODES) else False


def deducts_from(deducts_on: Optional[str]) -> date:
    return METAL_SCRAP_FROM if deducts_on == METAL_SCRAP else SECTION_51_FROM


def heads_on(liable_paise: int, *, inter_state: bool) -> dict[str, int]:
    """The tax on this much of the supply's value, to the nearest paisa: 2 per cent. integrated, or 1 per cent. each of central and State tax."""
    def of(bps: int) -> int:
        return (int(liable_paise) * bps + 5_000) // 10_000
    half = of(EACH_HALF_BPS)
    return {"igst_paise": of(INTEGRATED_BPS), "cgst_paise": 0, "sgst_paise": 0} if inter_state else {"igst_paise": 0, "cgst_paise": half, "sgst_paise": half}


def liable_value(lines: Iterable[Mapping[str, Any]], deducts_on: Optional[str]) -> tuple[int, bool]:
    """(the value of a bill's lines the section reaches, whether some of it rests on a code that does not say). A line that bears no GST is no taxable supply."""
    value, unsure = 0, False
    for ln in lines:
        if not int(ln.get("gst_rate_bps") or 0):
            continue
        if deducts_on == METAL_SCRAP:
            scrap = is_metal_scrap(ln.get("hsn_sac"))
            if scrap is False:
                continue
            unsure = unsure or scrap is None
        value += int(ln.get("taxable_amount_paise") or 0)
    return value, unsure


@dataclass(frozen=True)
class BillFacts:
    """What a supplier's bill says of itself for the section."""
    dated: str
    supplier_gstin: str
    place_of_supply: str
    liable_paise: int
    already_paise: int = 0
    unsure: bool = False

    @property
    def left_paise(self) -> int:
        return max(self.liable_paise - self.already_paise, 0)

    @property
    def over_the_limit_alone(self) -> bool:
        return self.liable_paise > CONTRACT_LIMIT_PAISE


def why_the_bill_is_outside(bill: BillFacts, *, deductor_state: str, deducts_on: Optional[str]) -> Optional[str]:
    """Why section 51 does not reach this bill, from what is on it, or None where a person has to say or the tax is due."""
    start = deducts_from(deducts_on)
    if bill.dated[:10] < start.isoformat():
        return f"It is before {day_text(start.isoformat())}, when this deduction began."
    if not bill.liable_paise:
        return "Nothing on it is metal scrap that bears GST." if deducts_on == METAL_SCRAP else "Nothing on it bears GST."
    if len(bill.supplier_gstin) != 15:
        return ("The supplier is not registered under GST, and only scrap bought from a registered person is within the section (Notification 25/2024)." if deducts_on == METAL_SCRAP
                else "The supplier has no GSTIN recorded, and Form GSTR-7 is a list by GSTIN. Record it on the supplier if they have one.")
    place = bill.place_of_supply[:2]
    if place and place == bill.supplier_gstin[:2] != deductor_state:
        return "The supplier and the place of supply are in one State and this registration is in another (the proviso to section 51(1))."
    return None


# ── FORM GSTR-7 ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Deducted:
    """One deduction, or an `amendment`: one that says again the whole of a row of an earlier month's return. `on`: the day it was made, 2026-09-14. `replaced_by`: the amendment that says
    this one again."""
    id: str
    on: str
    vendor_id: str
    gstin: str
    name: str
    number: str
    dated: str
    value_paise: int
    liable_paise: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    bill_id: Optional[str] = None
    amendment: bool = False
    replaced_by: Optional[str] = None

    @property
    def month(self) -> str:
        return self.on[:7]

    @property
    def tax_paise(self) -> int:
        return self.igst_paise + self.cgst_paise + self.sgst_paise


@dataclass(frozen=True)
class ReturnRow:
    """A row of Table 3 or, with `was`, of Table 4: what it is made of, and its figures."""
    of: tuple[Deducted, ...]
    by_invoice: bool
    was: Optional["ReturnRow"] = None

    @property
    def first(self) -> Deducted:
        return self.of[0]

    @property
    def liable_paise(self) -> int:
        return sum(d.liable_paise for d in self.of)

    @property
    def heads(self) -> dict[str, int]:
        return {h: sum(getattr(d, h) for d in self.of) for h in ("igst_paise", "cgst_paise", "sgst_paise")}

    @property
    def tax_paise(self) -> int:
        return sum(d.tax_paise for d in self.of)

    @property
    def replaced(self) -> bool:
        return self.first.replaced_by is not None

    def said(self) -> dict[str, Any]:
        d = self.first
        return {"ids": [x.id for x in self.of], "month": d.month, "vendor_id": d.vendor_id, "gstin": d.gstin, "name": d.name, "liable_paise": self.liable_paise, **self.heads,
                "tax_paise": self.tax_paise, **({"number": d.number, "dated": d.dated, "value_paise": d.value_paise} if self.by_invoice else {})}


def is_invoice_wise(month: str) -> bool:
    return month >= INVOICE_WISE_FROM.isoformat()[:7]


def _in_order(rows: Iterable[Deducted]) -> list[Deducted]:
    return sorted(rows, key=lambda d: (d.month, d.gstin, d.dated, d.number, d.on, d.id))


def table_3_rows(rows: Iterable[Deducted]) -> list[ReturnRow]:
    """What was deducted, as the rows of each month's Table 3: one for each supplier's invoice, or before September 2025 one for each supplier."""
    groups: dict[tuple[str, ...], list[Deducted]] = {}
    for d in _in_order(rows):
        if not d.amendment:
            groups.setdefault((d.month, d.gstin, d.number.upper()) if is_invoice_wise(d.month) else (d.month, d.gstin), []).append(d)
    return [ReturnRow(tuple(g), is_invoice_wise(g[0].month)) for g in groups.values()]


def table_4_rows(rows: Sequence[Deducted]) -> list[ReturnRow]:
    """Every row that says an earlier one again, with the one it replaces. The row it replaces may itself be an amendment, which carries the whole of its row."""
    replaced: dict[str, ReturnRow] = {str(r.first.replaced_by): r for r in table_3_rows(rows) if r.replaced}
    out: list[ReturnRow] = []
    for d in _in_order(d for d in rows if d.amendment):
        was = replaced.get(d.id)
        if was is None:
            continue
        row = ReturnRow((d,), was.by_invoice, was)
        if row.replaced:
            replaced[str(d.replaced_by)] = row
        out.append(row)
    return out


def what_stands(rows: Sequence[Deducted]) -> list[ReturnRow]:
    """The rows as they are today: each as it was last said."""
    return [r for r in (*table_3_rows(rows), *table_4_rows(rows)) if not r.replaced]


def tax_deducted_from_bills(rows: Sequence[Deducted]) -> list[tuple[str, str, int]]:
    """(bill, day, tax) of what stands today against each bill, for a rule that asks when a supplier was paid: tax deducted is money the supplier has had, in its own cash ledger. A row said
    again keeps the days the tax was first deducted on for as much of it as there still is, and counts what it adds from its own day."""
    def days(row: ReturnRow) -> list[tuple[str, int]]:
        if row.was is None:
            return sorted((d.on, d.tax_paise) for d in row.of)
        kept, left = [], row.tax_paise
        for day, tax in days(row.was):
            kept.append((day, min(tax, left)))
            left -= min(tax, left)
        return [*kept, (row.first.on, left)]
    out = []
    for row in what_stands(rows):
        bill = next((d.bill_id for d in row.of if d.bill_id), None)
        out += [(bill, day, tax) for day, tax in days(row) if bill and tax]
    return out


_NUMBER = re.compile(r"^[A-Za-z0-9/-]+$")


def what_the_portal_would_refuse(row: ReturnRow, month_end: date) -> list[str]:
    """What GSTN's own rules for Tables 3 and 4 say of this row (GSTR-7 manual, 5.12 and its notes; FAQ 15 and 21)."""
    said, d = [], row.first
    if row.by_invoice:
        if not _NUMBER.match(d.number):
            said.append(f"Invoice number {d.number or '(none)'}: the portal takes letters, digits, / and - only.")
        if d.dated[:10] > month_end.isoformat():
            said.append(f"Invoice {d.number} is dated {day_text(d.dated)}, after the month of this return.")
        if d.dated[:10] < GST_BEGAN.isoformat():
            said.append(f"Invoice {d.number} is dated before 1 July 2017, and the portal takes none.")
    if row.heads["cgst_paise"] != row.heads["sgst_paise"]:
        said.append(f"{d.number or d.gstin}: central tax and State tax must be equal.")
    if row.tax_paise > row.liable_paise:
        said.append(f"{d.number or d.gstin}: the tax ({rupee_text(row.tax_paise)}) is more than the amount it was deducted from ({rupee_text(row.liable_paise)}).")
    return said


@dataclass(frozen=True)
class LatePart:
    """Tax that should have been paid by `due`: the month's own, or what Table 4 adds to an earlier month's."""
    due: date
    tax_paise: int


def what_being_late_costs(*, due: date, on: date, parts: Sequence[LatePart], central_paise: int, month_start: date, state_code: str) -> dict[str, Any]:
    """Section 51(6) with 50(1): 18 per cent. a year on what was deducted, for the days it was late ("if tax liability is increased, then interest will only be levied on the increased tax
    amount", GSTN's GSTR-7 manual); and the late fee of section 47 as Notification 23/2024 leaves it, which is nothing for a month in which no central tax was deducted."""
    interest = sum(late_filing.interest_on_undeclared_tax(due_date=p.due, paid_on=on, tax_paise=p.tax_paise).interest_paise or 0 for p in parts if on > p.due and p.tax_paise > 0)
    days = max((on - due).days, 0)
    if not days:
        return {"days": 0, "interest_paise": interest, "fee_paise": 0, "said": []}
    fee = late_filing.late_fee(return_type="gstr7", financial_year=ist_fy_label(month_start.isoformat()), due_date=due, filed_on=on, is_nil_return=central_paise == 0,
                               tax_period_start=month_start, state_code=state_code)
    if isinstance(fee, dict):
        return {"days": days, "interest_paise": interest, "fee_paise": None, "said": [str(fee.get("reason") or "The late fee for this month is not held.")]}
    return {"days": days, "interest_paise": interest, "fee_paise": fee.fee_paise, "said": []}


#: The first month a return is owed for though nothing was deducted in it.
OWED_THOUGH_NIL_FROM = date(2024, 11, 1)

#: The first month the portal takes only in its order: "The sequential filing of GSTR-7 will be starting from the month of October 2024" (GSTN's GSTR-7 manual, C.6 note b).
IN_ORDER_FROM = "2024-10"


def is_owed_though_nil(month_start: date) -> bool:
    return month_start >= OWED_THOUGH_NIL_FROM
