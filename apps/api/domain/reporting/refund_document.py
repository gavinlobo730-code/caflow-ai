"""The working of a refund of unused credit as a printed page or a spreadsheet (POST-C-039): the formula line by line, then the invoices and payments it rests on.

Every figure is the working's own (`services/gst_refund_service.working`). The columns follow FORM GST RFD-01's Statements 1, 3 and 3A, 5 and 5A, so a CA can copy
them into the portal's own statement; what the books do not hold (the general manifest, the bank's certificate) has an empty column and is on the list to check.
"""
from __future__ import annotations

from domain.day_text import day_text
from domain.money_text import percent_text
from domain.reporting.export_document import DATE, EMPHASIS, MONEY, TEXT, Column, ExportRefused, ReportDocument, Row, Table

REFUND_WORKING = "gst-refund-working"
_HEADS = (("igst", "IGST"), ("cgst", "CGST"), ("sgst", "SGST/UTGST"), ("cess", "Cess"))
_LINES = (Column("item", "Particulars", TEXT, 4.4), Column("amount", "Amount", MONEY, 1.3))


def document(w: dict) -> ReportDocument:
    r = w.get("result")
    if not r:
        raise ExportRefused("Choose the rates of tax that are lower than the inputs', and work the refund out first.")
    tables = [_turnover(w, r), _credit(r), _refund(w, r), *_goods(w), *_payments(w), *_rates(w)]
    apply_by = w.get("apply_by") or {}
    meta = [("Claim", w["claim_words"]), ("Registration", w.get("gstin") or ""), ("Apply by", day_text(apply_by.get("day")) if apply_by.get("day") else "")]
    notes = ["CA review required. A working for FORM GST RFD-01, which is filed on the portal. Nothing is filed from here.", str(apply_by.get("why") or ""), *w.get("to_check", [])]
    return ReportDocument(report_id=REFUND_WORKING, title="Refund of unused input tax credit", subject="", period=w["period_words"], tables=tuple(tables),
                          meta=tuple((k, v) for k, v in meta if v), notes=tuple(n for n in notes if n), landscape=True,
                          file_stem=f"gst-refund-{w['claim']}-{w['from_month']}-{w['to_month']}", sheet_name="Refund",
                          made_from="A working from the books as they stand and the saved GSTR-3B returns")


def _turnover(w: dict, r: dict) -> Table:
    if w["claim"] == "inverted":
        rows = [Row(("Turnover of the supplies taxed lower than their inputs", r["claimed_goods_paise"]), EMPHASIS)]
    else:
        rows = [Row(("Goods supplied without paying tax, at the invoice value", r["goods_before_take_off_paise"]))]
        if r["take_off_goods_paise"]:
            rows.append(Row(("Less: taken off, where the shipping bill's value or the limit is lower", -r["take_off_goods_paise"])))
        if r["not_claimed_goods_paise"]:
            rows.append(Row(("Less: goods not claimed for (export duty, or drawback of central tax)", -r["not_claimed_goods_paise"])))
        rows += [Row(("Services supplied without paying tax, as invoiced and paid for", r["claimed_services_paise"])),
                 Row(("Turnover claimed for", r["claimed_goods_paise"] + r["claimed_services_paise"]), EMPHASIS)]
    rows += [Row(("Taxable supplies that are not zero-rated", r["other_supplies_paise"])), Row(("Zero-rated goods, tax paid or not", r["zero_rated_goods_paise"])),
             Row(("Zero-rated services", r["zero_rated_services_paise"])), Row(("Adjusted total turnover", r["adjusted_total_paise"]), EMPHASIS)]
    return Table(columns=_LINES, rows=tuple(rows), heading="Turnover")


def _credit(r: dict) -> Table:
    columns = (Column("item", "Particulars", TEXT, 3.0), *(Column(h, words, MONEY, 1.1) for h, words in _HEADS))
    lines = [("Net credit of the returns, Table 4(C)", r["credit_4c"], 1), ("Less: credit on capital goods", r["capital_goods"], -1)]
    if r["services_apply"]:
        lines.append(("Less: credit on services before 1 November 2026", r["services"], -1))
    if r["capital_goods_count"]:
        lines.append(("Add: a sixtieth a month of the credit on capital goods", r["capital_share"], 1))
    rows = [Row((words, *(sign * int(of.get(h) or 0) for h, _w in _HEADS))) for words, of, sign in lines]
    rows.append(Row(("Net credit that counts", *(int(r["net_itc"].get(h) or 0) for h, _w in _HEADS)), EMPHASIS))
    return Table(columns=columns, heading="Credit", rows=tuple(rows))


def _refund(w: dict, r: dict) -> Table:
    if w["claim"] == "inverted":
        rows = [Row(("Turnover of those supplies x net credit / adjusted total turnover", r["before_tax_payable_paise"])), Row(("Less: tax payable on those supplies", -r["tax_payable_paise"]))]
    else:
        rows = [Row((f"{words}: turnover claimed for x net {words} / adjusted total turnover", int(r["refund_by_head"].get(h) or 0))) for h, words in _HEADS if r["net_itc"].get(h)]
    return Table(columns=_LINES, rows=(*rows, Row(("The most that can be claimed", r["refund_paise"]), EMPHASIS)), heading="Refund")


def _goods(w: dict) -> list[Table]:
    goods = w.get("goods") or []
    if not goods:
        return []
    columns = (Column("kind", "Document", TEXT, 1.0), Column("number", "Number", TEXT, 1.3), Column("date", "Date", DATE, 0.9), Column("value", "Goods in it", MONEY, 1.2),
               Column("port", "Port code", TEXT, 0.8), Column("sb", "Shipping bill or endorsed invoice", TEXT, 1.3), Column("sb_date", "Its date", DATE, 0.9),
               Column("egm", "Export manifest no and date", TEXT, 1.3))
    rows = [Row((d["kind"], d["number"], d["date"], d["goods_paise"], d.get("port_code") or "", d.get("shipping_bill_no") or "", str(d.get("shipping_bill_date") or "")[:10], "")) for d in goods]
    rows.append(Row(("Total", "", "", sum(d["goods_paise"] for d in goods), "", "", "", ""), EMPHASIS))
    return [Table(columns=columns, rows=tuple(rows), heading="Goods in the claim")]


def _payments(w: dict) -> list[Table]:
    paid = w.get("payments") or []
    if not paid:
        return []
    columns = (Column("number", "Invoice", TEXT, 1.3), Column("date", "Invoice date", DATE, 0.9), Column("receipt", "Receipt", TEXT, 1.2), Column("on", "Received on", DATE, 0.9),
               Column("value", "Counted", MONEY, 1.2), Column("ref", "Payment reference", TEXT, 1.4), Column("brc", "Bank certificate no and date", TEXT, 1.5))
    rows = [Row((p["invoice_no"], p["invoice_date"], p["receipt_no"], p["received_on"], p["counted_paise"], p.get("reference_no") or "", "")) for p in paid]
    rows.append(Row(("Total", "", "", "", sum(p["counted_paise"] for p in paid), "", ""), EMPHASIS))
    return [Table(columns=columns, rows=tuple(rows), heading="Payments for services in the claim")]


def _rates(w: dict) -> list[Table]:
    chosen = [r for r in w.get("rates") or [] if r["inverted"]] if w["claim"] == "inverted" else []
    if not chosen:
        return []
    columns = (Column("rate", "Rate of the supplies", TEXT, 1.2), Column("value", "Taxable value", MONEY, 1.2), Column("tax", "Tax payable", MONEY, 1.2))
    return [Table(columns=columns, rows=tuple(Row((percent_text(r["rate_bps"]), r["taxable_paise"], r["tax_paise"])) for r in chosen), heading="Supplies taxed lower than their inputs")]
