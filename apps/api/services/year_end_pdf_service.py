"""
Year End PDF Service — Phase 6.
Generates professional CA-presentation PDFs using ReportLab.

Schedule III formatting: Companies Act 2013, Schedule III.
All monetary values: integer paise (BIGINT) internally.
Display conversion: paise // 100 → rupees (integer division, never float).
Indian number format: 1,23,456 (lakh/crore grouping).
"""
from io import BytesIO
from typing import Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from domain.day_text import day_text
from domain.udin import normalise_udin
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, TableStyle,
    Spacer, PageBreak, HRFlowable,
)

from services import pdf_style
from services.pdf_style import Paragraph, Table

# ── Indian number formatting ──────────────────────────────────────────────────
from core.ist_clock import ist_now
from domain.firm.letterhead import generated_note, prepared_by
from domain.reporting.pdf_money import group_indian, rupees_paise, whole_rupees
from services.pdf_page_furniture import numbered


def group_indian_rupees(amount_rupees: int) -> str:
    """Integer RUPEES (not paise) grouped the Indian way, sign kept."""
    sign = "-" if amount_rupees < 0 else ""
    return f"{sign}{group_indian(str(abs(amount_rupees)))}"


def _rs(paise: int) -> str:
    """Whole rupees, grouped the Indian way, for the statements.

    `_paise_to_rupees` and `_format_indian` MOVED to
    `domain/reporting/pdf_money` when the invoice and the payslip turned out to
    need the same grouping and to have got it wrong. This module's version was
    the one that was right — it took `abs()` before splitting — which is why it
    is the one that moved.
    """
    return whole_rupees(paise)


# The two names the rest of this module (and `_presentation`) import.
_format_indian = group_indian_rupees


# ── Colour palette ────────────────────────────────────────────────────────────

# These are `services/pdf_style`'s, the one palette every document shares.
# This pack used to have its own: a #1a3c5e navy header where the invoice and
# the payslip used #1f2937 and the statement #0F172A — four header colours
# across six documents, and the navy was on the SIGNED set, the one with the
# most authority and the furthest from everything else.
#
# THREE CONSTANTS WENT RATHER THAN MOVED, because nothing read them:
# `_SUBHEAD_BG` (#2e6da4), `_BLACK` and `_DRAFT_RED` (#cc0000). The last is the
# one worth naming — a constant called DRAFT_RED reads as though this pack
# stamps a draft, and it never has. A declared colour nobody reads is a claim
# about the document that is not true.
_HEADER_BG   = pdf_style.C_INK
_ALT_ROW_BG  = pdf_style.C_PAGE_BG       # the zebra stripe
_TOTAL_BG    = pdf_style.C_MUTED         # the band under a total
_WHITE       = pdf_style.C_WHITE
_GREY        = pdf_style.C_HINT          # captions, the date line, "as at"
_RULE        = pdf_style.C_BORDER_STRONG  # the table grid, which is not text

PAGE_W, PAGE_H = A4


# ── Style helpers ─────────────────────────────────────────────────────────────

def _styles():
    s = getSampleStyleSheet()
    base = s["Normal"]

    title_style = ParagraphStyle(
        "CATitle", parent=base,
        fontSize=16, fontName="Helvetica-Bold",
        textColor=_HEADER_BG, alignment=1, spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "CASubtitle", parent=base,
        fontSize=11, fontName="Helvetica",
        textColor=_GREY, alignment=1, spaceAfter=8,
    )
    section_style = ParagraphStyle(
        "CASection", parent=base,
        fontSize=11, fontName="Helvetica-Bold",
        textColor=_HEADER_BG, spaceBefore=12, spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "CABody", parent=base,
        fontSize=9, fontName="Helvetica",
        spaceAfter=4,
    )
    note_style = ParagraphStyle(
        "CANote", parent=base,
        fontSize=8, fontName="Helvetica-Oblique",
        textColor=_GREY, spaceAfter=2,
    )
    watermark_style = ParagraphStyle(
        "CAWatermark", parent=base,
        fontSize=20, leading=26, fontName="Helvetica-Bold",
        textColor=colors.Color(0.8, 0.1, 0.1, alpha=0.35),
        alignment=1,
    )
    return {
        "title":     title_style,
        "subtitle":  subtitle_style,
        "section":   section_style,
        "body":      body_style,
        "note":      note_style,
        "watermark": watermark_style,
    }


def _table_style(has_total_row: bool = False, words_in: tuple[int, ...] = ()) -> TableStyle:
    """The pack's one table. Every column after the first holds figures and is set right; `words_in` names the ones that hold words."""
    cmds = [
        ("BACKGROUND",   (0, 0), (-1, 0), _HEADER_BG),
        ("TEXTCOLOR",    (0, 0), (-1, 0), _WHITE),
        ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, 0), 9),
        ("ALIGN",        (0, 0), (-1, 0), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2 if has_total_row else -1), [_WHITE, _ALT_ROW_BG]),
        ("FONTSIZE",     (0, 1), (-1, -1), 9),
        ("ALIGN",        (1, 1), (-1, -1), "RIGHT"),
        ("ALIGN",        (0, 1), (0, -1), "LEFT"),
        ("GRID",         (0, 0), (-1, -1), 0.4, _RULE),
        ("TOPPADDING",   (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING",(0, 0), (-1, -1), 4),
        ("LEFTPADDING",  (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    cmds += [("ALIGN", (column, 1), (column, -1), "LEFT") for column in words_in]
    if has_total_row:
        cmds += [
            ("BACKGROUND", (0, -1), (-1, -1), _TOTAL_BG),
            ("FONTNAME",   (0, -1), (-1, -1), "Helvetica-Bold"),
        ]
    return TableStyle(cmds)


def _typed(text) -> str:
    """Text a person or a note generator wrote, as it was written: its line breaks kept, and "<" or "&" drawn and not read as markup."""
    return escape(str(text or "")).replace("\n", "<br/>")


def _in_words(code) -> str:
    """A stored word such as `pending_review` or `depreciation_adj`, as a reader would say it."""
    return {"depreciation_adj": "depreciation adjustment"}.get(code, str(code or "—").replace("_", " "))


def _cover_page(elements, st, eng: dict, doc_title: str, is_draft: bool):
    """Build cover page elements."""
    elements.append(Spacer(1, 40 * mm))

    if is_draft:
        elements.append(Paragraph("DRAFT — NOT FOR DISTRIBUTION", st["watermark"]))
        elements.append(Spacer(1, 8 * mm))

    elements.append(Paragraph(doc_title, st["title"]))
    elements.append(Spacer(1, 6 * mm))
    elements.append(HRFlowable(width="80%", thickness=2, color=_HEADER_BG, hAlign="CENTER"))
    elements.append(Spacer(1, 6 * mm))

    # A client whose name could not be read is said to be that. An engagement holds only the client's id, and that is what the cover of
    # every signed pack printed until 24-12-2026 (POST-A-799).
    client_name = eng.get("client_name") or "Name not available"
    fy = eng.get("financial_year", "—")
    status = _in_words(eng.get("status")).upper()
    # IST, NOT THE SERVER'S CLOCK. `apps/api` runs on Render in SINGAPORE
    # with a UTC clock, so a naive `datetime.now()` dated a pack built at
    # 01:00 IST on 1 April as 31 March — the previous DAY and, on that one
    # night of the year, the previous FINANCIAL YEAR, on the cover of a set
    # a CA signs.
    generated_at = ist_now().strftime("%d %b %Y, %H:%M IST")

    info_rows = [
        ["Client:",        client_name],
        ["Financial Year:",f"FY {fy} (April 1 – March 31)"],
        ["Status:",        status],
        ["Generated:",     generated_at],
        # THE PRACTICE, not the software. The statements are the CA's and
        # they sign them; a reader asks who stands behind the set. The name
        # rides on the engagement the caller resolved (`firm_name`), and
        # where none is known `domain/firm/letterhead` says "The practice"
        # rather than falling back to a product name — a wrong attribution
        # on a signed document is worse than a vague one.
        ["Prepared by:",   prepared_by(eng.get("firm_name"))],
    ]
    # The UDIN the signing member obtained from ICAI's portal, if one has been
    # recorded. Shown so a reader can verify the signature on that portal.
    # NEVER generated here — see domain/udin.py and migration 290.
    udin = normalise_udin(eng.get("udin"))
    if udin:
        info_rows.append(["UDIN:", udin])
    for row in info_rows:
        elements.append(
            Paragraph(f"<b>{row[0]}</b>  {escape(str(row[1]))}", st["body"])
        )

    elements.append(Spacer(1, 20 * mm))

    # ── What this document is, and what it is not ────────────────────────────
    #
    # This used to read "prepared for the internal use of the CA firm. All
    # financial data is sourced from the verified General Ledger." Both halves
    # were a problem.
    #
    # "Verified" is an assurance word, and nothing verifies the ledger — the
    # statements are struck from whatever is posted. Using it on a document
    # that leaves the firm claims work that was not done.
    #
    # And a pack containing a Balance Sheet, a Statement of Profit and Loss and
    # Notes, with no auditor's report and no statement that there is none,
    # reads like a complete audited set to anybody who is not looking for the
    # absence. Saying so plainly costs one paragraph.
    elements.append(
        Paragraph(
            "These financial statements have been PREPARED from the books of "
            "account. They are not audited, and this document does not contain "
            "an independent auditor's report under section 143 of the Companies "
            "Act 2013, or a report under the Companies (Auditor's Report) Order "
            "2020. Where an audit is required, the auditor's report is a "
            "separate document issued and signed by the auditor.",
            st["note"],
        )
    )
    if udin:
        elements.append(Spacer(1, 3 * mm))
        elements.append(
            Paragraph(
                "The UDIN above was obtained by the signing member from the "
                "ICAI UDIN portal and can be verified there. It is recorded "
                "here, not generated by this software.",
                st["note"],
            )
        )


# ── Balance Sheet section ─────────────────────────────────────────────────────

def _presentation(statements: dict):
    """How the statements are to be presented, and in what unit.

    Schedule III, Division I, General Instructions para 4 requires the figures
    to be rounded — "shall be rounded off" since the 24 March 2021 amendment —
    to a unit chosen from a set the statute fixes by total income. This PDF
    used to print to the rupee and caption it "All figures in Indian Rupees",
    which is not one of the permitted presentations.

    The rounded figures are struck ONCE, in the statements service, so the PDF
    and the web page cannot disagree about a number the CA has signed. This
    only chooses between them and names the unit.

    A snapshot taken before rounding existed has no "rounding" block. Those
    fall back to the old rupee presentation rather than failing to render:
    refusing to open a statement a CA already has is the worse outcome, and
    re-generating it picks up the new presentation.
    """
    comparatives = statements.get("comparatives") or {}
    rounding = statements.get("rounding")

    if not rounding:
        def _bs(d):
            if not d:
                return None
            return {"equity_and_liabilities": d.get("equity_and_liabilities", {}),
                    "assets": d.get("assets", {}),
                    "total_equity_and_liabilities": d.get("total_equity_and_liabilities_paise", 0),
                    "total_assets": d.get("total_assets_paise", 0)}

        def _pl(d):
            if not d:
                return None
            return {"income": d.get("income", {}), "expenses": d.get("expenses", {}),
                    "total_income": d.get("total_income_paise", 0),
                    "total_expense": d.get("total_expense_paise", 0),
                    # A snapshot taken before POST-C-151 holds neither: None, and the two rows are not drawn on its copy.
                    "profit_before_exceptional": d.get("profit_before_exceptional_paise"),
                    "exceptional_items": d.get("exceptional_items_paise"),
                    "profit_before_tax": d.get("profit_before_tax_paise", 0),
                    "tax_expense": d.get("tax_expense_paise", 0),
                    "profit_after_tax": d.get("profit_after_tax_paise", 0)}

        return (_bs(statements.get("balance_sheet")), _bs(comparatives.get("balance_sheet")),
                _pl(statements.get("profit_loss")), _pl(comparatives.get("profit_loss")),
                _rs, "All figures in Indian Rupees (Rs.).")

    comp = rounding.get("comparative")
    return (rounding["current"]["balance_sheet"],
            comp["balance_sheet"] if comp else None,
            rounding["current"]["profit_loss"],
            comp["profit_loss"] if comp else None,
            _format_indian,
            f"All figures {rounding['label']}, rounded under Schedule III "
            f"General Instructions para 4.")


def _payables_parts(statements: dict) -> tuple[list, list]:
    """[(label, this year, the year before)] for the two parts of Trade payables, in the unit the statements are printed in, and the
    sentences said about them (POST-A-595). Empty for a snapshot taken before the split existed. None is a part that is not known."""
    split = statements.get("trade_payables_split")
    if not split:
        return [], []
    if statements.get("rounding"):
        cur, comp, keys = (split["rounded"] or {}).get("current"), (split["rounded"] or {}).get("comparative"), ("msme", "others")
    else:
        cur, comp, keys = split.get("current"), split.get("comparative"), ("msme_paise", "others_paise")
    return ([(label, (cur or {}).get(k), (comp or {}).get(k)) for label, k in zip(split["labels"], keys, strict=True)],
            list(split.get("notes") or []))


def _bs_section(elements, st, bs_data: dict, comp: dict | None = None,
                fmt=None, caption: str | None = None, payables: tuple[list, list] = ([], [])):
    fmt = fmt or _rs
    elements.append(Paragraph("BALANCE SHEET", st["section"]))
    elements.append(
        Paragraph(
            "As per Schedule III, Companies Act 2013. "
            + (caption or "All figures in Indian Rupees (Rs.)."),
            st["note"],
        )
    )
    elements.append(Spacer(1, 3 * mm))

    eq_lib = bs_data.get("equity_and_liabilities", {})
    assets = bs_data.get("assets", {})

    _EQUITY_LABELS = {
        "share_capital":              "Share capital",
        "reserves_and_surplus":       "Reserves and surplus",
        "share_warrants":             "Money received against share warrants",
        "share_application_money":    "Share application money pending allotment",
        "long_term_borrowings":       "Long-term borrowings",
        "deferred_tax_liabilities":   "Deferred tax liabilities (Net)",
        "other_long_term_liabilities":"Other Long-term liabilities",
        "long_term_provisions":       "Long-term provisions",
        "short_term_borrowings":      "Short-term borrowings",
        "trade_payables":             "Trade payables",
        "other_current_liabilities":  "Other current liabilities",
        "short_term_provisions":      "Short-term provisions",
    }
    _ASSET_LABELS = {
        "tangible_assets":              "Property, Plant and Equipment",
        "intangible_assets":            "Intangible assets",
        "capital_wip":                  "Capital work-in-progress",
        "intangible_assets_under_development": "Intangible assets under development",
        "long_term_investments":        "Non-current investments",
        "deferred_tax_assets":          "Deferred tax assets (net)",
        "long_term_loans_and_advances": "Long-term loans and advances",
        "other_non_current_assets":     "Other non-current assets",
        "current_investments":          "Current investments",
        "inventories":                  "Inventories",
        "trade_receivables":            "Trade receivables",
        "cash_and_bank":                "Cash and cash equivalents",
        "short_term_loans_and_advances":"Short-term loans and advances",
        "other_current_assets":         "Other current assets",
    }

    # Schedule III's prescribed format has a "Figures as at the end of the
    # previous reporting period" column, and General Instructions para 5 makes
    # it mandatory for every item. A two-column balance sheet is not the
    # prescribed format and cannot be laid before members or attached to
    # AOC-4. `comp` is None only for the first statements after
    # incorporation, which para 5 excepts.
    comp_eq = (comp or {}).get("equity_and_liabilities", {})
    comp_assets = (comp or {}).get("assets", {})
    prev_hdr = "Previous year"

    # Equity & Liabilities table
    eq_rows = [["Equity & Liabilities", "Amount"] + ([prev_hdr] if comp else [])]
    for k, label in _EQUITY_LABELS.items():
        # Money taken for shares not yet issued: drawn only where a year holds some, as the screen does.
        if k in ("share_warrants", "share_application_money") and not (eq_lib.get(k) or comp_eq.get(k)):
            continue
        row = [label, fmt(eq_lib.get(k, 0))]
        if comp:
            row.append(fmt(comp_eq.get(k, 0)))
        eq_rows.append(row)
        if k == "trade_payables":
            # Long labels, so each wraps in its own cell; the figures are part of the row above and in no total of their own.
            for part, now, before in payables[0]:
                eq_rows.append([Paragraph(part, st["note"]), "Not known" if now is None else fmt(now)]
                               + ([("Not known" if before is None else fmt(before))] if comp else []))
    total_el = bs_data.get("total_equity_and_liabilities", sum(eq_lib.values()))
    total_row = ["TOTAL EQUITY AND LIABILITIES", fmt(total_el)]
    if comp:
        total_row.append(fmt(comp.get("total_equity_and_liabilities", sum(comp_eq.values()))))
    eq_rows.append(total_row)

    # Assets table
    asset_rows = [["Assets", "Amount"] + ([prev_hdr] if comp else [])]
    for k, label in _ASSET_LABELS.items():
        row = [label, fmt(assets.get(k, 0))]
        if comp:
            row.append(fmt(comp_assets.get(k, 0)))
        asset_rows.append(row)
    total_a = bs_data.get("total_assets", sum(assets.values()))
    total_arow = ["TOTAL ASSETS", fmt(total_a)]
    if comp:
        total_arow.append(fmt(comp.get("total_assets", sum(comp_assets.values()))))
    asset_rows.append(total_arow)

    avail = PAGE_W - 60 * mm
    col_w = ([avail * 0.52, avail * 0.24, avail * 0.24] if comp
             else [avail * 0.70, avail * 0.30])

    for rows in [eq_rows, asset_rows]:
        t = Table(rows, colWidths=col_w, repeatRows=1)
        t.setStyle(_table_style(has_total_row=True))
        elements.append(t)
        elements.append(Spacer(1, 4 * mm))
    elements.extend(Paragraph(n, st["note"]) for n in payables[1])


# ── P&L section ───────────────────────────────────────────────────────────────

def _pl_section(elements, st, pl_data: dict, comp: dict | None = None,
                fmt=None, caption: str | None = None, eps: dict | None = None):
    fmt = fmt or _rs
    elements.append(Paragraph("STATEMENT OF PROFIT AND LOSS", st["section"]))
    elements.append(
        Paragraph(
            "As per Schedule III, Companies Act 2013. "
            + (caption or "All figures in Indian Rupees (Rs.)."),
            st["note"],
        )
    )
    elements.append(Spacer(1, 3 * mm))

    _INCOME_LABELS = {
        "revenue_from_operations": "Revenue from operations",
        "other_income":            "Other income",
    }
    _EXPENSE_LABELS = {
        "cost_of_materials_consumed":   "Cost of materials consumed",
        "purchases_of_stock_in_trade":  "Purchases of Stock-in-Trade",
        "changes_in_inventories":       "Changes in inventories of finished goods, work-in-progress and Stock-in-Trade",
        "employee_benefit_expense":     "Employee benefits expense",
        "finance_costs":                "Finance costs",
        "depreciation_and_amortisation":"Depreciation and amortisation expense",
        "other_expenses":               "Other expenses",
    }

    income  = pl_data.get("income", {})
    expense = pl_data.get("expenses", {})

    # Schedule III General Instructions para 5 — the corresponding amounts for
    # the preceding period, for every item. None only for the first statements
    # after incorporation, which para 5 excepts.
    c_income = (comp or {}).get("income", {})
    c_expense = (comp or {}).get("expenses", {})

    def _p(v):
        """A cell in the previous-year column, or nothing when there is none."""
        return [fmt(v)] if comp else []

    rows = [["Particulars", "Amount"] + (["Previous year"] if comp else [])]
    rows.append(["I. INCOME", ""] + ([""] if comp else []))
    for k, label in _INCOME_LABELS.items():
        rows.append([f"   {label}", fmt(income.get(k, 0))] + _p(c_income.get(k, 0)))
    total_income = pl_data.get("total_income", sum(income.values()))
    rows.append(["   Total Income", fmt(total_income)]
                + _p((comp or {}).get("total_income", 0)))

    rows.append(["II. EXPENSES", ""] + ([""] if comp else []))
    for k, label in _EXPENSE_LABELS.items():
        rows.append([f"   {label}", fmt(expense.get(k, 0))] + _p(c_expense.get(k, 0)))
    total_expense = pl_data.get("total_expense", sum(expense.values()))
    rows.append(["   Total Expenses", fmt(total_expense)]
                + _p((comp or {}).get("total_expense", 0)))

    pbt = pl_data.get("profit_before_tax", total_income - total_expense)
    tax = pl_data.get("tax_expense", 0)
    pat = pl_data.get("profit_after_tax", pbt - tax)

    exceptional = pl_data.get("exceptional_items")
    if exceptional is None:         # a snapshot taken before the statements held them (POST-C-151): printed as it was taken
        after = (("III. Profit Before Tax (I - II)", pbt, "profit_before_tax"), ("IV.  Tax expense", tax, "tax_expense"),
                 ("V.   Profit After Tax (III - IV)", pat, "profit_after_tax"))
    else:
        after = (("III. Profit before exceptional items and tax (I - II)", pl_data.get("profit_before_exceptional", pbt), "profit_before_exceptional"),
                 ("IV.  Exceptional items", exceptional, "exceptional_items"), ("V.   Profit before tax (III - IV)", pbt, "profit_before_tax"),
                 ("VI.  Tax expense", tax, "tax_expense"), ("VII. Profit for the period (V - VI)", pat, "profit_after_tax"))
    for label, now, key in after:
        rows.append([label, fmt(now)] + _p((comp or {}).get(key) or 0))
    # Schedule III, Part II, XVI, for a company (POST-C-151): rupees and paise, whatever unit the statement is rounded to.
    if eps and eps["rows"]:
        rows.append(["Earnings per equity share (Rs.)", ""] + ([""] if comp else []))
        for r in eps["rows"]:
            rows.append([f"   {r['label']}"] + ["not stated" if v is None else rupees_paise(v)
                                                 for v in ([r["paise"], r["prior_paise"]] if comp else [r["paise"]])])

    avail = PAGE_W - 60 * mm
    col_w = ([avail * 0.52, avail * 0.24, avail * 0.24] if comp
             else [avail * 0.70, avail * 0.30])
    t = Table(rows, colWidths=col_w, repeatRows=1)
    t.setStyle(_table_style(has_total_row=False))
    elements.append(t)
    if eps:
        elements.append(Spacer(1, 3 * mm))
        for sentence in ([eps["gap"]] if eps["gap"] else [eps["heading"] + ".", *eps["notes"]]):
            elements.append(Paragraph(escape(sentence), st["note"]))


def _division_ii_sections(elements, st, doc: dict):
    """The balance sheet and the statement of profit and loss in the form of Schedule III Division II, for a company that follows Ind AS
    (POST-B-342). The document is `domain/reporting/ind_as.build`'s, the one the screen draws, in the unit it was rounded to; its order is
    the Schedule's own, the assets first."""
    rounding = doc.get("rounding")
    now_key, was_key = ("rounded", "prior_rounded") if rounding else ("paise", "prior_paise")
    total_now, total_was = ("total_rounded", "prior_total_rounded") if rounding else ("total_paise", "prior_total_paise")
    fmt = _format_indian if rounding else _rs
    prior = bool((doc.get("comparatives") or {}).get("present"))
    avail = PAGE_W - 60 * mm
    widths = [avail * 0.52, avail * 0.24, avail * 0.24] if prior else [avail * 0.70, avail * 0.30]
    caption = ("As per Schedule III, Division II (Ind AS), Companies Act 2013. "
               + (f"All figures {rounding['label']}, rounded under Division II General Instructions note 5." if rounding
                  else "All figures in Indian Rupees (Rs.)."))
    label_style = st["body"].clone("division_ii_label", fontSize=8, leading=10, spaceAfter=0)

    def cells(label: str, now, was, indent: str = "") -> list:
        # A long caption wraps in its cell; a drawn string would run into the figure beside it.
        return [Paragraph(indent + escape(label), label_style), "not known yet" if now is None else fmt(now)] + (
            ["not known yet" if was is None else fmt(was)] if prior else [])

    def table(rows: list) -> None:
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(_table_style(has_total_row=False))
        elements.append(t)

    def section_rows(sections: list) -> list:
        rows: list = []
        for sec in sections:
            rows.append([sec["heading"].upper(), ""] + ([""] if prior else []))
            for ln in sec["lines"]:
                rows.append(cells(ln["label"], ln[now_key], ln.get(was_key), "&nbsp;&nbsp;&nbsp;"))
                for part in ln.get("parts") or []:
                    rows.append(cells(part["label"], part.get(now_key), part.get(was_key), "&nbsp;" * 8))
            rows.append(cells(sec["total_label"], sec[total_now], sec.get(total_was)))
        return rows

    head = ["Particulars", "Amount"] + (["Previous year"] if prior else [])
    bs, pl = doc["balance_sheet"], doc["profit_and_loss"]
    suffix = "_rounded" if rounding else "_paise"
    elements.append(Paragraph("BALANCE SHEET", st["section"]))
    elements.append(Paragraph(caption, st["note"]))
    elements.append(Spacer(1, 3 * mm))
    table([head] + section_rows(bs["assets"])
          + [cells("Total Assets", bs[f"total_assets{suffix}"], bs.get(f"total_assets_prior{suffix}"))]
          + section_rows(bs["equity_and_liabilities"])
          + [cells("Total Equity and Liabilities", bs[f"total_equity_liabilities{suffix}"], bs.get(f"total_equity_liabilities_prior{suffix}"))])
    elements.append(PageBreak())
    elements.append(Paragraph("STATEMENT OF PROFIT AND LOSS", st["section"]))
    elements.append(Paragraph(caption, st["note"]))
    elements.append(Spacer(1, 3 * mm))
    table([head] + section_rows(pl["revenue"]) + section_rows(pl["expenses"])
          + [cells(r["label"], r[now_key], r.get(was_key)) for r in pl["after_expenses"]])
    elements.append(Spacer(1, 3 * mm))
    waiting = doc["placement"]["open"]
    notes = list(doc["notes"])
    if waiting:
        notes.insert(0, f"{len(waiting)} account{'s are' if len(waiting) != 1 else ' is'} not placed on a line of Division II yet: "
                        + ", ".join(r["account_name"] for r in waiting) + ".")
    notes += [n for sec in bs["equity_and_liabilities"] for ln in sec["lines"] for n in ln.get("parts_notes") or []]
    for n in notes:
        elements.append(Paragraph(escape(n), st["note"]))


def _statement_sections(elements, st, statements_data: dict, is_draft: bool = False):
    """The balance sheet, a page break and the statement of profit and loss, in the form the client's standards call for."""
    if statements_data.get("division_ii"):
        if is_draft:
            elements.append(Paragraph("DRAFT — NOT FOR DISTRIBUTION", st["watermark"]))
        _division_ii_sections(elements, st, statements_data["division_ii"])
        return
    # One presentation for both: para 4's proviso requires the unit to be used uniformly, and a pack whose Balance Sheet is in lakhs and
    # whose P&L is in rupees is not one set of financial statements.
    bs, comp_bs, pl, comp_pl, fmt, caption = _presentation(statements_data)
    if is_draft:
        elements.append(Paragraph("DRAFT — NOT FOR DISTRIBUTION", st["watermark"]))
    _bs_section(elements, st, bs, comp_bs, fmt, caption, _payables_parts(statements_data))
    elements.append(PageBreak())
    if is_draft:
        elements.append(Paragraph("DRAFT — NOT FOR DISTRIBUTION", st["watermark"]))
    _pl_section(elements, st, pl, comp_pl, fmt, caption, statements_data.get("earnings_per_share"))


# ── Public API ────────────────────────────────────────────────────────────────

def generate_financial_statements_pdf(engagement_data: dict, statements_data: dict) -> bytes:
    """
    Generate Schedule III formatted Balance Sheet + P&L PDF.
    All paise values converted to rupees (integer division) for display only.
    """
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=25 * mm, rightMargin=25 * mm,
        topMargin=20 * mm, bottomMargin=20 * mm,
    )
    st = _styles()
    is_draft = engagement_data.get("status") not in ("approved", "locked")
    elements: list = []

    _cover_page(elements, st, engagement_data, "Financial Statements", is_draft)
    elements.append(PageBreak())

    _statement_sections(elements, st, statements_data)

    numbered(doc, elements)
    return buf.getvalue()


def _movement_table(note_data: dict) -> Optional[Table]:
    """The Schedule III fixed-assets MOVEMENT, as a table (FA-05).

    WHY THIS EXISTS AT ALL

        The generic renderer below emits every top-level `note_data` key that
        ends in `_paise` AND is an `int`. `classes` is a list and `totals` is a
        dict, so the movement the note computes — opening gross, additions,
        deductions, closing, and the same four for depreciation, per asset
        class — was dropped on the floor and the PDF printed the same four
        closing figures it always had. A figure the engine gets right and no
        document shows is not a fixed defect (CLAUDE.md), and the movement is
        the whole point of the disclosure: it is what lets a reader tie this
        year's opening to last year's closing.

    Returns None for any note that carries no movement, which is every note but
    this one.
    """
    classes = note_data.get("classes")
    totals = note_data.get("totals")
    if not isinstance(classes, list) or not classes or not isinstance(totals, dict):
        return None
    head = ["Class", "Opening", "Additions", "Deductions", "Closing",
            "Depn charge", "Closing depn", "Net block"]
    rows = [head]
    for c in classes:
        rows.append([
            str(c.get("asset_class") or "—"),
            _rs(c.get("opening_gross_paise", 0)),
            _rs(c.get("additions_paise", 0)),
            _rs(c.get("deductions_paise", 0)),
            _rs(c.get("closing_gross_paise", 0)),
            _rs(c.get("charge_paise", 0)),
            _rs(c.get("closing_accum_paise", 0)),
            _rs(c.get("closing_net_paise", 0)),
        ])
    rows.append([
        "Total",
        _rs(totals.get("opening_gross_paise", 0)),
        _rs(totals.get("additions_paise", 0)),
        _rs(totals.get("deductions_paise", 0)),
        _rs(totals.get("closing_gross_paise", 0)),
        _rs(totals.get("charge_paise", 0)),
        _rs(totals.get("closing_accum_paise", 0)),
        _rs(totals.get("closing_net_paise", 0)),
    ])
    # Seven figures across: a smaller size and closer sides than the other tables, so that crores fit a column in the size they start in.
    width = PAGE_W - 50 * mm
    tbl = Table(rows, colWidths=[width * 0.18] + [width * 0.82 / 7] * 7, repeatRows=1)
    tbl.setStyle(_table_style(has_total_row=True))
    tbl.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    return tbl


#: What a revaluation or an impairment moved, class by class (POST-B-222), under the movement because eight columns are all a page takes.
_VALUE_COLUMNS = (("Cost revalued by", "revaluation_paise"), ("Its depreciation by", "accum_on_revaluation_paise"), ("Impairment in the year", "impairment_paise"),
                  ("Impairment to date", "closing_impairment_paise"))


def _value_changes(note_data: dict, st: dict) -> list:
    """The revaluations and impairments behind the movement, and what the Standards ask to be said of them. Nothing at all for a client that has none."""
    said = [d for d in note_data.get("disclosures") or [] if isinstance(d, str)]
    totals = note_data.get("totals") or {}
    keys = [k for _, k in _VALUE_COLUMNS]
    out: list = []
    if any(int(totals.get(k) or 0) for k in keys):
        moved = [c for c in note_data.get("classes") or [] if any(int(c.get(k) or 0) for k in keys)]
        rows = [["Class", *(h for h, _ in _VALUE_COLUMNS)], *([str(c.get("asset_class") or "—"), *(_rs(c.get(k, 0)) for k in keys)] for c in moved),
                ["Total", *(_rs(totals.get(k, 0)) for k in keys)]]
        width = PAGE_W - 50 * mm
        tbl = Table(rows, colWidths=[width * 0.24] + [width * 0.19] * 4, repeatRows=1)
        tbl.setStyle(_table_style(has_total_row=True))
        out = [Spacer(1, 3 * mm), Paragraph("Revaluation and impairment. The closing figures above count these.", st["note"]), Spacer(1, 1 * mm), tbl]
    return out + [Paragraph(f"\u2022 {s}", st["note"]) for s in map(_typed, said)]


def _note_qualifications(note_data: dict, st: dict) -> list:
    """The sentences saying what a note cannot vouch for.

    `statutory_gaps` is a LIST, so the generic `_paise`-and-int renderer never
    saw it either — and a movement printed without the sentence stating that
    the ledger and the register disagree is exactly the disclosure a reader
    would rely on and should not.
    """
    gaps = note_data.get("statutory_gaps")
    if not isinstance(gaps, list) or not gaps:
        return []
    out = [Paragraph("What this note does not account for:", st["note"])]
    out.extend(Paragraph(f"\u2022 {g}", st["note"]) for g in map(_typed, (g for g in gaps if isinstance(g, str))))
    return out


def generate_notes_pdf(engagement_data: dict, notes_data: list) -> bytes:
    """
    Generate Notes to Accounts PDF.
    Each note rendered as a section with title, content, and data table.
    """
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=25 * mm, rightMargin=25 * mm,
        topMargin=20 * mm, bottomMargin=20 * mm,
    )
    st = _styles()
    is_draft = engagement_data.get("status") not in ("approved", "locked")
    elements: list = []

    _cover_page(elements, st, engagement_data, "Notes to Accounts", is_draft)
    elements.append(PageBreak())

    elements.append(Paragraph("NOTES TO FINANCIAL STATEMENTS", st["section"]))
    elements.append(
        Paragraph(
            "As required by Schedule III, Companies Act 2013. "
            "All figures in Indian Rupees (Rs.).",
            st["note"],
        )
    )
    elements.append(Spacer(1, 4 * mm))

    for note in sorted(notes_data, key=lambda n: n.get("sequence_no", 99)):
        elements.append(Paragraph(_typed(note.get("title")), st["section"]))
        elements.append(Paragraph(_typed(note.get("content")), st["body"]))

        note_data = note.get("note_data", {})
        # Render monetary fields in note_data as a small table
        monetary_rows = [
            (k.replace("_paise", "").replace("_", " ").title(), _rs(v))
            for k, v in note_data.items()
            if k.endswith("_paise") and isinstance(v, int)
        ]
        if monetary_rows:
            tbl = Table(
                [["Particulars", "Rupees"]] + [[r[0], r[1]] for r in monetary_rows],
                colWidths=[(PAGE_W - 70 * mm) * 0.65, (PAGE_W - 70 * mm) * 0.35],
                repeatRows=1,
            )
            tbl.setStyle(_table_style(has_total_row=False))
            elements.append(tbl)

        movement = _movement_table(note_data)                     # FA-05
        if movement is not None:
            elements.append(Spacer(1, 3 * mm))
            elements.append(movement)
        elements.extend(_value_changes(note_data, st))
        elements.extend(_note_qualifications(note_data, st))

        elements.append(Spacer(1, 6 * mm))

    numbered(doc, elements)
    return buf.getvalue()


def generate_complete_pack_pdf(
    engagement_data: dict,
    statements_data: dict,
    notes_data: list,
    adjustments: list,
) -> bytes:
    """
    Complete year-end pack:
    Cover → Balance Sheet → P&L → Notes → Adjustment Register → Approval History.

    Watermarks 'DRAFT — NOT FOR DISTRIBUTION' if status is not 'approved' or 'locked'.
    All paise values converted to rupees (// 100, integer division) for display only.
    """
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=25 * mm, rightMargin=25 * mm,
        topMargin=20 * mm, bottomMargin=20 * mm,
    )
    st = _styles()
    status   = engagement_data.get("status", "draft")
    is_draft = status not in ("approved", "locked")
    elements: list = []

    # ── Cover ────────────────────────────────────────────────────────────────
    _cover_page(elements, st, engagement_data, "Year-End Pack", is_draft)
    elements.append(PageBreak())

    # ── Balance Sheet and P&L ────────────────────────────────────────────────
    _statement_sections(elements, st, statements_data, is_draft)
    elements.append(PageBreak())

    # ── Notes to Accounts ────────────────────────────────────────────────────
    elements.append(Paragraph("NOTES TO FINANCIAL STATEMENTS", st["section"]))
    for note in sorted(notes_data, key=lambda n: n.get("sequence_no", 99)):
        elements.append(Paragraph(_typed(note.get("title")), st["section"]))
        elements.append(Paragraph(_typed(note.get("content")), st["body"]))
        # The same movement and the same caveats as the notes-only PDF (FA-05).
        # Two renderers of one note is how the pack and the note come to
        # disagree about the same client's fixed assets.
        note_data = note.get("note_data", {}) or {}
        movement = _movement_table(note_data)
        if movement is not None:
            elements.append(Spacer(1, 3 * mm))
            elements.append(movement)
        elements.extend(_value_changes(note_data, st))
        elements.extend(_note_qualifications(note_data, st))
        elements.append(Spacer(1, 4 * mm))
    elements.append(PageBreak())

    # ── Adjustment Register ──────────────────────────────────────────────────
    elements.append(Paragraph("YEAR-END ADJUSTMENT REGISTER", st["section"]))
    elements.append(
        Paragraph("All amounts in Indian Rupees (Rs.). Paise converted to rupees for display.", st["note"])
    )
    elements.append(Spacer(1, 3 * mm))

    adj_rows = [["#", "Type", "Description", "Date", "Amount (Rs.)", "Status"]]
    for i, adj in enumerate(adjustments, start=1):
        adj_rows.append([
            str(i),
            _in_words(adj.get("adjustment_type")).capitalize(),
            adj.get("description") or "",
            day_text(adj["adjustment_date"]) if adj.get("adjustment_date") else "—",
            _rs(adj.get("amount_paise", 0)),   # integer paise → rupees display
            _in_words(adj.get("status")).upper(),
        ])
    if len(adj_rows) == 1:
        adj_rows.append(["—", "—", "No adjustments recorded", "—", "—", "—"])

    avail_w = PAGE_W - 50 * mm
    adj_col_w = [
        avail_w * 0.05, avail_w * 0.16, avail_w * 0.32,
        avail_w * 0.14, avail_w * 0.16, avail_w * 0.17,
    ]
    t = Table(adj_rows, colWidths=adj_col_w, repeatRows=1)
    t.setStyle(_table_style(has_total_row=False, words_in=(1, 2, 3, 5)))
    elements.append(t)
    elements.append(PageBreak())

    # ── Approval History ─────────────────────────────────────────────────────
    elements.append(Paragraph("APPROVAL HISTORY", st["section"]))
    elements.append(Spacer(1, 3 * mm))

    # The names are the exporting route's (`_with_names`): an engagement holds ids, and an id was what this table printed.
    hist_rows = [["Event", "By", "Date", "Status"]]
    if engagement_data.get("submitted_at"):
        hist_rows.append(["Submitted for Review",
                           engagement_data.get("submitted_by_name") or "Name not available",
                           day_text(engagement_data["submitted_at"]), "SUBMITTED"])
    if engagement_data.get("approved_at"):
        hist_rows.append(["Manager Approved",
                           engagement_data.get("approved_by_name") or "Name not available",
                           day_text(engagement_data["approved_at"]), "APPROVED"])
    if engagement_data.get("final_approved_at"):
        hist_rows.append(["Partner Final Approval",
                           engagement_data.get("final_approved_by_name") or "Name not available",
                           day_text(engagement_data["final_approved_at"]), "LOCKED"])
    if len(hist_rows) == 1:
        hist_rows.append(["No approval history", "—", "—", "—"])

    hist_col_w = [avail_w * 0.35, avail_w * 0.25, avail_w * 0.20, avail_w * 0.20]
    th = Table(hist_rows, colWidths=hist_col_w, repeatRows=1)
    th.setStyle(_table_style(has_total_row=False, words_in=(1, 2, 3)))
    elements.append(th)
    elements.append(Spacer(1, 8 * mm))

    elements.append(
        Paragraph(
            escape(generated_note(engagement_data.get("firm_name"),
                                  f"{ist_now().strftime('%d %b %Y %H:%M')} IST")),
            st["note"],
        )
    )

    numbered(doc, elements)
    return buf.getvalue()
