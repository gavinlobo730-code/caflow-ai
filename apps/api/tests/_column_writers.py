"""Which columns of the database the code reads and nothing writes (POST-A-023).

WHY IT EXISTS. ACC-19: two switches on a client were read by every feature behind them and written by no route, no function and no screen, so the features could not be turned on. Every test
passed, because a test puts the row there itself. A first attempt (September 2026) compared the columns read with the columns written and reported 1,100 pairs, which is noise: it could not see
a write made through a database function, through a payload built elsewhere, or by the database itself. What was missing was saying which TABLE a write belongs to on every one of those paths.

WHAT COUNTS AS READ
    * a column named in a `.select(...)`, a filter or an `.or_(...)` of the backend, and in a select or filter of the web apps;
    * a name taken off a row (`row["x"]`, `row.get("x")`) that ONE table alone has, in a module that queries that table or works for one that does. Counted only where nothing at all writes the
      name, because a dictionary of the code's own may use the same word.

WHAT COUNTS AS WRITTEN, each held to its own table
    * by the database: a generated or identity column, a default that is worked out (a clock, a new id), and every column an INSERT or an UPDATE of a function names or a trigger sets on NEW. A
      constant default is not a write: ACC-19's two switches had one;
    * by the backend: a name in a place a payload is made (a dict key, `row["x"] = `, a keyword, a field of a model, a list a loop copies by), in a module that writes the table, or one it
      imports or is imported by. A module writes a table when it holds a write whose chain starts at that table, a write on a builder kept in a variable beside that table's name, or a call to a
      database function that writes the table from the JSON it is handed.
    A payload cannot always be read to its last key, so this says "something that writes this table knows this word", which is less than proof and never reports a column that is written.

WHAT IT CANNOT SEE
    A column written by one route that nobody can reach, or always with the same value. A reader that names its table by a variable. A name read off a `*` row that two tables share.
"""
from __future__ import annotations

import ast
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Mapping

from tests._backend_query_parser import FILTER_METHODS, WRITE_METHODS, _or_expression, _relation_of, _string_arg, split_or_clause, split_select

#: A default the database works out for each row, which is the database writing it.
WORKED_OUT = re.compile(r"now\(\)|gen_random_uuid|uuid_generate|nextval|current_|clock_timestamp|statement_timestamp|timezone\(|auth\.uid", re.I)

#: Functions that touch every table there is, by name, and so say nothing about any one of them.
TOUCH_EVERYTHING = frozenset({"platform_purge_firm", "platform_purge_firm_step", "firm_edit_log", "tables_empty_for_client"})


@dataclass(frozen=True)
class Column:
    default: str = ""
    fills_itself: bool = False


@dataclass
class Database:
    """`tables`: each table's columns. `functions`: each function's body. `triggers`: (table, function) pairs."""
    tables: Mapping[str, Mapping[str, Column]]
    functions: Mapping[str, str] = field(default_factory=dict)
    triggers: Iterable[tuple[str, str]] = ()


# ── What the database writes ──────────────────────────────────────────────────

_INSERT = re.compile(r'insert\s+into\s+(?:only\s+)?(?:public\.)?"?(\w+)"?\s*(?:as\s+\w+\s*)?\(([^()]*)\)', re.I)
_INSERT_WHOLE = re.compile(r"insert\s+into\s+(?:public\.)?(\w+)\s+(?:select|values)", re.I)
_UPDATE = re.compile(r'update\s+(?:only\s+)?(?:public\.)?"?(\w+)"?\s+(?:as\s+)?(?:(?!set\b)\w+\s+)?set\b(.*?)(?=\bwhere\b|\bfrom\b|\breturning\b|;|$)', re.I | re.S)
_ON_CONFLICT = re.compile(r"on\s+conflict.*?do\s+update\s+set(.*?)(?=\bwhere\b|\breturning\b|;|$)", re.I | re.S)
_FROM_JSON = re.compile(r"jsonb_populate_record|execute\s+(?:format|v_|q)", re.I)


def _without_comments(body: str) -> str:
    return re.sub(r"--[^\n]*", "", re.sub(r"/\*.*?\*/", "", body, flags=re.S))


def _assigned(clause: str) -> list[str]:
    """The columns a SET clause assigns: `a = 1, (b, c) = (...)`."""
    parts, depth, cur = [], 0, ""
    for ch in clause:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    out = []
    for p in (*parts, cur):
        one = re.match(r'\s*"?(\w+)"?\s*=(?!=)', p)
        many = re.match(r"\s*\(([^)]*)\)\s*=", p)
        out += [one.group(1).lower()] if one else [c.strip().strip('"').lower() for c in many.group(1).split(",")] if many else []
    return out


def written_by_the_database(db: Database) -> tuple[set[tuple[str, str]], dict[str, set[str]]]:
    """The (table, column) pairs a function or a trigger names, and for each table the functions that write it from what they are handed."""
    named: set[tuple[str, str]] = set()
    handed: dict[str, set[str]] = defaultdict(set)
    for fn, source in db.functions.items():
        body = _without_comments(source)
        for m in _INSERT.finditer(body):
            named |= {(m.group(1).lower(), c.strip().strip('"').lower()) for c in m.group(2).split(",")}
            also = _ON_CONFLICT.search(body[m.end(): body.find(";", m.end()) + 1 or None])
            named |= {(m.group(1).lower(), c) for c in _assigned(also.group(1))} if also else set()
        for m in _UPDATE.finditer(body):
            named |= {(m.group(1).lower(), c) for c in _assigned(m.group(2))}
        for m in _INSERT_WHOLE.finditer(body):
            handed[m.group(1).lower()].add(fn)
        if fn not in TOUCH_EVERYTHING and _FROM_JSON.search(body):
            for table in set(re.findall(r"\w+", body)) & set(db.tables):
                handed[table].add(fn)
    for table, fn in db.triggers:
        named |= {(table, c.lower()) for c in re.findall(r"\bnew\.(\w+)\s*:?=(?!=)", _without_comments(db.functions.get(fn, "")), re.I)}
    return named, handed


# ── What the backend reads and writes ─────────────────────────────────────────

class _Module:
    def __init__(self, tree: ast.Module, constants: Mapping[str, set[str]]):
        self.tree = tree
        self.constants = constants
        self.reads: set[tuple[str, str]] = set()
        self.off_a_row: set[str] = set()
        self.words: set[str] = set()          # in a place a payload is made
        self.patterns: set[str] = set()       # the same, as an f-string
        self.listed: set[str] = set()         # in a list of names
        self.copies_by_name = False           # `row[k] = `, `{k: v for ...}`
        self.queries: set[str] = set()
        self.writes: set[str] = set()
        self.strings: set[str] = set()
        self._read()

    def _names(self, node: ast.AST | None) -> set[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.Name):
            return self.constants.get(node.id, set())
        if isinstance(node, ast.Attribute):
            return self.constants.get(node.attr, set())
        return set()

    def _key(self, node: ast.AST | None) -> None:
        self.words |= self._names(node)
        if isinstance(node, ast.JoinedStr):
            said = [re.escape(v.value) if isinstance(v, ast.Constant) else ".*" for v in node.values]
            if len("".join(said).replace(".*", "")) > 3:
                self.patterns.add("".join(said))
        self.copies_by_name |= isinstance(node, ast.Name) and not self._names(node)

    def _read(self) -> None:
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                self.strings.add(n.value)
            elif isinstance(n, ast.Dict):
                for k in n.keys:
                    self._key(k)
            elif isinstance(n, ast.DictComp):
                self._key(n.key)
            elif isinstance(n, ast.Subscript):
                if isinstance(n.ctx, ast.Store):
                    self._key(n.slice)
                elif isinstance(n.ctx, ast.Load):
                    self.off_a_row |= self._names(n.slice)
            elif isinstance(n, ast.keyword) and n.arg:
                self.words.add(n.arg)
            elif isinstance(n, ast.ClassDef):
                self.words |= {b.target.id for b in n.body if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name)}
            elif isinstance(n, (ast.Tuple, ast.List, ast.Set)):
                self.listed |= {e.value for e in n.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                self._call(n)
        self._writes_on_a_variable()

    def _call(self, n: ast.Call) -> None:
        method = n.func.attr          # type: ignore[attr-defined]
        first = n.args[0] if n.args else None
        if method == "table":
            self.queries |= self._names(first)
        elif method == "setdefault":
            self._key(first)
        elif method == "get":
            self.off_a_row |= self._names(first)
        table = _relation_of(n)
        if table is None:
            return
        if method in WRITE_METHODS:
            self.writes.add(table)
        elif method == "select":
            self.reads |= {(table, c) for c in split_select(_string_arg(n) or "")[0]}
        elif method == "or_":
            self.reads |= {(table, c) for c in split_or_clause(_or_expression(n) or "")}
        elif method in FILTER_METHODS:
            column = _string_arg(n)
            if column and "." not in column:
                self.reads.add((table, column.strip()))

    def _writes_on_a_variable(self) -> None:
        """`rows = db.table("x")` and then `rows.insert(...)`: every table the function names is one it may write, and every table of the module where the function names none."""
        for f in ast.walk(self.tree):
            if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            named: set[str] = set()
            writes = False
            for n in ast.walk(f):
                if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)):
                    continue
                if n.func.attr == "table" and n.args:
                    named |= self._names(n.args[0]) or self.queries
                elif n.func.attr in WRITE_METHODS and _relation_of(n) is None and not (n.args and isinstance(n.args[0], ast.Constant)):
                    writes = True
            if writes:
                self.writes |= named or self.queries


def _constants(trees: Iterable[ast.Module]) -> dict[str, set[str]]:
    """`DECLARANT_COLUMN = "no_pe_declaration_by"` at the top of a module, by its name wherever it is used."""
    out: dict[str, set[str]] = defaultdict(set)
    for tree in trees:
        for n in tree.body:
            targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
            value = getattr(n, "value", None)
            if targets and isinstance(value, ast.Constant) and isinstance(value.value, str):
                for t in targets:
                    if isinstance(t, ast.Name):
                        out[t.id].add(value.value)
    return out


def _imports(trees: Mapping[str, ast.Module]) -> dict[str, set[str]]:
    module = {path[:-3].replace("/", "."): path for path in trees}
    out: dict[str, set[str]] = defaultdict(set)
    for path, tree in trees.items():
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module:
                named = {n.module, *(f"{n.module}.{a.name}" for a in n.names)}
            elif isinstance(n, ast.Import):
                named = {a.name for a in n.names}
            else:
                continue
            out[path] |= {module[m] for m in named if m in module}
    return out


def read_and_never_written(sources: Mapping[str, str], db: Database, browser_reads: Iterable[tuple[str, str]] = ()) -> dict[tuple[str, str], set[str]]:
    """Each (table, column) something reads and nothing found here writes, with who reads it. `sources` is the backend's modules by path."""
    trees = {path: ast.parse(text) for path, text in sources.items()}
    constants = _constants(trees.values())
    modules = {path: _Module(tree, constants) for path, tree in trees.items()}
    imports = _imports(trees)
    imported_by: dict[str, set[str]] = defaultdict(set)
    for path, others in imports.items():
        for other in others:
            imported_by[other].add(path)
    by_the_database, handed = written_by_the_database(db)

    writers: dict[str, set[str]] = defaultdict(set)
    for path, m in modules.items():
        for table in m.writes:
            writers[table].add(path)
        for table, functions in handed.items():
            if any(fn.removesuffix("__unguarded") in m.strings for fn in functions):
                writers[table].add(path)

    readers: dict[tuple[str, str], set[str]] = defaultdict(set)
    for path, m in modules.items():
        for pair in m.reads:
            readers[pair].add(path)
    for pair in browser_reads:
        readers[pair].add("the web app")
    _names_only_one_table_has(readers, modules, imports, imported_by, db, {c for _, c in by_the_database})

    def in_reach(table: str) -> set[str]:
        reach = set(writers[table])
        for path in writers[table]:
            reach |= imported_by[path] | imports[path]
        for path in [p for p in reach if p.startswith("routers/")]:
            reach |= imports[path]
        return reach

    def written(table: str, column: str) -> bool:
        kept = db.tables[table][column]
        if kept.fills_itself or WORKED_OUT.search(kept.default) or (table, column) in by_the_database:
            return True
        if any(column in modules[p].words or any(re.fullmatch(f, column) for f in modules[p].patterns) for p in in_reach(table)):
            return True
        return any(modules[p].copies_by_name and column in modules[p].listed for p in writers[table])

    return {(t, c): who for (t, c), who in sorted(readers.items()) if c in db.tables.get(t, {}) and not written(t, c)}


def _names_only_one_table_has(readers: dict[tuple[str, str], set[str]], modules: Mapping[str, _Module], imports: Mapping[str, set[str]], imported_by: Mapping[str, set[str]], db: Database,
                              named_in_sql: set[str]) -> None:
    """Adds the reads made off a whole row (`select("*")`), where the name leaves no doubt whose column it is and nothing at all writes that name."""
    held = Counter(c for columns in db.tables.values() for c in columns)
    owner = {c: t for t, columns in db.tables.items() for c in columns if held[c] == 1}
    ever_written = named_in_sql.union(*(m.words for m in modules.values()))
    patterns = {p for m in modules.values() for p in m.patterns}
    for path, m in modules.items():
        near = {path} | imported_by[path] | {p for p in imports[path] if p.startswith(("repositories/", "services/"))}
        for name in m.off_a_row & set(owner):
            if name not in ever_written and not any(re.fullmatch(p, name) for p in patterns) and any(owner[name] in modules[p].queries for p in near):
                readers[(owner[name], name)].add(path)
