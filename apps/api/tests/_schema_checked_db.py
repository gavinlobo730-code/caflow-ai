"""A PostgREST-shaped database double that REFUSES columns the real schema
does not have.

WHY THIS EXISTS
    A run of production errors turned out to be one bug repeated: application
    code naming columns no migration ever created. PostgREST rejects those at
    PARSE time (42703) — before a row is considered — and almost every call
    site sits inside `try: ... except Exception: pass`, so the failures were
    silent and total. Whole features had never worked once.

    core/schema_guard.py cannot catch this class. It parses MIGRATIONS for
    ADD COLUMN and checks the database has them, which finds "a migration was
    never applied". These columns were never in a migration at all; they were
    invented in code. That is the opposite direction, and nothing checked it.

    tests/test_frontend_columns_exist_pg.py does check that direction, but only
    for apps/web's select lists. This is the equivalent for backend call sites
    the tests exercise directly.

HOW TO USE IT
    Seed rows, hand it to the production function unchanged, and assert on the
    result. A phantom column raises PhantomColumn — and because there is no
    `except` between the double and the assertion, it cannot pass quietly the
    way it passed in production.

KEEPING REAL_COLUMNS HONEST
    It is GENERATED (`real_columns`, POST-A-040): production's schema snapshot,
    then every migration newer than it, in order. A double that lags the real
    schema is worse than none: it rejects a legitimate new query, or accepts a
    column production does not have. The hand-kept list this replaced did the
    second (`users.phone`). Nothing here is edited when a migration adds a
    column; refreshing the snapshot (docs/schema-drift.md) is the only upkeep.
"""
from __future__ import annotations


class PhantomColumn(Exception):
    """Stands in for PostgREST's 42703, raised at parse time."""


import json
import re
from pathlib import Path

_FIXTURES = Path(__file__).resolve().parent / "fixtures"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_COMMENTS = re.compile(r"/\*.*?\*/|--[^\n]*", re.DOTALL)
_CREATE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:(\w+)\.)?\"?(\w+)\"?\s*\(", re.IGNORECASE)
_ALTER = re.compile(r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(?:(\w+)\.)?\"?(\w+)\"?\b(.*?);", re.IGNORECASE | re.DOTALL)
_ADD = re.compile(r"\bADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?\"?(\w+)", re.IGNORECASE)
_DROP_COL = re.compile(r"\bDROP\s+COLUMN\s+(?:IF\s+EXISTS\s+)?\"?(\w+)", re.IGNORECASE)
_RENAME_COL = re.compile(r"\bRENAME\s+COLUMN\s+\"?(\w+)\"?\s+TO\s+\"?(\w+)", re.IGNORECASE)
_DROP_TABLE = re.compile(r"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?([^;]+);", re.IGNORECASE)
_NOT_A_COLUMN = {"constraint", "primary", "unique", "foreign", "check", "exclude", "like"}


def _body(sql: str, open_paren: int) -> str:
    depth = 0
    for i in range(open_paren, len(sql)):
        if sql[i] == "(":
            depth += 1
        elif sql[i] == ")":
            depth -= 1
            if depth == 0:
                return sql[open_paren + 1:i]
    return sql[open_paren + 1:]


def _columns_of(body: str) -> set[str]:
    out, depth, item = set(), 0, ""
    for ch in body + ",":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            words = item.split()
            if words and words[0].lower().strip('"') not in _NOT_A_COLUMN:
                out.add(words[0].strip('"').lower())
            item = ""
        else:
            item += ch
    return out


def real_columns(fixtures: Path = _FIXTURES, migrations: Path = _MIGRATIONS) -> dict[str, set[str]]:
    """Every public table and its columns: production's schema snapshot, then what each migration NEWER than the snapshot
    creates, adds, renames and drops, in order (POST-A-040). Nothing here is typed by hand: a hand-kept list lagged the
    schema in both directions, and on the day it was replaced it accepted `users.phone`, a column production does not have
    and no migration creates."""
    meta_path = sorted(fixtures.glob("production_schema_*.meta.json"))[-1]
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    schema = json.loads(meta_path.with_name(meta_path.name.replace(".meta.json", ".json")).read_text(encoding="utf-8"))
    tables = {t.lower(): {c.lower() for c in cols} for t, cols in schema.items()}
    for path in sorted(migrations.glob("[0-9][0-9][0-9]_*.sql")):
        if path.name.endswith("_rollback.sql") or int(path.name[:3]) <= meta["applied_through_migration"]:
            continue
        sql = _COMMENTS.sub(" ", path.read_text(encoding="utf-8"))
        events = [(m.start(), "create", m) for m in _CREATE.finditer(sql)]
        events += [(m.start(), "alter", m) for m in _ALTER.finditer(sql)]
        events += [(m.start(), "drop", m) for m in _DROP_TABLE.finditer(sql)]
        for _pos, kind, m in sorted(events, key=lambda e: e[0]):
            if kind == "drop":
                for part in m.group(1).split(","):
                    words = part.split()
                    if words and words[0].lower() not in ("cascade", "restrict"):
                        tables.pop(words[0].replace('"', "").rpartition(".")[2].lower(), None)
                continue
            if m.group(1) and m.group(1).lower() != "public":
                continue
            table = m.group(2).lower()
            if kind == "create":
                tables.setdefault(table, set()).update(_columns_of(_body(sql, m.end() - 1)))
                continue
            body = m.group(3)
            cols = tables.setdefault(table, set())
            cols.update(c.lower() for c in _ADD.findall(body))
            cols.difference_update(c.lower() for c in _DROP_COL.findall(body))
            for old, new in _RENAME_COL.findall(body):
                cols.discard(old.lower())
                cols.add(new.lower())
    return tables


REAL_COLUMNS: dict[str, set[str]] = real_columns()

# Values the CHECK constraints actually permit. Filtering on a literal outside
# these matches nothing, which is its own silent failure — the health engine
# filtered ai_insights.severity on 'warning' and document_requests.status on
# 'Pending', neither of which any row can hold.
REAL_CHECK_VALUES: dict[tuple[str, str], set[str]] = {
    ("ai_insights", "severity"): {"critical", "high", "medium", "low", "info"},
    ("ai_insights", "status"): {"open", "acknowledged", "resolved", "dismissed"},
    ("document_requests", "status"): {"pending", "fulfilled"},
    ("notifications", "severity"): {"critical", "high", "medium", "low", "info"},
    ("notifications", "type"): {
        "task_assigned", "risk_detected", "document_processed", "compliance_due",
        "ai_recommendation", "status_changed", "task_reassigned", "due_soon",
        "overdue", "task_overdue", "recurring_generated", "workflow",
        # Migration 450.
        "portal_message",
    },
    ("portal_messages", "sender_type"): {"ca", "client"},
    ("users", "role"): {"Partner", "Manager", "Executive", "Reviewer", "Client"},
    ("related_party_loans", "loan_type"): {
        "to_director", "from_director", "inter_company", "other"},
    # The borrowings register permits an entirely different set — which is the
    # whole reason these are two tables. `to_director` is not a bank product.
    ("loans", "loan_type"): {
        "term_loan", "overdraft", "cc", "home_loan", "vehicle_loan",
        "personal_loan", "other"},
}


class CheckViolation(Exception):
    """Stands in for Postgres 23514, a CHECK constraint violation."""


class _Query:
    def __init__(self, db: "SchemaCheckedDB", table: str):
        self.db, self.table = db, table
        self._filters: list[tuple[str, str, object]] = []
        self._limit: int | None = None

    # ── column / value validation ────────────────────────────────────────────

    def _check_column(self, col: str) -> None:
        known = self.db.columns.get(self.table)
        if known is None:
            raise PhantomColumn(f"relation {self.table!r} does not exist")
        if col not in known:
            raise PhantomColumn(f"column {self.table}.{col} does not exist")

    def _check_value(self, col: str, val) -> None:
        allowed = REAL_CHECK_VALUES.get((self.table, col))
        if allowed is not None and isinstance(val, str) and val not in allowed:
            raise CheckViolation(
                f"{self.table}.{col} = {val!r} violates its CHECK "
                f"(permitted: {sorted(allowed)})"
            )

    # ── read ─────────────────────────────────────────────────────────────────

    def select(self, expr: str, **kw):
        for col in (c.strip() for c in expr.split(",")):
            if col and col != "*":
                self._check_column(col)
        return self

    def _filter(self, col: str, val, op: str):
        self._check_column(col)
        # A filter value outside the CHECK set matches nothing rather than
        # erroring in real Postgres, so this is not raised here — the tests
        # assert on the empty result instead, which is the real behaviour.
        self._filters.append((op, col, val))
        return self

    def eq(self, col, val):  return self._filter(col, val, "eq")
    def neq(self, col, val): return self._filter(col, val, "neq")
    def lt(self, col, val):  return self._filter(col, val, "lt")
    def lte(self, col, val): return self._filter(col, val, "lte")
    def gt(self, col, val):  return self._filter(col, val, "gt")
    def gte(self, col, val): return self._filter(col, val, "gte")
    def in_(self, col, val): return self._filter(col, val, "in")
    def is_(self, col, val): return self._filter(col, val, "is")
    def ilike(self, col, val): return self._filter(col, val, "ilike")

    def order(self, col: str, **kw):
        self._check_column(col.removesuffix(".desc.nullslast"))   # core.db_order.newest_first writes the order in PostgREST's own words
        return self

    def limit(self, n: int):
        self._limit = n
        return self

    def single(self):
        # supabase-py's .single() returns the ROW, not a one-element list.
        # Returning a list here let a caller that indexes or .get()s the
        # result pass against the double and fail against the real client.
        self._limit = 1
        self._single = True
        return self

    def maybe_single(self):
        # Same read; `data` is None where nothing matches, which is what the double's `single` already answers and what
        # core/supabase_client makes the real `.maybe_single()` answer.
        return self.single()

    # ── write ────────────────────────────────────────────────────────────────

    def insert(self, row):
        rows = row if isinstance(row, list) else [row]
        for r in rows:
            for col, val in r.items():
                self._check_column(col)
                self._check_value(col, val)
        self.db.rows.setdefault(self.table, []).extend(rows)
        self._pending = rows
        return self

    def upsert(self, row, *, on_conflict: str = "id", ignore_duplicates: bool = False):
        """`INSERT ... ON CONFLICT (on_conflict) DO NOTHING` when `ignore_duplicates`, else `DO UPDATE`. A row whose
        conflict columns match a stored row is skipped (or merged into it); the others are inserted."""
        rows = row if isinstance(row, list) else [row]
        keys = [k.strip() for k in on_conflict.split(",")]
        for k in keys:
            self._check_column(k)
        stored = self.db.rows.setdefault(self.table, [])
        written = []
        for r in rows:
            for col, val in r.items():
                self._check_column(col)
                self._check_value(col, val)
            hit = next((s for s in stored if all(s.get(k) == r.get(k) for k in keys)), None)
            if hit is None:
                stored.append(r)
                written.append(r)
            elif not ignore_duplicates:
                hit.update(r)
                written.append(hit)
        self._pending = written
        return self

    def update(self, fields: dict):
        for col, val in fields.items():
            self._check_column(col)
            self._check_value(col, val)
        self._update = fields
        return self

    def delete(self):
        self._delete = True
        return self

    # ── execute ──────────────────────────────────────────────────────────────

    def _matching(self) -> list[dict]:
        rows = list(self.db.rows.get(self.table, []))
        for op, col, val in self._filters:
            if op == "eq":
                rows = [r for r in rows if r.get(col) == val]
            elif op == "neq":
                rows = [r for r in rows if r.get(col) != val]
            elif op == "lt":
                rows = [r for r in rows if str(r.get(col) or "") < str(val)]
            elif op == "lte":
                rows = [r for r in rows if str(r.get(col) or "") <= str(val)]
            elif op == "gt":
                rows = [r for r in rows if str(r.get(col) or "") > str(val)]
            elif op == "gte":
                rows = [r for r in rows if str(r.get(col) or "") >= str(val)]
            elif op == "in":
                rows = [r for r in rows if r.get(col) in val]
            elif op == "ilike":
                # `%` is any run of characters and `_` any one, unless a backslash says the character itself is meant.
                pattern = re.compile("".join(
                    re.escape(m.group(1)) if m.group(1) else {"%": ".*", "_": "."}.get(m.group(0), re.escape(m.group(0)))
                    for m in re.finditer(r"\\(.)|.", str(val), re.S)), re.I | re.S)
                rows = [r for r in rows if r.get(col) is not None and pattern.fullmatch(str(r[col]))]
            elif op == "is":
                # supabase-py spells IS NULL as .is_(col, "null"); None is
                # accepted too so a caller using either reads the same.
                want_null = val is None or str(val).lower() == "null"
                rows = [r for r in rows
                        if (r.get(col) is None) == want_null]
        return rows

    def execute(self):
        if getattr(self, "_delete", False):
            doomed = self._matching()
            kept = [r for r in self.db.rows.get(self.table, []) if r not in doomed]
            self.db.rows[self.table] = kept
            return _Result(doomed)
        if getattr(self, "_update", None) is not None:
            hit = self._matching()
            for r in hit:
                r.update(self._update)
            return _Result(hit)
        if getattr(self, "_pending", None) is not None:
            return _Result(self._pending)
        rows = self._matching()[: self._limit]
        if getattr(self, "_single", False):
            return _Result(rows[0] if rows else None)
        return _Result(rows)


class _Result:
    def __init__(self, data):
        self.data = data


class SchemaCheckedDB:
    """PostgREST-shaped double that refuses columns the real schema lacks."""

    def __init__(self, rows: dict[str, list[dict]] | None = None):
        self.rpc_calls: list["_RpcCall"] = []
        self.columns = REAL_COLUMNS
        self.rows = rows or {}

    def rpc(self, fn: str, params: dict | None = None) -> "_RpcCall":
        """Record the call. This double proves COLUMN names, and a SQL
        function's body is beyond what it can model — what a test can assert
        here is that the right function was called with the right arguments,
        and the behaviour itself belongs in a real-Postgres test."""
        call = _RpcCall(fn, params or {})
        self.rpc_calls.append(call)
        return call

    def table(self, name: str) -> _Query:
        return _Query(self, name)


class _RpcCall:
    """A recorded db.rpc(fn, params). raise_with() makes the next execute()
    raise, so a test can exercise the caller's error path; returns() sets the
    payload, for the functions whose RETURN VALUE the caller acts on."""

    def __init__(self, fn: str, params: dict):
        self.fn, self.params = fn, params
        self._raises: Exception | None = None
        self._data: object = []

    def raise_with(self, exc: Exception) -> "_RpcCall":
        self._raises = exc
        return self

    def returns(self, data: object) -> "_RpcCall":
        self._data = data
        return self

    def execute(self):
        if self._raises is not None:
            raise self._raises
        return _Result(self._data)
