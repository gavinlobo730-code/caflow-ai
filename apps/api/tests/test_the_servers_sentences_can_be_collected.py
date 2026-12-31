"""The sentences the server writes for a person can be collected into one file (POST-B-282, the owner, 30-11-2026: prepare only, translate nothing).

A screen's own wording is held by `apps/web/scripts/every-screens-wording-can-be-collected-and-said-in-another-language.test.ts`. This is the server's half: a refusal, a
note under a figure, a caption. What is held is that a sentence is read whole with its values as named gaps, and that what a program reads is not mistaken for one.
"""
from __future__ import annotations

import pytest

from scripts import collect_wording as words


def _said(source: str) -> list[str]:
    return list(words.sentences_of(source))


def test_a_sentence_is_read_whole_with_a_named_gap_for_each_value():
    assert _said('raise HTTPException(404, detail=f"{client.name} has no employee on {row[\'pay_date\']}.")') == ["{name} has no employee on {pay_date}."]
    assert _said('x = "It is closed. " + why(lock) + " Reopen it first."') == ["It is closed. {lock} Reopen it first."]
    assert _said('x = ("Two lines "\n     "of one sentence.")') == ["Two lines of one sentence."]
    assert _said('x = f"{a.total} of {b.total}"') == ["{total} of {total2}"], "two values never share a gap"


@pytest.mark.parametrize("source", [
    'def f():\n    """Say what this does."""\n    return 1',
    'db.table("clients").select("id, client_name, gstin")',
    '_logger.warning("could not read the row for %s", client_id)',
    'if row["status"] == "in progress": pass',
    '_COLUMNS = "id, firm_id, name"',
    'q.or_(f"client_id.eq.{c},client_id.is.null")',
    'headers={"Content-Type": "application/json; charset=utf-8"}',
    'x = {"kind": "two words"}',
    'x = "one"',
    'y = "SELECT id FROM clients"',
])
def test_what_a_program_reads_is_not_a_sentence(source):
    assert _said(source) == []


def test_the_whole_server_is_read_and_a_sentence_carries_the_modules_it_stands_in():
    found = words.catalogue()
    assert len(found) > 14_000, f"only {len(found)} sentences were read: the reader has stopped seeing something"
    assert not any(k != " ".join(k.split()) for k in found), "a sentence is kept on one line"
    assert all(v and all((words.API / m).is_file() for m in v) for v in found.values())
    assert not any(m.startswith(("tests/", "domain/demo/")) for v in found.values() for m in v)
