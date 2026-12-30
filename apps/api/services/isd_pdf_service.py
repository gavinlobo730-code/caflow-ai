"""The printed papers of an Input Service Distributor (POST-B-102): its invoice and credit note (Rule 54(1)), and the invoice or credit note by which another registration of the State
hands it the credit of a reverse-charge service (Rule 54(1A)).

Each prints the particulars its rule lists, from what was stored when it was issued, and works nothing out. The issuer is the CLIENT, as the registration that issued it has the address;
the practice is no party to it and is not named.
"""
from __future__ import annotations

import io
from typing import Any, Mapping, Sequence
from xml.sax.saxutils import escape

from fastapi import HTTPException
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, SimpleDocTemplate, Spacer, TableStyle

from core.db_provider import privileged_for
from domain.day_text import day_text
from domain.gst import isd
from domain.gst.eway_upload_file import STATES
from domain.money_sentence import rupee_text
from domain.money_text import percent_text
from services import invoice_pdf_service, pdf_style
from services.pdf_page_furniture import numbered
from services.pdf_style import Paragraph, Table

#: "clearly indicating in such invoice that it is issued only for distribution of input tax credit" (Rule 39(1)).
ONLY_TO_DISTRIBUTE = "This is issued only for distribution of input tax credit."

_HEAD_NAMES = {"igst": "Integrated tax", "cgst": "Central tax", "sgst": "State or UT tax", "cess": "Cess"}


def _rs(paise: Any) -> str:
    return rupee_text(int(paise or 0), "Rs. ")


def _the_client(db, firm_id: str, client_id: str) -> dict:
    rows = (db.table("clients").select("id, client_name, legal_name, gstin, pan, state_code, address_line1, address_line2, city, state, pincode").eq("id", client_id)
            .eq("firm_id", firm_id).limit(1).execute().data or [])
    if not rows:
        raise HTTPException(status_code=404, detail="Document not found.")
    return rows[0]


def _place(db, firm_id: str, client: dict, key: str) -> dict:
    """One establishment of the client as a party: a GSTIN with that registration's own address, or a State with no registration in it."""
    name = client.get("legal_name") or client.get("client_name") or ""
    if len(key) == 2:
        return {"name": name, "address": [STATES.get(key, key)], "gstin": None}
    main = str(client.get("gstin") or "").strip().upper()
    said = invoice_pdf_service._supplier_under_registration(db, firm_id, client, None if key == main else key)
    return {"name": name, "address": invoice_pdf_service._address_lines(said), "gstin": key}


def _party(p: Mapping[str, Any], heading: str) -> str:
    lines = [f"<b>{escape(heading)}</b>", escape(p["name"]), *(escape(str(a)) for a in p["address"]), f"GSTIN: {escape(p['gstin'])}" if p.get("gstin") else "Not registered under GST"]
    return "<br/>".join(lines)


def _paper(title: str, rule: str, issuer: Mapping[str, Any], parties: Sequence[tuple[str, Mapping[str, Any]]], facts: Sequence[tuple[str, str]], figures: Sequence[Sequence[str]],
           widths: Sequence[float], says: Sequence[str]) -> bytes:
    styles = pdf_style.paragraph_styles()
    body, small = styles["body"], styles["small"]
    who = Table([[Paragraph(_party(p, heading), body) for heading, p in parties]], colWidths=[89 * mm] * len(parties))
    who.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0)]))
    said = Table([["Particular", "Stated"]] + [[Paragraph(escape(a), body), Paragraph(escape(b), body)] for a, b in facts], colWidths=[62 * mm, 116 * mm], repeatRows=1)
    said.setStyle(TableStyle(pdf_style.data_table_style(font_size=9, padding=4)))
    sums = Table([list(row) for row in figures], colWidths=[w * mm for w in widths], repeatRows=1)
    sums.setStyle(TableStyle([*pdf_style.data_table_style(font_size=9, padding=4), ("ALIGN", (1, 0), (-1, -1), "RIGHT"), *pdf_style.emphasis_row(len(figures) - 1)]))
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm, leftMargin=16 * mm, rightMargin=16 * mm, title=title)
    numbered(doc, [
        Paragraph(escape(title), styles["doc_title"]), Paragraph(escape(rule), small), *(Paragraph(escape(s), body) for s in says), Spacer(1, 8), who, Spacer(1, 10), said, Spacer(1, 10), sums,
        Spacer(1, 28), KeepTogether([Paragraph(f"For {escape(issuer['name'])}", body), Spacer(1, 26), Paragraph("Authorised signatory", small)])])
    return buf.getvalue()


def _only(query: Any) -> dict:
    rows = query.limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Document not found.")
    return rows[0]


def isd_document_page(db, firm_id: str, client_id: str, document_id: str) -> tuple[bytes, str]:
    """(the page, its number) of an Input Service Distributor invoice or credit note issued here. One received from a distributor kept elsewhere is that distributor's own paper."""
    server = privileged_for(db)
    row = _only(server.table("isd_documents").select(
        "id, isd_gstin, recipient, kind, document_no, document_date, against_id, cancelled_at, eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, eligible_cess_paise, "
        "ineligible_igst_paise, ineligible_cgst_paise, ineligible_sgst_paise, ineligible_cess_paise").eq("id", document_id).eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("origin", "issued"))
    client = _the_client(db, firm_id, client_id)
    issuer = _place(db, firm_id, client, row["isd_gstin"])
    back = row["kind"] == isd.CREDIT_NOTE
    title = f"Input Service Distributor {'credit note' if back else 'invoice'}"
    facts = [("Number", row["document_no"]), ("Date of issue", day_text(str(row["document_date"])[:10]))]
    if row.get("against_id"):
        first = _only(server.table("isd_documents").select("id, document_no, document_date").eq("id", row["against_id"]).eq("firm_id", firm_id).eq("client_id", client_id))
        facts.append(("Against invoice", f"{first['document_no']} of {day_text(str(first['document_date'])[:10])}"))
    eligible, ineligible = isd.Credit.of(row, "eligible_"), isd.Credit.of(row, "ineligible_")
    heads = [h for h in isd.HEADS if getattr(eligible, h) or getattr(ineligible, h)]
    verb = "reduced" if back else "distributed"
    figures = [["Tax", f"Eligible credit {verb}", f"Ineligible credit {verb}", "Total"],
               *[[_HEAD_NAMES[h], _rs(getattr(eligible, h)), _rs(getattr(ineligible, h)), _rs(getattr(eligible, h) + getattr(ineligible, h))] for h in heads],
               ["Total", _rs(eligible.total), _rs(ineligible.total), _rs(eligible.total + ineligible.total)]]
    says = [ONLY_TO_DISTRIBUTE] + (["This document was cancelled."] if row.get("cancelled_at") else [])
    page = _paper(title, "Rule 54(1), Central Goods and Services Tax Rules, 2017", issuer,
                  [("Input Service Distributor", issuer), ("Recipient of the credit", _place(db, firm_id, client, row["recipient"]))], facts, figures, (40, 46, 46, 46), says)
    return page, str(row["document_no"])


def rule_54_1a_page(db, firm_id: str, client_id: str, transfer_id: str) -> tuple[bytes, str]:
    """(the page, its number) of the document that transfers a reverse-charge service's credit to the distributor."""
    server = privileged_for(db)
    row = _only(server.table("isd_transfers").select(
        "id, from_gstin, isd_gstin, kind, document_no, document_date, against_id, supplier_gstin, supplier_name, supplier_invoice_no, taxable_paise, igst_paise, cgst_paise, sgst_paise, "
        "cess_paise, items, cancelled_at").eq("id", transfer_id).eq("firm_id", firm_id).eq("client_id", client_id))
    client = _the_client(db, firm_id, client_id)
    issuer = _place(db, firm_id, client, row["from_gstin"])
    back = row["kind"] == isd.CREDIT_NOTE
    facts = [("Number", row["document_no"]), ("Date of issue", day_text(str(row["document_date"])[:10])),
             ("Supplier of the common service", f"{row.get('supplier_name') or 'Not recorded'}, {'GSTIN ' + row['supplier_gstin'] if row.get('supplier_gstin') else 'no GSTIN'}"),
             ("Supplier's credit note" if back else "Supplier's invoice", row.get("supplier_invoice_no") or "Not recorded")]
    if row.get("against_id"):
        first = _only(server.table("isd_transfers").select("id, document_no, document_date").eq("id", row["against_id"]).eq("firm_id", firm_id).eq("client_id", client_id))
        facts.append(("Against", f"{first['document_no']} of {day_text(str(first['document_date'])[:10])}"))
    heads = [h for h in isd.HEADS if int(row.get(f"{h}_paise") or 0)]
    figures = [["Service code", "Taxable value", "Rate", *(_HEAD_NAMES[h] for h in heads)],
               *[[str(i.get("hsn_sac") or ""), _rs(i.get("taxable_paise")), percent_text(i.get("gst_rate_bps")), *(_rs(i.get(f"{h}_paise")) for h in heads)]
                 for i in row.get("items") or []],
               ["Total", _rs(row["taxable_paise"]), "", *(_rs(row[f"{h}_paise"]) for h in heads)]]
    page = _paper(f"{'Credit note' if back else 'Invoice'} to transfer the credit of a common input service", "Rule 54(1A), Central Goods and Services Tax Rules, 2017", issuer,
                  [("Issued by", issuer), ("Input Service Distributor", _place(db, firm_id, client, row["isd_gstin"]))], facts, figures,
                  (32, 38, 18, *([90 / max(len(heads), 1)] * len(heads))), ["This document was cancelled."] if row.get("cancelled_at") else [])
    return page, str(row["document_no"])
