"""What a Tally import brings in once every customer and supplier of the job exists: what each owed and its unpaid bills, the other ledgers with what
each held, the stock, and last the vouchers, which name all of them (POST-C-153, 154, 155, 157).

One call for each direction, so the router hands the importer one function to write them and one to take them back.
"""
from __future__ import annotations

from typing import Any, Optional

from services.tally_ledgers_service import import_ledgers, undo_ledgers
from services.tally_openings_service import Outcome, import_openings, undo_openings
from services.tally_stock_service import import_stock, undo_stock
from services.tally_vouchers_service import import_vouchers, undo_vouchers

_LEDGERS = ("ledger", "opening_balance")


def _apart(items: list[dict]) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """(the parties' balances and bills, the other ledgers and theirs, the stock items, the vouchers)."""
    return ([i for i in items if i["item_type"] not in (*_LEDGERS, "stock_item", "journal")], [i for i in items if i["item_type"] in _LEDGERS],
            [i for i in items if i["item_type"] == "stock_item"], [i for i in items if i["item_type"] == "journal"])


def write(db: Any, *, firm_id: str, client_id: str, financial_year: str, items: list[dict], user_id: Optional[str],
          auth_user_id: Optional[str]) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with)."""
    parties, ledgers, stock, vouchers = _apart(items)
    outcomes: dict[str, Outcome] = {}
    said: list[str] = []
    if parties:
        outcomes, said = import_openings(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=parties, user_id=user_id,
                                         auth_user_id=auth_user_id)
    if ledgers:
        of_ledgers, more = import_ledgers(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=ledgers, user_id=user_id)
        outcomes, said = {**outcomes, **of_ledgers}, said + more
    if stock:
        of_stock, more = import_stock(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=stock, user_id=user_id)
        outcomes, said = {**outcomes, **of_stock}, said + more
    if vouchers:
        of_vouchers, more = import_vouchers(db, firm_id=firm_id, client_id=client_id, items=vouchers, user_id=user_id)
        outcomes, said = {**outcomes, **of_vouchers}, said + more
    return outcomes, said


def take_back(db: Any, *, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """(the items undone, the ones kept with why). Each part can be run again after a stop: what is gone already counts as undone."""
    parties, ledgers, stock, vouchers = _apart(items)
    undone: set[str] = set()
    kept: list[tuple[str, list[str]]] = []
    if vouchers:                    # first, because they name everything else
        undone, kept = undo_vouchers(db, firm_id=firm_id, client_id=client_id, items=vouchers, user_id=user_id)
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
