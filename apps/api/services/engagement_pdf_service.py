"""
Engagement letter PDF rendering.

Converts the rendered HTML content of an engagement letter into a PDF document
suitable for emailing to the prospective client as an attachment.

CGST Act Section 31 requires written engagement documentation before service
commencement — this PDF is that written record.

All monetary values in the letter are rendered upstream (integer paise →
display string by routers.engagement_letters._format_fee); this module performs
NO arithmetic on amounts — it only typesets the already-rendered HTML.
"""
import io
import logging

from services import pdf_style

logger = logging.getLogger("caflow.services")


def _pdf_safe(html: str) -> str:
    """
    The Indian Rupee sign (₹, U+20B9) is absent from the PDF core fonts
    (Helvetica/Times), so it renders as a missing-glyph box. Substitute the
    universally supported "Rs." prefix for the PDF copy only — the email body
    keeps the ₹ glyph, which every modern email client renders correctly.
    """
    return (html or "").replace("₹", "Rs. ")


# A minimal, print-friendly wrapper. xhtml2pdf supports a CSS subset; these
# rules are all within it. The letter content itself is a trusted HTML fragment
# produced from our own templates (h2/h3/p/ul/li/strong/br).
# The page number is a STATIC FRAME rather than a `canvasmaker`, because this
# is the one document rendered by xhtml2pdf and not by reportlab: `pdf:pagecount`
# is resolved on a second pass by xhtml2pdf itself, which is the same two-pass
# reason `services/pdf_page_furniture.NumberedCanvas` exists on the other side.
# Same furniture, same words, two renderers — and deliberately nothing in the
# margin but the number, for the reason that module records.
_WRAPPER = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<style>
  @page {{ size: a4; margin: 2cm;
    @frame footer_frame {{ -pdf-frame-content: pageFooter;
                           left: 2cm; right: 2cm; bottom: 1cm; height: 1cm; }}
  }}
  body {{ font-family: Helvetica, Arial, sans-serif; font-size: 11pt;
          color: {body_ink}; line-height: 1.5; }}
  h2 {{ font-size: 16pt; margin: 0 0 12pt 0; }}
  h3 {{ font-size: 12pt; margin: 14pt 0 4pt 0; }}
  ul {{ margin: 4pt 0 8pt 18pt; }}
  li {{ margin: 2pt 0; }}
  p  {{ margin: 6pt 0; }}
  #pageFooter {{ text-align: right; font-size: 7.5pt; color: {footer_ink}; }}
</style>
</head>
<body>
<div id="pageFooter">Page <pdf:pagenumber> of <pdf:pagecount></div>
{body}</body>
</html>"""


def render_engagement_pdf(content_html: str, engagement_number: str) -> tuple[bytes, str]:
    """
    Render the engagement letter HTML to PDF bytes.

    Returns (pdf_bytes, suggested_filename).
    Raises RuntimeError on failure so the caller can decide how to degrade
    (e.g. fall back to a body-only email).
    """
    return render_letter_pdf(content_html), f"engagement-letter-{engagement_number or 'draft'}.pdf"


def render_letter_pdf(content_html: str) -> bytes:
    """Any letter of the practice's as PDF bytes, on the engagement letter's page. Raises RuntimeError where it cannot be drawn."""
    from xhtml2pdf import pisa  # lazy import — keeps app start-up light

    # The colours come from services/pdf_style, the one palette every document
    # in this product shares. This letter used #1a1a1a body and #737373 footer
    # — two more greys in a set that already had three, and neither was a
    # colour anybody had reasoned about.
    document = _WRAPPER.format(
        body=_pdf_safe(content_html),
        body_ink=pdf_style.BODY,
        footer_ink=pdf_style.HINT,
    )
    buf = io.BytesIO()
    result = pisa.CreatePDF(src=document, dest=buf, encoding="utf-8")
    if result.err:
        raise RuntimeError(f"letter PDF generation failed ({result.err} errors)")
    return buf.getvalue()
