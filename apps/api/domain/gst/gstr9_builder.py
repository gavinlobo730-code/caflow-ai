"""The annual return, consolidated from the year's own returns (GST-10).

CGST Act s.44 with Rule 80(1): every registered person other than the excluded
classes furnishes an annual return for each financial year. FORM GSTR-9 cannot
be filed until the year's GSTR-1s and GSTR-3Bs are furnished (GSTN's GSTR-9
FAQs), and the portal auto-populates it FROM THEM — the annual return consolidates what was
DECLARED, not what the books say. That is the shape this module takes.

WHERE EACH FIGURE COMES FROM, AND WHY
    Part II's headline rows and the whole of Part III come from the twelve
    stored GSTR-3B rows, in PAISE, because that is where the tax was declared
    and paid and because `gstr3b_returns` keeps every figure as an integer
    paise column (migration 036 with 234 and 339). Twelve rows for a year —
    proportional to the ANSWER, never to transaction volume (CLAUDE.md).

    WHICH ROW A DOCUMENT BELONGS ON, what an amendment counts for, whose year a
    document is and Tables 10 and 11 are `domain/gst/gstr9_outward.py`'s
    (POST-A-853, 26-12-2026).

    What GSTR-3B cannot split is Table 4's breakdown: B2C, B2B and deemed
    exports all ride inside Table 3.1(a), and exports on payment of tax and SEZ
    supplies inside 3.1(b) with those made without payment. Those
    come from the year's stored GSTR-1 PAYLOADS, whose sections are exactly
    that distinction. Table 17's HSN summary is the same — twelve monthly
    Table-12 sections, totalled.

    ⚠️ A GSTR-1 payload holds 2-decimal RUPEES (the GSTN JSON does), so every
    figure read out of one is converted back through `Decimal(str(value))`
    rather than `value * 100`. `str()` of a float is the shortest form that
    round-trips, so a 2-dp rupee figure converts to paise exactly; multiplying
    a float by 100 does not, and twelve months of accumulated error would show
    up as a return that does not foot.

WHAT IS REFUSED, AND NAMED
    Six things, each because the answer is not in these books rather than
    because the arithmetic is hard. Every one reaches the response as a
    sentence in `gaps`, and none is silently nil — a nil on an annual return
    is a positive declaration that nothing was owed.

      * Table 6B's three-way split (inputs / capital goods / input services).
        No column on a purchase bill or its lines records which of the three a
        supply was, and the distinction is a judgement about USE. It is the
        CA's input, and the table says so rather than putting the whole figure
        on one row.
      * Table 6C against 6D where a month's kept GSTR-3B does not say whose
        reverse charge it was: one kept before the working carried it, or a
        supplier whose registration nobody recorded. The CA can state both.
      * Rule 39 (7B) — ISD credit is not modelled anywhere in this product.
      * TRAN-I and TRAN-II (6K, 6L, 7F, 7G) — transitional credit carried in
        from the pre-GST regime in 2017. Not modelled, and no client of this
        product has one it did not already declare years ago.
      * Table 8C — input tax credit on this year's inward supplies availed in
        the NEXT financial year up to the specified period. It is a fact about
        a year this return cannot see.
      * A month whose return was FILED but whose payload this product never
        held — the CA prepared it elsewhere and recorded the ARN here. Its tax
        is in the 3B row and its Table 4 breakdown is not, so the breakdown
        says which months it could not read.

    THE FORM FROM FY 2024-25 IS NOTIFICATION 13/2025-CENTRAL TAX'S (POST-A-630),
    read from its stored text (docs/compliance/sources/gst-notifications/
    13-2025-central-tax.txt) beside GSTN's GSTR-9 offline utility v2.2, whose
    statutory macros are stored under docs/compliance/sources/gst-offline-
    utilities/gstr9/. For that year onwards: 6A splits into 6A1 (credit of the
    PRECEDING year availed in this year's April to October returns) and 6A2
    (this year's own, 6A less 6A1); 6B holds only credit availed for the first
    time, a reclaim going to 6H alone; 6J is 6A2 against rows B to H; 6M is
    credit through ITC-01, ITC-02 and ITC-02A; 7A1 is Rule 37A and 7A2 is Rule
    38; 8B is 6B alone; 8H is import IGST availed IN the year and 8H1 the part
    availed in the next; 8I is G less (H + H1); Table 9 splits what was paid by
    head and Table 14 gains a Difference column; Part V (10 to 14) is the next
    year's April to October returns filed up to 30 November. A year before
    2024-25 keeps the earlier layout, read on 22-12-2026 in the same utility,
    which carries both (POST-A-759): its old labels put 6J at "Difference (I -
    A) above" and 8B at "ITC as per sum total of 6(B) and 6(H) above", and its
    export places the rows of Tables 6, 7 and 8 without 6A1, 6A2, 7A1, 7A2 and
    8H1. The form as it was notified for those years is not itself stored.

NOTHING IS FILED, AND NOTHING IS POSTED. This builds a working for a CA to
check against the portal's own auto-population.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Mapping, Optional
from domain.gst import gstr9_outward as outward
from domain.gst.gstr1_builder import table_12_rows
from domain.gst.gstr9_outward import _NUMERIC, INV_TYP_ROW, add as _add, blank as _blank, paise_of  # noqa: F401 - the last two and INV_TYP_ROW are read here too
from domain.gst.late_filing import LateFee
from domain.gst.money import paise_to_rupees_whole
from domain.money_sentence import rupee_text

@dataclass
class MonthlyReturn:
    """One month of the financial year, as this product holds it."""
    period: str                      # MMYYYY
    gstr1_status: Optional[str] = None
    gstr3b_status: Optional[str] = None
    #: The stored GSTN JSON of the month's GSTR-1, where this product built it.
    gstr1_payload: Optional[dict] = None
    #: The month's GSTR-3B row, whose money columns are integer paise.
    gstr3b_row: Optional[dict] = None
    #: Why no return of its own is owed for the month, or None where one is: the second and third months of a quarterly filer's quarter, which its one
    #: return covers (kept under the quarter's first month), and a month the registration was not in force.
    not_due: Optional[str] = None

    @property
    def gstr1_filed(self) -> bool:
        return self.gstr1_status == "submitted"

    @property
    def gstr3b_filed(self) -> bool:
        return self.gstr3b_status == "submitted"


@dataclass
class LaterReturn:
    """One GSTR-1 of the NEXT financial year, for Tables 10 and 11 (POST-A-853)."""
    period: str                      # MMYYYY
    status: Optional[str] = None
    payload: Optional[dict] = None
    #: The day it was filed, as the CA stated it, or None where nobody did.
    filed_on: Optional[date] = None
    #: Recorded here after 30 November with no filing date stated, so whether it was filed in time is not known.
    day_not_known: bool = False

    @property
    def filed(self) -> bool:
        return self.status == "submitted"


@dataclass
class Reversal:
    """One row of `itc_reversal_register` — the per-GROUND split Table 7 wants
    and GSTR-3B's own Table 4(B) does not carry."""
    reason_code: str
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    cess_paise: int = 0


@dataclass
class AnnualInputs:
    """What the CA supplies because the books cannot.

    Each is Optional and None means NOT STATED, which is reported as a gap —
    never defaulted to zero. A zero on Table 6B(1) is a declaration that no
    credit was taken on inputs all year.
    """
    itc_inputs: Optional[dict[str, int]] = None
    itc_capital_goods: Optional[dict[str, int]] = None
    itc_input_services: Optional[dict[str, int]] = None
    #: Table 8C — credit of this FY availed in the next one.
    itc_availed_next_fy: Optional[dict[str, int]] = None
    #: Table 6A1 (FY 2024-25 onwards) — credit of the PRECEDING year availed in this year's April to October GSTR-3Bs filed by
    #: 30 November, inside 6A. A fact about which year each credit belongs to, which the monthly returns do not carry.
    itc_of_preceding_fy: Optional[dict[str, int]] = None
    #: Table 8H1 (FY 2024-25 onwards) — IGST on this year's imports of goods availed in the next financial year.
    igst_imports_availed_next_fy: Optional[dict[str, int]] = None
    #: Tables 6C and 6D by use (POST-B-103), as 6B's three parts are.
    rcm_unregistered_inputs: Optional[dict[str, int]] = None
    rcm_unregistered_capital_goods: Optional[dict[str, int]] = None
    rcm_unregistered_input_services: Optional[dict[str, int]] = None
    rcm_registered_inputs: Optional[dict[str, int]] = None
    rcm_registered_capital_goods: Optional[dict[str, int]] = None
    rcm_registered_input_services: Optional[dict[str, int]] = None
    #: Part V (POST-A-853) — this year's credit reversed (Table 12) and availed (Table 13) in the next year's returns filed by 30 November, and what was
    #: paid of the differential tax on Tables 10 and 11 (Table 14).
    itc_reversed_next_fy: Optional[dict[str, int]] = None
    itc_of_year_availed_next_fy: Optional[dict[str, int]] = None
    differential_tax_paid: Optional[dict[str, int]] = None
    #: Table 19 (POST-B-110) — the section 47(2) fee paid with this return, central and State tax, as the CA's payment says.
    late_fee_paid: Optional[dict[str, int]] = None


#: The first year Notification 13/2025-Central Tax's form applies to (its instructions say "for FY 2024-25 onwards").
FORM_13_2025_FROM_FY = "2024-25"


def _from_13_2025(financial_year: str) -> bool:
    """Whether the year is filed on the form Notification 13/2025-Central Tax amended."""
    return str(financial_year)[:4] >= FORM_13_2025_FROM_FY[:4]


@dataclass
class Row:
    """One row of the annual return: a label, a taxable value and four heads."""
    code: str
    label: str
    txval: int = 0
    iamt: int = 0
    camt: int = 0
    samt: int = 0
    csamt: int = 0
    #: Set where the figure could not be derived. A row with a note is NOT a
    #: declaration of nil.
    note: Optional[str] = None

    def as_dict(self) -> dict:
        d = {"code": self.code, "label": self.label, "txval_paise": self.txval,
             "igst_paise": self.iamt, "cgst_paise": self.camt,
             "sgst_paise": self.samt, "cess_paise": self.csamt}
        if self.note:
            d["note"] = self.note
        return d


def _row(code: str, label: str, figures: Mapping[str, int], note: Optional[str] = None) -> Row:
    """A row whose value and four heads are the five figures of one total."""
    return Row(code, label, txval=figures.get("txval", 0), iamt=figures.get("iamt", 0), camt=figures.get("camt", 0),
               samt=figures.get("samt", 0), csamt=figures.get("csamt", 0), note=note)


@dataclass
class GSTR9:
    financial_year: str
    gstin: str
    tables: dict[str, list[Row]] = field(default_factory=dict)
    hsn: list[dict] = field(default_factory=list)
    months: list[dict] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    #: True only when every month of the year has BOTH returns filed. The
    #: portal opens GSTR-9 on exactly that condition, and a consolidation of
    #: eleven months presented as twelve is a wrong return.
    is_complete: bool = False

    def as_dict(self) -> dict:
        return {
            "financial_year": self.financial_year,
            "gstin": self.gstin,
            "tables": {k: [r.as_dict() for r in v] for k, v in self.tables.items()},
            "hsn": self.hsn,
            "months": self.months,
            "gaps": self.gaps,
            "is_complete": self.is_complete,
            "ca_review_required": True,   # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        }


# ── Reading a stored GSTR-3B ────────────────────────────────────────────────
#
# NOT from `gstr3b_returns`' own per-head paise columns. Migration 036 declared
# them and the save path has never written one — `save_gstr3b` stores
# `tax_liability_paise`, `itc_claimed_paise`, `net_tax_paise`,
# `rcm_cash_paise`, `cash_payable_paise` and the two JSON blobs, and every
# other column keeps its DEFAULT 0. Reading them would give a confident nil for
# every month of every client, which is the worst possible answer on an annual
# return.
#
# So the figures come from `payload_json`, which is the GSTN JSON this product
# built and the CA filed. It holds WHOLE RUPEES (GSTR-3B does not take paise —
# CGST Act s.170, and `domain/gst/money.paise_to_rupees_whole`), so converting
# back is exact and is not a precision loss: the annual return consolidates
# what was DECLARED, and what was declared was those rupees.


def _sup(payload: Optional[dict], block: str) -> dict[str, int]:
    """One `sup_details` block of a stored GSTR-3B, in paise."""
    d = ((payload or {}).get("sup_details") or {}).get(block) or {}
    return {"txval": paise_of(d.get("txval")),
            "iamt": paise_of(d.get("iamt")),
            "camt": paise_of(d.get("camt")),
            "samt": paise_of(d.get("samt")),
            "csamt": paise_of(d.get("csamt"))}


def _itc_avl(payload: Optional[dict], ty: str) -> dict[str, int]:
    """One row of Table 4(A) — IMPG, IMPS, ISRC, ISD or OTH — in paise.

    These five are `gstr3b_computer.itc_avl_rows()`'s own output, and each maps
    onto exactly one row of GSTR-9 Table 6: import of goods to 6E, import of
    services to 6F, domestic reverse charge to 6C+6D, ISD to 6G, and "all other
    ITC" to 6B with 6H.
    """
    for row in ((payload or {}).get("itc_elg") or {}).get("itc_avl") or []:
        if str((row or {}).get("ty") or "").upper() == ty:
            return {"txval": 0,
                    "iamt": paise_of(row.get("iamt")),
                    "camt": paise_of(row.get("camt")),
                    "samt": paise_of(row.get("samt")),
                    "csamt": paise_of(row.get("csamt"))}
    return _blank()


# ── Part II: the outward side ───────────────────────────────────────────────

#: What 4G1 and 5C1 rest on (POST-B-094): GSTR-1 Tables 15 and 14(b), which the product fills from what each invoice says of an operator.
_OPERATOR_NIL = ("Nil because no GSTR-1 of the year carries a supply through an e-commerce operator who pays the tax (CGST Act s.9(5)). A return built here "
                 "before the invoice could say so would not show one: if there were any, enter them on the portal and take them off the rows above.")
_AS_OPERATOR_NOTE = ("From GSTR-1 Table 15, which holds the invoices and no credit or debit note on them. If the year had notes on these supplies, enter their "
                     "effect on the portal.")


def _operator_row(code: str, label: str, figures: dict[str, int]) -> Row:
    if not any(figures.values()):
        return Row(code, label, note=_OPERATOR_NIL)
    return _row(code, label, figures, note=_AS_OPERATOR_NOTE if code == "4G1" else None)


def _named(items: list[str], at_most: int = 8) -> str:
    """The documents a sentence is about, without a list of hundreds."""
    said = [i or "one with no number" for i in items]
    return ", ".join(said[:at_most]) + (f" and {len(said) - at_most} more" if len(said) > at_most else "")


def _signed(parts: list[tuple[int, Row]]) -> dict[str, int]:
    out = _blank()
    for sign, r in parts:
        _add(out, {"txval": r.txval, "iamt": r.iamt, "camt": r.camt, "samt": r.samt, "csamt": r.csamt}, sign)
    return out


def _table_4_and_5(financial_year: str, months: list[MonthlyReturn], declared: outward.Outward, gaps: list[str]
                   ) -> tuple[list[Row], list[Row]]:
    """Tables 4 and 5 — supplies on which tax IS and IS NOT payable.

    The document rows are `gstr9_outward`'s, read from the GSTR-1 payloads (B2C, B2B and deemed export are one line in GSTR-3B, Table 3.1(a), and exports
    and SEZ another, 3.1(b)); the reverse-charge INWARD supplies and the nil, exempt and non-GST ones come from the 3B rows, where they are already the
    figure that was declared.
    """
    advances, inward, exempt, non_gst = _blank(), _blank(), _blank(), _blank()
    unread: list[str] = []
    for m in months:
        payload = m.gstr1_payload or {}
        if m.gstr1_filed and not payload:
            unread.append(m.period)

        # 4F — advances taxed on receipt with no invoice yet issued. GSTR-1 Table 11A is where they are declared (s.13(2): for SERVICES the time of supply
        # is the earlier of invoice or payment, and Notification 66/2017-Central Tax removed the charge for goods), less 11B where a later invoice
        # consumed one.
        for section, sign in (("at", 1), ("txpd", -1)):
            for at in payload.get(section) or []:
                for it in at.get("itms") or []:
                    _add(advances, {**outward.figures_of(it), "txval": paise_of(it.get("ad_amt") or at.get("ad_amt"))}, sign)

        # From the month's stored GSTR-3B payload, in paise.
        b3 = (m.gstr3b_row or {}).get("payload_json") or {}
        _add(inward, _sup(b3, "isup_rev"))
        _add(exempt, {"txval": _sup(b3, "osup_nil_exmp")["txval"]})
        _add(non_gst, {"txval": _sup(b3, "osup_nongst")["txval"]})

    if unread:
        gaps.append(
            f"{len(unread)} month(s) of this year were filed but this product "
            f"does not hold their GSTR-1 — {', '.join(unread)}. Their tax is in "
            f"the annual totals (it comes from the GSTR-3B rows), and their "
            f"Table 4 breakdown between B2C, B2B, exports, SEZ and deemed "
            f"exports is NOT: those rows are short by whatever those months "
            f"declared.")
    _name_what_was_left_out(declared, gaps)

    def of(code: str, label: str, note: Optional[str] = None) -> Row:
        return _row(code, label, declared.rows.get(code, _blank()), note=note)

    with_operator = financial_year >= outward.OPERATOR_ROWS_FROM_FY
    as_operator = declared.rows.get("4G1", _blank()) if with_operator else _blank()
    supplies = [
        of("4A", "Supplies to unregistered persons (B2C), net of their credit and debit notes and amendments"),
        of("4B", "Supplies to registered persons (B2B), other than on reverse charge"),
        of("4C", "Zero-rated supply (export) on payment of tax"),
        of("4D", "Supply to SEZ on payment of tax"),
        of("4E", "Deemed exports"),
        _row("4F", "Advances on which tax has been paid but invoice not issued", advances),
        _row("4G", "Inward supplies on which tax is payable on reverse charge", inward),
        *([_operator_row("4G1", "Supplies on which the e-commerce operator pays the tax under section 9(5) (operator to report)", as_operator)]
          if with_operator else []),
    ]
    adjustments = [
        (-1, of("4I", "Credit notes issued in respect of 4B to 4E")),
        (1, of("4J", "Debit notes issued in respect of 4B to 4E")),
        (1, of("4K", "Supplies and tax declared through amendments (what each amendment added)")),
        (-1, of("4L", "Supplies and tax reduced through amendments (what each amendment took off)")),
    ]
    gross, net = _signed([(1, r) for r in supplies]), _signed(adjustments)
    taxed = dict(gross)
    _add(taxed, net)
    table_4 = [*supplies, _row("4H", f"Sub-total (A to {'G1' if with_operator else 'G'} above)", gross), *(r for _sign, r in adjustments),
               _row("4M", "Sub-total (I to L above)", net),
               _row("4N", "Supplies and advances on which tax is to be paid (H + M above)", taxed)]

    supplies = [
        of("5A", "Zero-rated supply (export) without payment of tax"),
        of("5B", "Supply to SEZ without payment of tax"),
        of("5C", "Supplies on which the recipient pays the tax on reverse charge"),
        *([_operator_row("5C1", "Supplies on which the e-commerce operator pays the tax under section 9(5) (supplier to report)",
                         declared.rows.get("5C1", _blank()))]
          if with_operator else []),
        _row("5D", "Exempted and nil rated", exempt),
        _row("5F", "Non-GST supply", non_gst),
    ]
    adjustments = [
        (-1, of("5H", "Credit notes issued in respect of 5A to 5F")),
        (1, of("5I", "Debit notes issued in respect of 5A to 5F")),
        (1, of("5J", "Supplies declared through amendments (what each amendment added)")),
        (-1, of("5K", "Supplies reduced through amendments (what each amendment took off)")),
    ]
    gross, net = _signed([(1, r) for r in supplies]), _signed(adjustments)
    untaxed = dict(gross)
    _add(untaxed, net)
    operator = " - 4G1" if with_operator else ""
    # 5N is "(4N + 5M - 4G above)" on the form (the label Notification 12/2024-Central Tax quotes and GSTN's GSTR-9 offline
    # utility prints; read 24-12-2026, POST-A-732). Until then this added 5M to 4H, which left the reverse-charge INWARD supplies
    # of 4G in the client's turnover and ignored the credit and debit notes of 4I and 4J. GSTR-9C's 5Q reads this row.
    table_5 = [*supplies, _row("5G", "Sub-total (A to F above)", gross), *(r for _sign, r in adjustments),
               _row("5L", "Sub-total (H to K above)", net),
               _row("5M", "Turnover on which tax is not to be paid (G + L above)", untaxed),
               Row("5N", f"Total turnover (including advances) (4N + 5M - 4G{operator} above)", 
                   txval=taxed["txval"] + untaxed["txval"] - inward["txval"] - as_operator["txval"],
                   note="Taxable value only: 5N is a turnover figure, not a tax one.")]
    return table_4, table_5


def _name_what_was_left_out(declared: outward.Outward, gaps: list[str]) -> None:
    """What Tables 4 and 5 do not hold, or hold on a reading, each with the documents it is about."""
    if declared.earlier_year:
        gaps.append(
            f"This year's GSTR-1s also declared {len(declared.earlier_year)} entry or entries for an earlier year's supplies: {_named(declared.earlier_year)}. "
            "The form keeps an earlier year's values out of Tables 4 to 7 (instruction 2A, Notification 79/2020-Central Tax), so they are not in Tables 4 "
            "and 5. They belong to the earlier year's own annual return, in its Tables 10 and 11, if they were declared by that year's 30 November. This "
            "year's GSTR-3Bs carry their tax, so Table 9 differs from Table 4 by it.")
    if declared.unmatched:
        gaps.append(
            f"{len(declared.unmatched)} amendment(s) this year correct an entry this product does not hold: {_named(declared.unmatched)}. An amendment counts "
            "by what it changed, which cannot be worked out without the entry it replaced, so 4A, 4K, 4L, 5J and 5K leave them out. Add the difference "
            "yourself.")
    if declared.unlinked:
        gaps.append(
            f"{len(declared.unlinked)} credit or debit note(s) do not name the invoice they correct: {_named(declared.unlinked)}. They are counted as this "
            "year's. If the supply was made in an earlier year, take them off.")
    if declared.kind_not_said:
        gaps.append(
            f"{len(declared.kind_not_said)} note(s) to registered customers carry no tax, and the return they were kept in does not say what kind of supply "
            f"they were on: {_named(declared.kind_not_said)}. They are in 4I and 4J. A note on a supply to an SEZ without payment of tax belongs in 5H or 5I.")


# ── Part V: the next year's returns ─────────────────────────────────────────

def _limit(financial_year: str) -> date:
    """30 November after the year (CGST Act s.37(3) and s.39(9)), the day up to which the next year's returns are read."""
    return date(int(str(financial_year)[:4]) + 1, 11, 30)


def _after_the_limit(financial_year: str, r: LaterReturn) -> bool:
    return r.filed_on is not None and r.filed_on > _limit(financial_year)


def _tables_10_to_13(financial_year: str, declared: outward.Outward, later: Optional[list[LaterReturn]], inputs: AnnualInputs, gaps: list[str],
                     quarterly: bool) -> list[Row]:
    """Tables 10 to 13: this year's transactions declared in the next year's returns."""
    following = int(str(financial_year)[:4]) + 1
    last = "October" if financial_year >= outward.PART_V_TO_OCTOBER_FROM_FY else "September"
    window = f"the April to {last} {following} GSTR-1s filed up to 30 November {following}"
    note: Optional[str] = None
    if later is None:
        note = f"Not worked out: it reads {window}, which were not looked at."
        gaps.append(f"Tables 10 and 11 (this year's supplies declared or reduced in the next year's returns) read {window}, which were not looked at.")
    else:
        missing = [r.period for r in later if not r.filed]
        late = [r.period for r in later if r.filed and _after_the_limit(financial_year, r)]
        unread = [r.period for r in later if r.filed and not r.payload and r.period not in late]
        said = []
        if missing:
            said.append(f"not filed yet, or not recorded here: {', '.join(missing)}")
        if unread:
            said.append(f"filed, and not held in this product: {', '.join(unread)}")
        if said:
            note = f"Short by whatever these declare: {'; '.join(said)}."
            gaps.append(f"Tables 10 and 11 (this year's supplies declared or reduced in the next year's returns) read {window}. {note}")
        if late:
            gaps.append(f"The GSTR-1 of {', '.join(late)} was filed after 30 November {following}, so Tables 10 and 11 leave it out (Part V reads the returns "
                        "filed up to that day).")
        unsure = [r.period for r in later if r.filed and r.day_not_known]
        if unsure:
            gaps.append(f"The GSTR-1 of {', '.join(unsure)} was recorded here after 30 November {following} with no filing date, and Tables 10 and 11 count "
                        "it. If it was filed after that day, take what it declared for this year off them.")
        if quarterly:
            gaps.append(f"This registration files quarterly. What it sent for {last} {following} through the invoice furnishing facility counts in Tables 10 "
                        "and 11 too, and this product keeps no record of it: add anything it carried for this year.")
    if financial_year < outward.PART_V_TO_OCTOBER_FROM_FY:
        gaps.append("For this year Part V stops at the day the annual return was filed if that was earlier. Leave out anything the next year's returns "
                    "declared after that day.")
    if declared.unmatched_later:
        gaps.append(f"{len(declared.unmatched_later)} amendment(s) in the next year's returns correct an entry of this year that this product does not hold: "
                    f"{_named(declared.unmatched_later)}. Tables 10 and 11 leave them out, as their difference cannot be worked out.")
    if declared.unlinked_later:
        gaps.append(f"{len(declared.unlinked_later)} credit or debit note(s) in the next year's returns do not name the invoice they correct: "
                    f"{_named(declared.unlinked_later)}. Any that is on a supply of this year belongs in Tables 10 and 11.")
    for code, value in declared.later_without_tax.items():
        if value:
            gaps.append(f"Table {code} includes {rupee_text(value)} of supplies this client pays no tax on (exports and SEZ supplies without payment, or reverse "
                        "charge). The form has one row for both kinds.")

    def stated(code: str, label: str, figure: Optional[dict[str, int]]) -> Row:
        if figure is not None:
            return _row(code, label, _heads(figure))
        return Row(code, label, note=("Not stated. The next year's GSTR-3Bs do not say which year their credit belongs to." + (
            " The form leaves this row optional for this year." if financial_year < FORM_13_2025_FROM_FY else "")))

    return [
        _row("10", "Supplies and tax declared through amendments in the next year (net of debit notes)", declared.rows.get("10", _blank()), note=note),
        _row("11", "Supplies and tax reduced through amendments in the next year (net of credit notes)", declared.rows.get("11", _blank()), note=note),
        stated("12", "This year's input tax credit reversed in the next year", inputs.itc_reversed_next_fy),
        stated("13", "This year's input tax credit availed in the next year", inputs.itc_of_year_availed_next_fy),
    ]


def _table_14(table_10: list[Row], inputs: AnnualInputs, gaps: list[str], new_form: bool) -> list[Row]:
    """Table 14: the differential tax on Tables 10 and 11, payable and paid, with the Difference column from FY 2024-25 (13/2025-Central Tax)."""
    ten, eleven = table_10[0], table_10[1]
    payable = _signed([(1, ten), (-1, eleven)])
    payable["txval"] = 0
    rows = [_row("14 (payable)", "Differential tax payable on Tables 10 and 11 (10 less 11)", payable,
                note="Tables 10 and 11 are not complete, so this is not either." if ten.note else None)]
    if inputs.differential_tax_paid is not None:
        paid = _heads(inputs.differential_tax_paid)
        rows.append(_row("14 (paid)", "Differential tax paid", paid))
        if new_form:
            rows.append(_row("14 (difference)", "Difference", {k: payable[k] - paid[k] for k in payable}))
    elif any(payable.values()):
        rows.append(Row("14 (paid)", "Differential tax paid", note="Not stated."))
        gaps.append("Tables 10 and 11 carry tax, and what was paid of it in the next year's returns (Table 14) is not stated. Its interest, if any was paid, "
                    "goes on the portal's own row.")
    return rows


# ── Part III: the credit side ───────────────────────────────────────────────

def _heads(d: Optional[dict[str, int]]) -> dict[str, int]:
    d = d or {}
    return {"txval": 0,
            "iamt": int(d.get("igst_paise") or 0),
            "camt": int(d.get("cgst_paise") or 0),
            "samt": int(d.get("sgst_paise") or 0),
            "csamt": int(d.get("cess_paise") or 0)}


def _reclaimed(months: list[MonthlyReturn]) -> dict[str, int]:
    """Credit reversed earlier and reclaimed this year: GSTR-3B Table 4(D)(1), the first row of `itc_inelg`."""
    reclaim = _blank()
    for m in months:
        b3 = (m.gstr3b_row or {}).get("payload_json") or {}
        for row in ((b3.get("itc_elg") or {}).get("itc_inelg") or [])[:1]:
            _add(reclaim, {"txval": 0,
                           "iamt": paise_of(row.get("iamt")),
                           "camt": paise_of(row.get("camt")),
                           "samt": paise_of(row.get("samt")),
                           "csamt": paise_of(row.get("csamt"))})
    return reclaim


def _first_time_credit(other: dict[str, int], reclaim: dict[str, int], gaps: list[str]) -> dict[str, int]:
    """6B holds credit availed for the first time and a reclaim is declared in 6H alone. GSTR-3B carries the reclaim inside
    4(A)(5) and discloses it in 4(D)(1) (Circular 170/02/2022-GST), so the first-time credit is 4(A)(5) less 4(D)(1).

    From FY 2024-25 that is Notification 13/2025-Central Tax's instruction to 6B and 6H. BEFORE it the form said the same in
    other words, read 24-12-2026 (POST-A-732): 6H's label was "Amount of ITC reclaimed (other than B above) under the
    provisions of the Act" (GSTN's GSTR-9 offline utility), 6B's instruction ended "separately under 6(H) below" (quoted by
    13/2025), and GSTN's advisory of 9 December 2024 says "information declared in Table 6H is exclusive of Table 6B.
    Therefore, information of such input tax credit is to be declared in one of the rows only". Until then an earlier year
    kept the reclaim in 6B AND showed it in 6H, so 8B, their sum, counted it twice."""
    first = {k: other[k] - reclaim[k] for k in other}
    if any(v < 0 for v in first.values()):
        gaps.append(
            "In at least one head the reclaim the year's GSTR-3Bs disclose in Table 4(D)(1) is more than the credit in "
            "Table 4(A)(5), which should include it (Circular 170/02/2022-GST), so 6B (first-time credit, 4(A)(5) less "
            "4(D)(1)) comes out below nil. Check those returns before filing.")
    return first


_SIX_A1 = ("ITC of the preceding financial year availed in this year's GSTR-3B (April to October, filed by 30 November), "
           "included in 6A, other than credit reclaimed under rule 37 or rule 37A")
_SIX_A2 = "Net ITC of the financial year availed through GSTR-3B (6A less 6A1)"


def _row_of(code: str, label: str, heads: dict[str, int]) -> Row:
    """A row from a dict of the four heads (and a taxable value), each field named so the type checker can follow it."""
    return Row(code, label, txval=heads.get("txval", 0), iamt=heads.get("iamt", 0), camt=heads.get("camt", 0),
               samt=heads.get("samt", 0), csamt=heads.get("csamt", 0))


def _six_a_split(rows: list[Row], total: dict[str, int], inputs: AnnualInputs,
                 gaps: list[str]) -> Optional[dict[str, int]]:
    """6A1 and 6A2 (FY 2024-25 onwards): the preceding year's credit, which is the CA's figure, and this year's own, 6A less
    6A1. Answers this year's own credit, or None when 6A1 is not stated."""
    if inputs.itc_of_preceding_fy is None:
        rows.append(Row("6A1", _SIX_A1, note=(
            "Not derived: the monthly GSTR-3B does not say which year a credit belongs to. State it before filing.")))
        rows.append(Row("6A2", _SIX_A2, note="Follows 6A1, which is not stated."))
        gaps.append(
            "Table 6A1 (credit of the preceding financial year availed in this year's April to October returns) is not "
            "derived, so 6A2, this year's own credit, is not either: the monthly GSTR-3B does not say which year a credit "
            "belongs to (Notification 13/2025-Central Tax, from FY 2024-25).")
        return None
    prior = _heads(inputs.itc_of_preceding_fy)
    rows.append(_row_of("6A1", _SIX_A1, prior))
    own_year = {k: total[k] - prior[k] for k in total}
    rows.append(_row_of("6A2", _SIX_A2, own_year))
    return own_year


def _new_form_6h_to_6m(rows: list[Row], reclaim: dict[str, int], own_year: Optional[dict[str, int]]) -> None:
    """6H, 6I, 6J and 6M on Notification 13/2025-Central Tax's form."""
    # 13/2025 omits "(other than B above)" from 6H's label, and the utility prints the new one.
    rows.append(_row(
        "6H", "Amount of ITC reclaimed under the provisions of the Act", reclaim,
        note=("From FY 2024-25 a reclaim is declared here only, and 6B holds the credit availed for the first time "
              "(Notification 13/2025-Central Tax).")))
    sub_total = _blank()
    for code in ("6B", "6C+6D", "6E", "6F", "6H"):
        r = next(x for x in rows if x.code == code)
        _add(sub_total, {"txval": 0, "iamt": r.iamt, "camt": r.camt, "samt": r.samt, "csamt": r.csamt})
    rows.append(_row("6I", "Sub-total (B to H above)", sub_total,
                    note="6G (ISD) is not modelled, so it adds nothing here."))
    # The form's 6J is "Difference (I-A2 above)" (13/2025; the utility prints "Difference (I – A2 above)"). This was 6A2 less I
    # until 24-12-2026 (POST-A-732), the same size with the opposite sign.
    if own_year is None:
        rows.append(Row("6J", "Difference (I less 6A2 above)", note="Follows 6A2, which is not stated."))
    else:
        rows.append(_row("6J", "Difference (I less 6A2 above)",
                        {k: sub_total[k] - own_year[k] for k in sub_total},
                        note="Ideally nil (Notification 13/2025-Central Tax, instruction to 6J)."))
    rows.append(Row("6M", "ITC availed through ITC-01, ITC-02 and ITC-02A (other than GSTR-3B and TRAN forms)", note=(
        "Not modelled: no ITC-01, ITC-02 or ITC-02A is recorded in this product, so the row is left blank rather than "
        "declared nil.")))


_RCM_ROWS = (("6C", "unregistered", "Reverse charge on supplies received from unregistered persons"),
             ("6D", "registered", "Reverse charge on supplies received from registered persons"))
_RCM_PARTS = (("inputs", "inputs"), ("capital_goods", "capital goods"), ("input_services", "input services"))
_AMOUNTS = (("igst", "iamt"), ("cgst", "camt"), ("sgst", "samt"), ("cess", "csamt"))


def _unregistered_part(m: MonthlyReturn, credit: dict[str, int]) -> Optional[dict[str, int]]:
    """The part of a month's Table 4(A)(3) credit that was from unregistered suppliers, in the whole rupees the return declared; None where
    the return was kept before it said so, a supplier's registration was not recorded, or its two parts are not the row's figure."""
    kept = ((m.gstr3b_row or {}).get("summary_json") or {}).get("reverse_charge_by_supplier")
    if not isinstance(kept, dict) or any((kept.get("unrecorded") or {}).values()):
        return None
    out = _blank()
    for head, amt in _AMOUNTS:
        own, whole = (int((kept.get("unregistered") or {}).get(head) or 0), sum(int((kept.get(k) or {}).get(head) or 0) for k in ("unregistered", "registered")))
        if paise_to_rupees_whole(whole) * 100 != credit[amt]:
            return None
        out[amt] = paise_to_rupees_whole(own) * 100
    return out


def _reverse_charge_rows(months: list[MonthlyReturn], credit: dict[str, int], inputs: AnnualInputs, gaps: list[str]) -> list[Row]:
    """6C (from unregistered suppliers) and 6D (from registered ones), each with its three parts by USE, which are the CA's (POST-B-103).

    The filed GSTR-3B holds one figure for both. Each month's kept working says how much of it was from unregistered suppliers, so 6C is
    those added up and 6D is the rest. Where a month's working does not say, the CA's own parts give both rows, or neither has a figure."""
    rows = [_row_of("6C+6D", "Inward supplies on which tax is paid on reverse charge (total)", credit)]
    if not any(credit.values()):
        return rows
    unregistered, silent = _blank(), []
    for m in months:
        cell = _itc_avl((m.gstr3b_row or {}).get("payload_json"), "ISRC")
        if not any(cell.values()):
            continue
        part = _unregistered_part(m, cell)
        if part is None:
            silent.append(m.period)
        else:
            _add(unregistered, part)
    given = {"6C": unregistered, "6D": {k: credit[k] - unregistered[k] for k in credit}} if not silent else {}
    both, unstated = _blank(), False
    for code, who, label in _RCM_ROWS:
        parts = [(i, word, getattr(inputs, f"rcm_{who}_{key}")) for i, (key, word) in enumerate(_RCM_PARTS, start=1)]
        stated = [p for _i, _w, p in parts if p is not None]
        added = _blank()
        for p in stated:
            _add(added, _heads(p))
        _add(both, added)
        unstated = unstated or len(stated) < len(parts)
        if code in given:
            rows.append(_row_of(code, label, given[code]))
            if len(stated) == len(parts) and any(added[k] != given[code][k] for k in added):
                gaps.append(f"The three parts of Table {code} do not add up to the credit from {who} suppliers in the year's returns.")
        elif stated:
            rows.append(_row_of(code, label, added))
        else:
            rows.append(Row(code, label, note="Not split: see what this working does not answer. State its parts, or leave the row for the portal."))
        for i, word, p in parts:
            rows.append(Row(f"{code}({i})", f"— {word}", note="A judgement about use, which nothing here records.") if p is None
                        else _row_of(f"{code}({i})", f"— {word}", _heads(p)))
    if silent:
        gaps.append(
            f"Tables 6C and 6D split the reverse-charge credit between unregistered and registered suppliers. The GSTR-3B of {', '.join(silent)} "
            "was kept without that split, or has a supplier whose registration is not recorded. Record it on the supplier and build an unfiled "
            "return again, or state the parts of both rows.")
        if not unstated and any(both[k] != credit[k] for k in credit):
            gaps.append("The parts stated for Tables 6C and 6D do not add up to the year's reverse-charge credit.")
    if unstated:
        gaps.append(
            "Tables 6C and 6D each ask for inputs, capital goods and input services apart. Which of the three a purchase was is a judgement "
            "about use that nothing here records.")
    return rows


def _table_6(months: list[MonthlyReturn], inputs: AnnualInputs,
             gaps: list[str], new_form: bool = False) -> list[Row]:
    """Table 6 — input tax credit availed, as declared in the year's GSTR-3Bs. `new_form` is a year on Notification 13/2025's form."""
    # Table 4(A)'s five rows ARE Table 6's rows. GST-24 split IMPS out of ISRC
    # and PUR-18 gave IMPG a document, so each of the three that can carry a
    # figure is already told apart in the return being consolidated — there is
    # nothing left to apportion here.
    total = _blank()
    isrc = _blank()
    imps = _blank()
    impg = _blank()
    isd = _blank()
    other = _blank()
    unread_3b: list[str] = []
    for m in months:
        b3 = (m.gstr3b_row or {}).get("payload_json") or {}
        if m.gstr3b_filed and not b3:
            unread_3b.append(m.period)
        for bucket, ty in ((impg, "IMPG"), (imps, "IMPS"), (isrc, "ISRC"),
                           (isd, "ISD"), (other, "OTH")):
            cell = _itc_avl(b3, ty)
            _add(bucket, cell)
            _add(total, cell)

    if unread_3b:
        gaps.append(
            f"{len(unread_3b)} month(s) were filed but this product does not "
            f"hold their GSTR-3B payload — {', '.join(unread_3b)}. Every credit "
            f"row below is short by whatever those months availed.")

    domestic_rcm = isrc

    # 6H's figure is read first: a reclaim is declared in 6H ONLY, and 6B holds the credit availed for the first time (13/2025,
    # instructions to 6B and 6H, from FY 2024-25; the earlier form said it in other words, see `_first_time_credit`). GSTR-3B
    # carries the reclaim inside 4(A)(5) and discloses it in 4(D)(1) (Circular 170/02/2022-GST), so the first-time credit is
    # 4(A)(5) less 4(D)(1).
    reclaim = _reclaimed(months)
    other = _first_time_credit(other, reclaim, gaps)

    rows = [_row("6A", "Total ITC availed as per GSTR-3B (auto)", total)]
    own_year = _six_a_split(rows, total, inputs, gaps) if new_form else total

    # 6B's TOTAL is derived — it is Table 4(A)(5) "All other ITC", which is
    # exactly "inward supplies other than imports and reverse charge". What is
    # NOT derived is the three-way split, so the total is shown as a row of its
    # own and the three carry the CA's figures or a note. That is the honest
    # shape: the amount is known, only its apportionment is not.
    rows.append(_row(
        "6B", "Inward supplies other than imports and reverse charge (total)",
        other, note=("Credit availed for the first time: GSTR-3B Table 4(A)(5) less the reclaim it discloses in "
                       "4(D)(1), which is declared in 6H alone (Notification 13/2025-Central Tax).") if new_form else (
                       "GSTR-3B Table 4(A)(5) less the reclaim it discloses in 4(D)(1), which is declared in 6H: the "
                       "form's 6H is \"other than B above\", so a reclaim is in one of the two rows only (GSTN's "
                       "advisory of 9 December 2024).") if any(reclaim.values()) else None))

    split_note = (
        "Not derived: no column on a purchase bill or its lines records whether "
        "a supply was an input, a capital good or an input service, and the "
        "distinction is a judgement about use. The TOTAL is 6B above; split it, "
        "or leave the three rows for the portal.")
    stated = _blank()
    for code, label, supplied in (
        ("6B(1)", "— inputs", inputs.itc_inputs),
        ("6B(2)", "— capital goods", inputs.itc_capital_goods),
        ("6B(3)", "— input services", inputs.itc_input_services),
    ):
        if supplied is None:
            rows.append(Row(code, label, note=split_note))
        else:
            cell = _heads(supplied)
            _add(stated, cell)
            rows.append(_row(code, label, cell))
    missing_split = any(x is None for x in (
        inputs.itc_inputs, inputs.itc_capital_goods, inputs.itc_input_services))
    if missing_split:
        gaps.append(
            "Table 6B's three-way split — inputs, capital goods and input "
            "services — is not derived: nothing in these books records which of "
            "the three a purchase was, and it is a judgement about USE. The "
            "TOTAL is derived and shown; a nil on two of the three rows would "
            "declare that no credit was taken on capital goods or on services "
            "all year.")
    elif any(stated[k] != other[k] for k in stated):
        gaps.append(
            "The three parts of Table 6B do not add up to the total credit on "
            "inward supplies other than imports and reverse charge. One of the "
            "four figures is wrong.")

    rows += _reverse_charge_rows(months, domestic_rcm, inputs, gaps)

    rows.append(_row("6E", "Import of goods (including supplies from SEZ)", impg))
    rows.append(_row("6F", "Import of services (excluding inward supplies from SEZ)", imps))
    rows.append(Row(
        "6G", "Input Tax Credit received from ISD", note=(
            "Not modelled: this product has no Input Service Distributor "
            "invoice, so a figure here would be invented.")))
    for code, label in (("6K", "Transition Credit through TRAN-I"),
                        ("6L", "Transition Credit through TRAN-II")):
        rows.append(Row(code, label, note=(
            "Transitional credit carried in from the pre-GST regime in 2017. "
            "Not modelled.")))
    gaps.append(
        "Tables 6G (ISD), 6K and 6L (TRAN-I and TRAN-II) are not derived: "
        "neither an ISD invoice nor a transitional credit is modelled in this "
        "product, so each row is left blank rather than declared nil.")

    # 6H — credit reversed in an EARLIER period under Table 4(B)(2) and reclaimed during this year (GSTR-3B Table 4(D)(1)).
    if new_form:
        _new_form_6h_to_6m(rows, reclaim, own_year)
    else:
        # Before FY 2024-25: GSTR-3B Table 4(D)(1) is a DISCLOSURE rather than an addition (the credit comes back through
        # 4(A)(5)), so it is already inside 6A. It is declared here and left out of 6B, so 8B (6B + 6H) counts it once.
        rows.append(_row(
            "6H", "Amount of ITC reclaimed (other than B above)", reclaim,
            note=("Already inside 6A: GSTR-3B Table 4(D)(1) is a disclosure of "
                  "where reclaimed credit came from, and the credit itself comes "
                  "back through 4(A)(5). It is left out of 6B above.")))

    rows.append(_row("6O", "Total ITC availed", total))
    return rows


def _table_7(reversals: list[Reversal], gaps: list[str],
             table_6_total: dict[str, int], new_form: bool = False) -> list[Row]:
    """Table 7 — ITC reversed and ineligible, per GROUND.

    From `itc_reversal_register`, which records the statutory ground of every
    reversal (migration 362). GSTR-3B's own Table 4(B) cannot answer this: it
    has two boxes, permanent and reclaimable, and Rules 38, 42, 43 and s.17(5)
    share one of them.
    """
    by_ground: dict[str, dict[str, int]] = {}
    for r in reversals:
        into = by_ground.setdefault(r.reason_code, _blank())
        _add(into, {"txval": 0, "iamt": r.igst_paise, "camt": r.cgst_paise,
                    "samt": r.sgst_paise, "csamt": r.cess_paise})

    #: Each GSTR-9 row and the register ground(s) that feed it. From FY 2024-25 Notification 13/2025-Central Tax inserts 7A1
    #: (Rule 37A) and 7A2 (rule 38) after 7A, so Rule 37A leaves 7A and rule 38 leaves 7H.
    GROUNDS = ([
        ("7A", "As per Rule 37", ("rule_37",)),
        ("7A1", "As per Rule 37A", ("rule_37a",)),
        ("7A2", "As per rule 38", ("rule_38",)),
        ("7B", "As per Rule 39", ()),
        ("7C", "As per Rule 42", ("rule_42",)),
        ("7D", "As per Rule 43", ("rule_43",)),
        ("7E", "As per section 17(5)", ("section_17_5_h", "section_17_5_other")),
        ("7H", "Other reversals", ("section_16_2b", "section_16_2c", "other")),
    ] if new_form else [
        ("7A", "As per Rule 37", ("rule_37", "rule_37a")),
        ("7B", "As per Rule 39", ()),
        ("7C", "As per Rule 42", ("rule_42",)),
        ("7D", "As per Rule 43", ("rule_43",)),
        ("7E", "As per section 17(5)", ("section_17_5_h", "section_17_5_other")),
        ("7H", "Other reversals", ("rule_38", "section_16_2b", "section_16_2c",
                                   "other")),
    ])
    rows: list[Row] = []
    total = _blank()
    for code, label, grounds in GROUNDS:
        cell = _blank()
        for g in grounds:
            _add(cell, by_ground.get(g, _blank()))
        note = None
        if not grounds:
            note = ("Rule 39 is an ISD reversal, and no Input Service "
                    "Distributor invoice is modelled in this product.")
        rows.append(_row(code, label, cell, note=note))
        _add(total, cell)
    for code, label in (("7F", "As per TRAN-I"), ("7G", "As per TRAN-II")):
        rows.append(Row(code, label, note=(
            "Transitional credit reversal from 2017. Not modelled.")))
    rows.append(_row("7I", "Total ITC reversed", total))
    rows.append(Row(
        "7J", "Net ITC available for utilisation (6O − 7I)",
        txval=0,
        iamt=table_6_total["iamt"] - total["iamt"],
        camt=table_6_total["camt"] - total["camt"],
        samt=table_6_total["samt"] - total["samt"],
        csamt=table_6_total["csamt"] - total["csamt"]))

    seen = set(by_ground)
    known = {g for _, _, gs in GROUNDS for g in gs}
    stray = sorted(seen - known)
    if stray:
        gaps.append(
            f"The ITC reversal register holds ground(s) this table has no row "
            f"for — {', '.join(stray)}. They are NOT in Table 7's total; decide "
            f"where each belongs before filing.")
    return rows


#: The first year whose Table 8A the portal fills from GSTR-2B. "for FY 2023-24 onwards" (Notification 12/2024-Central Tax); before it the
#: portal used GSTR-2A (GSTN's advisory 557 of 09-12-2024), which this product keeps no copy of.
TWO_B_FROM_FY = "2023-24"


@dataclass(frozen=True)
class YearOf2B:
    """What the twelve months' GSTR-2Bs show for Table 8A (POST-A-063), as `gstr2b.table_3_totals` kept each month.

    `credit` is Table 3 Part A section I and `credit_notes` Part B, both positive. `months_missing` names each month of the year with no
    total kept, reconciled before the totals were or not at all: with any of those there is no figure, only the names."""
    credit: dict[str, int]
    credit_notes: dict[str, int]
    documents_left_out: int = 0
    months_missing: tuple[str, ...] = ()


def _month_name(period: str) -> str:
    return f"{period[:2]}/{period[2:]}"


def _table_8a(year: Optional[YearOf2B], financial_year: str, gaps: list[str]) -> Row:
    label = "ITC as per GSTR-2B (auto)" if financial_year >= TWO_B_FROM_FY else "ITC as per GSTR-2A (auto)"
    if financial_year < TWO_B_FROM_FY:
        gaps.append(f"Table 8A is left for the portal: for FY {financial_year} it fills the row from GSTR-2A, which is not kept here. From "
                    f"FY {TWO_B_FROM_FY} it uses GSTR-2B.")
        return Row("8A", label, note="The portal fills this row from GSTR-2A for this year, and no GSTR-2A is kept here to check it against.")
    if year is None or year.months_missing:
        missing = ", ".join(_month_name(m) for m in year.months_missing) if year else "any month of it"
        said = (f"The GSTR-2B credit total is not held for {missing}. A GSTR-2B reconciled before 23 December 2026 was kept without it: upload "
                "that month's file again on the GSTR-2B screen. The portal fills this row itself.")
        gaps.append(f"Table 8A cannot be checked against the portal's figure. {said}")
        return Row("8A", label, note=said)
    net = {k: year.credit.get(k, 0) - year.credit_notes.get(k, 0) for k in ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")}
    notes = ["From the year's twelve GSTR-2Bs, to check against the figure the portal fills. A supply of this year that the supplier reported "
             "after March is in the next year's GSTR-2B: it is not here and goes in 8C (GSTN's advisory of 9 December 2024)."]
    if any(year.credit_notes.values()):
        notes.append(f"Credit notes of {rupee_text(sum(year.credit_notes.values()))} in tax are taken off. The form names \"table 3(I)\", which "
                     f"holds invoices, debit notes and e-commerce operator documents with their amendments, and no credit notes; without the credit notes the row is {rupee_text(sum(year.credit.values()))}. "
                     "The portal's own figure shows which it used.")
    if year.documents_left_out:
        notes.append(f"{year.documents_left_out} amended or e-commerce operator document(s) are not in it: the file gives an amended document whole "
                     "and not the difference it made.")
    return _row("8A", label, _heads(net), note=" ".join(notes))


def _table_8(table_6: list[Row], two_b: Optional[YearOf2B], financial_year: str,
             inputs: AnnualInputs, gaps: list[str], new_form: bool = False) -> list[Row]:
    """Table 8 — other ITC information: what the portal says was available
    against what was availed."""
    def row(code: str) -> Row:
        return next((r for r in table_6 if r.code == code), Row(code, ""))

    rows: list[Row] = [_table_8a(two_b, financial_year, gaps)]
    held = financial_year >= TWO_B_FROM_FY and two_b is not None and not two_b.months_missing

    # 8B is 6(B) + 6(H), and BOTH are derived — 6B's total is Table 4(A)(5)
    # "All other ITC" and 6H is Table 4(D)(1). The three-way split of 6B is
    # what is not derived, and 8B does not need it.
    # From FY 2024-25, 8B is 6B alone (Notification 13/2025-Central Tax: "ITC as per 6(B) above", auto-populated).
    b_total = _blank()
    for code in (("6B",) if new_form else ("6B", "6H")):
        r = row(code)
        _add(b_total, {"txval": 0, "iamt": r.iamt, "camt": r.camt,
                       "samt": r.samt, "csamt": r.csamt})
    rows.append(_row("8B", "ITC as per 6(B) above" if new_form else "ITC as per sum of 6(B) and 6(H)", b_total))

    if held:
        a = rows[0]
        rows.append(Row(
            "8D", "Difference (8A − 8B)",
            txval=0, iamt=a.iamt - b_total["iamt"], camt=a.camt - b_total["camt"],
            samt=a.samt - b_total["samt"], csamt=a.csamt - b_total["csamt"],
            note=("A POSITIVE figure is credit the portal shows as available "
                  "that this client did not avail; a negative one is credit "
                  "availed that the portal does not show, which is what "
                  "s.16(2)(aa) makes decisive.")))

    if inputs.itc_availed_next_fy is None:
        rows.append(Row(
            "8C", "ITC on inward supplies of this year availed in the next year",
            note=("A fact about the NEXT financial year's returns, which this "
                  "one cannot see. State it before filing.")))
        gaps.append(
            "Table 8C — credit on this year's inward supplies availed in the "
            "next financial year up to the specified period — is a fact about "
            "returns this year's consolidation cannot see.")
    else:
        rows.append(_row(
            "8C", "ITC on inward supplies of this year availed in the next year",
            _heads(inputs.itc_availed_next_fy)))
    if new_form:
        # 8G to 8I on Notification 13/2025-Central Tax's form: IGST paid on imports of goods, the part availed in the year
        # (6E's IGST) and the part availed in the next year, and what is left.
        e = row("6E")
        rows.append(Row("8G", "IGST paid on import of goods (including supplies from SEZ)", note=(
            "Entered on the portal (GSTN's GSTR-9 manual: rows C, E, F and G of Table 8 are entered, and 8A alone is "
            "filled for you); the bills of entry are not totalled here.")))
        rows.append(Row("8H", "IGST credit availed on import of goods (as per 6(E) above) in the financial year",
                        txval=0, iamt=e.iamt, camt=0, samt=0, csamt=e.csamt))
        if inputs.igst_imports_availed_next_fy is None:
            rows.append(Row("8H1", "IGST credit availed on import of goods in next financial year", note=(
                "A fact about the NEXT financial year's returns, which this one cannot see. State it before filing.")))
            gaps.append(
                "Table 8H1 — IGST on this year's imports of goods availed in the next financial year — is a fact about returns "
                "this year's consolidation cannot see (Notification 13/2025-Central Tax).")
        else:
            rows.append(_row_of("8H1", "IGST credit availed on import of goods in next financial year",
                                _heads(inputs.igst_imports_availed_next_fy)))
        rows.append(Row("8I", "Difference [G less (H + H1)]", note="Follows 8G, which is not totalled here."))
    return rows


# ── Table 17: the HSN summary ───────────────────────────────────────────────

def _table_17(months: list[MonthlyReturn]) -> list[dict]:
    """The year's outward HSN summary, from the twelve monthly Table 12s.

    Quantity is a float in the GSTN payload (it is a measured quantity, not
    money) and is summed as one; every VALUE goes through `paise_of`.
    """
    by_code: dict[str, dict] = {}
    for m in months:
        # Either shape of Table 12: one list until April 2025, the B2B and B2C tabs after (POST-A-602).
        for r in table_12_rows((m.gstr1_payload or {}).get("hsn")):
            code = str(r.get("hsn_sc") or "")
            if not code:
                continue
            cell = by_code.setdefault(code, {
                "hsn_sc": code, "desc": r.get("desc"), "uqc": r.get("uqc"),
                "qty": 0.0, "txval_paise": 0, "igst_paise": 0,
                "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0})
            # Validated rather than caught, for `paise_of`'s reason: the
            # quantity is the one field here that is NOT money (it is a
            # measured quantity in the line's own UQC, and nothing converts
            # tonnes to kilograms), so it is a float — but a swallowed
            # conversion would drop a quantity off a statutory summary with no
            # word said.
            qty = str(r.get("qty") if r.get("qty") is not None else 0).strip()
            if _NUMERIC.match(qty):
                cell["qty"] += float(qty)
            cell["txval_paise"] += paise_of(r.get("txval"))
            cell["igst_paise"] += paise_of(r.get("iamt"))
            cell["cgst_paise"] += paise_of(r.get("camt"))
            cell["sgst_paise"] += paise_of(r.get("samt"))
            cell["cess_paise"] += paise_of(r.get("csamt"))
    out = sorted(by_code.values(), key=lambda c: c["hsn_sc"])
    for c in out:
        c["qty"] = round(c["qty"], 3)
    return out


# ── The whole return ────────────────────────────────────────────────────────

#: Table 9's columns, in the form's own order (Notification 13/2025-Central Tax, and the earlier form's but for the last two), as rows: this
#: working has the four taxes across and the form has them down.
_PAID_THROUGH = (("cgst", "Paid through credit of central tax"), ("sgst", "Paid through credit of State/UT tax"),
                 ("igst", "Paid through credit of integrated tax"), ("cess", "Paid through credit of cess"))


def _payment_by_head(months: list[MonthlyReturn], gaps: list[str]) -> list[Row]:
    """Table 9 by head: payable, paid in cash and through each head's credit, over the year's kept returns (POST-A-630).

    A return kept before its payment table was (or saved without the working) has only the totals above. One such month makes every total by
    head short by an amount nobody can see, so the split is given for a year whose kept returns ALL carry it, and otherwise the months that
    do not are named and no split is shown.
    """
    kept = [m for m in months if m.gstr3b_row]
    if not kept:
        return []
    without = [m.period for m in kept if not _payment_table(m)]
    if without:
        gaps.append(
            "Table 9 splits what was paid by head: cash, and the credit of each of central, State/UT and integrated tax and cess. The GSTR-3B kept "
            f"for {', '.join(without)} does not carry its payment table by head, so the figures here are one total each. Build that return from the "
            "books again to keep it, or read the split off Table 9 as the portal fills it from the year's returns.")
        return []
    payable, cash = _blank(), _blank()
    credit = {h: _blank() for h, _label in _PAID_THROUGH}
    for m in kept:
        table = _payment_table(m)
        _add(payable, _by_amt(table.get("payable")))
        _add(cash, _by_amt(table.get("cash")))
        for h in credit:
            _add(credit[h], _by_amt((table.get("through_credit") or {}).get(h)))
    paid = _blank()
    for part in (cash, *credit.values()):
        _add(paid, part)
    rows = [_row_of("9 (2)", "Tax payable", payable), _row_of("9 (3)", "Paid through cash", cash)]
    rows += [_row_of(f"9 ({i})", label, credit[h]) for i, (h, label) in enumerate(_PAID_THROUGH, start=4)]
    rows.append(_row_of("9 (8)", "Total tax paid", paid))
    rows.append(_row_of("9 (9)", "Difference between tax payable and paid", {k: payable[k] - paid[k] for k in payable}))
    rows[0].note = ("As each GSTR-3B was prepared here. The portal fills Table 9's cash and credit from the returns filed there and does not let them be "
                    "changed, so where a payment was split differently on the portal, its figures are the ones filed. Interest, late fee, penalty and "
                    "other amounts paid are not recorded here.")
    return rows


def _payment_table(m: MonthlyReturn) -> dict:
    return ((m.gstr3b_row or {}).get("summary_json") or {}).get("payment_by_head") or {}


def _by_amt(heads: Optional[dict]) -> dict[str, int]:
    h = heads or {}
    return {"txval": 0, "iamt": int(h.get("igst") or 0), "camt": int(h.get("cgst") or 0),
            "samt": int(h.get("sgst") or 0), "csamt": int(h.get("cess") or 0)}


@dataclass(frozen=True)
class FeeOnADay:
    """Section 47(2)'s fee for this return if furnished on `on`, the day it WAS furnished where `furnished`, and what goes beside it."""
    on: date
    furnished: bool
    fee: "LateFee | dict"
    said: tuple[str, ...] = ()


def _table_19(at: Optional[FeeOnADay], paid: Optional[dict[str, int]], gaps: list[str]) -> list[Row]:
    """Table 19 (POST-B-110): the late fee payable, worked out for a day, and the fee paid, which is the CA's and never taken from the
    payable: a fee shown as paid when it was not is a false declaration. Under each Act, so nothing sits under integrated tax or cess."""
    rows: list[Row] = []
    owed = 0
    if at is None:
        rows.append(Row("19 (payable)", "Late fee payable", note="Not worked out."))
    elif isinstance(at.fee, dict):
        rows.append(Row("19 (payable)", "Late fee payable", note=str(at.fee.get("reason") or "The fee for this year is not held.")))
        gaps.append("Table 19's late fee payable is not worked out: " + str(at.fee.get("reason") or "the fee for this year is not held."))
        owed = 1
    else:
        owed = int(at.fee.fee_paise)
        day = f"{at.on.day} {at.on:%b %Y}"
        said = [f"{at.fee.days} day(s) late, {'furnished on' if at.furnished else 'if furnished today,'} {day}." if owed
                else (f"Furnished on {day}, in time." if at.furnished else "Nothing is payable if it is furnished today."),
                *(at.fee.caveats if owed else ()), *at.said]
        # Half under each Act; where the State-turnover cap leaves an odd paisa it sits with the central row, as GSTR-9C Table 17 has it.
        rows.append(Row("19 (payable)", "Late fee payable", camt=owed - owed // 2, samt=owed // 2, note=" ".join(said)))
    if paid is not None:
        rows.append(_row_of("19 (paid)", "Late fee paid", _heads(paid)))
        return rows
    rows.append(Row("19 (paid)", "Late fee paid", note="Not stated."))
    if owed:
        gaps.append("Table 19 asks what late fee was paid as well as what is payable. The payment is not recorded here: state it above.")
    return rows


def build_gstr9(*, financial_year: str, gstin: str,
                months: list[MonthlyReturn],
                reversals: Optional[list[Reversal]] = None,
                two_b: Optional[YearOf2B] = None,
                inputs: Optional[AnnualInputs] = None,
                late_fee: Optional[FeeOnADay] = None,
                later: Optional[list[LaterReturn]] = None,
                note_links: Optional[outward.NoteLinks] = None,
                quarterly: bool = False) -> GSTR9:
    """The annual return's Tables 4 to 14, 17 and 19.

    `later` is the next year's GSTR-1s that Tables 10 and 11 read (None means nobody looked), and `note_links` what the books know of the invoice each
    credit or debit note corrects (`gstr9_outward.NoteLinks`).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    inputs = inputs or AnnualInputs()
    gaps: list[str] = []

    unfiled_1 = [m.period for m in months if not m.gstr1_filed and not m.not_due]
    unfiled_3b = [m.period for m in months if not m.gstr3b_filed and not m.not_due]
    if unfiled_1 or unfiled_3b:
        gaps.append(
            "This year's monthly returns are not all filed, so what follows is "
            "a consolidation of PART of the year. "
            + (f"GSTR-1 outstanding: {', '.join(unfiled_1)}. " if unfiled_1 else "")
            + (f"GSTR-3B outstanding: {', '.join(unfiled_3b)}. " if unfiled_3b else "")
            + "FORM GSTR-9 cannot be filed until every one of them is furnished "
              "(GSTN's GSTR-9 FAQs).")

    new_form = _from_13_2025(financial_year)
    counted = [r for r in later or [] if r.filed and not _after_the_limit(financial_year, r)]
    declared = outward.classify(financial_year, [(m.period, m.gstr1_payload) for m in months],
                                [(r.period, r.payload) for r in counted], note_links)
    table_4, table_5 = _table_4_and_5(financial_year, months, declared, gaps)
    table_10 = _tables_10_to_13(financial_year, declared, later, inputs, gaps, quarterly)
    table_6 = _table_6(months, inputs, gaps, new_form)
    total_6 = next(r for r in table_6 if r.code == "6O")
    table_7 = _table_7(list(reversals or []), gaps,
                       {"iamt": total_6.iamt, "camt": total_6.camt,
                        "samt": total_6.samt, "csamt": total_6.csamt}, new_form)
    table_8 = _table_8(table_6, two_b, financial_year, inputs, gaps, new_form)

    # Table 9 — tax PAID during the year, as declared. `net_*_paise` is what
    # GSTR-3B Table 6 settled after the s.49(5) set-off, which is the figure
    # the annual return's "tax payable" column consolidates.
    # These four ARE written by `save_gstr3b` (unlike the per-head columns), so
    # they are read as stored paise. They are one figure each rather than a
    # per-head split, which is what the save path holds.
    liability = itc = net = cash = 0
    for m in months:
        b = m.gstr3b_row or {}
        liability += int(b.get("tax_liability_paise") or 0)
        itc += int(b.get("itc_claimed_paise") or 0)
        net += int(b.get("net_tax_paise") or 0)
        cash += int(b.get("cash_payable_paise") or 0)
    table_9 = [
        Row("9a", "Tax payable as declared in the year's GSTR-3Bs", txval=liability),
        Row("9b", "Input tax credit claimed", txval=itc),
        Row("9c", "Net tax payable after set-off", txval=net),
        Row("9d", "Paid in cash", txval=cash, note=(
            "Reverse-charge tax is always cash: CGST Act s.49(4) lets the "
            "credit ledger pay only OUTPUT tax, and s.2(82) excludes tax "
            "payable on reverse charge from that.")),
    ]
    table_9.extend(_payment_by_head(months, gaps))

    return GSTR9(
        financial_year=financial_year,
        gstin=gstin,
        tables={"4": table_4, "5": table_5, "6": table_6, "7": table_7,
                "8": table_8, "9": table_9, "10": table_10, "14": _table_14(table_10, inputs, gaps, new_form),
                "19": _table_19(late_fee, inputs.late_fee_paid, gaps)},
        hsn=_table_17(months),
        months=[{"period": m.period, "gstr1_status": m.gstr1_status,
                 "gstr3b_status": m.gstr3b_status,
                 "gstr1_payload_held": bool(m.gstr1_payload), **({"not_due": m.not_due} if m.not_due else {})} for m in months],
        gaps=gaps,
        is_complete=not unfiled_1 and not unfiled_3b,
    )


#: The parts of the form this module deliberately does not build, each with the
#: reason. Served beside the return so a screen shows what is left to do on the
#: portal rather than implying the working is the whole return.
NOT_BUILT = {
    "15": "Demands and refunds. Neither is recorded in this product.",
    "16": ("Supplies received from composition taxpayers, deemed supply under "
           "section 143 and goods sent on approval. None is modelled."),
    "18": ("HSN summary of INWARD supplies. Not filled here. Notification "
           "14/2022-Central Tax gave the option not to fill Table 18 for FY "
           "2021-22, and Notifications 12/2024, 13/2025 and 05/2026-Central "
           "Tax carry the years named against Tables 17 and 18 forward, the "
           "last to \"2025-26 onwards\"."),
}
