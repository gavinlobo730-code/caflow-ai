"""Every call the server makes to a database function hands over the firm, or is on a reviewed list with a reason that is checked.

WHAT WAS WRONG (POST-A-019, the part "not covered at all")
    The firm-scope guard reads every `.table(...)` chain and none of the `.rpc(...)` calls: 64 calls to about 60 database functions,
    many of them made through the privileged client, which no row security limits. Whether each named the caller's firm was never
    asked. A new function called without its firm, or with a firm argument fed from somewhere other than the caller, would pass.

THE RULE
    A call passes when its arguments carry the firm, in one of the shapes the code uses:
      * a top-level argument whose name says firm (`p_firm_id`, `p_firm`) with a value that is the caller's firm (an expression that
        names `firm`, never a constant or None);
      * a top-level argument that is a dict the same function built with a `firm_id` key of that kind (the tax declaration);
      * the arguments are a dict the same function built with such a key (`params = {"p_firm_id": firm_id}`);
      * the arguments are the function's own `**kwargs`, and every call of that function in its file passes a keyword that says firm;
      * the arguments are built by a function of the same module that is handed the firm and returns a dict with a firm key.
    A client's own `rpc` method that forwards its caller's call is not itself a call (the caller's is the one judged).
    Anything else is on `tests/fixtures/rpc_without_a_firm.txt`, exact both ways, under one of three reasons, each checked:
      * `no-tenant`: the function's latest definition takes no firm or client and nobody signed in may run it (the scheduler's and the
        mail queue's claims, the schema guard's reads, the audit probe);
      * `catalogue`: the function reads only the database's own catalogue (`information_schema`, `pg_*`), never a table of `public`
        (the schema guard's two reads, which a signed-in session may run);
      * `database-asks-the-caller`: the function's latest definition calls `public.assert_caller_acts_for` (migration 486), so the
        database refuses a firm and client the caller may not act for, whoever sends it;
      * `payload-of-the-caller`: the argument is a parameter of the enclosing function, so the firm is its callers' to supply; the note
        names them.

WHAT IT DOES NOT DO
    It does not follow a firm value back to the request (that `firm_id` is the signed-in person's firm is the route's business, as it
    is for every `.eq("firm_id", firm_id)` the table guard counts). A function name that is not a literal is counted and must be none.
"""
from __future__ import annotations

import ast
import functools
import re
from pathlib import Path

import pytest
from core.migration_files import in_order

API = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "rpc_without_a_firm.txt"
SERVER_DIRS = ("routers", "services", "domain", "repositories", "core", "middleware", "jobs")
REASONS = ("no-tenant", "catalogue", "database-asks-the-caller", "payload-of-the-caller")


def _server_files():
    for d in SERVER_DIRS:
        yield from sorted((API / d).rglob("*.py"))


def _parents(tree):
    out = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            out[c] = n
    return out


def _enclosing(node, parents):
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur
    return None


def _names_a_firm(expr) -> bool:
    if expr is None or isinstance(expr, ast.Constant):
        return False
    return "firm" in ast.unparse(expr).lower()


def _dict_has_firm(d: ast.Dict, key_word: str = "firm") -> bool:
    return any(isinstance(k, ast.Constant) and isinstance(k.value, str) and key_word in k.value.lower() and _names_a_firm(v)
               for k, v in zip(d.keys, d.values, strict=True))


def _bound_dict(name: str, fn) -> ast.Dict | None:
    for n in ast.walk(fn) if fn is not None else ():
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Dict):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                return n.value
    return None


@functools.lru_cache(maxsize=1)
def _calls() -> tuple:
    return tuple(_scan())


def calls() -> list[dict]:
    return list(_calls())


def _scan() -> list[dict]:
    out = []
    for path in _server_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = _parents(tree)
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "rpc" and n.args):
                continue
            fn = _enclosing(n, parents)
            if fn is not None and fn.name == "rpc" and isinstance(n.args[0], ast.Name):
                continue        # a client's own `rpc` method forwarding its caller's call: the caller's call is the one judged
            name = n.args[0].value if isinstance(n.args[0], ast.Constant) else None
            args = n.args[1] if len(n.args) > 1 else None
            how = None
            if isinstance(args, ast.Dict):
                if _dict_has_firm(args):
                    how = "firm-by-name"
                elif any(isinstance(v, ast.Name) and (d := _bound_dict(v.id, fn)) is not None and _dict_has_firm(d, "firm_id")
                         for v in args.values):
                    how = "firm-in-payload"
            elif isinstance(args, ast.Call) and isinstance(args.func, ast.Name) and any(_names_a_firm(a) for a in args.args):
                builder = next((d for d in tree.body if isinstance(d, ast.FunctionDef) and d.name == args.func.id), None)
                if builder is not None and any(isinstance(r, ast.Return) and isinstance(r.value, ast.Dict) and _dict_has_firm(r.value)
                                               for r in ast.walk(builder)):
                    how = "firm-by-builder"
            elif isinstance(args, ast.Name) and fn is not None:
                bound = _bound_dict(args.id, fn)
                if bound is not None and _dict_has_firm(bound):
                    how = "firm-by-name"
                elif fn.args.kwarg is not None and fn.args.kwarg.arg == args.id:
                    callers = [c for c in ast.walk(tree) if isinstance(c, ast.Call)
                               and getattr(c.func, "attr", getattr(c.func, "id", None)) == fn.name]
                    if callers and all(any(k.arg and "firm" in k.arg and _names_a_firm(k.value) for k in c.keywords)
                                       for c in callers):
                        how = "kwargs-of-every-caller"
            out.append({"file": str(path.relative_to(API)), "function": fn.name if fn is not None else "<module>",
                        "rpc": name, "line": n.lineno, "how": how, "args": args, "fn": fn})
    return out


def listed() -> dict[tuple, dict]:
    out = {}
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            file, function, rpc, reason, note = (p.strip() for p in line.split("|", 4))
            out[(file, function, rpc)] = {"reason": reason, "note": note}
    return out


@functools.lru_cache(maxsize=1)
def _migrations() -> tuple[tuple[str, str], ...]:
    """(file name, text with line comments removed) for every forward migration, in order; read once."""
    return tuple((p.name, re.sub(r"--[^\n]*", "", p.read_text(encoding="utf-8", errors="ignore")))
                 for p in in_order(API / "migrations", rollbacks=True) if not p.name.endswith("_rollback.sql"))


def _latest_definition(fn_name: str) -> tuple[str, str] | None:
    """(migration file name, the text of the last CREATE of the function), or None."""
    pattern = re.compile(rf"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(?:public\.)?\"?{re.escape(fn_name)}\"?\s*\(", re.I)
    found = None
    for name, sql in _migrations():
        for m in pattern.finditer(sql):
            end = sql.find("$$;", m.end())
            end = sql.find("$$ ;", m.end()) if end < 0 else end
            found = (name, sql[m.start(): end if end > 0 else len(sql)])
    return found


def _signature(text: str) -> str:
    open_at = text.index("(")
    depth = 0
    for i in range(open_at, len(text)):
        depth += text[i] == "("
        depth -= text[i] == ")"
        if depth == 0:
            return text[open_at + 1:i]
    return text[open_at + 1:]


def test_a_function_named_by_a_variable_hands_over_its_firm():
    """A variable name cannot be checked against the migrations, so such a call must carry the firm itself (the period lock's two
    readers share one call that does)."""
    unreadable = [(c["file"], c["line"]) for c in calls() if c["rpc"] is None and c["how"] is None]
    assert not unreadable, f"a database function named by a variable hands over no firm; name it in a literal: {unreadable}"


def test_every_call_without_its_firm_is_on_the_list_and_nothing_else_is():
    have = {(c["file"], c["function"], c["rpc"]) for c in calls() if c["how"] is None}
    want = set(listed())
    assert not (have - want), ("a call to a database function hands over no firm. Pass the caller's firm as p_firm_id, or, if it "
                               f"truly has no tenant or the database asks the caller itself, add it to {FIXTURE.name}: "
                               f"{sorted(have - want)}")
    assert not (want - have), f"these lines no longer match a call without a firm: take them off {FIXTURE.name}: {sorted(want - have)}"


def test_every_listed_reason_is_still_true():
    problems = []
    by_key = {(c["file"], c["function"], c["rpc"]): c for c in calls()}
    for key, entry in listed().items():
        reason, call = entry["reason"], by_key.get(key)
        if reason not in REASONS:
            problems.append(f"{key}: unknown reason {reason!r}")
            continue
        if call is None:
            continue
        definition = _latest_definition(call["rpc"])
        if reason == "no-tenant":
            if definition is None:
                problems.append(f"{key}: no migration defines {call['rpc']}")
                continue
            sig = _signature(definition[1]).lower()
            if "firm" in sig or "client" in sig:
                problems.append(f"{key}: {call['rpc']} takes a firm or a client ({definition[0]}): it has a tenant")
            grants = "\n".join(sql for _name, sql in _migrations())
            if re.search(rf"GRANT\s+EXECUTE\s+ON\s+FUNCTION\s+(?:public\.)?{re.escape(call['rpc'])}\s*\([^)]*\)\s+TO\s+[^;]*authenticated",
                         grants, re.I):
                problems.append(f"{key}: a signed-in session may run {call['rpc']}, so 'no tenant' is not enough")
        elif reason == "catalogue":
            body = (definition[1] if definition else "").lower()
            if not definition or not re.search(r"information_schema|pg_catalog|pg_proc|pg_class|pg_attribute", body) \
                    or re.search(r"\bfrom\s+public\.", body):
                problems.append(f"{key}: {call['rpc']} does not read the catalogue alone")
        elif reason == "database-asks-the-caller":
            if definition is None or "assert_caller_acts_for" not in definition[1]:
                problems.append(f"{key}: the latest definition of {call['rpc']} does not call assert_caller_acts_for")
        elif reason == "payload-of-the-caller":
            fn, args = call["fn"], call["args"]
            params = {a.arg for a in (fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs)} if fn is not None else set()
            values = list(args.values) if isinstance(args, ast.Dict) else [args]
            if not any(isinstance(v, ast.Name) and v.id in params for v in values):
                problems.append(f"{key}: no argument of the call is a parameter of {call['function']}")
        if len(entry["note"]) < 30:
            problems.append(f"{key}: the note must say in a sentence why")
    assert not problems, "\n".join(problems)


def test_the_scan_sees_the_calls_and_the_rule_bites():
    found = calls()
    assert len(found) >= 50, f"only {len(found)} database-function calls found: the scan has gone blind"
    assert sum(1 for c in found if c["how"]) >= 40
    tree = ast.parse("def f(db, firm_id):\n    db.rpc('x', {'p_firm_id': None}).execute()\n"
                     "def g(db, firm_id):\n    db.rpc('x', {'p_firm_id': firm_id}).execute()\n")
    shapes = {}
    for fn in tree.body:
        call = next(n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "rpc")
        shapes[fn.name] = _dict_has_firm(call.args[1])
    assert shapes == {"f": False, "g": True}, "a firm argument of None is no firm"


@pytest.mark.parametrize("fn_name", ["post_journal_atomic", "settle_receipt_atomic", "numbered_document_atomic"])
def test_the_ledger_functions_ask_the_caller(fn_name):
    """Pinned so a rewrite of one of them that drops the guard is seen here with its name, as well as above."""
    definition = _latest_definition(fn_name)
    assert definition is not None and "assert_caller_acts_for" in definition[1]
