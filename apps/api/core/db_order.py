"""A list ordered newest first, with the rows that have no date at the END.

WHY THIS IS A FUNCTION
    Postgres puts an empty value FIRST when it orders downwards, and PostgREST leaves that as it is unless the request says otherwise. The Python
    client cannot be told: `.order(column, desc=True, nullsfirst=False)` sends exactly what `.order(column, desc=True)` sends, because it writes a
    suffix only for `nullsfirst=True`. So "the products picked most recently" opened with every product that had never been picked, and the
    products a client really sells were found only by typing their names (24 December 2026; the browser robot found it by looking for one).

    The order is therefore written in PostgREST's own words, `<column>.desc.nullslast`, here and nowhere else.
    `tests/test_a_newest_first_list_puts_the_undated_last.py` holds the rule for every column that may be empty.
"""
from __future__ import annotations

from typing import Any

_SUFFIX = ".desc.nullslast"


def newest_first(query: Any, column: str) -> Any:
    """`query` ordered by `column` downwards, rows with nothing in it last. For a column that is never empty, `.order(column, desc=True)` is enough."""
    return query.order(f"{column}{_SUFFIX}")
