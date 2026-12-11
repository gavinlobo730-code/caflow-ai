"""An imported credit or debit note whose line rates include GST (POST-A-587 (2)).

The note importers send one note at a time to the note's own create route, as a person's save would. When the person said
the file's rates include GST, the route works each line's rate back to the rate before GST here, by the rule the invoice
and bill imports use (`domain/sales/inclusive_price.work_back_imported_lines`: one unit's price including GST, refused for a
note under reverse charge, where the supplier charged none), and then creates the note from the rates before GST, so what
is stored is the ordinary note. A line no rate reaches exactly is named in the answer, beside the note, for the importer to
list. With the choice off nothing changes: an editor's save never sends it.
"""
from __future__ import annotations

from typing import Any, TypeVar

from fastapi import HTTPException
from pydantic import BaseModel

from domain.sales import inclusive_price

M = TypeVar("M", bound=BaseModel)


def rates_before_gst(data: M, *, rates_include_gst: bool, label: str) -> tuple[M, list[str]]:
    """The note with its lines' rates before GST, and a sentence per line no rate reaches exactly. A note that cannot be
    worked back is a 422 in the rule's own words, naming the line."""
    if not rates_include_gst:
        return data, []
    try:
        doc, notes = inclusive_price.work_back_imported_lines(data.model_dump(), label=label)
    except inclusive_price.CannotWorkBack as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return type(data).model_validate(doc), notes


def with_import_notes(response: Any, notes: list[str]) -> Any:
    """The create's own answer, carrying the work-back sentences beside the note when there are any. A replayed answer that
    is not the ordinary envelope is returned as it came."""
    if notes and isinstance(response, dict) and isinstance(response.get("data"), dict):
        return {**response, "data": {**response["data"], "import_notes": notes}}
    return response
