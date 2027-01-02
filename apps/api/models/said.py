"""A FACT IS SAID BY WHOEVER SENDS THE REQUEST (POST-A-998, the owner's rule of 1-1-2027: nothing is assumed).

A request model's default answers for a caller that said nothing. For an option ("only look, do not save", "at most fifty rows") that is what a default is for.
For a FACT about the client's affairs it is the product making one up: 18 per cent. GST, credit allowed, resident in India, covered by provident fund. So a field
that states a fact is marked:

    gst_rate_percent: float = fact(18.0)

and the browser's contract (`scripts/write_api_contract.py`) asks for it with no question mark, so a screen that leaves it out does not pass the type checker. The
screens are the API's only callers. The value stays for a caller written in Python, which is the tests.

`tests/test_a_fact_is_said_and_never_filled_in.py` holds every default of every request model to one of two answers: it is a fact, or it is on the list of options
with what kind of option it is.
"""
from __future__ import annotations

from typing import Any

from pydantic import Field

FACT = "x-fact"


def fact(default: Any, **said: Any) -> Any:
    """A field whose value the caller must say. `said` is anything `Field` takes (`ge`, `le`, a description)."""
    return Field(default, json_schema_extra={FACT: True}, **said)
