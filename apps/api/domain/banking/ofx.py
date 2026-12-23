"""An OFX or QFX statement: the bank's own export, read by its field names (POST-B-242).

WHAT IS DIFFERENT ABOUT IT. Every other statement is a table whose columns somebody has to recognise. An OFX file names each value
(`<DTPOSTED>`, `<TRNAMT>`, `<NAME>`), so there is no layout to detect and no column to map. A QFX file is the same format with a few
extra tags from one software house, which are ignored here.

TWO SPELLINGS OF ONE FORMAT. Version 1 is SGML, where a value's tag is not closed (`<TRNAMT>-590.00` and then the next tag), and
version 2 is XML. One reading serves both: a tag, and the text up to the next tag. No XML parser is used, so a file cannot make one
expand entities or fetch anything.

WHAT IT CHECKS THAT A TABLE CANNOT SAY. The file carries the account's number and its currency, so a file loaded onto the wrong
account can be refused before a line is stored (`account_mismatch`, `currency_mismatch`). It usually states a balance too, at a date of
its own: that is shown to the CA and proves nothing by itself, because no opening balance comes with it.

THE SIGN IS THE DIRECTION. `TRNAMT` is negative for money out and positive for money in. Where the file's own `TRNTYPE` says the
opposite (a DEBIT with a positive amount) the row contradicts itself and is named, not guessed: a whole file written that way would
otherwise load with every payment as a receipt.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

from core.ist_clock import IST

_ROOT = re.compile(r"<OFX>", re.IGNORECASE)
_TOKEN = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9_.]*)\s*>([^<]*)")
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
#: YYYYMMDD, then optionally a time, fractions and an offset in square brackets: 20261005120000.000[+5.5:IST]
_WHEN = re.compile(r"^(\d{4})(\d{2})(\d{2})(?:(\d{2})(\d{2})(\d{2})?(?:\.\d+)?)?\s*(?:\[\s*([+-]?\d+(?:\.\d+)?)\s*(?::[^\]]*)?\])?")

#: A statement of a bank account and of a credit card. An investment statement is neither and is refused.
_STATEMENTS = ("STMTRS", "CCSTMTRS")
#: What a transaction's type says about its direction, only where the type can mean one thing.
_OUT_TYPES = frozenset({"DEBIT", "CHECK", "DIRECTDEBIT"})
_IN_TYPES = frozenset({"CREDIT", "DEP", "DIRECTDEP"})
_KEPT = ("TRNTYPE", "DTPOSTED", "TRNAMT", "CHECKNUM", "REFNUM", "NAME", "MEMO", "FITID")

NOT_OFX = ("This file does not read as an OFX statement: it has no <OFX> section. Download it from the bank again, or upload the CSV "
           "or Excel export.")
NO_STATEMENT = ("This OFX file holds no bank or card statement (an investment statement is not read). Download the account's "
                "transactions from the bank as OFX, CSV or Excel.")
NO_TXNS = "No transactions found in this OFX file. Check the dates chosen when it was downloaded."


@dataclass(frozen=True)
class OfxRow:
    transaction_date: str
    description: str
    reference_no: Optional[str]
    debit_paise: int
    credit_paise: int


@dataclass(frozen=True)
class OfxUnread:
    column: str
    cell: str
    date: Optional[str]
    description: str


@dataclass(frozen=True)
class OfxStatement:
    rows: tuple[OfxRow, ...]
    unread: tuple[OfxUnread, ...]
    account_no: Optional[str]
    currency: Optional[str]
    stated_balance_paise: Optional[int]
    stated_balance_on: Optional[str]


@dataclass
class _Reading:
    """What one statement section has said so far."""
    account_no: Optional[str] = None
    currency: Optional[str] = None
    balance: Optional[str] = None
    balance_on: Optional[str] = None
    entries: list[dict] = field(default_factory=list)


def decode(content: bytes) -> str:
    """The file as text. Version 1 names a code page in its header and banks do not keep to it, so UTF-8 is tried and then the
    Windows page every one of them is a subset of."""
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _clean(text: str) -> str:
    return " ".join(html.unescape(text or "").split())


def day_of(value: Optional[str]) -> Optional[str]:
    """The Indian day a DTPOSTED falls on. With an offset stated, the instant is moved to IST; with none, the day is the one the bank
    printed (the format says "no offset means GMT", and banks that write a bare date or local midnight do not mean that)."""
    m = _WHEN.match((value or "").strip())
    if not m:
        return None
    y, mo, d, hh, mm, ss, offset = m.groups()
    try:
        if offset is None or hh is None:
            return date(int(y), int(mo), int(d)).isoformat()
        at = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss or 0),
                      tzinfo=timezone(timedelta(minutes=round(float(offset) * 60))))
        return at.astimezone(IST).date().isoformat()
    except ValueError:
        # Not a day of any calendar (31 February, hour 25). The caller names a transaction with no readable day as one it did not read.
        return None


def amount_of(value: Optional[str]) -> Optional[int]:
    """TRNAMT in hundredths, signed. A comma is a decimal point where it is the only separator (the format allows either); None for
    anything that is not an amount."""
    s = re.sub(r"\s", "", value or "")
    if "," in s and "." not in s and re.search(r",\d{1,2}$", s):
        s = s.replace(",", ".")
    s = s.replace(",", "")
    try:
        raw = Decimal(s)
        if not raw.is_finite():
            return None
        return int((raw * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        # Not an amount. The caller names a transaction with no readable amount as one it did not read; no figure is put in its place.
        return None


def _sections(text: str) -> list[_Reading]:
    """One `_Reading` for each statement in the file, in the file's order."""
    start = _ROOT.search(text)
    if not start:
        raise ValueError(NOT_OFX)
    body = _COMMENT.sub("", _CDATA.sub(lambda m: html.escape(m[1]), text[start.start():]))
    found: list[_Reading] = []
    now: Optional[_Reading] = None
    entry: Optional[dict] = None
    inside: list[str] = []          # the aggregates that change what a value inside them means
    for closing, name, raw in _TOKEN.findall(body):
        tag, value = name.upper(), _clean(raw)
        if tag in _STATEMENTS:
            now, entry = (None, None) if closing else (_Reading(), None)
            if now is not None:
                found.append(now)
        elif now is None:
            continue
        elif tag == "BANKTRANLIST":
            entry = None            # the list ends here, whether or not the last transaction in it was closed
        elif tag == "STMTTRN":
            entry = None if closing else {}
            if entry is not None:
                now.entries.append(entry)
        elif tag in ("LEDGERBAL", "AVAILBAL", "BANKACCTTO", "CCACCTTO", "CURRENCY", "ORIGCURRENCY"):
            if closing:
                inside = [i for i in inside if i != tag]
            else:
                inside.append(tag)
        elif closing or not value:
            continue
        elif entry is not None:
            if tag == "CURSYM" and "CURRENCY" in inside:
                entry["CURSYM"] = value.upper()
            elif tag in _KEPT and not {"BANKACCTTO", "CCACCTTO"} & set(inside):
                entry.setdefault(tag, value)
        else:
            _say(now, tag, value, inside)
    return found


def _say(now: _Reading, tag: str, value: str, inside: list[str]) -> None:
    """A value of the statement itself, outside its transactions."""
    if tag == "CURDEF":
        now.currency = value.upper()
    elif tag == "ACCTID" and now.account_no is None:
        now.account_no = value
    elif "LEDGERBAL" in inside and tag == "BALAMT":
        now.balance = value
    elif "LEDGERBAL" in inside and tag == "DTASOF":
        now.balance_on = value


def _described(e: dict) -> str:
    """The bank's words: the payee and the memo, once each; the kind of transaction where the bank gave neither."""
    name, memo = e.get("NAME", ""), e.get("MEMO", "")
    if name and memo and memo.lower() not in name.lower():
        return memo if name.lower() in memo.lower() else f"{name} {memo}"
    return name or memo or e.get("TRNTYPE", "").title()


def _row(e: dict, currency: Optional[str]) -> tuple[Optional[OfxRow], Optional[OfxUnread]]:
    said = _described(e)
    day, amount = day_of(e.get("DTPOSTED")), amount_of(e.get("TRNAMT"))
    if day is None:
        return None, OfxUnread("date", e.get("DTPOSTED", ""), None, said)
    if amount is None:
        return None, OfxUnread("amount", e.get("TRNAMT", ""), day, said)
    if e.get("CURSYM") and currency and e["CURSYM"] != currency:
        return None, OfxUnread("currency", e["CURSYM"], day, said)
    kind = e.get("TRNTYPE", "").upper()
    if (kind in _OUT_TYPES and amount > 0) or (kind in _IN_TYPES and amount < 0):
        return None, OfxUnread("amount", f"{kind} {e.get('TRNAMT', '')}", day, said)
    if amount == 0:
        return None, None           # a notice, not a movement
    return OfxRow(day, said, e.get("CHECKNUM") or e.get("REFNUM") or None, max(-amount, 0), max(amount, 0)), None


def read(content: bytes) -> OfxStatement:
    """The file's one statement. ValueError in words where it is not one."""
    found = _sections(decode(content))
    if not found:
        raise ValueError(NO_STATEMENT)
    if len(found) > 1:
        ends = ", ".join(f"····{(f.account_no or '')[-4:]}" for f in found if f.account_no)
        raise ValueError(f"This file holds the statements of {len(found)} accounts{f' ({ends})' if ends else ''}. Download each account's "
                         "own file from the bank and import it onto that account.")
    one = found[0]
    rows, unread = [], []
    for e in one.entries:
        row, problem = _row(e, one.currency)
        if row:
            rows.append(row)
        if problem:
            unread.append(problem)
    return OfxStatement(rows=tuple(rows), unread=tuple(unread), account_no=one.account_no, currency=one.currency,
                        stated_balance_paise=amount_of(one.balance) if one.balance else None, stated_balance_on=day_of(one.balance_on))


# ── What the file says about itself, against the account it is being loaded onto ─────────────────────────────────────────────────

def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def account_mismatch(file_account: Optional[str], account_no: Optional[str]) -> Optional[str]:
    """A refusal where the file names another account. The last four digits decide, because banks mask the rest; a number with fewer than
    four digits on either side says nothing."""
    theirs, ours = _digits(file_account)[-4:], _digits(account_no)[-4:]
    if len(theirs) < 4 or len(ours) < 4 or theirs == ours:
        return None
    return (f"This file is the statement of an account ending {theirs}, and the account chosen ends {ours}. Choose that account, or "
            "correct the account's number if it was typed wrongly, and import it again.")


def currency_mismatch(file_currency: Optional[str], account_currency: Optional[str]) -> Optional[str]:
    """A refusal where the file's currency is not the account's."""
    theirs, ours = (file_currency or "").strip().upper(), (account_currency or "INR").strip().upper()
    if not theirs or theirs == ours:
        return None
    return f"This file's amounts are in {theirs}, and the account chosen is held in {ours}. Choose the account the file belongs to."
