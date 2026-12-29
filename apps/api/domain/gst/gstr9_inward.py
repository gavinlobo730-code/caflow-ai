"""FORM GSTR-9, Part VI: demands and refunds (Table 15), three kinds of supply (Table 16) and inward supplies by HSN code (Table 18) (POST-B-098).

THE FORM'S OWN WORDS (Notification 74/2018-Central Tax, instruction 8 of FORM GSTR-9; with 79/2020, 30/2021, 14/2022, 38/2023, 12/2024, 13/2025 and 05/2026 for the years)
    15A to 15D  "Aggregate value of refunds claimed, sanctioned, rejected and pending for processing". Claimed is every claim filed in the year.
    15E to 15G  "Aggregate value of demands of taxes for which an order confirming the demand has been issued", what was paid out of it, and what is pending.
    16A         "Aggregate value of supplies received from composition taxpayers. Table 5 of FORM GSTR-3B may be used".
    16B         "all deemed supplies from the principal to the job-worker in terms of sub-section (3) and sub-section (4) of Section 143".
    16C         "all deemed supplies for goods which were sent on approval basis but were not returned to the principal supplier within one eighty days".
    18          the HSN summary of "those inward supplies which in value independently account for 10 % or more of the total value of inward supplies", quantity net of
                returns, a unit code for goods only; from 2021-22 six digits above Rs 5 crore of the preceding year's turnover and four for others.
    The registered person has the option of leaving out 15 and 16 from FY 2017-18 (79/2020) and Table 18 from FY 2021-22 (14/2022); 05/2026 carries both to
    "2025-26 onwards". So a figure nobody stated is SAID to be left out, and is not a gap that stops the return.

WHAT THIS PRODUCT HOLDS. Neither a refund claim's outcome nor an order confirming a demand is recorded here, so Table 15 is the CA's own figures. 16A comes from the
    year's bills whose lines say the supplier is under the composition scheme; 16B from the job-work challans (the working beside FORM GST ITC-04); 16C from the
    challans sent on approval. Table 18 comes from the bills, their notes and the Bills of Entry.

WHAT IT DOES NOT DECIDE. A supply sent in one year whose 180th day falls in the next is put in the year that day falls in, and the row says so: the form does not say.
    The rate of tax is not kept on a Bill of Entry's item, so its rows carry none. Nor does the form say what the value of an import is: Customs' assessable value is
    used, before duty, and the working says so.

Pure: no clock, no store.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable, Mapping, Optional, Sequence

from domain.gst import delivery_challan as dc
from domain.gst import uqc as _uqc
from domain.money_sentence import rupee_text

HEADS = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")
#: An order of demand can carry these beside the tax; a refund claim in this table cannot (GSTN's offline utility reads them from row 15E down only).
DEMAND_ONLY = ("interest_paise", "penalty_paise", "late_fee_paise")

#: What the CA states for Table 15: key, row, label.
FIGURES_15: tuple[tuple[str, str, str], ...] = (
    ("refund_claimed", "15A", "Total refund claimed"),
    ("refund_sanctioned", "15B", "Total refund sanctioned"),
    ("refund_rejected", "15C", "Total refund rejected"),
    ("refund_pending", "15D", "Total refund pending"),
    ("demand_confirmed", "15E", "Total demand of taxes"),
    ("demand_paid", "15F", "Total taxes paid in respect of 15E"),
    ("demand_pending", "15G", "Total demands pending out of 15E"),
)
DEMAND_KEYS = frozenset(k for k, _c, _l in FIGURES_15 if k.startswith("demand_"))
MAY_BE_LEFT_OUT = "Not stated. The form lets this table be left out (FORM GSTR-9, instruction 8)."

#: Table 18 is optional from this year; before it, only a taxpayer up to Rs 1.5 crore could leave it out.
TABLE_18_OPTIONAL_FROM = "2021-22"
SHARE_OF_TOTAL = 10            # per cent, "independently account for 10 % or more"
DAYS_ON_APPROVAL = 180


@dataclass(frozen=True)
class InwardGroup:
    """One code, unit and rate of a year's inward supplies, net of returns: a row of `gstr9_inward_by_code` (migration 970)."""
    hsn: Optional[str]
    unit: Optional[str]
    gst_rate_bps: Optional[int]
    quantity: Decimal
    taxable_paise: int
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    cess_paise: int = 0


@dataclass
class PartVI:
    tables: dict[str, list[dict]] = field(default_factory=dict)
    hsn: list[dict] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _row(code: str, label: str, figures: Optional[Mapping[str, int]] = None, note: Optional[str] = None) -> dict:
    figures = figures or {}
    row: dict = {"code": code, "label": label, "txval_paise": int(figures.get("txval_paise") or 0), **{h: int(figures.get(h) or 0) for h in HEADS}}
    if note:
        row["note"] = note
    return row


# ── Table 15 ──────────────────────────────────────────────────────────────────

def table_15(stated: Mapping[str, Optional[Mapping[str, int]]], gaps: list[str]) -> list[dict]:
    rows = []
    for key, code, label in FIGURES_15:
        figures = stated.get(key)
        row = _row(code, label, figures, None if figures is not None else MAY_BE_LEFT_OUT)
        if key in DEMAND_KEYS:
            row.update({h: int((figures or {}).get(h) or 0) for h in DEMAND_ONLY})
        rows.append(row)
    confirmed, paid, pending = (stated.get(k) for k in ("demand_confirmed", "demand_paid", "demand_pending"))
    if confirmed is not None and (paid is not None or pending is not None):
        over = [h for h in (*HEADS, *DEMAND_ONLY) if int((paid or {}).get(h) or 0) + int((pending or {}).get(h) or 0) > int(confirmed.get(h) or 0)]
        if over:
            gaps.append("Table 15: what was paid (15F) and what is pending (15G) are both out of the demand in 15E, and together they are more than it. Check the three.")
    claimed, decided = stated.get("refund_claimed"), [stated.get(k) for k in ("refund_sanctioned", "refund_rejected", "refund_pending")]
    if claimed is None and any(d is not None for d in decided):
        gaps.append("Table 15: a refund sanctioned, rejected or pending is stated and no refund claimed (15A). State every claim filed in the year.")
    return rows


# ── Table 16 ──────────────────────────────────────────────────────────────────

def on_approval_past_180_days(challans: Iterable[Mapping], invoiced_on: Mapping[str, date], first: date, last: date, as_at: date) -> list[dict]:
    """The challans of goods sent on approval that were neither back nor invoiced by the 180th day, where that day falls in the year and has passed."""
    out = []
    for ch in challans:
        if ch.get("reason") != dc.REASON_ON_APPROVAL or ch.get("status") not in dc.GOODS_HAVE_LEFT:
            continue
        sent = date.fromisoformat(str(ch.get("document_date"))[:10])
        limit = sent + timedelta(days=DAYS_ON_APPROVAL)
        if not first <= limit <= last or limit >= as_at:
            continue
        back = str(ch.get("received_back_on") or "")[:10]
        sold = invoiced_on.get(str(ch.get("sales_invoice_id") or ""))
        if (back and date.fromisoformat(back) <= limit) or (sold and sold <= limit):
            continue
        out.append({"document_no": ch.get("document_no"), "sent_on": sent, "limit": limit, "txval_paise": int(ch.get("taxable_paise") or 0),
                    **{h: int(ch.get(h) or 0) for h in HEADS}})
    return out


def table_16(*, composition_paise: int, deemed: Sequence[Mapping], approval: Sequence[Mapping]) -> list[dict]:
    def total(rows: Sequence[Mapping]) -> dict[str, int]:
        return {h: sum(int(r.get(h) or 0) for r in rows) for h in ("txval_paise", *HEADS)}

    def named(rows: Sequence[Mapping], key: str) -> str:
        numbers = [str(r.get(key) or "a challan with no number") for r in rows]
        return ", ".join(numbers[:6]) + (f" and {len(numbers) - 6} more" if len(numbers) > 6 else "")

    job_work = [{**r, "txval_paise": r.get("taxable_value_paise")} for r in deemed]
    return [
        _row("16A", "Supplies received from composition taxpayers", {"txval_paise": composition_paise},
             "From the bills whose lines say the supplier is under the composition scheme." if composition_paise else
             "No bill of the year says its supplier is under the composition scheme."),
        _row("16B", "Deemed supply under section 143", total(job_work),
             f"Goods sent for job work and not back in time, at the challan's own value: {named(job_work, 'challan_no')}." if job_work else
             "No goods sent for job work in the year ran out of time."),
        _row("16C", "Goods sent on approval basis but not returned", total(approval),
             f"Not back and not invoiced within {DAYS_ON_APPROVAL} days, in the year the last day fell: {named(approval, 'document_no')}." if approval else
             f"No goods sent on approval passed {DAYS_ON_APPROVAL} days in the year."),
    ]


# ── Table 18 ──────────────────────────────────────────────────────────────────

def _is_service(code: str) -> bool:
    return code.startswith("99")


def table_18(groups: Sequence[InwardGroup], *, financial_year: str, digits: Optional[int], gaps: list[str], notes: list[str]) -> list[dict]:
    """The codes that are each a tenth or more of the year's inward supplies, one row for each unit and rate."""
    total = sum(g.taxable_paise for g in groups)
    by_code: dict[str, list[InwardGroup]] = defaultdict(list)
    for g in groups:
        if g.hsn:
            by_code[g.hsn].append(g)
    listed = {code: rows for code, rows in by_code.items() if total > 0 and sum(g.taxable_paise for g in rows) * 100 >= total * SHARE_OF_TOTAL}
    out = []
    for code in sorted(listed):
        cells: dict[tuple, dict] = {}
        for g in listed[code]:
            unit = None if _is_service(code) else _uqc.normalise(g.unit)
            cell = cells.setdefault((unit, g.gst_rate_bps), {
                "hsn_sc": code, "uqc": unit, "rate": None if g.gst_rate_bps is None else g.gst_rate_bps / 100, "qty": Decimal(0), "txval_paise": 0,
                **{h: 0 for h in HEADS}})
            if not _is_service(code):
                cell["qty"] += g.quantity
            cell["txval_paise"] += g.taxable_paise
            for h in HEADS:
                cell[h] += getattr(g, h)
        for (_unit, _rate), cell in sorted(cells.items(), key=lambda kv: (str(kv[0][0] or ""), kv[0][1] if kv[0][1] is not None else 10**6)):
            out.append({**cell, "qty": float(cell["qty"])})
    _say_what_table_18_leaves(groups, listed, total, out, financial_year, digits, gaps, notes)
    return out


def _say_what_table_18_leaves(groups: Sequence[InwardGroup], listed: Mapping[str, Sequence[InwardGroup]], total: int, rows: Sequence[Mapping], financial_year: str,
                              digits: Optional[int], gaps: list[str], notes: list[str]) -> None:
    if financial_year >= TABLE_18_OPTIONAL_FROM:
        notes.append("Table 18 may be left out for this year (FORM GSTR-9, instruction 8). It is worked out from the books for a client that fills it.")
    if total <= 0:
        return
    notes.append(f"Table 18 lists a code only where its own value is {SHARE_OF_TOTAL}% or more of the year's inward supplies of {rupee_text(total)}.")
    uncoded = sum(g.taxable_paise for g in groups if not g.hsn)
    if uncoded * 100 >= total * SHARE_OF_TOTAL:
        gaps.append(f"Table 18: {rupee_text(uncoded)} of the year's inward supplies carry no HSN or SAC code, which is enough to hide a code that belongs in it.")
    short = sorted(c for c in listed if digits and len(c) < digits)
    if short:
        gaps.append(f"Table 18 asks this client for {digits}-digit codes, and these are shorter: {', '.join(short)}.")
    no_unit = sorted({str(r["hsn_sc"]) for r in rows if not _is_service(str(r["hsn_sc"])) and not _uqc.is_valid(r.get("uqc"))})
    if no_unit:
        gaps.append(f"Table 18 asks for a unit code from GST's own list for goods, and these have a line without one: {', '.join(no_unit)}.")
    if any(r["rate"] is None for r in rows):
        notes.append("A row with no rate is an import, at the value Customs assessed before duty. The rate is on the Bill of Entry and is not kept here. Type it on the portal.")
