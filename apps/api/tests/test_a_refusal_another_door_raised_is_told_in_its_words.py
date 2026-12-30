"""A refusal one part of the product raised and another writes down is told in the refusal's own words (POST-A-033).

An `HTTPException`'s `detail` is a sentence, or an object that holds one under `message` with what a screen acts on beside it. `str(refused.detail)` printed that object
whole into a list of what was left out of a Tally import, a run's history or a supplier's bill, because most refusals are plain sentences and the few that are not look the
same in the code. `core.exceptions.refusal_sentence` reads both, and nothing turns a `detail` into text any other way.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

from core.exceptions import failure_sentence, refusal_sentence

API = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("detail, said", [
    ("The year is closed.", "The year is closed."),
    ({"message": "The year is closed.", "code": "closed"}, "The year is closed."),
    ({"message": "Two things are wrong.", "problems": ["No date.", "No rate."]}, "Two things are wrong. No date. No rate."),
    ({"code": "no_words"}, "This was refused."),
])
def test_a_refusal_is_its_sentence(detail, said):
    assert refusal_sentence(HTTPException(422, detail)) == said
    assert failure_sentence(HTTPException(422, detail), action="make this") == said


def test_only_ten_problems_follow_the_sentence():
    assert refusal_sentence(HTTPException(422, {"message": "Many.", "problems": [f"P{i}." for i in range(30)]})).endswith("P9.")


def test_a_failure_nobody_anticipated_is_not_shown_as_the_program_wrote_it():
    said = failure_sentence(KeyError("txn_currency"), action="make this draft")
    assert said.startswith("Could not make this draft") and "KeyError" not in said


def _printed_whole(tree: ast.AST) -> list[int]:
    """The lines that turn a caught refusal's `detail` into text: `str(x.detail)`, or `{x.detail}` in an f-string. Looking for words IN it is not saying it."""
    looked_in = {id(side) for n in ast.walk(tree) if isinstance(n, ast.Compare) for side in (n.left, *n.comparators)}
    of_detail = lambda n: isinstance(n, ast.Attribute) and n.attr == "detail" and isinstance(n.value, ast.Name)    # noqa: E731
    return sorted({n.lineno for n in ast.walk(tree) if id(n) not in looked_in and (
        (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "str" and len(n.args) == 1 and of_detail(n.args[0]))
        or (isinstance(n, ast.FormattedValue) and of_detail(n.value)))})


def test_no_module_turns_a_refusals_detail_into_text_itself():
    found = []
    files = [p for folder in ("routers", "services", "domain", "jobs", "repositories") for p in sorted((API / folder).rglob("*.py"))]
    assert len(files) > 700, "the scan has gone blind"
    for path in files:
        found += [f"{path.relative_to(API)}:{line}" for line in _printed_whole(ast.parse(path.read_text(encoding="utf-8")))]
    assert not found, f"Say a refusal with core.exceptions.refusal_sentence: its detail may be an object that holds the sentence under `message`. {found}"


def test_the_scan_sees_both_ways_of_printing_it_and_not_a_look_inside():
    tree = ast.parse('a = str(why.detail)\nb = f"Left: {why.detail}"\nif "reversed" in str(why.detail):\n    c = 1\nd = why.detail\n')
    assert _printed_whole(tree) == [1, 2]
