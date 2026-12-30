"""Find a ledger the product posts to, for a client: the one door the posting kernel and its readers go through (POST-B-174).

The vocabulary is `domain/accounting/control_accounts.py` and the choice `domain/accounting/ledger_choice.py`; this module reads the two
candidate sets from the chart, the key first and the name only where nothing carries the key, as `services/payroll_ledger_accounts.py`
does for payroll. Both are the firm's active rows, narrowed to the client's own and the firm-level ones.

A READER ASKS HERE TOO. The checks that compare a ledger with the documents behind it (`services/reconciliation_service.py`, the TDS
tie-outs) looked for "Trade Receivables" by that exact name: rename it and the posting still found it by its key while the check found no
account and said nothing at all.
"""
from __future__ import annotations

from typing import Any, Literal, Mapping, Optional, Union, overload

from core.db_paging import fetch_all
from domain.accounting import control_accounts as C
from domain.accounting import ledger_choice
from domain.accounting.control_accounts import ControlLedger
from domain.accounting.ledger_choice import LedgerAmbiguous, LedgerMissing, Resolved
from domain.payroll import ledger_accounts as payroll


def _rows(db, firm_id: str):
    return (db.table("chart_of_accounts").select("id, client_id, account_name, account_type, system_account_key, is_active").eq("firm_id", firm_id))


def _in_view(query, client_id: Optional[str]):
    return query.or_(f"client_id.eq.{client_id},client_id.is.null") if client_id else query.is_("client_id", "null")


def by_key(db, firm_id: str, client_id: Optional[str], ledger: ControlLedger) -> Optional[Resolved]:
    if not ledger.key:
        return None
    rows = _in_view(_rows(db, firm_id).eq("system_account_key", ledger.key).eq("is_active", True), client_id).execute().data or []
    if ledger.tallys_name and client_id and not any(r.get("client_id") for r in rows):
        # A client brought over from Tally has a ledger of its own called Cash, with its opening cash and every cash entry in it (POST-B-175).
        own = [r for r in (_rows(db, firm_id).eq("client_id", client_id).eq("account_name", ledger.tallys_name).eq("is_active", True).execute().data or [])
               if not r.get("system_account_key")]
        if len(own) == 1:
            return Resolved(str(own[0]["id"]), str(own[0]["account_name"]), ledger_choice.BY_NAME_VIA)
    return ledger_choice.choose(ledger, key_rows=rows, name_rows=[], client_id=client_id, name_settles_two_keys=True)


def by_name(db, firm_id: str, client_id: Optional[str], ledger: ControlLedger) -> Optional[Resolved]:
    if not ledger.pattern:
        return None
    rows = _in_view(_rows(db, firm_id), client_id).ilike("account_name", ledger.pattern).eq("is_active", True).execute().data or []
    return ledger_choice.choose(ledger, key_rows=[], name_rows=rows, client_id=client_id, firm_name_first=True)


def missing_sentence(ledger: ControlLedger) -> str:
    named = f', or one whose name contains "{" ".join(p for p in ledger.pattern.split("%") if p)}"' if ledger.pattern else ""
    return (f"Required account not found: this client's chart of accounts has no active ledger for {ledger.what}. The product looks for the "
            f'one marked as "{ledger.name}"{named}. Add or reactivate it, or say which ledger it is under Accounting, Account Groups, then try again.')


@overload
def resolve(db, *, firm_id: str, client_id: Optional[str], ledger: ControlLedger, required: Literal[True]) -> Resolved: ...
@overload
def resolve(db, *, firm_id: str, client_id: Optional[str], ledger: ControlLedger, required: bool = False) -> Optional[Resolved]: ...
def resolve(db, *, firm_id: str, client_id: Optional[str], ledger: ControlLedger, required: bool = False) -> Optional[Resolved]:
    """The account for `ledger` in this client's view of the chart, or for the one that takes its postings where the chart keeps none for it.
    None when there is none and not `required`; `ledger_choice.LedgerAmbiguous` either way when two could be it."""
    asked: Optional[ControlLedger] = ledger
    while asked:
        found = by_key(db, firm_id, client_id, asked) or by_name(db, firm_id, client_id, asked)
        if found:
            return found
        asked = C.BY_KEY.get(asked.falls_to)
    if required:
        raise LedgerMissing(ledger, missing_sentence(ledger))
    return None


@overload
def resolve_id(db, *, firm_id: str, client_id: Optional[str], ledger: ControlLedger, required: Literal[True]) -> str: ...
@overload
def resolve_id(db, *, firm_id: str, client_id: Optional[str], ledger: ControlLedger, required: bool = False) -> Optional[str]: ...
def resolve_id(db, *, firm_id: str, client_id: Optional[str], ledger: ControlLedger, required: bool = False) -> Optional[str]:
    found = resolve(db, firm_id=firm_id, client_id=client_id, ledger=ledger, required=required)
    return found.id if found else None


# ---- What each ledger is for, and a CA saying so ------------------------------------------------------------------------------------------

AnyLedger = Union[ControlLedger, payroll.PayrollLedger]
#: Every ledger the product posts to by itself: what the screen lists, in the order of the chart.
EVERY_USE: Mapping[str, AnyLedger] = {**C.BY_KEY, **payroll.BY_KEY}


class CannotBeThatLedger(ValueError):
    """A ledger may not be marked for that use. Carries the sentence for the CA."""


#: What a ledger of these types holds is a balance carried forward; the others start again each year.
_BALANCES = frozenset({"Asset", "Liability", "Equity"})


def _a(word: str) -> str:
    return f"{'an' if word[:1] in 'AEIOU' else 'a'} {word}"


def _firm_chart(db: Any, firm_id: str) -> list[dict]:
    return fetch_all(lambda: (db.table("chart_of_accounts").select("id, client_id, account_code, account_name, account_type, system_account_key, is_active")
                              .eq("firm_id", firm_id).is_("client_id", "null").eq("is_active", True)), label="control_ledger.firm_chart")


def _in_use(ledger: AnyLedger, chart: list[dict]) -> Optional[Resolved]:
    """The firm's ledger a posting would find for this use, of rows already read. The kernel's order; it raises what the kernel raises."""
    found = ledger_choice.choose(ledger, key_rows=[r for r in chart if r.get("system_account_key") == ledger.key], name_rows=[], client_id=None, name_settles_two_keys=True)
    return found or (ledger_choice.choose(ledger, key_rows=[], name_rows=chart, client_id=None, firm_name_first=True) if ledger.pattern else None)


def uses(db: Any, firm_id: str) -> list[dict]:
    """What the product posts by itself, and which of the firm's ledgers it finds for each: marked by its key, found by its name, or a
    problem in words. One with no ledger of its own says which ledger takes its postings."""
    chart = _firm_chart(db, firm_id)
    rows = {str(r["id"]): r for r in chart}
    out = []
    for key, ledger in EVERY_USE.items():
        problem, found = None, None
        try:
            found = _in_use(ledger, chart)
        except LedgerAmbiguous as two:
            problem = two.sentence
        other = EVERY_USE.get(getattr(ledger, "falls_to", ""))
        out.append({"key": key, "what": ledger.what, "name": ledger.name, "account_type": ledger.account_type, "problem": problem,
                    "account": {k: rows[found.id].get(k) for k in ("id", "account_code", "account_name")} if found else None,
                    "marked": bool(found and found.via == ledger_choice.BY_KEY_VIA), "goes_to": other.what if other and not found and not problem else None})
    return out


def say_what_it_is_for(db: Any, *, firm_id: str, account_id: str, key: str) -> dict:
    """Mark one of the firm's ledgers as the one a posting means. Raises CannotBeThatLedger with the reason.

    A balance (what customers owe, the bank, the tax) whose ledger already holds entries is not moved: those entries would stay where they are,
    and the ledger read as what customers owe would no longer be all of it. Income and expense may be moved, because what is already posted
    stays where it belongs and only later entries go to the other ledger. Renaming is always open: a marked ledger is found whatever it is called."""
    ledger = EVERY_USE.get(key)
    if ledger is None:
        raise CannotBeThatLedger("That is not something the product posts by itself.")
    chart = _firm_chart(db, firm_id)
    rows = {str(r["id"]): r for r in chart}
    row = rows.get(str(account_id))
    if row is None:
        raise CannotBeThatLedger("That ledger is not an active ledger of the practice's chart.")
    if not ledger_choice.may_be(row, ledger, named=False):
        raise CannotBeThatLedger(f'"{row["account_name"]}" is {_a(row["account_type"])} ledger, and the one for {ledger.what} is {_a(ledger.account_type)} ledger.')
    held = row.get("system_account_key")
    if held == key:
        return row
    if held:
        other = EVERY_USE.get(str(held))
        raise CannotBeThatLedger(f'"{row["account_name"]}" is already the ledger for {other.what if other else "something else"}. One ledger is for one thing.')
    try:
        now = _in_use(ledger, chart)
    except LedgerAmbiguous:
        now = None
    before = {now.id} if now else {str(r["id"]) for r in chart if r.get("system_account_key") == key}
    before.discard(str(account_id))
    if now and before and ledger.account_type in _BALANCES and (db.table("journal_lines").select("id").in_("account_id", sorted(before)).limit(1).execute().data):
        raise CannotBeThatLedger(f'"{now.account_name}" is the ledger for {ledger.what} and holds entries, so it stays the one. If its name is wrong, rename it: '
                                 "the product goes on finding it.")
    # The old mark goes first: two ledgers marked for one use is what every posting refuses, and none is found by its name.
    for was in sorted(i for i in before if rows[i].get("system_account_key") == key):
        db.table("chart_of_accounts").update({"system_account_key": None}).eq("id", was).eq("firm_id", firm_id).execute()
    done = db.table("chart_of_accounts").update({"system_account_key": key}).eq("id", account_id).eq("firm_id", firm_id).execute().data
    if not done:
        raise CannotBeThatLedger("That ledger could not be marked. Read the list again and try once more.")
    return done[0]
