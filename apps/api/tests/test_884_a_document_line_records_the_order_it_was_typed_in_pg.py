"""Migration 884 on real PostgreSQL (POST-A-801).

WHAT IS PROVEN HERE
    * A line of each of the six documents takes a place as it is written, rising in the order the statement names the lines, through each of the
      three doors: a plain insert, a note's numbering function and a draft's later save. An update leaves the place alone.
    * The premise: before the migration the lines all hold 0 and an update moves a line to the end of the page.
    * The lines already written are numbered 1 to n within their document in the order they were shown in, those of an ISSUED document included,
      and nothing else about them changes. The triggers put aside for that are back.
    * The signed-in role cannot take a number, the API can. The migration runs twice, and its rollback puts the tables back.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

P = "88400000-0000-0000-0000-0000000000"
F, C, CUSTOMER, VENDOR = f"{P}f1", f"{P}c1", f"{P}b1", f"{P}b2"
#: lines table -> (its document's table, the column that points at it, the document's number, its date, its party, `replace_draft_document_lines`' word)
DOCUMENTS = {
    "client_sales_invoice_lines": ("client_sales_invoices", "sales_invoice_id", "invoice_no", "invoice_date", ("customer_id", CUSTOMER), "sales_invoice"),
    "purchase_bill_lines": ("purchase_bills", "bill_id", "bill_no", "bill_date", ("vendor_id", VENDOR), "purchase_bill"),
    "credit_note_lines": ("credit_notes", "credit_note_id", "credit_note_no", "credit_note_date", ("customer_id", CUSTOMER), "credit_note"),
    "debit_note_lines": ("debit_notes", "debit_note_id", "debit_note_no", "debit_note_date", ("vendor_id", VENDOR), "debit_note"),
    "sales_debit_note_lines": ("sales_debit_notes", "debit_note_id", "debit_note_no", "debit_note_date", ("customer_id", CUSTOMER), "sales_debit_note"),
    "purchase_credit_note_lines": ("purchase_credit_notes", "credit_note_id", "credit_note_no", "credit_note_date", ("vendor_id", VENDOR), "purchase_credit_note"),
}
NUMBERED = [t for t in DOCUMENTS if t not in ("client_sales_invoice_lines", "purchase_bill_lines")]
TYPED = ["Rods", "Angles", "Channels", "Bolts", "Nuts"]


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("884_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1", "-f", "-"], input=sql, capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    out = _psql(dsn, sql)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m884_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("harness PostgreSQL not reachable")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 884 did not apply, so everything below would pass vacuously"
        _one(dsn, f"""
            INSERT INTO public.firms (id, name, email) VALUES ('{F}', 'Firm', 'f@example.com');
            INSERT INTO public.clients (id, firm_id, client_name, entity_type) VALUES ('{C}', '{F}', 'Client', 'Private Limited');
            INSERT INTO public.customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{F}', '{C}', 'Buyer');
            INSERT INTO public.vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{F}', '{C}', 'Seller');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _header(dsn: str, lines_table: str, status: str = "draft") -> str:
    table, _fk, number, day, (party, party_id), _word = DOCUMENTS[lines_table]
    return _one(dsn, f"""INSERT INTO public.{table} (firm_id, client_id, {party}, {number}, {day}, status)
        VALUES ('{F}', '{C}', '{party_id}', 'D-{uuid.uuid4().hex[:8]}', '2026-06-10', '{status}') RETURNING id;""")


def _insert(dsn: str, lines_table: str, doc: str, words: list[str]) -> None:
    fk = DOCUMENTS[lines_table][1]
    _one(dsn, f"SET ROLE service_role; INSERT INTO public.{lines_table} ({fk}, description, quantity, rate_paise) VALUES "
         + ", ".join(f"('{doc}', '{w}', 1, 100)" for w in words) + ";")


def _shown(dsn: str, lines_table: str, doc: str) -> list[str]:
    """The lines as every reader asks for them."""
    return _one(dsn, f"SELECT description FROM public.{lines_table} WHERE {DOCUMENTS[lines_table][1]} = '{doc}' ORDER BY sort_order;").splitlines()


def _touch(dsn: str, lines_table: str, doc: str, word: str) -> None:
    _one(dsn, f"UPDATE public.{lines_table} SET unit = 'KGS' WHERE {DOCUMENTS[lines_table][1]} = '{doc}' AND description = '{word}';")


@pytest.mark.parametrize("lines_table", DOCUMENTS)
def test_a_line_keeps_its_place_through_an_insert_and_an_update(db, lines_table):
    doc = _header(db, lines_table)
    _insert(db, lines_table, doc, TYPED)
    places = [int(n) for n in _one(db, f"SELECT sort_order FROM public.{lines_table} WHERE {DOCUMENTS[lines_table][1]} = '{doc}' ORDER BY sort_order;").splitlines()]
    assert len(set(places)) == 5 and places[0] > 1_000_000
    for word in ("Rods", "Channels"):
        _touch(db, lines_table, doc, word)
    assert _shown(db, lines_table, doc) == TYPED


@pytest.mark.parametrize("lines_table", NUMBERED)
def test_a_notes_first_save_through_the_numbering_function_keeps_the_order(db, lines_table):
    table, fk, number, day, (party, party_id), _word = DOCUMENTS[lines_table]
    header = {"firm_id": F, "client_id": C, party: party_id, number: f"N-{uuid.uuid4().hex[:8]}", day: "2026-06-10", "status": "draft"}
    lines = [{"description": w, "quantity": 1, "rate_paise": 100} for w in TYPED]
    doc = _one(db, f"""SET ROLE service_role;
        SELECT public.numbered_document_atomic('{table}', $j${json.dumps(header)}$j$::jsonb, '{lines_table}', $j${json.dumps(lines)}$j$::jsonb, '{fk}') ->> 'id';""")
    _touch(db, lines_table, doc, "Rods")
    assert _shown(db, lines_table, doc) == TYPED


@pytest.mark.parametrize("lines_table", DOCUMENTS)
def test_a_drafts_later_save_takes_the_order_it_was_sent_in(db, lines_table):
    doc = _header(db, lines_table)
    _insert(db, lines_table, doc, TYPED)
    turned = [{"description": w, "quantity": 1, "rate_paise": 100} for w in reversed(TYPED)]
    answer = json.loads(_one(db, f"""SET ROLE service_role;
        SELECT public.replace_draft_document_lines('{DOCUMENTS[lines_table][5]}', '{doc}', '{F}', $j${json.dumps(turned)}$j$::jsonb);"""))
    assert _shown(db, lines_table, doc) == TYPED[::-1]
    # What the save replaced is named in its own order, so the edit record compares line with line.
    assert [ln["description"] for ln in sorted(answer["replaced"], key=lambda ln: ln["sort_order"])] == TYPED


def test_the_signed_in_role_cannot_take_a_number_and_the_api_can(db):
    refused = _psql(db, "SET ROLE authenticated; SELECT nextval('public.document_line_order_seq');")
    assert refused.returncode != 0 and "permission denied for sequence" in refused.stderr
    assert int(_one(db, "SET ROLE service_role; SELECT nextval('public.document_line_order_seq');")) > 1_000_000


@contextmanager
def _somebody_else_at_work():
    """A transaction left open in ANOTHER database of the server. The room an old version of a row takes is not given out again while one is."""
    held = subprocess.Popen(["psql", f"{_ADMIN.strip()} dbname=postgres", "-X", "-q", "-tA"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        held.stdin.write("BEGIN; SELECT txid_current();\n")
        held.stdin.flush()
        assert held.stdout.readline().strip().isdigit()
        yield
    finally:
        held.communicate("ROLLBACK;\n", timeout=30)


#: Where the two updated lines are found: one of them at the end, or both.
ONE_MOVED, BOTH_MOVED = ["Angles", "Channels", "Bolts", "Nuts", "Rods"], ["Angles", "Bolts", "Nuts", "Rods", "Channels"]


@pytest.mark.parametrize("busy", [False, True])
@pytest.mark.parametrize("lines_table", ["client_sales_invoice_lines", "debit_note_lines"])
def test_lines_written_before_it_are_numbered_as_they_were_shown_and_the_guards_come_back(db, lines_table, busy):
    assert _run_file(db, _file(True)).returncode == 0
    had = _one(db, f"SELECT count(*) FROM information_schema.columns WHERE table_name = '{lines_table}' AND column_name = 'sort_order';")
    assert had == ("1" if lines_table == "client_sales_invoice_lines" else "0")
    # The database cleans a table by itself, at a moment of its own, and may read the same lines another way once it has. Not in the middle of this.
    _one(db, f"ALTER TABLE public.{lines_table} SET (autovacuum_enabled = false);")
    first, second = _header(db, lines_table), _header(db, lines_table)
    _insert(db, lines_table, first, TYPED)
    _insert(db, lines_table, second, ["Alone"])
    fk = DOCUMENTS[lines_table][1]
    asked = f"SELECT description FROM public.{lines_table} WHERE {fk} = '{first}'" + (" ORDER BY sort_order;" if had == "1" else ";")
    # The premise. A line updated where its page has no room goes to the end; the room it leaves lets the next one stay in its place, unless
    # anybody anywhere on the server has a transaction open. So the order the rows are "kept" in is not one thing, and the migration has to
    # ask for the lines the way the page does.
    _insert(db, lines_table, _header(db, lines_table), ["Another line"] * 400)
    with _somebody_else_at_work() if busy else nullcontext():
        _touch(db, lines_table, first, "Rods")
        _touch(db, lines_table, first, "Channels")
    before = _one(db, asked).splitlines()
    # Another test beside this one may be the somebody else, so only the busy case has one answer.
    assert before == BOTH_MOVED if busy else before in (ONE_MOVED, BOTH_MOVED)
    _one(db, f"UPDATE public.{DOCUMENTS[lines_table][0]} SET status = 'issued' WHERE id = '{first}';")
    kept = f"SELECT md5(string_agg((to_jsonb(l) - 'sort_order')::text, ',' ORDER BY id)) FROM public.{lines_table} l;"
    was = _one(db, kept)

    for _ in range(2):  # and it runs twice
        out = _run_file(db, _file(False))
        assert out.returncode == 0, out.stderr
    assert _shown(db, lines_table, first) == before, "each line stands where the page showed it"
    assert _one(db, f"SELECT string_agg(sort_order::text, ',' ORDER BY sort_order) FROM public.{lines_table} WHERE {fk} = '{first}';") == "1,2,3,4,5"
    assert _one(db, f"SELECT sort_order FROM public.{lines_table} WHERE {fk} = '{second}';") == "1"
    assert _one(db, kept) == was, "nothing else about a line changed"
    assert _one(db, f"SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.{lines_table}'::regclass AND NOT tgisinternal AND tgenabled <> 'O';") == "0"


def test_every_table_of_document_lines_records_the_order(db):
    """The rule: a table whose name ends in the lines of a document people read has a column that says where a line stands, filled as it is written
    by a default or by the route. A new one is found here."""
    rows = _one(db, """SELECT c.table_name || '|' || coalesce(max(CASE WHEN c.column_name IN ('sort_order', 'line_order') THEN c.column_default END), 'NONE')
        FROM information_schema.columns c WHERE c.table_schema = 'public' AND c.table_name ~ '(invoice|bill|note)_lines$' GROUP BY c.table_name;""").splitlines()
    held = dict(r.split("|", 1) for r in rows)
    assert set(held) == set(DOCUMENTS)
    assert all("document_line_order_seq" in default for default in held.values()), held
