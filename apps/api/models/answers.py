"""What a route answers, written down (POST-A-033).

A request has a model, so the server refuses one it cannot take and `apps/web` is held to it. An answer had none: `api_response(True, {...})` is a dict put
together in the handler, the browser's type for it was written by hand beside it, and a key renamed on one side was simply absent on the other: a figure went blank
or read as nothing. A route says what it answers like this:

    @router.post("/gstr1/from-books", responses=answers(Gstr1FromBooks))

IT DOCUMENTS AND NEVER FILTERS. `responses=` puts the model in the OpenAPI document and nowhere else: the answer goes out exactly as the handler made it.
FastAPI's `response_model=` would drop a key the model forgot, or answer 500 over one it got wrong, which is a worse failure than the one this is for.

WHAT HOLDS IT TO THE TRUTH is the tests: `tests/_answers_checked.py` reads every answer a declared route gives in any test against its model, and
`scripts/write_api_contract.py` writes the models out for `apps/web`, where the type checker holds each screen that reads one (`Data<"POST /api/...">`).
"""
from __future__ import annotations

from typing import Any, ClassVar, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, GetJsonSchemaHandler


#: The default of a key that may not be there at all and is never null where it is: `note: str = ABSENT`. One that is always there and may be null is
#: `Optional[...]` with no default, and one that may be either is `Optional[...] = None`.
ABSENT: Any = None


class Part(BaseModel):
    """A part of an answer. A key it does not name is refused in the tests: a key nobody wrote down is one no screen was told about."""
    model_config = ConfigDict(extra="forbid")


class StoredRow(BaseModel):
    """A row of a table as it is stored, with whatever the route adds to it.

    `TABLE` names the table, and its columns are the database's own (the schema snapshot the tests keep), so a migration that adds one needs no change here. What a
    subclass declares is what the route ADDS, or a column whose content it wants to say more about (`= ABSENT`: the database has it on every row, a test's own row may
    not). `ONLY` is for a route that selects some of the columns, and is that select's own list (`tests/test_a_route_answers_what_it_says_it_answers.py`): a test's
    row holds what the test needed, so a column missing from one is not noticed there."""
    model_config = ConfigDict(extra="allow")
    TABLE: ClassVar[str]
    ONLY: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: GetJsonSchemaHandler) -> dict[str, Any]:
        schema = handler.resolve_ref_schema(handler(core_schema))
        schema["x-table"] = cls.TABLE
        if cls.ONLY:
            schema["x-only"] = list(cls.ONLY)
        return schema


class KeptPaper(Part):
    """A supporting document on a record: its name, and either a pasted link or the id of one of the client's documents (`domain/attachments`)."""
    name: str
    url: str = ABSENT
    document_id: str = ABSENT


T = TypeVar("T")


class Answered(BaseModel, Generic[T]):
    """The envelope of every answer (`models.common.api_response`), with what is in it. A refusal is an error status and is not one of these."""
    model_config = ConfigDict(extra="forbid")
    success: Literal[True]
    data: T
    error: None = None


def answers(data: Any) -> dict[int | str, dict[str, Any]]:
    """`responses=` for a route whose answer holds `data`."""
    return {200: {"model": Answered[data], "description": "What the route answers"}}


def a_file(*media_types: str) -> dict[int | str, dict[str, Any]]:
    """`responses=` for a route that answers a file and not the envelope: a PDF, a spreadsheet, a CSV."""
    return {200: {"content": {m: {} for m in media_types}, "description": "A file"}}
