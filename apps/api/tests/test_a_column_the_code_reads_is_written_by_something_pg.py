"""A column the code or a screen reads is written by something (POST-A-023).

THE RULE. A switch, a date or a link that nothing can set is a feature that can never run, and every test of it passes because the test sets it. ACC-19 was two such switches; run over the code as it
stood that day (commit 411ff324), this check names both, and the exchange-rate table nobody could add a rate to. Run for the first time on 31-12-2026 it named a client's financial-year start (three
places asked for it and always fell to the default), the older portal link, a quotation's invoice, and the firm's "escalation rules", which the settings screen offered a mail for.

`tests/_column_writers.py` says what counts as a read and a write and what it cannot see. What is read and rightly has no writer is a line of `fixtures/columns_nothing_writes.txt`, held both ways.

The first tests below need no database: they show the reader each shape a write takes, and that the shape missing is a finding.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests import _frontend_select_parser as browser
from tests._column_writers import Column, Database, read_and_never_written, written_by_the_database

API = Path(__file__).resolve().parents[1]
WEB = API.parent / "web"
LIST = API / "tests" / "fixtures" / "columns_nothing_writes.txt"
REASONS = {"history", "seeded", "export-only", "never-deleted"}

NOT_OURS = {"tests", "__pycache__", "venv", ".venv", "migrations"}


def _sources() -> dict[str, str]:
    return {p.relative_to(API).as_posix(): p.read_text(encoding="utf-8") for p in sorted(API.rglob("*.py")) if not NOT_OURS & set(p.relative_to(API).parts)}


def _listed() -> dict[tuple[str, str], str]:
    out = {}
    for line in LIST.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            table, column, reason, note = (p.strip() for p in line.split("|", 3))
            assert reason in REASONS and note and (table, column) not in out, line
            out[(table, column)] = reason
    return out


# ── The reader itself ─────────────────────────────────────────────────────────

CLIENTS = {"clients": {"id": Column("gen_random_uuid()"), "firm_id": Column(), "name": Column(), "wants_it": Column("false"), "made_at": Column("now()"), "size": Column(fills_itself=True)}}
READER = 'def ask(db):\n    return db.table("clients").select("id, name, wants_it, made_at, size").eq("firm_id", "f")\n'
CREATE = 'def create(db):\n    db.table("clients").insert({"firm_id": "f", "name": "n"})\n'


def _found(extra: dict[str, str] | None = None, db: Database | None = None, **kw) -> set[tuple[str, str]]:
    return set(read_and_never_written({"services/reader.py": READER, "routers/clients.py": CREATE, **(extra or {})}, db or Database(CLIENTS), **kw))


def test_a_switch_with_a_constant_default_that_nothing_sets_is_found():
    """ACC-19's shape. A clock, a new id and a generated column are the database's own writes; `false` is not."""
    assert _found() == {("clients", "wants_it")}


@pytest.mark.parametrize("write", [
    'def on(db):\n    db.table("clients").update({"wants_it": True}).eq("id", "c")\n',
    'def on(db):\n    row = {}\n    row["wants_it"] = True\n    db.table("clients").update(row).eq("id", "c")\n',
    'def on(db, answers):\n    db.table("clients").update({**answers}).eq("id", "c")\n\nclass Answers:\n    wants_it: bool\n',
    'def on(db, body):\n    db.table("clients").update({k: getattr(body, k) for k in ("name", "wants_it")}).eq("id", "c")\n',
    'def on(db):\n    kept = db.table("clients")\n    kept.update(dict(wants_it=True)).eq("id", "c")\n',
    'SWITCH = "wants_it"\n\ndef on(db):\n    db.table("clients").update({SWITCH: True}).eq("id", "c")\n',
    'def on(db, what):\n    db.table("clients").update({f"wants_{what}": True}).eq("id", "c")\n',
], ids=["a dict", "a key set on a row", "a model spread", "a list copied by name", "a builder in a variable", "a constant", "an f-string"])
def test_each_way_a_payload_is_built_is_a_write(write):
    assert _found({"routers/switches.py": write}) == set()


def test_a_payload_built_in_a_module_the_writer_imports_is_a_write_and_one_built_nowhere_near_is_not():
    update = 'from domain.switches import payload\n\ndef on(db):\n    db.table("clients").update(payload()).eq("id", "c")\n'
    assert _found({"routers/switches.py": update, "domain/switches.py": 'def payload():\n    return {"wants_it": True}\n'}) == set()
    assert _found({"services/another.py": 'def shape():\n    return {"wants_it": True}\n'}) == {("clients", "wants_it")}, "the same word in a dict of something else is not a write"


def test_what_a_function_or_a_trigger_writes_is_a_write_and_a_function_that_takes_json_is_followed_to_its_caller():
    sets = Database(CLIENTS, {"f": "BEGIN UPDATE public.clients c SET name = 'x', wants_it = true WHERE c.id = p_id; END"})
    assert _found(db=sets) == set()
    assert _found(db=Database(CLIENTS, {"t": "BEGIN NEW.wants_it := true; RETURN NEW; END"}, [("clients", "t")])) == set()
    assert _found(db=Database(CLIENTS, {"t": "BEGIN NEW.wants_it := true; RETURN NEW; END"})) == {("clients", "wants_it")}, "a trigger function on no table writes nothing"
    whole = Database(CLIENTS, {"save_client": "BEGIN INSERT INTO public.clients SELECT * FROM jsonb_populate_record(NULL::public.clients, p_row); END"})
    assert _found(db=whole) == {("clients", "wants_it")}
    assert _found({"services/save.py": 'def save(db):\n    db.rpc("save_client", {"p_row": {"wants_it": True}})\n'}, whole) == set()


def test_the_columns_an_insert_an_upsert_and_an_update_name_are_read_out_of_a_function():
    named, handed = written_by_the_database(Database({"a": {}, "b": {}}, {"f": """
        INSERT INTO public.a (x, y) VALUES (1, 2) ON CONFLICT (x) DO UPDATE SET y = excluded.y, z = greatest(a.z, 1);
        -- UPDATE a SET ghost = 1;
        UPDATE b SET (p, q) = (SELECT 1, 2), r = coalesce(b.r, 0) WHERE true;"""}))
    assert named == {("a", "x"), ("a", "y"), ("a", "z"), ("b", "p"), ("b", "q"), ("b", "r")} and not handed


def test_a_name_taken_off_a_whole_row_is_a_read_where_one_table_alone_has_it():
    whole = 'def ask(db):\n    row = db.table("clients").select("*").execute().data[0]\n    return row.get("wants_it"), row["name"]\n'
    db = Database({**CLIENTS, "vendors": {"name": Column()}})
    assert set(read_and_never_written({"services/reader.py": whole}, db)) == {("clients", "wants_it")}, "`name` is a column of two tables, so whose it is cannot be told"
    assert not read_and_never_written({"services/other.py": 'def ask(answers):\n    return answers.get("wants_it")\n'}, db), "a dict of no table's"


def test_a_screens_read_counts():
    assert set(read_and_never_written({}, Database(CLIENTS), [("clients", "wants_it")])) == {("clients", "wants_it")}


# ── The product ───────────────────────────────────────────────────────────────

_ADMIN = os.environ.get("HARNESS_PG")
needs_postgres = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")


def _rows(dsn: str, sql: str) -> list[list[str]]:
    r = subprocess.run(["psql", dsn, "-X", "-At", "-F", "\x1f", "-R", "\x1e", "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [line.split("\x1f") for line in r.stdout.rstrip("\n").split("\x1e") if line]


@pytest.fixture(scope="module")
def database(pg_template) -> Database:
    admin, name = _ADMIN.strip(), f"colw_{uuid.uuid4().hex[:12]}"
    subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";'], check=True)
    dsn = f"{admin} dbname={name}"
    try:
        tables: dict[str, dict[str, Column]] = {}
        for table, column, default, itself in _rows(dsn, """
                SELECT c.relname, a.attname, coalesce(pg_get_expr(d.adbin, d.adrelid), ''), a.attgenerated <> '' OR a.attidentity <> ''
                FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
                WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped"""):
            tables.setdefault(table, {})[column] = Column(default, itself == "t")
        functions = {name: source for name, source in _rows(dsn, "SELECT proname, prosrc FROM pg_proc WHERE pronamespace = 'public'::regnamespace")}
        triggers = [(t, f) for t, f in _rows(dsn, """SELECT DISTINCT c.relname, p.proname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_proc p ON p.oid = t.tgfoid
                                                    WHERE c.relnamespace = 'public'::regnamespace AND NOT t.tgisinternal""")]
        yield Database(tables, functions, triggers)
    finally:
        subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'])


@needs_postgres
def test_every_column_that_is_read_is_written_or_on_the_list(database):
    screens = {(t, c) for _, t, c in (*browser.scan(WEB)[0], *browser.scan_filters(WEB))}
    assert len(screens) > 300 and len(database.tables) > 300, "the reader stopped seeing the screens or the schema"
    found = read_and_never_written(_sources(), database, screens)
    listed = _listed()
    whole = {t for t, c in listed if c == "*"}
    new = {f"{t}.{c}": sorted(who) for (t, c), who in found.items() if t not in whole and (t, c) not in listed}
    assert not new, ("read, and nothing found writes it. If nobody can set it, the feature behind it can never run: give it a writer, or stop reading it. If the reader missed the writer, teach "
                     f"tests/_column_writers.py that shape: {new}")
    stale = sorted(f"{t}.{c}" for t, c in listed if ((t, c) not in found if c != "*" else not any(t == ft for ft, _ in found)))
    assert not stale, f"on the list, and now written or no longer read. Take the line off: {stale}"


@needs_postgres
def test_a_table_listed_whole_has_no_writer_at_all(database):
    """`table | *` says nothing writes the table. If a route began to, one column of it with no writer would pass unread."""
    named, handed = written_by_the_database(Database(database.tables, database.functions))      # a trigger that stamps `updated_at` puts no row there
    whole = sorted(t for t, c in _listed() if c == "*")
    assert not [t for t in whole if handed.get(t) or any(t == table for table, _ in named)]
    from tests._column_writers import _constants, _Module
    import ast
    trees = {path: ast.parse(text) for path, text in _sources().items()}
    constants = _constants(trees.values())
    writes = {t for tree in trees.values() for t in _Module(tree, constants).writes}
    assert len(writes) > 200 and not writes & set(whole), sorted(writes & set(whole))
