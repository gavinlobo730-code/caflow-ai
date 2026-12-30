"""
Reading the Income Tax Department's ITR JSON schemas.

The schemas live in `schemas/` and are the Department's own documents, committed
verbatim (see that directory's README). This module does two things and nothing
else: it loads one, and it resolves a dotted field path against it.

It exists so the field mapping in itr_json.py can be CHECKED rather than
believed. Every path in that mapping is verified by
tests/test_itr_schema_paths.py against the committed schema — the path must
exist, and it must be an integer field. A mapping that drifts from the schema
fails the suite instead of producing a file the portal rejects.

THREE ASSESSMENT YEARS ARE HELD. A belated, revised or updated return is filed on
the form of its OWN year, and the Department publishes a schema per form per year,
so every reader says which year it is asking about and a year that is not held is
refused (`SchemaUnavailable`) rather than answered from another year's file.

No network. The schema is a file in the repo; it is never fetched at runtime,
so what the mapping was written against and what the code reads are the same
bytes.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from domain.income_tax.act_2025 import return_year

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"

#: The newest year held, and what a caller that names no year is answered for.
LATEST_ASSESSMENT_YEAR = "2026-27"

# Which committed file backs each form, for each assessment year. The file name
# carries the Department's own version suffix; changing a file means changing
# this line, which is the point — the pairing is explicit rather than a glob
# that would silently pick up a different revision.
SCHEMA_FILES_BY_YEAR: dict[str, dict[str, str]] = {
    "2026-27": {
        "ITR-1": "ITR1_2026_Main_V1.1.json",
        "ITR-2": "ITR2_2026_Main_V1.2.json",
        "ITR-3": "ITR3_2026_Main_V1.1.json",
        "ITR-4": "ITR4_2026_Main_V1.1.json",
        "ITR-5": "ITR5_2026_Main_V1.1.json",
        "ITR-6": "ITR6_2026_Main_V1.0.json",
        "ITR-7": "ITR7_2026_Main_V0.1.json",
    },
    "2025-26": {
        "ITR-1": "ITR1_2025_Main_V1.3.json",
        "ITR-2": "ITR2_2025_Main_V1.3.json",
        "ITR-3": "ITR3_2025_Main_V1.4.json",
        "ITR-4": "ITR4_2025_Main_V1.4.json",
        "ITR-5": "ITR5_2025_Main_V1.3.json",
        "ITR-6": "ITR6_2025_Main_V1.4.json",
        "ITR-7": "ITR7_2025_Main_V1.2.json",
    },
    "2024-25": {
        "ITR-1": "ITR1_2024_Main_V1.4.json",
        "ITR-2": "ITR2_2024_Main_V1.5.json",
        "ITR-3": "ITR3_2024_Main_V1.4.json",
        "ITR-4": "ITR4_2024_Main_V1.4.json",
        "ITR-5": "ITR5_2024_Main_V1.3.json",
        "ITR-6": "ITR6_2024_Main_V1.3.json",
        "ITR-7": "ITR7_2024_Main_V1.4.json",
    },
}

#: The newest year's seven.
SCHEMA_FILES: dict[str, str] = SCHEMA_FILES_BY_YEAR[LATEST_ASSESSMENT_YEAR]


def held_or_latest(assessment_year: str) -> str:
    """The year itself where its schemas are held, else the newest held: for a layout that says it is not confirmed for that year."""
    return assessment_year if assessment_year in SCHEMA_FILES_BY_YEAR else LATEST_ASSESSMENT_YEAR


class SchemaUnavailable(RuntimeError):
    """The committed schema for a form is missing or unreadable."""


@lru_cache(maxsize=None)
def load_schema(form: str, assessment_year: str = LATEST_ASSESSMENT_YEAR) -> dict:
    name = SCHEMA_FILES_BY_YEAR.get(assessment_year, {}).get(form)
    if not name:
        raise SchemaUnavailable(f"No schema is recorded for {form}, {return_year(assessment_year)}.")
    path = SCHEMA_DIR / name
    if not path.exists():
        raise SchemaUnavailable(f"{name} is missing from {SCHEMA_DIR}.")
    return json.loads(path.read_text(encoding="utf-8"))


def _definitions(schema: dict) -> dict:
    return schema.get("definitions") or {}


def resolve(form: str, dotted_path: str, assessment_year: str = LATEST_ASSESSMENT_YEAR) -> Optional[dict]:
    """Walk a dotted path through a schema, following $refs, and return the leaf.

    Returns the leaf's schema node, or None when any step does not exist. The
    caller decides what a missing path means; this reports, it does not judge.

    The first segment is the root property ("ITR"); the rest are properties of
    whatever each step resolves to. A segment ending "[]" is one ROW of a list
    ("PropertyDetails[]"), so a path says for itself that the box repeats.
    """
    schema = load_schema(form, assessment_year)
    defs = _definitions(schema)
    node: Any = schema

    for segment in dotted_path.split("."):
        props = (node or {}).get("properties") or {}
        node = _followed(props.get(segment.removesuffix("[]")), defs)
        if node is not None and segment.endswith("[]"):
            node = _followed(node.get("items"), defs)
        if node is None:
            return None
    return node


def _followed(node: Optional[dict], defs: dict) -> Optional[dict]:
    """The node itself, or the definition it points at."""
    ref = (node or {}).get("$ref")
    return defs.get(ref.split("/")[-1]) if ref else node


def is_integer_field(form: str, dotted_path: str, assessment_year: str = LATEST_ASSESSMENT_YEAR) -> bool:
    """True when the path exists AND names a monetary integer field.

    Every amount in these schemas is `"type": "integer"` in whole rupees — never
    paise, never a decimal. A path that resolves to an object is a container,
    not somewhere a figure can be written, and treating one as a leaf is the
    mistake that puts a value in the wrong place.
    """
    leaf = resolve(form, dotted_path, assessment_year)
    return leaf is not None and leaf.get("type") == "integer"
