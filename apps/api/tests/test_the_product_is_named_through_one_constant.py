"""A text a person reads that the server writes names the product through `core.brand`, never spelled out (POST-A-508).

WHAT WAS WRONG (19-11-2026, the owner, from a screenshot that still said "Caflow"): the product's name was typed by hand in about 350 places,
112 of them on the server, and no one place held it, so a rename would have been a sweep and one missed sentence reads as a different
company's product. `core.brand.PRODUCT_NAME` and `AI_NAME` now hold it, and every string a mail, a PDF, a screen sentence or a prompt is
built from reads them.

THE RULE, not a list of files: no string the server's code builds (a literal or an f-string's literal part) spells the product's name, outside
`core/brand.py`, across the server's code and scripts and the repository's PDF tool. Docstrings are not read by a person and are left alone;
comments are not strings. Tests are not product text. The lower-case
`practicesync` of a host name is an identifier, not the name, and is not matched.
"""
from __future__ import annotations

import ast
from pathlib import Path

from core.brand import AI_NAME, PRODUCT_NAME

API = Path(__file__).resolve().parent.parent
SKIP = {"tests", "migrations", "__pycache__", ".venv", "venv", ".hypothesis"}
#: Outside apps/api, a tool that prints the name on a document a person reads (the owner's PDFs).
EXTRA = [API.parents[1] / "scripts" / "docs" / "md_to_pdf.py"]
BRAND = API / "core" / "brand.py"


def _source_files() -> list[Path]:
    out = []
    for p in API.rglob("*.py"):
        if any(part in SKIP for part in p.relative_to(API).parts):
            continue
        if p != BRAND:
            out.append(p)
    return out + [p for p in EXTRA if p.exists()]


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def spelled_out(src: str) -> list[int]:
    """The line of every string constant (a literal, or a literal part of an f-string) that spells the name, docstrings excepted."""
    tree = ast.parse(src)
    docs = _docstring_nodes(tree)
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and PRODUCT_NAME in node.value
    )


def test_the_detector_reads_strings_and_leaves_docstrings_comments_and_hosts():
    assert spelled_out('x = "Welcome to PracticeSync"\n') == [1]
    assert spelled_out('x = f"Ask PracticeSync AI about {q}"\n') == [1]
    assert spelled_out('"""PracticeSync module."""\n# PracticeSync comment\nx = 1\n') == []
    assert spelled_out('def f():\n    """PracticeSync does this."""\n    return 1\n') == []
    assert spelled_out('HOST = "https://practicesync-api.onrender.com"\n') == [], "a host name is an identifier"
    assert spelled_out('from core.brand import PRODUCT_NAME\nx = f"Welcome to {PRODUCT_NAME}"\n') == []


def test_the_constants_hold_the_name():
    assert PRODUCT_NAME == "PracticeSync"
    assert AI_NAME == f"{PRODUCT_NAME} AI"


def test_the_server_is_scanned_and_reads_the_constant_so_the_rule_is_not_vacuous():
    files = _source_files()
    assert len(files) > 500, f"only {len(files)} server source files were scanned"
    readers = [p for p in files if "from core.brand import" in p.read_text(encoding="utf-8")]
    assert len(readers) >= 30, f"only {len(readers)} modules read core.brand"


def test_no_string_the_server_builds_spells_the_products_name():
    found = []
    for p in _source_files():
        lines = spelled_out(p.read_text(encoding="utf-8"))
        if lines:
            found.append(f"{p}: lines {lines}")
    assert not found, (
        "a string a person reads spells the product's name; read core.brand.PRODUCT_NAME (or AI_NAME) instead:\n  " + "\n  ".join(found)
    )


def test_the_reader_the_sentence_guards_use_puts_the_name_back():
    """`core.brand.as_read` is what lets a guard that checks a sentence keep reading the sentence a person sees (scripts/brandSource.ts is its twin)."""
    from core.brand import as_read

    assert as_read("<Page title={AI_NAME} />") == '<Page title="PracticeSync AI" />'
    assert as_read("<Chat label={`Your question for ${AI_NAME}`} />") == '<Chat label="Your question for PracticeSync AI" />'
    assert as_read("  validated: `Passed ${PRODUCT_NAME} check`,") == '  validated: "Passed PracticeSync check",'
    assert as_read("<p>{PRODUCT_NAME} does not auto-submit</p>") == "<p>PracticeSync does not auto-submit</p>"
    assert as_read('detail = f"{AI_NAME} is not configured on this server"') == 'detail = f"PracticeSync AI is not configured on this server"'
    assert as_read("  title: AI_NAME,") == '  title: "PracticeSync AI",'
    assert as_read("from core.brand import AI_NAME") == "from core.brand import AI_NAME", "an import stays"
