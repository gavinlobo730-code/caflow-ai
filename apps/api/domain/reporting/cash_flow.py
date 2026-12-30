"""
The Cash Flow Statement (Accounting Standard 3; Companies Act 2013, Schedule III).

THE SAME RULE IS IN SQL. `public.cash_flow_report` is what production runs, because classifying an entry needs its legs together and a
client's ledger is too long to send across. This module is the no-database twin and the fallback, and
tests/test_cash_flow_sql_parity_pg.py runs every scenario through both and compares the documents key for key.

WHAT THE STANDARD ASKS, paragraph by paragraph (stored, accounting-standards/as-3-15-18-23-from-the-2021-rules.txt)
  • 15(a): cash paid to acquire fixed assets, intangibles and self-constructed ones included, is INVESTING. A supplier's bill is booked on
    one day and paid on another, out of Trade Payables, so the payment entry itself names no asset: the part of the bill that became an
    asset is what says so (`CashFlowFacts`).
  • 10: "A single transaction may include cash flows that are classified differently", so one entry's cash is split between its legs.
  • 20(b), (c) and 40: a fixed asset or a loan that moved WITHOUT cash is in no section, and is an adjustment in the indirect working.
  • 25 and 27: a foreign-currency bank balance restated at a new rate is on a line of its own.
  • 30: interest paid is FINANCING, and interest and dividends received are INVESTING, for an enterprise that is not a financial one.
  • 34: taxes on income are disclosed separately, inside operating.

WHAT IT DOES NOT SAY. The Standard is silent on the GST paid with a fixed asset. It is kept in operating here, because it comes back
through the GST return, and the screen says so.

Account classification uses the chart's structured fields, account_type, account_subtype and system_account_key, and never the free-text
name, with one exception that has no field: interest, dividends and income tax are told by the word (`_funds_kind`, `_is_income_tax`).
Integer paise throughout.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

from domain.accounting.journal_source import ASSET_VALUATION

from .model import Account, JournalEntry

# Control-account keys that are always operating working-capital items.
_OPERATING_KEYS = frozenset({
    "ar", "ap", "gst_input", "gst_output", "gst_cgst", "gst_sgst", "gst_igst",
    "tds_payable", "tds_receivable", "advance_customer", "advance_vendor",
})


#: An Asset ledger is INVESTING where its subtype says so in one of these words. AS 3 paragraph 15(a) and (b): cash paid to acquire
#: and received from disposing of "fixed assets (including intangibles)", which "include those relating to capitalized research and
#: development costs and self-constructed fixed assets" (stored, accounting-standards/as-3-15-18-23-from-the-2021-rules.txt). So an
#: intangible and capital work in progress are here (POST-A-348), and so are the words by which `schedule_iii` puts a hand-typed
#: subtype under Property, Plant and Equipment, or the balance sheet would show a fixed asset whose purchase was operating.
#: "work in progress" alone is NOT here: goods in process are inventory. `public.cash_flow_report` holds the same list (migration
#: 858), and tests/test_cash_flow_statement.py holds the two together.
INVESTING_ASSET_WORDS = (
    "fixed", "investment", "non-current", "non current",
    "intangible", "goodwill", "software", "capital work", "cwip", "under construction",
    "tangible", "plant", "machinery", "furniture", "building", "vehicle",
)

#: A Liability ledger is FINANCING where its subtype says so in one of these words: a borrowing, and money a company took for shares it has
#: not issued yet, AS 3 paragraph 17(a)'s "cash proceeds from issuing shares or other similar instruments" (POST-A-595). The SQL holds the
#: same list (migration 867), and the same test holds the two together.
FINANCING_LIABILITY_WORDS = (
    "loan", "borrow", "long-term", "long term", "non-current", "non current",
    "share application", "application money", "share warrant",
)

#: Interest on a late tax is not a cost of obtaining funds (AS 3 paragraph 32), and a bank's own charges are not interest.
_NOT_FUNDS = re.compile(r"\b(gst|cgst|sgst|igst|tds|tcs|cess|customs|duty|tax|taxes)\b|bank charge")
_INTEREST = re.compile(r"\binterest\b")
_INTEREST_OR_DIVIDEND = re.compile(r"\b(interest|dividends?)\b")
_FINANCE_COST = re.compile(r"finance cost|borrowing cost")
_INCOME_TAX = re.compile(r"income[- ]tax|advance tax|self[- ]assessment tax|provision for tax|current tax")
_NOT_INCOME_TAX = re.compile(r"deferred|tds|tcs|deducted|collected")


#: How the statement sorts cash, said to the reader on the screen and in the file. Each sentence is held by a scenario in
#: tests/test_cash_flow_sql_parity_pg.py.
HOW_THE_CASH_IS_SORTED = (
    "Paying a supplier's bill is investing for the part of the bill recorded as a fixed asset, and operating for the rest. An asset "
    "recorded as bought on credit without its bill has no payment tied to it, so that payment stays in operating.",
    "GST paid with a fixed asset stays in operating: it comes back through the GST return, and AS 3 does not say where it belongs.",
    "Interest paid is financing, and interest and dividends received are investing, as AS 3 paragraph 30 asks of a business that is not a "
    "financial one. They are told by the ledger's name or type. Interest on a late tax, and bank charges, stay in operating.",
)


@dataclass(frozen=True)
class CapitalPayment:
    """One supplier payment that settled a bill holding a fixed asset: its own journal entry, what it took off Trade Payables in all (the
    cash, the tax withheld and any discount), and how much of that went to each bill."""
    entry_id: str
    whole_paise: int
    bills: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class CashFlowFacts:
    """What the ledger's own entries cannot say about the cash in them.

    `capital_cost[bill][account]` is the part of a purchase bill that became a fixed asset, by the asset's ledger, read from the ledger;
    `bill_price[bill]` is the bill's total; `payments` are the live payments against those bills; `revaluations` are the entries that
    restated a foreign-currency bank balance, and their reversals."""
    capital_cost: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    bill_price: Mapping[str, int] = field(default_factory=dict)
    payments: tuple[CapitalPayment, ...] = ()
    revaluations: frozenset[str] = frozenset()


NO_FACTS = CashFlowFacts()


def _acc(accounts: Mapping[str, Account], aid: str) -> Account:
    return accounts.get(aid) or Account(id=aid, code="", name=aid, type="")


def _classify_activity(a: Account) -> str:
    """Map a non-cash account to an AS-3 activity: operating | investing | financing.

    Uses account_type + account_subtype + system_account_key (controlled fields),
    never the account name. Cash/bank accounts are handled by the caller.
    """
    if a.system_key in _OPERATING_KEYS:
        return "operating"
    sub = (a.subtype or "").strip().lower()
    if a.type == "Asset":
        # Non-current / capital assets → investing; current assets → operating.
        if any(t in sub for t in INVESTING_ASSET_WORDS):
            return "investing"
        return "operating"
    if a.type == "Equity":
        return "financing"
    if a.type == "Liability":
        # Borrowings, long-term liabilities and money taken for shares → financing; current → operating.
        if any(t in sub for t in FINANCING_LIABILITY_WORDS):
            return "financing"
        return "operating"
    # Revenue / Income / Expense → operating (the profit-derived cash).
    return "operating"


def _label(a: Account) -> str:
    return f"{a.name or ''} {a.subtype or ''}".lower()


def _funds_kind(a: Account) -> Optional[str]:
    """'financing' for a ledger of interest paid or owed, 'investing' for one of interest or dividends received or due, else None.
    AS 3 paragraph 30."""
    if a.type == "Equity" or a.system_key or _NOT_FUNDS.search(_label(a)):
        return None
    if a.is_expense:
        return "financing" if _INTEREST.search(_label(a)) or _FINANCE_COST.search((a.subtype or "").lower()) else None
    if not _INTEREST_OR_DIVIDEND.search(_label(a)):
        return None
    if a.type == "Liability":
        return "financing"
    return "investing" if a.is_income or a.type == "Asset" else None


def _is_income_tax(a: Account) -> bool:
    return a.type != "Equity" and bool(_INCOME_TAX.search(_label(a))) and not _NOT_INCOME_TAX.search(_label(a))


@dataclass
class _Legs:
    """One entry's sums, each credit less debit: the cash that leg brought in. The SQL's `ent` row."""
    cash: int = 0
    has_investing: bool = False
    has_financing: bool = False
    has_funds: bool = False
    has_equity: bool = False
    profit: int = 0
    plain_profit: int = 0        # income and expense that is not interest or a dividend
    depreciation: int = 0
    working_capital: int = 0
    other_legs: int = 0          # fixed assets, borrowings, equity, interest owed or due
    interest_paid: int = 0
    interest_received: int = 0
    income_tax: int = 0

    @property
    def main(self) -> Optional[str]:
        """Which activity the entry's main part belongs to. Investing beats financing, so a disposal's proceeds land in investing with
        the gain in them, and a vehicle bought partly on a lender's money shows the cash the client paid (paragraph 40)."""
        return "investing" if self.has_investing else "financing" if self.has_financing else None


def _sum_legs(e: JournalEntry, accounts: Mapping[str, Account], bank_ids: frozenset[str]) -> _Legs:
    t = _Legs()
    for ln in e.lines:
        if ln.account_id in bank_ids:
            t.cash += ln.debit_paise - ln.credit_paise
            continue
        a, amount = _acc(accounts, ln.account_id), ln.credit_paise - ln.debit_paise
        kind, activity = _funds_kind(a), _classify_activity(a)
        t.has_equity = t.has_equity or a.type == "Equity"
        t.has_funds = t.has_funds or kind is not None
        t.has_investing = t.has_investing or (kind is None and activity == "investing")
        t.has_financing = t.has_financing or (kind is None and activity == "financing")
        if a.is_income or a.is_expense:
            t.profit += amount
            t.plain_profit += amount if kind is None else 0
            if a.is_expense and (a.subtype or "").strip().lower() == "depreciation":
                t.depreciation -= amount
        elif kind is None and activity == "operating":
            t.working_capital += amount
        else:
            t.other_legs += amount
        t.interest_paid += amount if kind == "financing" else 0
        t.interest_received += amount if kind == "investing" else 0
        t.income_tax += amount if _is_income_tax(a) else 0
    return t


@dataclass
class _Split:
    """Where one entry's cash belongs, signed: the SQL's `split` row."""
    operating: int = 0
    main: int = 0
    paid: int = 0
    received: int = 0
    exchange: int = 0
    income_tax: int = 0


def _within(value: int, limit: int) -> int:
    return max(0, min(limit, value))


def _split_cash(t: _Legs, is_revaluation: bool) -> _Split:
    """The operating legs take cash first, then interest, and what is left is the entry's main part.

    A leg takes cash only as far as it moved the way the entry's cash did: GST paid with a machine, or a charge paid with an instalment.
    A leg the other way (tax withheld from interest, a price still owed) moved no cash. An entry with no main part and no interest is
    operating whole. What an entry that does not balance leaves over stays in operating, and the statement then says it does not tie."""
    if is_revaluation:
        return _Split(exchange=t.cash)
    size, sign = abs(t.cash), 1 if t.cash > 0 else -1
    if t.main is None and not t.has_funds:
        op = size
    else:
        op = _within(sign * (t.working_capital + (t.plain_profit if t.main is None else 0)), size)
    paid = _within(sign * t.interest_paid, size - op)
    received = _within(sign * t.interest_received, size - op - paid)
    rest = size - op - paid - received
    return _Split(operating=sign * (op + (rest if t.main is None else 0)), main=sign * (rest if t.main else 0),
                  paid=sign * paid, received=sign * received, income_tax=sign * _within(sign * t.income_tax, op))


def _paid_for_assets(cash_paid: int, payment: CapitalPayment, facts: CashFlowFacts) -> dict[str, int]:
    """A supplier payment's cash that bought a fixed asset, by the asset's ledger: the bill's share of the payment, then the asset's share
    of the bill, each in whole paise rounded down."""
    whole = max(payment.whole_paise, sum(p for _, p in payment.bills))
    out: dict[str, int] = {}
    for bill_id, part in payment.bills:
        cost = facts.capital_cost.get(bill_id) or {}
        price = max(int(facts.bill_price.get(bill_id) or 0), sum(cost.values()))
        for account_id, paise in cost.items():
            if whole > 0 and price > 0:
                out[account_id] = out.get(account_id, 0) + (cash_paid * part * paise) // (whole * price)
    return out


def _row_account(e: JournalEntry, accounts: Mapping[str, Account], bank_ids: frozenset[str], belongs) -> Optional[str]:
    """The ledger a part of an entry's cash is shown against: the most material one of its own kind.

    account_id is the tiebreak, not list position. max() returns the FIRST maximum, so on two legs of equal magnitude this used to depend
    on the order PostgREST happened to return embedded lines in, which is not a defined order and differs from the one the SQL can
    produce. Both sides sort on (magnitude, account_id), so they agree and neither depends on how the rows arrived."""
    legs = [ln for ln in e.lines if ln.account_id not in bank_ids and belongs(_acc(accounts, ln.account_id))]
    return max(legs, key=lambda ln: (ln.debit_paise + ln.credit_paise, ln.account_id)).account_id if legs else None


class _Statement:
    """The running totals of a statement being read entry by entry."""

    def __init__(self, accounts: Mapping[str, Account], bank_ids: frozenset[str], facts: CashFlowFacts):
        self.accounts, self.bank_ids, self.facts = accounts, bank_ids, facts
        self.payments = {p.entry_id: p for p in facts.payments}
        self.rows: dict[str, dict[str, int]] = {"investing": {}, "financing": {}}
        self.total = dict.fromkeys(("operating", "investing", "financing"), 0)
        self.total_cash = self.exchange = self.income_tax = self.non_cash = self.opening = 0
        self.net_profit = self.non_operating_pl = self.depreciation = self.working_capital = self.other_items = 0

    def _show(self, activity: str, account_id: Optional[str], cash: int) -> None:
        self.total[activity] += cash
        if account_id is not None:
            self.rows[activity][account_id] = self.rows[activity].get(account_id, 0) + cash

    def _show_cash(self, e: JournalEntry, t: _Legs, s: _Split) -> None:
        """Put one entry's cash in its sections."""
        self.exchange += s.exchange
        self.income_tax += s.income_tax
        payment = self.payments.get(e.id)
        if payment is not None and t.cash < 0 and t.main is None and not t.has_funds and not s.exchange:
            for account_id, paise in _paid_for_assets(-t.cash, payment, self.facts).items():
                self._show("investing", account_id, -paise)
                s.operating += paise
        self.total["operating"] += s.operating
        kinds = (
            (t.main, s.main, lambda a: _funds_kind(a) is None and _classify_activity(a) == t.main),
            ("financing", s.paid, lambda a: _funds_kind(a) == "financing"),
            ("investing", s.received, lambda a: _funds_kind(a) == "investing"),
        )
        for activity, cash, belongs in kinds:
            if activity is not None and cash:
                self._show(activity, _row_account(e, self.accounts, self.bank_ids, belongs), cash)

    def add(self, e: JournalEntry) -> None:
        t = _sum_legs(e, self.accounts, self.bank_ids)
        # An OPENING entry is a POSITION, not a FLOW (apex-accounting-reports-03): a client brought on mid-year, or an opening entry dated
        # inside the window, can carry a real bank leg beside its others. It is left out whole, before any classification runs, and its
        # cash is folded into the opening figure, which is where a position belongs. The closing figure needs nothing: it sums every bank
        # leg up to the end date and already carries that cash. A live client was short by ₹40,54,000 before this.
        if e.entry_type == "Opening" or e.source_type == "Opening":
            self.opening += t.cash
            return
        self.total_cash += t.cash
        s = _split_cash(t, e.id in self.facts.revaluations) if t.cash else _Split()
        stripped = 0                                          # income and expense whose cash is under investing or financing
        if t.cash:
            self._show_cash(e, t, s)
            if not s.exchange:
                stripped = (t.profit - t.plain_profit) + (t.plain_profit if t.main else 0)
        else:
            self.non_cash += 1
        self.non_operating_pl += stripped
        # A NON-CASH entry touching EQUITY is a position entry, not a flow of the period, and is left out of the working whole: opening
        # balances brought forward, the year-end close moving the profit into reserves, a reserve transfer, drawings in kind. Before that,
        # a live client's first quarter was out by ₹40,54,000 one way and its second by the same the other, and the year netted to nothing
        # and showed a green tick; only splitting the year into quarters made it visible.
        # A value change (POST-B-222) touches equity and is of the period: what it charged to profit or credited to it is in the profit this starts from.
        if t.cash == 0 and t.has_equity and e.source_type != ASSET_VALUATION:
            return
        self.net_profit += t.profit
        self.depreciation += t.depreciation
        self.working_capital += t.working_capital
        # Added up from the legs that are NOT operating, so the tie-out still compares two different sums.
        self.other_items += t.other_legs + stripped - (t.cash - s.operating) - t.depreciation


def _line(account_id: str, name: str, paise: int, *, code: str = "", kind: str = "", subtype: Optional[str] = None) -> dict:
    return {"account_id": account_id, "account_code": code, "account_name": name, "account_type": kind, "account_subtype": subtype,
            "amount_paise": paise}


def _section(label: str, st: _Statement, activity: str) -> dict:
    lines = [_line(aid, a.name, amt, code=a.code, kind=a.type, subtype=a.subtype)
             for aid, amt in st.rows[activity].items() if amt for a in (_acc(st.accounts, aid),)]
    lines.sort(key=lambda x: (x["account_code"], x["account_name"]))
    return {"label": label, "lines": lines, "total_paise": st.total[activity]}


def _operating_lines(st: _Statement) -> list[dict]:
    """The operating section, presented as the indirect working."""
    return [_line("__net_profit__", "Net profit for the period", st.net_profit)] + [
        _line(key, name, paise) for key, name, paise in (
            ("__noncash__", "Add back: depreciation & non-operating items", st.depreciation - st.non_operating_pl),
            ("__wc__", "Changes in working capital", st.working_capital),
            ("__other__", "Fixed assets, loans and interest not settled in cash", st.other_items)) if paise]


def cash_flow(entries: Iterable[JournalEntry], accounts: dict[str, Account],
              bank_ids: frozenset[str], start_date: str, end_date: str,
              opening_cash_paise: int, closing_cash_paise: int, basis: str,
              facts: CashFlowFacts = NO_FACTS) -> dict:
    """
    AS-3 Cash Flow Statement (Companies Act 2013 Schedule III).

    Method (correct AS-3, not naive movement classification):
      • Investing & Financing — the ACTUAL cash in entries that touch a fixed asset, a loan, equity, interest or a dividend, and the cash
        in a supplier payment that paid for a fixed asset.
      • Operating — the residual cash, presented as the INDIRECT reconciliation: net profit + depreciation add-back − non-operating
        gains ± working capital ± what moved without cash.
      • Non-cash entries (depreciation, year-end closing, accruals — no bank leg) are EXCLUDED from every section.
      • An OPENING entry is a POSITION, never a period FLOW, whatever legs it carries.

    Reconciliation is meaningful, not tautological: O + I + F + the exchange effect == the net change == (independent) closing − opening
    cash, AND the indirect working, added up from other legs, comes to the operating cash. An entry that does not balance fails it.
    """
    st = _Statement(accounts, bank_ids, facts)
    for e in entries:
        st.add(e)
    opening_cash_paise = opening_cash_paise + st.opening
    operating_cash = st.total["operating"]
    ties_out = (st.net_profit - st.non_operating_pl + st.depreciation + st.working_capital + st.other_items) == operating_cash
    net_change = sum(st.total.values()) + st.exchange
    out = {
        "start_date": start_date,
        "end_date": end_date,
        "operating": {"label": "Cash from Operating Activities", "lines": _operating_lines(st), "total_paise": operating_cash},
        "investing": _section("Cash from Investing Activities", st, "investing"),
        "financing": _section("Cash from Financing Activities", st, "financing"),
        "exchange_effect_paise": st.exchange,
        "income_tax_paid_paise": st.income_tax,
        "net_change_paise": net_change,
        "opening_cash_paise": opening_cash_paise,
        "closing_cash_paise": closing_cash_paise,
        "reconciles": (net_change == st.total_cash                                   # every cash entry classified
                       and (closing_cash_paise - opening_cash_paise) == net_change   # ties to the ledger's cash balances
                       and ties_out),
        "non_cash_excluded_count": st.non_cash,
        "operating_reconciliation": {
            "net_profit_paise": st.net_profit,
            "non_operating_adjust_paise": -st.non_operating_pl,   # remove gains / add back losses, and interest
            "depreciation_addback_paise": st.depreciation,
            "working_capital_change_paise": st.working_capital,
            "other_items_paise": st.other_items,
            "net_cash_operating_paise": operating_cash,
            "ties_out": ties_out,
        },
    }
    if basis == "cash":
        out["basis"] = "cash"
    return out
