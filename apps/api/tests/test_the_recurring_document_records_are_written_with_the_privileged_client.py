"""The recurring-document records are WRITTEN with the privileged client, and the source says so at the write (POST-A-008, the
recurring-document-records tranche, part 1 of 2).

THE PREMISE
    `recurring_invoice_template_lines` and `recurring_purchase_bill_template_lines` (the lines a recurring invoice or bill is generated
    from), and `recurring_invoice_runs`, `recurring_journal_runs` and `recurring_purchase_bill_runs` (that an occurrence was generated,
    and what it made) are granted to the signed-in role with INSERT, UPDATE and DELETE (read from production on 25-12-2026). The three
    template tables themselves were closed by migration 562; their lines and their run histories were not. The run tables' policies
    ask the firm and that the template is visible, and no permission at all, so a member with no accounting write could delete the run
    row that stops an occurrence being generated twice, or write one so that an occurrence is never generated, with a hand-made
    request under their own sign-in. The browser writes none of the five. Found by POST-A-008's list of the tables a signed-in session
    reaches outside the access matrix.

    A later migration takes the signed-in write away. THIS is the half that ships first: every write to the five is made with the
    privileged client now, which carries no row security, so what the policies did is the route's to assert, and it does: every
    route that reaches these writers asks `rbac("accounting", "write")`, the pair the lines' own write-tier policy asked, and the
    template is read under the firm first. The one other caller is the scheduler's own sweep, which is the server.
      * a template line carries no firm and no client: it is its template's. A delete is keyed on the template, and the function has
        read that template under the firm (`get_template(firm_id, template_id, ...)`) before it deletes a line;
      * a run row is only ever inserted or upserted, with its firm and its template in the payload.

WHAT IS NOT IN THIS GROUP, ON PURPOSE
    `billing_schedules` is the sixth recurring table on the list and its three writers are NOT moved here. Its policy asks that the
    member IS A PARTNER by role; the routes ask `rbac("billing", ...)`, which a Partner's tick can open for someone who is not one. With
    the caller's client the policy decides; with the privileged client the tick would. Which of the two is right is a question about who
    may do what, not about which client writes, so it is a ledger line of its own (POST-A-879) and the table waits for the answer.

The census and the writer rule are `tests/_privileged_write_sites.py`'s, shared with the other tranches.
"""
from __future__ import annotations

import ast

from tests import _privileged_write_sites as pw

LINES = frozenset({"recurring_invoice_template_lines", "recurring_purchase_bill_template_lines"})
RUNS = frozenset({"recurring_invoice_runs", "recurring_journal_runs", "recurring_purchase_bill_runs"})
TABLES = LINES | RUNS

#: How many write sites each table has today. A change that adds or removes one updates this.
WRITE_SITES = {"recurring_invoice_template_lines": 3, "recurring_purchase_bill_template_lines": 2,
               "recurring_invoice_runs": 1, "recurring_journal_runs": 1, "recurring_purchase_bill_runs": 1}

PARENT_READ = "get_template(firm_id, template_id"


def test_every_write_to_the_recurring_document_records_starts_at_the_privileged_client():
    bad = pw.unprivileged_writes(TABLES)
    assert not bad, ("A write to a recurring-document record is made with the caller's own client: the migration that follows takes that "
                     "client's write grant away. Make it with `privileged_for(db)`:\n  " + "\n  ".join(bad))


def _line_changes(source: str) -> list[tuple[str, int, str, str]]:
    """(table, line, the whole chain, the enclosing function's source up to the chain) for every update or delete of a lines table."""
    tree = ast.parse(source)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        tc = pw._table_call_of(node, LINES)
        if tc is None or node.func.attr not in {"update", "delete"}:
            continue
        fn = pw._enclosing_function(node, parents)
        before = "\n".join(ast.unparse(stmt) for stmt in ast.walk(fn)
                           if isinstance(stmt, ast.stmt) and stmt is not fn and getattr(stmt, "end_lineno", 0) < node.lineno)
        out.append((tc.args[0].value, node.lineno, ast.unparse(pw._outer_chain(node, parents)), before))
    return out


def test_a_template_line_is_changed_only_under_a_template_read_under_the_firm():
    """The lines carry no firm and no client, so the shared scope rule has nothing to ask of them. What stands in for it: the statement
    is keyed on the template, and the same function has already read that template under the firm."""
    bad, seen = [], 0
    for rel, text in pw.runtime_sources():
        if not any(t in text for t in LINES):
            continue
        for table, line, chain, before in _line_changes(text):
            seen += 1
            if ".eq('template_id', template_id)" not in chain:
                bad.append(f"{rel}:{line} {table}: not keyed on the template: {chain[:120]}")
            if PARENT_READ not in before:
                bad.append(f"{rel}:{line} {table}: the function has not read the template under the firm before this")
    assert not bad, "\n  ".join(bad)
    assert seen == 2, f"{seen} changes of a template line were read; two delete-and-reinsert edits are what the tree has"


def test_a_run_row_is_only_inserted_and_carries_its_firm():
    seen = 0
    for rel, text in pw.runtime_sources():
        if not any(t in text for t in RUNS):
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or pw._table_call_of(node, RUNS) is None:
                continue
            seen += 1
            assert node.func.attr in {"insert", "upsert"}, f"{rel}:{node.lineno}: a run row is {node.func.attr}d"
            payload = node.args[0]
            if isinstance(payload, ast.Name):       # `rec`, built a few lines above as a dict literal in the same function
                fn = next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.lineno <= node.lineno <= f.end_lineno)
                payload = next(a.value for a in ast.walk(fn) if isinstance(a, ast.Assign) and len(a.targets) == 1
                               and isinstance(a.targets[0], ast.Name) and a.targets[0].id == payload.id)
            assert isinstance(payload, ast.Dict), f"{rel}:{node.lineno}: the run row is not a dict the rule can read"
            keys = {k.value for k in payload.keys if isinstance(k, ast.Constant)}
            assert {"firm_id", "template_id"} <= keys, f"{rel}:{node.lineno}: the run row does not carry its firm and its template: {sorted(keys)}"
    assert seen == 3


def test_the_census_finds_the_writes_there_are():
    found = pw.census(TABLES)
    assert found == WRITE_SITES, f"the writers changed: {found} (expected {WRITE_SITES}); update WRITE_SITES and read the new writer against the rule"


def test_no_table_of_the_group_is_named_through_a_constant():
    hidden = pw.reached_through_a_constant(TABLES)
    assert hidden == [], f"a table of the group is reached through a constant the census cannot read: {hidden}"


def test_the_rules_can_fail():
    src = ('def f(db, firm_id, template_id):\n'
           '    db.table("recurring_invoice_template_lines").delete().eq("id", 1).execute()\n'
           'def g(db, firm_id, template_id):\n'
           '    existing = get_template(firm_id, template_id, db=db)\n'
           '    privileged_for(db).table("recurring_invoice_template_lines").delete().eq("template_id", template_id).execute()\n')
    assert [ok for *_x, ok, _r in pw.write_sites(src, LINES)] == [False, True]
    changes = _line_changes(src)
    assert [(".eq('template_id', template_id)" in chain, PARENT_READ in before) for _t, _l, chain, before in changes] == [(False, False), (True, True)]
