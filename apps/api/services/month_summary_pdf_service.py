"""A client's month on one page, drawn (POST-B-181).

IT IS THE PRACTICE'S OWN DOCUMENT, so it wears the practice's own name, logo and colour, the ones on Settings. The figures are worked out nowhere in here: the page handed over
holds every one of them. It is ONE page whatever is on it: what does not fit at full size is drawn a little smaller, never left out and never carried to a second page.
"""
from __future__ import annotations

import io
from typing import Any, Mapping, Optional
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, KeepInFrame, SimpleDocTemplate, Spacer, TableStyle

from domain.day_text import day_text
from domain.practice.month_summary import rupees
from services import invoice_pdf_service, pdf_style, practice_mail_service
from services.pdf_page_furniture import numbered
from services.pdf_style import Paragraph, Table

_MARGIN = 15 * mm
_WIDTH = A4[0] - 2 * _MARGIN - 12          # the frame keeps 6 points of its own on each side
_GAP = 6 * mm
_HALF = (_WIDTH - _GAP) / 2


def _cell(text: object, look: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(str(text)), look)


def _looks(accent: Any) -> dict[str, ParagraphStyle]:
    base = pdf_style.paragraph_styles()
    return {**base, "right": ParagraphStyle("month_right", parent=base["body"], alignment=2), "bold": ParagraphStyle("month_bold", parent=base["body"], fontName=pdf_style.FONT_BOLD),
            "bold_right": ParagraphStyle("month_bold_right", parent=base["body"], fontName=pdf_style.FONT_BOLD, alignment=2),
            "small_right": ParagraphStyle("month_small_right", parent=base["small"], alignment=2),
            "name": ParagraphStyle("month_name", parent=base["doc_title"], alignment=0, fontSize=17, leading=21, textColor=accent or pdf_style.C_INK),
            "practice": ParagraphStyle("month_practice", parent=base["section"], alignment=2, spaceBefore=0)}


def _table(rows: list[list], widths: list[float], *, total: bool = False) -> Table:
    drawn = Table(rows, colWidths=widths)
    style: list[tuple] = [("LINEBELOW", (0, 0), (-1, -1), 0.4, pdf_style.C_BORDER), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                          ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    if total:
        style.append(("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), pdf_style.C_MUTED))
    drawn.setStyle(TableStyle(style))
    return drawn


def _filings(part: Mapping[str, Any], nothing: str, look: dict) -> list:
    rows = part.get("rows") or []
    if not rows:
        return [_cell(nothing, look["body"])]
    return [_table([[[_cell(r["what"], look["body"]), _cell(f"Due {day_text(r['due'])}", look["note"])], _cell(r["said"], look["right"] if r["done"] else look["bold_right"])] for r in rows],
                   [_HALF * 0.62, _HALF * 0.38])]


def _amounts(pairs: list[tuple[str, int]], look: dict) -> Table:
    return _table([[_cell(name, look["body"]), _cell(rupees(paise), look["right"])] for name, paise in pairs], [_HALF * 0.62, _HALF * 0.38])


def _gst(page: Mapping[str, Any], look: dict) -> list:
    part = page["gst"]
    out: list = [_cell("GST", look["section"]), *_filings(part, f"No GST return fell due in {page['month_words']}.", look)]
    figures = part.get("figures")
    if figures:
        out += [Spacer(1, 4), _cell(f"GSTR-3B filed for {part['for_month']}", look["note"]),
                _amounts([("Tax on sales", figures["tax_paise"]), ("Credit on purchases", figures["credit_paise"]), ("Paid in cash", figures["cash_paise"])], look)]
    return out


def _tds(page: Mapping[str, Any], look: dict) -> list:
    part = page["tds"]
    out: list = [_cell("TDS", look["section"]), *_filings(part, f"No TDS date fell in {page['month_words']}.", look)]
    if "paid_paise" in part:
        out += [Spacer(1, 4), _amounts([(f"Deposited in {page['month_words']}", part["paid_paise"]), (f"Deducted in {part['month']}, other than from salaries", part["deducted_paise"]),
                                        ("Of that, still to be deposited", part["left_paise"])], look)]
    return out


def _expenses(page: Mapping[str, Any], look: dict) -> list:
    part = page["expenses"]
    head = [_cell("Where the money went", look["section"])]
    if not part["rows"]:
        return [*head, _cell(f"No expense is in the books for {page['month_words']}.", look["body"])]
    widths = [_HALF * 0.46, _HALF * 0.27, _HALF * 0.27]
    rows = [[_cell("", look["small"]), _cell("This month", look["small_right"]), _cell("Month before", look["small_right"])]]
    rows += [[_cell(r["name"], look["body"]), _cell(rupees(r["paise"]), look["right"]), _cell(rupees(r["before_paise"]), look["small_right"])] for r in part["rows"]]
    if part["others_paise"]:
        rows.append([_cell("Everything else", look["body"]), _cell(rupees(part["others_paise"]), look["right"]), _cell("", look["small"])])
    rows.append([_cell("All expenses", look["bold"]), _cell(rupees(part["total_paise"]), look["bold_right"]), _cell(rupees(part["before_total_paise"]), look["small_right"])])
    return [*head, _table(rows, widths, total=True)]


def _owed(page: Mapping[str, Any], look: dict) -> list:
    part = page["receivables"]
    head = [_cell("What your customers owe", look["section"])]
    if not part["total_paise"]:
        return [*head, _cell(f"No customer owed anything on {day_text(part['as_on'])}.", look["body"])]
    rows = [[_cell(r["age"], look["body"]), _cell(rupees(r["paise"]), look["right"])] for r in part["rows"]]
    rows.append([_cell(f"In all, on {day_text(part['as_on'])}", look["bold"]), _cell(rupees(part["total_paise"]), look["bold_right"])])
    return [*head, _table(rows, [_HALF * 0.62, _HALF * 0.38], total=True), *([_cell(part["note"], look["small"])] if part.get("note") else [])]


def _to_fix(page: Mapping[str, Any], look: dict, accent: Any) -> list:
    points = page.get("points") or []
    rows: list[list[Any]] = [[_cell(f"{n}.", look["bold"]), _cell(text, look["body"])] for n, text in enumerate(points, 1)] or [["", _cell("Nothing needs doing this month.", look["body"])]]
    box = Table([[_cell("What needs doing", look["section"]), ""], *rows], colWidths=[8 * mm, _WIDTH - 8 * mm])
    box.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0)), ("BACKGROUND", (0, 0), (-1, -1), pdf_style.C_PAGE_BG), ("LINEBEFORE", (0, 0), (0, -1), 2.5, accent or pdf_style.C_INK),
                             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [box]


def _side_by_side(left: list, right: list) -> Table:
    pair = Table([[left, "", right]], colWidths=[_HALF, _GAP, _HALF])
    pair.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return pair


def draw_month(page: Mapping[str, Any], firm_id: Optional[str]) -> bytes:
    """The page as a PDF of exactly one page."""
    brand = invoice_pdf_service._load_branding(firm_id)
    accent = invoice_pdf_service._accent_colour(brand.get("primary_color"))
    look, practice = _looks(accent), practice_mail_service.practice_sender(str(firm_id or ""))[0] or "Your accountant"
    logo = invoice_pdf_service._logo_of(brand)
    top = Table([[logo or "", _cell(practice, look["practice"])]], colWidths=[_WIDTH / 2, _WIDTH / 2])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story: list = [top, HRFlowable(width="100%", thickness=0.6, color=pdf_style.C_BORDER_STRONG, spaceBefore=2, spaceAfter=6),
                   _cell(page["client_name"], look["name"]), _cell(f"{page['month_words']} on one page", look["doc_subtitle"]), Spacer(1, 6)]
    if page.get("note"):
        story += [_cell(page["note"], look["body"]), Spacer(1, 6)]
    story += [*_to_fix(page, look, accent), Spacer(1, 8), _side_by_side(_gst(page, look), _tds(page, look)), Spacer(1, 8),
              _side_by_side(_expenses(page, look), _owed(page, look)), Spacer(1, 8),
              _cell(f"From the books as they stood on {day_text(page['made_on'])}. Amounts in whole rupees; what customers owe is as on that day and not as at the month's end. "
                    "This page is not a filed return or an audit report.", look["note"])]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=_MARGIN, bottomMargin=_MARGIN, leftMargin=_MARGIN, rightMargin=_MARGIN,
                            title=f"{page['month_words']}: {page['client_name']}", author=practice)
    numbered(doc, [KeepInFrame(_WIDTH, A4[1] - 2 * _MARGIN - 14, story, mode="shrink", hAlign="LEFT")])
    return buf.getvalue()
