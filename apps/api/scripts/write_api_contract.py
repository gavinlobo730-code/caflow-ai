"""Write `apps/web/contract/routes.generated.ts`: what each route takes, and what it answers where it says so, as TypeScript (POST-A-033).

The browser's own client was written by hand beside the server's models, and nothing held the two together. A field renamed on one side was filled in, sent and
lost: the server ignores a field its model does not have. This writes the server's side out, from the application's own OpenAPI document and from the answers
routes declare with `models.answers.answers`, and the type checker of `apps/web` holds each screen to it (`apps/web/lib/api/contract.ts`).

Run from apps/api after a request model, a declared answer or a route changes:

    APP_ENV=development python3 -m scripts.write_api_contract

`tests/test_the_browsers_contract_is_the_routes_own.py` fails while the file on disk is not what this would write.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from models.said import FACT

TARGET = Path(__file__).resolve().parents[2] / "web" / "contract" / "routes.generated.ts"

HEADER = """\
// WRITTEN BY apps/api/scripts/write_api_contract.py FROM THE API'S OWN MODELS. Never edited by hand: change the model and run
//     cd apps/api && APP_ENV=development python3 -m scripts.write_api_contract
// Types only, so nothing of it reaches the browser. Read it through `Body`, `Answer` and `Data` in ./contract.
"""
_PLAIN_NAME = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")


def _name(ref: str) -> str:
    """A model's name as a TypeScript one: a generic's brackets and a clash's module path become underscores."""
    return re.sub(r"[^A-Za-z0-9_]", "_", ref.rsplit("/", 1)[-1])


# A column as PostgREST hands it over in JSON. A type that is not here is written `unknown`, so a screen has to look before it uses it.
_COLUMN_TYPES = {
    **dict.fromkeys(("uuid", "text", "character varying", "character", "date", "inet", "USER-DEFINED", "time without time zone"), "string"),
    **dict.fromkeys(("timestamp with time zone", "timestamp without time zone"), "string"),
    **dict.fromkeys(("bigint", "integer", "smallint", "numeric", "double precision", "real"), "number"),
    "boolean": "boolean",
}

Columns = Callable[[str], dict[str, str]]


def columns_of(table: str) -> dict[str, str]:
    """Each column of a table and its TypeScript type, from the schema snapshot the tests keep, and any a migration since it has added (`unknown` until the
    snapshot is taken again)."""
    from tests.production_types import ADDED_AFTER_THE_SNAPSHOT, _SCHEMA
    out = {name: _COLUMN_TYPES.get(c["type"], "unknown") + (" | null" if c["nullable"] == "YES" and c["type"] in _COLUMN_TYPES else "")
           for name, c in _SCHEMA[table].items()}
    return out | {column: "unknown" for (of, column) in ADDED_AFTER_THE_SNAPSHOT if of == table and column not in out}


class _Writer:
    def __init__(self, schemas: dict[str, Any], columns: Columns):
        self.schemas = {_name(k): v for k, v in schemas.items()}
        self.columns = columns
        #: How a free dict is written. In a request it is `object`, which anything typed by name can be given to; in an answer it is read by key.
        self.free = "object"
        self.wanted: list[str] = []
        self.written: dict[str, str] = {}

    def type_of(self, s: Any) -> str:
        if not isinstance(s, dict) or not s:
            return "unknown"
        if "$ref" in s:
            name = _name(s["$ref"])
            if name not in self.wanted:
                self.wanted.append(name)
            return name
        if "const" in s:
            return json.dumps(s["const"])
        if "enum" in s:
            return " | ".join(json.dumps(v) for v in s["enum"])
        for key, joined in (("anyOf", " | "), ("oneOf", " | "), ("allOf", " & ")):
            if key in s:
                return joined.join(dict.fromkeys(self.type_of(x) for x in s[key]))
        return self._plain(s)

    def _plain(self, s: dict[str, Any]) -> str:
        kind = s.get("type")
        if kind == "string":
            return "Blob" if s.get("format") == "binary" or s.get("contentMediaType") else "string"
        if kind in ("integer", "number"):
            return "number"
        if kind in ("boolean", "null"):
            return kind
        if kind == "array":
            item = self.type_of(s.get("items") or {})
            return f"({item})[]" if " " in item else f"{item}[]"
        if "properties" in s:
            return "{ " + " ".join(self.field(k, v, s) for k, v in s["properties"].items()) + " }"
        if kind == "object":
            of = s.get("additionalProperties")
            return f"Record<string, {self.type_of(of)}>" if isinstance(of, dict) and of else self.free
        return "unknown"

    def field(self, key: str, s: dict[str, Any], owner: dict[str, Any], *, stored: bool = False) -> str:
        name = key if _PLAIN_NAME.fullmatch(key) else json.dumps(key)
        # A fact is said (`models.said`): the default is there for a caller in Python, and a screen that leaves it out does not pass the type checker.
        return f"{name}{'' if stored or s.get(FACT) or key in owner.get('required', []) else '?'}: {self.type_of(s)};"

    def _lines_of(self, s: dict[str, Any]) -> list[str]:
        """A model's fields; a stored row's (`models.answers.StoredRow`) are its table's columns first, then what the route adds or says more about. A column is on
        every row whatever the model's default says, which is there for the tests' own rows."""
        said = s.get("properties", {})
        stored = self.columns(s["x-table"]) if "x-table" in s else {}
        only = s.get("x-only") or list(stored)
        unknown = [c for c in only if c not in stored]
        if unknown:
            raise SystemExit(f"{s['title']}: {s['x-table']} has no column {', '.join(unknown)}")
        return [f"{c}: {stored[c]};" for c in only if c not in said] + [self.field(k, v, s, stored=k in stored) for k, v in said.items()]

    def write_what_was_asked_for(self) -> None:
        """Every named type something asked for and has not been written, and what those ask for in turn."""
        for name in self.wanted:            # it grows as each is written
            if name in self.written:
                continue
            s = self.schemas[name]
            if s.get("type") == "object" and "enum" not in s:
                # A `type` and not an `interface`: one can be handed to what reads it by key (`Record<string, number>`), the other cannot.
                self.written[name] = f"export type {name} = {{\n" + "".join(f"  {line}\n" for line in self._lines_of(s)) + "};"
            else:
                self.written[name] = f"export type {name} = {self.type_of(s)};"


def _bodies(document: dict[str, Any], w: _Writer) -> dict[str, str]:
    out = {}
    for path, methods in document["paths"].items():
        for method, operation in methods.items():
            body = operation.get("requestBody") or {}
            taken = (body.get("content") or {}).get("application/json")
            if taken:
                out[f"{method.upper()} {path}"] = w.type_of(taken["schema"]) + ("" if body.get("required") else " | undefined")
    return out


def _said(document: dict[str, Any], w: _Writer) -> dict[str, str]:
    """What each route that says so answers: the `data` of its envelope (`models.answers.answers`)."""
    out = {}
    for path, methods in document["paths"].items():
        for method, operation in methods.items():
            given = (((operation.get("responses") or {}).get("200") or {}).get("content") or {}).get("application/json") or {}
            envelope = w.schemas.get(_name((given.get("schema") or {}).get("$ref", "")))
            if envelope and envelope["title"].startswith("Answered["):
                out[f"{method.upper()} {path}"] = w.type_of(envelope["properties"]["data"])
    return out


def _map(name: str, entries: dict[str, str]) -> str:
    return f"export interface {name} {{\n" + "".join(f"  {json.dumps(route)}: {entries[route]};\n" for route in sorted(entries)) + "}\n"


def render(document: dict[str, Any], columns: Columns = columns_of) -> str:
    """The whole file, from an OpenAPI document."""
    w = _Writer((document.get("components") or {}).get("schemas") or {}, columns)
    bodies = _bodies(document, w)
    w.write_what_was_asked_for()
    w.free = "Record<string, unknown>"
    said = _said(document, w)
    w.write_what_was_asked_for()
    return HEADER + "\n".join(w.written[name] for name in sorted(w.written)) + "\n\n" + _map("RouteBodies", bodies) + "\n" + _map("RouteAnswers", said)


def main() -> None:
    from main import app
    text = render(app.openapi())
    TARGET.write_text(text, encoding="utf-8")
    print(f"{TARGET.name}: {text.count(chr(10))} lines")


if __name__ == "__main__":
    main()
