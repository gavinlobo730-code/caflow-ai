"""Which account of a client's chart is the one a posting means: one choice, made one way, and never a guess (POST-A-083, POST-B-174).

A posting asks for a ledger by what it is FOR ("what customers owe"), and a chart answers in one of two ways: the account that carries the
key, which survives a rename, or, on a chart nobody has keyed, the account whose name the product has always looked for. Payroll was given
this choice first (`domain/payroll/ledger_accounts.py`); the posting kernel's other ledgers use it now (`domain/accounting/control_accounts.py`).

IT REFUSES TO CHOOSE BETWEEN TWO. The kernel used to take whichever row the database handed back first, so on a chart holding "Purchases -
Local" and "Purchases - Import" the same bill could land on either, and "%Bank%" also finds "Bank Charges". One of the account's own type
is preferred, then one that carries the standard name exactly; after that the person is told which accounts could be it.

Pure: takes the rows, reads nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Protocol, Sequence


class Ledger(Protocol):
    @property
    def key(self) -> str: ...            # chart_of_accounts.system_account_key
    @property
    def name(self) -> str: ...           # the canonical name on the standard chart (coa_seed_service.STANDARD_COA)
    @property
    def pattern(self) -> str: ...        # the ILIKE pattern an unkeyed chart is searched with; "" where only the key is asked
    @property
    def what(self) -> str: ...           # what the account is for, in a person's words


#: How a resolution was made, carried on the answer so a screen can say it.
BY_KEY_VIA, BY_NAME_VIA = "key", "name"

_PROFIT_AND_LOSS = frozenset({"revenue", "income", "expense"})


@dataclass(frozen=True)
class Resolved:
    id: str
    account_name: str
    via: str            # BY_KEY_VIA or BY_NAME_VIA


class LedgerError(ValueError):
    """An account could not be chosen. A ValueError so every posting path that already re-raises one keeps doing so."""

    def __init__(self, ledger: Ledger, sentence: str):
        super().__init__(sentence)
        self.ledger = ledger
        self.sentence = sentence


class LedgerMissing(LedgerError):
    pass


class LedgerAmbiguous(LedgerError):
    pass


def matches(name: str, pattern: str) -> bool:
    """ILIKE with only leading/trailing '%' wildcards, or a '%' between two words, which is every pattern in use."""
    hay, parts = (name or "").lower(), pattern.lower().split("%")
    if len(parts) == 1:
        return hay == parts[0]
    if parts[0] and not hay.startswith(parts[0]):
        return False
    at = len(parts[0])
    for part in parts[1:-1]:
        found = hay.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    return hay.endswith(parts[-1]) and len(hay) - len(parts[-1]) >= at


def may_be(row: Mapping, ledger: Ledger, *, named: bool = True) -> bool:
    """Whether an account of this type (and, where it was found by its name, of this name) could be that ledger. A receivable is an asset and never the expense "Trade Receivables Written
    Off". On the profit and loss side income and expense may stand for each other ("Round Off" is kept as either); nothing on the balance
    sheet may, so "Prepaid Expenses" is no expense ledger. A row that says no type is not judged. `never` is a word that says the name is
    another ledger's: "Accumulated Depreciation - Plant & Machinery" is not where a machine's cost goes."""
    wanted, given = str(getattr(ledger, "account_type", "") or "").lower(), str(row.get("account_type") or "").lower()
    if named and _anothers(row, ledger):
        return False
    if not wanted or not given or wanted == given:
        return True
    if wanted in _PROFIT_AND_LOSS:
        return given in _PROFIT_AND_LOSS
    return given in {str(t).lower() for t in getattr(ledger, "also", ())}


def _anothers(row: Mapping, ledger: Ledger) -> bool:
    name = str(row.get("account_name") or "").lower()
    return any(word in name for word in getattr(ledger, "never", ()))


def _own_type(row: Mapping, ledger: Ledger) -> bool:
    given = str(row.get("account_type") or "").lower()
    return ("revenue" if given == "income" else given) == str(getattr(ledger, "account_type", "") or "").lower()


def _tiers(rows: Iterable[Mapping], client_id: Optional[str]) -> tuple[list[Mapping], list[Mapping]]:
    rows = [r for r in rows if r.get("is_active", True)]
    own = [r for r in rows if client_id and str(r.get("client_id") or "") == str(client_id)]
    firm = [r for r in rows if not r.get("client_id")]
    return own, firm


def _standard_name(tier: Sequence[Mapping], ledger: Ledger) -> list[Mapping]:
    return [r for r in tier if str(r.get("account_name") or "").strip().lower() == ledger.name.lower()]


def choose(ledger: Ledger, *, key_rows: Sequence[Mapping], name_rows: Sequence[Mapping], client_id: Optional[str],
           firm_name_first: bool = False, name_settles_two_keys: bool = False) -> Optional[Resolved]:
    """The account for `ledger` in this client's view, or None when there is none. Raises LedgerAmbiguous rather than pick between two.
    `key_rows` are the firm's active rows carrying the key and `name_rows` those matching the pattern, each already narrowed to this
    client's own rows and the firm-level ones (a row of another client is dropped here as well).

    The client's own keyed account wins over the firm's. By NAME the order is the caller's: `firm_name_first` is the posting kernel's,
    because a client brought over from Tally has ledgers of its own that merely fit the words (POST-C-155)."""
    for tier in _tiers([r for r in key_rows if r.get("system_account_key", ledger.key) == ledger.key], client_id):
        if len(tier) > 1 and name_settles_two_keys:
            # Migration 092 marked both TDS accounts as the payable, and an older chart's three input ledgers as one: the name says which is whose.
            tier = [r for r in tier if not _anothers(r, ledger)]
            tier = _standard_name(tier, ledger) or tier if len(tier) > 1 else tier
        if len(tier) == 1:
            return Resolved(str(tier[0]["id"]), str(tier[0].get("account_name") or ledger.name), BY_KEY_VIA)
        if len(tier) > 1:
            raise LedgerAmbiguous(ledger, ambiguous_sentence(ledger, tier, "are each marked as that ledger"))
    own, firm = _tiers([r for r in name_rows if matches(str(r.get("account_name") or ledger.name), ledger.pattern) and may_be(r, ledger)], client_id)
    for tier in ((firm, own) if firm_name_first else (own, firm)):
        if len(tier) > 1:
            tier = [r for r in tier if _own_type(r, ledger)] or tier
        if len(tier) > 1 and len(_standard_name(tier, ledger)) == 1:
            tier = _standard_name(tier, ledger)
        if len(tier) == 1:
            return Resolved(str(tier[0]["id"]), str(tier[0].get("account_name") or ledger.name), BY_NAME_VIA)
        if len(tier) > 1:
            raise LedgerAmbiguous(ledger, ambiguous_sentence(ledger, tier, "each match the name it is looked for by"))
    return None


def ambiguous_sentence(ledger: Ledger, tier: Sequence[Mapping], how: str) -> str:
    names = sorted(f'"{r.get("account_name")}"' for r in tier)
    return (f"More than one ledger could be the one for {ledger.what}: {', '.join(names)} {how}. The product will not "
            f'choose between them. Rename or deactivate all but one, name one exactly "{ledger.name}", or say which one it is under '
            "Accounting, Account Groups.")
