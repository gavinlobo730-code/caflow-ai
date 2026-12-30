"""Whoever reads the lines of ONE document to show, print or send them asks for them in the order they were typed (POST-A-801).

The database records that order as each line is written (migration 884); it is worth nothing to a reader that does not ask. The rule is over every
read, in the routers and the services, that takes every column of one document's lines: those are the reads a person or a portal sees. A read that
names its columns is adding something up, and an order means nothing to a sum.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
#: lines table -> the column that names its document
LINES = {"client_sales_invoice_lines": "sales_invoice_id", "purchase_bill_lines": "bill_id", "credit_note_lines": "credit_note_id",
         "debit_note_lines": "debit_note_id", "sales_debit_note_lines": "debit_note_id", "purchase_credit_note_lines": "credit_note_id"}
#: Reads that put the lines in order themselves, or for which there is no order to keep.
NOT_ASKED = {
    "services/draft_document_lines.py": "`_in_document_order` sorts what these give back, because the lines a save replaced arrive in no order",
    "services/note_kinds.py": "read in `id` pages: `lines_of` sorts what they give back, and the journal, the other reader, adds them up",
    "services/draft_integrity_service.py": "the lines are added up and compared with the header, never shown",
}


def _calls(node: ast.AST) -> list[tuple[str, list]]:
    """The chain `db.table(…).select(…).eq(…)…` as [(method, arguments)], first call first."""
    chain = []
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        chain.append((node.func.attr, [a.value if isinstance(a, ast.Constant) else None for a in node.args]))
        node = node.func.value
    return chain[::-1]


def unordered_reads(source: str) -> list[tuple[int, str]]:
    found, inner = [], set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or id(node) in inner:
            continue
        inner.update(id(n) for n in ast.walk(node) if n is not node and isinstance(n, ast.Call) and _calls(n) and _calls(n) == _calls(node)[:len(_calls(n))])
        calls = _calls(node)
        table = next((args[0] for name, args in calls if name == "table" and args), None)
        if table in LINES and ("select", ["*"]) in calls and any(name == "eq" and args[:1] == [LINES[table]] for name, args in calls):
            if ("order", ["sort_order"]) not in [(name, args[:1]) for name, args in calls]:
                found.append((node.lineno, table))
    return found


def test_every_read_of_one_documents_lines_asks_for_their_order():
    wrong = {}
    for folder in ("routers", "services", "jobs"):
        for path in sorted((API / folder).rglob("*.py")):
            reads = unordered_reads(path.read_text())
            if reads:
                wrong[str(path.relative_to(API))] = reads
    assert set(NOT_ASKED) <= set(wrong), f"no longer needs its exception: {set(NOT_ASKED) - set(wrong)}"
    assert not (rest := {k: v for k, v in wrong.items() if k not in NOT_ASKED}), rest


@pytest.mark.parametrize("read,found", [
    ('x = db.table("credit_note_lines").select("*").eq("credit_note_id", cn_id).execute().data', 1),
    ('x = db.table("credit_note_lines").select("*").eq("credit_note_id", cn_id).order("sort_order").execute().data', 0),
    ('x = db.table("credit_note_lines").select("*").eq("credit_note_id", cn_id).order("id").execute().data', 1),
    ('x = db.table("credit_note_lines").select("taxable_amount_paise").eq("credit_note_id", cn_id).execute().data', 0),
    ('x = db.table("credit_note_lines").delete().eq("credit_note_id", cn_id).execute()', 0),
])
def test_the_reader_of_the_rule_sees_each_spelling(read, found):
    assert len(unordered_reads(read)) == found


def test_a_self_invoice_lists_its_bills_lines_in_the_bills_order(monkeypatch):
    from services import rcm_document_service as service
    monkeypatch.setattr(service, "fetch_all", lambda *_a, **_k: [{"id": "a", "sort_order": 3}, {"id": "b", "sort_order": 1}, {"id": "c", "sort_order": 2}])
    assert [ln["id"] for ln in service._bill_lines(None, "F1", "B1")] == ["b", "c", "a"]
