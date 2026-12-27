"""What a Tally import brings in once every customer and supplier of the job exists: what each owed and its unpaid bills, and the stock (POST-C-153, 157).

One call for each direction, so the router hands the importer one function to write them and one to take them back.
"""
from __future__ import annotations

from typing import Any, Optional

from services.tally_openings_service import Outcome, import_openings, undo_openings
from services.tally_stock_service import import_stock, undo_stock


def _apart(items: list[dict]) -> tuple[list[dict], list[dict]]:
    return [i for i in items if i["item_type"] != "stock_item"], [i for i in items if i["item_type"] == "stock_item"]


def write(db: Any, *, firm_id: str, client_id: str, financial_year: str, items: list[dict], user_id: Optional[str],
          auth_user_id: Optional[str]) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with)."""
    parties, stock = _apart(items)
    outcomes: dict[str, Outcome] = {}
    said: list[str] = []
    if parties:
        outcomes, said = import_openings(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=parties, user_id=user_id,
                                         auth_user_id=auth_user_id)
    if stock:
        of_stock, more = import_stock(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, items=stock, user_id=user_id)
        outcomes, said = {**outcomes, **of_stock}, said + more
    return outcomes, said


def take_back(db: Any, *, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """(the items undone, the ones kept with why). Each half can be run again after a stop: what is gone already counts as undone."""
    parties, stock = _apart(items)
    undone: set[str] = set()
    kept: list[tuple[str, list[str]]] = []
    if parties:
        undone, kept = undo_openings(db, firm_id=firm_id, client_id=client_id, items=parties, user_id=user_id)
    if stock:
        gone, held = undo_stock(db, firm_id=firm_id, client_id=client_id, items=stock, user_id=user_id)
        undone, kept = undone | gone, kept + held
    return undone, kept
