"""The printed receipt voucher and refund voucher: Rule 50's and Rule 51's particulars, in the rules' own order (POST-A-770).

It prints the particulars as they were stored when the voucher was issued and computes nothing. The issuer is the CLIENT, who received the
money; the practice is no party to it and is not named.
"""
from __future__ import annotations

import io
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, SimpleDocTemplate, Spacer, TableStyle

from domain.gst import advance_vouchers as av
from domain.money_sentence import rupee_text
from services import pdf_style
from services.pdf_page_furniture import numbered
from services.pdf_style import Paragraph, Table


def _day(iso: str) -> str:
    """dd-mm-yyyy, as the client's tax invoice prints a date."""
    y, m, d = str(iso)[:10].split("-")
    return f"{d}-{m}-{y}"


def _party(p: dict[str, Any], heading: str) -> str:
    lines = [f"<b>{escape(heading)}</b>", escape(p.get("name") or "")]
    if p.get("address"):
        lines.append(escape(p["address"]))
    lines.append(f"GSTIN: {escape(p['gstin'])}" if p.get("gstin") else "GSTIN: not registered or not recorded")
    return "<br/>".join(lines)


def build_advance_voucher_pdf(said: dict[str, Any]) -> bytes:
    styles = pdf_style.paragraph_styles()
    body, small = styles["body"], styles["small"]
    refund = said["kind"] == av.KIND_REFUND
    rows: list[tuple[str, str]] = [
        ("Voucher number", said["document_no"]), ("Date of issue", _day(said["document_date"])),
        ("Receipt", f"{said['receipt']['no']} of {_day(said['receipt']['date'])}")]
    if refund and said.get("receipt_voucher"):
        rows.append(("Against receipt voucher", f"{said['receipt_voucher']['no']} of {_day(said['receipt_voucher']['date'])}"))
    rows += [("Goods or services", said["description"]),
             ("Amount refunded" if refund else "Advance received", rupee_text(said["amount_paise"], "Rs. "))]
    if said["taxes"]:
        rows.append(("Taxable value included", rupee_text(said["taxable_paise"], "Rs. ")))
        rate_percent = said["rate_bps"] / 100      # basis points, not rupees
        rows.append(("Rate of tax", f"{rate_percent:g}%"))
        rows += [(t["head"], rupee_text(t["amount_paise"], "Rs. ")) for t in said["taxes"]]
    else:
        rows.append(("Tax charged", "None"))
    if said.get("place_of_supply"):
        rows.append(("Place of supply", f"{said['place_of_supply']['name']} ({said['place_of_supply']['code']})".strip()))
    rows.append(("Tax payable on reverse charge", "Yes" if said["tax_payable_on_reverse_charge"] else "No"))

    parties = Table([[Paragraph(_party(said["supplier"], "Supplier"), body), Paragraph(_party(said["recipient"], "Recipient"), body)]],
                    colWidths=[89 * mm, 89 * mm])
    parties.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0)]))
    table = Table([["Particular", "Stated"]] + [[Paragraph(escape(a), body), Paragraph(escape(str(b)), body)] for a, b in rows],
                  colWidths=[62 * mm, 116 * mm], repeatRows=1)
    table.setStyle(TableStyle(pdf_style.data_table_style(font_size=9, padding=4)))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm, leftMargin=16 * mm, rightMargin=16 * mm,
                            title=f"{said['title']} {said['document_no']}")
    numbered(doc, [
        Paragraph(escape(said["title"]), styles["doc_title"]), Paragraph(f"{escape(said['section'])}, {escape(said['rule'])}", small),
        Spacer(1, 8), parties, Spacer(1, 10), table, Spacer(1, 28),
        KeepTogether([Paragraph(f"For {escape(said['supplier'].get('name') or '')}", body), Spacer(1, 26),
                      Paragraph("Authorised signatory", small)])])
    return buf.getvalue()
