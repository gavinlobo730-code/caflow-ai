"""The signed copy of an accepted document: the document's own pages, then one audit page (POST-A-202).

The audit page says what was accepted (the document's name and the SHA-256 of its bytes, the same fingerprint taken when the link was
made), who typed their name, when (as the Indian time), from which address and in what browser, and what kind of acceptance this is:
click-to-accept consent through a link, NOT an Aadhaar eSign and NOT a digital signature certificate. Which documents need a statutory
signature is decided document by document by the CA; this page claims nothing more than what happened.

The original pages are copied as they are (pypdf), so the copy's first pages are byte-for-byte the document's content; the audit page
is drawn with the shared PDF style (one palette, the paragraph class that never prints the rupee sign as a box).
"""
from __future__ import annotations

import hashlib
import io
from datetime import datetime, timezone
from typing import Optional
from xml.sax.saxutils import escape

#: The kind of acceptance, worded once for the audit page and the public page.
KIND_SENTENCE = ("This is click-to-accept consent given through a link sent by the firm. It is not an Aadhaar eSign and not a "
                 "digital signature certificate.")


def fingerprint(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _ist_text(moment: Optional[str]) -> str:
    from core.ist_clock import IST
    try:
        at = datetime.fromisoformat(str(moment).replace("Z", "+00:00"))
    except ValueError:
        return str(moment or "")
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(IST).strftime("%d %b %Y, %H:%M IST")


def audit_page(*, firm_name: str, document_name: str, document_sha256: str, accepted_by: str, accepted_at: str,
               ip: Optional[str], user_agent: Optional[str], request_id: str) -> bytes:
    """The one audit page, as a PDF of one page."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Spacer, TableStyle
    from services.pdf_style import Paragraph, Table, data_table_style, paragraph_styles

    styles = paragraph_styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
                            title="Record of acceptance")
    rows = [
        ["Document", document_name],
        ["Fingerprint (SHA-256 of the document's bytes)", document_sha256],
        ["Accepted by (name typed)", accepted_by],
        ["Accepted at", _ist_text(accepted_at)],
        ["Address seen by the firm's server", ip or "Not recorded"],
        ["Browser", (user_agent or "Not recorded")[:300]],
        ["Request", request_id],
    ]
    table = Table([["What", "Recorded"]] + [[Paragraph(escape(a), styles["small"]), Paragraph(escape(str(b)), styles["body"])] for a, b in rows],
                  colWidths=[62 * mm, 112 * mm], repeatRows=1)
    table.setStyle(TableStyle(data_table_style(font_size=8, padding=4)))
    doc.build([
        Paragraph("Record of acceptance", styles["doc_title"]),
        Paragraph(f"Kept by {escape(firm_name)}", styles["doc_subtitle"]),
        Spacer(1, 8 * mm),
        Paragraph("The pages before this one are the document as it was when the link was made; its fingerprint is below.",
                  styles["body"]),
        Spacer(1, 4 * mm),
        table,
        Spacer(1, 6 * mm),
        Paragraph(KIND_SENTENCE, styles["note"]),
    ])
    return buf.getvalue()


def signed_copy(original: bytes, page: bytes) -> bytes:
    """The document's pages followed by the audit page, as one PDF."""
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    for part in (original, page):
        for p in PdfReader(io.BytesIO(part)).pages:
            writer.add_page(p)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
