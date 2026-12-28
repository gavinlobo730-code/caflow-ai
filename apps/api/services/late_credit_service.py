"""What the books hold of credit claimed in the year after its invoice's, for the boxes of FORM GSTR-9 that ask it: 6A1, 8C and 13 (POST-A-964).

A monthly GSTR-3B does not say which year a credit belongs to, so the annual return asks the CA. A bill that came late keeps its supplier's date beside the day it was booked, so
the books can say what they know. It is said beside the box and never put in it: a supplier may also have filed late, and a figure brought from another system is not here.
"""
from __future__ import annotations

from typing import Any, Mapping

from core.db_paging import fetch_all
from core.ist_clock import fy_bounds
from domain.gst.correction_window import fy_label
from domain.money_sentence import rupee_text
from domain.purchases import supplier_date
from services import gst_registration_scope

_HEADS = (("igst", "IGST"), ("cgst", "CGST"), ("sgst", "SGST"), ("cess", "cess"))


def _year_of(day: str) -> str:
    return fy_label(f"{day[5:7]}{day[:4]}")


def _said(bills: list[Mapping[str, Any]], of_year: str, in_year: str) -> str | None:
    totals = {h: sum(int(b.get(f"{h}_paise") or 0) - int(b.get(f"ineligible_itc_{h}_paise") or 0) for b in bills) for h, _name in _HEADS}
    held = [f"{name} {rupee_text(totals[h])}" for h, name in _HEADS if totals[h]]
    if not held:
        return None
    return f"The books hold {len(bills)} bill{'' if len(bills) == 1 else 's'} of {of_year} booked in {in_year}, with credit of {', '.join(held)}."


def beside_the_figures(db, firm_id: str, client_id: str, financial_year: str, gstin: str) -> dict[str, str]:
    """{the figure's key: what the books hold for it}, for the registration `gstin`. A box the books say nothing about is absent."""
    first, last = (str(day)[:10] for day in fy_bounds(financial_year))
    rows = fetch_all(lambda: db.table("purchase_bills").select(
        "id, bill_date, supplier_invoice_date, registration_gstin, igst_paise, cgst_paise, sgst_paise, cess_paise, ineligible_itc_igst_paise, ineligible_itc_cgst_paise, "
        "ineligible_itc_sgst_paise, ineligible_itc_cess_paise").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["received", "partially_paid", "paid"])
        .lte("supplier_invoice_date", last).gte("bill_date", first), label="gstr9.late_bills")
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        late = gst_registration_scope.keep(rows)
    earlier: dict[str, list] = {}
    later: dict[str, list] = {}
    for b in late:
        if not supplier_date.came_late(b):
            continue
        invoice, booked = _year_of(str(supplier_date.document_day(b))), _year_of(str(b["bill_date"])[:10])
        if booked == financial_year and invoice < financial_year:
            earlier.setdefault(invoice, []).append(b)
        elif invoice == financial_year and booked > financial_year:
            later.setdefault(booked, []).append(b)
    out = {}
    before = [said for year, bills in sorted(earlier.items()) if (said := _said(bills, year, financial_year))]
    after = [said for year, bills in sorted(later.items()) if (said := _said(bills, financial_year, year))]
    if before:
        out["itc_of_preceding_fy"] = " ".join(before)
    if after:
        out["itc_availed_next_fy"] = out["itc_of_year_availed_next_fy"] = " ".join(after)
    return out
