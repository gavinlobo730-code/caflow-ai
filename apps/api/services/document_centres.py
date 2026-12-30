"""A line, a bank line or an employee names a cost centre of its own client, asked at the door (POST-A-965, migration 1005).

The database refuses another client's (`guard_cost_centre`); this is the sentence, and it comes before anything is written. A retired centre is taken: an old
document corrected today was that department's.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from fastapi import HTTPException

from domain.accounting.centre_legs import COLUMN
from services import cost_centre_service


def _named(line: Any) -> Optional[str]:
    value = line.get(COLUMN) if isinstance(line, Mapping) else getattr(line, COLUMN, None)
    return str(value).strip().lower() or None if value is not None else None


def assert_centres_are_the_clients(db, firm_id: str, client_id: str, lines: Iterable[Any], known: Optional[set] = None) -> None:
    """Refuse (422) lines that name a cost centre this client does not have, by their place in the document. Reads nothing when none names one.

    `known` is the set a bulk import keeps for one client (`line_item_ownership`): what was found once is not asked again."""
    named = [(n, _named(line)) for n, line in enumerate(lines, 1)]
    owned: set[str] = set(known or ())
    if any(centre and centre not in owned for _, centre in named):
        owned |= {str(c["id"]).lower() for c in cost_centre_service.list_centres(db, firm_id, client_id, include_retired=True)}
        if known is not None:
            known |= owned
    wrong = [str(n) for n, centre in named if centre and centre not in owned]
    if wrong:
        one = len(wrong) == 1
        raise HTTPException(status_code=422, detail=(
            f"{'Line' if one else 'Lines'} {', '.join(wrong)} {'names' if one else 'name'} a cost centre that is not one of this client's. "
            "Choose one from the client's own list, or create it first."))


def centre_or_refuse(db, firm_id: str, client_id: str, centre_id: Optional[str]) -> Optional[str]:
    """The one centre a bank line or an employee names, or a 422."""
    try:
        return cost_centre_service.resolve(db, firm_id, client_id, centre_id)
    except ValueError as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from refused
