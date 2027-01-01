"""
GST-compliant invoice PDF generation.

TWO documents are rendered here, and their SUPPLIERS are different parties:

  * the practice's own FEE invoice (`fee_invoices`) — the CA firm supplies and
    the client receives.  build_invoice_pdf() / get_invoice_pdf()
  * the client's own SALES invoice (`client_sales_invoices`) — the CLIENT
    supplies and the client's CUSTOMER receives.  build_sales_invoice_pdf() /
    get_sales_invoice_pdf()

One builder used to render both, and it named the FIRM as supplier. Every
client sales invoice therefore went out under the CA practice's name, GSTIN and
PAN — on four paths (the Download PDF button, the invoice email, the dunning
chasers in collections_service, and the client portal). The customer then held
a tax invoice whose stated supplier never made the supply: input tax credit
claimed against that GSTIN has nothing to match in GSTR-2B, and the claim
fails — while the same invoice was reported to GSTR-1 under the CLIENT's GSTIN
(`_client_gstin` in services/gst_from_books), so the printed document and the filed
return disagreed about who made the supply.

The two documents are separated here. The fee invoice keeps its layout, the SAC
the retired fee engine printed and its synthetic engagement row; it changes in exactly two
ways, both shared with the fix and neither a behaviour it relied on: the party
blocks now print the city/state/pincode the rows already carried (Rule 46(a),
(e)), and the printed tax rate is derived rather than the constant 18 — which
for a fee invoice at 18% renders identically.

Mandatory tax invoice particulars per Rule 46, CGST Rules 2017 (under
Section 31, CGST Act 2017), and where each one comes from:

  (a)     supplier name, address, GSTIN   fee: firms row / sale: clients row
  (b)     consecutive serial number       invoice_no
  (c)     date of issue                   invoice_date
  (e)(f)  recipient name, address, GSTIN  fee: clients row / sale: customers row
  (g)     HSN or SAC                      the LINE's own hsn_sac
  (h)     quantity and unit               the line's quantity and unit
  (i)(j)  taxable value                   the line's taxable_amount_paise
  (l)     rate and amount of tax per head the line's gst_rate_bps, else derived
                                          from the stored heads — never a constant
  (n)     place of supply (inter-State)   supply_state_code
  (p)     reverse-charge statement        is_reverse_charge
  (q)     signature of the SUPPLIER       "For <supplier>"
  (r)     QR code with embedded IRN       einvoice_records.irn / qr_data, and
                                          ONLY where status == "generated" —
                                          see _einvoice_particulars()

Nothing is invented. A particular that is not held is left blank and named in a
"Not recorded" note under the table — the house style used elsewhere for
statutory data a human has to supply (payroll `statutory_gaps`, vendor
`msme_status`). A plausible substitute on a tax invoice is not a cosmetic
defect: it is a wrong statutory document in the recipient's hands.

All monetary values arrive as integer paise and are formatted for display only
— no float arithmetic is performed on amounts. Tax RATES are held in basis
points and are likewise formatted by integer arithmetic.
"""
from domain.day_text import day_text
from domain.firm import identity as firm_identity
from domain.accounting import opening_documents as _opening
from domain.gst import ecommerce_operator, supply_document
import io
import logging
import re
from typing import Optional
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import (
    Image, SimpleDocTemplate, Spacer, TableStyle,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing

from services import pdf_style
from services.pdf_style import Paragraph, Table

from domain.branding.invoice_layout import DEFAULT_LAYOUT, InvoiceLayout, layout_from_row
from domain.currency.document_currency import document_currency_from_row
from domain.currency.lines_in_rupees import in_rupees, is_foreign
from domain.money_text import minor_units_text
from domain.tcs import collection as tcs_collection
from services import client_invoice_look_service
from services.client_gst_turnover_service import highest_turnover_within_rule_48_4

logger = logging.getLogger("caflow.services")

# THE CODE THE RETIRED FEE ENGINE PRINTED on every fee invoice it raised (`fee_invoices`, read-only history since POST-B-193).
# A reprint reproduces the document as it was issued, so it prints the same code; that page says the bills are a record and
# nothing there is changed. GSTN's HSN and SAC master names 998211 "Legal advisory and representation services concerning
# criminal law", which is why the practice now bills on the sales engine under the code a Partner chooses for each billing
# schedule (POST-A-606, `domain/billing/practice_sac.py`). It is never printed on a client's sales invoice: what the client sells
# is not what the CA sells, and nothing else may use it.
from core.ist_clock import ist_day_iso, ist_today
from domain.reporting.pdf_money import rupees_paise

RETIRED_FEE_ENGINE_SAC = "998211"


def _paise_to_rupee_str(paise: int) -> str:
    """Format integer paise as rupees string, e.g. 123456 -> '1,234.56'.

    Delegates to `domain/reporting/pdf_money` — this used to be
    `f"{paise // 100:,}.{paise % 100:02d}"`, which groups the WESTERN way
    (1,234,567 against D6's 12,34,567) and inverts a negative, because `//`
    floors and `%` follows it: -1 paise came out as "-1.99".
    """
    return rupees_paise(paise)


# The amount in words MOVED to domain/reporting/amount_words.py when the
# payslip came to need the same sentence — one implementation, imported here,
# rather than two that drift. Re-exported under this name because the invoice
# tests and this module's own callers import it from here.
#
# The move also fixed the crore group: it was read by a three-digit renderer,
# so an invoice over ₹999 crore read "Ten Hundred Crore" and one over ₹20,000
# crore raised IndexError out of the PDF builder.
from domain.branding import image_source  # noqa: E402
from domain.reporting.amount_words import amount_in_words  # noqa: E402,F401
from services.pdf_page_furniture import numbered  # noqa: E402


def _state_code(gstin: Optional[str]) -> Optional[str]:
    if gstin and len(gstin) >= 2 and gstin[:2].isdigit():
        return gstin[:2]
    return None


# ── Rates: basis points in, a percentage label out (integer arithmetic only) ──
#
# A rate is stored in basis points (gst_rate_bps: 1800 = 18.00%). Internally we
# carry thousandths of a percent ("millipct") so that halving an odd rate for
# the CGST/SGST split stays exact: 0.25% = 250 millipct, half = 125 = 0.125%.

_MILLIPCT_PER_BPS = 10


def _pct_label(millipct: int) -> str:
    """18000 -> '18', 2500 -> '2.5', 125 -> '0.125'. Display only."""
    whole, frac = divmod(int(millipct), 1000)
    if frac == 0:
        return str(whole)
    return f"{whole}.{frac:03d}".rstrip("0")


def _rate_from_amounts(taxable_paise: int, tax_paise: int) -> Optional[int]:
    """The rate ACTUALLY charged, in millipct, derived from the stored amounts.

    CGST Rule 46(l) requires the rate of tax charged — so where no stored rate
    is held, it is computed from the money that was charged rather than assumed.
    Integer arithmetic, rounded half up. None when it cannot be computed.
    """
    taxable_paise = int(taxable_paise or 0)
    tax_paise = int(tax_paise or 0)
    if taxable_paise <= 0 or tax_paise <= 0:
        return None
    return (tax_paise * 100_000 + taxable_paise // 2) // taxable_paise


def _line_rate(line: dict) -> Optional[int]:
    """A single line's GST rate in millipct: its stored gst_rate_bps where it has
    one, otherwise the rate its own tax heads work out to. None when neither is
    available (a nil-rated or exempt line carries no rate to print)."""
    bps = line.get("gst_rate_bps")
    # gst_rate_bps is INTEGER NOT NULL on client_sales_invoice_lines (migration
    # 050). Anything else — absent, or a legacy row that predates the column —
    # falls through to the rate this line's own tax works out to, which is an
    # answer rather than a guess, so there is nothing here to swallow.
    if isinstance(bps, int) and not isinstance(bps, bool):
        return bps * _MILLIPCT_PER_BPS
    return _rate_from_amounts(
        line.get("taxable_amount_paise", 0),
        (int(line.get("cgst_paise", 0) or 0)
         + int(line.get("sgst_paise", 0) or 0)
         + int(line.get("igst_paise", 0) or 0)),
    )


def _document_rate(lines: list, taxable_paise: int, gst_paise: int) -> Optional[int]:
    """The ONE rate the summary rows may state, in millipct, or None.

    Rule 46(l) is the rate of tax charged. A mixed-rate invoice has no single
    rate: blending 5% and 18% into "5.75%" states a rate nobody charged, so the
    summary rows drop the rate entirely and each LINE states its own instead.
    Where the lines say nothing about their rate, the rate the stored heads work
    out to is the rate charged, and that is what is printed.
    """
    known = {r for r in (_line_rate(line) for line in (lines or [])) if r is not None}
    if len(known) > 1:
        return None
    header = _rate_from_amounts(taxable_paise, gst_paise)
    if len(known) == 1:
        rate = known.pop()
        # A stored rate that contradicts the money charged is not printed either.
        return rate if (header is None or rate == header) else None
    return header


def _qty_label(value) -> str:
    """quantity is NUMERIC(10,3): '2.500' -> '2.5', 1 -> '1', None -> ''."""
    if value is None:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


# ── Parties ──────────────────────────────────────────────────────────────────

_STATE_NAMES: dict[str, str] = {}


def _state_name(code: Optional[str]) -> Optional[str]:
    """State name for a 2-digit GST state code (Rule 46(n) wants the name of the
    State alongside its code). Derived from the canonical map in domain.validators
    — the first name for a code is the canonical one, the rest are aliases."""
    if not code:
        return None
    if not _STATE_NAMES:
        from domain.validators import INDIAN_STATE_CODES
        for name, c in INDIAN_STATE_CODES.items():
            _STATE_NAMES.setdefault(c, " ".join(
                w if w in ("and", "&") else w.capitalize() for w in name.split()))
    return _STATE_NAMES.get(str(code).strip())


# ── Rule 46(r): the IRN and its signed QR ────────────────────────────────────
#
# WHAT MAY BE PRINTED, AND WHAT MAY NEVER BE
#     An IRN is minted by the Invoice Registration Portal and nothing else. This
#     application PREPARES e-invoices (CLAUDE.md: "prepare-only e-invoice/e-way/
#     XBRL rails"); domain/income_tax/einvoice_service.record_irn_generated
#     exists to record that "CA has generated IRN on the government portal", and
#     it is the only writer of `irn`, `ack_number`, `ack_date` and `qr_data`. It
#     sets status "generated".
#
#     So a record at status "generated" carries a REAL IRN the CA obtained from
#     the IRP, and printing it is Rule 46(r). A record at any other status
#     carries none, and inventing or simulating one would put a fabricated
#     statutory particular on a document that goes to the recipient — the same
#     line the filing demo holds, for the same reason.
#
#     The QR is rendered from the IRP's own signed payload, verbatim. It is not
#     built from the invoice's fields: the whole value of the QR is that it
#     carries the portal's signature, and a QR this application composed would
#     scan and verify as nothing.
_EINVOICE_GENERATED = "generated"


def _einvoice_particulars(record: Optional[dict]) -> dict:
    """The Rule 46(r) fields, or {} when there is no real IRN to print."""
    if not record or record.get("status") != _EINVOICE_GENERATED:
        return {}
    if not record.get("irn"):
        # "generated" with no IRN is a contradiction, and the safe reading is
        # that nothing was generated.
        return {}
    return {
        "irn": str(record["irn"]).strip(),
        "ack_number": (record.get("ack_number") or "") and str(record["ack_number"]).strip(),
        "ack_date": ist_day_iso(record.get("ack_date")),
        "qr_data": record.get("qr_data") or None,
    }


def _qr_flowable(qr_data: Optional[str]):
    """The IRP's signed QR payload as a drawing, or None.

    Returns None rather than raising: a PDF that fails to render is worse than
    one missing a QR, and the IRN itself is printed either way.
    """
    if not qr_data:
        return None
    try:
        widget = qr.QrCodeWidget(str(qr_data))
        bounds = widget.getBounds()
        w, h = bounds[2] - bounds[0], bounds[3] - bounds[1]
        side = 28 * mm
        d = Drawing(side, side, transform=[side / w, 0, 0, side / h, 0, 0])
        d.add(widget)
        return d
    except Exception:                       # pragma: no cover - defensive
        logger.warning("caflow.invoice_pdf: could not render the e-invoice QR")
        return None


def _accent_colour(value: Optional[str]):
    """A branding colour as reportlab understands it, or None.

    The router validates #RRGGBB on the way in; this refuses anything else on
    the way out rather than trusting a row written before that validation, or
    by a migration. A bad colour is no colour — never a raised exception in a
    document builder.
    """
    text = str(value or "").strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", text):
        return None
    try:
        return colors.HexColor(text)
    except Exception:                       # pragma: no cover - defensive
        return None


# How long the PDF will wait for a branding image before giving up on it.
#
# THIS IS A NETWORK CALL INSIDE A DOCUMENT BUILDER, which is why the budget is
# small and the failure is silent. The API runs in Singapore and the asset is
# in Supabase storage; a logo that does not answer must cost an invoice a
# second, not a timeout. An invoice without a logo is still a valid Rule 46 tax
# invoice — one that never renders is not.
_IMAGE_TIMEOUT_SECONDS = 3.0
_MAX_IMAGE_BYTES = 2_000_000
#: How many redirects to follow by hand. Three is more than a storage bucket or
#: a CDN needs and few enough that a loop cannot burn the request budget.
_MAX_IMAGE_REDIRECTS = 3


def _remote_image(url: Optional[str], *, max_width_mm: float, max_height_mm: float):
    """A branding image as a flowable, or None. Never raises.

    Used for the firm's logo and for an uploaded UPI QR. Both are the
    SUPPLIER's own and both are optional, so every failure — no URL, a bad
    scheme, a slow host, an oversized file, an unreadable image — is None.
    """
    text = str(url or "").strip()
    problem = image_source.refusal(text)
    if problem:
        # A SERVER-SIDE FETCH OF A URL A USER TYPED, so where it points is a
        # decision and not a detail. `domain/branding/image_source.py` refuses a
        # private, loopback, link-local or metadata address, by literal and by
        # what the name resolves to; this used to fetch anything beginning
        # http(s), from a Singapore host inside a provider network.
        logger.warning("caflow.invoice_pdf: branding image refused — %s", problem)
        return None
    try:
        import httpx
        # REDIRECTS ARE FOLLOWED BY HAND, one hop at a time, re-asking the rule
        # before each. `follow_redirects=True` performs the next request before
        # anything can inspect where it went — which is the whole vector: a
        # perfectly public URL that 302s to 169.254.169.254.
        with httpx.Client(timeout=_IMAGE_TIMEOUT_SECONDS, follow_redirects=False) as client:
            res = client.get(text)
            for _hop in range(_MAX_IMAGE_REDIRECTS):
                if res.status_code not in (301, 302, 303, 307, 308):
                    break
                nxt = str(res.headers.get("location") or "").strip()
                if not nxt:
                    return None
                nxt = str(res.url.join(nxt))
                hop_problem = image_source.refusal(nxt)
                if hop_problem:
                    logger.warning(
                        "caflow.invoice_pdf: branding image redirect refused — %s",
                        hop_problem)
                    return None
                res = client.get(nxt)
            else:
                logger.warning("caflow.invoice_pdf: branding image redirected too many times")
                return None
        res.raise_for_status()
        blob = res.content
        if not blob or len(blob) > _MAX_IMAGE_BYTES:
            logger.warning("caflow.invoice_pdf: branding image is empty or too large")
            return None
        return _fitted(blob, max_width_mm=max_width_mm, max_height_mm=max_height_mm)
    except Exception:                       # noqa: BLE001 — see the docstring
        logger.warning("caflow.invoice_pdf: could not load the branding image")
        return None


def _fitted(blob: bytes, *, max_width_mm: float, max_height_mm: float):
    """A picture scaled to fit the box, never up: a 64px logo blown up to 40mm is worse than a small one."""
    img = Image(io.BytesIO(blob))
    scale = min(max_width_mm * mm / img.imageWidth, max_height_mm * mm / img.imageHeight, 1.0)
    img.drawWidth = img.imageWidth * scale
    img.drawHeight = img.imageHeight * scale
    return img


def _logo(url: Optional[str]):
    return _remote_image(url, max_width_mm=45, max_height_mm=18)


def _logo_of(brand: dict):
    """The supplier's logo: a client's is a file already read from its own folder, the practice's is the address on its branding."""
    if not brand.get("logo_bytes"):
        return _logo(brand.get("logo_url"))
    try:
        return _fitted(brand["logo_bytes"], max_width_mm=45, max_height_mm=18)
    except Exception:                       # noqa: BLE001 - a picture the page cannot draw costs the invoice its logo, never the invoice
        logger.warning("caflow.invoice_pdf: could not draw the client's logo")
        return None


def _place_of_supply_label(code: Optional[str]) -> Optional[str]:
    code = (str(code).strip() if code else "")
    if not code:
        return None
    name = _state_name(code)
    return f"{code} — {name}" if name else code


def _address_lines(row: dict) -> list[str]:
    """Address lines from whichever address columns the row carries: a single
    `address` (firms, customers) and/or address_line1/2 + city/state/pincode
    (clients). Rule 46(a)/(e) — address of the supplier and of the recipient."""
    lines: list[str] = []
    if row.get("address"):
        lines.append(str(row["address"]))
    for key in ("address_line1", "address_line2"):
        if row.get(key):
            lines.append(str(row[key]))
    tail = ", ".join(str(row[k]) for k in ("city", "state") if row.get(k))
    if row.get("pincode"):
        tail = f"{tail} - {row['pincode']}" if tail else str(row["pincode"])
    if tail:
        lines.append(tail)
    return lines


def _firm_party(firm: dict) -> dict:
    """The CA practice as a party — supplier of a FEE invoice, and nothing else.

    The GSTIN goes through `domain/firm/identity.gstin_of` because `public.firms`
    carries TWO columns for it and, until 17-09-2026, both screens wrote the one
    this module does not read — so a practice that had typed its GSTIN into
    Settings printed a tax invoice with no supplier GSTIN on it (CGST Rule 46(a)).
    """
    return {
        "name": firm.get("name") or firm.get("firm_name") or "Chartered Accountants",
        "address": _address_lines(firm),
        "gstin": firm_identity.gstin_of(firm),
        "pan": firm.get("pan"),
    }


def _client_party(client: dict, *, legal_name_first: bool = False) -> dict:
    """A `clients` row as a party — the recipient of a fee invoice, and the
    SUPPLIER of that client's own sales invoice.

    legal_name_first is set for the supplier: Rule 46(a) wants the name the GST
    registration is held in, which is `legal_name` where one is recorded. The
    recipient block keeps the display name it has always shown.
    """
    if legal_name_first:
        name = (client.get("legal_name") or client.get("client_name")
                or client.get("name") or "Client")
    else:
        name = client.get("client_name") or client.get("name") or "Client"
    return {
        "name": name,
        "address": _address_lines(client),
        "gstin": client.get("gstin"),
        "pan": client.get("pan"),
    }


def _customer_party(customer: dict) -> dict:
    """A `customers` row as a party — the recipient of a client's sales invoice."""
    return {
        "name": customer.get("name") or customer.get("client_name") or "Customer",
        "address": _address_lines(customer),
        "gstin": customer.get("gstin"),
        "pan": customer.get("pan"),
    }


def _party_lines(party: dict) -> list[str]:
    out = [f"<b>{escape(party['name'])}</b>"]
    out.extend(escape(str(line)) for line in party["address"])
    if party.get("gstin"):
        out.append(f"GSTIN: {party['gstin']}")
    if party.get("pan"):
        out.append(f"PAN: {party['pan']}")
    return out


def _compute_tax_splits(
    invoice: dict, firm: dict, client: dict
) -> tuple[int, int, int, int, int]:
    """
    Resolve CGST/SGST/IGST paise from the invoice dict.

    Prefers stored per-head values (cgst_paise, sgst_paise, igst_paise) so
    B2C invoices (no customer GSTIN) render correctly — geography-based
    derivation would see client_state=None → intra_state=False → wrongly
    render IGST on an intra-state supply (IGST Act §§7-8; CGST Rule 46).

    Falls back to GSTIN state-code comparison when no stored values are present.
    `firm` here is whichever party is the SUPPLIER of this document.

    Returns: (cgst_paise, sgst_paise, igst_paise, gst_paise, total_paise)
    """
    amount_paise = invoice.get("amount_paise", 0)
    stored_cgst = invoice.get("cgst_paise")
    stored_sgst = invoice.get("sgst_paise")
    stored_igst = invoice.get("igst_paise")

    if stored_cgst is not None or stored_sgst is not None or stored_igst is not None:
        cgst_paise = stored_cgst or 0
        sgst_paise = stored_sgst or 0
        igst_paise = stored_igst or 0
        gst_paise = cgst_paise + sgst_paise + igst_paise
        total_paise = invoice.get("total_paise") or (amount_paise + gst_paise)
    else:
        # Fallback: derive from GSTIN geography (Section 12, IGST Act 2017).
        gst_paise = invoice.get("gst_paise", 0)
        total_paise = invoice.get("total_paise", amount_paise + gst_paise)
        # Same two-column resolution as _firm_party: reading the wrong column
        # here gives None, so `intra_state` is False and the WHOLE tax on a
        # local supply lands in IGST.
        firm_state = _state_code(firm_identity.gstin_of(firm))
        client_state = _state_code(client.get("gstin"))
        intra_state = firm_state is not None and firm_state == client_state
        if intra_state:
            cgst_paise = gst_paise // 2
            sgst_paise = gst_paise - cgst_paise
            igst_paise = 0
        else:
            cgst_paise = 0
            sgst_paise = 0
            igst_paise = gst_paise

    return cgst_paise, sgst_paise, igst_paise, gst_paise, total_paise


# ── The shared renderer ──────────────────────────────────────────────────────

# Fee invoice: description + SAC + taxable value, as it has always been.
# "Rs.", matching _DETAIL_HEADER below and for the same reason. This one was
# left with the glyph, so the SIMPLE invoice layout — the one used when a
# line breakdown is not shown — printed an unmapped box in its column head.
_PLAIN_HEADER = ["#", "Description", "SAC", "Taxable Value (Rs.)"]
_PLAIN_WIDTHS = [10 * mm, 95 * mm, 25 * mm, 50 * mm]
# Sales invoice: Rule 46(g)/(h)/(i)/(l) — HSN/SAC, description, quantity, unit, rate and the tax
# on each line, none of which the plain layout has room for.
#
# "Rs." and not "₹": the built-in Helvetica has no rupee glyph, and reportlab
# encodes U+20B9 to the WinAnsi byte for "n" — the fee invoice's own header has
# rendered "Taxable Value (n)" since it was written. Fixing that one needs an
# embedded font and would change the other document, so the new columns simply
# do not add three more of the same artefact.
_DETAIL_HEADER = ["#", "Description", "HSN/SAC", "Qty", "Unit",
                  "Rate (Rs.)", "Taxable Value (Rs.)", "GST Rate", "Tax (Rs.)"]
#: Nine columns re-tuned 19-09-2026 because SEVEN of them overflowed. The
#: table was sized for a small invoice and an Indian one is routinely not:
#: at the old widths a ₹1.23 crore figure ran 3pt into the next column in
#: Rate, Taxable Value AND Tax; a 99th line number ran out of `#`; a
#: fractional quantity ran 22pt out of Qty; and the headings `Taxable Value
#: (Rs.)` and `GST Rate` overflowed by 11.7pt and 8.3pt whatever the data
#: was, so every detail invoice ever rendered printed them touching —
#: `(Rs.)GST` came back as ONE word from the extracted text.
#:
#: The room came from the PADDING, not from Description. Nine columns at
#: reportlab's default 6pt each side spend 108pt — 38mm, a fifth of the
#: table — on whitespace at 8pt type. At 4pt a side everything fits with
#: headroom and Description keeps 108pt of text against the 116pt it had,
#: which a wrapping Paragraph absorbs in a line.
#:
#: `tests/test_a_column_is_wide_enough_for_what_goes_in_it.py` measures
#: these three constants against each other, so a longer heading or a
#: narrower column fails rather than silently overlapping again.
_DETAIL_WIDTHS = [8 * mm, 41 * mm, 16 * mm, 17 * mm, 9 * mm,
                  22 * mm, 29 * mm, 16 * mm, 22 * mm]
#: Side padding, one place, because the guard has to measure against the
#: same number the style applies.
_LINE_TABLE_SIDE_PAD = 4


def _summary_row(n_cols: int, label: str, value: str) -> list:
    row = [""] * n_cols
    row[1] = label
    row[-1] = value
    return row


def summary_lines(invoice: dict, lines: list, amount_paise: int, gst_paise: int,
                  cgst_paise: int, sgst_paise: int, igst_paise: int,
                  total_paise: int) -> list[tuple[str, str]]:
    """The invoice's summary block, as (label, value) pairs.

    EXTRACTED SO IT CAN BE TESTED. What goes in this block is statutory — Rule
    46(l) governs the rate labels and CGST §15(3)(a) makes a discount's relief
    conditional on the invoice RECORDING it — and none of it was assertable
    while it was built inline into a reportlab Table: the rendered PDF writes
    text as positioned glyphs, so "is the discount line on the document" had no
    answer a test could give. It does now.
    """
    out: list[tuple[str, str]] = []

    # The invoice-level rate label. Never a constant — an "18%" label beside a
    # 5% amount breaches Rule 46(l) even though the amount itself is right.
    invoice_rate = _document_rate(lines, amount_paise, gst_paise)

    def _head_label(name: str, halved: bool) -> str:
        if invoice_rate is None:
            return name
        # CGST and SGST are each half of the rate (CGST Act §9(1) with the
        # corresponding SGST Act); IGST is the whole of it (IGST Act §5(1)).
        rate = invoice_rate // 2 if halved else invoice_rate
        return f"{name} @ {_pct_label(rate)}%"

    # CGST §15(3)(a): a discount is excluded from the value of supply only "if
    # such discount has been DULY RECORDED IN THE INVOICE". So the customer's
    # copy shows the gross and the deduction, and the taxable value is what is
    # left — the relief is conditional on these lines being here. Printing only
    # the net would satisfy the arithmetic and not the section.
    #
    # Shown only when there is one, so an ordinary invoice keeps the layout it
    # has always had.
    discount_paise = int(invoice.get("discount_paise", 0) or 0)
    if discount_paise:
        out.append(("Gross Value", _paise_to_rupee_str(amount_paise + discount_paise)))
        pct = invoice.get("discount_percent_bps")
        # _pct_label takes MILLI-percent (18000 = 18%), and discount_percent_bps
        # is basis points (500 = 5%) — x10, or a 5% discount prints as 0.5%.
        label = ("Less: Discount" if pct in (None, "")
                 else f"Less: Discount @ {_pct_label(int(pct) * 10)}%")
        out.append((label, f"-{_paise_to_rupee_str(discount_paise)}"))

    out.append(("Taxable Value", _paise_to_rupee_str(amount_paise)))
    if cgst_paise or sgst_paise:
        out.append((_head_label("CGST", True), _paise_to_rupee_str(cgst_paise)))
        out.append((_head_label("SGST", True), _paise_to_rupee_str(sgst_paise)))
    if igst_paise:
        out.append((_head_label("IGST", False), _paise_to_rupee_str(igst_paise)))

    # CGST Rule 46(m) requires "amount of tax charged in respect of taxable
    # goods or services (central tax, State tax, integrated tax, Union
    # territory tax or CESS)" — the cess is named in the rule alongside the
    # three heads, so a cess-bearing invoice that omits it is not a compliant
    # tax invoice, and the recipient cannot claim the credit from a document
    # that does not show the charge. No rate label: the levy has TWO limbs
    # (GST (Compensation to States) Act 2017 s.8(2) — value AND quantity) and
    # a single percentage beside a figure that includes a per-unit component
    # would be the same defect `_head_label` exists to prevent.
    cess_paise = int(invoice.get("cess_paise", 0) or 0)
    if cess_paise:
        out.append(("Compensation Cess", _paise_to_rupee_str(cess_paise)))

    # Income tax collected from the buyer (Income-tax Act 2025, s.394): on the document because it is in the total, and named as income tax so nobody reads it as GST.
    tcs_paise = int(invoice.get("tcs_paise") or 0)
    if tcs_paise:
        out.append((tcs_collection.printed_label(invoice), _paise_to_rupee_str(tcs_paise)))

    # Invoice-level round-off line (nearest ₹1) — shown only when non-zero so the
    # taxable + GST rows still reconcile to the printed Total. CGST Act §15.
    round_off_paise = int(invoice.get("round_off_paise", 0) or 0)
    if round_off_paise:
        # _paise_to_rupee_str uses floor division, so format the sign explicitly
        # (a −30 paise round-off must render "-0.30", not "-1.70").
        _sign = "-" if round_off_paise < 0 else ""
        out.append(("Round Off", f"{_sign}{_paise_to_rupee_str(abs(round_off_paise))}"))

    out.append(("Total", _paise_to_rupee_str(total_paise)))
    return out


def _particulars_not_held(invoice: dict, supplier: dict, missing_hsn: list[str], no_lines: bool, *,
                          place_of_supply: Optional[str], igst_paise: int) -> list[str]:
    """The Rule 46 particulars this invoice simply does not hold. Named, never guessed."""
    gaps: list[str] = []
    if not supplier.get("gstin"):
        gaps.append(
            "Supplier GSTIN — Rule 46(a). A tax invoice is issued by a registered "
            "person (CGST §31(1) and (2)).")
    if not supplier.get("address"):
        gaps.append("Supplier address — Rule 46(a).")
    if no_lines:
        gaps.append(
            "Line items — Rule 46(g)/(h)/(i): this invoice has no recorded lines, "
            "so it states only its total.")
    elif missing_hsn:
        gaps.append(f"HSN/SAC for line(s) {', '.join(missing_hsn)} — Rule 46(g).")
    undescribed = [str(i) for i, line in enumerate(invoice.get("lines") or [], start=1) if not str(line.get("description") or "").strip()]
    if undescribed:
        gaps.append(f"Description of what is supplied on line(s) {', '.join(undescribed)} — Rule 46(h).")
    # Inter-State is IGST on the face of it, or the invoice's own stored
    # flag — a zero-rated export under LUT carries no IGST and is still an
    # inter-State supply (IGST Act §7(5), §16).
    if (igst_paise or invoice.get("is_interstate")) and not place_of_supply:
        gaps.append("Place of supply — Rule 46(n) requires it on an inter-State supply.")
    return gaps


def _gaps_to_print(document: supply_document.SupplyDocument, invoice: dict, supplier: dict, missing_hsn: list[str], no_lines: bool, **kw) -> list[str]:
    """What the document must hold and does not. A note's list is Rule 53(1A)'s, already on `document`, and an invoice's is Rule 46's with anything its kind adds."""
    if not document.states_reverse_charge:
        return list(document.not_held)
    return [*_particulars_not_held(invoice, supplier, missing_hsn, no_lines, **kw), *document.not_held]


def _who_pays_the_tax(invoice: dict) -> list[str]:
    """Rule 46(p), and an e-commerce operator who pays the tax (CGST s.9(5), POST-B-094).

    The reverse-charge statement is a fact about THIS supply (CGST §9(3)/(4)), not a constant. client_sales_invoices.is_reverse_charge carries it;
    a document that does not hold the flag reads as "No", which is what it has always printed."""
    if invoice.get("states_reverse_charge") is False:
        return []
    said = [f"Whether tax is payable on reverse charge basis: {'Yes' if invoice.get('is_reverse_charge') else 'No'}"]
    operator = ecommerce_operator.printed_statement(invoice.get("ecommerce_supply"), invoice.get("ecommerce_gstin"))
    return [*said, operator] if operator else said


def _title_block(document: supply_document.SupplyDocument, brand: dict, lay: InvoiceLayout, accent, styles, small) -> list:
    """What the document is, the provision it is issued under, and the words the law puts on its face."""
    out: list = [Paragraph(document.title, ParagraphStyle(
        "title", parent=styles["Title"], fontSize=16, spaceAfter=2,
        # The firm's OWN branding colour wins here and must: this is a document
        # the firm issues to its customer. `ps.ink` is only the fallback.
        textColor=accent or pdf_style.C_INK))]
    if document.issued_under:
        out.append(Paragraph(document.issued_under, small))
    # Rule 5(1)(f) at the top of a composition person's bill of supply, Rule 46's endorsement on an export or SEZ supply.
    out.extend(Paragraph(f"<b>{escape(words)}</b>", small) for words in document.says)
    # The tagline is the one thing a header style removes, and it is not a
    # Rule 46 particular — see LAYOUT_NEVER_CHANGES_PARTICULARS.
    if brand.get("tagline") and lay.prints_tagline:
        out.append(Paragraph(escape(str(brand["tagline"])), small))
    return out


def _render_tax_invoice(
    invoice: dict,
    supplier: dict,
    recipient: dict,
    *,
    line_detail: bool,
    hsn_sac_fallback: Optional[str],
    fallback_line_label: Optional[str],
    report_gaps: bool,
    branding: Optional[dict] = None,
    layout: Optional["InvoiceLayout"] = None,
    document: supply_document.SupplyDocument = supply_document.TAX_INVOICE,
    declaration: Optional[str] = None,
) -> bytes:
    """Render a sale's document: a Rule 46 tax invoice, or what `document` says it is instead (`domain/gst/supply_document`). `supplier` and `recipient` are already
    normalised party dicts — this function never decides who the supplier is.

    `branding` IS THE SUPPLIER'S OWN, and it is optional for a reason. The
    practice's logo, accent colour, bank account and footer belong on the
    practice's FEE invoice, where the practice is the supplier. They belong
    NOWHERE on a client's sales invoice: the CA is not a party to that supply,
    and putting their bank details on it would ask the client's customer to pay
    the accountant. That is the same confusion the supplier line, the customer
    statement and the payslip employer each had, so this argument is passed by
    build_invoice_pdf and deliberately not by build_sales_invoice_pdf.

    `layout` IS THE SUPPLIER'S OWN TOO, and for the same reason. It says where
    the logo and the signature sit and how much room the header and footer
    take — see `domain/branding/invoice_layout.py`, where the rule over all of
    it is written down: A TEMPLATE CHANGES THE LAYOUT AND NEVER THE
    PARTICULARS. Every CGST Rule 46 particular is printed on every layout, and
    `signature_placement = 'none'` is the one apparent exception, honoured
    because a proviso to Rule 46 allows it for an electronic invoice issued under the IT Act 2000
    and NAMED on the template so the CA is told where they choose.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
        title=f"{document.title.title()} {invoice.get('invoice_no', '')}",
    )
    styles = getSampleStyleSheet()
    # `ps.label`, not reportlab's stock grey. #808080 at 8pt is 3.95:1 on
    # white — below WCAG 1.4.3's 4.5:1 — and this style carries the Rule 46
    # citation, the branding footer and the bank details a customer pays into.
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8,
                           textColor=pdf_style.C_LABEL)
    bold = ParagraphStyle("bold", parent=styles["Normal"], fontName="Helvetica-Bold")
    cell = ParagraphStyle("cell", parent=styles["Normal"], fontSize=8, leading=10)

    brand = branding or {}
    lay = layout or DEFAULT_LAYOUT
    accent = _accent_colour(brand.get("primary_color"))

    story = []
    # The supplier's own logo, above their name. Fetched over the network, so
    # a slow or dead URL must not take the invoice down with it — see _logo.
    logo = _logo_of(brand)
    if logo is not None:
        # WHERE it sits is the template's; WHETHER it is fetched is not.
        logo.hAlign = lay.logo_alignment
        story.append(logo)
        story.append(Spacer(1, 3 * mm))
    story.extend(_title_block(document, brand, lay, accent, styles, small))
    story.append(Spacer(1, lay.header_space_mm * mm))

    meta_lines = [
        f"<b>{document.label} No:</b> {escape(str(invoice.get('invoice_no') or ''))}",
        f"<b>{document.label} Date:</b> {day_text(invoice['invoice_date']) if invoice.get('invoice_date') else ''}",
    ]
    if invoice.get("due_date"):
        meta_lines.append(f"<b>Due Date:</b> {day_text(invoice['due_date'])}")
    meta_lines.extend([*([f"<b>Status:</b> {str(invoice['status']).replace('_', ' ')}"] if invoice.get("status") else []),
                       *("<b>{}:</b> {}".format(*map(escape, fact.split(": ", 1))) for fact in document.facts)])
    # Rule 46(n): place of supply, with the name of the State, on an inter-State
    # supply. Printed whenever it is recorded; flagged below when it is not.
    place_of_supply = _place_of_supply_label(invoice.get("supply_state_code"))
    if place_of_supply:
        meta_lines.append(f"<b>Place of Supply:</b> {place_of_supply}")
    # Rule 46(r). Present only where the CA has recorded an IRN obtained from
    # the IRP — see _einvoice_particulars. Never simulated.
    if invoice.get("irn"):
        meta_lines.append(f"<b>IRN:</b> {invoice['irn']}")
        if invoice.get("ack_number"):
            ack = f"<b>Ack No:</b> {invoice['ack_number']}"
            if invoice.get("ack_date"):
                ack += f" &nbsp;<b>Ack Date:</b> {day_text(invoice['ack_date'])}"
            meta_lines.append(ack)

    qr_drawing = _qr_flowable(invoice.get("qr_data"))
    header = Table(
        [[Paragraph("<br/>".join(_party_lines(supplier)), styles["Normal"]),
          Paragraph("<br/>".join(meta_lines), styles["Normal"]),
          qr_drawing or ""],
         [Paragraph(f"<b>{document.recipient_word}:</b><br/>" + "<br/>".join(_party_lines(recipient)), styles["Normal"]), "", ""]],
        colWidths=[80 * mm, 68 * mm, 32 * mm],
    )
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 10),
    ]))
    story.append(header)
    story.append(Spacer(1, 6 * mm))

    amount_paise = invoice.get("amount_paise", 0)
    cgst_paise, sgst_paise, igst_paise, gst_paise, total_paise = _compute_tax_splits(
        invoice, supplier, recipient
    )

    lines = invoice.get("lines") or []
    missing_hsn: list[str] = []
    no_lines = False

    header_row = [h.replace("Taxable Value", document.value_word) for h in (_DETAIL_HEADER if line_detail else _PLAIN_HEADER)]
    widths = _DETAIL_WIDTHS if line_detail else _PLAIN_WIDTHS
    n_cols = len(header_row)
    rows: list[list] = [header_row]

    if lines:
        for i, line in enumerate(lines, start=1):
            # Rule 46(g): the HSN/SAC of THIS line. A missing code is reported,
            # never filled in with the practice's own SAC.
            hsn_sac = line.get("hsn_sac") or hsn_sac_fallback or ""
            if not hsn_sac:
                missing_hsn.append(str(i))
            description = Paragraph(escape(line.get("description") or ""), cell if line_detail else styles["Normal"])
            if not line_detail:
                rows.append([str(i), description, hsn_sac,
                             _paise_to_rupee_str(line.get("taxable_amount_paise", 0))])
                continue
            line_taxable = int(line.get("taxable_amount_paise", 0) or 0)
            line_tax = (int(line.get("cgst_paise", 0) or 0)
                        + int(line.get("sgst_paise", 0) or 0)
                        + int(line.get("igst_paise", 0) or 0))
            # Rule 46(l): the rate charged on this line — its stored rate where
            # there is one, otherwise the rate its own tax works out to.
            line_rate = _line_rate(line)
            rows.append([
                str(i),
                description,
                hsn_sac,
                # Rule 46(i): quantity and unit. A charge for freight or packing is an amount, with neither (POST-B-199).
                "" if line.get("charge_kind") else _qty_label(line.get("quantity")),
                str(line.get("unit") or ""),
                "" if line.get("charge_kind") else _paise_to_rupee_str(int(line.get("rate_paise", 0) or 0)),
                _paise_to_rupee_str(line_taxable),
                f"{_pct_label(line_rate)}%" if line_rate is not None else "",
                _paise_to_rupee_str(line_tax),
            ])
    else:
        # Legacy engagement-based fee invoices carry no line-items concept — a
        # single synthetic row describing the engagement is all there is. A
        # client's SALES invoice has no such row: describing somebody else's
        # sale as professional services is the same invention as stamping the
        # CA's SAC on it, so the row is blank and the absence is reported.
        row = _summary_row(n_cols, "", _paise_to_rupee_str(amount_paise))
        row[0] = "1"
        row[1] = Paragraph(fallback_line_label or "", cell if line_detail else styles["Normal"])
        row[2] = hsn_sac_fallback or ""
        if not row[2]:
            missing_hsn.append("1")
        if fallback_line_label is None:
            no_lines = True
        rows.append(row)

    summary_from = len(rows)
    for label, value in summary_lines(invoice, lines, amount_paise, gst_paise,
                                      cgst_paise, sgst_paise, igst_paise, total_paise):
        rows.append(_summary_row(n_cols, label.replace("Taxable Value", document.value_word), value))

    style = [
        ("BACKGROUND", (0, 0), (-1, 0), pdf_style.C_INK),
        ("TEXTCOLOR", (0, 0), (-1, 0), pdf_style.C_WHITE),
        ("FONTNAME", (0, 0), (-1, 0), pdf_style.FONT_BOLD),
        ("FONTNAME", (1, -1), (-1, -1), pdf_style.FONT_BOLD),
        ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
        # `ps.border-strong`, which is LIGHTER than the stock #808080 it
        # replaces, deliberately: a mid-grey grid is heavier than any rule
        # anywhere else in this product and competes with the figures it is
        # meant to separate.
        ("GRID", (0, 0), (-1, -1), 0.5, pdf_style.C_BORDER_STRONG),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), _LINE_TABLE_SIDE_PAD),
        ("RIGHTPADDING", (0, 0), (-1, -1), _LINE_TABLE_SIDE_PAD),
    ]
    if line_detail:
        style.append(("FONTSIZE", (0, 0), (-1, -1), 8))
        style.append(("ALIGN", (3, 1), (3, -1), "RIGHT"))    # Qty
        style.append(("ALIGN", (4, 1), (4, -1), "CENTER"))   # Unit
        style.append(("ALIGN", (5, 1), (7, -1), "RIGHT"))    # Rate, Taxable, GST rate
        for r in range(summary_from, len(rows)):
            style.append(("SPAN", (1, r), (-2, r)))

    # repeatRows: row 0 is the column heading. A 60-line invoice runs to
    # three pages, and without this pages 2 and 3 are columns of figures
    # with nothing saying which is Taxable and which is GST.
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(style))
    story.append(table)
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(_total_in_words(invoice, total_paise), styles["Normal"]))
    story.append(Spacer(1, 10 * mm))
    story.extend(Paragraph(said, styles["Normal"]) for said in [*_who_pays_the_tax(invoice), *([declaration] if declaration else [])])

    if report_gaps:
        gaps = _gaps_to_print(document, invoice, supplier, missing_hsn, no_lines, place_of_supply=place_of_supply, igst_paise=igst_paise)
        if gaps:
            story.append(Spacer(1, 4 * mm))
            story.append(Paragraph(
                "<b>Not recorded</b> (required particulars this invoice does not hold):", small))
            for gap in gaps:
                story.append(Paragraph(f"• {gap}", small))

    # ─── How to pay the supplier ────────────────────────────────────────────
    #
    # NOT a Rule 46 particular — the rule says nothing about a bank account —
    # but it is the reason an invoice gets paid, and it is the supplier's own.
    # Rendered only where `branding` was passed, which is the fee invoice: the
    # practice's account on a client's sales invoice would ask the client's
    # customer to pay the accountant.
    pay_lines = []
    if brand.get("bank_name") or brand.get("account_number"):
        holder = brand.get("account_holder") or supplier.get("name") or ""
        if holder:
            pay_lines.append(f"<b>Account Name:</b> {escape(str(holder))}")
        if brand.get("bank_name"):
            pay_lines.append(f"<b>Bank:</b> {escape(str(brand['bank_name']))}")
        if brand.get("account_number"):
            pay_lines.append(f"<b>A/c No:</b> {escape(str(brand['account_number']))}")
        if brand.get("ifsc_code"):
            pay_lines.append(f"<b>IFSC:</b> {brand['ifsc_code']}")
    if brand.get("upi_id"):
        pay_lines.append(f"<b>UPI:</b> {escape(str(brand['upi_id']))}")
    if pay_lines:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph("Payment Details", bold))
        # An uploaded IMAGE, not QR data: _qr_flowable would ENCODE the URL,
        # and scanning that opens a web page instead of a payment.
        qr_img = _remote_image(brand.get("upi_qr_url"), max_width_mm=32, max_height_mm=32)
        block = Table(
            [[Paragraph("<br/>".join(pay_lines), styles["Normal"]), qr_img or ""]],
            colWidths=[135 * mm, 45 * mm],
        )
        block.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(block)

    story.append(Spacer(1, 14 * mm))
    # Rule 46(q): the signature is the SUPPLIER's. WHERE it sits is the
    # template's, and `none` omits the block — lawful only under the proviso
    # to Rule 46 for an electronic invoice issued under the IT Act 2000,
    # which is why the template carries RULE_46_Q_NOTE beside the picker.
    if lay.prints_signature_block:
        align = lay.signature_alignment
        story.append(Paragraph(f"For {escape(supplier['name'])}", ParagraphStyle(
            "sig_for", parent=bold, alignment=align)))
        story.append(Spacer(1, 14 * mm))
        story.append(Paragraph("Authorised Signatory", ParagraphStyle(
            "sig_line", parent=styles["Normal"], alignment=align)))

    if brand.get("footer_text"):
        story.append(Spacer(1, lay.footer_space_mm * mm))
        story.append(Paragraph(escape(str(brand["footer_text"])), small))
    if lay.prints_computer_generated_note:
        # An ADDITION, never a removal. `detailed` is the only footer style
        # that puts anything extra on the page.
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(
            "This is a computer-generated invoice.", small))

    numbered(doc, story)
    return buf.getvalue()


def build_invoice_pdf(invoice: dict, firm: dict, client: dict,
                      engagement: Optional[dict] = None,
                      branding: Optional[dict] = None,
                      layout: Optional[InvoiceLayout] = None) -> bytes:
    """Render the PRACTICE's own fee invoice: the firm supplies, the client
    receives. Do not use this for a client's sales invoice — see
    build_sales_invoice_pdf().

    `branding` is the FIRM's — logo, accent colour, tagline, bank account, UPI
    and footer, from firm_branding + invoice_settings. This is the document
    those settings were always for, and it is the only invoice they belong on.

    `layout` is the firm's chosen invoice TEMPLATE (SALES-13), the same way
    and for the same reason: `invoice_templates` says where the practice wants
    its own logo and signature, and nothing else's.
    """
    label = "Professional Services — Chartered Accountancy"
    if engagement and engagement.get("service_type"):
        label = f"Professional Services — {engagement['service_type']}"
    return _render_tax_invoice(
        invoice,
        _firm_party(firm),
        _client_party(client),
        branding=branding,
        layout=layout,
        line_detail=False,
        # A reprint of a bill the retired fee engine raised prints the code it
        # printed then (see RETIRED_FEE_ENGINE_SAC above).
        hsn_sac_fallback=RETIRED_FEE_ENGINE_SAC,
        fallback_line_label=label,
        # Unchanged document: the same particulars are missing here when they
        # are missing, and naming them belongs with a fix to THIS document.
        report_gaps=False,
    )


def build_sales_invoice_pdf(invoice: dict, client: dict, customer: dict, *, look: Optional[dict] = None, layout: Optional["InvoiceLayout"] = None) -> bytes:
    """Render a CLIENT's own sales invoice: the client supplies, the client's
    customer receives. The CA practice is not a party to this supply and appears
    nowhere on it.

    `look` IS THE SUPPLIER'S OWN (POST-B-207), and `_look_of` is the one place that says whose: a client's comes from `client_invoice_looks`. firm_branding,
    invoice_settings and invoice_templates are the PRACTICE's, and its logo, bank account and UPI on a client's document would ask the client's customer to pay the
    accountant, the same confusion the supplier line, the customer statement and the payslip employer each had. They reach this page, with the practice's layout, only
    where the supplier IS the practice: an invoice on its own internal client.

    WHAT THE DOCUMENT IS follows what was sold and how the client is registered (POST-A-919): a tax invoice, a bill of supply, one paper for both, or a plain
    invoice where the client has no GSTIN.
    """
    buyer_gstin = (customer or {}).get("gstin")
    document = supply_document.document_for(
        invoice, invoice.get("lines") or [], registration_type=client.get("gst_registration_type"),
        supplier_registered=bool(client.get("gstin")), buyer_registered=bool(buyer_gstin))
    return _render_tax_invoice(
        invoice,
        _client_party(client, legal_name_first=True),
        _customer_party(customer),
        line_detail=True,
        # Rule 46(g) is about what the CLIENT sold. There is no sensible default
        # for that, so a line with no code prints none and is reported instead.
        hsn_sac_fallback=None,
        fallback_line_label=None,
        report_gaps=True,
        branding=look,
        layout=layout,
        document=document,
        declaration=supply_document.no_irn_declaration(
            document, invoice_date=str(invoice.get("invoice_date") or ""), has_irn=bool(invoice.get("irn")),
            scope=supply_document.irn_scope_of(invoice, buyer_gstin=buyer_gstin, highest_turnover_paise=invoice.get("highest_turnover_paise"))),
    )


def build_note_pdf(kind: str, note: dict, client: dict, customer: dict, against: Optional[dict]) -> bytes:
    """Render a CLIENT's credit note (`kind` "credit") or debit note ("debit") to its customer, with Rule 53(1A)'s particulars (POST-A-922).

    The same page as the client's invoice, for the same reason: the client supplies and the CA practice appears nowhere on it. An unregistered recipient's State and its
    code are on the page (Rule 53(1A)(f)); a registered one's GSTIN says it."""
    supplier, buyer = _client_party(client, legal_name_first=True), _customer_party(customer or {})
    code = str((customer or {}).get("state_code") or "").strip()
    document = supply_document.note_document(kind, note, supplier=supplier, buyer={**buyer, "state_code": code}, against=against)
    if code and not buyer.get("gstin"):
        buyer["address"] = [*buyer["address"], f"State: {_place_of_supply_label(code)}"]
    return _render_tax_invoice({**note, "states_reverse_charge": False}, supplier, buyer, line_detail=True, hsn_sac_fallback=None, fallback_line_label=None,
                               report_gaps=True, document=document)


def render_trade_document(page: dict, client: dict, other_side: dict, document: supply_document.SupplyDocument) -> bytes:
    """A client's quotation, proforma invoice or purchase order on the client's own page (POST-B-204). The CA practice is on none of them, for the reason it is on no sale."""
    return _render_tax_invoice(page, _client_party(client, legal_name_first=True), _customer_party(other_side), line_detail=True, hsn_sac_fallback=None,
                               fallback_line_label=None, report_gaps=False, document=document)


def render_challan_copy(challan: dict, consigner: dict, document: supply_document.SupplyDocument) -> bytes:
    """One marked copy of a delivery challan, on the client's own page. The consignee is whoever the challan itself names, never the customer master's address."""
    consignee = _customer_party({"name": challan.get("consignee_name"), "address": challan.get("consignee_address"), "gstin": challan.get("consignee_gstin")})
    supplier = {"name": consigner.get("legal_name") or "Client", "address": [consigner["address"]] if consigner.get("address") else [], "gstin": consigner.get("gstin")}
    return _render_tax_invoice({**challan, "states_reverse_charge": False}, supplier, consignee, line_detail=True, hsn_sac_fallback=None, fallback_line_label=None,
                               report_gaps=True, document=document)


def get_invoice_pdf(invoice_id: str, *, firm_id: str) -> tuple[bytes, str]:
    """
    Load a FEE invoice with its firm, client and engagement records and render
    the PDF. The supplier is the practice.

    Returns:
        (pdf_bytes, suggested_filename)
    """
    from repositories.invoice_repository import invoice_repo
    from repositories.client_repository import client_repo

    invoice = invoice_repo.find_by_id_or_raise(invoice_id, firm_id=firm_id)

    client = {}
    try:
        client = client_repo.find_by_id(invoice.get("client_id")) or {}
    except Exception as e:
        logger.warning(f"Could not load client for invoice {invoice_id}: {e}")

    firm = _load_firm(invoice.get("firm_id"))

    engagement = None
    if invoice.get("engagement_id"):
        try:
            from repositories.engagement_repository import engagement_repo
            engagement = engagement_repo.find_by_id(invoice["engagement_id"], firm_id=firm_id)
        except Exception:
            engagement = None

    pdf = build_invoice_pdf(invoice, firm, client, engagement,
                            branding=_load_branding(invoice.get("firm_id")),
                            layout=_load_layout(invoice.get("firm_id")))
    filename = f"invoice-{invoice.get('invoice_no', invoice_id)}.pdf"
    return pdf, filename


def _load_branding(firm_id: Optional[str]) -> dict:
    """The firm's own branding and payment details, as one dict.

    TWO ROWS, ONE ARGUMENT. `firm_branding` holds the look (logo, colours,
    tagline) and `invoice_settings` holds how to pay (bank, IFSC, UPI, footer);
    they are separate tables because they are edited on separate screens, and
    the renderer has no reason to know that.

    A full Settings UI has written both of these since the module existed and
    NOTHING EVER READ THEM: `grep -rn "branding" apps/api/services apps/api/
    routers apps/api/domain` returned only routers/branding.py itself. A CA
    could upload a logo, set an accent colour, record their bank account and
    write a footer, and every invoice came out with a fixed #1f2937 header and
    no way to be paid.

    Returns {} on any failure, and that is the rule for this whole feature: a
    tax invoice that renders without a logo is valid under Rule 46; one that
    does not render is not.
    """
    if not firm_id:
        return {}
    out: dict = {}
    try:
        from repositories.branding_repository import branding_repo
        out.update(branding_repo.get_branding(firm_id) or {})
        out.update(branding_repo.get_invoice_settings(firm_id) or {})
    except Exception:                       # noqa: BLE001 — see the docstring
        logger.warning("caflow.invoice_pdf: could not load branding for firm %s", firm_id)
        return {}
    return out


def _load_layout(firm_id: Optional[str]) -> InvoiceLayout:
    """The firm's chosen invoice template, or migration 126's own defaults.

    Same shape and same rule as `_load_branding` above: a tax invoice that
    renders with the logo on the left is valid under Rule 46, and one that does
    not render is not — so every failure, and every firm that has never opened
    the Settings screen, gets the layout every invoice had before this was
    read at all.
    """
    if not firm_id:
        return DEFAULT_LAYOUT
    try:
        from repositories.branding_repository import branding_repo
        return layout_from_row(branding_repo.get_default_invoice_template(firm_id))
    except Exception:                       # noqa: BLE001 — see the docstring
        logger.warning("caflow.invoice_pdf: could not load the invoice "
                       "template for firm %s", firm_id)
        return DEFAULT_LAYOUT


def _load_firm(firm_id: Optional[str]) -> dict:
    if not firm_id:
        return {}
    try:
        from core.supabase_client import get_supabase
        result = get_supabase().table("firms").select("*").eq("id", firm_id).maybe_single().execute()
        return result.data or {}
    except Exception as e:
        logger.warning(f"Could not load firm {firm_id}: {e}")
        return {}


# The supplier's own particulars (Rule 46(a)/(b)). legal_name is the name the
# GST registration is held in; state_code backs the place-of-supply label.
_SUPPLIER_COLUMNS = (
    "id,client_name,legal_name,trade_name,gstin,pan,"
    "address_line1,address_line2,city,state,pincode,state_code,gst_registration_type,is_internal"
)


def _look_of(db, firm_id: str, client: dict) -> dict:
    """Whose look a sales invoice wears, as `build_sales_invoice_pdf`'s own arguments. The practice's own invoices are sales invoices of its internal client, and until
    29-12-2026 they printed with no logo, bank account or UPI ID, though Settings said they carried them: only the earlier fee engine's page had been given the look."""
    if client.get("is_internal"):
        return {"look": _load_branding(firm_id), "layout": _load_layout(firm_id)}
    return {"look": client_invoice_look_service.branding_for(db, firm_id, client)}


def sample_sales_invoice(db, firm_id: str, client_id: str) -> bytes:
    """A made-up sale in the client's own look, headed as the sample it is."""
    client = (db.table("clients").select("id, client_name, legal_name, gstin, pan, address_line1, address_line2, city, state, pincode, is_internal").eq("id", client_id)
              .eq("firm_id", firm_id).limit(1).execute().data or [{}])[0]
    shown = supply_document.SupplyDocument("SAMPLE", "", says=("How this client's invoices look. This is not an invoice.",), states_reverse_charge=False)
    page = {"invoice_no": "SAMPLE", "invoice_date": ist_today().isoformat(), "status": None, "amount_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 900_00, "igst_paise": 0,
            "total_paise": 11_800_00, "states_reverse_charge": False,
            "lines": [{"description": "What was sold", "hsn_sac": None, "quantity": 1, "unit": "NOS", "rate_paise": 10_000_00, "taxable_amount_paise": 10_000_00,
                       "cgst_paise": 900_00, "sgst_paise": 900_00, "igst_paise": 0}]}
    worn = _look_of(db, firm_id, client)
    return _render_tax_invoice(page, _client_party(client, legal_name_first=True), _customer_party({"name": "Your customer"}), line_detail=True, hsn_sac_fallback=None,
                               fallback_line_label=None, report_gaps=False, branding=worn["look"], layout=worn.get("layout"), document=shown)


def _einvoice_record_for(db, firm_id: str, invoice_id: str) -> Optional[dict]:
    """The e-invoice record for this invoice, or None.

    Firm-scoped like every other query here. A failure to read is None rather
    than an exception: a PDF that will not render is worse than one without the
    Rule 46(r) block, and the CA can see the IRN on the e-invoice screen either
    way.
    """
    try:
        res = (db.table("einvoice_records")
               .select("irn, ack_number, ack_date, qr_data, status")
               .eq("firm_id", firm_id).eq("sales_invoice_id", invoice_id)
               .limit(1).execute())
        return (getattr(res, "data", None) or [None])[0]
    except Exception:                       # pragma: no cover - defensive
        logger.warning("caflow.invoice_pdf: could not read einvoice_records for %s",
                       invoice_id)
        return None


def _total_in_words(invoice: dict, total_paise: int) -> str:
    """The line under the figures, and under it, where the invoice is billed in another currency, what is payable in that currency."""
    words = f"<b>Amount in words:</b> {amount_in_words(total_paise)}"
    return f"{words}<br/>{escape(str(invoice['billed_in']))}" if invoice.get("billed_in") else words


def _billed_in(db, invoice: dict) -> Optional[str]:
    """What an invoice billed in another currency asks for, since every figure above it is in rupees, or None for one billed in rupees."""
    if not is_foreign(invoice):
        return None
    currency = document_currency_from_row(db, invoice)
    return (f"Billed in {currency.currency}: {minor_units_text(int(invoice.get('txn_total') or 0), currency.minor_unit)} {currency.currency} is payable. "
            f"The figures above are in rupees, at Rs. {currency.rate.normalize():f} to 1 {currency.currency}.")


def _supplier_under_registration(db, firm_id: str, client: dict, registration_gstin: Optional[str]) -> dict:
    """The supplier's particulars as the registration the invoice was issued under has them (POST-B-091). None stored is the main
    registration, and the client row is returned as it is. An ADDITIONAL registration prints ITS GSTIN, state and address (the
    place of business in that state, recorded on the registration): Rule 46(a) asks for the supplier's GSTIN, and the address
    beside it is that registration's. Where the registration records no address, none is printed and the gap is reported, rather
    than the main office's address beside another state's GSTIN. The legal name is the person's, whichever registration it is.
    The registration is read whether or not it has since been withdrawn or has ended: the invoice was issued under it."""
    stored = (registration_gstin or "").strip().upper()
    if not stored:
        return client
    rows = (db.table("client_gst_registrations")
            .select("gstin, state_code, registration_type, trade_name, address_line1, address_line2, city, pincode")
            .eq("firm_id", firm_id).eq("client_id", client.get("id")).eq("gstin", stored)
            .limit(1).execute().data or [])
    reg = rows[0] if rows else {}
    code = reg.get("state_code") or stored[:2]
    return {**client, "gstin": stored, "gst_registration_type": reg.get("registration_type"), "state_code": code, "state": _state_name(code), "address": None,
            "address_line1": reg.get("address_line1"), "address_line2": reg.get("address_line2"),
            "city": reg.get("city"), "pincode": reg.get("pincode")}


def get_sales_invoice_pdf(invoice_id: str, firm_id: str, *, rest_db=None) -> tuple[bytes, str]:
    """
    Load a client_sales_invoice and render the client's own GST tax invoice.

    `rest_db` is the connection the reads AFTER the invoice row itself use (the supplier's `clients` row, the lines and
    the e-invoice record). The client portal passes the privileged client: the invoice row is read on the portal
    contact's own sign-in, where row security still says whose invoice it is, and a portal contact cannot read the
    practice's `clients` row, the invoice lines or the e-invoice record, so those used to come back empty and the
    route answered 404 for an invoice the client owns (POST-A-237). None keeps every read on one connection, which is
    every staff caller. THE CALLER OWNS THE AUTHORISATION: this function does not check that the invoice belongs to whoever
    asked, so a caller handing in `rest_db` must already have proved that (the portal route runs `invoice_in_scope` first),
    and the invoice row itself is still read on `db`, which keeps row security as a second check.

    The SUPPLIER is the `clients` row that raised the invoice, not the CA firm:
    this is the client's sale to the client's customer, and the practice is not
    a party to it. (On the client-portal path the invoice's client_id is the
    firm's own internal practice client — migration 074 — so the same lookup
    correctly renders the practice there, from its own clients row.)

    Normalises the column names from client_sales_invoices
    (taxable_amount_paise) to the keys the renderer expects (amount_paise), and
    passes the stored tax heads and per-line rows through unchanged.

    Returns (pdf_bytes, suggested_filename).
    """
    from core.supabase_client import get_supabase
    db = get_supabase()
    row = (
        db.table("client_sales_invoices")
        .select("*, customers(id,name,gstin,pan,address,state_code,city,state,pincode)")
        .eq("id", invoice_id)
        .eq("firm_id", firm_id)
        .maybe_single()
        .execute()
    )
    if not row.data:
        raise ValueError(f"Invoice {invoice_id} not found for firm {firm_id}")
    data = row.data
    # NO TAX INVOICE FOR A CARRIED-OVER DOCUMENT (ACC-14, migration 391). An
    # opening invoice records what a party still owes at the migration date; the
    # supply was made, taxed and invoiced in the system the client migrated
    # from, and that system issued the document. Printing one here under this
    # client's GSTIN, with a Rule 46 tax-invoice heading and nil tax on its
    # face, is a second tax invoice for one supply.
    if _opening.carried_over(data):
        raise ValueError(
            "That invoice was carried over from the system this client "
            "migrated from: it is the record of what the customer still owes, "
            "not a tax invoice this client issued. The original document is the "
            "one to send.")
    customer = data.get("customers") or {}
    rest = rest_db if rest_db is not None else db
    # The selling client — firm-scoped, like every other query in this codebase.
    client_row = (
        rest.table("clients")
        .select(_SUPPLIER_COLUMNS)
        .eq("id", data.get("client_id"))
        .eq("firm_id", firm_id)
        .maybe_single()
        .execute()
    )
    client = getattr(client_row, "data", None) or {}
    if not client:
        # Refuse rather than fall back to the firm: a tax invoice naming the
        # wrong supplier is worse than no PDF — the recipient cannot match the
        # credit in GSTR-2B and claims it against a GSTIN that made no supply.
        raise ValueError(
            f"Supplier record not found for invoice {invoice_id} — a tax invoice "
            "cannot be issued without the supplier's own particulars (Rule 46(a))."
        )
    client = _supplier_under_registration(rest, firm_id, client, data.get("registration_gstin"))
    lines_resp = (
        rest.table("client_sales_invoice_lines")
        .select("*")
        .eq("sales_invoice_id", invoice_id)
        .order("sort_order")
        .execute()
    )
    invoice_dict = {
        "invoice_no":   data["invoice_no"],
        "invoice_date": data["invoice_date"],
        "due_date":     data.get("due_date"),
        "status":       data["status"],
        "amount_paise": data.get("taxable_amount_paise", 0),
        # Pass stored tax heads directly — _compute_tax_splits() uses these to
        # render correct CGST/SGST/IGST lines without re-deriving from geography.
        "cgst_paise":   data.get("cgst_paise", 0),
        "sgst_paise":   data.get("sgst_paise", 0),
        "igst_paise":   data.get("igst_paise", 0),
        # Rule 46(m) and s.15(3)(a): the cess charged and the discount given are on the document (`summary_lines` prints both), and
        # without the cess the figures printed did not come to the total under them.
        "cess_paise":   data.get("cess_paise", 0),
        "discount_paise": data.get("discount_paise", 0),
        "discount_percent_bps": data.get("discount_percent_bps"),
        "round_off_paise": data.get("round_off_paise", 0),
        "tcs_rate_bps": data.get("tcs_rate_bps", 0), "tcs_paise": data.get("tcs_paise", 0),
        "total_paise":  data.get("total_paise", 0),
        # Rule 46(n) and 46(p) — all three are facts stored on the invoice
        # (migrations 050 and 268), none of them a constant.
        "supply_state_code": data.get("supply_state_code"),
        "is_interstate": data.get("is_interstate"),
        "is_reverse_charge": data.get("is_reverse_charge"),
        # What the document is, and the endorsement an export or a supply to an SEZ carries (`domain/gst/supply_document`).
        "supply_type": data.get("supply_type"),
        "invoice_type": data.get("invoice_type"),
        "ecommerce_supply": data.get("ecommerce_supply"),
        "ecommerce_gstin": data.get("ecommerce_gstin"),
        # In rupees, like the totals. An invoice billed in another currency keeps its lines in that currency.
        "lines":        in_rupees(data, lines_resp.data or []),
        "billed_in":    _billed_in(rest, data),
        # The highest turnover recorded for a year Rule 48(4) looks at, or None: Rule 46(s)'s declaration turns on it (POST-A-921).
        "highest_turnover_paise": highest_turnover_within_rule_48_4(rest, firm_id, str(data.get("client_id")), str(data.get("invoice_date") or "")[:10]),
        # Rule 46(r) — the IRN and the IRP's own signed QR, where the CA has
        # recorded one. einvoice_records is read here rather than joined above
        # because a missing record is the normal case (e-invoicing applies by
        # turnover) and must not cost the invoice its PDF.
        **_einvoice_particulars(_einvoice_record_for(rest, firm_id, invoice_id)),
    }
    pdf = build_sales_invoice_pdf(invoice_dict, client, customer, **_look_of(rest, firm_id, client))
    filename = f"invoice-{data.get('invoice_no', invoice_id)}.pdf"
    return pdf, filename
