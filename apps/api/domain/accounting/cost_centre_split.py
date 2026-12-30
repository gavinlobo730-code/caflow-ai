"""Sub-centres, a shared cost split by a rule, a budget for each centre and a centre's balance sheet (POST-B-182; decided 30-11-2026).

`domain/accounting/cost_centre` says what a cost centre is: a label on a line of the ledger that changes no figure. Everything here is worked out from those labels when it is asked for and
posts nothing, so no return, no statement and no ledger balance can move because of it.

A TREE
    A centre may be under another, five deep at most and never under itself. A total "with its sub-centres" is the centre's own and every one below it, so the top centres and the lines with no
    centre add up to the account.

A SHARED COST
    Rent for the whole business is one ledger account with no centre on it. A rule says how the part of an account THAT CARRIES NO CENTRE is shared: by percentages, equally, or in proportion
    to what each of the named centres earned in the same months. A line somebody did put a centre on stays with that centre. A rule starts from a month and runs until another of the same
    account begins. Shares are worked to the paisa and what rounding leaves goes to the largest share, so the shares always add up to what was shared. Where nobody named earned anything, an
    income rule has nothing to go by: the cost stays with no centre and the report says so.

A BUDGET
    For a centre and an account, for a year. It is set against what the centre itself carries, its share of shared costs included.

A BALANCE SHEET
    What the lines tagged with a centre say it owns, owes and has earned, up to a day. A bank leg or a tax leg often carries no centre, so a centre's own lines do not balance, and what is left
    over is shown for what it is: owed to or by the rest of the business. Over every centre and the lines with none it comes to nil, because the books do. A shared cost is not in it: the split
    is this report's and not the ledger's.

# Every amount is integer paise. Nothing here uses floating point.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, Sequence

DEEPEST = 5
PERCENT, EQUAL, INCOME = "percent", "equal", "income"
BASES = {PERCENT: "By percentages", EQUAL: "Equally", INCOME: "By what each earned"}
WHOLE_BPS = 10_000

SHARES_NOTE = "Shared by a rule in this report only: nothing is posted, and the ledger, the statements and the returns are unchanged."
BALANCE_NOTE = ("A centre's balance sheet is made of the lines tagged with it. A bank or tax line often carries no centre, so the rest is shown as owed to or by the rest of the business. "
                "Costs shared by a rule are not in it, because they are not in the ledger.")


# ── The tree ─────────────────────────────────────────────────────────────────

def path_up(centre: str, parents: Mapping[str, str]) -> list[str]:
    """The centres above this one, the nearest first. Stops at a centre already seen, so a circle in stored rows cannot hang a report."""
    out: list[str] = []
    at = parents.get(centre)
    while at and at not in out and at != centre:
        out.append(at)
        at = parents.get(at)
    return out


def below(centre: str, parents: Mapping[str, str]) -> list[str]:
    return [c for c in parents if centre in path_up(c, parents)]


def parent_problem(centre: str, parent: Optional[str], parents: Mapping[str, str], names: Mapping[str, str]) -> Optional[str]:
    """Why `centre` cannot go under `parent`, or None."""
    if not parent:
        return None
    if parent not in names:
        return "Choose the centre above it from this client's own list."
    if parent == centre or centre in path_up(parent, parents):
        return f"{names[parent]} is {names.get(centre, 'this centre')} itself or is under it, so it cannot also be above it."
    under = {c: p for c, p in parents.items() if c != centre}
    deepest = 1 + max((len(path_up(c, parents)) - len(path_up(centre, parents)) for c in below(centre, parents)), default=0)
    if len(path_up(parent, under)) + 1 + deepest > DEEPEST:
        return f"Centres go {DEEPEST} deep at most."
    return None


def in_order(names: Mapping[str, str], parents: Mapping[str, str]) -> list[tuple[str, int]]:
    """(centre, how deep it is) from the top down, each parent before its own, by name."""
    children: dict[Optional[str], list[str]] = {}
    for c in names:
        above = parents.get(c)
        children.setdefault(above if above in names and c not in path_up(str(above), parents) else None, []).append(c)
    out: list[tuple[str, int]] = []

    def walk(at: Optional[str], depth: int) -> None:
        for c in sorted(children.get(at, []), key=lambda k: names[k].lower()):
            out.append((c, depth))
            walk(c, depth + 1)

    walk(None, 0)
    return out


# ── A rule ───────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Rule:
    account_id: str
    from_month: str
    basis: str
    #: {centre: basis points}. For `equal` and `income` only the centres count.
    shares: Mapping[str, int] = field(default_factory=dict)


def rule_problem(*, basis: str, shares: Mapping[str, int], known: Iterable[str]) -> Optional[str]:
    if basis not in BASES:
        return "Say how the cost is shared."
    if len(shares) < 2:
        return "Name two centres or more to share it between."
    if set(shares) - set(known):
        return "Choose each centre from this client's own list."
    if basis == PERCENT:
        if any(b <= 0 for b in shares.values()):
            return "Give each centre a share of more than nil, or leave it out."
        if sum(shares.values()) != WHOLE_BPS:
            return "The shares must add up to 100%. Where part of a cost belongs to nobody in particular, make a centre for it, such as Head office."
    return None


def divide(paise: int, weights: Mapping[str, int]) -> dict[str, int]:
    """`paise` in proportion to `weights`, to the paisa. What rounding leaves goes to the heaviest, so the parts always add up. {} where nothing weighs anything."""
    whole = sum(w for w in weights.values() if w > 0)
    if whole <= 0:
        return {}
    sign, size = (-1 if paise < 0 else 1), abs(paise)
    parts = {k: size * w // whole for k, w in weights.items() if w > 0}
    heaviest = max(sorted(parts), key=lambda k: weights[k])
    parts[heaviest] += size - sum(parts.values())
    return {k: sign * v for k, v in parts.items()}


# ── The year by centre ───────────────────────────────────────────────────────

@dataclass
class _Held:
    own: int = 0
    shared: int = 0


@dataclass(frozen=True)
class Move:
    """One account's income or expense of one month at one centre, positive where the business is doing the ordinary thing."""
    centre: Optional[str]
    account_id: str
    kind: str               # "income" or "expense"
    month: str
    paise: int


@dataclass
class Year:
    """{(centre or None, account): what it carries}, and what the report has to say."""
    held: dict[tuple[Optional[str], str], _Held] = field(default_factory=dict)
    said: list[str] = field(default_factory=list)

    def add(self, centre: Optional[str], account: str, *, own: int = 0, shared: int = 0) -> None:
        h = self.held.setdefault((centre, account), _Held())
        h.own += own
        h.shared += shared

    def of(self, centre: Optional[str], account: str) -> int:
        h = self.held.get((centre, account))
        return h.own + h.shared if h else 0


def _rule_runs(rules: Sequence[Rule], months: Sequence[str]) -> list[tuple[Rule, list[str]]]:
    """Each rule of one account with the months of the report it runs in."""
    mine = sorted(rules, key=lambda r: r.from_month)
    out = []
    for i, r in enumerate(mine):
        until = mine[i + 1].from_month if i + 1 < len(mine) else None
        run = [m for m in months if m >= r.from_month and (until is None or m < until)]
        if run:
            out.append((r, run))
    return out


def the_year(moves: Sequence[Move], rules: Sequence[Rule], accounts: Mapping[str, str]) -> Year:
    """What each centre carries of each account: its own lines and its share of what a rule divides. `accounts` is {account: name}, for the sentences."""
    out = Year()
    earned: dict[tuple[str, str], int] = {}
    loose: dict[tuple[str, str], int] = {}
    for m in moves:
        out.add(m.centre, m.account_id, own=m.paise)
        if m.centre is None:
            loose[(m.account_id, m.month)] = loose.get((m.account_id, m.month), 0) + m.paise
        elif m.kind == "income":
            earned[(m.centre, m.month)] = earned.get((m.centre, m.month), 0) + m.paise
    months = sorted({m.month for m in moves})
    for account in sorted({r.account_id for r in rules}):
        for rule, run in _rule_runs([r for r in rules if r.account_id == account], months):
            amount = sum(loose.get((account, m), 0) for m in run)
            if not amount:
                continue
            weights = ({c: sum(earned.get((c, m), 0) for m in run) for c in rule.shares} if rule.basis == INCOME
                       else {c: 1 for c in rule.shares} if rule.basis == EQUAL else dict(rule.shares))
            parts = divide(amount, weights)
            if not parts:
                out.said.append(f"{accounts.get(account, 'An account')} is shared by what each centre earned, and none of the centres named earned anything in those months. It stays with no centre.")
                continue
            for centre, share in parts.items():
                out.add(centre, account, shared=share)
            out.add(None, account, shared=-amount)
    return out


# ── A budget ─────────────────────────────────────────────────────────────────

def against_budget(year: Year, budgets: Mapping[tuple[str, str], int], kinds: Mapping[str, str]) -> dict[str, list[dict[str, Any]]]:
    """{centre: [{account, kind, budget, actual, difference}]} for every account a centre carries or has a budget for. A line with no budget has no difference: nil is a budget too."""
    out: dict[str, list[dict[str, Any]]] = {}
    keys = {(c, a) for (c, a) in year.held if c is not None and year.of(c, a)} | set(budgets)
    for centre, account in sorted(keys):
        budget, actual = budgets.get((centre, account)), year.of(centre, account)
        out.setdefault(centre, []).append({"account_id": account, "kind": kinds.get(account, "expense"), "budget_paise": budget, "actual_paise": actual,
                                           "difference_paise": None if budget is None else actual - budget})
    return out


# ── A balance sheet ──────────────────────────────────────────────────────────

ASSET, LIABILITY, EQUITY = "asset", "liability", "equity"


@dataclass(frozen=True)
class Standing:
    """One account's balance to a day at one centre: debit less credit, and for income and expense the part before the year began."""
    centre: Optional[str]
    account_id: str
    kind: str               # asset, liability, equity, income, expense
    debit_less_credit_paise: int
    of_which_earlier_years_paise: int = 0


@dataclass
class Column:
    centre: Optional[str]
    lines: dict[str, int] = field(default_factory=dict)     # {account: the figure as its side of the sheet shows it}
    assets: int = 0
    owed: int = 0           # liabilities and equity
    result_earlier: int = 0
    result_year: int = 0

    @property
    def owed_to_the_rest_paise(self) -> int:
        """What the rest of the business has put in: more where it is owed to them, less than nil where they owe it."""
        return self.assets - self.owed - self.result_earlier - self.result_year


def balance_columns(standings: Sequence[Standing], columns: Mapping[Optional[str], Iterable[Optional[str]]]) -> list[Column]:
    """One column for each key of `columns`, holding the lines of the centres it stands for."""
    out = []
    for key, members in columns.items():
        inside, col = set(members), Column(key)
        for s in standings:
            if s.centre not in inside:
                continue
            if s.kind in (ASSET, LIABILITY, EQUITY):
                shown = s.debit_less_credit_paise if s.kind == ASSET else -s.debit_less_credit_paise
                col.lines[s.account_id] = col.lines.get(s.account_id, 0) + shown
                if s.kind == ASSET:
                    col.assets += shown
                else:
                    col.owed += shown
            else:
                col.result_earlier -= s.of_which_earlier_years_paise
                col.result_year -= s.debit_less_credit_paise - s.of_which_earlier_years_paise
        out.append(col)
    return out
