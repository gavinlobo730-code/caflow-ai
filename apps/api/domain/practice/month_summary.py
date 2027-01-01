"""One page for a client about one month: what goes on it and in which words (POST-B-181).

WHAT THE OWNER DECIDED (1-12-2026)
    A one-page branded monthly summary for the client, prepared from the books: GST filed, TDS deposited, the five largest expenses, what customers owe by age, and three
    things to fix. The CA checks it and presses Send. Nothing is sent by itself.

THE PURE HALF. It reads nothing and works out no figure of the books: every amount is a figure another module already gives a screen (the profit and loss, the receivables
ageing, the challan register, the saved return, the deadline list), chosen, put in order and worded here. `services/month_summary_service.py` does the reading.

THE THREE THINGS ARE SUGGESTED BY RULE AND CHOSEN BY THE CA. Each suggestion is a fact in the client's words, in a fixed order: a date that has passed, tax deducted and not
deposited, papers asked for, bank lines nobody has explained, credit waiting for a supplier, old customer dues. Until the CA has saved a choice the first three are shown;
what they saved is theirs, word for word, however the books move afterwards.

"NOT READ" IS NEVER "NONE". A part that could not be read is named in `gaps`, and a page with a gap is not sent.
"""
from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any, Iterable, Mapping, Optional, Sequence

from domain import compliance_names
from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text
from domain.practice.compliance_overdue import NOT_REQUIRED, is_filed, is_overdue, obligation_kind

MOST_POINTS, LONGEST_POINT, LONGEST_NOTE, MOST_EXPENSES = 3, 220, 500, 5
#: How the ageing's own buckets are headed on the page.
AGE_WORDS = {"not_due": "Not due yet", "0-30": "Up to 30 days late", "31-60": "31 to 60 days late", "61-90": "61 to 90 days late", "90+": "More than 90 days late"}
_GST, _TDS = ("GST", "CMP", "PMT", "IFF", "ITC"), ("TDS", "TCS")


def month_bounds(month: object, today: date) -> tuple[date, date]:
    """The first and last day of a month written YYYY-MM. One that has not ended is refused: its page would leave part of it out."""
    text = str(month or "")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text) or int(text[:4]) < 2017:
        raise ValueError("Choose a month, written as a year and a month: 2026-12.")
    year, mon = int(text[:4]), int(text[5:])
    last = date(year, mon, calendar.monthrange(year, mon)[1])
    if last >= today:
        raise ValueError(f"{month_words(last)} has not ended yet, so its summary would leave part of it out.")
    return last.replace(day=1), last


def month_words(day: date) -> str:
    return f"{calendar.month_name[day.month]} {day.year}"


def month_before(first: date) -> date:
    return date(first.year - (first.month == 1), first.month - 1 or 12, 1)


def rupees(paise: Optional[int]) -> str:
    """Whole rupees the Indian way, for a page that is read and not added up. The unit is Rs because the page's font has no rupee sign."""
    return rupee_whole_text(paise, "Rs ")


# ── Filed and deposited ──────────────────────────────────────────────────────────────────────

def _is(record: Mapping[str, Any], heads: Sequence[str]) -> bool:
    return obligation_kind(dict(record)).upper().startswith(tuple(heads))


def _filing_row(record: Mapping[str, Any]) -> dict:
    status, due = record.get("status"), str(record.get("due_date") or "")[:10]
    filed = is_filed(status)
    on = str(record.get("filed_date") or "")[:10]
    done = "Deposited" if obligation_kind(dict(record)).upper().endswith("_DEPOSIT") else "Filed"
    return {"what": f"{compliance_names.name_of(obligation_kind(dict(record)))} {record.get('period_label') or ''}".strip(), "due": due, "done": filed,
            "said": (f"{done} on {day_text(on)}" if on else done) if filed else "Not done yet"}


def filings_of(records: Iterable[Mapping[str, Any]], heads: Sequence[str]) -> list[dict]:
    """The dates of one kind that fell in the month, in date order. One recorded as not owed by this client is left out."""
    mine = [r for r in records if _is(r, heads) and r.get("status") != NOT_REQUIRED]
    return [_filing_row(r) for r in sorted(mine, key=lambda r: (str(r.get("due_date") or ""), obligation_kind(dict(r))))]


def gst_filings(records: Iterable[Mapping[str, Any]]) -> list[dict]:
    return filings_of(records, _GST)


def tds_filings(records: Iterable[Mapping[str, Any]]) -> list[dict]:
    return filings_of(records, _TDS)


def gst_figures(returns: Iterable[Mapping[str, Any]]) -> Optional[dict]:
    """The tax of the GSTR-3B filed for the month before, added over the client's registrations. A return only prepared says nothing: it can still change."""
    filed = [r for r in returns if r.get("status") == "submitted"]
    if not filed:
        return None
    total = {name: sum(int(r.get(column) or 0) for r in filed) for name, column in
             (("tax_paise", "tax_liability_paise"), ("credit_paise", "itc_claimed_paise"), ("cash_paise", "cash_payable_paise"))}
    return {**total, "registrations": len(filed)}


# ── Where the money went ─────────────────────────────────────────────────────────────────────

def _expense_lines(profit_and_loss: Mapping[str, Any]) -> dict[str, tuple[str, int]]:
    out: dict[str, tuple[str, int]] = {}
    for part in ("cost_of_sales", "operating_expenses"):
        for line in (profit_and_loss.get(part) or {}).get("lines") or []:
            out[str(line.get("account_id"))] = (str(line.get("account_name") or "An account with no name"), int(line.get("amount_paise") or 0))
    return out


def top_expenses(this_month: Mapping[str, Any], month_before_it: Mapping[str, Any]) -> dict:
    """The five largest expenses of the month, each beside what it was in the month before, and what all the others came to."""
    now, before = _expense_lines(this_month), _expense_lines(month_before_it)
    ranked = sorted(((name, amount, key) for key, (name, amount) in now.items() if amount > 0), key=lambda x: (-x[1], x[0]))
    shown = ranked[:MOST_EXPENSES]
    total = sum(amount for _name, amount in now.values())
    return {"rows": [{"name": name, "paise": amount, "before_paise": before.get(key, ("", 0))[1]} for name, amount, key in shown],
            "others_paise": total - sum(amount for _name, amount, _key in shown), "total_paise": total,
            "before_total_paise": sum(amount for _name, amount in before.values())}


# ── What customers owe ───────────────────────────────────────────────────────────────────────

def receivables(ageing: Mapping[str, Any], today: date) -> dict:
    buckets = ageing.get("buckets") or {}
    return {"as_on": today.isoformat(), "rows": [{"age": words, "paise": int(buckets.get(key) or 0)} for key, words in AGE_WORDS.items()],
            "total_paise": int(ageing.get("total_outstanding_paise") or 0), "note": ageing.get("no_due_date_note")}


def _largest_old_customer(ageing: Mapping[str, Any]) -> tuple[int, str, int]:
    """(everything over 90 days late, the customer who owes most of it, how much of it is theirs)."""
    owed: dict[str, int] = {}
    for row in ageing.get("invoices") or []:
        if row.get("aging_bucket") == "90+":
            name = str(row.get("customer_name") or "a customer with no name")
            owed[name] = owed.get(name, 0) + int(row.get("outstanding_paise") or 0)
    if not owed:
        return 0, "", 0
    top = min(owed, key=lambda n: (-owed[n], n))
    return sum(owed.values()), top, owed[top]


# ── Three things to fix ──────────────────────────────────────────────────────────────────────

def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def late_dates(records: Iterable[Mapping[str, Any]], today: date) -> list[str]:
    late = sorted((r for r in records if is_overdue(dict(r), today)), key=lambda r: str(r.get("due_date") or ""))
    return [f"{_filing_row(r)['what']} was due on {day_text(r.get('due_date'))} and is not done yet." for r in late]


def suggestions(*, late: Iterable[Mapping[str, Any]], tds_left_paise: int, tds_month: str, asked_for: Sequence[str], bank_lines: int, credit_waiting: Optional[Mapping[str, Any]],
                ageing: Mapping[str, Any], today: date) -> list[dict]:
    """What the books say needs doing, most pressing first, as sentences the client can act on."""
    out = [("late", text) for text in late_dates(late, today)]
    if tds_left_paise > 0:
        out.append(("tds", f"{rupees(tds_left_paise)} of the TDS deducted in {tds_month} is still to be deposited."))
    if asked_for:
        named = "; ".join(asked_for[:3]) + ("; and more" if len(asked_for) > 3 else "")
        out.append(("papers", _clip(f"We are waiting for {_count(len(asked_for), 'paper', 'papers')} we asked you for: {named}.")))
    if bank_lines > 0:
        out.append(("bank", f"{_count(bank_lines, 'line', 'lines')} of your bank statement {'is' if bank_lines == 1 else 'are'} not explained yet. Please tell us what "
                            f"{'it was' if bank_lines == 1 else 'they were'} for."))
    if credit_waiting and int(credit_waiting.get("count") or 0) > 0:
        n = int(credit_waiting["count"])
        out.append(("credit", f"{_count(n, 'purchase bill', 'purchase bills')} of {credit_waiting['month']} with GST of {rupees(credit_waiting['paise'])} "
                              f"{'is' if n == 1 else 'are'} not reported by the supplier yet, so that credit waits. Please ask them to file."))
    old, who, theirs = _largest_old_customer(ageing)
    if old > 0:
        out.append(("customers", _clip(f"Customers owe {rupees(old)} for more than 90 days." + (f" {who} owes {rupees(theirs)} of it." if theirs != old else f" All of it is from {who}."))))
    return [{"kind": kind, "text": text} for kind, text in out]


def _clip(text: str) -> str:
    return text if len(text) <= LONGEST_POINT else text[:LONGEST_POINT - 1].rstrip() + "…"


def points_problem(points: Sequence[str], note: Optional[str]) -> Optional[str]:
    if len(points) > MOST_POINTS:
        return f"The page has room for {MOST_POINTS} things to fix, and {len(points)} are written."
    if any(len(p) > LONGEST_POINT for p in points):
        return f"Keep each thing to fix within {LONGEST_POINT} letters, so that everything stays on one page."
    if note and len(note) > LONGEST_NOTE:
        return f"Keep your own words within {LONGEST_NOTE} letters, so that everything stays on one page."
    return None


def cleaned(points: Iterable[object]) -> list[str]:
    return [t for t in (" ".join(str(p or "").split()) for p in points) if t]


# ── Whether it can go ────────────────────────────────────────────────────────────────────────

MAIL_OFF = "The practice's own mail is switched off on this deployment, so nothing is sent. The page can still be downloaded here."


def why_not_sent(gaps: Sequence[str], sending: bool) -> Optional[str]:
    if gaps:
        return "Part of this page could not be read, so it is not sent. Refresh it, and send it once every part is there."
    if sending:
        return "Somebody is sending this month's page now. Refresh in a minute."
    return None


def file_name(client_name: str, first: date) -> str:
    safe = re.sub(r"[^A-Za-z0-9]+", "-", client_name or "client").strip("-")[:40] or "client"
    return f"{safe}-{first:%Y-%m}-summary.pdf"
