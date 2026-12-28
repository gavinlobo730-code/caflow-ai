"""Which permissions open a table to somebody signed in: read off the routes and never listed by hand.

`test_a_role_reads_only_what_a_route_of_theirs_reads_pg.py` asks it (ledger POST-A-008). For each route the pairs its guards carry are taken from
the running application, and every table named in anything the route can reach is given those pairs. A table no pair of a role reaches is a table
that role has no use for reading, whatever the role's own sign-in is let do by the database.

IT ERRS ON THE SIDE OF SAYING A TABLE IS REACHED. A call the graph cannot resolve is followed into EVERY function of that name, a function handed
over as a value counts as called, an imported class counts with all its methods, a constant counts with every word in it, and a function of the
database counts with every table its body names. So a table it gives a role may be one no route really shows them, and a table it does NOT give
is one nothing the role may open names. Only the second is ever acted on.
"""
from __future__ import annotations

import ast
import collections
import re
from pathlib import Path

from tests._call_graph import CallGraph

API_ROOT = Path(__file__).resolve().parents[1]

#: Methods of the database client, of strings, of dates and of collections: followed by name they would join everything to everything.
_BUILT_IN = frozenset("""
    get execute append add update items table select eq insert delete strip join order limit in_ values keys split format lower upper replace pop
    extend sort index count match group search is_ range gte lte neq lt gt or_ single maybe_single upsert isoformat date startswith endswith copy
    setdefault read write close rpc not_ now encode decode dict model_dump sub finditer findall info warning error exception debug remove discard
    clear union sum today strftime find post reset build as_dict to_dict __init__ result
""".split())        # `post`: a router's decorator and an HTTP client's; `reset`: a context variable's; `build`: a PDF's; `as_dict` to `__init__`: a value written out or made; `result`: a thread's answer


def routes_of(app):
    from fastapi.routing import APIRoute

    def walk(routes):
        for route in routes:
            if isinstance(route, APIRoute):
                yield route
            elif getattr(route, "routes", None):
                yield from walk(route.routes)
            elif getattr(route, "original_router", None):
                yield from walk(route.original_router.routes)
    return list(walk(app.routes))


def _dependencies(route):
    stack = [route.dependant]
    while stack:
        dep = stack.pop()
        yield dep.call
        stack.extend(dep.dependencies)


class ReadMap:
    def __init__(self, app, functions_of_the_database: dict[str, str] | None = None, root: Path = API_ROOT):
        self.graph = CallGraph(root)
        self.sql = functions_of_the_database or {}
        self._constants = {mod: self._constants_of(tree) for mod, tree in self.graph.mods.items()}
        self._followed: dict[tuple[str, str], tuple[set, set]] = {}
        self._methods: dict[tuple[str, str], list] = collections.defaultdict(list)
        for mod, name in self.graph.funcs:
            if "." in name:
                self._methods[(mod, name.split(".")[0])].append((mod, name))
        self._edges = {key: self._edges_of(key) for key in self.graph.funcs}
        self._words = {key: self._words_of(key) for key in self.graph.funcs}
        self.unknown: list[str] = []
        #: pair -> every word named in anything a route with that pair reaches; `""` for a route no rbac() guards
        self.words: dict[str, set[str]] = collections.defaultdict(set)
        for route in routes_of(app):
            self._read(route)

    # ── one route ───────────────────────────────────────────────────────────
    def _read(self, route) -> None:
        calls = list(_dependencies(route))
        pairs = {f"{c.rbac_resource}:{c.rbac_action}" for c in calls if getattr(c, "rbac_action", None)} or {""}
        roots = set()
        for call in calls:
            key = self._key(call)
            if key:
                roots.add(key)
            elif call is route.endpoint and call.__module__.startswith("routers."):
                self.unknown.append(f"{call.__module__}.{call.__qualname__}")
        seen, stack, words = set(roots), list(roots), set()
        while stack:
            key = stack.pop()
            words |= self._words[key]
            for nxt in self._edges[key] - seen:
                seen.add(nxt)
                stack.append(nxt)
        for name in words & set(self.sql):
            words = words | set(re.findall(r"[a-z_0-9]+", self.sql[name]))
        for pair in pairs:
            self.words[pair] |= words

    def _key(self, call):
        """The function in the source tree a dependency is; a function made inside another is answered for by the one that made it."""
        mod, name = getattr(call, "__module__", ""), getattr(call, "__qualname__", "")
        for candidate in (name, name.split(".")[0]):
            if (mod, candidate) in self.graph.funcs:
                return mod, candidate
        return None

    # ── the graph, read generously ──────────────────────────────────────────
    def _constants_of(self, tree) -> dict[str, list[ast.AST]]:
        out: dict[str, list[ast.AST]] = collections.defaultdict(list)
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    if isinstance(target, ast.Name):
                        out[target.id].append(node.value)
        return out

    def _named(self, mod: str, name: str, imports: dict):
        """(functions, constants) a bare name stands for."""
        owner, real = mod, name
        i = imports.get(name)
        if i and i[0] == "sym":
            owner, real = i[1], i[2]
        funcs = set(self._methods.get((owner, real), ()))
        if (owner, real) in self.graph.funcs:
            funcs.add((owner, real))
        return funcs, [(owner, real)] if real in self._constants.get(owner, {}) else []

    def _of_constant(self, owner: str, name: str):
        """What a constant's own expression names, followed into the constants IT names; worked out once."""
        key = (owner, name)
        if key not in self._followed:
            self._followed[key] = (set(), set())          # a constant that names itself, round a ring or not, ends here
            funcs, words = set(), set()
            for expression in self._constants[owner][name]:
                more = self._mentions(expression, owner, self.graph.imports.get(owner, {}))
                funcs |= more[0]
                words |= more[1]
            self._followed[key] = (funcs, words)
        return self._followed[key]

    def _mentions(self, node, mod: str, imports: dict):
        """Every function a piece of source names as a value, and every word it holds, its constants' included."""
        funcs, words = set(), set()
        for n in ast.walk(node):
            found: tuple[set, list] = (set(), [])
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                words |= set(re.findall(r"[a-z_0-9]+", n.value)) if len(n.value) < 6000 else set()
            elif isinstance(n, ast.Name):
                found = self._named(mod, n.id, imports)
            elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and imports.get(n.value.id, ("",))[0] == "mod":
                target = imports[n.value.id][1]
                found = self._named(target, n.attr, self.graph.imports.get(target, {}))
            funcs |= found[0]
            for constant in found[1]:
                more = self._of_constant(*constant)
                funcs |= more[0]
                words |= more[1]
        return funcs, words

    def _edges_of(self, key) -> set:
        mod, name = key
        imports, cls = self.graph.imports_in(key), name.split(".")[0] if "." in name else None
        out = set(self._mentions(self.graph.funcs[key], mod, imports)[0])
        for call in (n for n in ast.walk(self.graph.funcs[key]) if isinstance(n, ast.Call)):
            named = isinstance(call.func, ast.Attribute) and call.func.attr in _BUILT_IN and not (
                isinstance(call.func.value, ast.Name) and (call.func.value.id == "self" or call.func.value.id in imports))
            if named:       # `text.replace(...)`: only a receiver that says what it is may be followed into a function of this name
                continue
            targets = self.graph.resolve(call, mod, imports, cls)
            out |= set(targets)
            if not targets and isinstance(call.func, ast.Attribute) and call.func.attr not in _BUILT_IN:
                out |= set(self.graph.by_name.get(call.func.attr, []))
        return out - {key}

    def _words_of(self, key) -> set[str]:
        body = self.graph.funcs[key]
        doc = ast.get_docstring(body, clean=False)
        words = self._mentions(body, key[0], self.graph.imports_in(key))[1]
        if doc:         # what a docstring says is not what the code reads
            told = set(re.findall(r"[a-z_0-9]+", doc))
            elsewhere = set()
            for n in ast.walk(body):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value != doc:
                    elsewhere |= set(re.findall(r"[a-z_0-9]+", n.value))
            words -= told - elsewhere
        return words

    # ── the answer ──────────────────────────────────────────────────────────
    def pairs_reading(self, table: str) -> set[str]:
        return {pair for pair, words in self.words.items() if table in words}
