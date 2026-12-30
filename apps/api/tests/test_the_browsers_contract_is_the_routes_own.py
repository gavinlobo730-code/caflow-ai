"""The browser's types of what a route takes and answers are written from the server's own models, and the file is current (POST-A-033).

`apps/web/contract/routes.generated.ts` is what `scripts/write_api_contract.py` makes of the application's OpenAPI document. The type checker of `apps/web` holds
each request a screen sends, and each declared answer it reads, to that file, so the file has to be what the server says today: a field renamed in a model changes
it, this fails until it is written again, and then the screen that still uses the old name fails to compile.
"""

from typing import ClassVar, Optional

import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from models.answers import Part, StoredRow, answers
from scripts import write_api_contract as contract


def test_the_file_the_browser_reads_is_what_the_models_say_today():
    from main import app
    assert contract.TARGET.read_text(encoding="utf-8") == contract.render(app.openapi()), (
        "A request model, a declared answer or a route changed. Run: APP_ENV=development python3 -m scripts.write_api_contract")


class _Line(Part):
    qty: float
    rate_paise: int


class _Taken(BaseModel):
    client_id: str
    kind: Optional[str] = None
    lines: list[_Line] = []


class _Row(StoredRow):
    TABLE: ClassVar[str] = "bills"
    lines: list[_Line]


class _Few(StoredRow):
    TABLE: ClassVar[str] = "bills"
    ONLY: ClassVar[tuple[str, ...]] = ("id",)


def _app(taken: type[BaseModel] = _Taken) -> FastAPI:
    app = FastAPI()

    @app.post("/bills", responses=answers(_Row))
    def make(body: taken):   # type: ignore[valid-type]
        return body

    @app.get("/bills", responses=answers(list[_Few]))
    def every():
        return []

    @app.post("/untyped")
    def untyped():
        return {}
    return app


def _columns(table: str) -> dict[str, str]:
    return {"bills": {"id": "string", "note": "string | null", "lines": "unknown"}}[table]


def test_a_model_is_written_as_the_browser_would_read_it():
    written = contract.render(_app().openapi(), _columns)
    assert '  "POST /bills": _Taken;' in written and '  "POST /bills": _Row;' in written and '  "GET /bills": _Few[];' in written
    assert "export type _Taken = {\n  client_id: string;\n  kind?: string | null;\n  lines?: _Line[];\n};" in written
    # A stored row is its table's columns, then what the route says itself; the column it says more about is not written twice.
    assert "export type _Row = {\n  id: string;\n  note: string | null;\n  lines: _Line[];\n};" in written
    assert "export type _Few = {\n  id: string;\n};" in written
    assert "untyped" not in written


def test_a_free_dict_is_anything_in_a_request_and_is_read_by_key_in_an_answer():
    class _Sent(BaseModel):
        particulars: dict

    class _Told(Part):
        particulars: dict

    app = FastAPI()

    @app.post("/notes", responses=answers(_Told))
    def make(body: _Sent):
        return body
    written = contract.render(app.openapi(), _columns)
    assert "export type _Sent = {\n  particulars: object;\n};" in written
    assert "export type _Told = {\n  particulars: Record<string, unknown>;\n};" in written


def test_a_renamed_field_changes_what_is_written():
    class _Taken(BaseModel):
        client_id: str
        sort: Optional[str] = None
    written = contract.render(_app(_Taken).openapi(), _columns)
    assert "  sort?: string | null;" in written and "kind" not in written


def test_a_row_that_names_a_column_its_table_does_not_have_is_refused():
    with pytest.raises(SystemExit, match="bills has no column id"):
        contract.render(_app().openapi(), lambda table: {"note": "string"})


def test_the_columns_of_a_stored_row_are_the_databases_own():
    columns = contract.columns_of("client_sales_invoices")
    assert columns["total_paise"] == "number" and columns["invoice_no"] == "string" and columns["notes"] == "string | null"
