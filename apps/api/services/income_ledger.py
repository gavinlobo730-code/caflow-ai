"""Which revenue ledger a sales line's value moves (POST-B-177, migration 864).

THE DECISION (the owner, 29-11-2026)
    Each product or service may carry the sales ledger its lines start from, a line may say another, and the invoice credits each
    ledger its share. GST returns are unaffected: they are built from the documents' values, rates and places of supply, and nothing
    in the GST engine reads this column.

WHEN IT IS SETTLED
    When a line is SAVED, and the answer is stored on the line. Not when the document is issued: an item whose ledger is changed in
    between would otherwise move a draft its CA had already checked, and an entry posted again later would not match the first.
    A line saved with no ledger holds NULL, which means the client's own Sales ledger, as every line before migration 864 does.

THE ORDER
    1. The ledger the line itself names.
    2. For a line of a sales credit or debit note against an invoice: the ledger that invoice used for the same item, or, for a line that
       matches none of its items, the ledger the whole invoice went to. A note takes back (or adds to) what the invoice posted, so it
       goes where the invoice went even when the item's own ledger has changed since. Where the invoice used more than one for the item,
       nothing is picked from it and the next rule answers.
    3. The ledger recorded on the item.
    4. None recorded: the Sales ledger.

WHAT IS REFUSED
    A ledger that is not an active income ledger the client may use (its own, or one its firm keeps for every client): the line is named
    and nothing is written. The database refuses another client's or another firm's account as well (`guard_ledger_account`); it does not
    know that a ledger is an income ledger or that it was archived.
"""
from __future__ import annotations

from typing import Mapping, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from domain.accounting.centre_legs import Leg, by_ledger_and_centre, in_order
from domain.currency.lines_in_rupees import in_proportion
from domain.currency.policy import BASE_CURRENCY
from domain.gst import other_charges

COLUMN = "income_account_id"


def _text(value) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    return text or None


def _usable(db, firm_id: str, client_id: str, ids: set) -> set:
    """Of `ids`, those that are active income ledgers this client may post to: its own or its firm's shared ones."""
    if not ids:
        return set()
    rows = (db.table("chart_of_accounts").select("id, account_type, client_id, is_active")
            .eq("firm_id", firm_id).in_("id", sorted(ids)).execute().data) or []
    return {str(r["id"]).lower() for r in rows
            if r.get("account_type") == "Revenue" and r.get("is_active", True) is not False
            and (not r.get("client_id") or str(r["client_id"]) == str(client_id))}


def assert_usable(db, firm_id: str, client_id: str, account_id: Optional[str]) -> None:
    """Refuse (422) an item's ledger that is not an active income ledger of its client. Nothing is asked for none, or in mock mode."""
    account_id = _text(account_id)
    if db is None or account_id is None:
        return
    if account_id.lower() not in _usable(db, firm_id, client_id, {account_id}):
        raise HTTPException(status_code=422, detail="That sales ledger is not an active income ledger of this client. Choose one of the client's income ledgers.")


def _items(db, firm_id: str, client_id: str, ids: set, cache: Optional[dict]) -> dict:
    """item id (lower case) -> (name, ledger or None), read once for the ids not already in `cache`. An id nothing answers for is held as
    having none, so it is not asked for again."""
    held = cache if cache is not None else {}
    ask = sorted(i for i in ids if i.lower() not in held)
    if ask:
        held.update((i.lower(), ("", None)) for i in ask)
        rows = (db.table("service_catalogue").select("id, name, income_account_id")
                .eq("firm_id", firm_id).eq("client_id", client_id).in_("id", ask).execute().data) or []
        for r in rows:
            held[str(r["id"]).lower()] = (r.get("name") or "", _text(r.get(COLUMN)))
    return held


def _what(line: Mapping) -> Optional[str]:
    """What a line sells, to match a note's line with its invoice's: the item, or the kind of charge (POST-B-199), which names no item."""
    return f"charge:{line['charge_kind']}" if line.get("charge_kind") else _text(line.get("service_catalogue_id"))


def _from_the_invoice(db, invoice_id: Optional[str]):
    """A function of an item id answering (found, ledger) from the invoice a note is raised against."""
    if not invoice_id:
        return lambda _item: (False, None)
    rows = fetch_all(lambda: db.table("client_sales_invoice_lines").select("id, service_catalogue_id, charge_kind, income_account_id")
                     .eq("sales_invoice_id", invoice_id), label="income_ledger.invoice_lines")
    whole = {_text(r.get(COLUMN)) for r in rows}
    by_item: dict = {}
    for r in rows:
        item = _what(r)
        if item:
            by_item.setdefault(item.lower(), set()).add(_text(r.get(COLUMN)))

    def answer(item: Optional[str]):
        used = by_item.get((item or "").lower()) or whole
        return (True, next(iter(used))) if len(used) == 1 else (False, None)
    return answer


def _charges_follow_their_lines(lines: list) -> None:
    """Give each charge (POST-B-199) what it takes from the line it goes with and the request cannot say: whether that is goods or a service, and
    its sales ledger where the charge names none. In place, on lines already computed."""
    for ln in lines:
        principal = other_charges.line_it_goes_with(ln, lines) if other_charges.is_charge(ln) else None
        if principal is None:
            continue
        if "is_service" in ln:          # a credit or debit note's line has no such column
            ln["is_service"] = principal.get("is_service")
        ln[COLUMN] = ln.get(COLUMN) or principal.get(COLUMN)


def put_on(db, firm_id: str, client_id: str, computed: list, stated: list, *, invoice_id: Optional[str] = None,
           cache: Optional[dict] = None) -> None:
    """Write each computed line's ledger onto it, from the request line at the same place in `stated`.

    `db` is None in mock mode, where there is no chart to ask: a line then keeps what it named. `invoice_id` is the invoice a note is
    raised against, already found to be the client's by the route. `cache` is a dict a bulk import keeps for one client, so a file costs
    one read per distinct item and per distinct ledger and not one per invoice. Refuses before anything is written."""
    named = [_text(ln.get(COLUMN)) if isinstance(ln, Mapping) else _text(getattr(ln, COLUMN, None)) for ln in stated]
    if db is None:
        for ln, account in zip(computed, named, strict=True):
            ln[COLUMN] = account
        _charges_follow_their_lines(computed)
        return
    open_items = {str(i) for i, account in ((ln.get("service_catalogue_id"), account) for ln, account in zip(computed, named, strict=True))
                  if i and account is None}
    items = _items(db, firm_id, client_id, open_items, None if cache is None else cache.setdefault("items", {})) if open_items else {}
    invoice = _from_the_invoice(db, invoice_id) if any(account is None for account in named) else None
    chosen: list = []          # (ledger or None, the item whose own setting it is or None)
    for ln, account in zip(computed, named, strict=True):
        item = _text(ln.get("service_catalogue_id"))
        if account is None and invoice is not None:
            found, account = invoice(_what(ln))
            if found:
                chosen.append((account, None))
                continue
        name, default = items.get((item or "").lower(), ("", None)) if account is None else ("", None)
        chosen.append((account or default, name if default else None))
    known: set = cache.setdefault("ledgers", set()) if cache is not None else set()
    known |= _usable(db, firm_id, client_id, {a for a, _ in chosen if a and a.lower() not in known})
    refused = [(n, item) for n, (account, item) in enumerate(chosen, 1) if account and account.lower() not in known]
    if refused:
        lines = ", ".join(str(n) for n, _ in refused)
        item = next((i for _, i in refused if i), None)
        many = len(refused) > 1
        raise HTTPException(status_code=422, detail=(
            f"{'Lines' if many else 'Line'} {lines} {'post' if many else 'posts'} to a sales ledger that is not an active income ledger of this client. "
            + (f"It is the ledger recorded on \"{item}\": choose another on the line, or change it on the product or service."
               if item else "Choose one of the client's income ledgers, or clear it.")))
    for ln, (account, _item) in zip(computed, chosen, strict=True):
        ln[COLUMN] = account
    # A charge for freight or packing goes where the value it is part of goes (POST-B-199).
    _charges_follow_their_lines(computed)


def revenue_legs(line_rows: list, sales_id: str, taxable_paise: int, lines_taxable: Optional[int] = None) -> dict[Leg, int]:
    """(ledger, cost centre) -> the taxable value that moves it, for a document whose lines are `line_rows`, the Sales ledger first.

    A line that names none moves Sales. `lines_taxable` is what the lines should add up to when they are not in rupees: a foreign invoice
    keeps its lines in the invoice's own currency and its header in rupees at the frozen rate, so the rupee value is shared out in
    proportion to the lines, to the paisa. Rows that do not add up to the document's own value
    (none read, or a header changed under them) are not split: the whole value moves Sales, because the document's figure is the one its
    receivable and its tax were built on."""
    legs = by_ledger_and_centre(line_rows, lambda row: _text(row.get(COLUMN)) or sales_id, lambda row: int(row.get("taxable_amount_paise") or 0))
    expected = taxable_paise if lines_taxable is None else lines_taxable
    if not legs or sum(legs.values()) != expected or any(v < 0 for v in legs.values()):
        return {Leg(sales_id, None): taxable_paise}
    if lines_taxable is not None:
        legs = in_the_header_s_rupees(legs, taxable_paise)
    return in_order(legs, sales_id)


def in_the_header_s_rupees(legs: dict[Leg, int], taxable_paise: int) -> dict[Leg, int]:
    """A foreign document's legs in rupees. The value is shared out among the ledgers first, and each ledger's own figure among its centres after: shared over both at
    once, the paise left over by rounding fell differently, and naming a centre on a line moved a paisa between two ledgers."""
    ledgers: dict[str, dict[Leg, int]] = {}
    for leg, value in legs.items():
        ledgers.setdefault(leg.account, {})[leg] = value
    figures = in_proportion(taxable_paise, [sum(own.values()) for own in ledgers.values()])
    return {leg: part for own, figure in zip(ledgers.values(), figures, strict=True)
            for leg, part in zip(own, in_proportion(figure, list(own.values())), strict=True)}


def legs_of(document: Mapping, sales_id: str, lines_query) -> dict[Leg, int]:
    """`revenue_legs` of a stored sales document. `lines_query` is a function giving a fresh query of its lines' `id`, `income_account_id`, `cost_centre_id` and
    `taxable_amount_paise`, read to the end (a document cut at the first thousand lines would not add up, and would move Sales alone). One
    with no id has no lines to read."""
    rows = fetch_all(lines_query, label="income_ledger.document_lines") if document.get("id") else []
    foreign = (document.get("txn_currency") or BASE_CURRENCY) != BASE_CURRENCY
    return revenue_legs(rows, sales_id, int(document["taxable_amount_paise"]), int(document.get("txn_taxable") or 0) if foreign else None)
