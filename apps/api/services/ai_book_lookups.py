"""The client AI reads the books: read-only lookups the SERVER chooses, and a check that a reply states no figure they did not give.

DECIDED BY THE OWNER 29-11-2026 (POST-B-082): the assistant may READ a client's books, never write them, through Groq with zero
data retention, built and tested on the demo firm's made-up data, and switched on for real client data once counsel's reading of
the lawful basis is in (the owner's list, S1).

HOW IT READS. The model never asks for a read. The server looks at the words of the question (`chosen`) and runs the lookups they
point to, each over an engine that already answers the same question on a screen, scoped to the one client the caller may see
(the route has asserted it). What a lookup found goes to the model as the only figures it may state, worded with `rupee_text`;
what it could not read is said in words, never left out. The same facts come back to the screen beside the reply, so the person
sees what the answer was given.

HOW A REPLY IS CHECKED. "A model may word a computed fact and may not add to it" (the design record, ai.md). `ungrounded` finds
every rupee amount the reply names and keeps the ones that are not among the figures supplied (to the paise, or to the whole
rupee). A reply with one is not shown: the route answers that it named a figure the books did not give, with the facts.

WHICH FIRMS. `enabled_for` answers True in mock mode (no real data) and, against a database, only for a firm named in
`AI_BOOK_LOOKUP_FIRMS` (comma-separated firm ids, empty by default): the demo firm, until counsel's reading is in. Every other firm's
chat is exactly as before.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional

from domain.ai.which_month import month_named
from domain.day_text import day_text
from domain.money_sentence import rupee_text

_logger = logging.getLogger("caflow.ai.book_lookups")

ENV_FIRMS = "AI_BOOK_LOOKUP_FIRMS"

#: The words that point a question to a lookup. Lower-case, matched as whole words or phrases in the question.
WORDS: dict[str, tuple[str, ...]] = {
    "gst": ("gst", "gstr", "gstr-3b", "3b", "itc", "input tax", "input credit", "output tax", "tax payable", "cash payable"),
    "receivables": ("receivable", "receivables", "debtor", "debtors", "owes us", "owe us", "customers owe", "collect",
                    "collections", "outstanding invoice", "outstanding invoices", "unpaid invoice", "unpaid invoices",
                    "ageing", "aging"),
    "payables": ("payables", "creditor", "creditors", "we owe", "owe to", "supplier", "suppliers", "vendor",
                 "vendors", "unpaid bill", "unpaid bills", "outstanding bill", "outstanding bills"),
    "tds": ("tds", "challan", "tax deducted", "deducted at source", "deposit due"),
    "compliance": ("overdue", "deadline", "deadlines", "due date", "compliance", "late filing", "pending return",
                   "pending returns", "not filed"),
}

#: What a person must be able to read for each lookup: the pair the screen that shows the same figures asks. The AI is not a way round a tick (POST-A-447).
ASKS: dict[str, tuple[str, str]] = {
    "gst": ("gst", "read"), "receivables": ("accounting", "read"), "payables": ("accounting", "read"), "tds": ("tds", "read"), "compliance": ("compliance", "read"),
}
#: Read by the person, beside the reply, and by the model, in the prompt.
NOT_THEIRS = "Not part of your access, so it was not read. A Partner decides who may see it."


def enabled_for(firm_id: Optional[str]) -> bool:
    """Whether this firm's client AI reads its books. Mock mode: yes (the data is made up). A database: only a firm named in
    AI_BOOK_LOOKUP_FIRMS."""
    from core import db_provider
    if db_provider.service_db_or_none() is None:
        return True
    named = {part.strip() for part in (os.getenv("AI_BOOK_LOOKUP_FIRMS") or "").split(",") if part.strip()}
    return bool(firm_id) and str(firm_id) in named


def chosen(question: str) -> list[str]:
    """The lookups a question points to, in a fixed order. None when it names nothing in the books."""
    text = " " + re.sub(r"[^a-z0-9\-]+", " ", (question or "").lower()) + " "
    out = []
    for key, words in WORDS.items():
        if any(f" {w} " in text for w in words):
            out.append(key)
    return out


@dataclass
class Fact:
    """One lookup's answer: a title, its lines (each an amount in paise or words), and, where it could not be read, why."""
    key: str
    title: str
    lines: list[dict] = field(default_factory=list)
    unread: Optional[str] = None

    def as_dict(self) -> dict:
        return {"key": self.key, "title": self.title, "lines": self.lines, "unread": self.unread}


def _line(label: str, paise: Optional[int] = None, note: Optional[str] = None, record: Optional[tuple[str, Optional[str]]] = None) -> dict:
    """`record` is what the line is about, (kind, id), for the screen to open. It is never put in the prompt."""
    return {"label": label, "amount_paise": None if paise is None else int(paise), "note": note,
            "record": {"kind": record[0], "id": str(record[1])} if record and record[1] else None}


# ── The lookups, each over an engine a screen already uses ───────────────────────────────────────────────────────────────────

def _period_key(period: Optional[object]) -> tuple[int, int]:
    p = str(period or "")
    if len(p) == 6 and p.isdigit():
        return int(p[2:]), int(p[:2])
    return (0, 0)


def gst_position(firm_id: str, client_id: str, db) -> Fact:
    """The latest GSTR-3B PracticeSync built for each of the client's registrations: tax on outward supplies, credit claimed, tax
    payable and cash payable, as stored on the return the GST screen shows."""
    fact = Fact("gst", "GSTR-3B, the latest return built")
    rows = (db.table("gstr3b_returns")
            .select("id, gstin, period, status, tax_liability_paise, itc_claimed_paise, net_tax_paise, cash_payable_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .order("created_at", desc=True).limit(24).execute().data) or []
    if not rows:
        fact.unread = f"No GSTR-3B has been built for this client in {PRODUCT_NAME}."
        return fact
    latest: dict[str, dict] = {}
    for row in rows:
        g = row.get("gstin") or ""
        if g not in latest or _period_key(row.get("period")) > _period_key(latest[g].get("period")):
            latest[g] = row
    for row in latest.values():
        period = str(row.get("period") or "")
        when = f"{period[:2]}/{period[2:]}" if len(period) == 6 else period
        fact.lines += _gst_lines(f"Return for {when} ({row.get('status') or 'status not recorded'})", row, row.get("id"))
    return fact


def _gst_lines(head: str, figures: dict, return_id: Optional[str]) -> list[dict]:
    record = ("gstr3b", return_id) if return_id else None
    return [_line(f"{head}: {what}", figures.get(column), record=record) for what, column in (
        ("tax on outward supplies", "tax_liability_paise"), ("input tax credit claimed", "itc_claimed_paise"), ("net tax", "net_tax_paise"),
        ("cash payable", "cash_payable_paise"))]


def gst_for_month(firm_id: str, client_id: str, db, month: tuple[int, int]) -> Fact:
    """The GSTR-3B position of one month, for each of the client's registrations: the return built for it where there is one, and otherwise what the books
    give for it as they stand now, by the function the GST screen builds the return with. A quarterly registration's month is its quarter."""
    from domain.gst import return_period
    from services import client_gst_registration_service, gst_return_service
    period = f"{month[1]:02d}{month[0]:04d}"
    fact = Fact("gst", f"GSTR-3B position for {date(month[0], month[1], 1).strftime('%B %Y')}")
    held = [r for r in client_gst_registration_service.held(db, firm_id, client_id) if r.gstin]
    if not held:
        fact.unread = "This client has no GST registration on record."
        return fact
    rows = (db.table("gstr3b_returns")
            .select("id, gstin, period, status, tax_liability_paise, itc_claimed_paise, net_tax_paise, cash_payable_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id).in_("period", sorted({return_period.resolve(period, r.filing_frequency).key for r in held}))
            .order("created_at", desc=True).limit(24).execute().data) or []
    for r in held:
        where = f" of the registration in state {r.state_code}" if len(held) > 1 else ""
        if not r.files_gstr1_and_3b:
            fact.lines.append(_line(f"The registration{where} files another return and no GSTR-3B.", note="none"))
            continue
        window = return_period.resolve(period, r.filing_frequency)
        built = next((x for x in rows if x.get("gstin") == r.gstin and x.get("period") == window.key), None)
        if built:
            fact.lines += _gst_lines(f"Return for {window.label}{where} ({built.get('status') or 'status not recorded'})", built, built.get("id"))
            continue
        books = gst_return_service.gstr3b_from_books(db, firm_id, client_id, window.key, r.gstin, frequency=r.filing_frequency, state_code=r.state_code)
        fact.lines += _gst_lines(f"{window.label}{where}, from the books as they stand now (no return built yet)", books, None)
    return fact


def receivables(firm_id: str, client_id: str, db) -> Fact:
    """What the client's customers owe, from the receivables ageing the Reports screen shows: the total, each age bucket, and the
    five largest open invoices."""
    from services.customer_statement_service import customer_statement_service
    fact = Fact("receivables", "What customers owe (receivables ageing)")
    data = customer_statement_service.ar_aging(db, firm_id, client_id)
    fact.lines.append(_line("Total outstanding", data.get("total_outstanding_paise")))
    for bucket, amount in (data.get("buckets") or {}).items():
        fact.lines.append(_line(f"Outstanding {bucket.replace('_', ' ')}", amount))
    invoices = sorted(data.get("invoices") or [], key=lambda r: -int(r.get("outstanding_paise") or 0))[:5]
    for inv in invoices:
        fact.lines.append(_line(f"Invoice {inv.get('invoice_no') or '(no number)'} due {day_text(inv.get('due_date') or 'on its date')}",
                                inv.get("outstanding_paise"), record=("invoice", inv.get("invoice_id"))))
    return fact


def payables(firm_id: str, client_id: str, db) -> Fact:
    """What the client owes its suppliers, from the payables ageing: the total, each bucket and the five largest open bills."""
    from services.vendor_statement_service import vendor_statement_service
    fact = Fact("payables", "What the client owes suppliers (payables ageing)")
    data = vendor_statement_service.ap_aging(db, firm_id, client_id)
    fact.lines.append(_line("Total outstanding", data.get("total_outstanding_paise")))
    for bucket, amount in (data.get("buckets") or {}).items():
        fact.lines.append(_line(f"Outstanding {bucket.replace('_', ' ')}", amount))
    bills = sorted(data.get("bills") or [], key=lambda r: -int(r.get("outstanding_paise") or 0))[:5]
    for bill in bills:
        fact.lines.append(_line(f"Bill {bill.get('bill_no') or '(no number)'} due {day_text(bill.get('due_date') or 'on its date')}",
                                bill.get("outstanding_paise"), record=("bill", bill.get("bill_id"))))
    return fact


def tds_this_month(firm_id: str, client_id: str, db, today: date) -> Fact:
    """Last month's deductions and what is still to deposit, section by section, from the TDS deposit worksheet (the TDS
    workspace's own reads and match). Last month, because a month's tax is deposited in the following one."""
    from services import tds_deposit_worksheet_service as worksheet
    year, mon = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    window = worksheet.month_window(year, mon)
    quarter_rows, challans = worksheet.read_register(db, firm_id, client_id, window)
    sheet, _mapping, _rows = worksheet.build_sheet(year, mon, window, quarter_rows, challans)
    data = sheet.as_dict()
    fact = Fact("tds", f"TDS deducted in {data['month']} (deposit due {day_text(data['due_date'])})")
    if not data["sections"]:
        fact.unread = f"No TDS deduction is recorded for {data['month']}."
        return fact
    for sec in data["sections"]:
        fact.lines.append(_line(f"Section {sec['section']}: tax deducted", sec["tax_paise"]))
        fact.lines.append(_line(f"Section {sec['section']}: still to deposit", sec["outstanding_paise"]))
    return fact


def overdue_obligations(firm_id: str, client_id: str, db, today: date) -> Fact:
    """The client's obligations that are overdue today by the one rule (`domain/practice/compliance_overdue.is_overdue`)."""
    from core.db_paging import fetch_all
    from domain.practice.compliance_overdue import is_overdue, overdue_filter
    fact = Fact("compliance", "Obligations overdue today")
    rows = fetch_all(lambda: db.table("compliance_records")
                     .select("id, obligation_type, compliance_type, period_label, due_date, status")
                     .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null")
                     .or_(overdue_filter(today)),
                     key="id", label="ai.book_lookups.overdue")
    late = [r for r in rows if is_overdue(r, today)]
    if not late:
        fact.lines.append(_line("No obligation is overdue today.", note="none"))
        return fact
    for r in sorted(late, key=lambda r: str(r.get("due_date") or "")):
        fact.lines.append(_line(f"{r.get('obligation_type') or r.get('compliance_type')} {r.get('period_label') or ''}".strip(),
                                note=f"due {day_text(r.get('due_date'))}, {r.get('status') or 'open'}"))
    return fact


#: What a lookup that was not run is headed.
TITLES = {"gst": "GST", "receivables": "What customers owe", "payables": "What is owed to suppliers", "tds": "TDS", "compliance": "Overdue obligations"}


def run(keys: list[str], firm_id: str, client_id: str, db, today: date, may: Callable[[str, str], bool] = lambda _r, _a: True, question: str = "") -> list[Fact]:
    """Run the chosen lookups. One that fails is said in words and the others still run. With no database (mock mode) each says
    the books are not connected here. One the person may not read (`may`, asked with the pair in `ASKS`) is not run, and says so. A month the
    question names is the month its GST is read for."""
    if db is None:
        return [Fact(key, key, unread="The books are not connected in this mode.") for key in keys]
    month = month_named(question, today)
    table: dict[str, Callable[[], Fact]] = {
        "gst": lambda: gst_for_month(firm_id, client_id, db, month) if month else gst_position(firm_id, client_id, db),
        "receivables": lambda: receivables(firm_id, client_id, db),
        "payables": lambda: payables(firm_id, client_id, db),
        "tds": lambda: tds_this_month(firm_id, client_id, db, today),
        "compliance": lambda: overdue_obligations(firm_id, client_id, db, today),
    }
    facts = []
    for key in keys:
        if not may(*ASKS[key]):
            facts.append(Fact(key, TITLES[key], unread=NOT_THEIRS))
            continue
        try:
            facts.append(table[key]())
        except Exception:                                            # noqa: BLE001
            _logger.exception("ai.book_lookups: the %s lookup could not be read", key)
            facts.append(Fact(key, key, unread="This part of the books could not be read just now."))
    return facts


# ── What the model is given, and the check on what it says ─────────────────────────────────────────────────────────────────────

def as_prompt(facts: list[Fact]) -> str:
    """The block the model is given: the figures read, each worded once, and the rule that these are the only ones it may state."""
    lines = [f"FIGURES READ FROM THIS CLIENT'S BOOKS FOR THIS QUESTION, by {PRODUCT_NAME} just now. State a rupee amount ONLY if it is "
             "written below or in the books block above, exactly as written; never add, subtract, round or work out another amount. "
             "If the answer needs a figure that is not here, say which screen has it."]
    for fact in facts:
        lines.append(f"* {fact.title}:")
        if fact.unread:
            lines.append(f"  - {fact.unread}")
        for line in fact.lines:
            if line["amount_paise"] is not None:
                lines.append(f"  - {line['label']}: {rupee_text(line['amount_paise'], 'Rs ')}")
            else:
                lines.append(f"  - {line['label']}{(' (' + line['note'] + ')') if line.get('note') and line['note'] != 'none' else ''}")
    return "\n".join(lines)


_AMOUNT = re.compile(
    r"(?:₹|\bRs\.?|\bINR)\s*(?P<a>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<u>lakh|lakhs|crore|crores)?"
    r"|(?P<b>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<v>lakh|lakhs|crore|crores|rupees)\b",
    re.IGNORECASE)


def amounts_in(text: str) -> list[int]:
    """Every rupee amount the text names, in paise: "₹1,23,456.50", "Rs 500", "1.2 lakh", "3 crore", "750 rupees"."""
    out = []
    for m in _AMOUNT.finditer(text or ""):
        digits = (m.group("a") or m.group("b") or "").replace(",", "")
        unit = (m.group("u") or m.group("v") or "").lower()
        try:
            whole, _, frac = digits.partition(".")
            paise = int(whole or "0") * 100 + int((frac + "00")[:2] if frac else "0")
        except ValueError:
            # text the pattern matched that is not a number after all is no amount; the rest of the reply is still read
            continue
        if unit.startswith("lakh"):
            paise *= 100_000
        elif unit.startswith("crore"):
            paise *= 10_000_000
        out.append(paise)
    return out


def ungrounded(answer: str, facts: list[Fact], supplied_texts: list[str]) -> list[int]:
    """The amounts (paise) the answer names that are not among the figures supplied: the facts' amounts and every amount written in
    the other blocks the model was given. An amount matches to the paise or to the whole rupee (truncated or rounded)."""
    allowed: set[int] = set()
    for fact in facts:
        for line in fact.lines:
            if line["amount_paise"] is not None:
                allowed.add(abs(int(line["amount_paise"])))
    for text in supplied_texts:
        allowed.update(abs(a) for a in amounts_in(text))
    wholes = {a // 100 for a in allowed} | {(a + 50) // 100 for a in allowed}
    return [a for a in amounts_in(answer) if a not in allowed and (a % 100 != 0 or a // 100 not in wholes)]


WITHHELD = ("The reply named a figure that is not among the figures read from this client's books, so it is not shown. "
            "The figures read are listed below; ask again or open the screen that has the figure you need.")
