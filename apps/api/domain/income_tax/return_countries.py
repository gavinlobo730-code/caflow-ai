"""The countries the return of income knows, with its own codes, read off the Department's schema: Schedules FSI, TR and FA all take them."""
from __future__ import annotations

from functools import lru_cache

from domain.income_tax.itr_schema import load_schema


@lru_cache(maxsize=1)
def countries() -> tuple[tuple[str, str], ...]:
    """(code, name) in the schema's order, "9999 Others" last."""
    said = load_schema("ITR-3")["definitions"]["CountryCodeExcludingIndia"]["description"]
    out = []
    for part in said.split(";"):
        code, _, name = part.partition(":")
        if code.strip() and name.strip():
            out.append((code.strip(), name.strip().title()))
    return tuple(out)


def name_of(code: str) -> str | None:
    return dict(countries()).get(str(code))
