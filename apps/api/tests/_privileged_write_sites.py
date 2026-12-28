"""The census and the rules every "these tables are written with the privileged client" guard asks (POST-A-008's tranches).

`test_the_tds_register_..._privileged_client.py` (POST-A-443) wrote these for its four tables; a tranche of the tables a signed-in session
can write that the access matrix does not observe asks the same three questions of its own group, so they live here with the group as an
argument: every write to one of the tables starts from a privileged expression (the payroll guard's judgement, imported, not copied);
every update and delete names the firm and the client; and the count of write sites is today's, so the rule cannot go vacuous.
"""
from __future__ import annotations

import ast
import re

from tests import _table_uses as tu
from tests.test_a_payroll_bank_or_document_table_is_queried_with_the_privileged_client import (
    _Scope, _chain_receiver, _enclosing_function, is_privileged, privileged_names)

WRITE_VERBS = frozenset({"insert", "update", "upsert", "delete"})


def _table_call_of(verb_call: ast.Call, tables: frozenset) -> ast.Call | None:
    if not (isinstance(verb_call.func, ast.Attribute) and verb_call.func.attr in WRITE_VERBS):
        return None
    recv = verb_call.func.value
    if (isinstance(recv, ast.Call) and isinstance(recv.func, ast.Attribute) and recv.func.attr == "table" and recv.args
            and isinstance(recv.args[0], ast.Constant) and recv.args[0].value in tables):
        return recv
    return None


def write_sites(source: str, tables: frozenset) -> list[tuple[str, str, int, bool, str]]:
    """(table, enclosing function, line, privileged?, receiver) for every write to one of `tables` in `source`."""
    tree = ast.parse(source)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    names = privileged_names(tree)
    scope = _Scope(tree, parents)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        table_call = _table_call_of(node, tables)
        if table_call is None:
            continue
        fn = _enclosing_function(node, parents)
        recv = _chain_receiver(table_call)
        out.append((table_call.args[0].value, fn.name if fn else "<module>", node.lineno, is_privileged(recv, names, scope, node),
                    ast.unparse(recv)[:60]))
    return out


def _outer_chain(node: ast.AST, parents: dict) -> ast.AST:
    while True:
        parent = parents.get(node)
        if isinstance(parent, ast.Attribute) and isinstance(parents.get(parent), ast.Call) and parents[parent].func is parent:
            node = parents[parent]
            continue
        return node


def _names(chain: str, column: str) -> bool:
    return re.search(r"\.eq\(\s*['\"]" + column + r"['\"]", chain) is not None


def _names_its_client(chain: str, outer: ast.AST, parents: dict) -> bool:
    """`.eq("client_id", …)`; `.is_("client_id", "null")`, which scopes a row with no client as exactly; or the whole statement handed to
    `core.authz.of_client(statement, client)`, which writes one or the other for a table that holds both kinds of row."""
    if _names(chain, "client_id") or re.search(r"\.is_\(\s*['\"]client_id['\"]", chain):
        return True
    up = parents.get(outer)
    return isinstance(up, ast.Call) and isinstance(up.func, ast.Name) and up.func.id == "of_client" and up.args and up.args[0] is outer and len(up.args) == 2


def unscoped_updates_and_deletes(source: str, tables: frozenset, needs: tuple[str, ...] = ("firm_id", "client_id")) -> list[str]:
    """Every `.update(` or `.delete(` on one of `tables` whose chain does not name every column of `needs`: the firm and the client, unless a
    group of tables that carry no client of their own says what stands in for it."""
    tree = ast.parse(source)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        tc = _table_call_of(node, tables)
        if tc is None or node.func.attr not in {"update", "delete"}:
            continue
        outer = _outer_chain(node, parents)
        chain = ast.unparse(outer)
        if not all(_names_its_client(chain, outer, parents) if n == "client_id" else _names(chain, n) for n in needs):
            out.append(f"{tc.args[0].value} at line {node.lineno}")
    return out


def runtime_sources():
    for rel, text in tu.sources():
        if not rel.startswith(("scripts/", "tests/")):
            yield rel, text


def unprivileged_writes(tables: frozenset) -> list[str]:
    bad = []
    for rel, text in runtime_sources():
        if not any(t in text for t in tables):
            continue
        bad += [f"{rel}:{line} {fn}(): a write to {table} on {recv}" for table, fn, line, ok, recv in write_sites(text, tables) if not ok]
    return bad


def unscoped(tables: frozenset, needs: tuple[str, ...] = ("firm_id", "client_id")) -> list[str]:
    bad = []
    for rel, text in runtime_sources():
        if any(t in text for t in tables):
            bad += [f"{rel}: {hit}" for hit in unscoped_updates_and_deletes(text, tables, needs)]
    return bad


def census(tables: frozenset) -> dict[str, int]:
    found = {t: 0 for t in tables}
    for _rel, text in runtime_sources():
        if any(t in text for t in tables):
            for table, *_rest in write_sites(text, tables):
                found[table] += 1
    return found


def reached_through_a_constant(tables: frozenset) -> list[str]:
    """Every `.table(NAME)` where `NAME` is a module constant bound to one of `tables`. The census and the two rules read a table named
    in the call, so a write through a constant (`db.table(LOANS_TABLE)`) is invisible to them; a group that asks this is one whose
    every writer the census can see."""
    hidden = []
    for rel, text in runtime_sources():
        if not any(t in text for t in tables):
            continue
        tree = ast.parse(text)
        constants = {n.targets[0].id for n in ast.walk(tree)
                     if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                     and isinstance(n.value, ast.Constant) and n.value.value in tables}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "table" and node.args
                    and isinstance(node.args[0], ast.Name) and node.args[0].id in constants):
                hidden.append(f"{rel}:{node.lineno} .table({node.args[0].id})")
    return hidden
