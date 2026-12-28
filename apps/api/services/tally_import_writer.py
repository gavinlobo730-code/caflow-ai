"""What a Tally import brings in once every customer and supplier of the job exists: what each owed and its unpaid bills, the other ledgers with what
each held, the stock, the year's sales and purchases as drafts, and last the vouchers, which name all of them (POST-C-153, 154, 155, 157, POST-B-175).

One call for each direction, so the router hands the importer one function to write them and one to take them back.
"""
from __future__ import annotations

import time
from typing import Any, Callable

from services.old_books_bills_service import bring_up_to_date
from services.tally_documents_service import KIND_OF, Doors, import_documents, put_in_the_books, undo_documents
from services.tally_ledgers_service import import_ledgers, undo_ledgers
from services.tally_openings_service import Outcome, import_openings, undo_openings
from services.tally_settlements_service import PAYMENTS, RECEIPTS, hold, put_money
from services.tally_stock_service import import_stock, undo_stock
from services.tally_till_service import only_for_cash, put_till_money
from services.tally_vouchers_service import import_vouchers, undo_vouchers

_LEDGERS = ("ledger", "opening_balance")
#: Seconds one run of `put_all_in_the_books` goes on for. A sign-in lasts an hour, and a run past it would fail one document after another.
_AS_LONG_AS = 45 * 60


def _apart(items: list[dict]) -> tuple[list[dict], list[dict], list[dict], list[dict], list[dict]]:
    """(the parties' balances and bills, the other ledgers and theirs, the stock items, the sales and purchases, the vouchers)."""
    return ([i for i in items if i["item_type"] not in (*_LEDGERS, *KIND_OF, "stock_item", "journal")], [i for i in items if i["item_type"] in _LEDGERS],
            [i for i in items if i["item_type"] == "stock_item"], [i for i in items if i["item_type"] in KIND_OF],
            [i for i in items if i["item_type"] == "journal"])


def write(db: Any, *, firm_id: str, client_id: str, financial_year: str, items: list[dict], actor: dict, doors: Doors) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with). `actor` is the signed-in person: a ledger entry names their internal id and a
    document their sign-in id. `doors` are what makes, posts and deletes an invoice or a bill.

    THE LAST CALL OF A RUN HOLDS NO ITEMS: everything of the file is in, so the client's unpaid bills are brought to where its old vouchers leave them
    (POST-A-946). Once a run and not once a part, because each time is worked from the opening day."""
    if not items:
        return {}, bring_up_to_date(db, firm_id, client_id, auth_user_id=actor.get("auth_user_id"))
    parties, ledgers, stock, documents, vouchers = _apart(items)
    user_id = actor.get("id")
    outcomes: dict[str, Outcome] = {}
    said: list[str] = []
    if parties:
        outcomes, said = import_openings(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=parties, user_id=user_id,
                                         auth_user_id=actor.get("auth_user_id"))
    if ledgers:
        of_ledgers, more = import_ledgers(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=ledgers, user_id=user_id)
        outcomes, said = {**outcomes, **of_ledgers}, said + more
    if stock:
        of_stock, more = import_stock(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=stock, user_id=user_id)
        outcomes, said = {**outcomes, **of_stock}, said + more
    if documents:
        of_documents, more = import_documents(db, firm_id=firm_id, client_id=client_id, items=documents, actor=actor, doors=doors)
        outcomes, said = {**outcomes, **of_documents}, said + more
    if vouchers:                    # one that is a receipt or a payment for the year's documents waits for them
        waits, vouchers, more = hold(db, firm_id=firm_id, client_id=client_id, items=vouchers)
        outcomes, said = {**outcomes, **waits}, said + more
    if vouchers:
        of_vouchers, more = import_vouchers(db, firm_id=firm_id, client_id=client_id, items=vouchers, user_id=user_id)
        outcomes, said = {**outcomes, **of_vouchers}, said + more
    return outcomes, said


def put_all_in_the_books(db: Any, *, firm_id: str, client_id: str, waiting: list[dict], actor: dict, doors: Doors, told: Callable[[str], None]) -> str:
    """Put what waits in the books: the drafts first, then what was received and paid against them. What the CA is told at the end."""
    until = time.monotonic() + _AS_LONG_AS
    documents, money = [i for i in waiting if i["item_type"] in KIND_OF], [i for i in waiting if i["item_type"] not in KIND_OF]
    said, finished = put_in_the_books(documents, actor=actor, doors=doors, until=until, told=told) if documents else ([], True)
    if documents and finished:
        said += put_till_money(db, firm_id=firm_id, client_id=client_id, items=documents, actor=actor, until=until, told=told)
    if money and finished:
        said += put_money(db, firm_id=firm_id, client_id=client_id, items=money, actor=actor, until=until, told=told)
    elif finished and not only_for_cash(db, firm_id, client_id, documents):
        said.append("No receipt or payment came in with them, so each shows as unpaid until one is recorded against it.")
    return " ".join(said)


def take_back(db: Any, *, firm_id: str, client_id: str, items: list[dict], actor: dict, doors: Doors) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """(the items undone, the ones kept with why). Each part can be run again after a stop: what is gone already counts as undone."""
    parties, ledgers, stock, documents, vouchers = _apart(items)
    user_id = actor.get("id")
    undone: set[str] = set()
    kept: list[tuple[str, list[str]]] = []
    settled = [i for i in vouchers if i.get("created_record_type") in (RECEIPTS, PAYMENTS)]
    kept += [(i["tally_data"].get("name") or "a receipt or payment", ["in the books since"]) for i in settled]
    vouchers = [i for i in vouchers if i not in settled]
    if vouchers:                    # first, because they name everything else
        undone, held_back = undo_vouchers(db, firm_id=firm_id, client_id=client_id, items=vouchers, user_id=user_id)
        kept += held_back
        bring_up_to_date(db, firm_id, client_id, auth_user_id=actor.get("auth_user_id"))        # the bills go back to what the vouchers left leave
    if documents:                   # before the customers, suppliers and stock items they name
        gone, held = undo_documents(db, firm_id=firm_id, client_id=client_id, items=documents, actor=actor, doors=doors)
        undone, kept = undone | gone, kept + held
    if parties:
        gone, held = undo_openings(db, firm_id=firm_id, client_id=client_id, items=parties, user_id=user_id)
        undone, kept = undone | gone, kept + held
    if stock:
        gone, held = undo_stock(db, firm_id=firm_id, client_id=client_id, items=stock, user_id=user_id)
        undone, kept = undone | gone, kept + held
    if ledgers:                     # last, because a stock item can name the ledger its sales go to
        gone, held = undo_ledgers(db, firm_id=firm_id, client_id=client_id, items=ledgers, user_id=user_id)
        undone, kept = undone | gone, kept + held
    return undone, kept
