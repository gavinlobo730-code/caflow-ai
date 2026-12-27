"""Which account a Tally ledger becomes here, from the group it is under (POST-C-155).

TALLY'S OWN NAME FOR A GROUP DECIDES, NEVER THE LEDGER'S. Every ledger is under one of Tally's 28 groups, straight or through groups the firm made, and
a renamed group keeps Tally's reserved name for it. So the group tree is walked to the nearest group Tally itself named, and that group says the
account's type and what kind of account it is. The ledger's own name is not read: "Bank of India" under Capital Account is capital, as Tally shows it.

A GROUP THE FIRM MADE AT THE TOP carries the nature chosen for it (assets, liabilities, income or expenses), which is Tally's own answer and is taken.
A ledger whose group is not in the file, and is not one of Tally's by name, is NAMED and never guessed.

WHAT TALLY DOES NOT SAY IS NOT SAID. No Schedule III line is written: that column is the CA's own decision, and the balance sheet reads the kind of
account until there is one. A loan is put with the long-term borrowings, because a borrowing has to be on one of two lines and Tally's group does not
say when it is due; each is named to the CA, who moves the ones due within twelve months.

Pure: no database.
"""
from __future__ import annotations

from typing import NamedTuple, Optional


class Group(NamedTuple):
    """A group of the file. `revenue` and `debit` are the nature Tally keeps on it, and are the firm's own choice only on a group at the top."""
    parent: str
    reserved: str
    revenue: bool = False
    debit: bool = False


class Place(NamedTuple):
    """What a ledger becomes here: the account's type and subtype, and the Tally group they were read from."""
    account_type: str
    subtype: Optional[str]
    group: str


ASSET, LIABILITY, EQUITY, REVENUE, EXPENSE = "Asset", "Liability", "Equity", "Revenue", "Expense"

BANK_ACCOUNTS, BANK_OD, STOCK_IN_HAND, DUTIES_AND_TAXES = "bank accounts", "bank od a/c", "stock-in-hand", "duties & taxes"
#: The groups that hold a loan the client owes and do not say when it falls due.
LOANS = frozenset({"loans (liability)", "secured loans", "unsecured loans"})

#: Tally's reserved name for a group, in lower case -> (account type, subtype). The subtypes are words `domain/reporting/schedule_iii` and the cash
#: flow statement read; tests/test_a_tally_ledger_becomes_an_account_by_its_group.py holds the caption each gives. Sundry Debtors and Sundry
#: Creditors are not here: a ledger under them is a customer or a supplier.
PLACES: dict[str, tuple[str, str]] = {
    "branch / divisions": (LIABILITY, "Branch / Division"),
    "capital account": (EQUITY, "Capital"),
    "reserves & surplus": (EQUITY, "Reserves & Surplus"),
    "current assets": (ASSET, "Current Asset"),
    BANK_ACCOUNTS: (ASSET, "Bank"),
    "cash-in-hand": (ASSET, "Cash"),
    "deposits (asset)": (ASSET, "Deposit"),
    "loans & advances (asset)": (ASSET, "Loans & Advances"),
    STOCK_IN_HAND: (ASSET, "Inventory"),
    "current liabilities": (LIABILITY, "Current Liability"),
    DUTIES_AND_TAXES: (LIABILITY, "Duties & Taxes"),
    "provisions": (LIABILITY, "Provision"),
    "direct expenses": (EXPENSE, "Direct Expense"),
    "indirect expenses": (EXPENSE, "Indirect Expense"),
    "purchase accounts": (EXPENSE, "Purchases"),
    "direct incomes": (REVENUE, "Direct Income"),
    "indirect incomes": (REVENUE, "Other Income"),
    "sales accounts": (REVENUE, "Sales"),
    "fixed assets": (ASSET, "Fixed Asset"),
    "investments": (ASSET, "Investment"),
    "loans (liability)": (LIABILITY, "Long Term Loan"),
    BANK_OD: (LIABILITY, "Bank Overdraft"),
    "secured loans": (LIABILITY, "Long Term Loan - Secured"),
    "unsecured loans": (LIABILITY, "Long Term Loan - Unsecured"),
    "misc. expenses (asset)": (ASSET, "Miscellaneous Expenditure"),
    "suspense a/c": (LIABILITY, "Suspense"),
}

#: Tally's one ledger under no group: the result carried forward, which is the owners'.
PROFIT_AND_LOSS = "profit & loss a/c"

#: A group the firm made at the top -> by the nature chosen for it: (is it income or expense, is it a debit). What kind of asset or expense it is,
#: Tally does not hold, so the account has no subtype.
_BY_NATURE: dict[tuple[bool, bool], str] = {(False, True): ASSET, (False, False): LIABILITY, (True, True): EXPENSE, (True, False): REVENUE}


def path(group: str, groups: dict[str, Group]) -> list[str]:
    """The ledger's group and every group above it, nearest first."""
    out: list[str] = []
    while group and group not in out:
        out.append(group)
        group = groups[group].parent if group in groups else ""
    return out


def place(ledger_name: str, reserved: str, group: str, groups: dict[str, Group]) -> Optional[Place]:
    """What the ledger becomes, or None where neither Tally's groups nor the firm's own choice says."""
    if not group:
        profit = PROFIT_AND_LOSS in (ledger_name.lower(), reserved.lower())
        return Place(EQUITY, "Reserves & Surplus", ledger_name) if profit else None
    walked = path(group, groups)
    for name in walked:
        said = (groups[name].reserved if name in groups else "") or name
        if said.lower() in PLACES:
            return Place(*PLACES[said.lower()], said)
    top = groups.get(walked[-1])
    if top is None or top.parent or top.reserved:
        return None
    return Place(_BY_NATURE[(top.revenue, top.debit)], None, walked[-1])
