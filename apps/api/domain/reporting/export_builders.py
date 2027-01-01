"""Turn the dict a report endpoint returns into a `ReportDocument` (accounting-16).

Every function here takes the SAME dict the screen's own endpoint serves —
`ReportingService.ledger`, `.trial_balance`, `.cash_flow_statement`,
`customer_statement_service.ar_aging` and `vendor_statement_service.ap_aging` —
and copies it across. That is the whole of the "the export and the screen
cannot disagree" argument: there is no second computation to disagree with.

WHAT IS CHECKED, AND WHAT IS ONLY SAID

    A LEDGER IS REFUSED if it does not foot. Its lines, opening balance and
    closing balance are three figures that must agree by construction (a
    running balance is the opening plus every line before it), so a mismatch
    means the page fetch was incomplete or the report is wrong — and a printed
    ledger that does not add up is the copy that goes to the bank.

    A TRIAL BALANCE AND A CASH FLOW STATEMENT ARE NOT REFUSED when they do not
    balance or reconcile. Both carry a verdict the screen shows (`is_balanced`,
    `reconciles`), and a CA opening one that is out wants the document in hand
    to chase the difference with. The verdict is printed as a note instead, in
    the same words the screen would use, never softened.

    AN AGEING IS REFUSED if its rows do not add to its own total, for the same
    reason a ledger is. SO IS A DAY BOOK: its entries must add to the window's debit
    total and to its credit total, and the two must agree, because every posted
    entry balances.

NOTHING IS COMPUTED. Where a sum is taken (a trial balance's opening and
period columns, which the report returns per row and never as a grand total) it
is a sum of the rows printed directly above it, so the document foots to
itself; no statutory figure is derived.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from domain.accounting.voucher_numbers import cited_as
from domain.day_text import day_text
from domain.income_tax.act_2025 import return_year
from domain.money_sentence import rupee_text
from domain.money_text import minor_units_text
from domain.reporting.cash_flow import HOW_THE_CASH_IS_SORTED
from domain.reporting.export_document import (
    BALANCE, DATE, EMPHASIS, INT, MONEY, SECTION, TEXT,
    Column, ExportRefused, ReportDocument, Row, Table,
)

LEDGER = "ledger"
TRIAL_BALANCE = "trial-balance"
CASH_FLOW = "cash-flow"
AR_AGEING = "ar-ageing"
AP_AGEING = "ap-ageing"
DAY_BOOK = "day-book"
PROFIT_LOSS = "profit-loss"
BALANCE_SHEET = "balance-sheet"
SCHEDULE_III_TREND = "schedule-iii-trend"
BUDGET = "budget-vs-actuals"
SCHEDULE_III = "schedule-iii"
MSME_43BH = "msme-43bh"
AIS_REVIEW = "ais-review"

#: A sheet's name may not carry these, nor exceed 31 characters.
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")


def _span(start: Optional[str], end: Optional[str]) -> str:
    """The period at a report's head, `01 Apr 2026 to 31 Mar 2027`: an end that was not asked for is left out, and nothing is said where neither was."""
    if start and end:
        return f"{day_text(start)} to {day_text(end)}"
    return f"From {day_text(start)}" if start else f"To {day_text(end)}" if end else ""


def slug(text: Optional[str], fallback: str = "report") -> str:
    """A filename-safe fragment. Lower-case, hyphen-separated, never empty."""
    out = re.sub(r"[^A-Za-z0-9]+", "-", str(text or "")).strip("-").lower()
    return out or fallback


def sheet_name(text: Optional[str], fallback: str = "Report") -> str:
    cleaned = _SHEET_BAD.sub(" ", str(text or "")).strip()
    return (cleaned or fallback)[:31]


def _nz(paise: Optional[int]) -> Optional[int]:
    """A zero debit or credit is an empty cell, not a printed 0.00."""
    value = int(paise or 0)
    return value if value else None


def _rs(paise: int) -> str:
    return rupee_text(paise, "Rs.")


def _basis_label(basis: Optional[str]) -> str:
    # Cash basis is management reporting only (IT Act s.145) and never feeds a
    # GST or ITR figure; the screen says so and so does the document.
    return ("Cash (management reporting only)" if (basis or "accrual") == "cash"
            else "Accrual")


# ── Ledger ────────────────────────────────────────────────────────────────────

def ledger_document(led: dict) -> ReportDocument:
    """One account's ledger for a window, opening to closing.

    `led` must carry EVERY line of the window — the caller pages the SQL
    function and merges — because the totals describe the whole window and a
    document of the first thousand lines under a full window's totals would
    simply not add up.
    """
    lines = list(led.get("lines") or [])
    opening = int(led.get("opening_balance_paise") or 0)
    closing = int(led.get("closing_balance_paise") or 0)
    total_dr = int(led.get("total_debit_paise") or 0)
    total_cr = int(led.get("total_credit_paise") or 0)

    sum_dr = sum(int(ln.get("debit_paise") or 0) for ln in lines)
    sum_cr = sum(int(ln.get("credit_paise") or 0) for ln in lines)
    if sum_dr != total_dr or sum_cr != total_cr:
        raise ExportRefused(
            "This ledger was not printed because its lines do not add up to its "
            f"totals (lines: {_rs(sum_dr)} debit / {_rs(sum_cr)} credit; report "
            f"totals: {_rs(total_dr)} / {_rs(total_cr)}). Some lines were not "
            "read; try again, and if it repeats the report itself needs a look.")
    if opening + total_dr - total_cr != closing:
        raise ExportRefused(
            "This ledger was not printed because its opening balance, its "
            "movement and its closing balance do not agree "
            f"({_rs(opening)} + {_rs(total_dr)} - {_rs(total_cr)} is not "
            f"{_rs(closing)}).")
    if lines and int(lines[-1].get("running_balance_paise") or 0) != closing:
        raise ExportRefused(
            "This ledger was not printed because its last running balance "
            "differs from its closing balance.")

    rows: list[Row] = [Row(("", "Opening balance", None, None, None, opening), EMPHASIS)]
    for ln in lines:
        rows.append(Row((
            str(ln.get("entry_date") or "")[:10],
            ln.get("narration") or "",
            cited_as(ln.get("voucher_no"), ln.get("reference_no")),
            _nz(ln.get("debit_paise")),
            _nz(ln.get("credit_paise")),
            int(ln.get("running_balance_paise") or 0),
        )))
    rows.append(Row(("", "Total for the period", None, total_dr, total_cr, None), EMPHASIS))
    rows.append(Row(("", "Closing balance", None, None, None, closing), EMPHASIS))

    table = Table(
        columns=(
            Column("date", "Date", DATE, 1.0),
            Column("particulars", "Particulars", TEXT, 2.8),
            # An invoice number is up to sixteen characters (CGST Rule 46(b)),
            # and a bank-posted entry's reference is longer still; this is wide
            # enough that an ordinary document number sits on one line.
            Column("ref", "Voucher / ref", TEXT, 1.7),
            Column("debit", "Debit", MONEY, 1.15),
            Column("credit", "Credit", MONEY, 1.15),
            Column("balance", "Balance", BALANCE, 1.35),
        ),
        rows=tuple(rows),
    )
    name = led.get("account_name") or ""
    code = led.get("account_code") or ""
    subject = f"{name} ({code})" if code and name else (name or code or "")
    start, end = led.get("start_date") or "", led.get("end_date") or ""
    notes = [
        "Balances are debit-positive; Dr and Cr mark the side of the running "
        "balance. The opening balance is the account's cumulative balance "
        "before the first day of the period.",
        "Lines are read from posted entries only.",
    ]
    if led.get("has_foreign_lines"):
        notes.append(
            "Some lines are in a foreign currency. Every amount here is the "
            "base-currency (INR) figure that drives the balance.")
    meta: list[tuple[str, str]] = []
    if led.get("account_type"):
        meta.append(("Account type", str(led["account_type"])))
    return ReportDocument(
        report_id=LEDGER, title="General Ledger", subject=subject,
        period=_span(start, end),
        tables=(table,), meta=tuple(meta), notes=tuple(notes),
        file_stem=f"ledger-{slug(name or code, 'account')}-{start}-{end}",
        sheet_name=sheet_name(name or "Ledger", "Ledger"),
    )


# ── Day Book ──────────────────────────────────────────────────────────────────

def day_book_document(book: dict) -> ReportDocument:
    """Every posted entry of one client in a window, in the order it was recorded.

    `book` must carry EVERY entry of the window (the caller pages `public.day_book_page` and merges),
    because the totals describe the whole window and a document of the first thousand entries under a
    full window's totals would not add up, which is the reason this REFUSES rather than prints it.

    One AMOUNT per entry: the total of its debit lines, which is also the total of its credit lines
    because the posting kernel refuses an entry that does not balance. The refusal below is the check
    that this is still true of what was read.
    """
    entries = list(book.get("entries") or [])
    total_dr = int(book.get("total_debit_paise") or 0)
    total_cr = int(book.get("total_credit_paise") or 0)
    total_n = int(book.get("total_entries") or 0)

    sum_dr = sum(int(e.get("debit_paise") or 0) for e in entries)
    sum_cr = sum(int(e.get("credit_paise") or 0) for e in entries)
    if len(entries) != total_n or sum_dr != total_dr or sum_cr != total_cr:
        raise ExportRefused(
            "This Day Book was not printed because its entries do not add up to the period's totals "
            f"({len(entries):,} entries, {_rs(sum_dr)} debit / {_rs(sum_cr)} credit; the period holds "
            f"{total_n:,} entries, {_rs(total_dr)} / {_rs(total_cr)}). Some entries were not read; try "
            "again, and if it repeats the report itself needs a look.")
    if total_dr != total_cr:
        raise ExportRefused(
            "This Day Book was not printed because the period's debits and credits differ "
            f"({_rs(total_dr)} debit, {_rs(total_cr)} credit). Every posted entry balances, so an "
            "entry in this period is out of balance and needs a look before a copy leaves the building.")
    unbalanced = [e for e in entries if int(e.get("debit_paise") or 0) != int(e.get("credit_paise") or 0)]
    if unbalanced:
        first = unbalanced[0]
        raise ExportRefused(
            f"This Day Book was not printed because {len(unbalanced):,} entr"
            f"{'y is' if len(unbalanced) == 1 else 'ies are'} out of balance, the first being "
            f"{cited_as(first.get('voucher_no'), first.get('reference_no')) or first.get('entry_id') or 'an entry'} dated "
            f"{day_text(first.get('entry_date'))}.")

    from domain.accounting.journal_source import label_for

    def _origin(source_type: Optional[str]) -> str:
        # An entry posted before its path stamped a source carries none: an empty cell says "no document"
        # truthfully, where `label_for`'s generic fallback would invent a name for it.
        if not (source_type or "").strip():
            return ""
        text = label_for(source_type)
        return text[:1].upper() + text[1:]

    rows: list[Row] = []
    for e in entries:
        rows.append(Row((
            str(e.get("entry_date") or "")[:10],
            cited_as(e.get("voucher_no"), e.get("reference_no")),
            e.get("narration") or "",
            e.get("entry_type") or "",
            _origin(e.get("source_type")),
            int(e.get("debit_paise") or 0),
        )))
    only = book.get("source")
    rows.append(Row(("", "", f"Total for the period ({total_n:,} entries{' of this kind' if only else ''})", "", "",
                     total_dr), EMPHASIS))

    table = Table(
        columns=(
            Column("date", "Date", DATE, 1.0),
            Column("ref", "Voucher / ref", TEXT, 1.7),
            Column("particulars", "Narration", TEXT, 3.2),
            Column("type", "Type", TEXT, 1.0),
            Column("source", "Source", TEXT, 1.5),
            Column("amount", "Amount", MONEY, 1.3),
        ),
        rows=tuple(rows),
    )
    start, end = book.get("start_date") or "", book.get("end_date") or ""
    notes = [
        "Every entry posted in the period, oldest first. Amount is the total of the entry's debit lines, "
        "which equals the total of its credit lines.",
        "Posted entries only. A draft entry has moved nothing in any account and is not listed; the "
        "Journal tab holds it until it is posted or discarded.",
        "A reversed entry and its reversal are both listed.",
    ]
    if only:
        # A book of one kind of document says so first, so a reader never takes its total for the period's.
        notes.insert(0, f"Only entries of one kind of document are listed: {_origin(only) or only}. The total is "
                        "theirs, not the whole period's.")
    return ReportDocument(
        report_id=DAY_BOOK, title="Day Book" + (f" — {_origin(only) or only} only" if only else ""), subject="",
        period=_span(start, end),
        tables=(table,), notes=tuple(notes),
        file_stem=f"day-book-{start}-{end}" + (f"-{only}" if only else ""),
        sheet_name="Day Book", landscape=True,
    )


# ── Trial balance ─────────────────────────────────────────────────────────────

def trial_balance_document(tb: dict, *, basis: str = "accrual") -> ReportDocument:
    lines = list(tb.get("lines") or [])
    periodic = bool(tb.get("start_date"))
    as_of = tb.get("as_of_date") or ""
    grand_dr = int(tb.get("total_debit_paise") or 0)
    grand_cr = int(tb.get("total_credit_paise") or 0)

    columns: tuple[Column, ...]
    if periodic:
        def col(key: str) -> int:
            return sum(int(ln.get(key) or 0) for ln in lines)
        rows = [Row((
            ln.get("account_code") or "", ln.get("account_name") or "",
            _nz(ln.get("opening_debit_paise")), _nz(ln.get("opening_credit_paise")),
            _nz(ln.get("period_debit_paise")), _nz(ln.get("period_credit_paise")),
            _nz(ln.get("total_debit_paise")), _nz(ln.get("total_credit_paise")),
        )) for ln in lines]
        rows.append(Row((
            "", "Total",
            _nz(col("opening_debit_paise")), _nz(col("opening_credit_paise")),
            _nz(col("period_debit_paise")), _nz(col("period_credit_paise")),
            grand_dr, grand_cr,
        ), EMPHASIS))
        columns = (
            Column("code", "Code", TEXT, 0.9),
            Column("account", "Account", TEXT, 3.2),
            Column("open_dr", "Opening Dr", MONEY, 1.3),
            Column("open_cr", "Opening Cr", MONEY, 1.3),
            Column("period_dr", "Period Dr", MONEY, 1.3),
            Column("period_cr", "Period Cr", MONEY, 1.3),
            Column("close_dr", "Closing Dr", MONEY, 1.3),
            Column("close_cr", "Closing Cr", MONEY, 1.3),
        )
        period = _span(tb.get("start_date"), as_of)
    else:
        rows = [Row((
            ln.get("account_code") or "", ln.get("account_name") or "",
            ln.get("account_type") or "",
            _nz(ln.get("total_debit_paise")), _nz(ln.get("total_credit_paise")),
        )) for ln in lines]
        rows.append(Row(("", "Total", "", grand_dr, grand_cr), EMPHASIS))
        columns = (
            Column("code", "Code", TEXT, 0.9),
            Column("account", "Account", TEXT, 3.4),
            Column("type", "Type", TEXT, 1.3),
            Column("debit", "Debit", MONEY, 1.4),
            Column("credit", "Credit", MONEY, 1.4),
        )
        period = f"As at {day_text(as_of)}"

    notes: list[str] = []
    if tb.get("is_balanced", grand_dr == grand_cr):
        notes.append("The trial balance balances: total debits equal total credits.")
    else:
        diff = int(tb.get("difference_paise") or (grand_dr - grand_cr))
        notes.append(
            f"THE TRIAL BALANCE DOES NOT BALANCE. Debits exceed credits by "
            f"{_rs(diff)}." if diff > 0 else
            f"THE TRIAL BALANCE DOES NOT BALANCE. Credits exceed debits by "
            f"{_rs(-diff)}.")
    if periodic:
        notes.append(
            "Profit and Loss accounts show the period's movement alone; the "
            "result of earlier years is carried in 'Surplus brought forward' "
            "where there is one.")
    if tb.get("period_gap"):
        notes.append(str(tb["period_gap"]))
    from_day = f"{tb['start_date']}-to-" if periodic else ""
    return ReportDocument(
        report_id=TRIAL_BALANCE, title="Trial Balance", subject="",
        period=period, tables=(Table(columns, tuple(rows)),),
        meta=(("Basis", _basis_label(basis)),), notes=tuple(notes),
        landscape=periodic,
        file_stem=f"trial-balance-{from_day}{as_of}",
        sheet_name="Trial Balance",
    )


# ── Cash flow ─────────────────────────────────────────────────────────────────

def _flow_label(line: dict) -> str:
    code, name = line.get("account_code") or "", line.get("account_name") or ""
    return f"{code}  {name}".strip() if code else name


def cash_flow_document(cf: dict, *, basis: str = "accrual") -> ReportDocument:
    rows: list[Row] = []
    for key in ("operating", "investing", "financing"):
        sec = cf.get(key) or {}
        label = sec.get("label") or key.title()
        rows.append(Row((label, None), SECTION))
        for line in sec.get("lines") or []:
            rows.append(Row((_flow_label(line), int(line.get("amount_paise") or 0))))
        rows.append(Row((f"Net {label[0].lower()}{label[1:]}",
                         int(sec.get("total_paise") or 0)), EMPHASIS))
        tax = int(cf.get("income_tax_paid_paise") or 0)
        if key == "operating" and tax:
            # AS 3 paragraph 34: taxes on income are disclosed separately, inside operating.
            rows.append(Row(("  of which income tax paid, less refunds", tax)))
    exchange = int(cf.get("exchange_effect_paise") or 0)
    if exchange:
        # AS 3 paragraph 27: apart from the three activities.
        rows.append(Row(("Effect of exchange rates on foreign-currency bank balances", exchange)))
    net = int(cf.get("net_change_paise") or 0)
    opening = int(cf.get("opening_cash_paise") or 0)
    closing = int(cf.get("closing_cash_paise") or 0)
    rows.append(Row(("Net increase / (decrease) in cash and bank", net), EMPHASIS))
    rows.append(Row(("Cash and bank at the start of the period", opening)))
    rows.append(Row(("Cash and bank at the end of the period", closing), EMPHASIS))

    notes = [
        "Prepared under AS 3 by the indirect method (paragraph 18(b)); Division I of Schedule III to "
        "the Companies Act 2013 sets no form for it. Investing and financing follow the actual cash "
        "in posted entries; operating cash is presented as the indirect "
        "reconciliation. Non-cash entries are left out of every section.",
        *HOW_THE_CASH_IS_SORTED,
    ]
    if cf.get("reconciles"):
        notes.append(
            "The statement reconciles: operating, investing and financing cash "
            "add to the net change, which equals closing less opening cash.")
    else:
        ties = (cf.get("operating_reconciliation") or {}).get("ties_out", True)
        why = ("" if ties else
               " The indirect operating reconciliation does not tie to the "
               "operating cash.")
        notes.append(
            "THE STATEMENT DOES NOT RECONCILE: operating, investing and "
            "financing cash do not agree with the change in cash and bank "
            f"balances.{why}")
    excluded = int(cf.get("non_cash_excluded_count") or 0)
    if excluded:
        notes.append(f"{excluded} non-cash entr{'y' if excluded == 1 else 'ies'} "
                     "left out of the statement.")
    start, end = cf.get("start_date") or "", cf.get("end_date") or ""
    return ReportDocument(
        report_id=CASH_FLOW, title="Cash Flow Statement", subject="",
        period=_span(start, end),
        tables=(Table(columns=(Column("particulars", "Particulars", TEXT, 4.2),
                               Column("amount", "Amount", MONEY, 1.4)),
                      rows=tuple(rows)),),
        meta=(("Basis", _basis_label(basis)),), notes=tuple(notes),
        file_stem=f"cash-flow-{start}-to-{end}", sheet_name="Cash Flow",
    )


# ── Profit and Loss, and the Balance Sheet (POST-B-171) ───────────────────────

def _section_lines(section: dict, amount_key: str, *, report: str) -> tuple[list[Row], int]:
    """A section's account lines, and its total, refused if the lines do not add up to the total the report returned."""
    label = section.get("label") or ""
    lines = list(section.get("lines") or [])
    total = int(section.get("total_paise") or 0)
    added = sum(int(ln.get(amount_key) or 0) for ln in lines)
    if added != total:
        raise ExportRefused(
            f"The {report}'s {label or 'section'} does not add up: its lines come to {_rs(added)} and its total is {_rs(total)}. "
            "Nothing was printed; open the report on the screen and tell us, because a statement that does not add up is not sent.")
    rows = [Row((f"{ln.get('account_code') or ''}  {ln.get('account_name') or ''}".strip(), int(ln.get(amount_key) or 0),
                 ln.get("schedule_iii_caption") or None))
            for ln in lines]
    return rows, total


#: The two statements' columns. The Schedule III caption is the report's own (`domain/reporting/schedule_iii`), the one each line is
#: presented under on the screen; it is the last column so the particulars and the amount stay the first two, as the tab's file has them.
_STATEMENT_COLUMNS = (Column("particulars", "Particulars", TEXT, 3.6), Column("amount", "Amount", MONEY, 1.4),
                      Column("caption", "Schedule III caption", TEXT, 2.2))


def profit_loss_document(pl: dict, *, basis: str = "accrual") -> ReportDocument:
    """The Profit and Loss the screen shows, as a document: Revenue, Cost of Sales, Gross Profit, Operating Expenses, Net Profit.
    Every figure is the report's own; the document only checks that each section adds up and that the two profits follow from them."""
    rows: list[Row] = []
    totals = {}
    for key, fallback in (("revenue", "Revenue"), ("cost_of_sales", "Cost of Sales"), ("operating_expenses", "Operating Expenses")):
        section = pl.get(key) or {}
        label = section.get("label") or fallback
        lines, total = _section_lines(section, "amount_paise", report="Profit and Loss")
        totals[key] = total
        rows.append(Row((label, None, None), SECTION))
        rows.extend(lines)
        rows.append(Row((f"Total {label[0].lower()}{label[1:]}", total, None), EMPHASIS))
        if key == "cost_of_sales":
            gross = int(pl.get("gross_profit_paise") or 0)
            if gross != totals["revenue"] - totals["cost_of_sales"]:
                raise ExportRefused("The Profit and Loss's gross profit is not its revenue less its cost of sales. Nothing was printed; "
                                    "open the report on the screen and tell us.")
            rows.append(Row(("Gross profit", gross, None), EMPHASIS))
    net = int(pl.get("net_profit_paise") or 0)
    if net != int(pl.get("gross_profit_paise") or 0) - totals["operating_expenses"]:
        raise ExportRefused("The Profit and Loss's net profit is not its gross profit less its operating expenses. Nothing was printed; "
                            "open the report on the screen and tell us.")
    rows.append(Row(("Net profit" if net >= 0 else "Net loss", net, None), EMPHASIS))
    start, end = pl.get("start_date") or "", pl.get("end_date") or ""
    return ReportDocument(
        report_id=PROFIT_LOSS, title="Profit and Loss", subject="", period=_span(start, end),
        tables=(Table(columns=_STATEMENT_COLUMNS,
                      rows=tuple(rows)),),
        meta=(("Basis", _basis_label(basis)),),
        notes=("Every figure is the Profit and Loss the screen shows for the same client, period and basis.",),
        file_stem=f"profit-and-loss-{start}-to-{end}", sheet_name="Profit and Loss",
    )


def balance_sheet_document(bs: dict, *, basis: str = "accrual") -> ReportDocument:
    """The Balance Sheet the screen shows, as a document: assets, then liabilities, then equity, section by section. Each section must
    add up to the total the report returned, or nothing is printed; a balance sheet whose two sides differ is printed with that said,
    as the trial balance is, because it is a fact about the books and not a slip in the document."""
    rows: list[Row] = []
    side_totals = {}
    for key, heading in (("assets", "Assets"), ("liabilities", "Liabilities"), ("equity", "Equity")):
        rows.append(Row((heading, None, None), SECTION))
        side = 0
        for section in bs.get(key) or []:
            label = section.get("label") or heading
            lines, total = _section_lines(section, "balance_paise", report="Balance Sheet")
            rows.append(Row((label, None, None), SECTION))
            rows.extend(lines)
            rows.append(Row((f"Total {label[0].lower()}{label[1:]}", total, None), EMPHASIS))
            side += total
        side_totals[key] = side
    assets, le = int(bs.get("total_assets_paise") or 0), int(bs.get("total_liabilities_equity_paise") or 0)
    if assets != side_totals["assets"] or le != side_totals["liabilities"] + side_totals["equity"]:
        raise ExportRefused("The Balance Sheet's totals are not the sum of its sections. Nothing was printed; open the report on the "
                            "screen and tell us.")
    rows.append(Row(("Total assets", assets, None), EMPHASIS))
    rows.append(Row(("Total liabilities and equity", le, None), EMPHASIS))
    notes = ["Every figure is the Balance Sheet the screen shows for the same client, date and basis."]
    if bs.get("is_balanced", assets == le):
        notes.append("The balance sheet balances: total assets equal total liabilities and equity.")
    else:
        diff = assets - le
        notes.append(f"THE BALANCE SHEET DOES NOT BALANCE. Assets exceed liabilities and equity by {_rs(diff)}." if diff > 0 else
                     f"THE BALANCE SHEET DOES NOT BALANCE. Liabilities and equity exceed assets by {_rs(-diff)}.")
    as_of = bs.get("as_of_date") or ""
    # A placement that is a reading, not the text's words, is said on the printed statement as on the screen (POST-A-726 (11)).
    for reading in bs.get("readings") or []:
        notes.append(f"{reading['sentence']} Accounts: {', '.join(reading.get('accounts') or [])}.")
    return ReportDocument(
        report_id=BALANCE_SHEET, title="Balance Sheet", subject="", period=f"As at {day_text(as_of)}",
        tables=(Table(columns=_STATEMENT_COLUMNS,
                      rows=tuple(rows)),),
        meta=(("Basis", _basis_label(basis)),), notes=tuple(notes),
        file_stem=f"balance-sheet-{as_of}", sheet_name="Balance Sheet",
    )


# ── Ageing (receivables and payables) ─────────────────────────────────────────

_BUCKETS = (("not_due", "Not due"), ("0-30", "0-30 days"), ("31-60", "31-60 days"),
            ("61-90", "61-90 days"), ("90+", "Over 90 days"))


def _sorted_by_age(docs: Iterable[dict], number_key: str) -> list[dict]:
    # The screen's default: longest-open first. Ties broken by document number
    # so the same data renders the same way on every read.
    return sorted(docs, key=lambda d: (-int(d.get("days_overdue") or 0),
                                       str(d.get(number_key) or "")))


def _advance_named(advance: dict) -> str:
    """The number of a receipt or a payment, or of a note with what it is: what is left of an issued note stands with the advances (POST-A-585)."""
    number = str(advance.get("document_no") or "")
    return f"{number} ({str(advance['kind']).replace('_', ' ')})" if advance.get("kind") else number


def _advances_by_currency(lines: Iterable[dict]) -> Table:
    """What is left of the advances in each currency, in that currency's own money beside the rupees it is carried at (POST-B-192)."""
    def own(line: dict) -> str:
        left, unit = line.get("unapplied_foreign_minor"), line.get("minor_unit")
        return "" if line["currency"] == "INR" else minor_units_text(left, unit) if left is not None and unit is not None else "Not on record"
    return Table(
        heading="Unapplied, by currency",
        columns=(Column("currency", "Currency", TEXT, 1.0), Column("documents", "Documents", INT, 0.8), Column("own", "In its own money", TEXT, 1.6),
                 Column("amount", "Carried at", MONEY, 1.4)),
        rows=tuple(Row((ln["currency"], int(ln["documents"]), own(ln), int(ln["unapplied_base_paise"]))) for ln in lines))



def ageing_document(ageing: dict, *, payable: bool) -> ReportDocument:
    """Open invoices (or bills) by age, with the advances kept apart.

    The buckets are the OPERATIONAL ones a collections or payments run is worked
    from, not the Schedule III statutory columns; the note says so because the
    two are different questions and are not to be reconciled to one another.
    """
    docs_key, party_key, num_key, date_key = (
        ("bills", "vendor_name", "bill_no", "bill_date") if payable
        else ("invoices", "customer_name", "invoice_no", "invoice_date"))
    party_label = "Vendor" if payable else "Customer"
    doc_label = "Bill" if payable else "Invoice"
    docs = _sorted_by_age(ageing.get(docs_key) or [], num_key)
    total = int(ageing.get("total_outstanding_paise") or 0)
    buckets = ageing.get("buckets") or {}

    row_sum = sum(int(d.get("outstanding_paise") or 0) for d in docs)
    bucket_sum = sum(int(buckets.get(k) or 0) for k, _ in _BUCKETS)
    if row_sum != total or bucket_sum != total:
        raise ExportRefused(
            f"This ageing was not printed because its documents ({_rs(row_sum)}) "
            f"and its age buckets ({_rs(bucket_sum)}) do not add to its total "
            f"({_rs(total)}).")

    summary = Table(
        heading="Summary by age",
        columns=tuple(Column(k, label, MONEY, 1.0) for k, label in _BUCKETS)
        + (Column("total", "Total", MONEY, 1.1),),
        rows=(Row(tuple(int(buckets.get(k) or 0) for k, _ in _BUCKETS) + (total,),
                  EMPHASIS),),
    )
    detail_rows = [Row((
        d.get(party_key) or "", d.get(num_key) or "",
        str(d.get(date_key) or "")[:10], int(d.get("days_overdue") or 0),
        dict(_BUCKETS).get(str(d.get("aging_bucket")), str(d.get("aging_bucket") or "")),
        int(d.get("outstanding_paise") or 0),
    )) for d in docs]
    detail_rows.append(Row(("Total outstanding", "", "", None, "", total), EMPHASIS))
    detail = Table(
        heading=f"Open {doc_label.lower()}s",
        columns=(
            Column("party", party_label, TEXT, 2.6),
            Column("document", doc_label, TEXT, 1.5),
            Column("date", "Date", DATE, 1.1),
            Column("days", "Days", INT, 0.7),
            Column("bucket", "Age", TEXT, 1.2),
            Column("outstanding", "Outstanding", MONEY, 1.4),
        ),
        rows=tuple(detail_rows),
    )
    tables = [summary, detail]

    adv = list(ageing.get("advances") or [])
    by_journal = list(ageing.get("journals_on_account") or [])
    journal_total = int(ageing.get("total_journals_on_account_paise") or 0)
    notes = [
        "Buckets are the operational ones, aged from the due date (the "
        f"{doc_label.lower()} date where there is none) — not the Schedule III "
        "statutory columns. Use the ageing schedule for the note to the "
        "balance sheet.",
    ]
    if adv:
        adv_total = int(ageing.get("total_advances_paise") or 0)
        # The report states the net itself (what ties to the control account);
        # `total - adv_total` is only the fallback for a payload that predates
        # the field, and is the same subtraction the report makes.
        stated = ageing.get("net_payable_paise" if payable else "net_receivable_paise")
        net = int(stated) if stated is not None else total - adv_total - journal_total
        with_notes = any(a.get("kind") for a in adv)
        adv_rows = [Row((
            a.get("party_name") or "", _advance_named(a),
            str(a.get("document_date") or "")[:10], int(a.get("days_old") or 0),
            dict(_BUCKETS).get(a.get("aging_bucket"), str(a.get("aging_bucket") or "")),
            int(a.get("unapplied_paise") or 0),
        )) for a in adv]
        adv_rows.append(Row(("Less advances on account", "", "", None, "", adv_total), EMPHASIS))
        if by_journal:
            adv_rows.append(Row(("Less manual journals on account", "", "", None, "", journal_total), EMPHASIS))
        adv_rows.append(Row((("Net payable" if payable else "Net receivable"),
                             "", "", None, "", net), EMPHASIS))
        tables.append(Table(
            heading=("Unapplied payments to vendors" if payable
                     else "Unapplied receipts from customers"),
            columns=(
                Column("party", party_label, TEXT, 2.6),
                Column("document", ("Payment" if payable else "Receipt") + (" or note" if with_notes else ""), TEXT, 1.5),
                Column("date", "Date", DATE, 1.1),
                Column("days", "Days", INT, 0.7),
                Column("bucket", "Age", TEXT, 1.2),
                Column("amount", "Unapplied", MONEY, 1.4),
            ),
            rows=tuple(adv_rows),
        ))
        if ageing.get("advances_by_currency"):
            tables.append(_advances_by_currency(ageing["advances_by_currency"]))
        notes.append(
            "Advances are money that no document has absorbed. They are shown "
            "apart and never enter the buckets, because an advance is not an "
            "open document and adding it would misstate the note.")
    if by_journal:
        tables.append(Table(
            heading=f"Manual journals against no {doc_label.lower()}",
            columns=(
                Column("party", party_label, TEXT, 2.6),
                Column("entry", "Entry", TEXT, 1.5),
                Column("date", "Date", DATE, 1.1),
                Column("amount", "Lowers the balance by", MONEY, 1.6),
            ),
            rows=(*(Row((j.get("party_name") or "", j.get("entry_no") or "", str(j.get("entry_date") or "")[:10], int(j.get("lowers_paise") or 0)))
                    for j in by_journal), Row(("Total", "", "", journal_total), EMPHASIS)),
        ))
        notes.append(f"A manual journal that names a {party_label.lower()} and no {doc_label.lower()} is on their account: it is in the ledger balance and in no bucket.")
    if ageing.get("no_due_date_note"):
        notes.append(str(ageing["no_due_date_note"]))
    for gap in ageing.get("advance_gaps") or []:
        notes.append(str(gap))
    if ageing.get("by_currency"):
        notes.append(
            "Foreign-currency documents are included at their base-currency "
            "(INR) outstanding, which is the figure that ties to the ledger.")
    as_of = ageing.get("as_of") or ""
    kind = "payables" if payable else "receivables"
    return ReportDocument(
        report_id=AP_AGEING if payable else AR_AGEING,
        title=("Accounts Payable Ageing" if payable else "Accounts Receivable Ageing"),
        subject="", period=f"As at {day_text(as_of)}", tables=tuple(tables),
        notes=tuple(notes), landscape=False,
        file_stem=f"ageing-{kind}-{as_of}",
        sheet_name=("AP Ageing" if payable else "AR Ageing"),
    )


def _ratio_text(bps: Optional[int], unit: str) -> Optional[str]:
    """A ratio as the trend screen words it: a percentage to two places, or "times" to two places; nothing where it is undefined."""
    if bps is None:
        return None
    # Basis points, not rupees: a percentage is bps / 100 and "times" is bps / 10,000 (the trend's own two units).
    percent = bps / 100
    times = bps / 10_000
    return f"{percent:.2f}%" if unit == "percent" else f"{times:.2f} times"


def schedule_iii_trend_document(trend: dict) -> ReportDocument:
    """The multi-year trend the screen shows (POST-B-171): the Schedule III captions of the statement of profit and loss and the balance
    sheet, and the item (xii) ratios, one column a financial year. Every figure is the trend endpoint's own; a ratio is printed as the
    screen words it, and one that is undefined (off a zero base) is an empty cell, never a nought."""
    fys = [str(f) for f in (trend.get("fys") or [])]
    unreadable = [str(d) for d in (trend.get("unreadable_fys") or [])]
    if unreadable:
        # A year that could not be read is a failure of the request, not a finding about the books, and the file is the copy that
        # leaves the building: it is refused rather than printed with the year missing.
        raise ExportRefused(f"{', '.join(unreadable)} could not be read just now, so the trend was not exported. Try again in a moment.")
    if not fys:
        raise ExportRefused("The trend has no financial year with anything recorded, so there is nothing to print.")
    columns = (Column("item", "Item", TEXT, 3.6),) + tuple(Column(f"fy{i}", fy, MONEY, 1.2) for i, fy in enumerate(fys))
    ratio_columns = (Column("item", "Ratio", TEXT, 3.6),) + tuple(Column(f"fy{i}", fy, TEXT, 1.2) for i, fy in enumerate(fys))

    def money_rows(lines) -> tuple[Row, ...]:
        out = []
        for line in lines or []:
            values = list(line.get("values_paise") or [])
            values += [None] * (len(fys) - len(values))
            # A nought the trend reports is a reading and is printed; an absent figure is an empty cell.
            out.append(Row((line.get("label") or "",) + tuple(None if v is None else int(v) for v in values[:len(fys)])))
        return tuple(out)

    ratio_rows = []
    for r in trend.get("ratios") or []:
        values = list(r.get("values_bps") or [])
        values += [None] * (len(fys) - len(values))
        label = f"{r.get('clause') or ''} {r.get('label') or ''}".strip()
        # A ratio the books cannot compute is said, as the screen says it; one undefined off a nought base is an empty cell.
        unavailable = "Not computed" if r.get("unavailable_reason") else None
        ratio_rows.append(Row((label,) + tuple(unavailable if v is None else _ratio_text(v, r.get("unit") or "times")
                                               for v in values[:len(fys)])))
    tables = (
        Table(columns=columns, rows=money_rows(trend.get("profit_and_loss")), heading="Statement of profit and loss"),
        Table(columns=columns, rows=money_rows(trend.get("balance_sheet")), heading="Balance sheet"),
        Table(columns=ratio_columns, rows=tuple(ratio_rows), heading="Ratios (Schedule III, item (xii))"),
    )
    # The trend's own sentence that it is a management view and not a statement leads, as it leads the screen.
    notes = [str(trend.get("basis") or "A management view, not a statutory statement.")]
    dropped = trend.get("dropped_fys") or []
    if dropped:
        notes.append("Left out because nothing is recorded in them: " + ", ".join(str(d) for d in dropped) + ".")
    for gap in trend.get("gaps") or []:
        text = gap.get("message") or gap.get("sentence") if isinstance(gap, dict) else gap
        if text:
            notes.append(str(text))
    return ReportDocument(
        report_id=SCHEDULE_III_TREND, title="Multi-year trend", subject="", period=f"{fys[0]} to {fys[-1]}",
        tables=tables, meta=(), notes=tuple(notes),
        landscape=len(fys) > 4, file_stem=f"trend-{fys[0]}-to-{fys[-1]}", sheet_name="Trend",
    )


# ── Budget against actuals (POST-B-171) ───────────────────────────────────────

def budget_document(data: dict) -> ReportDocument:
    """Budget against actuals as the screen shows it: per account, the budget, each quarter's actual, the year's actual and the
    variance. A budget nobody set is an empty cell and so is its variance (a variance against nothing is not a variance); an actual of
    nought is printed, because it is a reading of the books."""
    fy = str(data.get("fy") or "")
    quarters = [str(q.get("label") or "") for q in (data.get("quarters") or [])]
    columns = ((Column("code", "Code", TEXT, 0.8), Column("account", "Account", TEXT, 2.6), Column("type", "Type", TEXT, 1.0),
                Column("budget", "Budget", MONEY, 1.2))
               + tuple(Column(f"q{i}", f"{q} actual", MONEY, 1.1) for i, q in enumerate(quarters))
               + (Column("actual", "Year actual", MONEY, 1.2), Column("variance", "Variance", MONEY, 1.2)))
    rows: list[Row] = []
    for r in data.get("rows") or []:
        actuals = r.get("actuals") or {}
        budget = r.get("budget_paise")
        variance = r.get("variance_paise")
        rows.append(Row((r.get("account_code") or "", r.get("account_name") or "", r.get("account_type") or "",
                         None if budget is None else int(budget))
                        + tuple(int(actuals.get(q) or 0) for q in quarters)
                        + (int(r.get("actual_paise") or 0), None if variance is None else int(variance))))
    totals = data.get("totals") or {}
    rows.append(Row(("", "Total", "", int(totals.get("budget_paise") or 0)) + tuple(None for _ in quarters)
                    + (int(totals.get("actual_paise") or 0), None), EMPHASIS))
    return ReportDocument(
        report_id=BUDGET, title="Budget against actuals", subject="", period=f"FY {fy}",
        tables=(Table(columns=columns, rows=tuple(rows)),),
        notes=("Every figure is the budget against actuals the screen shows for the same client and year. Revenue is shown as a "
               "positive amount earned and an expense as a positive amount spent; a variance is the actual less the budget.",
               "An account with no budget has no variance: a variance against nothing is not a variance."),
        landscape=True, file_stem=f"budget-vs-actuals-{fy}", sheet_name="Budget",
    )


# ── Schedule III (Division I) statements (POST-B-171) ─────────────────────────

def _schedule_iii_section(sec: dict, prior: bool, line, notes: list[str]) -> list[Row]:
    """One caption's rows: its heading, its lines, and its total. Trade payables' two parts (POST-A-595) go under the figure they add up
    to, in no total of their own, and what is said about them goes on `notes`. A heading over one line needs no total under it."""
    lines = sec.get("lines") or []
    added = sum(int(ln.get("paise") or 0) for ln in lines)
    if lines and added != int(sec.get("total_paise") or 0):
        raise ExportRefused(f"The Schedule III caption {sec.get('heading') or ''} does not add up: its lines come to "
                            f"{_rs(added)} and its total is {_rs(int(sec.get('total_paise') or 0))}. Nothing was printed; "
                            "open the statements on the screen and tell us.")
    rows = [Row(((sec.get("heading") or ""), None) + ((None,) if prior else ()), EMPHASIS)]
    for ln in lines:
        rows.append(line(f"  {ln.get('label') or ''}", ln.get("paise"), ln.get("prior_paise")))
        for part in ln.get("parts") or []:
            unknown = "" if part.get("paise") is not None else ": not known yet"
            rows.append(line(f"      {part.get('label') or ''}{unknown}", part.get("paise"), part.get("prior_paise")))
        notes += [str(n) for n in ln.get("parts_notes") or []]
    if len(lines) != 1:
        rows.append(line(sec.get("total_label") or "Total", sec.get("total_paise"), sec.get("prior_total_paise"), EMPHASIS))
    return rows


def schedule_iii_document(d: dict) -> ReportDocument:
    """The Schedule III balance sheet and statement of profit and loss the screen shows, with the corresponding amounts for the
    preceding period where the report carries them (General Instructions para 5). Each caption's lines must add up to its total, or
    nothing is printed; a balance sheet whose sides differ is printed with that said."""
    bs, pl = d.get("balance_sheet") or {}, d.get("profit_and_loss") or {}
    if not isinstance(bs.get("assets"), list) or not isinstance(pl.get("revenue"), list):
        raise ExportRefused("The Schedule III statements could not be read, so nothing was printed. Try again in a moment.")
    comp = d.get("comparatives") or {}
    prior = bool(comp.get("present"))
    period = comp.get("period") or {}

    def cell(v):
        return None if v is None else int(v)

    def line(label, current, before=None, style=None):
        cells = (label, cell(current)) + ((cell(before),) if prior else ())
        return Row(cells, style) if style else Row(cells)

    def heading(label):
        return Row((label, None) + ((None,) if prior else ()), SECTION)

    rows: list[Row] = []
    part_notes: list[str] = []
    division_ii = d.get("division") == "II"
    # Division II prints the assets first and calls income Total Income; every other row is the same rule (POST-B-342).
    funds = ("Equity and liabilities", bs.get("equity_and_liabilities") or [], "Total equity and liabilities", bs, "total_equity_liabilities")
    assets = ("Assets", bs.get("assets") or [], "Total assets", bs, "total_assets")
    for title, sections, total_label, side, key in (
            *((assets, funds) if division_ii else (funds, assets)),
            ("Income" if division_ii else "Revenue", pl.get("revenue") or [], "Total income" if division_ii else "Total revenue", pl, "total_revenue"),
            ("Expenses", pl.get("expenses") or [], "Total expenses", pl, "total_expenses")):
        rows.append(heading(title))
        for sec in sections:
            rows += _schedule_iii_section(sec, prior, line, part_notes)
        rows.append(line(total_label, side.get(f"{key}_paise"), side.get(f"{key}_prior_paise"), EMPHASIS))
    if division_ii:
        rows += [line(r.get("label") or "", r.get("paise"), r.get("prior_paise"), EMPHASIS if r.get("is_total") else None)
                 for r in pl.get("after_expenses") or []]
    else:
        # V to VII, always drawn: Part II prints them whether or not the year holds any (POST-C-151).
        rows.append(line("Profit before exceptional items and tax", pl.get("profit_before_exceptional_paise"),
                         pl.get("profit_before_exceptional_prior_paise"), EMPHASIS))
        rows.append(line("Exceptional items", pl.get("exceptional_items_paise"), pl.get("exceptional_items_prior_paise")))
        rows.append(line("Profit before tax", pl.get("profit_before_tax_paise"), pl.get("profit_before_tax_prior_paise"), EMPHASIS))
        rows.append(line("Tax expense", pl.get("tax_expense_paise"), pl.get("tax_expense_prior_paise")))
        rows.append(line("Profit after tax", pl.get("profit_after_tax_paise"), pl.get("profit_after_tax_prior_paise"), EMPHASIS))
    eps = d.get("earnings_per_share") or {}
    if eps.get("rows"):
        rows.append(heading(eps["heading"]))
        rows += [line(r["label"], r["paise"], r["prior_paise"]) for r in eps["rows"]]
    own = d.get("period") or {}
    fy_start, fy_end = str(own.get("fy_start") or ""), str(own.get("fy_end") or "")
    # Each figure column is headed by the day its period ends, as a statement's comparative column is.
    columns: tuple[Column, ...] = (Column("item", "Particulars", TEXT, 3.4),
                                   Column("current", f"Year to {day_text(fy_end)}" if fy_end else "Current period", MONEY, 1.6))
    if prior:
        columns += (Column("prior", f"Year to {day_text(period.get('fy_end'))}", MONEY, 1.6),)
    notes = [f"Companies Act 2013, Schedule III (Division {'II, Ind AS' if division_ii else 'I'}). Every figure is the statements the screen "
             "shows for the same client and period; statutory statements are on the accrual basis (section 128)."]
    waiting = (d.get("placement") or {}).get("open") or []
    if waiting:
        notes.append(f"{len(waiting)} account{'s are' if len(waiting) != 1 else ' is'} not placed on a line of Division II yet: "
                     + ", ".join(str(r.get("account_name") or "") for r in waiting) + ".")
    notes += [str(n) for n in d.get("notes") or []]
    if not division_ii and (d.get("framework") or {}).get("note"):
        notes.append(str(d["framework"]["note"]))
    notes += [str(n) for n in ([eps["gap"]] if eps.get("gap") else eps.get("notes") or [])]
    if not prior:
        notes.append(str(comp.get("reason") or "The corresponding amounts for the preceding period are not shown."))
    notes += part_notes
    if bs.get("is_balanced") is False:
        diff = int(bs.get("total_assets_paise") or 0) - int(bs.get("total_equity_liabilities_paise") or 0)
        notes.append(f"THE BALANCE SHEET DOES NOT BALANCE. Assets exceed equity and liabilities by {_rs(diff)}." if diff > 0 else
                     f"THE BALANCE SHEET DOES NOT BALANCE. Equity and liabilities exceed assets by {_rs(-diff)}.")
    return ReportDocument(
        report_id=SCHEDULE_III, title="Schedule III financial statements", subject="",
        period=_span(fy_start, fy_end) if fy_start else f"Year ending {day_text(fy_end)}",
        tables=(Table(columns=columns, rows=tuple(rows)),), notes=tuple(notes),
        file_stem=f"schedule-iii-{fy_start or 'to'}-{fy_end}", sheet_name="Schedule III",
    )


# ── The income-tax workings: MSME section 43B(h) and the AIS review (POST-B-171) ─────────────────────────────────────────────

def msme_43bh_document(w: dict) -> ReportDocument:
    """The section 43B(h) working the screen shows, bill by bill, with the year's add-back and release and the MSMED section 16 interest.
    Every figure is the working's own (services/msme_43bh_service.for_financial_year); nothing is added up here but the column totals
    the working's own totals are checked against."""
    fy = str(w.get("financial_year") or "")
    bills = list(w.get("bills") or [])
    columns = (Column("vendor", "Supplier", TEXT, 2.0), Column("bill", "Bill no", TEXT, 1.0), Column("date", "Bill date", DATE, 0.9),
               Column("limit", "MSMED s.15 limit (days)", INT, 0.8), Column("due", "Due by", DATE, 0.9),
               Column("total", "Invoice total", MONEY, 1.1), Column("claimed", "Deduction claimed", MONEY, 1.1),
               Column("in_time", "Paid in time", MONEY, 1.1), Column("late", "Paid late", MONEY, 1.1),
               Column("unpaid", "Still unpaid", MONEY, 1.1), Column("disallowed", "Disallowed this year", MONEY, 1.1),
               Column("basis", "Basis", TEXT, 2.4))
    rows = [Row((b.get("vendor_name") or "", b.get("bill_no") or "", b.get("bill_date") or "",
                 b.get("limit_days"), b.get("due_by") or "", int(b.get("total_paise") or 0), int(b.get("deductible_paise") or 0),
                 int(b.get("paid_in_time_paise") or 0), int(b.get("paid_late_paise") or 0), int(b.get("unpaid_paise") or 0),
                 int(b.get("disallowed_paise") or 0), b.get("reason") or "")) for b in bills]
    disallowed = int(w.get("disallowed_paise") or 0)
    rows.append(Row(("Disallowed this year (added back)", "", "", None, "", None, None, None, None, None, disallowed, ""), EMPHASIS))
    rows.append(Row(("Allowed on payment this year (an earlier year's disallowance paid)", "", "", None, "", None, None, None, None,
                     None, int(w.get("allowed_on_payment_paise") or 0), ""), EMPHASIS))
    tables = [Table(columns=columns, rows=tuple(rows), heading="Section 43B(h): sums payable to micro and small enterprises")]
    carried = [b for b in w.get("carried_over_bills") or [] if b.get("disallowed_paise")]
    if carried:
        ccols = (Column("vendor", "Supplier", TEXT, 2.0), Column("bill", "Bill no", TEXT, 1.0), Column("date", "Bill date", DATE, 0.9),
                 Column("total", "Owed when brought over", MONEY, 1.2), Column("disallowed", "Disallowed by the earlier return", MONEY, 1.3),
                 Column("before", "Allowed in earlier years", MONEY, 1.2), Column("now", "Allowed this year", MONEY, 1.1), Column("left", "Still disallowed", MONEY, 1.1))
        crows = [Row((b.get("vendor_name") or "", b.get("bill_no") or "", b.get("bill_date") or "", int(b.get("total_paise") or 0),
                      int(b["disallowed_paise"]), int(b.get("allowed_before_paise") or 0), int(b.get("allowed_this_year_paise") or 0),
                      int(b.get("left_paise") or 0))) for b in carried]
        tables.append(Table(columns=ccols, rows=tuple(crows),
                            heading="Bills carried over from another system, with the disallowance its CA stated (included in the line above)"))
    interest = w.get("msmed_interest") or {}
    amounts = list(interest.get("amounts") or [])
    if amounts:
        icols = (Column("vendor", "Supplier", TEXT, 2.0), Column("bill", "Bill no", TEXT, 1.0),
                 Column("principal", "Principal", MONEY, 1.1), Column("from", "From", DATE, 0.9), Column("to", "To", DATE, 0.9),
                 Column("months", "Monthly rests", INT, 0.8), Column("interest", "Interest (MSMED s.16)", MONEY, 1.2),
                 Column("basis", "Basis", TEXT, 2.6))
        irows = [Row((a.get("vendor_name") or "", a.get("bill_no") or "", int(a.get("principal_paise") or 0), a.get("from_date") or "",
                      a.get("to_date") or "", a.get("months"), None if a.get("interest_paise") is None else int(a["interest_paise"]),
                      a.get("reason") or "")) for a in amounts]
        tables.append(Table(columns=icols, rows=tuple(irows),
                            heading="MSMED section 16 interest, disallowed by section 23 whether or not it is paid"))
    notes = ["CA review required: a working for the tax computation. Nothing is filed. The first proviso to section 43B does not reach "
             "clause (h), so paying before the return's due date does not save a deduction."]
    for text in list(w.get("gaps") or []) + list(interest.get("gaps") or []) + list(w.get("caveats") or []):
        if text:
            notes.append(str(text))
    return ReportDocument(
        report_id=MSME_43BH, title="MSME section 43B(h) working", subject="", period=f"FY {fy}",
        tables=tuple(tables), notes=tuple(notes), landscape=True, file_stem=f"msme-43bh-{fy}", sheet_name="43B(h)",
    )


#: The AIS review's line statuses, worded as the screen words them (components/tax/AisReview.tsx).
AIS_STATUS_WORDS = {"not_reviewed": "Not reviewed", "matched": "Agreed", "amount_mismatch": "Differs",
                    "not_in_books": "Not in books", "explained": "Explained"}


def ais_review_document(statement: dict, assessment_year: str) -> ReportDocument:
    """The AIS review the screen shows: each line of the Annual Information Statement, what the books carry for it and the CA's
    conclusion. A line nobody has reviewed says so in words; its books figure and difference are empty, never noughts."""
    lines = list(statement.get("records") or [])
    if not lines:
        raise ExportRefused("This year has no AIS statement uploaded, so there is nothing to export.")
    columns = (Column("category", "Information category", TEXT, 1.8), Column("type", "Type", TEXT, 1.2),
               Column("payer", "Payer / deductor", TEXT, 1.8), Column("source", "Source", TEXT, 1.0),
               Column("ais", "AIS amount", MONEY, 1.1), Column("tds", "TDS deducted", MONEY, 1.0),
               Column("books", "Amount in books", MONEY, 1.1), Column("diff", "Difference", MONEY, 1.0),
               Column("status", "Status", TEXT, 0.9), Column("note", "Note", TEXT, 2.0))
    rows = []
    for r in lines:
        books = r.get("books_amount_paise")
        amount = int(r.get("amount_paise") or 0)
        rows.append(Row((r.get("information_label") or "", r.get("transaction_type") or "", r.get("payer") or "",
                         "AIS (published)" if r.get("source") == "json" else "Added by the firm",
                         amount, int(r.get("tds_deducted_paise") or 0),
                         None if books is None else int(books), None if books is None else amount - int(books),
                         AIS_STATUS_WORDS.get(r.get("status") or "not_reviewed", str(r.get("status") or "")), r.get("note") or "")))
    summary = statement.get("summary") or {}
    notes = ["A line nobody has reviewed is marked Not reviewed and has no books figure: a nought there would be a claim about the books.",
             "No tax figure is estimated here."]
    if summary.get("tax_impact_refused"):
        notes.append(str(summary["tax_impact_refused"]))
    return ReportDocument(
        report_id=AIS_REVIEW, title="AIS review", subject="", period=return_year(assessment_year),
        tables=(Table(columns=columns, rows=tuple(rows)),), notes=tuple(notes), landscape=True,
        file_stem=f"ais-review-{return_year(assessment_year).lower().replace(' ', '-')}", sheet_name="AIS review",
    )
