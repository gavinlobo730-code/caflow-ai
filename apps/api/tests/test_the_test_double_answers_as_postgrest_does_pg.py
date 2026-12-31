"""The shared in-memory database double answers as PostgREST does, question by question (POST-A-040).

`tests/e2e_harness.FakeDB` stands in for the database in some six hundred test files, so where it answers otherwise than production, a test of any of them can pass
over a fault. Each case here is one shape of question the server asks, put through the SAME client library to a real PostgREST (`tests/_real_rest.py`) and to the
double, over the same rows; the two answers must be equal, and where the real one refuses, the double must.

What it found on the day it was written, all put right in the double: `neq`, `not in` and `not eq` leave out a row whose column is empty; a number asked for as text
is a number; two stamps written with different offsets are compared as instants; `like` minds capitals and `ilike` a backslash; a read stops at a thousand rows;
`maybe_single` refuses two; an insert answers every column of the table, and one row of several that leaves out a column another has is sent a null for it and not
the default; and a table embedded in another is joined, filtered and cut down to the columns asked for.

NOT COMPARED: foreign keys and check constraints (the double has none), row security, and the database functions, which each have a test of their own.
"""
from __future__ import annotations

import json
import os
import shutil
from typing import Any, Callable

import pytest

from tests import e2e_harness, production_types
from tests._real_rest import MAX_ROWS, rest  # noqa: F401 - the fixture
from tests.e2e_harness import FakeDB

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

T, L = "harness_shapes", "harness_shapes_lines"
BEFORE_POSTGREST = f"""
CREATE TABLE public.{T} (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), k int NOT NULL UNIQUE, n bigint, s text, b boolean, d date, at timestamptz, tags text[],
                         j jsonb, q numeric(10,3), kind text NOT NULL DEFAULT 'plain', left_paise bigint GENERATED ALWAYS AS (coalesce(n, 0) * 2) STORED);
CREATE TABLE public.{L} (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), shape_id uuid REFERENCES public.{T}(id), k int NOT NULL, paise bigint);
GRANT ALL ON public.{T}, public.{L} TO service_role;
"""
ROWS: list[dict[str, Any]] = [
    dict(k=1, n=100, s="Apex", b=True, d="2026-04-01", at="2026-04-01T18:40:00+00:00", tags=["a", "b"], j={"x": 1}, q=1.5),
    dict(k=2, n=200, s="apex", b=False, d="2026-04-02", at="2026-04-02T00:00:00+00:00", tags=["b"], j={"x": 2}, q=2),
    dict(k=3, n=None, s=None, b=None, d=None, at=None, tags=None, j=None, q=None),
    dict(k=4, n=300, s="A_x%", b=True, d="2026-05-01", at="2026-05-01T00:00:00+00:00", tags=[], j={}, q=0.125),
    dict(k=5, n=200, s="b, c", b=None, d="2026-04-02", at="2026-04-02T05:30:00+05:30", tags=["c"], j=[1, 2], q=2.0),
    dict(k=6, n=-5, s="", b=False, d="2025-12-31", at="2025-12-31T18:29:59+00:00", tags=["a"], j="t", q=-1),
]
LINES = ((1, 1, 10), (2, 1, 20), (3, 2, 30), (4, 4, 5), (5, None, 40))   # (k, the parent's k, paise)
SHAPE = f"""SELECT json_object_agg(column_name, json_build_object('type', data_type, 'nullable', is_nullable, 'default', coalesce(column_default, '')))
              FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '{T}'"""

Ask = Callable[[Any], Any]


def _read(db: Any) -> Any:
    return db.table(T).select("*")


#: Which rows come back. The order is nobody's, so none is compared.
FILTERS: dict[str, Ask] = {
    "eq": lambda db: _read(db).eq("n", 200),
    "eq text": lambda db: _read(db).eq("s", "apex"),
    "eq bool": lambda db: _read(db).eq("b", True),
    "eq a number as text": lambda db: _read(db).eq("n", "200"),
    "eq empty text": lambda db: _read(db).eq("s", ""),
    "neq leaves out the empty": lambda db: _read(db).neq("n", 200),
    "neq bool": lambda db: _read(db).neq("b", True),
    "neq text": lambda db: _read(db).neq("s", "Apex"),
    "gt": lambda db: _read(db).gt("n", 100),
    "gte": lambda db: _read(db).gte("n", 100),
    "lt": lambda db: _read(db).lt("n", 200),
    "lte": lambda db: _read(db).lte("n", 200),
    "a day gte": lambda db: _read(db).gte("d", "2026-04-02"),
    "a day lt": lambda db: _read(db).lt("d", "2026-04-02"),
    "a stamp gte": lambda db: _read(db).gte("at", "2026-04-02T00:00:00+00:00"),
    "a stamp lt, in Indian time": lambda db: _read(db).lt("at", "2026-04-02T05:30:00+05:30"),
    "a stamp lte a day": lambda db: _read(db).lte("at", "2026-04-02"),
    "in": lambda db: _read(db).in_("n", [100, 300]),
    "in nothing": lambda db: _read(db).in_("n", []),
    "in text with a comma": lambda db: _read(db).in_("s", ["b, c", "Apex"]),
    "not in": lambda db: _read(db).not_.in_("n", [100]),
    "not eq": lambda db: _read(db).not_.eq("n", 200),
    "is null": lambda db: _read(db).is_("s", "null"),
    "is None": lambda db: _read(db).is_("s", None),
    "is true, as text": lambda db: _read(db).is_("b", "true"),
    "is true": lambda db: _read(db).is_("b", True),
    "not is null": lambda db: _read(db).not_.is_("s", "null"),
    "like": lambda db: _read(db).like("s", "Ap%"),
    "ilike": lambda db: _read(db).ilike("s", "ap%"),
    "ilike one character": lambda db: _read(db).ilike("s", "a_ex"),
    "ilike with stars": lambda db: _read(db).ilike("s", "*pe*"),
    "ilike with a backslash": lambda db: _read(db).ilike("s", "a\\_x\\%"),
    "or": lambda db: _read(db).or_("n.eq.100,s.is.null"),
    "or of an and": lambda db: _read(db).or_("and(n.gte.200,d.lt.2026-05-01),k.eq.6"),
    "or of an in": lambda db: _read(db).or_('n.in.(100,300),s.eq.""'),
    "or of an ilike": lambda db: _read(db).or_("s.ilike.*pex*,k.eq.3"),
    "or of a comparison with the empty": lambda db: _read(db).or_("n.neq.200,k.eq.3"),
    "or of a not": lambda db: _read(db).or_("n.not.is.null,k.eq.3"),
    "contains": lambda db: _read(db).contains("tags", ["a"]),
    "contains nothing": lambda db: _read(db).contains("tags", []),
    "overlaps": lambda db: _read(db).overlaps("tags", ["a", "c"]),
    "a generated column": lambda db: _read(db).eq("left_paise", 400),
    "two filters": lambda db: _read(db).eq("n", 200).eq("d", "2026-04-02"),
    "nobody": lambda db: _read(db).eq("n", 999),
    "some columns": lambda db: db.table(T).select("k, n").eq("n", 200),
}
#: Which rows, in which order, and how many it says there are.
ORDERED: dict[str, Ask] = {
    "order": lambda db: _read(db).order("k"),
    "order down": lambda db: _read(db).order("k", desc=True),
    "order, the empty last": lambda db: _read(db).order("n").order("k"),
    "order down, the empty first": lambda db: _read(db).order("n", desc=True).order("k"),
    "order down, the empty last": lambda db: _read(db).order("n.desc.nullslast").order("k"),
    "order by a column not read": lambda db: db.table(T).select("s").order("k", desc=True),
    "limit": lambda db: _read(db).order("k").limit(2),
    "limit nil": lambda db: _read(db).order("k").limit(0),
    "range": lambda db: _read(db).order("k").range(1, 3),
    "range past the end": lambda db: _read(db).order("k").range(4, 40),
    "range beyond the end": lambda db: _read(db).order("k").range(40, 50),
    "count": lambda db: db.table(T).select("k", count="exact").gt("n", 0).order("k").limit(1),
    "single": lambda db: _read(db).eq("k", 1).single(),
    "maybe single": lambda db: _read(db).eq("k", 1).maybe_single(),
    "maybe single of nobody": lambda db: _read(db).eq("k", 99).maybe_single(),
    "limit one, single": lambda db: _read(db).order("k").limit(1).single(),
}
REFUSED: dict[str, Ask] = {
    "single of nobody": lambda db: _read(db).eq("k", 99).single(),
    "single of two": lambda db: _read(db).eq("n", 200).single(),
    "maybe single of two": lambda db: _read(db).eq("n", 200).maybe_single(),
}
EMBEDS: dict[str, Ask] = {
    "a parent": lambda db: db.table(L).select(f"k, {T}(k, s)"),
    "a parent that must pass": lambda db: db.table(L).select(f"k, {T}!inner(k)").gte(f"{T}.n", 200),
    "a parent filtered and not required": lambda db: db.table(L).select(f"k, {T}(k)").gte(f"{T}.n", 200),
    "two filters on a parent": lambda db: db.table(L).select(f"*, {T}!inner(k, n)").gte(f"{T}.n", 100).is_(f"{T}.b", "true").gt("k", 1),
    "lines": lambda db: db.table(T).select(f"k, {L}(k, paise)"),
    "lines under a name": lambda db: db.table(T).select(f"k, lines:{L}(k)").eq("k", 2),
    "only those with a line that passes": lambda db: db.table(T).select(f"k, {L}!inner(k)").gt(f"{L}.paise", 15),
    "lines filtered and not required": lambda db: db.table(T).select(f"k, {L}(k)").gt(f"{L}.paise", 15),
    "a line's parent's lines": lambda db: db.table(L).select(f"k, of:{T}(k, lines:{L}(k))"),
    "a count of those that must pass": lambda db: db.table(L).select(f"k, {T}!inner(k)", count="exact").gte(f"{T}.n", 200).order("k").limit(1),
}
#: What a write answers, and what the table holds after it.
WRITES: dict[str, list[Ask]] = {
    "insert answers the row with its defaults": [lambda db: db.table(T).insert({"k": 20, "n": 7})],
    "insert several alike": [lambda db: db.table(T).insert([{"k": 21, "n": 1}, {"k": 22, "n": 2}])],
    "insert several, each with a column of its own": [lambda db: db.table(T).insert([{"k": 23, "n": 1}, {"k": 24, "s": "x"}])],
    "insert several, one leaving out a column that has a default and may not be null": [lambda db: db.table(T).insert([{"k": 25, "kind": "x"}, {"k": 26}])],
    "insert a second of a unique one": [lambda db: db.table(T).insert({"k": 1})],
    "insert without a column that may not be null": [lambda db: db.table(T).insert({"n": 1})],
    "insert a column that is not there": [lambda db: db.table(T).insert({"k": 27, "nothing": 1})],
    "insert a day into a number": [lambda db: db.table(T).insert({"k": 28, "n": "2026-04-01"})],
    "update": [lambda db: db.table(T).update({"n": 9}).eq("k", 1)],
    "update nobody": [lambda db: db.table(T).update({"n": 9}).eq("k", 99)],
    "update leaves out the empty": [lambda db: db.table(T).update({"s": "z"}).neq("n", 200)],
    "delete": [lambda db: db.table(T).delete().eq("k", 6)],
    "delete the empty": [lambda db: db.table(T).delete().is_("n", "null")],
    "upsert": [lambda db: db.table(T).upsert({"k": 2, "s": "again"}, on_conflict="k")],
    "upsert several": [lambda db: db.table(T).upsert([{"k": 2, "s": "again"}, {"k": 40, "s": "new"}], on_conflict="k")],
    "upsert by the primary key": [lambda db: db.table(T).upsert({"id": "00000000-0000-0000-0000-000000000009", "k": 41}),
                                  lambda db: db.table(T).upsert({"id": "00000000-0000-0000-0000-000000000009", "k": 42})],
}


@pytest.fixture(autouse=True)
def the_double_knows_the_two_tables(rest, monkeypatch):  # noqa: F811
    """What the schema snapshot, the unique keys, the generated columns and the joins say of the product's own tables, said of these."""
    monkeypatch.setitem(production_types._SCHEMA, T, json.loads(rest.sql(SHAPE)))
    monkeypatch.setitem(e2e_harness._UNIQUE, T, [("k",)])
    monkeypatch.setitem(e2e_harness._GENERATED, T, {"left_paise": lambda r: int(r.get("n") or 0) * 2})
    monkeypatch.setitem(e2e_harness.RELATIONS, (L, T), ("shape_id", "id", False))
    monkeypatch.setitem(e2e_harness.RELATIONS, (T, L), ("id", "shape_id", True))


@pytest.fixture(scope="module")
def pair(rest):  # noqa: F811
    """The real database and the double, holding the same rows."""
    db, double = rest.service(), FakeDB()
    db.table(T).insert(ROWS).execute()
    of = {r["k"]: r["id"] for r in db.table(T).select("k, id").execute().data}
    db.table(L).insert([{"k": k, "shape_id": of.get(parent), "paise": paise} for k, parent, paise in LINES]).execute()
    for table in (T, L):
        for row in db.table(table).select("*").execute().data:
            double.seed(table, row)
    return db, double


def _said(ask: Ask, db: Any) -> tuple:
    try:
        answer = ask(db).execute()
        return "ok", answer.data, answer.count
    except Exception as e:  # noqa: BLE001 - what is compared is whether it refuses
        return "refused", type(e).__name__, str(e)[:160]


def _in_order_of_k(value: Any) -> Any:
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return sorted((_in_order_of_k(v) for v in value), key=lambda r: str(r.get("k")))
    return {k: _in_order_of_k(v) for k, v in value.items()} if isinstance(value, dict) else value


@pytest.mark.parametrize("name", [*FILTERS, *EMBEDS])
def test_the_same_rows_come_back(pair, name):
    real, double = (_said({**FILTERS, **EMBEDS}[name], db) for db in pair)
    assert real[0] == "ok", real
    assert (_in_order_of_k(double[1]), double[2]) == (_in_order_of_k(real[1]), real[2])


@pytest.mark.parametrize("name", ORDERED)
def test_the_same_rows_come_back_in_the_same_order(pair, name):
    real, double = (_said(ORDERED[name], db) for db in pair)
    assert real[0] == "ok", real
    assert double == real


@pytest.mark.parametrize("name", REFUSED)
def test_what_postgrest_refuses_to_read_the_double_refuses(pair, name):
    assert [_said(REFUSED[name], db)[0] for db in pair] == ["refused", "refused"]


@pytest.mark.parametrize("name", WRITES)
def test_a_write_answers_the_same_and_leaves_the_same(pair, name):
    db = pair[0]
    held, lines = db.table(T).select("*").execute().data, db.table(L).select("*").execute().data
    double = FakeDB()
    for row in held:
        double.seed(T, row)

    def without_ids(rows: list[dict]) -> list[dict]:
        return _in_order_of_k([{k: v for k, v in r.items() if k != "id"} for r in rows])

    try:
        for ask in WRITES[name]:
            real, said = _said(ask, db), _said(ask, double)
            assert said[0] == real[0], (real, said)
            if real[0] == "ok":
                assert without_ids(said[1]) == without_ids(real[1])
        assert without_ids(double.rows(T)) == without_ids(db.table(T).select("*").execute().data)
    finally:
        db.table(L).delete().gt("k", 0).execute()
        db.table(T).delete().gt("k", 0).execute()
        db.table(T).insert([{k: v for k, v in r.items() if k != "left_paise"} for r in held]).execute()
        db.table(L).insert(lines).execute()


def test_the_double_stops_at_the_same_number_of_rows():
    double = FakeDB()
    for n in range(MAX_ROWS + 5):
        double.seed(T, {"k": n})
    assert len(double.table(T).select("*").execute().data) == MAX_ROWS == e2e_harness.MAX_ROWS


def test_the_double_works_out_the_columns_the_database_works_out(rest):  # noqa: F811
    def columns(where: str) -> set[str]:
        return set(rest.sql(f"SELECT table_name || '.' || column_name FROM information_schema.columns WHERE table_schema = 'public' AND {where}").splitlines())
    assert columns(f"is_generated = 'ALWAYS' AND table_name <> '{T}'") == {f"{t}.{c}" for t, cols in e2e_harness._GENERATED.items() if t != T for c in cols}
    assert columns("is_identity = 'YES'") == {f"{t}.{c}" for t, cols in production_types.IDENTITY.items() for c in cols}


def test_what_the_double_removes_with_a_row_the_database_removes_too(rest):  # noqa: F811
    cascades = {tuple(line.split()) for line in rest.sql("""
        SELECT c.confrelid::regclass || ' ' || c.conrelid::regclass || ' ' || a.attname FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] WHERE c.contype = 'f' AND c.confdeltype = 'c'""").splitlines()}
    assert {(parent, child, column) for parent, kids in e2e_harness._GOES_WITH.items() for child, column in kids} <= cascades


def test_the_double_joins_two_tables_by_the_key_the_database_has(rest):  # noqa: F811
    keys = {tuple(line.split()) for line in rest.sql("""
        SELECT c.conrelid::regclass || ' ' || c.confrelid::regclass || ' ' || a.attname FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] WHERE c.contype = 'f' AND cardinality(c.conkey) = 1""").splitlines()}
    wrong = {pair: column for pair, column in e2e_harness._TIED_BY.items() if (*pair, column) not in keys}
    assert not wrong, f"no such key: {wrong}"
