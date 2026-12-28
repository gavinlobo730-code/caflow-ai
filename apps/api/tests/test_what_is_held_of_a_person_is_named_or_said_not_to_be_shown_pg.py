"""The table behind the answer to a person who asks what is held about them is whole (POST-A-954), against a database built from the migrations.

A column added to an employee, a customer or any other record of a person is either shown to them or named in `not_shown`; a table that comes to point at one is either counted or named
in `nothing_more`; and a table that comes to hold a person's PAN, e-mail or telephone is either a kind of its own or named in `ELSEWHERE`. Otherwise the answer goes out short of
something the firm holds and nobody is told.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from domain.dpdp import person_record as record
from tests.test_the_tables_closed_by_migration_538_have_no_signed_in_writer import NOTHING_USES

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")


@pytest.fixture(scope="module")
def ask(pg_template):
    def run(sql: str) -> set[tuple[str, ...]]:
        r = subprocess.run(["psql", f"{_ADMIN.strip()} dbname={pg_template.name}", "-X", "-q", "-tA", "-F", "|", "-c", sql], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return {tuple(line.split("|")) for line in r.stdout.splitlines() if line}
    return run


def _columns(ask, table: str) -> set[str]:
    return {c for (c,) in ask(f"SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '{table}'")}


@pytest.mark.parametrize("kind", record.KINDS, ids=lambda k: k.key)
def test_every_column_of_a_persons_record_is_shown_or_named_as_not_shown(ask, kind):
    have, said = _columns(ask, kind.table), {h.column for h in kind.held} | set(kind.not_shown)
    assert have, f"{kind.table} is not a table"
    assert not have - said, f"{kind.table} holds {sorted(have - said)} and the answer says nothing of it: add it to `held`, or to `not_shown` where it is the product's own"
    assert not said - have - {"created_by", "is_active", "client_id", "updated_at"}, f"{kind.key} names columns {kind.table} does not have: {sorted(said - have)}"
    assert {*kind.names, *kind.emails, *kind.phones, *kind.pans} <= have


def test_every_table_that_points_at_a_person_is_counted_or_named(ask):
    pointing = ask("""SELECT c.confrelid::regclass::text, c.conrelid::regclass::text FROM pg_constraint c
                       WHERE c.contype = 'f' AND c.connamespace = 'public'::regnamespace AND c.conrelid <> c.confrelid""")
    for kind in record.KINDS:
        if kind.key in ("client", "member"):            # nearly every table names a client or a member of staff: `related` is what a person would ask after
            continue
        named = {r.table for r in kind.related} | set(kind.nothing_more) | set(NOTHING_USES)      # a table nothing writes says nothing of anybody
        found = {t for to, t in pointing if to == kind.table}
        assert found <= named, f"{sorted(found - named)} point at {kind.table} and the answer neither counts nor names them"


def test_what_is_counted_can_be_counted(ask):
    for kind in record.KINDS:
        for r in kind.related:
            need = {"id", r.column} | (set() if r.table == "payroll_slips" else {"firm_id"})      # a slip has no firm of its own
            assert need <= _columns(ask, r.table), (kind.key, r.table, r.column)


def test_a_table_with_a_persons_pan_mail_or_telephone_is_a_kind_or_is_named_elsewhere(ask):
    found = {t for (t,) in ask(r"""SELECT DISTINCT table_name FROM information_schema.columns
                                    WHERE table_schema = 'public' AND column_name ~ '(^|_)(pan|email|phone|mobile|din|uan)$'""")}
    known = {k.table for k in record.KINDS} | set(record.ELSEWHERE) | set(NOTHING_USES)
    assert not found - known, f"{sorted(found - known)} hold a person's details and the answer does not know of them"
