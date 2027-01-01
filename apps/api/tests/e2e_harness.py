"""
Phase 5.2 WS-1 — shared E2E harness.

A faithful-enough in-memory Supabase/PostgREST double so the REAL routers and
services can be driven through full business-cycle lifecycles against shared
state, with accounting reconciliation (journals, AR/AP, trial balance) actually
computed — not mocked.

Why a shared DB (not the per-router _USE_MOCK stores): the mock stores are
per-module and never post journals, so cross-module reconciliation (invoice ⇒
journal ⇒ trial balance) cannot be asserted. This harness wires every involved
router/service module to ONE FakeDB and flips their module-level `_USE_MOCK` to
False, so the production code paths run.

Query-builder coverage (PostgREST surface used across the cycles):
  select/insert/update/delete/upsert, eq/neq/gt/gte/lt/lte, in_, not_.in_,
  is_, like/ilike (with %wildcards%), or_("col.op.val,col.op.val"),
  order, limit, range, single, maybe_single, and select(count="exact").

Integer paise only; the double never coerces to float.
"""
from __future__ import annotations

import contextlib
import functools
import json
import re
import threading
import uuid
from types import SimpleNamespace
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, NamedTuple, Optional

from services.numbering import NUMBER_SERIES as _NUMBER_SERIES
from tests._memory_claims import MemoryClaimStore


# --------------------------------------------------------------------------- #
#  Result envelope (mimics supabase-py's APIResponse: .data, .count)
# --------------------------------------------------------------------------- #

# ── Generated columns (migration 278) ────────────────────────────────────────
# Postgres maintains these; an in-memory double has to, or every test that seeds
# an invoice sees outstanding_paise missing and AR/AP aging — which now FILTERS
# on it — reports the client owes nothing. The formulas are the column
# definitions in migration 278, and they are here rather than in each test so
# there is one place to keep in step with the schema.
# {table: {generated column: how Postgres computes it}}. Transcribed from the
# migrations that define them, because the services now FILTER on these columns:
# a double that does not carry them hands back an empty result where Postgres
# would have returned the answer, which looks exactly like a broken report.
#   outstanding_paise — migration 278 (base currency)
#   txn_outstanding   — migrations 280 and 1006 (transaction currency, minor units; its notes counted)
_GENERATED = {
    "client_sales_invoices": {
        "outstanding_paise": lambda r: (
            int(r.get("total_paise") or 0) + int(r.get("debit_note_paise") or 0)
            - int(r.get("paid_paise") or 0) - int(r.get("credited_paise") or 0)),
        "txn_outstanding": lambda r: (
            int(r.get("txn_total") or 0) + int(r.get("debit_note_txn") or 0)
            - int(r.get("paid_txn") or 0) - int(r.get("credited_txn") or 0)),
    },
    "purchase_bills": {
        "outstanding_paise": lambda r: (
            int(r.get("net_payable_paise") or 0) + int(r.get("credit_note_paise") or 0)
            - int(r.get("paid_paise") or 0) - int(r.get("debited_paise") or 0)),
        "txn_outstanding": lambda r: (
            int(r.get("txn_net_payable") or 0) + int(r.get("credit_note_txn") or 0)
            - int(r.get("paid_txn") or 0) - int(r.get("debited_txn") or 0)),
    },
    # What no document has taken of a note that lowers one (migration 1006).
    **{t: {"left_paise": lambda r: int((r["party_paise"] if r.get("party_paise") is not None else r.get("total_paise")) or 0) - int(r.get("applied_paise") or 0)}
       for t in ("credit_notes", "debit_notes")},
    "clients": {"phone": lambda r: r.get("mobile")},                                                              # migration 014
    "time_entries": {"is_billed": lambda r: r.get("billed_invoice_id") is not None},
    "itc_reversal_register": {"reclaimable": lambda r: r.get("reason_code") in ("rule_37", "rule_37a", "section_16_2b", "section_16_2c", "other")},
}


# Unique indexes an INSERT would hit in Postgres. Only the ones production code
# actually reaches: chart_of_accounts is firm-wide unique on BOTH code and name,
# which is why creating a per-bank ledger has to disambiguate — two clients of one
# firm banking at the same branch produce the same "HDFC Bank — 7890".
#
# Enforced on insert() only, NOT on seed(). Fixtures seed the same standard chart
# for several clients of one firm, which real Postgres would reject; correcting
# that is a much larger job than this, and seeding is not the path under test.
#
# The document-number keys are DERIVED from services.numbering.NUMBER_SERIES —
# the same declaration next_sequence checks a caller's scope against — so the
# harness enforces exactly the scope the sequence is computed over. Getting the
# two out of step is the bug migration 151 fixed for invoices and credit notes,
# 159 for debit notes and receipts, and 350 for sales debit notes and purchase
# credit notes: the number is per client, the constraint was per firm, and the
# firm's second client could never insert.
_UNIQUE: dict[str, list[tuple[str, ...]]] = {
    "chart_of_accounts": [("firm_id", "account_code"), ("firm_id", "account_name")],
    # Migration 461's uq_late_interest_charges_invoice_period_to. It covers EVERY
    # row, so a charge whose draft was cancelled or deleted still occupies its
    # key — the very thing `late_interest_service` has to release before the same
    # period can be taken up again. A double that does not enforce it cannot see
    # that (accounting-22), and a test pins this tuple to the migration.
    "late_interest_charges": [("sales_invoice_id", "period_to")],
    # One link in force for an address (migration 740s): the claim of a first link is an insert, and the second of two at once is refused by this key.
    "signup_links": [("email",)],
    **{table: [tuple(scope) + (field,)]
       for table, (field, scope) in _NUMBER_SERIES.items()},
}


# Column DEFAULTS the production schema applies and an insert therefore omits.
# Only the ones a code path actually depends on. bank_accounts.is_active is the
# worked example: BankAccountIn has no is_active field, so a created account
# reaches the double without one — and `.eq("is_active", True)` then filtered out
# every freshly created account. A test asserting a DEACTIVATED account is hidden
# passed for the wrong reason, because the ACTIVE one was hidden too.
_DEFAULTS: dict[str, dict] = {
    "bank_accounts": {"is_active": True},
    # NOT NULL DEFAULT 'unmatched' / DEFAULT false in the real schema. The
    # queue's view filter is SQL now, so a row inserted without them must land
    # in the same view here as it would in Postgres.
    "bank_transactions": {"match_status": "unmatched", "needs_review": False},
    "chart_of_accounts": {"is_active": True},
    # NOT NULL DEFAULT 0 (migrations 050, 051, 148, 210 and 1006): a write that asks for a document nothing has been paid on, or no note has moved,
    # asks for a nil here.
    "client_sales_invoices": {"paid_paise": 0, "paid_txn": 0, "credited_paise": 0, "credited_txn": 0, "debit_note_paise": 0, "debit_note_txn": 0},
    "purchase_bills": {"paid_paise": 0, "paid_txn": 0, "debited_paise": 0, "debited_txn": 0, "credit_note_paise": 0, "credit_note_txn": 0},
    # NOT NULL DEFAULT false / 0 in the real schema (migrations 025, 351).
    # create_asset omits them, and post_depreciation reads asset["is_disposed"]
    # by subscript — a row inserted without it KeyErrors here where Postgres
    # would have supplied false.
    "fixed_assets": {"is_disposed": False, "accumulated_depreciation_paise": 0,
                     "corrections_count": 0},
    # NOT NULL DEFAULT 'moving_average' (migration 394). A writer that omits the stamp gets the weighted
    # average whatever the client's policy is, and the Significant Accounting Policies note counts that column
    # to say which formula priced the year: the godown transfer omitted it, and a FIFO client with one transfer
    # was told it had changed its accounting policy. Fixtures that stamp every row by hand cannot see that, so
    # the double supplies what Postgres would (the suite's own `_moved` helper seeds, and seeding is untouched).
    "inventory_stock_ledger": {"costing_method": "moving_average"},
}


def _apply_defaults(table: str, row: dict) -> None:
    for col, val in _DEFAULTS.get(table, {}).items():
        row.setdefault(col, val)


def _enforce_unique(table: str, rows: list, new_row: dict) -> None:
    """Raise the way Postgres would when an insert violates a unique index."""
    for cols in _UNIQUE.get(table, []):
        if any(new_row.get(c) is None for c in cols):
            continue
        key = tuple(new_row.get(c) for c in cols)
        if any(tuple(r.get(c) for c in cols) == key for r in rows):
            raise Exception(
                f'duplicate key value violates unique constraint '
                f'"{table}_{"_".join(cols)}_key" — key ({", ".join(cols)})=({key})')


def _apply_generated(table: str, rows: list) -> None:
    """Recompute the generated columns for a table's rows, in place."""
    cols = _GENERATED.get(table)
    if not cols:
        return
    for r in rows:
        for name, fn in cols.items():
            try:
                r[name] = fn(r)
            except (TypeError, ValueError):
                r[name] = 0


#: A statement and a function call are each one step to every other session: Postgres never lets two of them both find a unique key free, or a row still
#: at the value both are asking about, and both write. Here the check and the write are two steps of Python, so two threads of a test could.
_ONE_STATEMENT = threading.RLock()


class _Result:
    def __init__(self, data: Any, count: Optional[int] = None):
        self.data = data
        self.count = count


# --------------------------------------------------------------------------- #
#  Query builder
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
#  Writes are checked against production's own column types
# --------------------------------------------------------------------------- #
# The mock suite runs against an in-memory dict, which accepts anything — so a
# write that Postgres rejects passes here and fails only in production, usually
# silently, because the failing statement sits inside a broad try/except or a
# background job. Five defects in the 7 September 2026 audit were that shape;
# the worst wrote the string '2026-04' into a DATE column, which makes Postgres
# reject the WHOLE update and leave every other column as it was.
#
# tests/production_types.py reads the schema snapshot the drift tests already
# maintain, so this costs no Postgres and no new fixture.
#
# THE ESCAPE HATCH IS FOR ONE CASE ONLY: a test that is deliberately about how
# the code behaves when the database refuses. Turning it off to make a failure
# go away is turning off the finding.
#
# It is a CONTEXT MANAGER rather than a setter on purpose. A plain
# `enforce(False)` that a test forgets to undo disarms the guard for every test
# after it in the same process, silently — which is precisely the class of
# failure this whole module exists to catch, and it would be catching it in
# itself. `with production_types_unenforced():` cannot leak.
_ENFORCE_PRODUCTION_TYPES = True


@contextlib.contextmanager
def production_types_unenforced():
    """Suspend the write-type check for one block. See above before using it."""
    global _ENFORCE_PRODUCTION_TYPES
    previous = _ENFORCE_PRODUCTION_TYPES
    _ENFORCE_PRODUCTION_TYPES = False
    try:
        yield
    finally:
        _ENFORCE_PRODUCTION_TYPES = previous


def _as_inserted(table: str, row: dict, sent: frozenset) -> dict:
    """The row with the columns the insert left out, and Postgres's refusal of a null where there may be none (tests/production_types.py)."""
    if not _ENFORCE_PRODUCTION_TYPES:
        return row
    from tests.production_types import as_inserted
    return as_inserted(table, row, sent=sent)


def _check_write(table: str, payload) -> None:
    if not _ENFORCE_PRODUCTION_TYPES:
        return
    from tests.production_types import assert_write_fits_production_types
    assert_write_fits_production_types(table, payload)


#: The rows one answer may hold, whatever it was asked for: Supabase's setting for this project, and what `core/db_paging` pages against.
MAX_ROWS = 1000
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}($|[T ])")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")


def _instant(text: str) -> datetime:
    """A stored stamp or a day as an instant; with no offset it is UTC, which is what the database session is in."""
    at = datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T", 1))
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


def _any(said: list[Optional[bool]]) -> Optional[bool]:
    return True if True in said else (None if None in said else False)


def _all(said: list[Optional[bool]]) -> Optional[bool]:
    return False if False in said else (None if None in said else True)


#: A table -> the rows that go with one of its own (`ON DELETE CASCADE`), for the deletes the product leans on it for. Held to the real keys by
#: `test_the_test_double_answers_as_postgrest_does_pg.py`.
_GOES_WITH = {"ai_conversations": (("ai_messages", "conversation_id"),)}

#: How two tables one read joins are tied: {(this table, the one embedded): (this one's column, the other's, whether there are many)}. Every pair the server's code
#: embeds is here, and tests/test_the_test_double_answers_as_postgrest_does_pg.py holds each to the key the database has.
_TIED_BY = {
    ("ai_insights", "clients"): "client_id", ("compliance_records", "clients"): "client_id", ("client_sales_invoices", "customers"): "customer_id",
    ("purchase_payments", "vendors"): "vendor_id", ("purchase_bills", "vendors"): "vendor_id", ("payroll_slips", "payroll_employees"): "employee_id", ("payroll_slips", "payroll_runs"): "run_id",
    ("journal_lines", "journal_entries"): "journal_entry_id", ("journal_lines", "chart_of_accounts"): "account_id", ("purchase_bill_lines", "purchase_bills"): "bill_id",
    ("bill_upload_items", "purchase_bills"): "bill_id", ("credit_notes", "client_sales_invoices"): "sales_invoice_id",
    ("sales_debit_notes", "client_sales_invoices"): "sales_invoice_id", ("carried_over_voucher_parties", "carried_over_vouchers"): "voucher_id",
    ("onboarding_tasks", "onboarding_workflows"): "workflow_id",
    # Every document whose lines carry a code: `routers/firm_hsn_library._USAGE_CHECKS` names them.
    ("client_sales_invoice_lines", "client_sales_invoices"): "sales_invoice_id", ("credit_note_lines", "credit_notes"): "credit_note_id",
    ("debit_note_lines", "debit_notes"): "debit_note_id", ("sales_debit_note_lines", "sales_debit_notes"): "debit_note_id",
    ("purchase_credit_note_lines", "purchase_credit_notes"): "credit_note_id", ("recurring_invoice_template_lines", "recurring_invoice_templates"): "template_id",
    ("recurring_purchase_bill_template_lines", "recurring_purchase_bill_templates"): "template_id", ("sales_quotation_lines", "sales_quotations"): "quotation_id",
    ("sales_order_lines", "sales_orders"): "order_id", ("delivery_challan_lines", "delivery_challans"): "challan_id",
    ("purchase_order_lines", "purchase_orders"): "order_id", ("goods_receipt_lines", "goods_receipt_notes"): "receipt_id",
}
RELATIONS: dict[tuple[str, str], tuple[str, str, bool]] = {
    **{(one, other): (column, "id", False) for (one, other), column in _TIED_BY.items()},
    **{(other, one): ("id", column, True) for (one, other), column in _TIED_BY.items()},
}


class _Embed(NamedTuple):
    alias: str
    relation: str
    inner: bool
    cols: str


@functools.lru_cache(maxsize=2048)
def _parsed_select(cols: str) -> tuple[frozenset[str], list[_Embed]]:
    """The plain columns of a select, and what it embeds."""
    plain: set[str] = set()
    embeds: list[_Embed] = []
    for part in _Query._split_top(cols):
        head, bracket, inside = part.partition("(")
        if not bracket:
            plain.add(part)
            continue
        alias, _colon, name = head.rpartition(":")
        relation, *hints = name.strip().split("!")
        embeds.append(_Embed(alias.strip(), relation, "inner" in hints, inside.rstrip()[:-1]))
    return frozenset(plain), embeds


def _as_json(vals: Any) -> Any:
    """What a containment filter was handed: an array, or an object written as JSON text or given as a dict."""
    if isinstance(vals, str):
        return json.loads(vals)
    return dict(vals) if isinstance(vals, dict) else list(vals)


def _read(row: dict, col: str) -> Any:
    """A column, or a value inside a jsonb one (`payload->>user_id`, as text; `payload->person`, as it is held)."""
    name, *path = re.split(r"(->>?)", col)
    at = row.get(name)
    for how, key in zip(path[::2], path[1::2], strict=True):
        at = at.get(key) if isinstance(at, dict) else None
        if how == "->>" and at is not None:
            at = at if isinstance(at, str) else json.dumps(at)
    return at


def _holds(big: Any, small: Any) -> bool:
    """jsonb `big @> small`, and the same of an array column."""
    if isinstance(big, dict) and isinstance(small, dict):
        return all(k in big and _holds(big[k], v) for k, v in small.items())
    if isinstance(big, (list, tuple)) and isinstance(small, (list, tuple)):
        return all(any(_holds(b, v) for b in big) for v in small)
    return type(big) is type(small) and big == small if isinstance(big, (dict, list, tuple)) or isinstance(small, (dict, list, tuple)) else big == small


class _Query:
    def __init__(self, db: "FakeDB", table: str):
        self.db = db
        self.table = table
        self._op = "select"
        self._payload: Any = None
        self._filters: list[tuple[str, Optional[str], Any]] = []
        self._order: list[tuple[str, bool, bool]] = []
        self._limit: Optional[int] = None
        self._range: Optional[tuple[int, int]] = None
        self._single = False
        self._maybe_single = False
        self._negate = False
        self._count_mode: Optional[str] = None
        self._cols: str = "*"

    # -- operation selectors -------------------------------------------------
    def select(self, cols: str = "*", count: Optional[str] = None, **_k):
        self._op = "select"; self._count_mode = count
        self._cols = cols
        return self

    def insert(self, payload, **_k):
        self._op = "insert"; self._payload = payload
        _check_write(self.table, payload)
        return self

    def update(self, payload, **_k):
        self._op = "update"; self._payload = payload
        _check_write(self.table, payload)
        return self

    def upsert(self, payload, **kw):
        self._op = "upsert"
        self._payload = payload
        _check_write(self.table, payload)
        # on_conflict is what makes an upsert an UPSERT rather than an insert.
        # It was discarded, so every upsert appended a second row and the read
        # afterwards found the STALE one — a second "switch payroll off" left
        # the "on" row in front of it and the write it should have refused went
        # through. In Postgres the UNIQUE index behind on_conflict makes that
        # impossible; the double has to behave the same way or it hides exactly
        # the bugs it exists to catch.
        # Named by nobody, it is the primary key, which PostgREST looks up.
        self._on_conflict = [c.strip() for c in str(kw.get("on_conflict") or "id").split(",")
                             if c.strip()]
        self._ignore_duplicates = bool(kw.get("ignore_duplicates"))
        return self

    def delete(self, **_k):
        self._op = "delete"; return self

    # -- filters -------------------------------------------------------------
    def eq(self, col, val): return self._add("eq", col, val)
    def neq(self, col, val): return self._add("neq", col, val)
    def gt(self, col, val): return self._add("gt", col, val)
    def gte(self, col, val): return self._add("gte", col, val)
    def lt(self, col, val): return self._add("lt", col, val)
    def lte(self, col, val): return self._add("lte", col, val)
    def in_(self, col, vals): return self._add("in", col, list(vals))
    def is_(self, col, val): return self._add("is", col, val)
    def like(self, col, pat): return self._add("like", col, pat)
    def ilike(self, col, pat): return self._add("ilike", col, pat)
    def or_(self, expr): return self._add("or", None, expr)
    # An array column holding every one of the values (PostgREST `cs`, Postgres `@>`): a portal upload is found by its request's tag.
    def contains(self, col, vals): return self._add("contains", col, _as_json(vals))
    # An array column sharing any value (PostgREST `ov`, Postgres `&&`): the GST rate list is looked up by the chapters of a document's codes.
    def overlaps(self, col, vals): return self._add("overlaps", col, list(vals))

    @property
    def not_(self):
        self._negate = True
        return self

    def contained_by(self, col, vals): return self._add("contained_by", col, _as_json(vals))

    def _add(self, kind, col, val):
        if self._negate:
            kind = "not_" + kind
            self._negate = False
        self._filters.append((kind, col, val))
        return self

    # -- modifiers -----------------------------------------------------------
    def order(self, col, desc: bool = False, **_k):
        # ACCUMULATES, as PostgREST does: `.order("a").order("b")` is
        # `ORDER BY a, b`. It used to overwrite, which silently threw away the
        # tiebreak — and a paged read whose sort key has ties cannot be paged
        # correctly without one (rows repeat on one page and vanish from the
        # next). The double has to have the tiebreak for the test to be able
        # to catch its absence.
        # `core.db_order.newest_first` writes PostgREST's own words for "downwards, empty last"; a plain desc puts the empty ones first.
        plain = col.removesuffix(".desc.nullslast")
        self._order.append((plain, desc or plain != col, plain != col)); return self

    def limit(self, n): self._limit = n; return self
    def range(self, a, b): self._range = (a, b); return self
    def single(self): self._single = True; return self
    def maybe_single(self): self._maybe_single = True; return self

    # -- matching ------------------------------------------------------------
    #
    # A COMPARISON ANSWERS TRUE, FALSE OR UNKNOWN, AND A ROW COMES BACK ONLY WHERE THE WHOLE FILTER IS TRUE (POST-A-040). An empty column makes every
    # comparison with it unknown, `neq` and `not in` among them, and NOT of unknown is unknown. This double answered `neq` with the empty rows as well,
    # so a read that production leaves rows out of passed here. Held to a real PostgREST by
    # tests/test_the_test_double_answers_as_postgrest_does_pg.py, filter by filter.
    @staticmethod
    def _pattern(value: Any, pattern: str, flags: int = 0) -> bool:
        """LIKE: `%` is anything, `_` one character, a backslash makes the next one itself, and PostgREST takes `*` for `%`."""
        rx, i, pattern = "", 0, str(pattern).replace("*", "%")
        while i < len(pattern):
            ch = pattern[i]
            if ch == "\\" and i + 1 < len(pattern):
                i += 1
                rx += re.escape(pattern[i])
            else:
                rx += {"%": ".*", "_": "."}.get(ch, re.escape(ch))
            i += 1
        return re.fullmatch(rx, str(value), flags | re.DOTALL) is not None

    @staticmethod
    def _as_held(held: Any, asked: Any) -> tuple[Any, Any]:
        """What is asked for, read as the column's own type, which is what Postgres does with the text it is sent."""
        if isinstance(held, bool):
            return held, {"true": True, "false": False}.get(str(asked).lower(), asked)
        if isinstance(held, (int, float, Decimal)) and isinstance(asked, str):
            try:
                return held, Decimal(asked)
            except Exception:  # noqa: BLE001 - not a number: it equals none
                return held, asked
        if isinstance(held, str) and isinstance(asked, (int, float, Decimal)) and not isinstance(asked, bool):
            try:
                return Decimal(held), asked                      # a NUMERIC that travelled as text
            except Exception:  # noqa: BLE001
                return held, str(asked)
        if isinstance(held, str) and _DAY.match(held):
            said = asked.isoformat() if hasattr(asked, "isoformat") else str(asked)
            if len(held) == 10:
                return held, said[:10]                           # a DATE
            if _STAMP.match(held) and _DAY.match(said):          # a TIMESTAMPTZ: an instant, whatever offset each is written in
                return _instant(held), _instant(said)
            return held, said
        return held, asked

    @classmethod
    def _term(cls, row: dict, kind: str, col: Optional[str], val: Any) -> Optional[bool]:
        if kind.startswith("not_"):
            said = cls._term(row, kind[4:], col, val)
            return None if said is None else not said
        if kind == "or":
            return cls._or_expr(row, val)
        rv = _read(row, col) if col is not None else None
        if kind == "is":   # null / true / false: the one comparison an empty column answers
            if val in (None, "null"):
                return rv is None
            if val in (True, "true", False, "false"):
                return rv is (str(val).lower() == "true")
            raise NotImplementedError(f"FakeDB is.{val!r}: PostgREST takes null, true, false or unknown")
        if kind not in ("eq", "neq", "gt", "gte", "lt", "lte", "in", "like", "ilike", "contains", "contained_by", "overlaps"):
            raise NotImplementedError(f"FakeDB filter not implemented: {kind}")
        if rv is None or val is None:
            return None
        if kind == "in":
            return any(a == b for a, b in (cls._as_held(rv, v) for v in val if v is not None))
        if kind in ("like", "ilike"):
            return cls._pattern(rv, val, re.IGNORECASE if kind == "ilike" else 0)
        if kind == "contains":
            return _holds(rv, val)
        if kind == "contained_by":
            return _holds(val, rv)
        if kind == "overlaps":
            return isinstance(rv, (list, tuple)) and any(v in rv for v in val)
        a, b = cls._as_held(rv, val)
        return {"eq": lambda: a == b, "neq": lambda: a != b, "gt": lambda: a > b, "gte": lambda: a >= b, "lt": lambda: a < b, "lte": lambda: a <= b}[kind]()

    _OR_OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "is", "ilike", "like"}

    @staticmethod
    def _split_top(expr: str) -> list[str]:
        """Split on commas at paren depth 0.

        `expr.split(",")` tore `and(a.gte.1,a.lte.9)` into `and(a.gte.1` and
        `a.lte.9)`, whose column names are `and(a` and whose value is `9)` —
        neither matches anything, so the group silently evaluated to False
        instead of raising. A band filter that quietly matches nothing looks
        exactly like "there were no candidates"."""
        out, depth, cur = [], 0, []
        for ch in expr:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            if ch == "," and depth == 0:
                out.append("".join(cur)); cur = []
            else:
                cur.append(ch)
        if cur:
            out.append("".join(cur))
        return [t.strip() for t in out if t.strip()]

    @staticmethod
    def _unquoted(v: str) -> str:
        return v[1:-1].replace('\\"', '"') if len(v) >= 2 and v[0] == v[-1] == '"' else v

    @classmethod
    def _or_term(cls, row: dict, term: str) -> Optional[bool]:
        """One disjunct: a `col.op.val`, a `col.not.op.val`, or a nested and(…)/or(…) group."""
        if term.startswith("and(") and term.endswith(")"):
            return _all([cls._or_term(row, t) for t in cls._split_top(term[4:-1])])
        if term.startswith("or(") and term.endswith(")"):
            return _any([cls._or_term(row, t) for t in cls._split_top(term[3:-1])])
        parts = term.split(".", 2)
        if len(parts) != 3:
            # Not a comparison and not a group we know — refuse rather than
            # silently drop it, which is how a wrong filter passes as a pass.
            raise NotImplementedError(f"FakeDB or() term not understood: {term!r}")
        c, op, v = parts
        if op == "not":
            said = cls._or_term(row, f"{c}.{v}")
            return None if said is None else not said
        if op == "in":
            # `col.in.("a","b")` — PostgREST's in-list inside an or(). The
            # commas sit inside the parens, so _split_top has already kept the
            # whole thing as ONE term. Each element may be quoted (which is how
            # a value containing a comma is escaped) and is read as the
            # column's own type, the way a scalar is.
            if not (v.startswith("(") and v.endswith(")")):
                raise NotImplementedError(f"FakeDB or() in-list not understood: {v!r}")
            return cls._term(row, "in", c, [cls._unquoted(e.strip()) for e in v[1:-1].split(",") if e.strip()])
        if op not in cls._OR_OPS:
            raise NotImplementedError(f"FakeDB or() operator not implemented: {op!r}")
        return cls._term(row, op, c, cls._unquoted(v))

    @classmethod
    def _or_expr(cls, row: dict, expr: str) -> Optional[bool]:
        """A PostgREST or() expression: comma-separated disjuncts, each either
        `col.op.val` or a nested and(…)/or(…) group."""
        return _any([cls._or_term(row, t) for t in cls._split_top(expr)])

    # -- one table embedded in another -----------------------------------------
    #
    # `journal_entries!inner(client_id)` over the lines, `lines:journal_lines(*)` over the entries. PostgREST joins them by the key between the two; a filter
    # on `journal_entries.client_id` is asked of the entry, and chooses the LINES only where the embedding says `!inner`.
    def _embedded(self) -> list["_Embed"]:
        return _parsed_select(self._cols)[1]

    def _match(self, row: dict) -> bool:
        embeds = self._embedded()
        for kind, col, val in self._filters:
            if col and "." in col:
                name = col.partition(".")[0]
                if (self.table, name) not in RELATIONS and not any(name in (e.relation, e.alias) for e in embeds):
                    raise NotImplementedError(f"FakeDB: {self.table} is asked for {col!r}, and how the two tables join is not in RELATIONS")
                continue
            if self._term(row, kind, col, val) is not True:
                return False
        return all(self._joined(row, e) for e in embeds if e.inner)

    def _joined(self, row: dict, e: "_Embed") -> list[dict]:
        """The rows of the embedded table that go with this one and pass the filters asked of it."""
        link = RELATIONS.get((self.table, e.relation))
        found = [] if link is None else [r for r in self.db._tables.get(e.relation, []) if row.get(link[0]) is not None and r.get(link[1]) == row.get(link[0])]
        if not found:                                            # a test that wrote the joined row into the row itself
            written = row.get(e.alias or e.relation)
            found = written if isinstance(written, list) else [written] if isinstance(written, dict) else []
        asked = [(k, c.partition(".")[2], v) for k, c, v in self._filters if c and "." in c and c.partition(".")[0] in (e.relation, e.alias)]
        return [r for r in found if all(self._term(r, k, c, v) is True for k, c, v in asked)]

    def _apply_order(self, rows: list) -> list:
        if not self._order:
            return rows
        # Applied last key first — a stable sort then leaves the earlier keys
        # dominant, which is what ORDER BY a, b means.
        out = rows
        for col, desc, empty_last in reversed(self._order):
            out = sorted(out, key=lambda r: ((r.get(col) is None) is not empty_last, r.get(col)), reverse=desc)
        return out

    # -- execution -----------------------------------------------------------
    def _project(self, row: dict) -> dict:
        """Only the columns the caller asked for, and what they embed, as PostgREST answers.

        A guard that reads `row["client_id"]` keeps working in a test after somebody narrows the SELECT to `"id"`, and fails only against a live database, if
        the double hands back more than was asked.
        """
        plain, embeds = _parsed_select(self._cols)
        out = dict(row) if not plain or "*" in plain else {k: v for k, v in row.items() if k in plain}
        for e in embeds:
            inside = _Query(self.db, e.relation).select(e.cols)
            rows = [inside._project(r) for r in self._joined(row, e)]
            many = RELATIONS.get((self.table, e.relation), ("", "", isinstance(row.get(e.alias or e.relation), list)))[2]
            out[e.alias or e.relation] = rows if many else rows[0] if rows else None
        return out

    def execute(self) -> _Result:
        with _ONE_STATEMENT:
            return self._run()

    def _run(self) -> _Result:
        if self._op != "select":
            self.db.sent.append((self._op, self.table, self._payload))
        # A read leaves no trace of itself: a test that compares the whole store before and after sees only what was written.
        rows = self.db._tables.setdefault(self.table, []) if self._op != "select" else self.db._tables.get(self.table, [])
        if self.table == "who_has_a_client" and self.table not in self.db._tables:
            rows = self.db._who_has_a_client()
        # Before anything reads or filters: rows seeded straight into
        # _tables never went through insert(), and a stored generated column
        # is not optional in Postgres.
        _apply_generated(self.table, rows)

        if self._op in ("insert", "upsert"):
            payload = self._payload if isinstance(self._payload, list) else [self._payload]
            conflict = getattr(self, "_on_conflict", []) if self._op == "upsert" else []
            inserted = []
            for p in payload:
                self.db.give_way(self.table, p)
            appended_before = len(rows)
            sent = frozenset(k for p in payload for k in p) if len(payload) > 1 else frozenset()
            for p in payload:
                r = dict(p)
                if conflict and all(c in r for c in conflict):
                    key = tuple(r[c] for c in conflict)
                    existing = next(
                        (x for x in rows
                         if tuple(x.get(c) for c in conflict) == key), None)
                    if existing is not None and self._ignore_duplicates:
                        continue                # ON CONFLICT DO NOTHING: the row stands, and the answer does not hold it
                    if existing is not None:
                        # ON CONFLICT DO UPDATE: the row is AMENDED in place,
                        # keeping its id and every column the payload omits.
                        existing.update(r)
                        inserted.append(existing)
                        continue
                r.setdefault("id", str(uuid.uuid4()))
                _apply_defaults(self.table, r)
                try:
                    r = _as_inserted(self.table, r, sent)
                    _enforce_unique(self.table, rows, r)
                except Exception:
                    # ONE INSERT STATEMENT IS ALL-OR-NOTHING IN POSTGRES: a
                    # multi-row insert that hits a unique index leaves none of
                    # its rows behind, and a double that kept the first few
                    # would let a test pass on a half-written claim.
                    del rows[appended_before:]
                    raise
                rows.append(r)
                inserted.append(r)
            _apply_generated(self.table, rows)
            return _Result([dict(r) for r in inserted])

        if self._op == "update":
            matched = [r for r in rows if self._match(r)]
            for r in matched:
                r.update(self._payload)
            _apply_generated(self.table, rows)   # a payment changes what is outstanding
            return _Result([dict(r) for r in matched])

        if self._op == "delete":
            matched = [r for r in rows if self._match(r)]
            self.db._tables[self.table] = [r for r in rows if not self._match(r)]
            gone = {r.get("id") for r in matched}
            for child, column in _GOES_WITH.get(self.table, ()):
                self.db._tables[child] = [r for r in self.db.rows(child) if r.get(column) not in gone]
            return _Result([dict(r) for r in matched])

        # select
        out = [r for r in rows if self._match(r)]
        out = self._apply_order(out)
        total = len(out)
        if self._range is not None:
            out = out[self._range[0]: self._range[1] + 1]
        if self._limit is not None:
            out = out[: self._limit]
        out = out[:MAX_ROWS]
        # Projection LAST: PostgREST orders, ranges and limits server-side, so
        # an ORDER BY column does not have to appear in the SELECT list.
        # Projecting first made `.order("created_at")` a no-op whenever
        # created_at was not selected — which is not how the real thing behaves.
        out = [self._project(r) for r in out]
        if self._single:
            if len(out) != 1:
                raise Exception("PGRST116: single row not found")  # mimic supabase
            return _Result(out[0], count=total if self._count_mode else None)
        if self._maybe_single:
            if len(out) > 1:
                raise Exception(f"PGRST116: the result contains {len(out)} rows")
            return _Result(out[0] if out else None, count=total if self._count_mode and out else None)
        return _Result(out, count=(total if self._count_mode else None))


# --------------------------------------------------------------------------- #
#  FakeDB
# --------------------------------------------------------------------------- #
class _Bucket:
    def __init__(self, files: dict[str, bytes]):
        self.files = files

    def upload(self, path: str, file, file_options: Optional[dict] = None):
        if path in self.files and (file_options or {}).get("upsert") != "true":
            raise RuntimeError("The resource already exists")
        self.files[path] = file.read_bytes() if hasattr(file, "read_bytes") else bytes(file)
        return {"path": path}

    def download(self, path: str) -> bytes:
        if path not in self.files:
            raise RuntimeError("Object not found")
        return self.files[path]

    def create_signed_url(self, path: str, expires_in: int):
        return {"signedURL": f"https://files.test/{path}?expires={expires_in}"} if path in self.files else {"signedURL": None}

    def create_signed_urls(self, paths, expires_in: int):
        return [{"path": p, **self.create_signed_url(p, expires_in)} for p in paths]

    def remove(self, paths):
        return [{"name": p} for p in paths if self.files.pop(p, None) is not None]

    def get_public_url(self, path: str) -> str:
        return f"https://files.test/public/{path}"


class MemoryAuth:
    """The sign-in service beside the tables: it opens a sign-in link for an address, as `auth.admin.generate_link` does."""

    def __init__(self):
        self.asked: list[dict] = []
        self.admin = self

    def generate_link(self, params: dict):
        self.asked.append(dict(params))
        kind = params["type"]
        return SimpleNamespace(properties=SimpleNamespace(hashed_token=f"hash-{kind}-{len(self.asked)}", verification_type=kind,
                                                          action_link=f"https://signin.test/{kind}"))


class MemoryStorage:
    """The file store beside the tables: `files(bucket)` is what one bucket holds, by key."""

    def __init__(self):
        self._buckets: dict[str, dict[str, bytes]] = {}

    def files(self, bucket: str) -> dict[str, bytes]:
        return self._buckets.setdefault(bucket, {})

    def from_(self, bucket: str) -> _Bucket:
        return _Bucket(self.files(bucket))


class FakeDB:
    """In-memory Supabase client double. `.table(name)` returns a fresh query."""

    #: Rows every double of the running test starts from: the clients and members its file names (`tests/conftest.database`).
    holds_from_the_start: dict[str, list[dict]] = {}

    def __init__(self):
        self._tables: dict[str, list[dict]] = {t: [dict(r) for r in rows] for t, rows in self.holds_from_the_start.items()}
        self._given = {id(r) for rows in self._tables.values() for r in rows}
        #: Every write as it was asked for: (insert/update/upsert/delete, table, payload). A stored row has every column of the table, so what the code NAMED is here.
        self.sent: list[tuple[str, str, Any]] = []
        #: What the four claim functions of migration 471 answer from.
        self.claims = MemoryClaimStore()
        self.storage = MemoryStorage()
        self.auth = MemoryAuth()

    @classmethod
    def over(cls, tables: dict[str, list[dict]]) -> "FakeDB":
        """The same double over a test's own `{table: rows}`, which it reads and writes in place."""
        db = cls()
        for name, rows in db._tables.items():
            tables.setdefault(name, rows)
        db._tables = tables
        return db

    def table(self, name: str) -> _Query:
        return _Query(self, name)

    def rpc(self, fn: str, params: Optional[dict] = None) -> "_Rpc":
        return _Rpc(self, fn, params or {})

    def _who_has_a_client(self) -> list[dict]:
        """Migration 1001's view, of the assignments a member has of their own: a client of the firm, until its last day."""
        from core.ist_clock import ist_today
        today = ist_today().isoformat()
        of_the_firm = {(r.get("id"), r.get("firm_id")) for r in self._tables.get("clients", [])}
        return [{"access": "full", "ends_on": None, **r} for r in self._tables.get("user_client_assignments", [])
                if (r.get("client_id"), r.get("firm_id")) in of_the_firm and not (r.get("ends_on") and str(r["ends_on"]) < today)]

    # convenience for tests/harness
    def inserted(self, table: str) -> list[dict]:
        """The rows the code asked to insert, with only the columns it named: a stored row has them all."""
        return [row for op, name, payload in self.sent if (op, name) == ("insert", table) for row in (payload if isinstance(payload, list) else [payload])]

    def seed(self, table: str, row: dict) -> dict:
        r = dict(row)
        r.setdefault("id", str(uuid.uuid4()))
        held = self._tables.setdefault(table, [])
        self.give_way(table, r)
        held.append(r)
        _apply_generated(table, [r])
        return r

    #: What names one row of a table the test was given rows of, where it is not the id.
    _ONE_ROW_FOR = {"client_payroll_settings": ("client_id",), "user_client_assignments": ("user_id", "client_id")}

    def give_way(self, table: str, row: dict) -> None:
        """A test's own row for a client or a member its file names takes the place of the one it was given."""
        key = self._ONE_ROW_FOR.get(table, ("id",))
        held = self._tables.get(table)
        if held and all(row.get(k) is not None for k in key):
            held[:] = [h for h in held if not (id(h) in self._given and all(h.get(k) == row[k] for k in key))]

    def rows(self, table: str) -> list[dict]:
        return self._tables.setdefault(table, [])


# The line table and the foreign key to the header, per kind of document (the issue routes read them: POST-A-335).
_LINE_TABLE = {
    "sales_invoice": ("client_sales_invoice_lines", "sales_invoice_id"),
    "purchase_bill": ("purchase_bill_lines", "bill_id"),
    "credit_note": ("credit_note_lines", "credit_note_id"),
    "debit_note": ("debit_note_lines", "debit_note_id"),
    "purchase_credit_note": ("purchase_credit_note_lines", "credit_note_id"),
    "sales_debit_note": ("sales_debit_note_lines", "debit_note_id"),
}


def with_lines(db: "FakeDB", kind: str, header: dict) -> dict:
    """Make a document seeded straight into its table the way the API leaves a draft: GST column set from the three heads, a
    bill's net payable set from its total, and ONE line carrying the header's figures. An issue route asks a draft whether it adds
    up to its lines before it posts it (POST-A-335), and a bare header is exactly what that question refuses. `header` is the dict
    `db.seed` returned (the stored row), and it is returned again changed in place."""
    heads = [int(header.get(k) or 0) for k in ("cgst_paise", "sgst_paise", "igst_paise")]
    header["total_gst_paise"] = header.get("total_gst_paise") or sum(heads)
    if kind == "purchase_bill":
        header.setdefault("net_payable_paise", int(header.get("total_paise") or 0) - int(header.get("tds_paise") or 0))
    table, fk = _LINE_TABLE[kind]
    db.seed(table, {
        fk: header["id"],
        "taxable_amount_paise": int(header.get("taxable_amount_paise") or 0),
        "cgst_paise": heads[0], "sgst_paise": heads[1], "igst_paise": heads[2],
        "cess_paise": int(header.get("cess_paise") or 0), "discount_paise": int(header.get("discount_paise") or 0),
        "description": "Goods or services supplied", **({"itc_eligible": True} if kind == "purchase_bill" else {}),
    })
    return header


# --------------------------------------------------------------------------- #
#  RPC double — mirrors the SQL functions the kernel calls
# --------------------------------------------------------------------------- #
class _DatabaseRefusal(Exception):
    """A refusal raised inside a database function, shaped as supabase-py's APIError carries it: a SQLSTATE in `.code` and the
    function's own sentence in `.message` (and the two in the first argument, a dict, as some versions put them)."""

    def __init__(self, code: str, message: str):
        super().__init__({"code": code, "message": message})
        self.code, self.message = code, message


class _Rpc:
    def __init__(self, db: "FakeDB", fn: str, params: dict):
        self.db = db
        self.fn = fn
        self.params = params

    def execute(self) -> _Result:
        handler = getattr(self, f"_fn_{self.fn}", None)
        if handler is None:
            raise Exception(f"FakeDB: unsupported rpc {self.fn!r}")
        with _ONE_STATEMENT:
            return _Result(handler())

    def _fn_increment_message_count(self) -> Optional[int]:
        """Migration 156: one more message in the conversation, and how many that makes."""
        row = next((r for r in self.db.rows("ai_conversations") if r.get("id") == self.params.get("conv_id")), None)
        if row is None:
            return None
        row["message_count"] = int(row.get("message_count") or 0) + 1
        return row["message_count"]

    def _fn_move_a_removed_members_sign_in(self) -> dict:
        """Migration 941: the sign-in leaves the row of somebody removed and is linked to the invitation, or nothing changes."""
        auth_id, invite_id, firm_id = (self.params.get(k) for k in ("p_auth_user_id", "p_invite_id", "p_firm_id"))
        users = self.db.rows("users")
        old = next((u for u in users if u.get("auth_user_id") == auth_id), None)
        if old is None or not old.get("deleted_at"):
            raise _DatabaseRefusal("SI001", "move_a_removed_members_sign_in: this sign-in is not one a removed member left")
        invited = next((u for u in users if u.get("id") == invite_id and u.get("firm_id") == firm_id and not u.get("auth_user_id") and u.get("invite_token")
                        and u.get("is_active") is not False and not u.get("deleted_at")), None)
        if invite_id is not None and invited is None:
            raise _DatabaseRefusal("SI002", "move_a_removed_members_sign_in: the invitation is no longer open")
        marks = {k: old.get(k) for k in ("sessions_revoked_at", "other_sessions_revoked_at", "other_sessions_kept_session_id")}
        old.update({"auth_user_id": None, "former_auth_user_id": auth_id})
        self.db.seed("audit_log", {"firm_id": old.get("firm_id"), "actor_id": auth_id, "actor_email": old.get("email"), "entity_type": "user",
                                   "entity_id": str(old["id"]), "action": "sign_in_unlinked"})
        if invited is not None:
            former = invited.get("former_auth_user_id")
            invited.update({"auth_user_id": auth_id, "status": "active", "invite_token": None, "invite_expires_at": None, **marks,
                            "former_auth_user_id": None if former == auth_id else former})
        return {"joined": invite_id, **marks}

    def _fn_open_on_a_day(self) -> dict:
        """Migration 1017, by the twin the bench of migration 955 holds to it."""
        from core.ist_clock import ist_today
        from tests.open_on_a_day_twin import open_on_a_day
        p = self.params
        return open_on_a_day(self.db.rows, p["p_firm"], p["p_client"], p["p_kind"], str(p["p_day"])[:10], ist_today().isoformat())

    def _fn_timesheet_week_totals(self) -> list[dict]:
        """Migration 924, by the Python twin its own real-Postgres test holds it to."""
        from datetime import timedelta
        from core.ist_clock import ist_date_of
        from domain.practice.timesheet import totals
        p = self.params
        mine = [e for e in self.db.rows("time_entries") if e.get("firm_id") == p["p_firm"]]
        return list(totals(mine, ist_date_of(p["p_from"]), ist_date_of(p["p_to"]) - timedelta(days=1)).values())

    def _fn_apply_due_date_extensions(self) -> int:
        """Migration 838: each obligation takes the date of the latest live extension that covers it, or its rule's own date again."""
        p, moved = self.params, 0
        live = [e for e in self.db.rows("due_date_extensions") if not e.get("withdrawn_at")]
        state = {c.get("id"): c.get("state_code") for c in self.db.rows("clients")}
        asked = {"obligation_type": p.get("p_obligation_type"), "firm_id": p.get("p_firm_id"), "client_id": p.get("p_client_id")}
        for r in self.db.rows("compliance_records"):
            if r.get("deleted_at") or any(v is not None and r.get(k) != v for k, v in asked.items()):
                continue
            rule = str(r.get("statutory_due_date") or r.get("due_date"))[:10]
            covers = [e for e in live if e.get("obligation_type") == r.get("obligation_type") and r.get("period_start")
                      and str(e["covers_from"]) <= str(r["period_start"]) <= str(e["covers_to"])
                      and (e.get("state_codes") is None or state.get(r.get("client_id")) in e["state_codes"])
                      and (e.get("extends_from") is None or str(e["extends_from"]) == rule) and str(e["extended_due_date"]) > rule]
            best = max(covers, key=lambda e: (str(e["extended_due_date"]), str(e.get("recorded_at"))), default=None)
            to = {"due_date": best["extended_due_date"], "statutory_due_date": rule, "due_date_extension_id": best["id"]} if best else (
                {"due_date": rule, "statutory_due_date": None, "due_date_extension_id": None} if r.get("due_date_extension_id") else None)
            if to and any(str(r.get(k)) != str(v) for k, v in to.items()):
                r.update(to)
                moved += 1
        return moved

    def _fn_get_cash_payments_above_threshold(self) -> list[dict]:
        """Migration 288: what the client paid in cash to one account in one day, where it comes to more than the limit."""
        p, days = self.params, {}
        accounts = {a["id"]: a for a in self.db.rows("chart_of_accounts")}
        entries = {e["id"]: e for e in self.db.rows("journal_entries") if e.get("firm_id") == p["p_firm_id"] and e.get("client_id") == p["p_client_id"]
                   and e.get("is_posted") is True and not e.get("deleted_at")}
        lines: dict[str, list[dict]] = {}
        for line in self.db.rows("journal_lines"):
            if line.get("journal_entry_id") in entries:
                lines.setdefault(line["journal_entry_id"], []).append(line)
        for eid, of_it in lines.items():
            other = max((x for x in of_it if (x.get("debit_paise") or 0) > 0), key=lambda x: x["debit_paise"], default=None)
            name = accounts.get(other["account_id"], {}).get("account_name") if other else None
            for x in of_it:
                a = accounts.get(x.get("account_id"), {})
                if (x.get("credit_paise") or 0) > 0 and a.get("account_type") == "Asset" and any("cash" in str(a.get(k) or "").lower() for k in ("account_name", "account_subtype")):
                    days.setdefault((str(entries[eid]["entry_date"]), name or "Unallocated"), []).append((x["credit_paise"], eid, entries[eid].get("narration") or ""))
        return [{"journal_entry_id": max(paid)[1], "narration": paid[0][2] if len(paid) == 1 else f"{len(paid)} cash payments to {who} on this date",
                 "amount_paise": sum(x[0] for x in paid), "entry_date": day, "counterparty_account": who, "entry_count": len(paid)}
                for (day, who), paid in days.items() if sum(x[0] for x in paid) > p["p_threshold_paise"]]

    def _fn_is_fy_locked(self) -> Optional[bool]:
        """Migration 020: whether the firm has locked the financial year the day falls in; no answer for a firm the database does not hold."""
        from core.ist_clock import ist_fy_label
        day = date.fromisoformat(str(self.params["p_date"])[:10])
        firm = next((r for r in self.db.rows("firms") if r.get("id") == self.params["p_firm_id"]), None)
        return None if firm is None else ist_fy_label(day) in (firm.get("locked_financial_years") or [])

    def _fn_claim_scheduler_job(self) -> dict:
        p = self.params
        return self.db.claims.claim(p["p_job_name"], p["p_run_date"], p["p_firm_id"], p.get("p_claim_key") or "", owner=p["p_owner"],
                                    lease_seconds=p.get("p_lease_seconds", 600), force=bool(p.get("p_force")),
                                    retry_failed_after_seconds=p.get("p_retry_failed_after_seconds") or 0)

    def _fn_renew_scheduler_claim(self) -> bool:
        return self.db.claims.renew(self.params["p_id"], self.params["p_owner"], self.params.get("p_lease_seconds", 600))

    def _fn_finish_scheduler_claim(self) -> bool:
        return self.db.claims.finish(self.params["p_id"], self.params["p_owner"], self.params["p_status"])

    def _fn_prune_scheduler_claims(self) -> int:
        return self.db.claims.prune(self.params["p_older_than_days"])

    def _fn_tables_empty_for_client(self) -> list[str]:
        """Migration 952. The double answers only for tables it has been given rows for: of the rest it cannot say they exist, so an export asks each as before."""
        firm, client = self.params["p_firm_id"], self.params["p_client_id"]
        return [name for name, rows in self.db._tables.items()
                if rows and not any(r.get("firm_id") == firm and r.get("client_id") in (client, None) for r in rows)]

    def _fn_unbilled_time_summary(self) -> list[dict]:
        from tests._memory_unbilled import group_unbilled_entries
        p = self.params
        return group_unbilled_entries([r for r in self.db.rows("time_entries") if r.get("firm_id") == p["p_firm_id"]
                                       and p.get("p_client_id") in (None, r.get("client_id"))])

    def _fn_replace_loan_schedule(self):
        """Migration 984: a loan's schedule and its instalments, together; an instalment whose bank line is in the books stays."""
        p, s = self.params, self.params["p_schedule"]
        if not any(r["id"] == p["p_loan_id"] and r["firm_id"] == p["p_firm_id"] and r["client_id"] == p["p_client_id"] for r in self.db.rows("loans")):
            raise Exception("LOAN_NOT_FOUND")
        where = {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "loan_id": p["p_loan_id"]}
        self.db._tables["loan_schedules"] = [r for r in self.db.rows("loan_schedules") if r["loan_id"] != p["p_loan_id"]]
        self.db.seed("loan_schedules", {**where, **s, "made_at": "2026-10-01T06:00:00+00:00"})
        posted = {r["id"] for r in self.db.rows("bank_transactions") if r.get("match_status") == "posted"}
        self.db._tables["loan_instalments"] = [r for r in self.db.rows("loan_instalments") if r["loan_id"] != p["p_loan_id"] or r.get("bank_transaction_id") in posted]
        for r in p["p_instalments"]:
            self.db.seed("loan_instalments", {**where, **r, "bank_transaction_id": None})
        return len(p["p_instalments"])

    def _fn_goods_received_not_billed(self):
        """Migration 985: what had arrived by a day and was not billed by it. `tests/test_985_..._pg.py` proves the SQL itself."""
        p, D = self.params, Decimal
        mine = lambda t: [r for r in self.db.rows(t) if r["firm_id"] == p["p_firm_id"] and r["client_id"] == p["p_client_id"]]     # noqa: E731
        notes = {r["id"]: r for r in mine("goods_receipt_notes") if r["status"] != "cancelled" and r["received_on"] <= p["p_as_at"]}
        bills = {r["id"] for r in mine("purchase_bills") if r.get("status") not in ("draft", "cancelled") and not r.get("deleted_at") and r["bill_date"] <= p["p_as_at"]}
        orders, vendors = {r["id"]: r for r in mine("purchase_orders")}, {r["id"]: r for r in self.db.rows("vendors")}
        settled = {r["receipt_id"] for r in mine("goods_receipts_billed") if r["bill_id"] in bills}
        kept: dict = {}
        out = []
        for ln in mine("goods_receipt_lines"):
            g, qty = notes.get(ln["receipt_id"]), D(str(ln["quantity"])) - D(str(ln.get("rejected_qty") or 0))
            if g is None:
                continue
            if ln.get("order_line_id"):
                had = kept.get(ln["order_line_id"], (D(0), ""))
                kept[ln["order_line_id"]] = (had[0] + qty, max(had[1], g["received_on"]))
            elif qty > 0 and g["id"] not in settled:
                v = vendors.get(g["vendor_id"], {})
                out.append({"order_line_id": None, "receipt_line_id": ln["id"], "receipt_id": g["id"], "document_no": g["document_no"], "vendor_id": g["vendor_id"],
                            "vendor_name": v.get("name"), "tds_applicable": bool(v.get("tds_applicable")), "description": ln["description"], "unit": ln.get("unit"),
                            "is_service": False, "service_catalogue_id": ln.get("service_catalogue_id"), "expense_account_id": None, "itc_eligible": True, "currency": "INR",
                            "is_inter_state": False, "rate_paise": None, "received": str(qty), "billed": "0", "unbilled": str(qty), "last_received_on": g["received_on"]})
        for ol in mine("purchase_order_lines"):
            qty, last = kept.get(ol["id"], (D(0), ""))
            billed = sum((D(str(b["quantity"])) for b in self.db.rows("purchase_bill_lines") if b.get("purchase_order_line_id") == ol["id"] and b["bill_id"] in bills), D(0))
            if qty > billed:
                o = orders[ol["order_id"]]
                v = vendors.get(o["vendor_id"], {})
                out.append({**{k: ol.get(k) for k in ("description", "unit", "is_service", "service_catalogue_id", "expense_account_id", "itc_eligible", "rate_paise", "gst_rate_percent",
                                                      "cess_rate_bps", "cess_specific_paise_per_unit")},
                            "order_line_id": ol["id"], "receipt_line_id": None, "receipt_id": None, "document_no": o["document_no"], "vendor_id": o["vendor_id"],
                            "vendor_name": v.get("name"), "tds_applicable": bool(v.get("tds_applicable") or ol.get("tds_applicable")), "currency": o.get("currency") or "INR",
                            "is_inter_state": bool(o.get("is_inter_state")), "received": str(qty), "billed": str(billed), "unbilled": str(qty - billed), "last_received_on": last})
        return sorted(out, key=lambda r: (str(r["vendor_name"]), r["document_no"], r["description"]))

    def _fn_cost_centre_allocation(self):
        """Migration 995: income and expenditure by cost centre, ledger and month, off the posted entries of a period."""
        p = self.params
        entries = {e["id"]: str(e["entry_date"])[:7] for e in self.db.rows("journal_entries")
                   if e["firm_id"] == p["p_firm"] and e["client_id"] == p["p_client"] and e.get("is_posted", True) and not e.get("deleted_at")
                   and str(p["p_start"]) <= str(e["entry_date"]) <= str(p["p_end"])}
        chart = {a["id"]: a for a in self.db.rows("chart_of_accounts") if a.get("account_type") in ("Revenue", "Income", "Expense")}
        out: dict = {}
        for ln in self.db.rows("journal_lines"):
            if ln["journal_entry_id"] in entries and ln["account_id"] in chart:
                key = (ln.get("cost_centre_id"), ln["account_id"], entries[ln["journal_entry_id"]])
                had = out.setdefault(key, [0, 0])
                had[0] += int(ln.get("debit_paise") or 0)
                had[1] += int(ln.get("credit_paise") or 0)
        return [{"cost_centre_id": c, "account_id": a, "account_name": chart[a].get("account_name"), "account_type": chart[a]["account_type"], "month": m,
                 "debit_paise": dr, "credit_paise": cr} for (c, a, m), (dr, cr) in out.items()]

    def _fn_replace_bank_transaction_splits(self):
        """Migration 256: a line's parts, together, and the row told whether it has any."""
        p = self.params
        self.db._tables["bank_transaction_splits"] = [r for r in self.db.rows("bank_transaction_splits") if r["bank_transaction_id"] != p["p_txn_id"]]
        for i, r in enumerate(p["p_splits"], start=1):
            self.db.seed("bank_transaction_splits", {"firm_id": p["p_firm_id"], "bank_transaction_id": p["p_txn_id"], "sequence_no": i, **r})
        for row in self.db.rows("bank_transactions"):
            if row["id"] == p["p_txn_id"]:
                row["has_splits"] = bool(p["p_splits"])
        return len(p["p_splits"])

    def _fn_save_tds_challan_statement(self):
        """Migration 977: the statement and the people paid, whole, and nothing where the draft is not there."""
        p, s = self.params, self.params["p_statement"]
        said = {"kind": s["kind"], "event_on": s["event_on"], "deducted_on": s.get("deducted_on"), "facts": s.get("facts") or {}, "updated_by": p["p_by"]}
        if p["p_is_new"]:
            self.db.seed("tds_challan_statements", {"id": p["p_statement_id"], "firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "status": "draft", "created_by": p["p_by"], **said})
        else:
            row = next((r for r in self.db.rows("tds_challan_statements") if r["id"] == p["p_statement_id"] and r["firm_id"] == p["p_firm_id"]
                        and r["client_id"] == p["p_client_id"] and r["status"] == "draft"), None)
            if row is None:
                return None
            row.update(said)
            self.db._tables["tds_challan_statement_payees"] = [r for r in self.db.rows("tds_challan_statement_payees") if r["statement_id"] != p["p_statement_id"]]
        for i, person in enumerate(p["p_payees"], 1):
            self.db.seed("tds_challan_statement_payees", {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "statement_id": p["p_statement_id"], "position": i, **person})
        return p["p_statement_id"]

    def _fn_time_entry_summary(self):
        """Mirror migration 586 with its own twin: one member's finished time between two instants
        (`tests/test_time_entry_summary_parity_pg.py` holds the twin to the SQL)."""
        from datetime import datetime, timedelta
        from domain.time_summary import summarise
        p = self.params
        rows = [r for r in self.db.rows("time_entries") if r.get("firm_id") == p["p_firm"] and r.get("user_id") == p["p_user"]]
        return summarise(rows, datetime.fromisoformat(p["p_from"]).date(), datetime.fromisoformat(p["p_to"]).date() - timedelta(days=1))

    def _fn_document_register(self):
        """Mirror migration 820 with its own twin: one firm's, one client's invoices or bills, summed per month, per party and
        in all (`tests/test_document_register_parity_pg.py` holds the twin to the SQL)."""
        from domain.reporting.document_register import register
        p = self.params
        table = "client_sales_invoices" if p["p_kind"] == "sales" else "purchase_bills"
        rows = [r for r in self.db.rows(table) if r.get("firm_id") == p["p_firm"] and r.get("client_id") == p["p_client"]]
        return register(rows, p["p_kind"], p["p_from"], p["p_to"])

    def _fn_replace_draft_document_lines(self):
        """Mirror migration 560, as migration 625 restated it: the header is looked up for the firm and must be a draft, the old lines go and the new ones are
        stored with the document's own id as their foreign key (trivially atomic in memory). The two refusals carry the words
        the real function raises, which `services/draft_document_lines` reads."""
        headers = {"sales_invoice": "client_sales_invoices", "purchase_bill": "purchase_bills", "credit_note": "credit_notes",
                   "debit_note": "debit_notes", "sales_debit_note": "sales_debit_notes",
                   "purchase_credit_note": "purchase_credit_notes"}
        kind, doc_id, firm = self.params["p_document"], self.params["p_document_id"], self.params["p_firm_id"]
        header = next((r for r in self.db.rows(headers[kind]) if r.get("id") == doc_id and r.get("firm_id") == firm), None)
        if header is None:
            raise Exception("document_not_found")
        if header.get("status") != "draft":
            raise Exception("document_not_draft")
        table, fk = _LINE_TABLE[kind]
        store = self.db._tables.setdefault(table, [])
        # Migration 625: the answer names the lines this call removed, as its own DELETE returned them.
        replaced = [dict(r) for r in store if r.get(fk) == doc_id]
        store[:] = [r for r in store if r.get(fk) != doc_id]
        for ln in self.params["p_lines"]:
            row = {**ln, fk: doc_id}
            row.setdefault("id", str(uuid.uuid4()))
            store.append(row)
        return {"count": len(self.params["p_lines"]), "replaced": replaced}

    def _fn_record_fixed_asset_movement(self):
        """Mirror migration 591 (POST-A-112): the same refusals in the same words and SQLSTATEs, in the same order, then the movement
        stored with the asset's own place and keeper (tidied) as "before" and the asset moved (trivially one transaction in memory).
        The real function is held by `tests/test_591_..._pg.py`; this double only has to say what it says, and it tidies with the one
        rule the models use (`models.accounting.one_line`), whose class is the function's."""
        import re as _re
        from datetime import date as _date
        from core.ist_clock import ist_today
        from models.accounting import one_line
        p = self.params
        asset = next((r for r in self.db.rows("fixed_assets") if r.get("id") == p["p_asset_id"] and r.get("firm_id") == p["p_firm_id"]
                      and r.get("client_id") == p["p_client_id"] and not r.get("deleted_at")), None)
        if asset is None:
            raise _DatabaseRefusal("P0002", "Asset not found")
        if asset.get("is_disposed"):
            raise _DatabaseRefusal("23514", "This asset has been disposed of, so it is no longer held and cannot be moved.")
        was_place, was_keeper = one_line(asset.get("location") or ""), one_line(asset.get("custodian") or "")
        if one_line(p.get("p_seen_location") or "") != was_place or one_line(p.get("p_seen_custodian") or "") != was_keeper:
            raise _DatabaseRefusal("55000", f"The asset has moved since this was opened: the register now has it at "
                                            f"{was_place or 'no place recorded'}, kept by {was_keeper or 'nobody named'}. Nothing was "
                                            f"recorded. Open the movement again, which starts from where the asset is now.")
        if not p.get("p_moved_on"):
            raise _DatabaseRefusal("23514", "Moved on: enter the date the asset moved.")
        day = _date.fromisoformat(str(p["p_moved_on"])[:10])
        show = lambda d: d.strftime("%d %b %Y")
        if day > ist_today():
            raise _DatabaseRefusal("23514", f"Moved on: {show(day)} has not come yet. A movement is recorded once it has happened.")
        bought = asset.get("purchase_date")
        if bought and day < _date.fromisoformat(str(bought)[:10]):
            raise _DatabaseRefusal("23514", f"Moved on: {show(day)} is before the asset was bought on "
                                            f"{show(_date.fromisoformat(str(bought)[:10]))}.")
        earlier = [_date.fromisoformat(str(r["moved_on"])[:10]) for r in self.db.rows("fixed_asset_movements")
                   if r.get("asset_id") == p["p_asset_id"]]
        if earlier and day < max(earlier):
            raise _DatabaseRefusal("23514", f"Moved on: the asset's latest movement is dated {show(max(earlier))}, and one recorded "
                                            f"before it would leave the register showing the wrong place. Record movements in the order "
                                            f"they happened.")
        place, keeper = one_line(p.get("p_to_location") or ""), one_line(p.get("p_to_custodian") or "")
        note = _re.sub(r"^[ \t\n\r\f\v]+|[ \t\n\r\f\v]+$", "", p.get("p_note") or "") or None
        if place == was_place and keeper == was_keeper:
            raise _DatabaseRefusal("23514", "Nothing moved: the place and the keeper are the ones the register already holds.")
        if len(place or "") > 200 or len(keeper or "") > 200:
            raise _DatabaseRefusal("23514", "A place or a keeper is at most 200 characters.")
        if len(note or "") > 500:
            raise _DatabaseRefusal("23514", "A note is at most 500 characters.")
        now = datetime.now(timezone.utc).isoformat()
        row = self.db.seed("fixed_asset_movements", {
            "firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "asset_id": p["p_asset_id"], "moved_on": day.isoformat(),
            "from_location": was_place, "to_location": place, "from_custodian": was_keeper, "to_custodian": keeper, "note": note,
            "created_by": p.get("p_created_by"), "created_at": now})
        asset["location"], asset["custodian"], asset["updated_at"] = place, keeper, now
        return dict(row)

    #: The columns migration 1002's two functions write on an asset, and compare when one of its entries is taken back.
    _MOVED_BY_A_VALUATION = ("revaluation_paise", "impairment_paise", "revaluation_surplus_paise", "revaluation_loss_paise", "revalued_on", "accumulated_depreciation_paise",
                             "current_wdv_paise", "estimate_from", "estimate_accumulated_paise", "depreciation_fy_start_accum_paise", "useful_life_years", "salvage_value_paise",
                             "wdv_rate_percent")

    def _as_a_valuation_reads_it(self, asset: dict, change: Optional[dict] = None) -> dict:
        """The asset's columns with `change` laid over them, in one spelling: a column the row does not hold is what the database's own default makes it."""
        nil = ("revaluation_paise", "impairment_paise", "revaluation_surplus_paise", "revaluation_loss_paise")
        out = {}
        for k in self._MOVED_BY_A_VALUATION:
            v = change[k] if change is not None and k in change else asset.get(k)
            v = 0 if v is None and k in nil else v
            out[k] = (str(v)[:10] if v else None) if k in ("revalued_on", "estimate_from") else (Decimal(str(v)) if v is not None else None)
        return out

    def _fn_fixed_asset_charges_by_year(self):
        """Migration 1002: what each asset was charged in each financial year, off its depreciation entries. `tests/test_1002_..._pg.py` holds the function itself."""
        p, out = self.params, {}
        expense = {a["id"] for a in self.db.rows("chart_of_accounts") if a.get("account_type") == "Expense"}
        entries = {e["id"]: e for e in self.db.rows("journal_entries") if e.get("firm_id") == p["p_firm_id"] and e.get("client_id") == p["p_client_id"] and e.get("source_id")
                   and e.get("source_type") == "depreciation" and e.get("is_posted", True) and not e.get("deleted_at") and str(e["entry_date"])[:10] >= p["p_from"]}
        for line in self.db.rows("journal_lines"):
            entry = entries.get(line["journal_entry_id"])
            if entry and line["account_id"] in expense:
                day = str(entry["entry_date"])
                years = out.setdefault(entry["source_id"], {})
                year = str(int(day[:4]) - (1 if day[5:7] < "04" else 0))
                years[year] = years.get(year, 0) + int(line.get("debit_paise") or 0) - int(line.get("credit_paise") or 0)
        return out

    def _fn_record_fixed_asset_valuation(self):
        """Migration 1002 (POST-B-222): the entry, its rows and the register together, or none where an asset moved since it was read. `tests/test_1002_..._pg.py` holds
        the function itself."""
        p, entry = self.params, self.params["p_entry"]
        if not p["p_lines"]:
            raise _DatabaseRefusal("23514", "No asset was given.")
        found = []
        for line in p["p_lines"]:
            asset = next((r for r in self.db.rows("fixed_assets") if r["id"] == line["asset_id"] and r["firm_id"] == p["p_firm_id"] and r["client_id"] == p["p_client_id"]
                          and not r.get("deleted_at")), None)
            if asset is None:
                raise _DatabaseRefusal("P0002", "Asset not found")
            if int(asset.get("register_version") or 0) != int(line["version"] or 0) or asset.get("depreciation_reversal_month") \
                    or (asset.get("is_disposed") and entry["kind"] != "surplus_transfer"):
                raise _DatabaseRefusal("55000", f"{asset.get('asset_code') or asset['asset_name']} changed while this was being recorded (a month was posted or taken back, or it "
                                                "was sold). Nothing was recorded; work it out again.")
            found.append((asset, line))
        if any(r["client_id"] == p["p_client_id"] and r["valuation_no"] == entry["valuation_no"] for r in self.db.rows("fixed_asset_valuations")):
            raise _DatabaseRefusal("23505", "duplicate key value violates unique constraint")
        count = len(self.db.rows("fixed_asset_valuations"))
        header = self.db.seed("fixed_asset_valuations", {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], **entry, "journal_entry_id": None, "attachments": [],
                                                         "created_at": f"2026-10-01T06:{count // 60:02d}:{count % 60:02d}+00:00", "taken_back_at": None, "taken_back_by": None})
        for asset, line in found:
            asset.update({k: v for k, v in line["after"].items() if k in self._MOVED_BY_A_VALUATION})
            asset["register_version"] = int(asset.get("register_version") or 0) + 1
            self.db.seed("fixed_asset_valuation_lines", {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "valuation_id": header["id"],
                                                         **{k: v for k, v in line.items() if k != "version"}})
        return header["id"]

    def _fn_turn_fixed_asset_valuation(self):
        """Migration 1002: an entry taken back while each asset stands as it left it, or put on again."""
        p, back = self.params, self.params["p_back"]
        header = next((r for r in self.db.rows("fixed_asset_valuations") if r["id"] == p["p_valuation_id"] and r["firm_id"] == p["p_firm_id"]
                       and r["client_id"] == p["p_client_id"]), None)
        if header is None:
            raise _DatabaseRefusal("P0002", "Not found")
        if bool(header.get("taken_back_at")) == back:
            raise _DatabaseRefusal("55000", "This entry was already taken back.")
        moved = []
        for line in [r for r in self.db.rows("fixed_asset_valuation_lines") if r["valuation_id"] == header["id"]]:
            asset = next(r for r in self.db.rows("fixed_assets") if r["id"] == line["asset_id"])
            if self._as_a_valuation_reads_it(asset) != self._as_a_valuation_reads_it(asset, line["after"] if back else line["before"]) or asset.get("depreciation_reversal_month"):
                raise _DatabaseRefusal("55000", f"{asset.get('asset_code') or asset['asset_name']} has changed since: depreciation was charged on it, its life or its value was changed "
                                                "again, or it was sold. Undo what came after this first.")
            moved.append((asset, line["before"] if back else line["after"]))
        for asset, to in moved:
            asset.update({k: v for k, v in to.items() if k in self._MOVED_BY_A_VALUATION})
            asset["register_version"] = int(asset.get("register_version") or 0) + 1
        header.update(taken_back_at="2026-10-02T06:00:00+00:00" if back else None, taken_back_by=p["p_by"] if back else None)

    # ── Migration 1003 (POST-B-102): an Input Service Distributor's documents. `tests/test_1003_..._pg.py` holds the functions themselves. ──

    def _an_isd(self) -> dict:
        p = self.params
        if not any(c["id"] == p["p_client_id"] and c["firm_id"] == p["p_firm_id"] for c in self.db.rows("clients")):
            raise _DatabaseRefusal("P0002", "Client not found")
        return {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "isd_gstin": p["p_isd_gstin"]}

    def _isd_rows(self, table: str, **more) -> list[dict]:
        want = {**self._an_isd(), **more}
        return [r for r in self.db.rows(table) if all(r.get(k) == v for k, v in want.items())]

    def _fn_issue_isd_documents(self):
        p, mine = self.params, self._an_isd()
        if self._isd_rows("isd_returns", period=p["p_period"]):
            raise _DatabaseRefusal("55000", "The GSTR-6 for this month is recorded as filed, so nothing more is issued in it.")
        if not p["p_documents"]:
            raise _DatabaseRefusal("23514", "There is nothing to issue.")
        live = {r["id"] for r in self._isd_rows("isd_documents", origin="issued") if not r.get("cancelled_at")}
        for s in p["p_seen"]:
            now = sorted(r["id"] for r in self.db.rows("isd_document_lines")
                         if r["document_id"] in live and (r["source_kind"], r["source_id"]) == (s["source_kind"], s["source_id"]))
            if now != sorted(s.get("lines") or []):
                raise _DatabaseRefusal("55000", "Somebody distributed one of these while this was open. Nothing was issued: open the month again.")
        run, made = f"run-{len(self.db.rows('isd_documents')) + 1}", []
        for d in p["p_documents"]:
            sums: dict[str, int] = {}
            for ln in p["p_lines"]:
                if ln["document_id"] == d["id"]:
                    for k, v in ln.items():
                        if k.startswith(("eligible_", "ineligible_")):
                            sums[k] = sums.get(k, 0) + int(v or 0)
            if any(int(d.get(k) or 0) != v for k, v in sums.items()) or not sums:
                raise _DatabaseRefusal("23514", "A document does not add up to what it is made of. Nothing was issued.")
        for d in p["p_documents"]:
            first = int(d["document_date"][:4]) - (1 if d["document_date"][5:7] < "04" else 0)
            lead = f"{'ISD' if d['kind'] == 'invoice' else 'ISC'}/{first % 100:02d}-{(first + 1) % 100:02d}/"
            used = [int(r["document_no"][len(lead):]) for r in self._isd_rows("isd_documents", origin="issued") if r["document_no"].startswith(lead)]
            number = f"{lead}{max(used, default=0) + 1:04d}"
            self.db.seed("isd_documents", {**mine, "origin": "issued", "period": p["p_period"], **d, "document_no": number, "run_id": run, "journal_entry_id": None,
                                           "created_by": p["p_by"], "cancelled_at": None, "cancelled_by": None})
            made.append({"id": d["id"], "document_no": number})
        for ln in p["p_lines"]:
            self.db.seed("isd_document_lines", {"firm_id": mine["firm_id"], "client_id": mine["client_id"], **ln})
        return {"run_id": run, "documents": made}

    def _fn_take_back_isd_documents(self):
        p, run = self.params, self.params["p_run_id"]
        if self._isd_rows("isd_returns", period=p["p_period"]):
            raise _DatabaseRefusal("55000", "The GSTR-6 for this month is recorded as filed, so what it declared is corrected in a later month and not taken back.")
        issued = [r for r in self._isd_rows("isd_documents", origin="issued") if not r.get("cancelled_at")]
        going = [r for r in issued if r["period"] == p["p_period"] and run in (None, r["run_id"])]
        ids = {r["id"] for r in going}
        later = sorted(r["document_no"] for r in issued if r.get("against_id") in ids and r["id"] not in ids)
        if later:
            raise _DatabaseRefusal("55000", f"Later credit notes ({', '.join(later)}) answer invoices of this month. Take those back first.")
        if not going:
            raise _DatabaseRefusal("55000", "Nothing is issued in this month.")
        for r in going:
            r.update({"cancelled_at": "2026-10-08T06:00:00+00:00", "cancelled_by": p["p_by"]})
        return {"documents": sorted(r["document_no"] for r in going), "journals": sorted({r["journal_entry_id"] for r in going if r.get("journal_entry_id")})}

    def _fn_record_isd_return(self):
        p, mine = self.params, self._an_isd()
        said = {"filed_on": p["p_filed_on"], "arn": p["p_arn"], "recorded_by": p["p_by"]}
        held = self._isd_rows("isd_returns", period=p["p_period"])
        if held:
            held[0].update(said)
            return held[0]["id"]
        return self.db.seed("isd_returns", {**mine, "period": p["p_period"], **said})["id"]

    # ── Migration 1004 (POST-B-102): tax deducted at source under GST. `tests/test_1004_..._pg.py` holds the functions themselves. ──

    def _gstr7_filed(self, row: dict, day: str) -> Optional[str]:
        return next((r["filed_on"] for r in self.db.rows("gst_tds_returns") if (r["client_id"], r["deductor_gstin"]) == (row["client_id"], row["deductor_gstin"])
                     and r["period"] == day[5:7] + day[:4]), None)

    def _gst_tds_row(self, row_id: str) -> dict:
        p = self.params
        found = next((r for r in self.db.rows("gst_tds_deductions") if (r["id"], r["firm_id"], r["client_id"]) == (row_id, p["p_firm_id"], p["p_client_id"])), None)
        if found is None:
            raise _DatabaseRefusal("P0002", "Deduction not found.")
        return found

    def _fn_record_gst_tds_deduction(self):
        d, replaces = {**self.params["p_row"], "firm_id": self.params["p_firm_id"], "client_id": self.params["p_client_id"]}, list(self.params.get("p_replaces") or [])
        if not any(c["id"] == d["client_id"] and c["firm_id"] == d["firm_id"] for c in self.db.rows("clients")):
            raise _DatabaseRefusal("P0002", "Client not found")
        if d.get("purchase_bill_id") and not any((b["id"], b["client_id"], b["vendor_id"]) == (d["purchase_bill_id"], d["client_id"], d["vendor_id"]) for b in self.db.rows("purchase_bills")):
            raise _DatabaseRefusal("P0002", "Purchase bill not found")
        if self._gstr7_filed(d, d["deducted_on"]):
            raise _DatabaseRefusal("55000", "The GSTR-7 of this month is recorded as filed. Correct it in a later month.")
        tax = sum(int(d.get(k) or 0) for k in ("igst_paise", "cgst_paise", "sgst_paise"))
        if d.get("cgst_paise") != d.get("sgst_paise") or not (0 if replaces else 1) <= tax <= int(d["liable_paise"]):
            raise _DatabaseRefusal("23514", "new row violates a check constraint")
        going = [r for r in self.db.rows("gst_tds_deductions") if r["id"] in replaces and not r["cancelled_at"] and not r["replaced_by"] and self._gstr7_filed(r, r["deducted_on"])]
        if len(going) != len(replaces):
            raise _DatabaseRefusal("55000", "This row was corrected or taken back while it was open, or its month is not recorded as filed. Nothing was saved: open the month again.")
        first = int(d["deducted_on"][:4]) - (1 if d["deducted_on"][5:7] < "04" else 0)
        lead = f"GTD/{first % 100:02d}-{(first + 1) % 100:02d}/"
        used = [int(r["voucher_no"][len(lead):]) for r in self.db.rows("gst_tds_deductions") if r["client_id"] == d["client_id"] and r["voucher_no"].startswith(lead)]
        made = self.db.seed("gst_tds_deductions", {**d, "voucher_no": f"{lead}{max(used, default=0) + 1:04d}", "is_amendment": bool(replaces), "replaced_by": None, "journal_entry_id": None,
                                                   "cancelled_at": None, "cancelled_by": None})
        for r in going:
            r["replaced_by"] = made["id"]
        return {"id": made["id"], "voucher_no": made["voucher_no"]}

    def _fn_take_back_gst_tds_deduction(self):
        p, d = self.params, self._gst_tds_row(self.params["p_id"])
        if p.get("p_put_back") is not None:
            d.update(cancelled_at=None, cancelled_by=None)
            for r in self.db.rows("gst_tds_deductions"):
                if r["id"] in p["p_put_back"] and not r["replaced_by"]:
                    r["replaced_by"] = d["id"]
            return {"id": d["id"]}
        if d["cancelled_at"]:
            raise _DatabaseRefusal("P0002", "Deduction not found.")
        if d["replaced_by"]:
            later = self._gst_tds_row(d["replaced_by"])["voucher_no"]
            raise _DatabaseRefusal("55000", f"{d['voucher_no']} was corrected by {later} in a later month. Take that back first.")
        if self._gstr7_filed(d, d["deducted_on"]):
            raise _DatabaseRefusal("55000", "The GSTR-7 of this month is recorded as filed. Correct it in a later month.")
        d.update(cancelled_at="2026-10-08T06:00:00+00:00", cancelled_by=p["p_by"])
        freed = [r for r in self.db.rows("gst_tds_deductions") if r["replaced_by"] == d["id"]]
        for r in freed:
            r["replaced_by"] = None
        return {"id": d["id"], "voucher_no": d["voucher_no"], "deducted_on": d["deducted_on"], "journal_entry_id": d["journal_entry_id"], "freed": [r["id"] for r in freed]}

    def _fn_record_gst_tds_return(self):
        p = self.params
        mine = {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "deductor_gstin": p["p_deductor_gstin"], "period": p["p_period"]}
        said = {"filed_on": p["p_filed_on"], "arn": p["p_arn"], "recorded_by": p["p_by"]}
        held = next((r for r in self.db.rows("gst_tds_returns") if all(r[k] == v for k, v in mine.items())), None)
        if held:
            held.update(said)
            return held["id"]
        return self.db.seed("gst_tds_returns", {**mine, **said})["id"]

    def _gstr5_rows(self):
        p = self.params
        mine = [r for r in self.db.rows("gstr5_returns") if (r["client_id"], r["gstin"]) == (p["p_client_id"], p["p_gstin"])]
        if any((r["period"][2:], r["period"][:2]) > (p["p_period"][2:], p["p_period"][:2]) for r in mine):
            raise _DatabaseRefusal("55000", "A later month of this registration is recorded. Take that record back first.")
        filing = [f for f in self.db.rows("filings") if f["client_id"] == p["p_client_id"] and f["filing_type"] == "GSTR-5" and f["period_start"] == p["p_period_start"] and not f.get("deleted_at")]
        return p, [r for r in mine if r["period"] == p["p_period"]], filing

    def _fn_record_gstr5_return(self):
        """Migration 1010: the return and its month's filings row, together."""
        p, here, filing = self._gstr5_rows()
        if here:
            raise _DatabaseRefusal("55000", "This month is already recorded as filed.")
        made = self.db.seed("gstr5_returns", {
            "firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "gstin": p["p_gstin"], "period": p["p_period"], "filed_on": p["p_filed_on"], "arn": p["p_arn"],
            "declared": json.loads(json.dumps(p["p_declared"])), "tables": json.loads(json.dumps(p["p_tables"])), "credit_left_igst_paise": p["p_credit_left_igst_paise"],
            "credit_left_cess_paise": p["p_credit_left_cess_paise"], "recorded_by": p["p_by"]})
        if filing:
            filing[0].update(filed_date=min(str(filing[0]["filed_date"]), p["p_filed_on"]), acknowledgement_number=p["p_arn"], tax_payable_paise=p["p_tax_payable_paise"])
        else:
            self.db.seed("filings", {"firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "filing_type": "GSTR-5", "period_start": p["p_period_start"], "period_end": p["p_period_end"],
                                     "filed_date": p["p_filed_on"], "acknowledgement_number": p["p_arn"], "tax_payable_paise": p["p_tax_payable_paise"], "status": "filed", "deleted_at": None})
        return made["id"]

    def _fn_take_back_gstr5_return(self):
        p, here, filing = self._gstr5_rows()
        if not here:
            raise _DatabaseRefusal("P0002", "This month is not recorded as filed.")
        self.db._tables["gstr5_returns"] = [r for r in self.db.rows("gstr5_returns") if r["id"] != here[0]["id"]]
        if not any(r["client_id"] == p["p_client_id"] and r["period"] == p["p_period"] for r in self.db.rows("gstr5_returns")):
            for f in filing:
                f["deleted_at"] = "2026-10-30T00:00:00+00:00"
        return here[0]["id"]

    def _fn_bills_a_gst_deductor_may_deduct_from(self):
        p, asked, silent, no_gstin = self.params, [], [], 0
        gone = {d["purchase_bill_id"]: 0 for d in self.db.rows("gst_tds_deductions")}
        for d in self.db.rows("gst_tds_deductions"):
            gone[d["purchase_bill_id"]] += 0 if d["cancelled_at"] or d["replaced_by"] else d["liable_paise"]
        answered = {n["purchase_bill_id"] for n in self.db.rows("gst_tds_not_due")}
        suppliers = {v["id"]: str(v.get("gstin") or "").strip() for v in self.db.rows("vendors")}
        for b in sorted(self.db.rows("purchase_bills"), key=lambda r: (str(r["bill_date"]), str(r["id"]))):
            named = str(b.get("registration_gstin") or "").strip()
            if (b["firm_id"], b["client_id"]) != (p["p_firm_id"], p["p_client_id"]) or not p["p_from"] <= str(b["bill_date"])[:10] <= p["p_to"] or b.get("deleted_at") or b.get("is_opening") \
                    or b.get("status") not in ("received", "partially_paid", "paid") or not (named in p["p_registrations"] or (p["p_unnamed"] and not named)) or b["id"] in answered:
                continue
            gstin, igst, inside = suppliers.get(b["vendor_id"], ""), int(b.get("igst_paise") or 0), int(b.get("cgst_paise") or 0) + int(b.get("sgst_paise") or 0)
            if not igst and inside and gstin and gstin[:2] != p["p_state"]:
                continue
            liable, no_code = 0, False
            for ln in (x for x in self.db.rows("purchase_bill_lines") if x["bill_id"] == b["id"] and int(x.get("gst_rate_bps") or 0) > 0):
                code = "".join(ch for ch in str(ln.get("hsn_sac") or "") if ch.isdigit())
                if p["p_codes"] is None or (code and (code.startswith(tuple(p["p_codes"])) or any(c.startswith(code) for c in p["p_codes"]) or code.startswith(tuple(p["p_mixed"])))):
                    liable += int(ln.get("taxable_amount_paise") or 0)
                elif not code:
                    no_code = True
            left = liable - gone.get(b["id"], 0)
            if liable > 0 and left > 0 and len(gstin) == 15:
                asked.append(b["id"])
            elif liable > 0 and left > 0 and igst + inside > 0 and not b.get("is_reverse_charge") and str(b["bill_date"])[:10] >= p["p_month_start"]:
                no_gstin += 1
            elif liable == 0 and no_code and left == 0 and len(gstin) == 15:
                silent.append(b["id"])
        n = p["p_limit"]
        return {"asked": asked[:n], "asked_in_all": len(asked), "no_code": silent[:n], "no_code_in_all": len(silent), "no_gstin": no_gstin}

    def _fn_record_fixed_asset_finding(self):
        """Mirror migration 592 (POST-A-112): the same refusals in the same words, SQLSTATEs and order, then the finding stored (or the
        asset's earlier finding in the count replaced) beside the register's place and keeper on the day counted, tidied. The real function is held by
        `tests/test_592_..._pg.py`; whether an asset was held on the day is `domain.fixed_assets.verification.held_on`, its twin."""
        import re as _re
        from datetime import date as _date
        from domain.fixed_assets.verification import held_on
        from models.accounting import one_line
        p = self.params
        count = next((r for r in self.db.rows("fixed_asset_verifications") if r.get("id") == p["p_verification_id"]
                      and r.get("firm_id") == p["p_firm_id"] and r.get("client_id") == p["p_client_id"]), None)
        if count is None:
            raise _DatabaseRefusal("P0002", "Verification not found")
        if count.get("status") != "open":
            from core.ist_clock import ist_date_of
            closed = ist_date_of(count.get("closed_at"))
            raise _DatabaseRefusal("55000", f"This verification was closed on {closed.strftime('%d %b %Y')}, so its findings are the "
                                            f"working paper and cannot change.")
        asset = next((r for r in self.db.rows("fixed_assets") if r.get("id") == p["p_asset_id"] and r.get("firm_id") == p["p_firm_id"]
                      and r.get("client_id") == p["p_client_id"] and not r.get("deleted_at")), None)
        if asset is None:
            raise _DatabaseRefusal("P0002", "Asset not found")
        day = str(count["verified_on"])[:10]
        if not held_on(asset, day):
            raise _DatabaseRefusal("23514", f"This asset was not held on {_date.fromisoformat(day).strftime('%d %b %Y')}, the day "
                                            f"counted (it was bought after it or disposed of by then), so the count has nothing to "
                                            f"find of it.")
        finding = p.get("p_finding")
        if finding not in ("found", "found_elsewhere", "not_found", "damaged"):
            raise _DatabaseRefusal("23514", "Finding: one of found, found elsewhere, not found or damaged.")
        found_in = one_line(p.get("p_found_in") or "")
        if finding == "found_elsewhere" and not found_in:
            raise _DatabaseRefusal("23514", "Found in: say where the asset was found, since it was not where the register has it.")
        if len(found_in or "") > 200:
            raise _DatabaseRefusal("23514", "A place is at most 200 characters.")
        note = _re.sub(r"^[ \t\n\r\f\v]+|[ \t\n\r\f\v]+$", "", p.get("p_note") or "") or None
        if len(note or "") > 500:
            raise _DatabaseRefusal("23514", "A note is at most 500 characters.")
        from domain.fixed_assets.verification import register_on
        reg_place, reg_keeper = register_on(asset, [m for m in self.db.rows("fixed_asset_movements")
                                                    if m.get("firm_id") == p["p_firm_id"] and m.get("client_id") == p["p_client_id"]], day)
        values = {"finding": finding, "found_in": found_in if finding == "found_elsewhere" else None,
                  "register_location": one_line(reg_place or ""),
                  "register_custodian": one_line(reg_keeper or ""), "note": note,
                  "recorded_by": p.get("p_recorded_by"), "recorded_at": datetime.now(timezone.utc).isoformat()}
        earlier = next((r for r in self.db.rows("fixed_asset_verification_findings")
                        if r.get("verification_id") == p["p_verification_id"] and r.get("asset_id") == p["p_asset_id"]), None)
        if earlier is not None:
            earlier.update(values)
            return dict(earlier)
        return dict(self.db.seed("fixed_asset_verification_findings", {
            "firm_id": p["p_firm_id"], "client_id": p["p_client_id"], "verification_id": p["p_verification_id"],
            "asset_id": p["p_asset_id"], **values}))

    def _fn_close_fixed_asset_verification(self):
        """Mirror migration 592's close: the count must be the client's and open, and every asset held on the day counted must have a
        finding, or the refusal names how many have none."""
        from datetime import date as _date
        from domain.fixed_assets.verification import held_on
        p = self.params
        count = next((r for r in self.db.rows("fixed_asset_verifications") if r.get("id") == p["p_verification_id"]
                      and r.get("firm_id") == p["p_firm_id"] and r.get("client_id") == p["p_client_id"]), None)
        if count is None:
            raise _DatabaseRefusal("P0002", "Verification not found")
        if count.get("status") != "open":
            from core.ist_clock import ist_date_of
            closed = ist_date_of(count.get("closed_at"))
            raise _DatabaseRefusal("55000", f"This verification was closed on {closed.strftime('%d %b %Y')} and stays closed.")
        day = str(count["verified_on"])[:10]
        found_for = {r.get("asset_id") for r in self.db.rows("fixed_asset_verification_findings")
                     if r.get("verification_id") == p["p_verification_id"]}
        missing = sum(1 for a in self.db.rows("fixed_assets") if a.get("firm_id") == p["p_firm_id"]
                      and a.get("client_id") == p["p_client_id"] and held_on(a, day) and a.get("id") not in found_for)
        if missing:
            shown = _date.fromisoformat(day).strftime("%d %b %Y")
            raise _DatabaseRefusal("23514", f"{missing} {'asset' if missing == 1 else 'assets'} held on {shown} "
                                            f"{'has' if missing == 1 else 'have'} no finding yet. Record what the count found of each "
                                            f"before closing it.")
        count.update({"status": "closed", "closed_at": datetime.now(timezone.utc).isoformat(), "closed_by": p.get("p_closed_by")})
        return dict(count)

    def _fn_stock_latest_rows(self):
        """Mirror migration 588 (POST-A-435) through its mock-mode twin: ONE array of each asked item's latest row of the firm and client,
        in item order (the function returns a single jsonb value, so nothing here is cut at a page)."""
        from domain.inventory.latest_rows import latest_rows
        found = latest_rows(self.db.rows("inventory_stock_ledger"), self.params["p_firm"], self.params["p_client"],
                            self.params.get("p_items") or [])
        return [found[k] for k in sorted(found)]

    def _challan_function(self):
        """The three challan functions of migration 585 (POST-A-419), through the shared double: it is the one place their rules are written for the mock suite."""
        from tests import challan_functions_double as functions
        return functions.call(self.db._tables, lambda _table: str(uuid.uuid4()), self.fn, self.params)

    _fn_create_delivery_challan_atomic = _challan_function
    _fn_record_challan_lot_atomic = _challan_function
    _fn_retract_challan_lot_atomic = _challan_function
    _fn_issue_delivery_challan_atomic = _challan_function
    _fn_correct_draft_challan_lines_atomic = _challan_function

    def _fn_tds_deposit_position(self):
        """DELEGATES to domain.tds.undeposited, the Python twin of migration 523's SQL function (the challan register's answer):
        one row of the two figures, as PostgREST returns a function that RETURNS TABLE."""
        from domain.tds.undeposited import position
        firm, ids = self.params.get("p_firm_id"), self.params.get("p_client_ids")
        got = position(
            [r for r in self.db.rows("tds_deductions") if r.get("firm_id") == firm],
            [r for r in self.db.rows("tds_challans") if r.get("firm_id") == firm], client_ids=ids)
        return [{"undeposited_paise": got.undeposited_paise, "not_recorded_paise": got.not_recorded_paise}]

    def _fn_period_lock_reason(self):
        """DELEGATES to services.period_lock_service.reason_from_tables.

        This used to be a third hand-written copy of migration 267's logic, and
        migration 361 proved why that is untenable: it added a branch — the
        client's own finalised year — and this copy silently did not have it, so
        every test using the harness reported an open period where the database
        reports a closed one.

        There are now TWO implementations of "is this period closed", which is
        the number CLAUDE.md allows: the SQL function, and the Python twin that
        exists because mock mode and the in-memory sources have no SQL
        functions at all. They are pinned to each other by
        tests/test_period_lock_reason_parity_pg.py. A double that answers the
        question its own third way is a double that will eventually disagree
        with both.
        """
        from services.period_lock_service import reason_from_tables
        return reason_from_tables(
            self.db, self.params.get("p_firm"), self.params.get("p_client"),
            self.params.get("p_date"))

    def _fn_period_lock_reason_gstr3b(self):
        """Migration 973's question, for a document only the GSTR-3B carries. Delegates to its twin for the same reason."""
        from services.period_lock_service import gstr3b_reason_from_tables
        return gstr3b_reason_from_tables(
            self.db, self.params.get("p_firm"), self.params.get("p_client"),
            self.params.get("p_date"))

    # journal_period_lock_reason is migration 267's delegate to the same
    # function, kept because edit_posted_journal calls it by that name.
    _fn_journal_period_lock_reason = _fn_period_lock_reason

    def _fn_replace_gstr2b_reconciliation(self):
        from tests._gstr2b_replaced import Replaced
        return Replaced(self.db, self.params).execute().data

    def _fn_period_closure_reason(self):
        """Migration 361's other entry point — the DELIBERATE closures only,
        which is what the posting kernel asks. Delegates for the same reason."""
        from services.period_lock_service import _closure_from_tables
        return _closure_from_tables(
            self.db, self.params.get("p_firm"), self.params.get("p_client"),
            self.params.get("p_date"))

    def _fn_stock_position_as_at(self):
        """Migration 363. DELEGATES to the same Python twin production falls
        back to, for the same reason the two above do: a double that answers
        the question its own third way is a double that will disagree with
        both. tests/test_stock_position_parity_pg.py pins the twin to the SQL.
        """
        from domain.reporting import stock_position
        firm = self.params.get("p_firm")
        client = self.params.get("p_client")
        item = self.params.get("p_item")
        rows = [r for r in self.db.rows("inventory_stock_ledger")
                if str(r.get("firm_id")) == str(firm)
                and str(r.get("client_id")) == str(client)
                and (item is None or str(r.get("service_catalogue_id")) == str(item))]
        names = {str(c["id"]): c
                 for c in self.db.rows("service_catalogue")
                 if str(c.get("firm_id")) == str(firm)
                 and str(c.get("client_id")) == str(client)}
        return stock_position.position(rows, str(self.params.get("p_as_of"))[:10], names)

    def _fn_post_journal_atomic(self):
        """Mirror migrations/152 post_journal_atomic: insert header + lines
        atomically (trivially atomic in-memory), with (firm, client, reference_no,
        entry_date) idempotency. Returns the entry id."""
        entry = {k: v for k, v in self.params["p_entry"].items() if k != "audit_actor"}     # migration 545 removes it first
        lines = self.params["p_lines"]
        entries = self.db._tables.setdefault("journal_entries", [])
        ref = entry.get("reference_no")
        if ref is not None:
            for r in entries:
                if (r.get("firm_id") == entry.get("firm_id")
                        and r.get("client_id") == entry.get("client_id")
                        and r.get("reference_no") == ref
                        and r.get("entry_date") == entry.get("entry_date")
                        and not r.get("deleted_at")
                        and not r.get("is_reversed")):
                    return r["id"]  # dedup: return the existing (live, unreversed) winner
        entry.setdefault("id", str(uuid.uuid4()))
        entries.append(entry)
        line_store = self.db._tables.setdefault("journal_lines", [])
        for l in lines:
            lr = dict(l)
            lr["journal_entry_id"] = entry["id"]
            lr.setdefault("id", str(uuid.uuid4()))
            line_store.append(lr)

        # Migration 274: when the entry IS a reversal, the real function stamps
        # the original in the SAME transaction. It moved in there from a
        # separate PostgREST UPDATE, which fails with 42501 whenever the API
        # runs as `authenticated` — journal_entries grants that role SELECT and
        # nothing else.
        #
        # Mirrored here rather than left out: the dedup loop above SKIPS a
        # reversed entry, so a fake that never sets the flag would let a re-post
        # match a dead entry and hand back its id — the exact production bug,
        # invisible in mock mode. The guard matches the real UPDATE's
        # COALESCE(is_reversed,false) = false predicate.
        reversal_of = entry.get("reversal_of")
        if reversal_of:
            for r in entries:
                if (r.get("id") == reversal_of
                        and r.get("firm_id") == entry.get("firm_id")
                        and not r.get("is_reversed")):
                    r["is_reversed"] = True
        return entry["id"]

    def _fn_carry_over_vouchers(self):
        """Mirror migration 944 carry_over_vouchers: each voucher whole or not at all, known by its own id in the old books. Proven against Postgres in
        test_944_a_voucher_of_the_old_books_is_posted_whole_or_not_at_all_pg.py."""
        p, out = self.params, []
        held = self.db._tables.setdefault("carried_over_vouchers", [])
        for v in p["p_vouchers"]:
            doc, entry, answer = v["voucher"], v["entry"], {"item_id": v.get("item_id"), "id": None}
            one = next((h for h in held if h["client_id"] == p["p_client"] and h["source_key"] == doc["source_key"]), None)
            if one:
                answer.update(state="already" if one["fingerprint"] == doc["fingerprint"] else "differs", held_paise=one["total_paise"],
                              held_date=one["voucher_date"])
            elif any(e.get("client_id") == p["p_client"] and e.get("reference_no") == entry["reference_no"] and e.get("entry_date") == entry["entry_date"]
                     and not e.get("deleted_at") for e in self.db.rows("journal_entries")):
                answer["state"] = "number_taken"
            else:
                entry_id = _Rpc(self.db, "post_journal_atomic", {"p_entry": {**entry, "source_type": "carried_over_voucher"}, "p_lines": v["lines"]}
                                )._fn_post_journal_atomic()
                row = {**doc, "id": str(uuid.uuid4()), "firm_id": p["p_firm"], "client_id": p["p_client"], "job_id": p["p_job"], "journal_entry_id": entry_id}
                held.append(row)
                for w in v["parties"]:
                    line = v["lines"][w["line_order"]]
                    self.db._tables.setdefault("carried_over_voucher_parties", []).append({
                        "id": str(uuid.uuid4()), "firm_id": p["p_firm"], "client_id": p["p_client"], "voucher_id": row["id"], "line_order": w["line_order"],
                        "customer_id": w.get("customer_id"), "vendor_id": w.get("vendor_id"), "voucher_date": doc["voucher_date"],
                        "debit_paise": line["debit_paise"], "credit_paise": line["credit_paise"], "bills": w.get("bills"), "carried_over_vouchers": row})
                answer.update(state="posted", id=row["id"])
            if answer["state"] in ("posted", "already"):
                for item in self.db.rows("tally_migration_items"):
                    if item["id"] == v.get("item_id"):
                        item.update(status="imported", created_record_id=answer["id"], error_message=None,
                                    created_record_type="carried_over_vouchers" if answer["id"] else None)
            out.append(answer)
        return out

    def _fn_carried_over_moved(self):
        """Mirror migration 948 carried_over_moved. Proven against Postgres in test_948_the_unpaid_bills_follow_the_old_vouchers_pg.py."""
        out: dict = {"customer": {}, "vendor": {}}
        for r in self.db.rows("carried_over_voucher_parties"):
            if r["firm_id"] == self.params["p_firm_id"] and r["client_id"] == self.params["p_client_id"]:
                who, sign = ("customer", 1) if r.get("customer_id") else ("vendor", -1)
                party = str(r.get(f"{who}_id"))
                out[who][party] = out[who].get(party, 0) + sign * (int(r.get("debit_paise") or 0) - int(r.get("credit_paise") or 0))
        return out

    def _fn_take_back_carried_over_vouchers(self):
        """Mirror migration 944 take_back_carried_over_vouchers, for a voucher nothing names."""
        ids = set(self.params["p_voucher_ids"])
        gone = [v for v in self.db.rows("carried_over_vouchers") if v["id"] in ids]
        for entry in self.db.rows("journal_entries"):
            if entry["id"] in {v["journal_entry_id"] for v in gone}:
                entry["deleted_at"] = "2026-12-28T00:00:00+00:00"
        for table, key in (("carried_over_vouchers", "id"), ("carried_over_voucher_parties", "voucher_id")):
            self.db._tables[table] = [r for r in self.db.rows(table) if r[key] not in ids]
        return {"gone": sorted(v["id"] for v in gone), "kept": {}}

    def _fn_issue_sales_invoice_atomic(self):
        """Mirror migration 577 issue_sales_invoice_atomic: the draft invoice must belong to the payload's firm and client and still be a
        draft with no entry linked; the entry must be its own; the entry is posted (with the kernel's duplicate handling) and the
        invoice marked issued and linked in the same step. Returns the entry id."""
        p = self.params
        entry = p["p_entry"]
        invoices = self.db._tables.setdefault("client_sales_invoices", [])
        inv = next((r for r in invoices if r.get("id") == p["p_invoice_id"] and r.get("firm_id") == entry.get("firm_id")
                    and r.get("client_id") == entry.get("client_id")), None)
        if inv is None:
            raise Exception(f"issue_sales_invoice_atomic: {p['p_invoice_id']} is not an invoice of this client")
        if inv.get("status") != "draft":
            raise Exception(f"issue_sales_invoice_atomic: the invoice is {inv.get('status')} and not a draft")
        if inv.get("journal_entry_id"):
            raise Exception("issue_sales_invoice_atomic: the draft is already linked to a ledger entry")
        if (entry.get("reference_no") != inv.get("invoice_no") or str(entry.get("entry_date")) != str(inv.get("invoice_date"))
                or str(entry.get("source_id")) != str(inv.get("id")) or entry.get("source_type") != "sales_invoice"
                or entry.get("entry_type") != "Sales" or not entry.get("is_posted")):
            raise Exception("issue_sales_invoice_atomic: the entry is not the posted Sales entry of this invoice")
        failing = getattr(self.db, "fail_issue_after_posting", False)
        before = (list(self.db._tables.get("journal_entries", [])), list(self.db._tables.get("journal_lines", [])))
        entry_id = _Rpc(self.db, "post_journal_atomic", {"p_entry": entry, "p_lines": p["p_lines"]})._fn_post_journal_atomic()
        if failing:
            # the real function is one transaction: whatever was posted goes with the failure
            self.db._tables["journal_entries"], self.db._tables["journal_lines"] = before
            raise Exception("issue_sales_invoice_atomic: the invoice could not be marked issued")
        inv["status"], inv["issued_at"], inv["journal_entry_id"] = "issued", p.get("p_issued_at"), entry_id
        return entry_id

    def _fn_issue_note_atomic(self):
        """Mirror migration 1006's issue_note_atomic: the note must be a draft and as it was read, its document as it was read and worth it, then the document moves, the
        entry is posted and the note is marked issued, or nothing is. `fail_issue_after_posting` on the database makes its last step fail, as for an invoice."""
        from services.note_kinds import KINDS
        p, entry, expect = self.params["p_note"], self.params["p_entry"], self.params["p_note"]["expect"]
        kind, scope = KINDS[p["kind"]], {"firm_id": entry.get("firm_id"), "client_id": entry.get("client_id")}
        mine = [r for r in self.db.rows(kind.table) if all(r.get(k) == v for k, v in scope.items())]
        note = next((r for r in mine if r.get("id") == p["note_id"]), None)
        if note is None:
            raise _DatabaseRefusal("42501", f"issue_note_atomic: {p['note_id']} is not a note of this client")
        if note.get("status") != "draft" or note.get("deleted_at"):
            raise _DatabaseRefusal("55000", f"issue_note_atomic: the note is {note.get('status')} and not a draft")
        n = lambda row, column: int(row.get(column) or 0)                                                                 # noqa: E731
        abroad = str(note.get("txn_currency") or "INR").upper() != "INR"
        total = n(note, "txn_total" if abroad else "total_paise")
        if (note.get(kind.document_fk) or None) != p["document_id"] or total != p["total"] or n(note, "total_paise") != p["total_paise"]:
            raise _DatabaseRefusal("VP001", f"issue_note_atomic: {note.get(kind.number)} changed while this was being prepared")
        if (entry.get("reference_no") != note.get(kind.number) or str(entry.get("entry_date")) != str(note.get(kind.dated))
                or entry.get("source_id") != note["id"] or entry.get("source_type") != kind.kind or not entry.get("is_posted")):
            raise _DatabaseRefusal("42501", "issue_note_atomic: the entry is not the posted entry of this note (number, date and source must be its own)")
        applied, applied_txn, doc, status = p["applied_paise"], p["applied_txn"], None, None
        if p["document_id"]:
            doc = next((r for r in self.db.rows(kind.document_table) if r.get("id") == p["document_id"] and all(r.get(k) == v for k, v in scope.items())), None)
            if doc is None:
                raise _DatabaseRefusal("42501", f"issue_note_atomic: document {p['document_id']} is not part of this client's books")
            (less, less_txn), (more, more_txn) = (kind.moves_paise, kind.moves_txn), (kind.other_paise, kind.other_txn)
            if not kind.lowers:
                (less, less_txn), (more, more_txn) = (more, more_txn), (less, less_txn)
            now = {"paid_paise": n(doc, "paid_paise"), "paid_txn": n(doc, "paid_txn"), "less_paise": n(doc, less), "less_txn": n(doc, less_txn), "more_paise": n(doc, more),
                   "more_txn": n(doc, more_txn), "status": doc.get("status")}
            if now != expect:
                raise _DatabaseRefusal("VP001", f"issue_note_atomic: {doc.get(kind.document_no)} changed while this was being prepared")
            left_open = _GENERATED[kind.document_table]["txn_outstanding" if abroad else "outstanding_paise"](doc)
            taken = applied_txn if abroad else applied
            if kind.lowers:
                before = sum(n(r, "txn_total" if abroad else "total_paise") for r in mine if r.get(kind.document_fk) == doc["id"] and r["id"] != note["id"]
                             and r.get("status") in ("issued", "applied") and not r.get("deleted_at"))
                worth = n(doc, "txn_total") + n(doc, more_txn) if abroad else n(doc, "total_paise") - n(doc, "round_off_paise") + n(doc, more)
                if total + before > worth:
                    raise _DatabaseRefusal("VP001", f"issue_note_atomic: {doc.get(kind.document_no)} changed while this was being prepared: the notes on it now come to more")
                if taken != min(total, max(left_open, 0)):
                    raise _DatabaseRefusal("P0001", f"issue_note_atomic: {taken} of the note is taken off {doc.get(kind.document_no)}, which owes {left_open}")
            elif taken != total:
                raise _DatabaseRefusal("P0001", f"issue_note_atomic: a note that raises {doc.get(kind.document_no)} is all added to it")
            left_open += -taken if kind.lowers else taken
            settled = n(doc, "paid_paise") + n(doc, less) + (applied if kind.lowers else 0)
            status = "paid" if left_open <= 0 else "partially_paid" if settled > 0 else doc.get("status")
        before_posting = (list(self.db._tables.get("journal_entries", [])), list(self.db._tables.get("journal_lines", [])))
        entry_id = _Rpc(self.db, "post_journal_atomic", {"p_entry": entry, "p_lines": self.params["p_lines"]})._fn_post_journal_atomic()
        if getattr(self.db, "fail_issue_after_posting", False):
            self.db._tables["journal_entries"], self.db._tables["journal_lines"] = before_posting
            raise Exception("issue_note_atomic: the connection was lost")
        if doc is not None and (applied or applied_txn):
            doc[kind.moves_paise], doc["status"] = n(doc, kind.moves_paise) + applied, status
            if abroad:
                doc[kind.moves_txn] = n(doc, kind.moves_txn) + applied_txn
            own = "credit_note_id" if kind.table in ("credit_notes", "purchase_credit_notes") else "debit_note_id"
            self.db.seed(kind.table[:-1] + "_allocations", {"id": str(uuid.uuid4()), "firm_id": scope["firm_id"], own: note["id"], kind.document_fk: doc["id"],
                                                            "allocated_paise": applied, "allocated_txn": applied_txn if abroad else None})
        if p["exchange_paise"]:
            own_day = note.get("rate_basis") == "own_day_rate"
            self.db.seed("fx_adjustments", {**scope, "id": str(uuid.uuid4()), "kind": "realized", "document_type": kind.kind, "document_id": note["id"], "currency": note["txn_currency"],
                                            "original_rate": str(note["exchange_rate"]), "settlement_rate": str(note["books_rate"] if own_day else note["exchange_rate"]),
                                            "base_delta_paise": p["exchange_paise"], "journal_entry_id": entry_id,
                                            "rate_source": note.get("books_rate_source") if own_day else "document", "created_by": entry.get("created_by")})
        note.update({"status": "issued", "journal_entry_id": entry_id, "applied_paise": applied, "applied_txn": applied_txn if abroad else 0,
                     "party_paise": p["party_paise"] if abroad else None})
        return {"journal_entry_id": entry_id, "document_status": status}

    # Migration 1007: a party's credit paid back, that undone, and an application taken off its document. `tests/test_1007_*_pg.py` holds the real functions.
    _CREDITS = {"receipt": ("receipts", "customer_id", "receipt_allocations", "receipt_id", "client_sales_invoices", "sales_invoice_id"),
                "payment": ("purchase_payments", "vendor_id", "purchase_payment_allocations", "purchase_payment_id", "purchase_bills", "purchase_bill_id"),
                "credit_note": ("credit_notes", "customer_id", "credit_note_allocations", "credit_note_id", "client_sales_invoices", "sales_invoice_id"),
                "debit_note": ("debit_notes", "vendor_id", "debit_note_allocations", "debit_note_id", "purchase_bills", "purchase_bill_id")}

    def _credit(self, fn: str, kind: str, credit_id: str, scope: dict) -> tuple[dict, int, int]:
        """(the row, what is left in its currency, the rupees that is carried at)."""
        table, _party, allocations, fk, _documents, _document_fk = self._CREDITS[kind]
        row = next((r for r in self.db.rows(table) if r["id"] == credit_id and all(r.get(k) == v for k, v in scope.items())), None)
        if row is None:
            raise _DatabaseRefusal("42501", f"{fn}: {kind} {credit_id} is not part of this client's books")
        n = lambda r, column: int(r.get(column) or 0)                                                                        # noqa: E731
        if kind in ("credit_note", "debit_note"):
            carried = _GENERATED[table]["left_paise"](row)
            left = n(row, "txn_total") - n(row, "applied_txn")
        else:
            carried = n(row, "unallocated_paise")
            left = n(row, "txn_amount") - n(row, "refunded_txn") - sum(n(a, "allocated_txn") for a in self.db.rows(allocations) if a.get(fk) == credit_id and not a.get("is_voided"))
        return row, carried if str(row.get("txn_currency") or "INR").upper() == "INR" else left, carried

    def _move_credit(self, kind: str, row: dict, txn: int, carried: int, refund: bool) -> None:
        abroad = str(row.get("txn_currency") or "INR").upper() != "INR"
        add = lambda column, by: row.update({column: int(row.get(column) or 0) + by})                                          # noqa: E731
        if kind in ("credit_note", "debit_note"):
            add("applied_paise", carried)
            add("applied_txn", txn if abroad else 0)
            return
        add("unallocated_paise", -carried)
        add("refunded_paise", carried if refund else 0)
        add("refunded_txn", txn if refund and abroad else 0)

    def _fn_refund_party_credit_atomic(self):
        p, entry, lines = self.params["p_refund"], self.params["p_journal_entry"], self.params["p_journal_lines"]
        scope, moves = {k: p[k] for k in ("firm_id", "client_id")}, []
        for c in p["credits"]:
            row, left, carried = self._credit("refund_party_credit_atomic", c["kind"], c["id"], scope)
            if left != c["expect_left_txn"] or carried != c["expect_carried_paise"]:
                raise _DatabaseRefusal("VP001", "refund_party_credit_atomic: a credit changed while this was being prepared")
            if not 0 < c["txn"] <= left or not 0 <= c["carried_paise"] <= carried or (c["txn"] == left and c["carried_paise"] != carried):
                raise _DatabaseRefusal("P0001", "refund_party_credit_atomic: more is paid back than is left")
            moves.append((c, row))
        named = {k: p.get(k) for k in ("customer_id", "vendor_id") if p.get(k)}
        moved = sum(ln["debit_paise"] - ln["credit_paise"] for ln in lines if all(ln.get(k) == v for k, v in named.items())) * (1 if "customer_id" in named else -1)
        if len(named) != 1 or moved != sum(c["carried_paise"] for c in p["credits"]):
            raise _DatabaseRefusal("P0001", f"refund_party_credit_atomic: the entry moves the party by {moved}")
        entry_id = _Rpc(self.db, "post_journal_atomic", {"p_entry": entry, "p_lines": lines})._fn_post_journal_atomic()
        for c, row in moves:
            self._move_credit(c["kind"], row, c["txn"], c["carried_paise"], True)
            self.db.seed("party_refund_lines", {"id": str(uuid.uuid4()), "refund_id": p["id"], self._CREDITS[c["kind"]][3]: c["id"], "txn_amount": c["txn"],
                                                "carried_paise": c["carried_paise"]})
        given = moved - p["amount_paise"]
        self.db.seed("party_refunds", {**{k: v for k, v in p.items() if k not in ("credits", "audit_actor")}, "carried_paise": moved, "journal_entry_id": entry_id, "is_reversed": False})
        if given:
            self.db.seed("fx_adjustments", {**scope, "id": str(uuid.uuid4()), "kind": "realized", "document_type": "party_refund", "document_id": p["id"], "currency": p["txn_currency"],
                                            "base_delta_paise": given if "customer_id" in named else -given, "journal_entry_id": entry_id})
        return {"refund_id": p["id"], "journal_entry_id": entry_id}

    def _fn_reverse_party_refund_atomic(self):
        p = self.params["p_undo"]
        refund = next((r for r in self.db.rows("party_refunds") if r["id"] == p["id"] and r["firm_id"] == p["firm_id"]), None)
        if refund is None or refund.get("is_reversed"):
            raise _DatabaseRefusal("55000" if refund else "42501", f"reverse_party_refund_atomic: refund {p['id']} has been reversed already, or is not there")
        entry_id = _Rpc(self.db, "post_journal_atomic", {"p_entry": self.params["p_journal_entry"], "p_lines": self.params["p_journal_lines"]})._fn_post_journal_atomic()
        for line in [ln for ln in self.db.rows("party_refund_lines") if ln["refund_id"] == p["id"]]:
            kind = next(k for k, c in self._CREDITS.items() if line.get(c[3]))
            row, _left, _carried = self._credit("reverse_party_refund_atomic", kind, line[self._CREDITS[kind][3]], {"firm_id": p["firm_id"]})
            self._move_credit(kind, row, -line["txn_amount"], -line["carried_paise"], True)
        refund.update({"is_reversed": True, "reversed_on": p["reversed_on"], "reversal_entry_id": entry_id})
        return {"refund_id": p["id"], "journal_entry_id": entry_id}

    def _fn_take_back_application_atomic(self):
        p, entry = self.params["p_undo"], self.params["p_journal_entry"]
        _table, _party, allocations, fk, documents, document_fk = self._CREDITS[p["kind"]]
        applied = next((a for a in self.db.rows(allocations) if a["id"] == p["allocation_id"]), None)
        if applied is None or not applied.get("applied_on"):
            raise _DatabaseRefusal("42501", f"take_back_application_atomic: application {p['allocation_id']} is not part of this client's books")
        if applied.get("taken_back_on") or applied.get("is_voided"):
            raise _DatabaseRefusal("55000", "take_back_application_atomic: this application has been undone already")
        row, _left, _carried = self._credit("take_back_application_atomic", p["kind"], applied[fk], {"firm_id": p["firm_id"], "client_id": p["client_id"]})
        document = next(d for d in self.db.rows(documents) if d["id"] == applied[document_fk])
        paid = int(document.get("paid_paise") or 0) - applied["allocated_paise"]
        document.update({"paid_paise": paid, "paid_txn": int(document.get("paid_txn") or 0) - int(applied.get("allocated_txn") or 0),
                         "status": "partially_paid" if paid > 0 else "received" if documents == "purchase_bills" else "issued"})
        entry_id = None
        if applied["advance_paise"] != applied["allocated_paise"]:
            entry_id = _Rpc(self.db, "post_journal_atomic", {"p_entry": entry, "p_lines": self.params["p_journal_lines"]})._fn_post_journal_atomic()
        self._move_credit(p["kind"], row, -int(applied.get("allocated_txn") or 0), -applied["advance_paise"], False)
        applied.update({"taken_back_on": p["taken_back_on"], "take_back_entry_id": entry_id, **({"is_voided": True} if "is_voided" in applied or p["kind"] in ("receipt", "payment") else {})})
        return {"allocation_id": applied["id"], "journal_entry_id": entry_id, "document_id": document["id"], "document_no": document.get("invoice_no") or document.get("bill_no"),
                "new_status": document["status"]}

    # Migration 1009: a receipt or a payment undone, and a rupee one moved to other documents. `tests/test_1009_*_pg.py` holds the real functions.
    @staticmethod
    def _settlement_status(bills: bool, document: dict, paid: int) -> str:
        n = lambda column: int(document.get(column) or 0)                                                                    # noqa: E731
        worth, by_notes = (n("net_payable_paise") + n("credit_note_paise"), n("debited_paise")) if bills else (n("total_paise") + n("debit_note_paise"), n("credited_paise"))
        if document.get("status") in ("draft", "cancelled"):
            return document["status"]
        return "paid" if (bills or worth > 0) and paid + by_notes >= worth else "partially_paid" if paid > 0 else "received" if bills else "issued"

    def _settlement(self, fn: str, p: dict) -> tuple[dict, list, str, str, bool]:
        """(the row, its live allocations, the documents' table, the allocation's column naming one, whether they are bills)."""
        table, _party, allocations, fk, documents, document_fk = self._CREDITS[p["kind"]]
        row = next((r for r in self.db.rows(table) if r["id"] == p["id"] and r["firm_id"] == p["firm_id"] and r["client_id"] == p["client_id"]), None)
        if row is None:
            raise _DatabaseRefusal("42501", f"{fn}: {p['kind']} {p['id']} is not part of this client's books")
        return row, [a for a in self.db.rows(allocations) if a.get(fk) == p["id"] and not a.get("is_voided")], documents, document_fk, documents == "purchase_bills"

    def _fn_reverse_settlement_atomic(self):
        p, n = self.params["p_undo"], lambda r, column: int(r.get(column) or 0)
        row, live, documents, document_fk, bills = self._settlement("reverse_settlement_atomic", p)
        if row.get("is_reversed"):
            raise _DatabaseRefusal("55000", "reverse_settlement_atomic: it has been reversed already")
        if self.params["p_journal_entry"].get("reversal_of") != row.get("journal_entry_id"):
            raise _DatabaseRefusal("42501", "reverse_settlement_atomic: the entry does not reverse it")
        gives: dict = {}
        for a in live:
            paise, txn = gives.get(a[document_fk], (0, 0))
            gives[a[document_fk]] = (paise + n(a, "allocated_paise"), txn + n(a, "allocated_txn"))
        if bills and row.get("purchase_bill_id"):
            gives = {row["purchase_bill_id"]: (n(row, "amount_paise") + sum(n(f, "base_delta_paise") for f in self.db.rows("fx_adjustments")
                                                                         if f.get("document_type") == "purchase_payment" and f.get("document_id") == row["id"]), n(row, "txn_amount"))}
        entry_id = _Rpc(self.db, "post_journal_atomic", {"p_entry": self.params["p_journal_entry"], "p_lines": self.params["p_journal_lines"]})._fn_post_journal_atomic()
        for x in self.params.get("p_exchange") or []:
            _Rpc(self.db, "post_journal_atomic", {"p_entry": x["entry"], "p_lines": x["lines"]})._fn_post_journal_atomic()
        told = []
        for document_id, (paise, txn) in sorted(gives.items(), key=lambda kv: str(kv[0])):
            document = next((d for d in self.db.rows(documents) if d["id"] == document_id and d.get("client_id") == p["client_id"]), None)
            if document is None:
                continue
            paid = max(n(document, "paid_paise") - paise, 0)
            document.update({"paid_paise": paid, "paid_txn": max(n(document, "paid_txn") - txn, 0), "status": self._settlement_status(bills, document, paid)})
            told.append({"id": document_id, "status": document["status"]})
        for a in live:
            a["is_voided"] = True
        row.update({"is_reversed": True, "cheque_returned_on": p["reversed_on"] if p.get("cheque_returned") else None,
                    "cheque_return_reason": p.get("cheque_return_reason") if p.get("cheque_returned") else None})
        return {"id": row["id"], "journal_entry_id": entry_id, "documents": told}

    def _fn_reallocate_settlement_atomic(self):
        p, n = self.params["p_move"], lambda r, column: int(r.get(column) or 0)
        row, live, documents, document_fk, bills = self._settlement("reallocate_settlement_atomic", p)
        _table, party, allocations, fk, _documents, _document_fk = self._CREDITS[p["kind"]]
        wants = {a["document_id"]: a["allocated_paise"] for a in self.params["p_allocations"]}
        worth = n(row, "amount_paise") + (0 if bills else n(row, "tds_paise")) - n(row, "refunded_paise")
        if row.get("is_reversed") or sum(wants.values()) > worth:
            raise _DatabaseRefusal("VP001", "reallocate_settlement_atomic: it changed while this was being prepared")
        has: dict = {}
        for a in live:
            has[a[document_fk]] = has.get(a[document_fk], 0) + n(a, "allocated_paise")
        moves = []
        for document_id in sorted(set(has) | set(wants), key=str):
            by = wants.get(document_id, 0) - has.get(document_id, 0)
            if not by:
                continue
            document = next((d for d in self.db.rows(documents) if d["id"] == document_id and d.get("client_id") == p["client_id"]), None)
            if document is None:
                raise _DatabaseRefusal("42501", f"reallocate_settlement_atomic: document {document_id} is not part of this client's books")
            left = _GENERATED[documents]["outstanding_paise"](document)
            if by > 0 and (document.get("status") in ("draft", "cancelled") or by > left or (row.get(party) and document.get(party) != row.get(party))):
                raise _DatabaseRefusal("VP001", "reallocate_settlement_atomic: a document changed while this was being prepared")
            moves.append((document, by))
        for document, by in moves:
            if by > 0:
                self.db.seed(allocations, {"id": str(uuid.uuid4()), fk: row["id"], document_fk: document["id"], "allocated_paise": by, "is_voided": False})
            for a in reversed([a for a in live if a[document_fk] == document["id"]]):
                off = min(-by, n(a, "allocated_paise"))
                if off <= 0:
                    break
                by += off
                a["allocated_paise"] = n(a, "allocated_paise") - off
                if not a["allocated_paise"]:
                    self.db._tables[allocations].remove(a)
            paid = max(n(document, "paid_paise") + wants.get(document["id"], 0) - has.get(document["id"], 0), 0)
            document.update({"paid_paise": paid, "status": self._settlement_status(bills, document, paid)})
        row["unallocated_paise"] = worth - sum(wants.values())
        return {"id": row["id"], "unallocated_paise": row["unallocated_paise"]}

    def _fn_numbered_document_atomic(self):
        """Mirror migration 167 numbered_document_atomic: insert a numbered
        header + its lines atomically (trivially atomic in-memory). Returns
        the header row (dict), matching the real RPC's scalar jsonb return."""
        header_table = self.params["p_header_table"]
        header = dict(self.params["p_header"])
        lines_table = self.params["p_lines_table"]
        lines = self.params["p_lines"]
        fk_column = self.params["p_lines_fk_column"]

        header.setdefault("id", str(uuid.uuid4()))
        store = self.db._tables.setdefault(header_table, [])
        # The real RPC inserts into a real table, so the unique index applies —
        # this is how a numbering collision reaches services/numbering.py's retry.
        _enforce_unique(header_table, store, header)
        store.append(header)

        line_store = self.db._tables.setdefault(lines_table, [])
        for l in lines:
            lr = dict(l)
            lr[fk_column] = header["id"]
            lr.setdefault("id", str(uuid.uuid4()))
            line_store.append(lr)
        return header

    def _fn_settle_receipt_atomic(self):
        """Mirror migrations/160+162+235+574+781+782+785 settle_receipt_atomic: insert the journal
        header+lines, the receipt row, and every allocation's invoice update.
        The real function is one transaction, so a refusal part-way leaves
        nothing: this double takes back what it appended before it raises a
        refusal met in the allocation loop (`refuse`, below), which is what the
        retry of a foreign receipt is driven against. The real thing is proven
        against Postgres in test_a_receipt_posts_its_journal_row_and_allocations_in_one_transaction_pg.py
        and test_781_..._pg.py.
        Unlike post_journal_atomic, this does NOT dedupe/return-existing on a
        matching reference — the real function doesn't either (R2.12: a
        genuine collision must roll back and surface as an error, not silently
        attribute the request to someone else's committed row). Mirrors 162's
        balance/zero guard and per-invoice allocation aggregation too."""
        # The real function stores the columns of ITS INSERT INTO receipts and nothing else (migration 574 added id, bank_account_id and the three
        # Table 11A columns to a list that had dropped them for months while this double stored the whole payload, so no mock test could see it).
        # The list is read from the last migration that defines the function's body, so a key the service sends that the function drops is dropped
        # here too and a test reading it fails the way production would.
        from tests import _receipt_function_source
        stored_columns = set(_receipt_function_source.current_columns()[1])
        receipt = {k: v for k, v in self.params["p_receipt"].items() if k in stored_columns}
        entry = {k: v for k, v in self.params["p_journal_entry"].items() if k != "audit_actor"}     # migration 545 removes it first
        lines = self.params["p_journal_lines"]
        allocations = self.params["p_allocations"]

        total_debit = sum(int(l.get("debit_paise") or 0) for l in lines)
        total_credit = sum(int(l.get("credit_paise") or 0) for l in lines)
        if total_debit != total_credit:
            raise Exception(f"settle_receipt_atomic: journal imbalance debit={total_debit} credit={total_credit}")
        if total_debit == 0:
            raise Exception("settle_receipt_atomic: refusing to post a zero-value journal entry")

        entry.setdefault("id", str(uuid.uuid4()))
        self.db._tables.setdefault("journal_entries", []).append(entry)
        line_store = self.db._tables.setdefault("journal_lines", [])
        for position, l in enumerate(lines):
            lr = dict(l)
            lr["journal_entry_id"] = entry["id"]
            lr.setdefault("id", str(uuid.uuid4()))
            lr["line_order"] = position          # migration 781: the place the line held in the array
            line_store.append(lr)

        receipt["journal_entry_id"] = entry["id"]
        receipt.setdefault("id", str(uuid.uuid4()))
        self.db._tables.setdefault("receipts", []).append(receipt)

        invoices = self.db._tables.setdefault("client_sales_invoices", [])
        alloc_store = self.db._tables.setdefault("receipt_allocations", [])
        alloc_results = []
        # Migration 781: a receipt in a foreign currency settles each invoice in two amounts and compares what the caller read.
        ccy = (str(self.params["p_receipt"].get("txn_currency") or "").strip() or "INR").upper()
        foreign = ccy != "INR"
        by_invoice: dict = {}
        txn_by_invoice: dict = {}
        expect_by_invoice: dict = {}
        readings_by_invoice: dict = {}
        for a in allocations:
            allocated_paise = int(a.get("allocated_paise") or 0)
            allocated_txn = int(a.get("allocated_txn") or 0)
            if allocated_paise <= 0 and not (foreign and allocated_txn > 0):
                continue
            inv_id = a.get("sales_invoice_id")
            by_invoice[inv_id] = by_invoice.get(inv_id, 0) + allocated_paise
            txn_by_invoice[inv_id] = txn_by_invoice.get(inv_id, 0) + allocated_txn
            said = tuple(a.get(k) for k in ("expect_paid_paise", "expect_paid_txn", "expect_credited_paise", "expect_open_txn", "expect_open_paise"))
            expect_by_invoice.setdefault(inv_id, said)
            readings_by_invoice.setdefault(inv_id, set()).add(said)

        # The real function is one transaction: a refusal part-way leaves nothing. This double appends as it goes, so it remembers
        # what it has written and takes it back before it raises (the journal, its lines and the receipt are already in the tables).
        def refuse(message: str, code: str | None = None):
            self.db._tables["journal_entries"].remove(entry)
            self.db._tables["journal_lines"][:] = [l for l in self.db._tables["journal_lines"] if l.get("journal_entry_id") != entry["id"]]
            self.db._tables["receipts"].remove(receipt)
            alloc_store[:] = [r for r in alloc_store if r.get("receipt_id") != receipt["id"]]
            for inv, before in undo:
                inv.clear()
                inv.update(before)
            err = Exception(message)
            if code:
                err.code = code
            raise err
        undo: list = []

        for inv_id, allocated_paise in by_invoice.items():
            inv = next(
                (r for r in invoices
                 if r.get("id") == inv_id
                 and r.get("firm_id") == receipt.get("firm_id")
                 and r.get("client_id") == receipt.get("client_id")),
                None,
            )
            if inv is None:
                refuse(f"settle_receipt_atomic: invoice {inv_id} is not part of this client's books")
            if inv.get("customer_id") != receipt.get("customer_id"):
                # migration 785: one customer's receipt does not settle another customer's invoice
                refuse(f"settle_receipt_atomic: invoice {inv_id} was issued to another customer")
            # task #227 / migration 235: a draft invoice was never issued (no AR
            # journal exists to settle) and a cancelled one is terminal.
            if inv.get("status") in ("draft", "cancelled"):
                refuse(f"settle_receipt_atomic: invoice {inv_id} is {inv.get('status')} and cannot receive a payment")
            # A sales debit note (CGST Act §34(3)) increases what's collectible —
            # mirrors migration 211's patch to the real settle_receipt_atomic.
            total = int(inv.get("total_paise", 0)) + int(inv.get("debit_note_paise", 0) or 0)
            credited = int(inv.get("credited_paise", 0) or 0)
            paid = int(inv.get("paid_paise", 0) or 0)
            new_paid = paid + allocated_paise
            if foreign:
                # asked before any amount is judged, as the function does: a receipt that lost a race is told so
                allocated_txn = txn_by_invoice[inv_id]
                inv_ccy = (str(inv.get("txn_currency") or "").strip() or "INR").upper()
                open_txn, open_paise = (_GENERATED["client_sales_invoices"][c](inv) for c in ("txn_outstanding", "outstanding_paise"))
                paid_txn = int(inv.get("paid_txn") or 0)
                expect_paid, expect_paid_txn, expect_credited, expect_open_txn, expect_open_paise = expect_by_invoice[inv_id]
                if inv_ccy != ccy:
                    refuse(f"settle_receipt_atomic: the receipt is in {ccy} and invoice {inv_id} is billed in {inv_ccy}")
                if allocated_txn <= 0:
                    refuse(f"settle_receipt_atomic: the allocation to invoice {inv_id} names no foreign amount")
                if len(readings_by_invoice[inv_id]) > 1:
                    refuse(f"settle_receipt_atomic: the allocations to invoice {inv_id} do not agree about what was read of the invoice")
                if expect_paid is None or expect_paid_txn is None:
                    refuse(f"settle_receipt_atomic: the allocation to invoice {inv_id} does not say what was read of the invoice (expect_paid_paise, expect_paid_txn)")
                if (paid != int(expect_paid) or paid_txn != int(expect_paid_txn)
                        or (expect_credited is not None and credited != int(expect_credited))
                        or (expect_open_txn is not None and open_txn != int(expect_open_txn))          # migration 1006
                        or (expect_open_paise is not None and open_paise != int(expect_open_paise))):
                    refuse(f"settle_receipt_atomic: invoice {inv_id} changed while this receipt was being prepared", code="RC001")
            if not foreign and (str(inv.get("txn_currency") or "").strip() or "INR").upper() != "INR":
                # migration 782: a rupee receipt does not settle an invoice billed in a foreign currency
                refuse(f"settle_receipt_atomic: the receipt is in INR and invoice {inv_id} is billed in "
                       f"{(str(inv.get('txn_currency') or '').strip() or 'INR').upper()}")
            if new_paid + credited > total:
                refuse(f"settle_receipt_atomic: allocation to invoice {inv_id} exceeds its outstanding")
            if foreign:
                if allocated_txn > open_txn:
                    refuse(f"settle_receipt_atomic: allocation to invoice {inv_id} ({allocated_txn} in {ccy}) exceeds its outstanding")
                new_paid_txn = paid_txn + allocated_txn
                new_status = "paid" if allocated_txn >= open_txn else "partially_paid"
                undo.append((inv, dict(inv)))
                inv["paid_paise"] = new_paid
                inv["paid_txn"] = new_paid_txn
                inv["status"] = new_status
                alloc_store.append({
                    "id": str(uuid.uuid4()), "receipt_id": receipt["id"], "sales_invoice_id": inv_id,
                    "allocated_paise": allocated_paise, "allocated_txn": allocated_txn,
                })
                alloc_results.append({
                    "sales_invoice_id": inv_id, "allocated_paise": allocated_paise, "allocated_txn": allocated_txn,
                    "new_paid_paise": new_paid, "new_paid_txn": new_paid_txn, "new_status": new_status,
                })
                continue
            new_status = "paid" if new_paid + credited >= total else "partially_paid"
            undo.append((inv, dict(inv)))
            inv["paid_paise"] = new_paid
            inv["status"] = new_status
            alloc_row = {
                "id": str(uuid.uuid4()), "receipt_id": receipt["id"],
                "sales_invoice_id": inv_id, "allocated_paise": allocated_paise,
            }
            alloc_store.append(alloc_row)
            alloc_results.append({
                "sales_invoice_id": inv_id, "allocated_paise": allocated_paise,
                "new_paid_paise": new_paid, "new_status": new_status,
            })

        fx_delta = 0
        fx = self.params["p_receipt"].get("fx_adjustment")
        if foreign and isinstance(fx, dict):
            fx_delta = int(fx.get("base_delta_paise") or 0)
            if fx_delta != 0:
                self.db._tables.setdefault("fx_adjustments", []).append({
                    "id": str(uuid.uuid4()), "firm_id": receipt.get("firm_id"), "client_id": receipt.get("client_id"),
                    "kind": "realized", "document_type": "receipt", "document_id": receipt["id"], "currency": ccy,
                    "settlement_rate": fx.get("settlement_rate"), "base_delta_paise": fx_delta,
                    "journal_entry_id": entry["id"], "rate_source": fx.get("rate_source"), "created_by": fx.get("created_by"),
                })

        return {
            "receipt_id": receipt["id"],
            "journal_entry_id": entry["id"],
            "receipt": dict(receipt),
            "allocations": alloc_results,
            "realized_fx_paise": fx_delta,
        }

    def _fn_settle_payment_atomic(self):
        """Mirror migration 784 settle_payment_atomic: the entry and its lines, the payment row, each bill's settlement, the allocation
        rows of a payment across several bills and a foreign payment's realised exchange difference, together or not at all. The real
        function is one transaction, so a refusal part-way leaves nothing: this double takes back what it appended before it raises
        (`refuse`). The real thing is proven against Postgres in test_784_a_supplier_payment_is_recorded_in_one_transaction_pg.py.
        Like the receipt function it does not return an existing entry for a number already taken: a duplicate is an error."""
        from tests import _payment_function_source as src
        payload = self.params["p_payment"]
        unknown = set(payload) - src.PURCHASE_PAYMENT_COLUMNS - src.NOT_THE_ROWS
        if unknown:
            # the real INSERT is built from the payload's keys: a key that is no column fails the whole call (42703)
            err = Exception(f'column "{sorted(unknown)[0]}" of relation "purchase_payments" does not exist')
            err.code = "42703"
            raise err
        payment = {**src.COLUMN_DEFAULTS, **{k: v for k, v in payload.items() if k not in src.NOT_THE_ROWS}}
        entry = {k: v for k, v in self.params["p_journal_entry"].items() if k != "audit_actor"}     # migration 545 removes it first
        lines = self.params["p_journal_lines"]
        allocations = self.params.get("p_allocations") or []

        if not payment.get("id"):
            raise Exception("settle_payment_atomic: the payment carries no id")
        if str(entry.get("source_id") or "") != str(payment["id"]):
            raise Exception("settle_payment_atomic: the entry does not name this payment as its source")
        if payload.get("is_reversed"):
            raise Exception("settle_payment_atomic: a payment is not recorded as already reversed")
        total_debit = sum(int(l.get("debit_paise") or 0) for l in lines)
        total_credit = sum(int(l.get("credit_paise") or 0) for l in lines)
        if total_debit != total_credit:
            raise Exception(f"settle_payment_atomic: journal imbalance debit={total_debit} credit={total_credit}")
        if total_debit == 0:
            raise Exception("settle_payment_atomic: refusing to post a zero-value journal entry")

        payments = self.db._tables.setdefault("purchase_payments", [])
        # the real tables' unique keys: a number already taken fails the whole call
        _enforce_unique("purchase_payments", payments, payment)

        entry.setdefault("id", str(uuid.uuid4()))
        self.db._tables.setdefault("journal_entries", []).append(entry)
        line_store = self.db._tables.setdefault("journal_lines", [])
        for position, l in enumerate(lines):
            lr = dict(l)
            lr["journal_entry_id"] = entry["id"]
            lr.setdefault("id", str(uuid.uuid4()))
            lr["line_order"] = position
            line_store.append(lr)
        payment["journal_entry_id"] = entry["id"]
        payments.append(payment)

        bills = self.db._tables.setdefault("purchase_bills", [])
        alloc_store = self.db._tables.setdefault("purchase_payment_allocations", [])
        alloc_results = []
        ccy = (str(payload.get("txn_currency") or "").strip() or "INR").upper()
        foreign = ccy != "INR"
        single = payment.get("purchase_bill_id")
        by_bill: dict = {}
        txn_by_bill: dict = {}
        readings: dict = {}
        for a in allocations:
            allocated_paise = int(a.get("allocated_paise") or 0)
            allocated_txn = int(a.get("allocated_txn") or 0)
            if allocated_paise <= 0 and not (foreign and allocated_txn > 0):
                continue
            bill_id = a.get("purchase_bill_id")
            by_bill[bill_id] = by_bill.get(bill_id, 0) + allocated_paise
            txn_by_bill[bill_id] = txn_by_bill.get(bill_id, 0) + allocated_txn
            readings.setdefault(bill_id, []).append(tuple(a.get(k) for k in ("expect_paid_paise", "expect_paid_txn", "expect_debited_paise", "expect_open_txn", "expect_open_paise")))

        undo: list = []
        fx = payload.get("fx_adjustment")
        fx_delta = int(fx.get("base_delta_paise") or 0) if foreign and isinstance(fx, dict) else 0

        def refuse(message: str, code: str | None = None):
            self.db._tables["journal_entries"].remove(entry)
            self.db._tables["journal_lines"][:] = [l for l in self.db._tables["journal_lines"] if l.get("journal_entry_id") != entry["id"]]
            payments.remove(payment)
            alloc_store[:] = [r for r in alloc_store if r.get("purchase_payment_id") != payment["id"]]
            for bill, before in undo:
                bill.clear()
                bill.update(before)
            err = Exception(message)
            if code:
                err.code = code
            raise err

        for bill_id in sorted(by_bill, key=str):          # the real function locks the bills in one order
            allocated_paise = by_bill[bill_id]
            allocated_txn = txn_by_bill[bill_id]
            bill = next((r for r in bills if r.get("id") == bill_id and r.get("firm_id") == payment.get("firm_id")
                         and r.get("client_id") == payment.get("client_id")), None)
            if bill is None:
                refuse(f"settle_payment_atomic: bill {bill_id} is not part of this client's books")
            if single and bill_id != single:
                refuse(f"settle_payment_atomic: the payment names bill {single} and its settlement names bill {bill_id}")
            if bill.get("vendor_id") != payment.get("vendor_id"):
                refuse(f"settle_payment_atomic: bill {bill_id} was raised by another supplier")
            if bill.get("status") in ("draft", "cancelled"):
                refuse(f"settle_payment_atomic: bill {bill_id} is {bill.get('status')} and cannot be paid")
            if allocated_paise < 0:
                refuse(f"settle_payment_atomic: the allocation to bill {bill_id} relieves a negative amount")
            paid = int(bill.get("paid_paise") or 0)
            debited = int(bill.get("debited_paise") or 0)
            payable = int(bill.get("net_payable_paise") or 0) + int(bill.get("credit_note_paise") or 0)
            bill_ccy = (str(bill.get("txn_currency") or "").strip() or "INR").upper()
            open_txn, open_paise = (_GENERATED["purchase_bills"][c](bill) for c in ("txn_outstanding", "outstanding_paise"))
            paid_txn = int(bill.get("paid_txn") or 0)
            new_paid = paid + allocated_paise
            if foreign:
                expect_paid, expect_paid_txn, expect_debited, expect_open_txn, expect_open_paise = readings[bill_id][0]
                if bill_ccy != ccy:
                    refuse(f"settle_payment_atomic: the payment is in {ccy} and bill {bill_id} is billed in {bill_ccy}")
                if allocated_txn <= 0:
                    refuse(f"settle_payment_atomic: the allocation to bill {bill_id} names no foreign amount")
                if len(set(readings[bill_id])) > 1:
                    refuse(f"settle_payment_atomic: the allocations to bill {bill_id} do not agree about what was read of the bill")
                if expect_paid is None or expect_paid_txn is None:
                    refuse(f"settle_payment_atomic: the allocation to bill {bill_id} does not say what was read of the bill (expect_paid_paise, expect_paid_txn)")
                if (paid != int(expect_paid) or paid_txn != int(expect_paid_txn)
                        or (expect_debited is not None and debited != int(expect_debited))
                        or (expect_open_txn is not None and open_txn != int(expect_open_txn))          # migration 1006
                        or (expect_open_paise is not None and open_paise != int(expect_open_paise))):
                    refuse(f"settle_payment_atomic: bill {bill_id} changed while this payment was being prepared", code="VP001")
            elif bill_ccy != "INR":
                refuse(f"settle_payment_atomic: the payment is in rupees and bill {bill_id} is billed in {bill_ccy}")
            if new_paid + debited > payable:
                refuse(f"settle_payment_atomic: allocation to bill {bill_id} ({allocated_paise} paise) exceeds its outstanding")
            undo.append((bill, dict(bill)))
            if foreign:
                if allocated_txn > open_txn:
                    refuse(f"settle_payment_atomic: allocation to bill {bill_id} ({allocated_txn} in {ccy}) exceeds its outstanding")
                if single and allocated_txn != int(payload.get("txn_amount") or 0):
                    refuse("settle_payment_atomic: a payment that names its bill settles it for the payment's whole foreign amount")
                if single and allocated_paise != int(payload.get("amount_paise") or 0) + fx_delta:
                    refuse("settle_payment_atomic: a payment that names its bill relieves it of the cash paid plus the exchange difference")
                new_paid_txn = paid_txn + allocated_txn
                new_status = "paid" if allocated_txn >= open_txn else "partially_paid"
                bill["paid_paise"], bill["paid_txn"], bill["status"] = new_paid, new_paid_txn, new_status
                if not single:
                    alloc_store.append({"id": str(uuid.uuid4()), "purchase_payment_id": payment["id"], "purchase_bill_id": bill_id,
                                        "allocated_paise": allocated_paise, "allocated_txn": allocated_txn, "is_voided": False})
                alloc_results.append({"purchase_bill_id": bill_id, "allocated_paise": allocated_paise, "allocated_txn": allocated_txn,
                                      "new_paid_paise": new_paid, "new_paid_txn": new_paid_txn, "new_status": new_status})
                continue
            if single and allocated_paise != int(payload.get("amount_paise") or 0):
                refuse("settle_payment_atomic: a payment that names its bill settles it for the payment's whole amount")
            new_status = "paid" if new_paid + debited >= payable else "partially_paid"
            bill["paid_paise"], bill["status"] = new_paid, new_status
            if not single:
                alloc_store.append({"id": str(uuid.uuid4()), "purchase_payment_id": payment["id"], "purchase_bill_id": bill_id,
                                    "allocated_paise": allocated_paise, "is_voided": False})
            alloc_results.append({"purchase_bill_id": bill_id, "allocated_paise": allocated_paise, "new_paid_paise": new_paid,
                                  "new_status": new_status})

        if single and len(by_bill) != 1:
            refuse(f"settle_payment_atomic: the payment names bill {single} and settles nothing against it")
        discount = int(payment.get("discount_paise") or 0)
        left = int(payment.get("amount_paise") or 0) + discount - sum(by_bill.values())
        if not foreign and int(payment.get("unallocated_paise") or 0) != left:
            refuse("settle_payment_atomic: the payment says a figure is left of it that its amount and discount less its allocations is not "
                   f"({payment.get('unallocated_paise')} paise are left of it and {left} are)")
        if discount and (foreign or int(payment.get("unallocated_paise") or 0)):
            refuse("settle_payment_atomic: a discount received is taken on rupee bills it settles in full")

        if foreign and isinstance(fx, dict):
            if fx_delta != 0:
                self.db._tables.setdefault("fx_adjustments", []).append({
                    "id": str(uuid.uuid4()), "firm_id": payment.get("firm_id"), "client_id": payment.get("client_id"),
                    "kind": "realized", "document_type": "purchase_payment", "document_id": payment["id"], "currency": ccy,
                    "settlement_rate": fx.get("settlement_rate"), "base_delta_paise": fx_delta,
                    "journal_entry_id": entry["id"], "rate_source": fx.get("rate_source"), "created_by": fx.get("created_by"),
                })

        return {
            "payment_id": payment["id"],
            "journal_entry_id": entry["id"],
            "payment": dict(payment),
            "allocations": alloc_results,
            "realized_fx_paise": fx_delta,
        }

    def _fn_file_it_declaration(self):
        """Mirror migration 548 `file_it_declaration`: ONE filing of an employee's Form 12BB, returning the declaration's id.

        The SQL runs in one transaction under a row lock; in memory that is trivially true, EXCEPT that a refusal must leave
        nothing behind, so every check is made before anything is written. The refusals carry the SQLSTATE and the message the
        database sends, as the client's `APIError` shape (`message`, `code`), because the service maps them by those two."""
        from postgrest.exceptions import APIError

        def refuse(code, message):
            raise APIError({"message": message, "code": code, "hint": None, "details": None})

        decl = dict(self.params.get("p_declaration") or {})
        items = self.params.get("p_items")
        items = [] if items is None else items
        refuse_verified = bool(self.params.get("p_refuse_verified"))
        firm, client = decl.get("firm_id") or None, decl.get("client_id") or None
        employee, fy = decl.get("employee_id") or None, decl.get("fy") or None
        if not (firm and client and employee and fy):
            refuse("22023", "file_it_declaration: a declaration names its firm, client, employee and year")
        if not isinstance(items, list):
            refuse("22023", "file_it_declaration: the lines must be a JSON array")
        if not any(str(e.get("id")) == str(employee) and str(e.get("firm_id")) == str(firm) and str(e.get("client_id")) == str(client)
                   for e in self.db.rows("payroll_employees")):
            refuse("42501", f"file_it_declaration: employee {employee} is not an employee of client {client} of firm {firm}")
        for it in items:
            if not it.get("section"):
                refuse("23502", 'null value in column "section" of relation "payroll_it_declaration_items" violates not-null constraint')

        now = datetime.now(timezone.utc).isoformat()
        heads = self.db.rows("payroll_it_declarations")
        head = next((h for h in heads if str(h.get("employee_id")) == str(employee) and h.get("fy") == fy
                     and str(h.get("firm_id")) == str(firm)), None)
        if head is not None and head.get("proofs_verified") and refuse_verified:
            refuse("P0001", f"declaration_verified: the declaration for {fy} is verified and is not the employee's to change")

        fields = {
            "regime": decl.get("regime") or "new", "status": "submitted",
            "rent_paid_declared_paise": int(decl.get("rent_paid_declared_paise") or 0), "rent_paid_verified_paise": 0,
            "landlord_name": decl.get("landlord_name") or "", "landlord_address": decl.get("landlord_address") or "",
            "landlord_pan": decl.get("landlord_pan") or "", "rent_is_metro": bool(decl.get("rent_is_metro")),
            "lta_declared_paise": int(decl.get("lta_declared_paise") or 0), "lta_verified_paise": 0,
            "home_loan_interest_declared_paise": int(decl.get("home_loan_interest_declared_paise") or 0),
            "home_loan_interest_verified_paise": 0,
            "lender_name": decl.get("lender_name") or "", "lender_pan": decl.get("lender_pan") or "",
            "other_income_declared_paise": int(decl.get("other_income_declared_paise") or 0),
            "house_property_loss_declared_paise": int(decl.get("house_property_loss_declared_paise") or 0),
            "other_tds_declared_paise": int(decl.get("other_tds_declared_paise") or 0),
            "other_tcs_declared_paise": int(decl.get("other_tcs_declared_paise") or 0),
            "proofs_verified": False, "verified_at": None, "verified_by": None, "submitted_at": now, "updated_at": now,
        }
        if head is None:
            head = self.db.seed("payroll_it_declarations", {"firm_id": firm, "client_id": client, "employee_id": employee,
                                                           "fy": fy, **fields})
        else:
            head.update(fields)
        declaration_id = head["id"]

        # The lines are replaced wholesale: whatever the declaration held is gone, the lines given are all it holds.
        self.db._tables["payroll_it_declaration_items"] = [
            r for r in self.db.rows("payroll_it_declaration_items")
            if not (str(r.get("declaration_id")) == str(declaration_id) and str(r.get("firm_id")) == str(firm))]
        for it in items:
            self.db.seed("payroll_it_declaration_items", {
                "firm_id": firm, "declaration_id": declaration_id, "section": it["section"], "label": it.get("label") or "",
                "amount_declared_paise": int(it.get("amount_declared_paise") or 0), "amount_verified_paise": 0,
                "status": "declared", "proof_reference": it.get("proof_reference") or "",
                "proof_attachments": it.get("proof_attachments") or []})
        return declaration_id

    def _fn_save_bill_of_materials(self):
        """Mirror migration 812 `save_bill_of_materials`: create a recipe, or update a LIVE one of this firm and client whose
        finished item is unchanged, and replace its components in the order given, returning the id. Every check is made before
        anything is written, as the one transaction would leave nothing behind. The refusals carry the words the function raises,
        which `services/bill_of_materials_service` reads. The trigger's own check (the client's goods) is the service's to ask
        first, and is not repeated here."""
        from decimal import Decimal
        from postgrest.exceptions import APIError

        def refuse(code, message):
            raise APIError({"message": message, "code": code, "hint": None, "details": None})

        p = self.params
        firm, client, recipe = p["p_firm_id"], p["p_client_id"], p.get("p_recipe_id")
        components = p.get("p_components")
        if not isinstance(components, list) or not components:
            refuse("23514", "recipe_needs_a_component")
        now = datetime.now(timezone.utc).isoformat()
        name = str(p["p_name"]).strip()
        notes = (str(p.get("p_notes")).strip() or None) if p.get("p_notes") is not None else None
        heads = self.db.rows("bills_of_materials")
        if recipe is None:
            head = self.db.seed("bills_of_materials", {
                "firm_id": firm, "client_id": client, "finished_item_id": p["p_finished_item_id"], "name": name,
                "output_quantity": Decimal(str(p["p_output_quantity"])), "notes": notes, "archived_at": None,
                "archived_by": None, "created_by": p.get("p_actor"), "created_at": now, "updated_by": p.get("p_actor"),
                "updated_at": now})
        else:
            head = next((h for h in heads if str(h["id"]) == str(recipe) and h["firm_id"] == firm and h["client_id"] == client
                         and h.get("archived_at") is None), None)
            if head is None:
                refuse("P0002", "recipe_not_found")
            if str(head["finished_item_id"]) != str(p["p_finished_item_id"]):
                refuse("23514", "recipe_makes_another_item")
            head.update({"name": name, "output_quantity": Decimal(str(p["p_output_quantity"])), "notes": notes,
                         "updated_by": p.get("p_actor"), "updated_at": now})
        self.db._tables["bill_of_materials_components"] = [
            r for r in self.db.rows("bill_of_materials_components") if str(r.get("bill_of_materials_id")) != str(head["id"])]
        for n, c in enumerate(components, 1):
            self.db.seed("bill_of_materials_components", {
                "firm_id": firm, "client_id": client, "bill_of_materials_id": head["id"], "line_no": n,
                "component_item_id": c["component_item_id"], "quantity": Decimal(str(c["quantity"])),
                "notes": (str(c.get("notes")).strip() or None) if c.get("notes") is not None else None, "created_at": now})
        return head["id"]


    def _fn_save_production_voucher(self):
        """Mirror migration 813 `save_production_voucher`: create a draft run, or update a DRAFT of this firm and client, and replace
        its components and costs in the order given, returning the id; `conversion_paise` is the sum of the costs. The refusals
        carry the words the function raises. A number already taken by this firm and client is the unique violation the API
        retries on."""
        from decimal import Decimal
        from postgrest.exceptions import APIError

        def refuse(code, message):
            raise APIError({"message": message, "code": code, "hint": None, "details": None})

        p = self.params
        firm, client, run = p["p_firm_id"], p["p_client_id"], p.get("p_voucher_id")
        components, costs, outputs = p.get("p_components"), p.get("p_costs") or [], p.get("p_outputs") or []
        if not isinstance(components, list) or not components:
            refuse("23514", "run_needs_a_component")
        now = datetime.now(timezone.utc).isoformat()
        conversion = sum(int(c["amount_paise"]) for c in costs)
        fields = {"production_date": p["p_production_date"], "bill_of_materials_id": p.get("p_bill_of_materials_id"),
                  "finished_item_id": p["p_finished_item_id"], "quantity_produced": Decimal(str(p["p_quantity_produced"])),
                  "conversion_paise": conversion,
                  "notes": (str(p.get("p_notes")).strip() or None) if p.get("p_notes") is not None else None,
                  "updated_by": p.get("p_actor"), "updated_at": now}
        heads = self.db.rows("production_vouchers")
        if run is None:
            number = str(p["p_voucher_no"]).strip()
            if any(h["firm_id"] == firm and h["client_id"] == client and h["voucher_no"] == number for h in heads):
                refuse("23505", "duplicate key value violates unique constraint \"production_vouchers_number_per_client\"")
            head = self.db.seed("production_vouchers", {
                "firm_id": firm, "client_id": client, "voucher_no": number, "status": "draft", "components_value_paise": None,
                "output_value_paise": None, "output_movement_id": None, "journal_entry_id": None, "posting_stopped": None,
                "created_by": p.get("p_actor"), "created_at": now, "posted_by": None, "posted_at": None, "reversal_reason": None,
                "reversal_output_movement_id": None, "reversal_journal_entry_id": None, "reversed_by": None, "reversed_at": None,
                "other_outputs_value_paise": None, **fields})
        else:
            head = next((h for h in heads if str(h["id"]) == str(run) and h["firm_id"] == firm and h["client_id"] == client
                         and h.get("status") == "draft"), None)
            if head is None:
                refuse("P0002", "run_not_a_draft")
            head.update(fields)
        for table in ("production_voucher_components", "production_voucher_costs", "production_voucher_outputs"):
            self.db._tables[table] = [r for r in self.db.rows(table) if str(r.get("production_voucher_id")) != str(head["id"])]
        for n, c in enumerate(components, 1):
            self.db.seed("production_voucher_components", {
                "firm_id": firm, "client_id": client, "production_voucher_id": head["id"], "line_no": n,
                "component_item_id": c["component_item_id"], "quantity": Decimal(str(c["quantity"])), "value_paise": None,
                "movement_id": None, "reversal_movement_id": None, "created_at": now})
        for n, c in enumerate(costs, 1):
            self.db.seed("production_voucher_costs", {
                "firm_id": firm, "client_id": client, "production_voucher_id": head["id"], "line_no": n,
                "account_id": c["account_id"], "description": str(c["description"]).strip(),
                "amount_paise": int(c["amount_paise"]), "created_at": now})
        for n, o in enumerate(outputs, 1):
            self.db.seed("production_voucher_outputs", {
                "firm_id": firm, "client_id": client, "production_voucher_id": head["id"], "line_no": n,
                "output_item_id": o["output_item_id"], "kind": o["kind"], "quantity": Decimal(str(o["quantity"])),
                "value_paise": int(o["value_paise"]), "basis": str(o["basis"]).strip(), "movement_id": None,
                "reversal_movement_id": None, "created_at": now})
        return head["id"]

# --------------------------------------------------------------------------- #
#  Standard chart of accounts (system keys the journal service resolves)
# --------------------------------------------------------------------------- #
# phase2_journal_service._find_account resolves by system_account_key first,
# then by account_name ILIKE. Seed both so either resolution path works.
STANDARD_COA: list[tuple[str, str]] = [
    ("ar",             "Trade Receivables"),
    ("ap",             "Trade Payables"),
    ("revenue",        "Sales Revenue"),
    ("bank",           "Bank Account"),
    ("gst_cgst",       "GST Output - CGST"),
    ("gst_sgst",       "GST Output - SGST"),
    ("gst_igst",       "GST Output - IGST"),
    ("gst_input",      "GST Input Tax Credit"),
    ("tds_receivable", "TDS Receivable"),
    ("tds_payable",    "TDS Payable"),
    ("tcs_payable",    "TCS Payable"),
    ("fx_realized",    "Foreign Exchange Gain/Loss (Realized)"),
    ("fx_unrealized",  "Foreign Exchange Gain/Loss (Unrealized)"),
    (None,             "Purchases"),
    (None,             "Professional Fees Expense"),
    ("gst_deducted_payable", "GST Deducted at Source Payable"),
    ("gst_deducted_by_customers", "GST Deducted by Customers"),
]


def seed_standard_coa(db: FakeDB, firm_id: str, client_id: str) -> dict[str, str]:
    """Seed a standard COA for (firm, client). Returns {system_key_or_name: id}."""
    ids: dict[str, str] = {}
    for key, name in STANDARD_COA:
        row = db.seed("chart_of_accounts", {
            "firm_id": firm_id,
            "client_id": client_id,
            "system_account_key": key,
            "account_name": name,
            "is_active": True,
        })
        ids[key or name] = row["id"]
    return ids


def trial_balance(db: FakeDB, firm_id: str, client_id: str) -> dict[str, int]:
    """
    Sum posted journal_lines for (firm, client) into total debit / credit (paise).
    A correct double-entry ledger must have total_debit == total_credit.
    """
    entry_ids = {
        e["id"] for e in db.rows("journal_entries")
        if e.get("firm_id") == firm_id and e.get("client_id") == client_id
        and e.get("is_posted", True)
    }
    total_debit = sum(
        int(l.get("debit_paise", 0)) for l in db.rows("journal_lines")
        if l.get("journal_entry_id") in entry_ids
    )
    total_credit = sum(
        int(l.get("credit_paise", 0)) for l in db.rows("journal_lines")
        if l.get("journal_entry_id") in entry_ids
    )
    return {"total_debit_paise": total_debit, "total_credit_paise": total_credit}


def account_balance(db: FakeDB, account_id: str) -> int:
    """Net (debit - credit) paise posted to a single account across all entries."""
    return sum(
        int(l.get("debit_paise", 0)) - int(l.get("credit_paise", 0))
        for l in db.rows("journal_lines")
        if l.get("account_id") == account_id
    )


def coa_id(db: FakeDB, firm_id: str, system_key: str, client_id: Optional[str] = None) -> Optional[str]:
    """Look up a seeded COA account id by system_account_key (for balance asserts). With `client_id`, the account of that client's own
    chart: since migration 827 the posting kernel asks the key within the client's chart, so in a firm with two seeded clients the
    first match firm-wide is the OTHER client's account."""
    for r in db.rows("chart_of_accounts"):
        if r.get("firm_id") == firm_id and r.get("system_account_key") == system_key and (client_id is None or r.get("client_id") == client_id):
            return r["id"]
    return None


def _noop(*_a, **_k):
    return None


def wire_e2e(monkeypatch, db: FakeDB, router_modules: list) -> None:
    """
    Route the real code paths at `router_modules` to the shared FakeDB and flip
    them out of mock mode, then neutralise incidental side-effects (audit log,
    timeline, locked-period validation, HSN-preference learning) so the cycle
    asserts ACCOUNTING state, not I/O plumbing. Journals DO post for real.
    """
    import core.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    monkeypatch.setattr(sc, "get_service_supabase", lambda: db)

    # Journals must actually post (else reconciliation can't be asserted).

    from tests import seams
    for mod in seams.widened(router_modules):
        if hasattr(mod, "log_event"):
            monkeypatch.setattr(mod, "log_event", _noop)
        if hasattr(mod, "_record_hsn_preferences"):
            monkeypatch.setattr(mod, "_record_hsn_preferences", _noop)
        # Side-effect singletons: patch the methods on the shared object so every
        # module that imported the same singleton is covered.
        if hasattr(mod, "timeline_service"):
            for m in ("log", "log_timeline_event"):
                if hasattr(mod.timeline_service, m):
                    monkeypatch.setattr(mod.timeline_service, m, _noop)
        if hasattr(mod, "period_validation_service"):
            if hasattr(mod.period_validation_service, "validate_posting_date"):
                monkeypatch.setattr(
                    mod.period_validation_service, "validate_posting_date", _noop
                )
